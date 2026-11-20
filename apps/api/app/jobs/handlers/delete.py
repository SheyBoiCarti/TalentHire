"""T022 candidate delete job handler."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text

from app import config
from app.errors import AppError
from app.jobs.models import Job
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.documents.models import Document
from app.modules.documents.storage import DocumentStore

KIND_CANDIDATE_DELETE = "candidate.delete"
DEFINED_KINDS.add(KIND_CANDIDATE_DELETE)


def handle_candidate_delete(lease: Lease, ctx: Any, timeout: float = 25.0) -> None:
    candidate_id = uuid.UUID(str(lease.payload["candidate_id"]))
    store: DocumentStore = (
        ctx.document_store
        if getattr(ctx, "document_store", None) is not None
        else DocumentStore(config.settings.documents_root)
    )

    # 1. Claim lease and read candidate & owned keys outside transaction
    with ctx.factory() as session:
        cand = session.get(Candidate, candidate_id)
        if cand is None:
            owned_keys: list[uuid.UUID] = []
        elif cand.status != "deleting":
            raise AppError("invalid_candidate_state", 409, "Candidate is not in deleting status")
        else:
            doc_keys = session.scalars(
                select(Document.storage_key).where(Document.candidate_id == candidate_id)
            ).all()
            owned_keys = [k for k in doc_keys if k is not None]

    # 2. Wait for bounded parser completion if any active jobs running for candidate
    deadline = time.time() + timeout
    running_jobs: list[uuid.UUID] = []
    while True:
        with ctx.factory() as session:
            running_jobs = list(
                session.scalars(
                    select(Job.id).where(
                        Job.candidate_id == candidate_id,
                        Job.id != lease.job_id,
                        Job.status == "running",
                    )
                ).all()
            )
        if not running_jobs:
            break
        if time.time() >= deadline:
            break
        ctx.queue.heartbeat(lease)
        time.sleep(0.5)

    if running_jobs:
        raise AppError("active_jobs_remaining", 409, "Active jobs still processing for candidate")

    # 3. For each owned key: validate UUID and unlink; missing file is success
    for key in owned_keys:
        if not isinstance(key, uuid.UUID):
            try:
                key = uuid.UUID(str(key))
            except (ValueError, TypeError):
                raise AppError("invalid_file", 400, f"Invalid storage key: {key}")
        store.unlink(key)

    # 4. Final DB transaction under locks
    with ctx.factory.begin() as session:
        session.execute(
            text("SELECT set_config('app.deleting_candidate_verified', :cand_id, true)"),
            {"cand_id": str(candidate_id)},
        )
        cand = session.scalar(
            select(Candidate).where(Candidate.id == candidate_id).with_for_update()
        )
        if cand is not None:
            if cand.status != "deleting":
                raise AppError("candidate_not_deleting", 409, "Candidate status changed")
            session.scalars(
                select(Application)
                .where(Application.candidate_id == candidate_id)
                .order_by(Application.id)
                .with_for_update()
            ).all()

        jobs = session.scalars(
            select(Job)
            .where((Job.id == lease.job_id) | (Job.candidate_id == candidate_id))
            .order_by(Job.id)
            .with_for_update()
        ).all()

        cleanup_job = next((j for j in jobs if j.id == lease.job_id), None)
        if (
            cleanup_job is None
            or cleanup_job.status != "running"
            or cleanup_job.lease_token != lease.token
        ):
            return

        now = datetime.now(UTC)
        if cleanup_job.lease_until is None or cleanup_job.lease_until <= now:
            return

        if cand is not None:
            current_doc_keys = set(
                session.scalars(
                    select(Document.storage_key).where(Document.candidate_id == candidate_id)
                ).all()
            )
            if current_doc_keys != set(owned_keys):
                raise AppError(
                    "concurrent_modification", 409, "Document keys changed during deletion"
                )

            for key in owned_keys:
                dest_path = store.files_dir / str(key)
                if dest_path.exists():
                    raise AppError("storage_error", 500, f"File {key} still exists on disk")

            session.delete(cand)
            session.flush()

        for j in jobs:
            if j.id == lease.job_id:
                continue
            if j.status in ("queued", "running"):
                j.status = "cancelled"
                j.lease_token = None
                j.lease_until = None
                j.safe_error = "candidate_deleted"
            j.payload = {"redacted": True}
            if j.result is not None:
                j.result = {"redacted": True}
            j.updated_at = now

        cleanup_job.status = "succeeded"
        cleanup_job.lease_token = None
        cleanup_job.lease_until = None
        cleanup_job.result = {"deleted": True}
        cleanup_job.updated_at = now


registry.register(KIND_CANDIDATE_DELETE, handle_candidate_delete)
