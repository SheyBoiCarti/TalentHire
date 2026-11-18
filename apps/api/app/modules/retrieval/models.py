"""Retrieval models: embedding generations, profile indexes, and attribute embeddings."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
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

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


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
        DateTime(timezone=True), nullable=False, default=_utcnow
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
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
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
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
