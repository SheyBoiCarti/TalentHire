"""Evaluate semantic requirements and scoped durations for one applicant without DB locks."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.handlers.documents import _resolve_llm_provider
from app.jobs.handlers.index import _resolve_embedding_provider
from app.jobs.handlers.requirement_retrieval import load_evidence_sources, passage_search
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.applications.models import Application
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.ranking_models import RankingRun
from app.modules.evaluation.work_evidence import match_employment_scopes, search_work_evidence
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    ExperienceDurationCriterion,
    RequirementEvidenceCriterion,
    parse_stored_criteria,
)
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
    if (
        run is None
        or vacancy is None
        or vacancy.status != "open"
        or vacancy.active_criteria_version_id != run.criteria_version_id
    ):
        raise AppError("obsolete_input", 409, "Ranking criteria changed")

    app_id = UUID(lease.payload["application_id"])
    profile_id = UUID(lease.payload["profile_id"])
    row = session.execute(_inputs(vacancy.id).where(Application.id == app_id)).one_or_none()
    selected = RankingInputs(*row) if row else None
    profile = session.get(ProfileVersion, profile_id)
    if (
        selected is None
        or selected.profile_id != profile_id
        or selected.candidate_id != lease.candidate_id
        or profile is None
    ):
        raise AppError("obsolete_input", 409, "Applicant CV changed")

    setting = session.get(AISetting, 1)
    if setting is None or setting.llm_revision != lease.llm_revision or (
        lease.embedding_revision is not None
        and setting.embedding_revision != lease.embedding_revision
    ):
        raise AppError("stale_revision", 409, "AI settings changed")
    return run, profile, setting


def handle_work_evidence(lease: Lease, context: WorkerContext) -> None:
    with context.factory() as session:
        run, profile, setting = _current_inputs(session, lease)
        version = session.get_one(CriteriaVersion, run.criteria_version_id)
        criteria = parse_stored_criteria(version.criteria)
        req_criteria = [
            c for c in criteria if isinstance(c, RequirementEvidenceCriterion) and c.weight > 0
        ]
        scope_criteria = [
            c
            for c in criteria
            if isinstance(c, ExperienceDurationCriterion)
            and c.weight > 0
            and bool(c.evaluation_config.scope_description.strip())
        ]
        embedding_generation = (
            session.get(EmbeddingGeneration, setting.active_generation_id)
            if setting.active_generation_id is not None
            else None
        )
        if not setting.llm:
            raise AppError("ai_not_configured", 409, "A language model is required")

        candidate_attributes = [
            ReviewedAttributeRead.from_model(a)
            for a in session.scalars(
                select(ProfileAttribute)
                .where(ProfileAttribute.profile_version_id == profile.id)
                .order_by(ProfileAttribute.id.asc())
            )
        ]
        document_id = profile.document_id
        blocks, candidate_attributes = load_evidence_sources(session, document_id, candidate_attributes)
        vacancy_id = run.vacancy_id
        generation_id = embedding_generation.id if embedding_generation else None
        stored_llm = setting.llm
        stored_embedding = setting.embedding
        dimension = embedding_generation.dimension if embedding_generation is not None else 0

    llm = _resolve_llm_provider(context, stored_llm)
    evidence = {}
    if req_criteria and stored_embedding is not None and generation_id is not None:
        embedding = _resolve_embedding_provider(context, stored_embedding)
        evidence = search_work_evidence(
            req_criteria,
            blocks,
            embedding,
            llm,
            dimension,
            attributes=candidate_attributes,
            retrieve=passage_search(
                context.factory, document_id, vacancy_id, generation_id, dimension, embedding
            ),
        )
    experience_scopes = (
        match_employment_scopes(scope_criteria, candidate_attributes, blocks, llm)
        if scope_criteria
        else {}
    )

    def guard(session: Session) -> None:
        _current_inputs(session, lease)

    with context.factory.begin() as session:
        context.queue.publish(
            session,
            lease,
            guard,
            lambda _: {
                "evidence": {key: item.model_dump(mode="json") for key, item in evidence.items()},
                "experience_scopes": experience_scopes,
            },
        )


registry.register(KIND_WORK_EVIDENCE, handle_work_evidence)
