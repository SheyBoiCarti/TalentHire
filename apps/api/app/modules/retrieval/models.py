"""Retrieval models: embedding generations, profile indexes, attribute and passage embeddings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow


class EmbeddingGeneration(Base):
    __tablename__ = "embedding_generations"
    __table_args__ = (
        CheckConstraint("dimension > 0", name="ck_embedding_generations_dimension"),
        UniqueConstraint(
            "identity_hash",
            "regeneration_nonce",
            name="uq_embedding_generations_identity_hash_nonce",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    identity_hash: Mapped[str] = mapped_column(Text, nullable=False)
    regeneration_nonce: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    identity: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class ProfileIndex(Base):
    __tablename__ = "profile_indexes"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'running', 'ready', 'failed')",
            name="ck_profile_indexes_state",
        ),
    )

    profile_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("profile_versions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("embedding_generations.id", ondelete="CASCADE"),
        primary_key=True,
    )
    state: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    expected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AttributeEmbedding(Base):
    __tablename__ = "attribute_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "attribute_id",
            "embedding_generation_id",
            name="uq_attribute_embeddings_attribute_generation",
        ),
        ForeignKeyConstraint(
            ["attribute_id", "profile_version_id"],
            ["attributes.id", "attributes.profile_version_id"],
            name="fk_attribute_embeddings_attribute_profile",
            ondelete="CASCADE",
        ),
        Index(
            "ix_attribute_embeddings_profile_generation",
            "profile_version_id",
            "embedding_generation_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    attribute_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    profile_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    embedding_generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("embedding_generations.id", ondelete="CASCADE"),
        nullable=False,
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class DocumentPassageEmbedding(Base):
    __tablename__ = "document_passage_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "embedding_generation_id",
            "ordinal",
            name="uq_doc_passage_embeddings_doc_gen_ordinal",
        ),
        Index(
            "ix_doc_passage_embeddings_doc_gen",
            "document_id",
            "embedding_generation_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    embedding_generation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("embedding_generations.id", ondelete="CASCADE"),
        nullable=False,
    )
    block_id: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    passage_text: Mapped[str] = mapped_column(Text, nullable=False)
    text_sha256: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class RequirementQueryEmbedding(Base):
    __tablename__ = "requirement_query_embeddings"

    vacancy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True
    )
    embedding_generation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("embedding_generations.id", ondelete="CASCADE"), primary_key=True
    )
    requirement_sha256: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
