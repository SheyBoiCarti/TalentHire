"""T010 profile versions and immutable attributes models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ProfileVersion(Base):
    __tablename__ = "profile_versions"
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'approved')", name="ck_profile_versions_status"),
        UniqueConstraint("extraction_job_id", name="uq_profile_versions_extraction_job_id"),
        UniqueConstraint("id", "candidate_id", name="uq_profile_versions_id_candidate"),
        UniqueConstraint("candidate_id", "ordinal", name="uq_profile_versions_candidate_ordinal"),
        ForeignKeyConstraint(
            ["document_id", "candidate_id"],
            ["documents.id", "documents.candidate_id"],
            name="fk_profile_versions_document_candidate",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    base_candidate_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    base_approved_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    pending_display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    extraction_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, unique=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    attributes: Mapped[list[ProfileAttribute]] = relationship(
        "ProfileAttribute",
        back_populates="profile_version",
        cascade="all, delete-orphan",
        order_by="ProfileAttribute.created_at",
    )


class ProfileAttribute(Base):
    __tablename__ = "attributes"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('skill', 'employment', 'education', 'certification', 'project', 'achievement')",
            name="ck_attributes_kind",
        ),
        UniqueConstraint("id", "profile_version_id", name="uq_attributes_id_profile_version_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    profile_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("profile_versions.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    claim_context: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scoreable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )

    profile_version: Mapped[ProfileVersion] = relationship(
        "ProfileVersion", back_populates="attributes"
    )
