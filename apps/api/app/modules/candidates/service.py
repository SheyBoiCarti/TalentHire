"""T007 candidate service: every read depends on active status."""

from __future__ import annotations

import builtins
from collections.abc import Callable
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.modules.candidates.models import Candidate
from app.modules.candidates.schemas import CandidateList, CandidateRead
from app.pagination import decode_cursor, encode_cursor

NOT_FOUND = AppError("not_found", 404, "Candidate not found")


def _read(candidate: Candidate) -> CandidateRead:
    return CandidateRead(
        id=candidate.id,
        display_name=candidate.display_name,
        status=cast(Literal["active", "deleting"], candidate.status),
        revision=candidate.revision,
        approved_profile_version_id=candidate.approved_profile_version_id,
        created_at=candidate.created_at,
    )


def require_active(session: Session, candidate_id: UUID, lock: bool = False) -> Candidate:
    """Return an active candidate or the same safe 404 for missing/deleting rows."""
    statement = select(Candidate).where(Candidate.id == candidate_id)
    if lock:
        statement = statement.with_for_update()
    candidate = session.execute(statement).scalar_one_or_none()
    if candidate is None or candidate.status != "active":
        raise NOT_FOUND
    return candidate


class CandidateService:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    def create(self, display_name: str) -> CandidateRead:
        with self.factory() as session:
            candidate = Candidate(display_name=display_name, status="active", revision=0)
            session.add(candidate)
            session.commit()
            return _read(candidate)

    def get(self, candidate_id: UUID) -> CandidateRead:
        with self.factory() as session:
            return _read(require_active(session, candidate_id))

    def list(self, cursor: str | None = None, limit: int = 20) -> CandidateList:
        with self.factory() as session:
            statement = (
                select(Candidate)
                .where(Candidate.status == "active")
                .order_by(Candidate.created_at, Candidate.id)
            )
            if cursor is not None:
                created_at, row_id = decode_cursor(cursor)
                statement = statement.where(
                    or_(
                        Candidate.created_at > created_at,
                        (Candidate.created_at == created_at) & (Candidate.id > row_id),
                    )
                )
            rows = builtins.list(session.execute(statement.limit(limit + 1)).scalars())
            page = rows[:limit]
            next_cursor = (
                encode_cursor(page[-1].created_at, page[-1].id)
                if len(rows) > limit and page
                else None
            )
            return CandidateList(items=[_read(row) for row in page], next_cursor=next_cursor)
