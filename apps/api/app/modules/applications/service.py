"""T007 attach/list with an explicit active candidate, never name matching."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.common.time import utcnow
from app.errors import AppError
from app.jobs.models import Job
from app.jobs.schemas import JobRead
from app.modules.applications.models import Application, ReviewAction
from app.modules.applications.schemas import ApplicationList, ApplicationRead, ReviewSummary
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.candidates.service import require_active
from app.modules.documents.models import Document
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.schemas import EvaluationRead
from app.modules.evaluation.scoring import RULE_VERSION
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.vacancies.models import Vacancy
from app.pagination import paginate_query


def vacancy_missing_error() -> AppError:
    return AppError("not_found", 404, "Vacancy not found")


def vacancy_closed_error() -> AppError:
    return AppError("vacancy_closed", 409, "Closed vacancies cannot accept applications")


# Backward compatibility references
VACANCY_MISSING = vacancy_missing_error()
VACANCY_CLOSED = vacancy_closed_error()


def _read_batch(session: Session, applications: Sequence[Application]) -> list[ApplicationRead]:
    if not applications:
        return []

    candidate_ids = {app.candidate_id for app in applications}
    app_ids = {app.id for app in applications}
    evaluation_ids = {
        app.current_evaluation_id
        for app in applications
        if app.current_evaluation_id is not None
    }

    # 1. AISetting (single query for the batch)
    setting = session.get(AISetting, 1)
    active_gen_id = setting.active_generation_id if setting else None

    # 2. Bulk load Candidates
    candidates = session.scalars(
        select(Candidate).where(Candidate.id.in_(candidate_ids))
    ).all()
    candidate_map: dict[UUID, Candidate] = {c.id: c for c in candidates}

    # 3. Bulk load ProfileVersions for candidates without approved profile
    candidates_needing_pv = [
        c.id for c in candidates if c.approved_profile_version_id is None
    ]
    latest_pv_by_candidate: dict[UUID, ProfileVersion] = {}
    if candidates_needing_pv:
        pvs = session.scalars(
            select(ProfileVersion)
            .where(ProfileVersion.candidate_id.in_(candidates_needing_pv))
            .order_by(ProfileVersion.candidate_id, ProfileVersion.ordinal.desc())
        ).all()
        for pv in pvs:
            if pv.candidate_id not in latest_pv_by_candidate:
                latest_pv_by_candidate[pv.candidate_id] = pv

    # 4. Bulk load ProfileIndex for approved profile versions
    approved_pv_ids = {
        c.approved_profile_version_id
        for c in candidates
        if c.approved_profile_version_id is not None
    }
    profile_index_map: dict[UUID, ProfileIndex] = {}
    if active_gen_id is not None and approved_pv_ids:
        indices = session.scalars(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id.in_(approved_pv_ids),
                ProfileIndex.generation_id == active_gen_id,
            )
        ).all()
        profile_index_map = {idx.profile_version_id: idx for idx in indices}

    # 5. Bulk load Evaluations
    current_by_app: dict[UUID, Evaluation] = {}
    if evaluation_ids:
        revisions = {app.id: app.desired_input_revision for app in applications}
        current = session.scalars(
            select(Evaluation).where(
                Evaluation.id.in_(evaluation_ids),
                Evaluation.embedding_generation_id == active_gen_id,
                Evaluation.compatibility_key["rule_version"].astext == RULE_VERSION,
            )
        )
        current_by_app = {
            e.application_id: e
            for e in current
            if revisions[e.application_id] == e.inputs.get("desired_input_revision")
            and (
                e.inputs.get("work_evidence_llm_revision") is None
                or (setting and setting.llm_revision == e.inputs["work_evidence_llm_revision"])
            )
        }
    latest_history = session.scalars(
        select(Evaluation)
        .where(
            Evaluation.application_id.in_(app_ids),
            Evaluation.id.not_in([e.id for e in current_by_app.values()]),
        )
        .ext(distinct_on(Evaluation.application_id))
        .order_by(Evaluation.application_id, Evaluation.created_at.desc(), Evaluation.id.desc())
    )
    history_by_app = {e.application_id: e for e in latest_history}

    # 6. Bulk load Jobs
    app_id_strs = [str(aid) for aid in app_ids]
    job_conds = []
    if candidate_ids:
        job_conds.append(Job.candidate_id.in_(candidate_ids))
    if app_id_strs:
        job_conds.append(Job.payload["application_id"].astext.in_(app_id_strs))

    jobs: list[Job] = []
    if job_conds:
        jobs = list(
            session.scalars(
                select(Job)
                .where(or_(*job_conds))
                .order_by(Job.created_at.desc(), Job.id.desc())
            )
        )

    # 7. Bulk load ReviewActions
    actions = list(
        session.scalars(
            select(ReviewAction)
            .where(ReviewAction.application_id.in_(app_ids))
            .order_by(ReviewAction.created_at.desc(), ReviewAction.id.desc())
        )
    )
    actions_by_app: dict[UUID, list[ReviewAction]] = defaultdict(list)
    for a in actions:
        actions_by_app[a.application_id].append(a)

    # 8. Assemble ApplicationRead models in-memory
    results: list[ApplicationRead] = []
    for application in applications:
        candidate = candidate_map.get(application.candidate_id)
        display_name = candidate.display_name if candidate else ""
        approved_pv_id = candidate.approved_profile_version_id if candidate else None

        profile_id: UUID | None = None
        indexed_evidence_count: int | None = None
        profile_status: str = "missing"
        index_status: str = "unconfigured" if active_gen_id is None else "unindexed"

        if approved_pv_id is not None:
            profile_id = approved_pv_id
            profile_status = "approved"
            if active_gen_id is not None:
                idx = profile_index_map.get(profile_id)
                if idx is not None:
                    index_status = idx.state
                    if idx.state == "ready":
                        indexed_evidence_count = idx.expected_count
                else:
                    index_status = "unindexed"
            else:
                index_status = "unconfigured"
        elif candidate is not None:
            latest_pv = latest_pv_by_candidate.get(candidate.id)
            if latest_pv is not None:
                profile_id = latest_pv.id
                profile_status = latest_pv.status
            else:
                profile_id = None
                profile_status = "missing"
            index_status = "unconfigured" if active_gen_id is None else "unindexed"

        current_evaluation = current_by_app.get(application.id)
        historical_evaluation = history_by_app.get(application.id)

        # Match latest job for this application
        app_id_str = str(application.id)
        latest_job_row: Job | None = None
        for job_row in jobs:
            job_app_id = (
                job_row.payload.get("application_id")
                if isinstance(job_row.payload, dict)
                else None
            )
            job_app_id_str = str(job_app_id) if job_app_id is not None else None
            if job_app_id_str == app_id_str:
                latest_job_row = job_row
                break
            if job_row.candidate_id == application.candidate_id and (
                job_app_id_str is None or job_app_id_str == app_id_str
            ):
                latest_job_row = job_row
                break

        latest_job = (
            JobRead(
                id=latest_job_row.id,
                kind=latest_job_row.kind,
                status=cast(
                    Literal["queued", "running", "succeeded", "failed", "cancelled"],
                    latest_job_row.status,
                ),
                attempt=latest_job_row.attempt,
                available_at=latest_job_row.available_at,
                safe_error=latest_job_row.safe_error,
                result=latest_job_row.result,
            )
            if latest_job_row is not None
            else None
        )

        app_actions = actions_by_app.get(application.id, [])
        review_summary: ReviewSummary | None = None
        if app_actions:
            shortlisted_val: bool | None = None
            for a in app_actions:
                if a.shortlisted is not None:
                    shortlisted_val = a.shortlisted
                    break

            latest_note: str | None = None
            for a in app_actions:
                if a.note:
                    latest_note = a.note
                    break

            latest_reason: str | None = None
            for a in app_actions:
                if a.reason:
                    latest_reason = a.reason
                    break

            review_summary = ReviewSummary(
                shortlisted=shortlisted_val,
                latest_note=latest_note,
                latest_reason=latest_reason,
                updated_at=app_actions[0].created_at,
            )

        results.append(
            ApplicationRead(
                id=application.id,
                vacancy_id=application.vacancy_id,
                candidate_id=application.candidate_id,
                revision=application.revision,
                desired_input_revision=application.desired_input_revision,
                current_evaluation_id=current_evaluation.id if current_evaluation else None,
                candidate_display_name=display_name,
                profile_id=profile_id,
                profile_status=profile_status,
                index_status=index_status,
                indexed_evidence_count=indexed_evidence_count,
                current_evaluation=(
                    EvaluationRead.from_model(current_evaluation, current=True)
                    if current_evaluation else None
                ),
                latest_historical_evaluation=(
                    EvaluationRead.from_model(historical_evaluation, current=False)
                    if historical_evaluation else None
                ),
                latest_job=latest_job,
                review_summary=review_summary,
                created_at=application.created_at,
            )
        )

    return results


def _read(session: Session, application: Application) -> ApplicationRead:
    return _read_batch(session, [application])[0]


class ApplicationService:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    @staticmethod
    def _lock_open_vacancy(session: Session, vacancy_id: UUID) -> None:
        vacancy = session.execute(
            select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
        ).scalar_one_or_none()
        if vacancy is None:
            raise vacancy_missing_error()
        if vacancy.status != "open":
            raise vacancy_closed_error()

    def create_and_attach(self, vacancy_id: UUID, display_name: str) -> ApplicationRead:
        with self.factory() as session:
            self._lock_open_vacancy(session, vacancy_id)
            candidate = Candidate(display_name=display_name, status="active", revision=0)
            session.add(candidate)
            session.flush()
            application = Application(vacancy_id=vacancy_id, candidate_id=candidate.id)
            session.add(application)
            session.flush()
            result = _read(session, application)
            session.commit()
            return result

    def attach_result(self, vacancy_id: UUID, candidate_id: UUID) -> tuple[ApplicationRead, bool]:
        """Attach idempotently; the flag distinguishes HTTP 201 from 200."""
        with self.factory() as session:
            self._lock_open_vacancy(session, vacancy_id)
            require_active(session, candidate_id, lock=True)
            document_id = session.scalar(select(Document.id).where(Document.candidate_id == candidate_id)
                                         .order_by(Document.created_at.desc(), Document.id.desc()).limit(1))
            inserted_id = session.execute(
                pg_insert(Application)
                .values(
                    id=uuid.uuid4(),
                    vacancy_id=vacancy_id,
                    candidate_id=candidate_id,
                    revision=0,
                    desired_input_revision=0,
                    cv_document_id=document_id,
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
                created = application.removed_at is not None
                if created:
                    application.removed_at = None
                    application.revision += 1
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

    def remove(self, vacancy_id: UUID, application_id: UUID) -> None:
        with self.factory() as session:
            vacancy = session.get(Vacancy, vacancy_id, with_for_update=True)
            if vacancy is None:
                raise vacancy_missing_error()
            application = session.scalar(select(Application).where(
                Application.vacancy_id == vacancy_id, Application.id == application_id,
            ).with_for_update())
            if application is None:
                raise AppError("not_found", 404, "Application not found")
            if application.removed_at is None:
                application.removed_at = utcnow()
                application.current_evaluation_id = None
                application.desired_input_revision += 1
                application.revision += 1
                session.commit()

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
                    Application.removed_at.is_(None),
                    Candidate.status == "active",
                )
            )
            page, next_cursor = paginate_query(
                session=session,
                statement=statement,
                created_at_col=Application.created_at,
                id_col=Application.id,
                cursor=cursor,
                limit=limit,
            )
            return ApplicationList(
                items=_read_batch(session, page),
                next_cursor=next_cursor,
            )
