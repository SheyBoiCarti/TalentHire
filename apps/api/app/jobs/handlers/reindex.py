"""T014 generation reconciliation job handler."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.retrieval.reindex import KIND_GENERATION_RECONCILE, ReindexService
from app.modules.settings.models import AISetting

logger = logging.getLogger(__name__)

__all__ = ["KIND_GENERATION_RECONCILE", "handle_generation_reconcile"]

DEFINED_KINDS.add(KIND_GENERATION_RECONCILE)


def handle_generation_reconcile(first: Any, second: Any) -> None:
    """Worker handler for generation reconciliation chunk jobs."""
    if isinstance(first, Lease):
        lease: Lease = first
        ctx: Any = second
    else:
        ctx = first
        lease = second

    payload = lease.payload
    generation_id = uuid.UUID(payload["generation_id"])
    after_profile_id = (
        uuid.UUID(payload["after_profile_id"])
        if payload.get("after_profile_id")
        else None
    )
    retry_id = payload.get("retry_id")

    reindex_service = ReindexService(ctx.factory)

    def guard(session: Session) -> None:
        setting = session.execute(
            select(AISetting).where(AISetting.id == 1).with_for_update()
        ).scalar_one_or_none()
        if setting is None or setting.active_generation_id != generation_id:
            raise AppError("obsolete_input", 409, "Generation is no longer active")
        if (
            lease.embedding_revision is not None
            and setting.embedding_revision != lease.embedding_revision
        ):
            raise AppError("stale_revision", 409, "Embedding revision changed")

    def write(session: Session) -> dict[str, Any]:
        count, next_cursor = reindex_service.reconcile_chunk(
            session, generation_id, after_profile_id, limit=50, retry_terminal=retry_id is not None
        )
        if next_cursor is not None:
            setting = session.get(AISetting, 1)
            emb_rev = setting.embedding_revision if setting else 0
            next_key = f"{generation_id}:{emb_rev}:{next_cursor}"
            if retry_id is not None:
                next_key = f"{next_key}:retry:{retry_id}"
            ctx.queue.enqueue(
                session,
                kind=KIND_GENERATION_RECONCILE,
                payload={
                    "generation_id": str(generation_id),
                    "after_profile_id": str(next_cursor),
                    "retry_id": retry_id,
                },
                key=next_key,
                embedding_revision=emb_rev,
            )
        return {"processed": count, "next_cursor": str(next_cursor) if next_cursor else None}

    with ctx.factory.begin() as session:
        published = ctx.queue.publish(session, lease, guard, write)
        if not published:
            logger.warning(
                "Failed to publish generation.reconcile lease %s (token %s)",
                lease.job_id,
                lease.token,
            )


registry.register(KIND_GENERATION_RECONCILE, handle_generation_reconcile)
