"""T007 candidate service: every read depends on active status."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.schemas import (
    CandidateCV,
    CandidateLinks,
    CandidateList,
    CandidateRead,
    CandidateVacancy,
)
from app.modules.documents.models import Document
from app.modules.vacancies.models import Vacancy
from app.pagination import paginate_query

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

    def links(self, candidate_id: UUID) -> CandidateLinks:
        with self.factory() as session:
            require_active(session, candidate_id)
            documents = [
                CandidateCV(id=doc_id, filename=filename)
                for doc_id, filename in session.execute(
                    select(Document.id, Document.safe_filename).where(Document.candidate_id == candidate_id)
                    .order_by(Document.created_at.desc(), Document.id.desc())
                )
            ]
            vacancies = [
                CandidateVacancy(id=vacancy_id, title=title)
                for vacancy_id, title in session.execute(
                    select(Vacancy.id, Vacancy.title).join(Application, Application.vacancy_id == Vacancy.id)
                    .where(Application.candidate_id == candidate_id, Application.removed_at.is_(None))
                    .order_by(Application.created_at.desc(), Application.id.desc())
                )
            ]
            return CandidateLinks(documents=documents, vacancies=vacancies)

    def list(self, cursor: str | None = None, limit: int = 20) -> CandidateList:
        with self.factory() as session:
            statement = select(Candidate).where(Candidate.status == "active")
            page, next_cursor = paginate_query(
                session=session,
                statement=statement,
                created_at_col=Candidate.created_at,
                id_col=Candidate.id,
                cursor=cursor,
                limit=limit,
            )
            return CandidateList(items=[_read(row) for row in page], next_cursor=next_cursor)
