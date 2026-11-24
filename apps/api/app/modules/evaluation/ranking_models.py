"""Versioned sets of automatic CV match results."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class RankingRun(Base):
    __tablename__ = "ranking_runs"
    __table_args__ = (UniqueConstraint("criteria_version_id", "scoring_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vacancy_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), index=True
    )
    criteria_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("criteria_versions.id", ondelete="CASCADE")
    )
    scoring_version: Mapped[str] = mapped_column(String)
    as_of_date: Mapped[date] = mapped_column(Date)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RankingResult(Base):
    __tablename__ = "ranking_results"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ranking_runs.id", ondelete="CASCADE"), primary_key=True
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("profile_versions.id", ondelete="CASCADE"), primary_key=True
    )
    profile_ordinal: Mapped[int]
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    required_gaps: Mapped[list[str]] = mapped_column(JSONB)
    breakdown: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)
