"""T006 vacancy service: short transactions, locked revisions and immutable approval."""

from __future__ import annotations

import builtins
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.models import Job
from app.modules.applications.invalidation import invalidate_applications
from app.modules.applications.models import Application
from app.modules.evaluation.ranking_models import RankingRun
from app.modules.vacancies.criteria import Criterion, CriterionSet
from app.modules.vacancies.models import CriteriaVersion, Vacancy
from app.modules.vacancies.schemas import CriteriaRead, VacancyList, VacancyRead
from app.modules.vacancies.suggestion_models import SuggestionRun
from app.pagination import paginate_query

NOT_FOUND = AppError("not_found", 404, "Vacancy not found")
CLOSED = AppError("vacancy_closed", 409, "Closed vacancies cannot change criteria")
STALE = AppError("stale_revision", 409, "Vacancy changed, reload and retry")
INVALID = AppError("validation_error", 422, "Criteria are invalid")
NOT_DRAFT = AppError("criteria_not_draft", 409, "Only a draft criteria version can be approved")


def _validated(items: list[Criterion]) -> list[Criterion]:
    try:
        return list(CriterionSet(criteria=items).criteria)
    except ValidationError:
        raise INVALID from None


def _validated_stored(raw: list[dict[str, object]]) -> None:
    try:
        CriterionSet.model_validate({"criteria": raw})
    except ValidationError:
        raise INVALID from None


def _criteria_read(version: CriteriaVersion) -> CriteriaRead:
    return CriteriaRead(
        id=version.id,
        vacancy_id=version.vacancy_id,
        ordinal=version.ordinal,
        status=cast(Literal["draft", "approved"], version.status),
        revision=version.revision,
        criteria=CriterionSet.model_validate({"criteria": version.criteria}).criteria if version.criteria else [],
        approved_at=version.approved_at,
        created_at=version.created_at,
    )


class VacancyService:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    # -- internal read helpers ----------------------------------------------

    def _version(
        self, session: Session, version_id: UUID, vacancy_id: UUID, lock: bool = False
    ) -> CriteriaVersion | None:
        statement = select(CriteriaVersion).where(
            CriteriaVersion.id == version_id, CriteriaVersion.vacancy_id == vacancy_id
        )
        if lock:
            statement = statement.with_for_update()
        return session.execute(statement).scalar_one_or_none()

    def _active(self, session: Session, vacancy: Vacancy) -> CriteriaVersion | None:
        if vacancy.active_criteria_version_id is None:
            return None
        return self._version(session, vacancy.active_criteria_version_id, vacancy.id)

    def _latest_draft(self, session: Session, vacancy_id: UUID) -> CriteriaVersion | None:
        return session.execute(
            select(CriteriaVersion)
            .where(
                CriteriaVersion.vacancy_id == vacancy_id,
                CriteriaVersion.status == "draft",
            )
            .order_by(CriteriaVersion.ordinal.desc())
            .limit(1)
        ).scalar_one_or_none()

    def _read(self, session: Session, vacancy: Vacancy) -> VacancyRead:
        active = self._active(session, vacancy)
        latest = self._latest_draft(session, vacancy.id)
        return VacancyRead(
            id=vacancy.id,
            title=vacancy.title,
            description=vacancy.description,
            description_revision=vacancy.description_revision,
            revision=vacancy.revision,
            status=cast(Literal["open", "closed"], vacancy.status),
            active_criteria_version_id=vacancy.active_criteria_version_id,
            active_criteria=_criteria_read(active) if active is not None else None,
            latest_draft=_criteria_read(latest) if latest is not None else None,
            created_at=vacancy.created_at,
        )

    # -- contract API -------------------------------------------------------

    def create(self, title: str, description: str = "") -> VacancyRead:
        with self.factory() as session:
            vacancy = Vacancy(
                title=title,
                description=description,
                description_revision=0,
                revision=0,
                status="open",
            )
            session.add(vacancy)
            session.commit()
            return self._read(session, vacancy)

    def get(self, vacancy_id: UUID) -> VacancyRead:
        with self.factory() as session:
            vacancy = session.get(Vacancy, vacancy_id)
            if vacancy is None:
                raise NOT_FOUND
            return self._read(session, vacancy)

    def list(self, cursor: str | None = None, limit: int = 20) -> VacancyList:
        with self.factory() as session:
            statement = select(Vacancy)
            page, next_cursor = paginate_query(
                session=session,
                statement=statement,
                created_at_col=Vacancy.created_at,
                id_col=Vacancy.id,
                cursor=cursor,
                limit=limit,
            )
            return VacancyList(
                items=[self._read(session, vacancy) for vacancy in page],
                next_cursor=next_cursor,
            )

    def update(
        self,
        vacancy_id: UUID,
        *,
        title: str | None = None,
        description: str | None = None,
        status: Literal["open", "closed"] | None = None,
        expected_revision: int,
    ) -> VacancyRead:
        with self.factory() as session:
            vacancy = session.execute(
                select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
            ).scalar_one_or_none()
            if vacancy is None:
                raise NOT_FOUND
            if vacancy.revision != expected_revision:
                raise STALE
            changed = False
            if title is not None and title != vacancy.title:
                vacancy.title = title
                changed = True
            if description is not None and description != vacancy.description:
                vacancy.description = description
                vacancy.description_revision += 1
                changed = True
                session.execute(
                    update(SuggestionRun)
                    .where(SuggestionRun.vacancy_id == vacancy_id)
                    .values(stale=True, updated_at=datetime.now(UTC))
                )
            if status is not None and status != vacancy.status:
                vacancy.status = status
                changed = True
            if not changed:
                return self._read(session, vacancy)
            vacancy.revision += 1
            session.commit()
            return self._read(session, vacancy)

    def delete(self, vacancy_id: UUID) -> None:
        import app.jobs.registry  # noqa: F401
        from app.jobs.handlers.evaluate import KIND_APPLICATION_EVALUATE
        from app.jobs.handlers.suggestions import KIND_VACANCY_SUGGEST
        from app.jobs.handlers.work_evidence import KIND_WORK_EVIDENCE

        with self.factory() as session:
            vacancy = session.execute(
                select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
            ).scalar_one_or_none()
            if vacancy is None:
                raise NOT_FOUND

            session.scalars(
                select(Application)
                .where(Application.vacancy_id == vacancy_id)
                .order_by(Application.id)
                .with_for_update()
            ).all()

            ranking_run_ids = [
                str(run_id)
                for run_id in session.scalars(
                    select(RankingRun.id).where(RankingRun.vacancy_id == vacancy_id)
                ).all()
            ]
            job_filters = [
                and_(
                    Job.kind.in_([KIND_VACANCY_SUGGEST, KIND_APPLICATION_EVALUATE]),
                    Job.payload["vacancy_id"].astext == str(vacancy_id),
                )
            ]
            if ranking_run_ids:
                job_filters.append(
                    and_(
                        Job.kind == KIND_WORK_EVIDENCE,
                        Job.payload["run_id"].astext.in_(ranking_run_ids),
                    )
                )

            jobs_to_cancel = session.scalars(
                select(Job)
                .where(
                    Job.status.in_(["queued", "running"]),
                    or_(*job_filters),
                )
                .order_by(Job.id)
                .with_for_update()
            ).all()
            now = datetime.now(UTC)
            for job in jobs_to_cancel:
                job.status = "cancelled"
                job.lease_token = None
                job.lease_until = None
                job.safe_error = "vacancy_deleted"
                job.updated_at = now

            session.execute(
                text("SELECT set_config('app.cleanup_vacancy_id', :vacancy_id, true)"),
                {"vacancy_id": str(vacancy_id)},
            )
            vacancy.active_criteria_version_id = None
            session.flush()
            session.delete(vacancy)
            session.commit()

    def _lock_open(self, session: Session, vacancy_id: UUID, expected_revision: int) -> Vacancy:
        vacancy = session.scalar(
            select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
        )
        if vacancy is None:
            raise NOT_FOUND
        if vacancy.status != "open":
            raise CLOSED
        if vacancy.revision != expected_revision:
            raise STALE
        return vacancy

    def _write_draft(
        self, session: Session, vacancy: Vacancy, criteria: builtins.list[Criterion], *, allow_empty: bool = False,
    ) -> CriteriaVersion:
        payload = [] if allow_empty and not criteria else [
            criterion.model_dump(mode="json") for criterion in _validated(criteria)
        ]
        latest = session.scalar(
            select(CriteriaVersion)
            .where(CriteriaVersion.vacancy_id == vacancy.id)
            .order_by(CriteriaVersion.ordinal.desc())
            .limit(1)
            .with_for_update()
        )
        if latest is not None and latest.status == "draft":
            latest.criteria = payload
            latest.revision += 1
            return latest

        version = CriteriaVersion(
            vacancy_id=vacancy.id,
            ordinal=(latest.ordinal + 1) if latest is not None else 1,
            status="draft",
            revision=0,
            criteria=payload,
        )
        session.add(version)
        session.flush()
        return version

    def _approve_version(self, session: Session, vacancy: Vacancy, version: CriteriaVersion) -> None:
        version.status = "approved"
        version.approved_at = datetime.now(UTC)
        version.revision += 1
        vacancy.active_criteria_version_id = version.id
        vacancy.revision += 1
        invalidate_applications(session, vacancy_id=vacancy.id)

    def save_draft(
        self, vacancy_id: UUID, *, criteria: builtins.list[Criterion], expected_revision: int
    ) -> CriteriaRead:
        with self.factory() as session:
            vacancy = self._lock_open(session, vacancy_id, expected_revision)
            version = self._write_draft(session, vacancy, criteria, allow_empty=True)
            vacancy.revision += 1
            session.commit()
            return _criteria_read(version)

    def approve_editor(
        self, vacancy_id: UUID, *, criteria: builtins.list[Criterion], expected_revision: int
    ) -> CriteriaRead:
        with self.factory() as session:
            vacancy = self._lock_open(session, vacancy_id, expected_revision)
            version = self._write_draft(session, vacancy, criteria)
            self._approve_version(session, vacancy, version)
            session.commit()
            return _criteria_read(version)

    def approve(
        self, vacancy_id: UUID, version_id: UUID, *, expected_revision: int
    ) -> CriteriaRead:
        with self.factory() as session:
            vacancy = self._lock_open(session, vacancy_id, expected_revision)
            version = self._version(session, version_id, vacancy_id, lock=True)
            if version is None:
                raise AppError("not_found", 404, "Criteria version not found")
            if version.status != "draft":
                raise NOT_DRAFT
            _validated_stored(version.criteria)
            self._approve_version(session, vacancy, version)
            session.commit()
            return _criteria_read(version)
