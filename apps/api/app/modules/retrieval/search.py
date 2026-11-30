"""T014 exact pgvector search with materialized scope and readiness enforcement."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from itertools import batched
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.errors import AppError
from app.integrations.ai.embeddings import validate_vector
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.retrieval.models import (
    AttributeEmbedding,
    DocumentPassageEmbedding,
    EmbeddingGeneration,
    ProfileIndex,
)
from app.modules.retrieval.passages import DocumentPassage

logger = logging.getLogger(__name__)


class SearchHit(BaseModel):
    """Semantic search hit with attribute ID and cosine distance metadata."""

    model_config = ConfigDict(extra="forbid")

    attribute_id: UUID
    distance: float


def _mark_failed(
    session: Session,
    profile_id: UUID,
    generation_id: UUID,
    idx: ProfileIndex | None = None,
) -> None:
    try:
        bind = session.get_bind()
        if bind is not None:
            connect_fn = getattr(bind, "connect", None)
            if callable(connect_fn):
                with connect_fn() as conn:
                    conn.execute(
                        text(
                            "UPDATE profile_indexes SET state = 'failed' WHERE profile_version_id = :p AND generation_id = :g"
                        ),
                        {"p": str(profile_id), "g": str(generation_id)},
                    )
                    conn.commit()
    except Exception as err:  # noqa: BLE001
        logger.debug("Failed to update profile index state out-of-band: %s", err)
    if idx is not None:
        idx.state = "failed"
    session.flush()


def require_ready(session: Session, profile_id: UUID, generation_id: UUID) -> None:
    """Verify that the profile index is valid, complete, and uncorrupted.

    Integrity checks:
    - Owning candidate is active (not deleting or missing).
    - Profile is approved and matches candidate.approved_profile_version_id.
    - Profile index exists and has state == 'ready'.
    - Expected count matches actual count of scoreable attributes.
    - Actual attribute_embeddings count matches expected_count.
    - All vector dimensions match the active generation dimension.

    On corruption, updates profile index state to 'failed' and raises 409 index_integrity.
    Never silently returns fewer or corrupt results.
    """
    profile = session.scalar(select(ProfileVersion).where(ProfileVersion.id == profile_id))
    if profile is None:
        raise AppError("not_found", 404, "Profile not found")

    candidate = session.scalar(select(Candidate).where(Candidate.id == profile.candidate_id))
    if candidate is None or candidate.status != "active":
        raise AppError("candidate_inactive", 404, "Candidate inactive or not found")

    if profile.status != "approved" or candidate.approved_profile_version_id != profile_id:
        raise AppError("profile_not_approved", 409, "Profile is not the current approved profile")

    idx = session.scalar(
        select(ProfileIndex).where(
            ProfileIndex.profile_version_id == profile_id,
            ProfileIndex.generation_id == generation_id,
        )
    )
    if idx is None or idx.state != "ready":
        if idx is not None and idx.state == "failed":
            raise AppError("index_integrity", 409, "Index integrity failure")
        raise AppError("index_not_ready", 409, "Profile index is not ready")

    gen = session.get(EmbeddingGeneration, generation_id)
    if gen is None:
        raise AppError("generation_not_found", 404, "Generation not found")

    scoreable_count = (
        session.scalar(
            select(func.count(ProfileAttribute.id)).where(
                ProfileAttribute.profile_version_id == profile_id,
                ProfileAttribute.scoreable.is_(True),
            )
        )
        or 0
    )

    if idx.expected_count != scoreable_count:
        _mark_failed(session, profile_id, generation_id, idx)
        raise AppError("index_integrity", 409, "Index integrity failure")

    actual_count = (
        session.scalar(
            select(func.count(AttributeEmbedding.id)).where(
                AttributeEmbedding.profile_version_id == profile_id,
                AttributeEmbedding.embedding_generation_id == generation_id,
            )
        )
        or 0
    )

    if actual_count != idx.expected_count:
        _mark_failed(session, profile_id, generation_id, idx)
        raise AppError("index_integrity", 409, "Index integrity failure")

    if actual_count > 0:
        mismatched_dims = (
            session.scalar(
                select(func.count(AttributeEmbedding.id)).where(
                    AttributeEmbedding.profile_version_id == profile_id,
                    AttributeEmbedding.embedding_generation_id == generation_id,
                    func.vector_dims(AttributeEmbedding.embedding) != gen.dimension,
                )
            )
            or 0
        )
        if mismatched_dims > 0:
            _mark_failed(session, profile_id, generation_id, idx)
            raise AppError("index_integrity", 409, "Index integrity failure")


def search(
    session: Session,
    profile_id: UUID,
    generation_id: UUID,
    query: list[float],
    top_k: int = 5,
) -> list[SearchHit]:
    """Execute exact cosine search over the materialized profile and generation scope.

    Requires validate_vector(query, dimension) before query.
    Dimension is taken strictly from the active generation record in the DB, never the caller.
    Parameter top_k is validated between 1 and 50.
    """
    if not (1 <= top_k <= 50):
        raise AppError("invalid_parameter", 422, "top_k must be between 1 and 50")

    gen = session.get(EmbeddingGeneration, generation_id)
    if gen is None:
        raise AppError("generation_not_found", 404, "Generation not found")

    # Strict application-side vector validation (dimension, finite, nonzero, unit-scaled)
    validate_vector(query, gen.dimension)

    # Materialized scope query preceding cosine distance
    stmt = text("""
        WITH scoped_embeddings AS MATERIALIZED (
            SELECT attribute_id, embedding
            FROM attribute_embeddings
            WHERE profile_version_id = :pid
              AND embedding_generation_id = :gid
              AND vector_dims(embedding) = :dim
        )
        SELECT attribute_id, embedding <=> CAST(:query_vec AS vector) AS distance
        FROM scoped_embeddings
        ORDER BY distance ASC, attribute_id ASC
        LIMIT :top_k;
    """)

    vec_str = f"[{','.join(str(float(x)) for x in query)}]"
    rows = session.execute(
        stmt,
        {
            "pid": profile_id,
            "gid": generation_id,
            "dim": gen.dimension,
            "query_vec": vec_str,
            "top_k": top_k,
        },
    ).fetchall()

    return [SearchHit(attribute_id=row[0], distance=float(row[1])) for row in rows]


def passage_hashes(session: Session, document_id: UUID, generation_id: UUID) -> list[str]:
    return list(
        session.scalars(
            select(DocumentPassageEmbedding.text_sha256)
            .where(
                DocumentPassageEmbedding.document_id == document_id,
                DocumentPassageEmbedding.embedding_generation_id == generation_id,
            )
            .order_by(DocumentPassageEmbedding.ordinal)
        )
    )


def store_passages(
    session: Session,
    document_id: UUID,
    generation_id: UUID,
    passages: Sequence[tuple[int, DocumentPassage, list[float]]],
) -> None:
    session.execute(
        delete(DocumentPassageEmbedding).where(
            DocumentPassageEmbedding.document_id == document_id,
            DocumentPassageEmbedding.embedding_generation_id == generation_id,
            DocumentPassageEmbedding.ordinal >= len(passages),
        )
    )
    for batch in batched(passages, 256):
        stmt = insert(DocumentPassageEmbedding).values(
            [
                {
                    "document_id": document_id,
                    "embedding_generation_id": generation_id,
                    "ordinal": ordinal,
                    "block_id": passage.block_id,
                    "start_offset": passage.start,
                    "end_offset": passage.end,
                    "passage_text": passage.text,
                    "text_sha256": passage.text_sha256,
                    "embedding": vector,
                }
                for ordinal, passage, vector in batch
            ]
        )
        session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_doc_passage_embeddings_doc_gen_ordinal",
                set_={
                    column: stmt.excluded[column]
                    for column in (
                        "block_id",
                        "start_offset",
                        "end_offset",
                        "passage_text",
                        "text_sha256",
                        "embedding",
                    )
                },
                where=or_(
                    *(
                        getattr(DocumentPassageEmbedding, column) != stmt.excluded[column]
                        for column in ("block_id", "start_offset", "end_offset", "text_sha256")
                    )
                ),
            )
        )


def search_passages(
    session: Session, document_id: UUID, generation_id: UUID, query: list[float], top_k: int
) -> list[int]:
    passage = DocumentPassageEmbedding
    return list(
        session.scalars(
            select(passage.ordinal)
            .where(
                passage.document_id == document_id, passage.embedding_generation_id == generation_id
            )
            .order_by(passage.embedding.cosine_distance(query), passage.ordinal)
            .limit(top_k)
        )
    )
