"""T007 invalidation: clear current pointers and advance desired inputs only."""

from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, update
from sqlalchemy.orm import Session

from app.modules.applications.models import Application


def invalidate_applications(
    session: Session,
    *,
    candidate_id: UUID | None = None,
    vacancy_id: UUID | None = None,
    all_current: bool = False,
) -> int:
    if sum([candidate_id is not None, vacancy_id is not None, all_current]) != 1:
        raise ValueError("choose one invalidation scope")
    statement = update(Application)
    if candidate_id is not None:
        statement = statement.where(Application.candidate_id == candidate_id)
    if vacancy_id is not None:
        statement = statement.where(Application.vacancy_id == vacancy_id)
    result = cast(
        CursorResult[Any],
        session.execute(
            statement.values(
                current_evaluation_id=None,
                desired_input_revision=Application.desired_input_revision + 1,
                revision=Application.revision + 1,
            )
        ),
    )
    return int(result.rowcount or 0)
