import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, text

DATABASE_URL = os.environ["DATABASE_URL"]

engine = create_engine(
    DATABASE_URL,
    pool_size=2,
    max_overflow=2,
    pool_pre_ping=True,
    future=True,
)


@contextmanager
def get_conn():
    with engine.begin() as conn:
        yield conn


def init_db():
    with get_conn() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS datasets (
                id UUID PRIMARY KEY,
                name TEXT NOT NULL,
                storage_key TEXT NOT NULL,
                row_count BIGINT,
                column_count INT,
                profile_json JSONB,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS investigations (
                id UUID PRIMARY KEY,
                dataset_id UUID NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                question TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                plan_json JSONB,
                evidence_json JSONB,
                report_json JSONB,
                error_message TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS investigation_jobs (
                id UUID PRIMARY KEY,
                investigation_id UUID NOT NULL UNIQUE REFERENCES investigations(id) ON DELETE CASCADE,
                status TEXT NOT NULL DEFAULT 'queued',
                attempt_count INT NOT NULL DEFAULT 0,
                claimed_at TIMESTAMPTZ,
                lease_expires_at TIMESTAMPTZ,
                last_error TEXT,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
        """))


def enqueue_investigation(dataset_id: str, question: str) -> str:
    inv_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    with get_conn() as conn:
        conn.execute(
            text("""
                INSERT INTO investigations (id, dataset_id, question, status)
                VALUES (:id, :dataset_id, :question, 'queued')
            """),
            {"id": inv_id, "dataset_id": dataset_id, "question": question},
        )
        conn.execute(
            text("""
                INSERT INTO investigation_jobs (id, investigation_id, status)
                VALUES (:id, :inv_id, 'queued')
            """),
            {"id": job_id, "inv_id": inv_id},
        )
    return inv_id


def claim_next_job(lease_seconds: int = 300) -> dict | None:
    now = datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=lease_seconds)
    with get_conn() as conn:
        row = conn.execute(
            text("""
                WITH next_job AS (
                    SELECT id FROM investigation_jobs
                    WHERE status = 'queued'
                       OR (status = 'running' AND lease_expires_at < :now)
                    ORDER BY updated_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                UPDATE investigation_jobs j
                SET status = 'running',
                    attempt_count = j.attempt_count + 1,
                    claimed_at = :now,
                    lease_expires_at = :lease_until,
                    updated_at = :now
                FROM next_job
                WHERE j.id = next_job.id
                RETURNING j.id, j.investigation_id, j.attempt_count
            """),
            {"now": now, "lease_until": lease_until},
        ).mappings().first()
        return dict(row) if row else None


def complete_job(job_id: str, investigation_id: str, report_json: str, evidence_json: str):
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        conn.execute(
            text("""
                UPDATE investigations
                SET status = 'completed',
                    report_json = CAST(:report AS JSONB),
                    evidence_json = CAST(:evidence AS JSONB),
                    updated_at = :now
                WHERE id = :inv_id
            """),
            {
                "inv_id": investigation_id,
                "report": report_json,
                "evidence": evidence_json,
                "now": now,
            },
        )
        conn.execute(
            text("""
                UPDATE investigation_jobs
                SET status = 'completed',
                    lease_expires_at = NULL,
                    updated_at = :now
                WHERE id = :job_id
            """),
            {"job_id": job_id, "now": now},
        )


def fail_job(job_id: str, investigation_id: str, error_message: str):
    now = datetime.now(timezone.utc)
    with get_conn() as conn:
        conn.execute(
            text("""
                UPDATE investigations
                SET status = 'failed',
                    error_message = :err,
                    updated_at = :now
                WHERE id = :inv_id
            """),
            {"inv_id": investigation_id, "err": error_message, "now": now},
        )
        conn.execute(
            text("""
                UPDATE investigation_jobs
                SET status = 'failed',
                    last_error = :err,
                    lease_expires_at = NULL,
                    updated_at = :now
                WHERE id = :job_id
            """),
            {"job_id": job_id, "err": error_message, "now": now},
        )