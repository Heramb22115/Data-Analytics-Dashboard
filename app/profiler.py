import hashlib
import io
import math
import pandas as pd


def _safe_num(val):
    if val is None:
        return None
    f = float(val)
    return None if (math.isnan(f) or math.isinf(f)) else f


def compute_sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def load_table(raw: bytes, filename: str, max_rows: int = 200000) -> pd.DataFrame:
    name = filename.lower()
    buf = io.BytesIO(raw)
    if name.endswith(".csv"):
        df = pd.read_csv(buf, nrows=max_rows)
    elif name.endswith(".xlsx"):
        df = pd.read_excel(buf, nrows=max_rows)
    else:
        raise ValueError("Only .csv and .xlsx files are supported")
    if df.empty:
        raise ValueError("Uploaded file has no rows")
    return df


def to_parquet_bytes(df: pd.DataFrame) -> bytes:
    out = io.BytesIO()
    df.to_parquet(out, index=False)
    return out.getvalue()


def profile_dataframe(df: pd.DataFrame) -> dict:
    columns = []
    date_cols = []
    metric_cols = []
    dim_cols = []

    for col in df.columns:
        s = df[col]
        col_name = str(col)
        missing = int(s.isna().sum())
        unique = int(s.nunique(dropna=True))

        info = {
            "name": col_name,
            "dtype": str(s.dtype),
            "missing_count": missing,
            "unique_count": unique,
        }

        if pd.api.types.is_numeric_dtype(s):
            info["mean"] = _safe_num(s.mean())
            info["median"] = _safe_num(s.median())
            info["min"] = _safe_num(s.min())
            info["max"] = _safe_num(s.max())
            metric_cols.append(col_name)
        elif pd.api.types.is_datetime64_any_dtype(s):
            date_cols.append(col_name)
        else:
            parsed = pd.to_datetime(s, errors="coerce")
            if parsed.notna().mean() > 0.8:
                date_cols.append(col_name)
            elif 1 < unique <= max(50, int(len(df) * 0.2)):
                dim_cols.append(col_name)

        columns.append(info)

    return {
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "columns": columns,
        "candidate_date_columns": date_cols,
        "candidate_metrics": metric_cols,
        "candidate_dimensions": dim_cols,
    }