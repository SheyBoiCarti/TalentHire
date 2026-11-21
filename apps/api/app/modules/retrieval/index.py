"""Retrieval index management: identity computation and index enqueueing."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.time import utcnow
from app.errors import AppError
from app.integrations.ai.ports import ProviderConfig
from app.integrations.ai.transport import FIXED_URLS
from app.jobs.models import Job
from app.jobs.schemas import JobRead
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.retrieval.models import ProfileIndex
from app.modules.retrieval.render import RENDER_REVISION
from app.modules.settings.models import AISetting

if TYPE_CHECKING:
    from app.jobs.queue import Queue

KIND_PROFILE_INDEX = "profile.index"


def compute_embedding_identity(
    config: ProviderConfig | BaseModel | dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Compute the immutable embedding generation identity and SHA-256 identity_hash.

    Fields: provider, model, endpoint_identity, dimension, document_mode,
            query_mode, adapter_revision, render_revision.
    Excludes credentials, config revisions, and non-model settings.
    """
    if isinstance(config, BaseModel):
        cfg = config.model_dump(mode="json")
    elif isinstance(config, ProviderConfig):
        cfg = {
            "provider": config.provider,
            "model": config.model,
            "base_url": config.base_url,
            "dimension": config.dimension,
            "document_mode": config.document_mode,
            "query_mode": config.query_mode,
            "adapter_revision": config.adapter_revision,
        }
    elif isinstance(config, dict):
        cfg = config.get("config", config)
    else:
        raise TypeError(f"Unsupported config type: {type(config)}")

    provider = str(cfg.get("provider", ""))
    base_url = cfg.get("base_url")

    if provider == "mock":
        endpoint_identity = "synthetic://bundled"
    elif base_url:
        endpoint_identity = str(base_url)
    else:
        endpoint_identity = FIXED_URLS.get(provider, "")

    dim = cfg.get("dimension")
    if dim is None or int(dim) <= 0:
        raise ValueError("Embedding dimension must be a positive integer")

    identity = {
        "adapter_revision": str(cfg.get("adapter_revision", "1")),
        "dimension": int(dim),
        "document_mode": cfg.get("document_mode"),
        "endpoint_identity": endpoint_identity,
        "model": str(cfg.get("model", "")),
        "provider": provider,
        "query_mode": cfg.get("query_mode"),
        "render_revision": RENDER_REVISION,
    }

    canonical_bytes = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    identity_hash = hashlib.sha256(canonical_bytes).hexdigest()
    return identity, identity_hash


def enqueue_index(
    session: Session,
    profile_id: UUID,
    generation_id: UUID,
    queue: Queue | None = None,
    *,
    retry_terminal: bool = False,
) -> JobRead:
    """Upsert profile_indexes and enqueue profile.index job.

    Requirements:
    - Upsert profile_indexes with state="pending", expected_count = count of scoreable attributes.
    - Idempotent enqueue of job 'profile.index' with payload:
      {"profile_id": str(profile_id), "generation_id": str(generation_id), "candidate_id": str(candidate_id)}
      key: f"{profile_id}:{generation_id}:{embedding_revision}"
    - If expected_count is 0: profile index marked state="ready" immediately with expected_count=0
      (no provider call needed).
    """
    profile = session.scalar(
        select(ProfileVersion).where(ProfileVersion.id == profile_id)
    )
    if profile is None:
        raise AppError("not_found", 404, "Profile not found")

    candidate_id = profile.candidate_id

    setting = session.get(AISetting, 1)
    embedding_rev = setting.embedding_revision if setting is not None else 0

    expected_count = (
        session.scalar(
            select(func.count(ProfileAttribute.id)).where(
                ProfileAttribute.profile_version_id == profile_id,
                ProfileAttribute.scoreable.is_(True),
            )
        )
        or 0
    )

    now = utcnow()
    idx = session.scalar(
        select(ProfileIndex).where(
            ProfileIndex.profile_version_id == profile_id,
            ProfileIndex.generation_id == generation_id,
        )
    )

    if expected_count == 0:
        if idx is None:
            idx = ProfileIndex(
                profile_version_id=profile_id,
                generation_id=generation_id,
                state="ready",
                expected_count=0,
                created_at=now,
                updated_at=now,
            )
            session.add(idx)
        else:
            idx.state = "ready"
            idx.expected_count = 0
            idx.updated_at = now
        session.flush()

        key = f"{profile_id}:{generation_id}:{embedding_rev}"
        payload = {
            "profile_id": str(profile_id),
            "generation_id": str(generation_id),
            "candidate_id": str(candidate_id),
        }
        existing_job = session.scalar(
            select(Job).where(
                Job.kind == KIND_PROFILE_INDEX,
                Job.idempotency_key == key,
            )
        )
        if existing_job is not None:
            return JobRead(
                id=existing_job.id,
                kind=existing_job.kind,
                status=existing_job.status,  # type: ignore[arg-type]
                attempt=existing_job.attempt,
                available_at=existing_job.available_at,
                safe_error=existing_job.safe_error,
                result=existing_job.result,
            )

        job = Job(
            kind=KIND_PROFILE_INDEX,
            payload=payload,
            candidate_id=candidate_id,
            idempotency_key=key,
            status="succeeded",
            attempt=0,
            available_at=now,
            embedding_revision=embedding_rev,
            result={"count": 0},
            created_at=now,
            updated_at=now,
        )
        session.add(job)
        session.flush()
        return JobRead(
            id=job.id,
            kind=job.kind,
            status=job.status,  # type: ignore[arg-type]
            attempt=job.attempt,
            available_at=job.available_at,
            safe_error=job.safe_error,
            result=job.result,
        )

    if queue is not None:
        q = queue
    else:
        from app.jobs.queue import Queue
        from app.jobs.registry import registry

        q = Queue(cast(Any, None), registry)
    key = f"{profile_id}:{generation_id}:{embedding_rev}"
    payload = {
        "profile_id": str(profile_id),
        "generation_id": str(generation_id),
        "candidate_id": str(candidate_id),
    }

    queued = q.enqueue(
        session,
        kind=KIND_PROFILE_INDEX,
        payload=payload,
        key=key,
        candidate_id=candidate_id,
        embedding_revision=embedding_rev,
        retry_terminal=retry_terminal,
    )
    if idx is None:
        session.add(
            ProfileIndex(
                profile_version_id=profile_id,
                generation_id=generation_id,
                state="pending",
                expected_count=expected_count,
                created_at=now,
                updated_at=now,
            )
        )
    elif queued.status == "queued" and idx.state != "ready":
        idx.state = "pending"
        idx.expected_count = expected_count
        idx.updated_at = now
    session.flush()
    return queued
