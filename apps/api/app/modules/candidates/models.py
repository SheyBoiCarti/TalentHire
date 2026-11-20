"""T007 candidate identity schema; no implicit name or email merging."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Candidate(Base):
    __tablename__ = "candidates"
    __table_args__ = (
        CheckConstraint("status IN ('active','deleting')", name="ck_candidates_status"),
        ForeignKeyConstraint(
            ["approved_profile_version_id", "id"],
            ["profile_versions.id", "profile_versions.candidate_id"],
            name="fk_candidates_approved_profile",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # FK is added by T010 when profile versions exist.
    approved_profile_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
