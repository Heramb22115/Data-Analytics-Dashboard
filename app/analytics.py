import numpy as np
import pandas as pd
from scipy import stats
from sklearn.ensemble import IsolationForest


def pct_change(prev: float, curr: float) -> float | None:
    if prev == 0:
        return None
    return float(((curr - prev) / abs(prev)) * 100.0)


def period_comparison(df: pd.DataFrame, date_col: str, metric: str, freq: str = "ME") -> dict:
    d = df.copy()
    d[date_col] = pd.to_datetime(d[date_col], errors="coerce")
    d = d.dropna(subset=[date_col, metric])
    grouped = d.groupby(d[date_col].dt.to_period(freq))[metric].sum().sort_index()
    if len(grouped) < 2:
        return {"periods": [], "previous": None, "current": None, "pct_change": None}
    prev_val = float(grouped.iloc[-2])
    curr_val = float(grouped.iloc[-1])
    return {
        "period_previous": str(grouped.index[-2]),
        "period_current": str(grouped.index[-1]),
        "previous": prev_val,
        "current": curr_val,
        "pct_change": pct_change(prev_val, curr_val),
        "series": [{"period": str(k), "value": float(v)} for k, v in grouped.items()],
    }


def segment_contribution(
    df: pd.DataFrame,
    date_col: str,
    metric: str,
    dimension: str,
    freq: str = "ME",
    top_n: int = 5,
) -> list[dict]:
    d = df.copy()
    d[date_col] = pd.to_datetime(d[date_col], errors="coerce")
    d = d.dropna(subset=[date_col, metric, dimension])
    d["_period"] = d[date_col].dt.to_period(freq)
    periods = sorted(d["_period"].unique())
    if len(periods) < 2:
        return []
    p_prev, p_curr = periods[-2], periods[-1]

    piv = (
        d[d["_period"].isin([p_prev, p_curr])]
        .pivot_table(index=dimension, columns="_period", values=metric, aggfunc="sum", fill_value=0.0)
    )
    prev_col = piv.get(p_prev, pd.Series(0.0, index=piv.index))
    curr_col = piv.get(p_curr, pd.Series(0.0, index=piv.index))
    delta = curr_col - prev_col
    total_delta = float(delta.sum())

    rows = []
    for seg in delta.abs().sort_values(ascending=False).head(top_n).index:
        pv = float(prev_col.loc[seg])
        cv = float(curr_col.loc[seg])
        dv = float(delta.loc[seg])
        rows.append({
            "segment": str(seg),
            "previous": pv,
            "current": cv,
            "delta": dv,
            "share_of_total_change_pct": None if total_delta == 0 else float((dv / total_delta) * 100.0),
        })
    return rows


def detect_anomalies(df: pd.DataFrame, metric: str, contamination: float = 0.05) -> dict:
    s = pd.to_numeric(df[metric], errors="coerce").dropna()
    if len(s) < 20:
        return {"count": 0, "indices": []}
    q1, q3 = np.percentile(s, [25, 75])
    iqr = q3 - q1
    iqr_mask = (s < (q1 - 1.5 * iqr)) | (s > (q3 + 1.5 * iqr))

    model = IsolationForest(contamination=contamination, random_state=42)
    preds = model.fit_predict(s.to_numpy().reshape(-1, 1))
    iso_mask = preds == -1

    flagged = s.index[iqr_mask & iso_mask].tolist()
    return {"count": len(flagged), "indices": flagged[:50]}


def compare_two_groups(df: pd.DataFrame, group_col: str, metric: str) -> dict:
    d = df[[group_col, metric]].dropna()
    groups = [g[metric].to_numpy() for _, g in d.groupby(group_col)]
    if len(groups) != 2 or min(len(g) for g in groups) < 2:
        return {"valid": False}
    stat, p_val = stats.mannwhitneyu(groups[0], groups[1], alternative="two-sided")
    return {
        "valid": True,
        "test": "mannwhitneyu",
        "statistic": float(stat),
        "p_value": float(p_val),
    }