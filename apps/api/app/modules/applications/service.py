"""T007 attach/list with an explicit active candidate, never name matching."""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Callable
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.models import Job
from app.jobs.schemas import JobRead
from app.modules.applications.models import Application, ReviewAction
from app.modules.applications.schemas import ApplicationList, ApplicationRead, ReviewSummary
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.candidates.service import require_active
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.schemas import EvaluationMetricsRead, EvaluationRead
from app.modules.evaluation.scoring import CompatibilityKey
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.vacancies.models import Vacancy
from app.pagination import decode_cursor, encode_cursor


def vacancy_missing_error() -> AppError:
    return AppError("not_found", 404, "Vacancy not found")


def vacancy_closed_error() -> AppError:
    return AppError("vacancy_closed", 409, "Closed vacancies cannot accept applications")


# Backward compatibility references
VACANCY_MISSING = vacancy_missing_error()
VACANCY_CLOSED = vacancy_closed_error()


def _read(session: Session, application: Application) -> ApplicationRead:
    candidate = session.get(Candidate, application.candidate_id)
    display_name = candidate.display_name if candidate else ""
    approved_pv_id = candidate.approved_profile_version_id if candidate else None

    setting = session.get(AISetting, 1)
    active_gen_id = setting.active_generation_id if setting is not None else None

    profile_id: UUID | None = None
    profile_status: str = "missing"
    index_status: str = "unconfigured" if active_gen_id is None else "unindexed"

    if approved_pv_id is not None:
        profile_id = approved_pv_id
        profile_status = "approved"
        if active_gen_id is not None:
            idx = session.scalar(
                select(ProfileIndex).where(
                    ProfileIndex.profile_version_id == profile_id,
                    ProfileIndex.generation_id == active_gen_id,
                )
            )
            if idx is not None:
                index_status = idx.state
            else:
                index_status = "unindexed"
        else:
            index_status = "unconfigured"
    elif candidate is not None:
        latest_pv = session.scalar(
            select(ProfileVersion)
            .where(ProfileVersion.candidate_id == candidate.id)
            .order_by(ProfileVersion.ordinal.desc())
            .limit(1)
        )
        if latest_pv is not None:
            profile_id = latest_pv.id
            profile_status = latest_pv.status
        else:
            profile_id = None
            profile_status = "missing"
        index_status = "unconfigured" if active_gen_id is None else "unindexed"

    current_evaluation: EvaluationRead | None = None
    if application.current_evaluation_id is not None:
        eval_row = session.get(Evaluation, application.current_evaluation_id)
        if eval_row is not None:
            is_current = (
                application.desired_input_revision == eval_row.inputs.get("desired_input_revision")
            )
            metrics_dict = eval_row.metrics or {}
            current_evaluation = EvaluationRead(
                id=eval_row.id,
                application_id=eval_row.application_id,
                profile_version_id=eval_row.profile_version_id,
                criteria_version_id=eval_row.criteria_version_id,
                embedding_generation_id=eval_row.embedding_generation_id,
                fingerprint=eval_row.fingerprint,
                compatibility_key=CompatibilityKey.model_validate(eval_row.compatibility_key),
                as_of_date=eval_row.as_of_date,
                current=is_current,
                results=eval_row.results,
                metrics=EvaluationMetricsRead(
                    assessed_match=metrics_dict.get("assessed_match"),
                    demonstrated_match=metrics_dict.get("demonstrated_match"),
                    coverage=metrics_dict.get("coverage", 0),
                    mandatory_unresolved=metrics_dict.get("mandatory_unresolved", False),
                    coverage_review=metrics_dict.get("coverage_review", False),
                ),
                created_at=eval_row.created_at,
            )

    job_stmt = (
        select(Job)
        .where(
            or_(
                Job.payload["application_id"].astext == str(application.id),
                (
                    (Job.candidate_id == application.candidate_id)
                    & or_(
                        Job.payload["application_id"].astext.is_(None),
                        Job.payload["application_id"].astext == str(application.id),
                    )
                ),
            )
        )
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(1)
    )
    job_row = session.scalar(job_stmt)
    latest_job = (
        JobRead(
            id=job_row.id,
            kind=job_row.kind,
            status=cast(
                Literal["queued", "running", "succeeded", "failed", "cancelled"],
                job_row.status,
            ),
            attempt=job_row.attempt,
            available_at=job_row.available_at,
            safe_error=job_row.safe_error,
            result=job_row.result,
        )
        if job_row is not None
        else None
    )

    actions = list(
        session.scalars(
            select(ReviewAction)
            .where(ReviewAction.application_id == application.id)
            .order_by(ReviewAction.created_at.desc(), ReviewAction.id.desc())
        )
    )
    review_summary: ReviewSummary | None = None
    if actions:
        shortlisted_val: bool | None = None
        for a in actions:
            if a.shortlisted is not None:
                shortlisted_val = a.shortlisted
                break

        latest_note: str | None = None
        for a in actions:
            if a.note:
                latest_note = a.note
                break

        latest_reason: str | None = None
        for a in actions:
            if a.reason:
                latest_reason = a.reason
                break

        review_summary = ReviewSummary(
            shortlisted=shortlisted_val,
            latest_note=latest_note,
            latest_reason=latest_reason,
            updated_at=actions[0].created_at,
        )

    return ApplicationRead(
        id=application.id,
        vacancy_id=application.vacancy_id,
        candidate_id=application.candidate_id,
        revision=application.revision,
        desired_input_revision=application.desired_input_revision,
        current_evaluation_id=application.current_evaluation_id,
        candidate_display_name=display_name,
        profile_id=profile_id,
        profile_status=profile_status,
        index_status=index_status,
        current_evaluation=current_evaluation,
        latest_job=latest_job,
        review_summary=review_summary,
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
                raise vacancy_missing_error()
            if vacancy.status != "open":
                raise vacancy_closed_error()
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
            app_read = _read(session, application)
            session.commit()
            return app_read, created

    def attach(self, vacancy_id: UUID, candidate_id: UUID) -> ApplicationRead:
        return self.attach_result(vacancy_id, candidate_id)[0]

    def list(
        self, vacancy_id: UUID, cursor: str | None = None, limit: int = 20
    ) -> ApplicationList:
        with self.factory() as session:
            if session.get(Vacancy, vacancy_id) is None:
                raise vacancy_missing_error()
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
                items=[_read(session, application) for application in page],
                next_cursor=next_cursor,
            )
