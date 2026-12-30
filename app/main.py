import asyncio
import json
import os
import uuid
import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import text
from app.db import claim_next_job, complete_job, enqueue_investigation, fail_job, get_conn, init_db
from app.graph import run_investigation
from app.profiler import compute_sha256, load_table, profile_dataframe, to_parquet_bytes
from app.storage import download_parquet_bytes, upload_bytes

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
MAX_ROWS = int(os.getenv("MAX_DATASET_ROWS", "200000"))
CORS_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()
]

app = FastAPI(title="MetricLens API")
if CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

_worker_task: asyncio.Task | None = None


class InvestigationRequest(BaseModel):
    dataset_id: str
    question: str


async def _worker_loop():
    while True:
        job = await asyncio.to_thread(claim_next_job)
        if not job:
            await asyncio.sleep(3)
            continue
        job_id = str(job["id"])
        inv_id = str(job["investigation_id"])
        try:
            with get_conn() as conn:
                inv = conn.execute(
                    text("SELECT dataset_id, question FROM investigations WHERE id = :id"),
                    {"id": inv_id},
                ).mappings().first()
                ds = conn.execute(
                    text("SELECT storage_key, profile_json FROM datasets WHERE id = :id"),
                    {"id": str(inv["dataset_id"])},
                ).mappings().first()

            buf = await asyncio.to_thread(download_parquet_bytes, ds["storage_key"])
            df = await asyncio.to_thread(pd.read_parquet, buf)
            profile = ds["profile_json"] if isinstance(ds["profile_json"], dict) else json.loads(ds["profile_json"])
            evidence, report = await asyncio.to_thread(run_investigation, inv["question"], profile, df)
            await asyncio.to_thread(
                complete_job,
                job_id,
                inv_id,
                json.dumps(report),
                json.dumps(evidence),
            )
        except Exception as exc:
            await asyncio.to_thread(fail_job, job_id, inv_id, str(exc))


@app.on_event("startup")
async def on_startup():
    global _worker_task
    await asyncio.to_thread(init_db)
    _worker_task = asyncio.create_task(_worker_loop())


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/datasets/upload")
async def upload_dataset(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File exceeds upload limit")
    try:
        df = load_table(raw, file.filename or "upload.csv", max_rows=MAX_ROWS)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    profile = profile_dataframe(df)
    digest = compute_sha256(raw)
    ds_id = str(uuid.uuid4())
    key = f"datasets/{ds_id}/{digest[:12]}.parquet"
    parquet_bytes = to_parquet_bytes(df)
    upload_bytes(key, parquet_bytes, content_type="application/octet-stream")

    with get_conn() as conn:
        conn.execute(
            text("""
                INSERT INTO datasets (id, name, storage_key, row_count, column_count, profile_json)
                VALUES (:id, :name, :key, :rows, :cols, CAST(:profile AS JSONB))
            """),
            {
                "id": ds_id,
                "name": file.filename or ds_id,
                "key": key,
                "rows": profile["row_count"],
                "cols": profile["column_count"],
                "profile": json.dumps(profile),
            },
        )
    return {"dataset_id": ds_id, "profile": profile}


@app.get("/datasets")
def list_datasets():
    with get_conn() as conn:
        rows = conn.execute(
            text("SELECT id, name, row_count, column_count, created_at FROM datasets ORDER BY created_at DESC")
        ).mappings().all()
    return [dict(r) for r in rows]


@app.post("/investigations")
def create_investigation(req: InvestigationRequest):
    inv_id = enqueue_investigation(req.dataset_id, req.question)
    return {"investigation_id": inv_id, "status": "queued"}


@app.get("/investigations/{inv_id}")
def get_investigation(inv_id: str):
    with get_conn() as conn:
        row = conn.execute(
            text("""
                SELECT id, dataset_id, question, status, evidence_json, report_json, error_message, updated_at
                FROM investigations WHERE id = :id
            """),
            {"id": inv_id},
        ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return dict(row)