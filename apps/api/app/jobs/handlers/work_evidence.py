"""Evaluate semantic work criteria for one applicant without holding database locks."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.handlers.documents import _resolve_llm_provider
from app.jobs.handlers.index import _resolve_embedding_provider
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.applications.models import Application
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.documents.models import SourceBlock
from app.modules.evaluation.ranking_models import RankingRun
from app.modules.evaluation.work_evidence import search_work_evidence
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import CriterionSet, WorkEvidenceCriterion
from app.modules.vacancies.models import CriteriaVersion, Vacancy

if TYPE_CHECKING:
    from app.jobs.worker import WorkerContext

KIND_WORK_EVIDENCE = "ranking.work_evidence"
DEFINED_KINDS.add(KIND_WORK_EVIDENCE)


def work_evidence_job_key(run_id: UUID, application_id: UUID, profile_id: UUID) -> str:
    return f"{run_id}:{application_id}:{profile_id}"


def _current_inputs(session: Session, lease: Lease) -> tuple[RankingRun, ProfileVersion, AISetting]:
    from app.modules.evaluation.ranking import RankingInputs, _inputs

    run = session.get(RankingRun, UUID(lease.payload["run_id"]))
    vacancy = session.get(Vacancy, run.vacancy_id) if run else None
    if run is None or vacancy is None or vacancy.status != "open" or (
        vacancy.active_criteria_version_id != run.criteria_version_id
    ):
        raise AppError("obsolete_input", 409, "Ranking criteria changed")

    app_id = UUID(lease.payload["application_id"])
    profile_id = UUID(lease.payload["profile_id"])
    row = session.execute(_inputs(vacancy.id).where(Application.id == app_id)).one_or_none()
    selected = RankingInputs(*row) if row else None
    profile = session.get(ProfileVersion, profile_id)
    if selected is None or selected.profile_id != profile_id or selected.candidate_id != lease.candidate_id or profile is None:
        raise AppError("obsolete_input", 409, "Applicant CV changed")

    setting = session.get(AISetting, 1)
    if setting is None or setting.llm_revision != lease.llm_revision or (
        setting.embedding_revision != lease.embedding_revision
    ):
        raise AppError("stale_revision", 409, "AI settings changed")
    return run, profile, setting


def handle_work_evidence(lease: Lease, context: WorkerContext) -> None:
    with context.factory() as session:
        run, profile, setting = _current_inputs(session, lease)
        embedding_generation = session.get(EmbeddingGeneration, setting.active_generation_id) if (
            setting.active_generation_id is not None
        ) else None
        if not setting.llm or not setting.embedding or embedding_generation is None:
            raise AppError("ai_not_configured", 409, "Language and embedding models are required")
        version = session.get_one(CriteriaVersion, run.criteria_version_id)
        criteria = [c for c in CriterionSet.model_validate({"criteria": version.criteria}).criteria
                    if isinstance(c, WorkEvidenceCriterion) and c.weight > 0]
        blocks = {
            anchor: body for anchor, body in session.execute(
                select(SourceBlock.anchor, SourceBlock.text)
                .where(SourceBlock.document_id == profile.document_id)
                .order_by(SourceBlock.ordinal)
            )
        }
        stored_llm = setting.llm
        stored_embedding = setting.embedding
        dimension = embedding_generation.dimension

    embedding = _resolve_embedding_provider(context, stored_embedding)
    llm = _resolve_llm_provider(context, stored_llm)
    evidence = search_work_evidence(criteria, blocks, embedding, llm, dimension)

    def guard(session: Session) -> None:
        _current_inputs(session, lease)

    with context.factory.begin() as session:
        context.queue.publish(
            session, lease, guard,
            lambda _: {"evidence": {key: item.model_dump(mode="json") for key, item in evidence.items()}},
        )


registry.register(KIND_WORK_EVIDENCE, handle_work_evidence)
