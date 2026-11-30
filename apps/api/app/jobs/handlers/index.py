"""T013 profile index job handler and atomic vector publication."""

from __future__ import annotations

import logging
import uuid
from typing import Any, cast

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import config
from app.common.time import utcnow
from app.errors import AppError
from app.integrations.ai.embeddings import validate_vector
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.factory import build_embeddings
from app.integrations.ai.ports import EmbeddingProvider, ProviderConfig
from app.jobs.handlers.requirement_retrieval import embed_passages
from app.jobs.models import Job
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import SourceBlock
from app.modules.retrieval.models import (
    AttributeEmbedding,
    EmbeddingGeneration,
    ProfileIndex,
)
from app.modules.retrieval.passages import DocumentPassage, split_document_passages
from app.modules.retrieval.render import render_attribute
from app.modules.retrieval.search import passage_hashes, store_passages
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.settings.secrets import SecretStore

logger = logging.getLogger(__name__)

KIND_PROFILE_INDEX = "profile.index"
DEFINED_KINDS.add(KIND_PROFILE_INDEX)

MAX_PROFILE_ATTRIBUTES = 256
MAX_TOTAL_CHARS = 200_000


def _resolve_embedding_provider(ctx: Any, stored_embedding: dict[str, Any]) -> EmbeddingProvider:
    if ctx.provider_factory is not None:
        if hasattr(ctx.provider_factory, "embed_documents"):
            return cast(EmbeddingProvider, ctx.provider_factory)
        if callable(ctx.provider_factory):
            try:
                stored = StoredCapability.model_validate(stored_embedding)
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
                return cast(EmbeddingProvider, ctx.provider_factory(stored.config, key))
            except (TypeError, ValueError):
                try:
                    return cast(EmbeddingProvider, ctx.provider_factory(stored_embedding))
                except TypeError:
                    pass

    stored = StoredCapability.model_validate(stored_embedding)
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
    return build_embeddings(provider_config, key)


def handle_profile_index(first: Any, second: Any) -> None:
    """Worker handler for profile indexing jobs."""
    if isinstance(first, Lease):
        lease: Lease = first
        ctx: Any = second
    else:
        ctx = first
        lease = second

    payload = lease.payload
    profile_id = uuid.UUID(payload["profile_id"])
    generation_id = uuid.UUID(payload["generation_id"])
    candidate_id = uuid.UUID(payload["candidate_id"])

    # 1. Pre-call guards outside long transactions
    with ctx.factory.begin() as session:
        setting = session.get(AISetting, 1)
        if setting is None or setting.embedding is None:
            raise AppError("ai_not_configured", 409, "Embedding capability is not configured")

        stale_error: str | None = None
        if lease.embedding_revision is not None and setting.embedding_revision != lease.embedding_revision or setting.active_generation_id != generation_id:
            stale_error = "stale_revision"

        candidate = session.get(Candidate, candidate_id)
        if candidate is None:
            stale_error = stale_error or "not_found"
        elif candidate.status == "deleting":
            stale_error = stale_error or "candidate_deleting"
        elif candidate.approved_profile_version_id != profile_id:
            stale_error = stale_error or "obsolete_input"

        profile = session.get(ProfileVersion, profile_id)
        if profile is None:
            stale_error = stale_error or "not_found"
        elif profile.status != "approved":
            stale_error = stale_error or "obsolete_input"

        gen = session.get(EmbeddingGeneration, generation_id)
        if gen is None:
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
                job.updated_at = utcnow()
                session.flush()
            return

        scoreable_attrs = session.scalars(
            select(ProfileAttribute)
            .where(
                ProfileAttribute.profile_version_id == profile_id,
                ProfileAttribute.scoreable.is_(True),
            )
            .order_by(ProfileAttribute.id)
        ).all()

        attr_items: list[tuple[uuid.UUID, str]] = []
        for attr in scoreable_attrs:
            attr_items.append((attr.id, render_attribute(attr)))

        document_id = profile.document_id
        doc_blocks = {
            anchor: text
            for anchor, text in session.execute(
                select(SourceBlock.anchor, SourceBlock.text)
                .where(SourceBlock.document_id == document_id)
                .order_by(SourceBlock.ordinal)
            )
        }
        passages = split_document_passages(doc_blocks)
        need_passage_embed = passage_hashes(session, document_id, generation_id) != [
            passage.text_sha256 for passage in passages
        ]

        stored_embedding = setting.embedding
        dimension = gen.dimension

    # 2. Budget and limit checks
    if len(attr_items) > MAX_PROFILE_ATTRIBUTES:
        raise AppError("budget_overflow", 413, f"Profile exceeds maximum attribute limit ({MAX_PROFILE_ATTRIBUTES})")

    total_chars = sum(len(text) for _, text in attr_items)
    if total_chars > MAX_TOTAL_CHARS:
        raise AppError("budget_overflow", 413, f"Profile exceeds maximum text limit ({MAX_TOTAL_CHARS})")

    # 3. Execution strictly outside DB transaction
    try:
        accumulated_vectors: list[tuple[uuid.UUID, list[float]]] = []
        accumulated_passage_vectors: list[tuple[int, DocumentPassage, list[float]]] = []
        if attr_items or need_passage_embed:
            provider = _resolve_embedding_provider(ctx, stored_embedding)
            # Batch attributes at 32
            for i in range(0, len(attr_items), 32):
                batch = attr_items[i : i + 32]
                batch_ids = [item[0] for item in batch]
                batch_texts = [item[1] for item in batch]

                vectors = provider.embed_documents(batch_texts)
                if len(vectors) != len(batch):
                    raise ProviderError("invalid_output")

                for attr_id, vec in zip(batch_ids, vectors, strict=True):
                    norm_vec = validate_vector(vec, dimension)
                    accumulated_vectors.append((attr_id, norm_vec))

            if need_passage_embed:
                accumulated_passage_vectors = embed_passages(provider, passages, dimension)

        # 4. Publication transaction under locks
        def guard(session: Session) -> None:
            # Lock order: settings -> candidate -> profile -> job
            st = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if st is None or st.embedding is None:
                raise AppError("ai_not_configured", 409, "Embedding capability is not configured")
            if lease.embedding_revision is not None and st.embedding_revision != lease.embedding_revision:
                raise AppError("stale_revision", 409, "Embedding settings revision has changed")
            if st.active_generation_id != generation_id:
                raise AppError("stale_revision", 409, "Active embedding generation has changed")

            cand = session.execute(
                select(Candidate).where(Candidate.id == candidate_id).with_for_update()
            ).scalar_one_or_none()
            if cand is None:
                raise AppError("not_found", 404, "Candidate not found")
            if cand.status == "deleting":
                raise AppError("candidate_deleting", 409, "Candidate is being deleted")
            if cand.approved_profile_version_id != profile_id:
                raise AppError("obsolete_input", 409, "Profile is no longer the approved profile")

            prof = session.execute(
                select(ProfileVersion).where(ProfileVersion.id == profile_id).with_for_update()
            ).scalar_one_or_none()
            if prof is None or prof.status != "approved":
                raise AppError("obsolete_input", 409, "Profile is not approved")

        def write(session: Session) -> dict[str, Any]:
            # Delete only same profile_version_id + generation_id incomplete rows
            session.execute(
                delete(AttributeEmbedding).where(
                    AttributeEmbedding.profile_version_id == profile_id,
                    AttributeEmbedding.embedding_generation_id == generation_id,
                )
            )

            now = utcnow()
            new_embeddings = [
                AttributeEmbedding(
                    id=uuid.uuid4(),
                    attribute_id=attr_id,
                    profile_version_id=profile_id,
                    embedding_generation_id=generation_id,
                    embedding=vec,
                    created_at=now,
                )
                for attr_id, vec in accumulated_vectors
            ]
            session.add_all(new_embeddings)

            if need_passage_embed:
                store_passages(session, document_id, generation_id, accumulated_passage_vectors)

            idx = session.scalar(
                select(ProfileIndex).where(
                    ProfileIndex.profile_version_id == profile_id,
                    ProfileIndex.generation_id == generation_id,
                ).with_for_update()
            )
            if idx is None:
                idx = ProfileIndex(
                    profile_version_id=profile_id,
                    generation_id=generation_id,
                    state="ready",
                    expected_count=len(accumulated_vectors),
                    created_at=now,
                    updated_at=now,
                )
                session.add(idx)
            else:
                idx.state = "ready"
                idx.expected_count = len(accumulated_vectors)
                idx.updated_at = now

            session.flush()
            return {
                "profile_id": str(profile_id),
                "generation_id": str(generation_id),
                "count": len(accumulated_vectors),
            }

        with ctx.factory.begin() as session:
            ctx.queue.publish(session, lease, guard, write)

    except Exception:
        try:
            with ctx.factory.begin() as fail_session:
                job = fail_session.scalar(
                    select(Job).where(Job.id == lease.job_id).with_for_update()
                )
                if job is not None and job.lease_token == lease.token:
                    idx = fail_session.scalar(
                        select(ProfileIndex).where(
                            ProfileIndex.profile_version_id == profile_id,
                            ProfileIndex.generation_id == generation_id,
                        ).with_for_update()
                    )
                    if idx is not None:
                        idx.state = "failed"
                        idx.updated_at = utcnow()
        except (AppError, DBAPIError, OSError) as err:
            logger.debug("Could not record failed profile index state: %s", err)
        raise


registry.register(KIND_PROFILE_INDEX, handle_profile_index)
