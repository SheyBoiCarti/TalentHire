"""T007 attach/list with an explicit active candidate, never name matching."""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.errors import AppError
from app.modules.applications.models import Application
from app.modules.applications.schemas import ApplicationList, ApplicationRead
from app.modules.candidates.models import Candidate
from app.modules.candidates.service import require_active
from app.modules.vacancies.models import Vacancy
from app.pagination import decode_cursor, encode_cursor

VACANCY_MISSING = AppError("not_found", 404, "Vacancy not found")
VACANCY_CLOSED = AppError("vacancy_closed", 409, "Closed vacancies cannot accept applications")


def _read(application: Application) -> ApplicationRead:
    return ApplicationRead(
        id=application.id,
        vacancy_id=application.vacancy_id,
        candidate_id=application.candidate_id,
        revision=application.revision,
        desired_input_revision=application.desired_input_revision,
        current_evaluation_id=application.current_evaluation_id,
        created_at=application.created_at,
    )


class ApplicationService:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    def attach_result(self, vacancy_id: UUID, candidate_id: UUID) -> tuple[ApplicationRead, bool]:
        """Attach idempotently; the flag distinguishes HTTP 201 from 200."""
        with self.factory() as session:
            vacancy = session.execute(
                select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
            ).scalar_one_or_none()
            if vacancy is None:
                raise VACANCY_MISSING
            if vacancy.status != "open":
                raise VACANCY_CLOSED
            require_active(session, candidate_id, lock=True)
            inserted_id = session.execute(
                pg_insert(Application)
                .values(
                    id=uuid.uuid4(),
                    vacancy_id=vacancy_id,
                    candidate_id=candidate_id,
                    revision=0,
                    desired_input_revision=0,
                )
                .on_conflict_do_nothing(
                    index_elements=[Application.vacancy_id, Application.candidate_id]
                )
                .returning(Application.id)
            ).scalar_one_or_none()
            if inserted_id is None:
                application = session.execute(
                    select(Application).where(
                        Application.vacancy_id == vacancy_id,
                        Application.candidate_id == candidate_id,
                    )
                ).scalar_one()
                created = False
            else:
                inserted = session.get(Application, inserted_id)
                if inserted is None:  # pragma: no cover - RETURNING guarantees the row
                    raise AppError("internal_error", 500, "Application insert failed")
                application = inserted
                created = True
            session.commit()
            return _read(application), created

    def attach(self, vacancy_id: UUID, candidate_id: UUID) -> ApplicationRead:
        return self.attach_result(vacancy_id, candidate_id)[0]

    def list(
        self, vacancy_id: UUID, cursor: str | None = None, limit: int = 20
    ) -> ApplicationList:
        with self.factory() as session:
            if session.get(Vacancy, vacancy_id) is None:
                raise VACANCY_MISSING
            statement = (
                select(Application)
                .join(Candidate, Candidate.id == Application.candidate_id)
                .where(
                    Application.vacancy_id == vacancy_id,
                    Candidate.status == "active",
                )
                .order_by(Application.created_at, Application.id)
            )
            if cursor is not None:
                created_at, row_id = decode_cursor(cursor)
                statement = statement.where(
                    or_(
                        Application.created_at > created_at,
                        (Application.created_at == created_at) & (Application.id > row_id),
                    )
                )
            rows = builtins.list(session.execute(statement.limit(limit + 1)).scalars())
            page = rows[:limit]
            next_cursor = (
                encode_cursor(page[-1].created_at, page[-1].id)
                if len(rows) > limit and page
                else None
            )
            return ApplicationList(
                items=[_read(application) for application in page], next_cursor=next_cursor
            )
