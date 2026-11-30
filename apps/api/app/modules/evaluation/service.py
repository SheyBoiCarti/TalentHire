"""T017 evaluation service: requests, batch receipts, and snapshots."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import SessionLocal, get_session
from app.errors import AppError
from app.jobs.handlers.evaluate import KIND_APPLICATION_EVALUATE
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.schemas import (
    EvaluateReceipt,
    EvaluationRead,
)
from app.modules.evaluation.scoring import (
    ALIAS_REVISION,
    RENDER_REVISION,
    RULE_VERSION,
    SCORING_VERSION,
    EvaluationInputs,
    fingerprint,
)
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.retrieval.search import require_ready
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    ExperienceDurationCriterion,
    RequirementEvidenceCriterion,
    parse_stored_criteria,
)
from app.modules.vacancies.models import CriteriaVersion, Vacancy


class EvaluationService:
    """Manages evaluation requests, fingerprint caching, and snapshot retrieval."""

    def __init__(self, factory: Any, queue: Queue) -> None:
        self.factory = factory
        self.queue = queue

    def request(
        self,
        application_id: UUID,
        as_of_date: date | None = None,
        *,
        vacancy_id: UUID | None = None,
    ) -> JobRead | EvaluationRead:
        """Request evaluation for an application.

        Returns existing EvaluationRead (200) if matching snapshot exists,
        or enqueues an evaluation job and returns JobRead (202).
        """
        as_of = as_of_date or datetime.now(UTC).date()

        with self.factory.begin() as session:
            # Settings singleton -> vacancy -> candidate -> application
            setting = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            app_meta = session.execute(
                select(Application.vacancy_id, Application.candidate_id).where(
                    Application.id == application_id, Application.removed_at.is_(None)
                )
            ).first()
            if app_meta is None or (vacancy_id is not None and app_meta.vacancy_id != vacancy_id):
                raise AppError("application_not_found", 404, "Application not found")
            vac_id, cand_id = app_meta

            vac = session.execute(
                select(Vacancy).where(Vacancy.id == vac_id).with_for_update()
            ).scalar_one_or_none()
            if vac is None or vac.status != "open":
                raise AppError("vacancy_closed", 409, "Vacancy is not open")
            if vac.active_criteria_version_id is None:
                raise AppError("no_approved_criteria", 409, "Vacancy has no approved criteria")

            cand = session.execute(
                select(Candidate).where(Candidate.id == cand_id).with_for_update()
            ).scalar_one_or_none()
            if cand is None:
                raise AppError("candidate_not_found", 404, "Candidate not found")
            if cand.status == "deleting":
                raise AppError("candidate_deleting", 409, "Candidate is being deleted")
            if cand.approved_profile_version_id is None:
                raise AppError("no_approved_profile", 409, "Candidate has no approved profile")

            app = session.execute(
                select(Application)
                .where(Application.id == application_id, Application.vacancy_id == vac_id, Application.removed_at.is_(None))
                .with_for_update()
            ).scalar_one_or_none()
            if app is None:
                raise AppError("application_not_found", 404, "Application not found")

            generation_id = setting.active_generation_id if setting and setting.embedding else None
            embedding_revision = setting.embedding_revision if setting else None
            if generation_id is not None:
                require_ready(session, cand.approved_profile_version_id, generation_id)

            prof_ver = session.get(ProfileVersion, cand.approved_profile_version_id)
            if prof_ver is None:
                raise AppError("no_approved_profile", 409, "Approved profile version not found")

            gen = session.get(EmbeddingGeneration, generation_id) if generation_id else None

            active = session.get_one(CriteriaVersion, vac.active_criteria_version_id)
            parsed_criteria = parse_stored_criteria(active.criteria)
            uses_work_evidence = any(
                (
                    isinstance(criterion, RequirementEvidenceCriterion)
                    or (
                        isinstance(criterion, ExperienceDurationCriterion)
                        and bool(criterion.evaluation_config.scope_description.strip())
                    )
                )
                and criterion.weight > 0
                for criterion in parsed_criteria
            )
            inputs = EvaluationInputs(
                application_id=app.id,
                profile_version_id=cand.approved_profile_version_id,
                criteria_version_id=vac.active_criteria_version_id,
                vacancy_id=vac.id,
                embedding_generation_id=generation_id,
                embedding_identity=gen.identity_hash if gen else None,
                extraction_provenance=dict(prof_ver.provenance) if prof_ver.provenance else {},
                alias_revision=ALIAS_REVISION,
                render_revision=RENDER_REVISION,
                rule_version=RULE_VERSION,
                scoring_version=SCORING_VERSION,
                as_of_date=as_of,
                desired_input_revision=app.desired_input_revision,
                work_evidence_llm_revision=setting.llm_revision if uses_work_evidence and setting else None,
            )
            fp = fingerprint(inputs)

            # Check for existing snapshot with matching fingerprint
            existing = session.scalar(
                select(Evaluation).where(Evaluation.fingerprint == fp)
            )
            if existing is not None:
                if app.current_evaluation_id != existing.id:
                    app.current_evaluation_id = existing.id
                    session.flush()
                return EvaluationRead.from_model(existing, current=True)

            payload: dict[str, Any] = {
                "application_id": str(app.id),
                "vacancy_id": str(vac.id),
                "candidate_id": str(cand.id),
                "profile_id": str(cand.approved_profile_version_id),
                "criteria_version_id": str(vac.active_criteria_version_id),
                "generation_id": str(generation_id) if generation_id else None,
                "as_of_date": as_of.isoformat(),
                "desired_input_revision": app.desired_input_revision,
                "embedding_revision": embedding_revision,
            }

            job = self.queue.enqueue(
                session,
                kind=KIND_APPLICATION_EVALUATE,
                payload=payload,
                key=f"{fp}:{embedding_revision}",
                candidate_id=cand.id,
                llm_revision=inputs.work_evidence_llm_revision,
                embedding_revision=embedding_revision,
                desired_input_revision=app.desired_input_revision,
            )
            return job

    def request_batch(
        self,
        vacancy_id: UUID,
        application_ids: list[UUID],
        as_of_date: date | None = None,
    ) -> list[EvaluateReceipt]:
        """Request evaluations for multiple applications (maximum 100)."""
        if len(application_ids) > 100:
            raise AppError("invalid_parameter", 422, "Maximum 100 applications per batch")
        with self.factory() as session:
            if session.get(Vacancy, vacancy_id) is None:
                raise AppError("not_found", 404, "Vacancy not found")

        receipts: list[EvaluateReceipt] = []
        for app_id in application_ids:
            try:
                res = self.request(app_id, as_of_date=as_of_date, vacancy_id=vacancy_id)
                if isinstance(res, JobRead):
                    receipts.append(
                        EvaluateReceipt(application_id=app_id, status="queued", job_id=res.id)
                    )
                else:
                    receipts.append(
                        EvaluateReceipt(
                            application_id=app_id, status="completed", evaluation_id=res.id
                        )
                    )
            except AppError as e:
                receipts.append(
                    EvaluateReceipt(application_id=app_id, status="rejected", error=e.code)
                )
        return receipts

    def get(self, evaluation_id: UUID) -> EvaluationRead:
        """Get evaluation snapshot by ID with dynamic current flag."""
        with self.factory() as session:
            eval_row = session.get(Evaluation, evaluation_id)
            if eval_row is None:
                raise AppError("evaluation_not_found", 404, "Evaluation not found")

            app = session.get(Application, eval_row.application_id)
            if app is None or app.removed_at is not None:
                raise AppError("application_not_found", 404, "Application not found")

            cand = session.get(Candidate, app.candidate_id)
            if cand is None or cand.status == "deleting":
                raise AppError("candidate_not_found", 404, "Candidate not found")

            setting = session.get(AISetting, 1)
            llm_revision = eval_row.inputs.get("work_evidence_llm_revision")
            is_current = (
                app.current_evaluation_id == eval_row.id
                and app.desired_input_revision == eval_row.inputs.get("desired_input_revision")
                and eval_row.compatibility_key.get("rule_version") == RULE_VERSION
                and eval_row.embedding_generation_id
                == (setting.active_generation_id if setting and setting.embedding else None)
                and (llm_revision is None or (setting is not None and setting.llm_revision == llm_revision))
            )
            return EvaluationRead.from_model(eval_row, current=is_current)


def get_evaluation_service(
    session: Annotated[Session, Depends(get_session)],
) -> EvaluationService:
    bind = session.get_bind()
    factory = sessionmaker(bind, expire_on_commit=False) if bind is not None else SessionLocal
    return EvaluationService(factory, Queue(factory, registry))
