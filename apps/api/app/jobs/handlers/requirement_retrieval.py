"""Share generation-scoped passage and query embeddings between evaluation jobs."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from itertools import batched
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from app.integrations.ai.embeddings import validate_vector
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.ports import EmbeddingProvider
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.models import SourceBlock
from app.modules.retrieval.models import RequirementQueryEmbedding
from app.modules.retrieval.passages import DocumentPassage
from app.modules.retrieval.search import passage_hashes, search_passages, store_passages


def load_evidence_sources(
    session: Session, document_id: UUID, attributes: Sequence[ReviewedAttributeRead]
) -> tuple[dict[str, str], list[ReviewedAttributeRead]]:
    rows = session.scalars(
        select(SourceBlock)
        .where(SourceBlock.document_id == document_id)
        .order_by(SourceBlock.ordinal)
    ).all()
    blocks = {block.anchor: block.text for block in rows}
    anchors = {str(block.id): block.anchor for block in rows}
    return blocks, [
        attr.model_copy(
            update={
                "evidence": [
                    span.model_copy(update={"block_id": anchors[span.block_id]})
                    if span.block_id in anchors
                    else span
                    for span in attr.evidence
                ],
            }
        )
        for attr in attributes
    ]


def embed_passages(
    provider: EmbeddingProvider, passages: Sequence[DocumentPassage], dimension: int
) -> list[tuple[int, DocumentPassage, list[float]]]:
    encoded: list[tuple[int, DocumentPassage, list[float]]] = []
    for batch in batched(passages, 32):
        vectors = provider.embed_documents([passage.text for passage in batch])
        if len(vectors) != len(batch):
            raise ProviderError("invalid_output")
        for passage, vector in zip(batch, vectors, strict=True):
            encoded.append((len(encoded), passage, validate_vector(vector, dimension)))
    return encoded


def passage_search(
    factory: sessionmaker[Session],
    document_id: UUID,
    vacancy_id: UUID,
    generation_id: UUID,
    dimension: int,
    provider: EmbeddingProvider,
) -> Callable[[str, list[DocumentPassage], int], list[int]]:
    initialized = False

    def retrieve(requirement: str, passages: list[DocumentPassage], top_k: int) -> list[int]:
        nonlocal initialized
        if not initialized:
            with factory() as session:
                hashes = passage_hashes(session, document_id, generation_id)
            if hashes != [passage.text_sha256 for passage in passages]:
                # Backfill documents indexed before passage storage was introduced.
                vectors = embed_passages(provider, passages, dimension)
                with factory.begin() as session:
                    store_passages(session, document_id, generation_id, vectors)
            initialized = True

        digest = hashlib.sha256(requirement.encode()).hexdigest()
        key = (vacancy_id, generation_id, digest)
        with factory() as session:
            cached = session.get(RequirementQueryEmbedding, key)
            if cached is not None:
                return search_passages(session, document_id, generation_id, cached.embedding, top_k)

        vector = validate_vector(provider.embed_query(requirement), dimension)
        with factory.begin() as session:
            session.execute(
                insert(RequirementQueryEmbedding)
                .values(
                    vacancy_id=vacancy_id,
                    embedding_generation_id=generation_id,
                    requirement_sha256=digest,
                    embedding=vector,
                )
                .on_conflict_do_nothing()
            )
            query = session.get_one(RequirementQueryEmbedding, key)
            return search_passages(session, document_id, generation_id, query.embedding, top_k)

    return retrieve
