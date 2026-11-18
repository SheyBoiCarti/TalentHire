"""Document job handler definition and extraction execution."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.errors import AppError
from app.integrations.ai.factory import build_llm
from app.integrations.ai.ports import LLMProvider, ProviderConfig
from app.jobs.models import Job
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.documents.extraction import extract_profile, publish_extraction
from app.modules.documents.models import Document
from app.modules.documents.parsers import parse_file
from app.modules.documents.storage import DocumentStore
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.settings.secrets import SecretStore

KIND_DOCUMENT_EXTRACT = "document.extract"
DEFINED_KINDS.add(KIND_DOCUMENT_EXTRACT)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _resolve_llm_provider(ctx: Any, stored_llm: dict[str, Any]) -> LLMProvider:
    if ctx.provider_factory is not None:
        if hasattr(ctx.provider_factory, "generate_structured_output"):
            return cast(LLMProvider, ctx.provider_factory)
        if callable(ctx.provider_factory):
            try:
                stored = StoredCapability.model_validate(stored_llm)
                key = None
                if stored.key_ref:
                    try:
                        if ctx.settings_service and hasattr(ctx.settings_service, "secret_store"):
                            key = ctx.settings_service.secret_store.get(stored.key_ref)
                        else:
                            key = SecretStore(
                                config.settings.secrets_root / "secrets.json"
                            ).get(stored.key_ref)
                    except (KeyError, ValueError, OSError, AppError):
                        key = None
                return cast(LLMProvider, ctx.provider_factory(stored.config, key))
            except (TypeError, ValueError):
                try:
                    return cast(LLMProvider, ctx.provider_factory(stored_llm))
                except TypeError:
                    pass

    stored = StoredCapability.model_validate(stored_llm)
    key = None
    if stored.key_ref:
        try:
            if ctx.settings_service and hasattr(ctx.settings_service, "secret_store"):
                key = ctx.settings_service.secret_store.get(stored.key_ref)
            else:
                key = SecretStore(config.settings.secrets_root / "secrets.json").get(stored.key_ref)
        except (KeyError, ValueError, OSError, AppError):
            key = None
    provider_config = ProviderConfig(**stored.config.model_dump())
    return build_llm(provider_config, key)


def handle_document_extract(first: Any, second: Any) -> None:
    """Worker handler for document extraction jobs."""
    if isinstance(first, Lease):
        lease: Lease = first
        ctx: Any = second
    else:
        ctx = first
        lease = second

    payload = lease.payload
    document_id = uuid.UUID(payload["document_id"])
    candidate_id = uuid.UUID(payload["candidate_id"])
    application_id = (
        uuid.UUID(payload["application_id"])
        if payload.get("application_id")
        else None
    )

    # 1. Pre-call guards outside long transactions
    with ctx.factory.begin() as session:
        setting = session.get(AISetting, 1)
        if setting is None or setting.llm is None:
            raise AppError("ai_not_configured", 409, "LLM capability is not configured")

        stale_error: str | None = None
        if lease.llm_revision is not None and setting.llm_revision != lease.llm_revision:
            stale_error = "stale_revision"

        candidate = session.get(Candidate, candidate_id)
        if candidate is None:
            stale_error = stale_error or "not_found"
        elif candidate.status == "deleting":
            stale_error = stale_error or "candidate_deleting"

        doc = session.get(Document, document_id)
        if doc is None or doc.candidate_id != candidate_id:
            stale_error = stale_error or "not_found"

        if stale_error is not None:
            job = session.execute(
                select(Job).where(Job.id == lease.job_id).with_for_update()
            ).scalar_one_or_none()
            if job is not None and job.lease_token == lease.token:
                job.status = "cancelled"
                job.safe_error = stale_error
                job.lease_token = None
                job.lease_until = None
                job.updated_at = _utcnow()
                session.flush()
            return

        storage_key = doc.storage_key
        media_type = doc.media_type
        stored_llm = setting.llm
        llm_rev = setting.llm_revision

    # 2. Execution strictly outside DB transaction
    store = ctx.document_store or DocumentStore(config.settings.documents_root)
    file_path = store.files_dir / str(storage_key)
    parse_result = parse_file(file_path, media_type)

    llm_provider = _resolve_llm_provider(ctx, stored_llm)
    extracted = extract_profile(
        parse_result.blocks, llm_provider, settings_meta={"llm_revision": llm_rev}
    )

    # 3. Publication transaction under locks
    def guard(session: Session) -> None:
        # Lock hierarchy: settings -> candidate -> applications -> job
        st = session.execute(
            select(AISetting).where(AISetting.id == 1).with_for_update()
        ).scalar_one_or_none()
        if st is None or st.llm is None:
            raise AppError("ai_not_configured", 409, "LLM capability is not configured")
        if lease.llm_revision is not None and st.llm_revision != lease.llm_revision:
            raise AppError("stale_revision", 409, "LLM settings revision has changed")

        cand = session.execute(
            select(Candidate).where(Candidate.id == candidate_id).with_for_update()
        ).scalar_one_or_none()
        if cand is None:
            raise AppError("not_found", 404, "Candidate not found")
        if cand.status == "deleting":
            raise AppError("candidate_deleting", 409, "Candidate is being deleted")

        if application_id is not None:
            session.execute(
                select(Application).where(Application.id == application_id).with_for_update()
            )

        d = session.execute(
            select(Document).where(Document.id == document_id).with_for_update()
        ).scalar_one_or_none()
        if d is None or d.candidate_id != candidate_id:
            raise AppError("not_found", 404, "Document not found or candidate mismatch")

    def write(session: Session) -> dict[str, Any]:
        pv = publish_extraction(session, lease, document_id, extracted, parse_result.blocks)
        return {"profile_version_id": str(pv.id)}

    with ctx.factory.begin() as session:
        ctx.queue.publish(session, lease, guard, write)


registry.register(KIND_DOCUMENT_EXTRACT, handle_document_extract)
