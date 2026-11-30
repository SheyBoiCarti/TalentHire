"""T017 worker handler for application evaluation jobs."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.time import utcnow
from app.errors import AppError
from app.jobs.handlers.documents import _resolve_llm_provider
from app.jobs.handlers.index import _resolve_embedding_provider
from app.jobs.handlers.requirement_retrieval import load_evidence_sources, passage_search
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.ranking_scoring import assess_grounded_criterion, ground_attributes
from app.modules.evaluation.scoring import (
    ALIAS_REVISION,
    RENDER_REVISION,
    RULE_VERSION,
    SCORING_VERSION,
    EvaluationInputs,
    WeightedResult,
    aggregate,
    compatibility_key,
    fingerprint,
)
from app.modules.evaluation.types import alternative_preference
from app.modules.evaluation.work_evidence import (
    assess_work_evidence,
    match_employment_scopes,
    search_work_evidence,
)
from app.modules.retrieval.models import EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.search import require_ready
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    ExperienceDurationCriterion,
    RequirementEvidenceCriterion,
    criterion_variants,
    parse_stored_criteria,
)
from app.modules.vacancies.models import CriteriaVersion, Vacancy

KIND_APPLICATION_EVALUATE = "application.evaluate"
DEFINED_KINDS.add(KIND_APPLICATION_EVALUATE)


def handle_application_evaluate(first: Any, second: Any) -> None:
    """Worker handler for application evaluation jobs."""
    if isinstance(first, Lease):
        lease: Lease = first
        ctx: Any = second
    else:
        ctx = first
        lease = second

    payload = lease.payload
    application_id = uuid.UUID(payload["application_id"])
    vacancy_id = uuid.UUID(payload["vacancy_id"])
    candidate_id = uuid.UUID(payload["candidate_id"])
    profile_id = uuid.UUID(payload["profile_id"])
    criteria_version_id = uuid.UUID(payload["criteria_version_id"])
    generation_id = uuid.UUID(payload["generation_id"]) if payload["generation_id"] else None
    as_of_date = date.fromisoformat(payload["as_of_date"])
    desired_input_revision = payload["desired_input_revision"]
    embedding_revision = lease.embedding_revision
    if embedding_revision is None:
        embedding_revision = payload.get("embedding_revision")

    # 1. Preflight read outside long transaction
    with ctx.factory() as session:
        setting = session.get(AISetting, 1)
        if (setting.active_generation_id if setting and setting.embedding else None) != generation_id:
            raise AppError("obsolete_input", 409, "Embedding generation changed")
        if (setting.embedding_revision if setting else None) != embedding_revision:
            raise AppError("obsolete_input", 409, "Embedding revision changed")

        cand = session.get(Candidate, candidate_id)
        if cand is None or cand.status == "deleting":
            raise AppError("candidate_deleting", 409, "Candidate is deleting")
        if cand.approved_profile_version_id != profile_id:
            raise AppError("obsolete_input", 409, "Approved profile changed")

        vac = session.get(Vacancy, vacancy_id)
        if vac is None or vac.status != "open":
            raise AppError("obsolete_input", 409, "Vacancy is not open")
        if vac.active_criteria_version_id != criteria_version_id:
            raise AppError("obsolete_input", 409, "Criteria version changed")

        app = session.get(Application, application_id)
        if app is None:
            raise AppError("application_not_found", 404, "Application not found")
        if app.desired_input_revision != desired_input_revision:
            raise AppError("obsolete_input", 409, "Application desired inputs changed")

        # Verify index readiness
        if generation_id is not None:
            require_ready(session, profile_id, generation_id)

        crit_ver = session.get(CriteriaVersion, criteria_version_id)
        if crit_ver is None or crit_ver.status != "approved":
            raise AppError("obsolete_input", 409, "Criteria version not approved")
        criteria = parse_stored_criteria(crit_ver.criteria)
        req_criteria = [
            c for c in criteria if isinstance(c, RequirementEvidenceCriterion) and c.weight > 0
        ]
        scoped_dur_criteria = [
            c
            for c in criteria
            if isinstance(c, ExperienceDurationCriterion)
            and c.weight > 0
            and bool(c.evaluation_config.scope_description.strip())
        ]
        uses_ai = bool(req_criteria or scoped_dur_criteria)
        if uses_ai and (setting.llm_revision if setting else None) != lease.llm_revision:
            raise AppError("stale_revision", 409, "Language model settings changed")

        prof_ver = session.get(ProfileVersion, profile_id)
        if prof_ver is None or prof_ver.status != "approved":
            raise AppError("obsolete_input", 409, "Profile is not approved")
        extraction_provenance = dict(prof_ver.provenance) if prof_ver.provenance else {}

        gen = session.get(EmbeddingGeneration, generation_id) if generation_id else None
        embedding_identity = gen.identity_hash if gen else None
        dimension = gen.dimension if gen else 0
        stored_llm = setting.llm if setting else None
        stored_embedding = setting.embedding if setting else None
        document_id = prof_ver.document_id
        # Load all candidate attributes for structured scans
        raw_attrs = session.scalars(
            select(ProfileAttribute)
            .where(ProfileAttribute.profile_version_id == profile_id)
            .order_by(ProfileAttribute.id.asc())
        ).all()
        blocks, candidate_attributes = load_evidence_sources(
            session, document_id, [ReviewedAttributeRead.from_model(a) for a in raw_attrs]
        )

    # 2. Build inputs and compute fingerprint
    inputs = EvaluationInputs(
        application_id=application_id,
        profile_version_id=profile_id,
        criteria_version_id=criteria_version_id,
        vacancy_id=vacancy_id,
        embedding_generation_id=generation_id,
        embedding_identity=embedding_identity,
        extraction_provenance=extraction_provenance,
        alias_revision=ALIAS_REVISION,
        render_revision=RENDER_REVISION,
        rule_version=RULE_VERSION,
        scoring_version=SCORING_VERSION,
        as_of_date=as_of_date,
        desired_input_revision=desired_input_revision,
        work_evidence_llm_revision=lease.llm_revision if uses_ai else None,
    )
    fp = fingerprint(inputs)
    comp_key = compatibility_key(inputs).model_dump(mode="json")
    inputs_dict = inputs.model_dump(mode="json", exclude_none=True)

    # 3. Retrieve evidence and evaluate criteria outside DB transaction
    weighted_results: list[WeightedResult] = []
    results_dict: dict[str, Any] = {}
    llm_provider = _resolve_llm_provider(ctx, stored_llm) if (uses_ai and stored_llm) else None
    evidence = {}
    if req_criteria and stored_embedding and generation_id is not None and llm_provider is not None:
        embedding = _resolve_embedding_provider(ctx, stored_embedding)
        evidence = search_work_evidence(
            req_criteria,
            blocks,
            embedding,
            llm_provider,
            dimension,
            attributes=candidate_attributes,
            retrieve=passage_search(
                ctx.factory, document_id, vacancy_id, generation_id, dimension, embedding
            ),
        )
    experience_scopes = (
        match_employment_scopes(scoped_dur_criteria, candidate_attributes, blocks, llm_provider)
        if scoped_dur_criteria and llm_provider is not None
        else None
    )

    grounded = ground_attributes(candidate_attributes, blocks)
    by_id = {str(attr.id): attr for attr in grounded}
    for c in criteria:
        if isinstance(c, RequirementEvidenceCriterion):
            r, citations = assess_work_evidence(evidence.get(str(c.id)), blocks)
        else:
            scope_matches = experience_scopes.get(str(c.id)) if experience_scopes is not None else None
            r, citations = max(
                (
                    assess_grounded_criterion(
                        variant,
                        grounded,
                        candidate_attributes,
                        by_id,
                        blocks,
                        as_of_date,
                        require_confirmation=True,
                        scope_matches=scope_matches,
                    )
                    for variant in criterion_variants(c)
                ),
                key=lambda outcome: alternative_preference(outcome[0]),
            )
        if citations:
            r = replace(r, facts={**r.facts, "citations": [span.model_dump() for span in citations]})

        weighted_results.append(WeightedResult(priority=c.priority, weight=c.weight, result=r))
        results_dict[str(c.id)] = {
            "criterion_id": str(c.id),
            "name": c.name,
            "evaluation_strategy": c.evaluation_strategy,
            "priority": c.priority,
            "weight": c.weight,
            "state": r.state,
            "points": r.points,
            "reasons": list(r.reasons),
            "evidence_ids": list(r.evidence_ids),
            "facts": r.facts,
        }

    # 4. Compute metrics
    metrics = aggregate(weighted_results)
    metrics_dict = metrics.to_dict()

    # 5. Atomic publication using queue.publish under strict lock order
    def guard(session: Session) -> None:
        # Settings singleton -> vacancy -> candidate -> application -> profile
        setting_row = session.execute(
            select(AISetting).where(AISetting.id == 1).with_for_update()
        ).scalar_one_or_none()
        if (setting_row.active_generation_id if setting_row and setting_row.embedding else None) != generation_id:
            raise AppError("obsolete_input", 409, "Embedding generation changed")
        if (setting_row.embedding_revision if setting_row else None) != embedding_revision:
            raise AppError("obsolete_input", 409, "Embedding revision changed")
        if uses_ai and (setting_row.llm_revision if setting_row else None) != lease.llm_revision:
            raise AppError("stale_revision", 409, "Language model settings changed")

        vac_row = session.execute(
            select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
        ).scalar_one_or_none()
        if vac_row is None or vac_row.status != "open":
            raise AppError("obsolete_input", 409, "Vacancy is not open")
        if vac_row.active_criteria_version_id != criteria_version_id:
            raise AppError("obsolete_input", 409, "Criteria version changed")

        cand_row = session.execute(
            select(Candidate).where(Candidate.id == candidate_id).with_for_update()
        ).scalar_one_or_none()
        if cand_row is None or cand_row.status == "deleting":
            raise AppError("candidate_deleting", 409, "Candidate is deleting")
        if cand_row.approved_profile_version_id != profile_id:
            raise AppError("obsolete_input", 409, "Approved profile changed")

        app_row = session.execute(
            select(Application).where(Application.id == application_id).with_for_update()
        ).scalar_one_or_none()
        if app_row is None:
            raise AppError("application_not_found", 404, "Application not found")
        if app_row.desired_input_revision != desired_input_revision:
            raise AppError("obsolete_input", 409, "Application desired inputs changed")

        prof_row = session.execute(
            select(ProfileVersion).where(ProfileVersion.id == profile_id).with_for_update()
        ).scalar_one_or_none()
        if prof_row is None or prof_row.status != "approved":
            raise AppError("obsolete_input", 409, "Profile is not approved")

        if generation_id is not None:
            index = session.get(ProfileIndex, (profile_id, generation_id))
            if index is None or index.state != "ready":
                raise AppError("obsolete_input", 409, "Profile index is not ready")

    def write(session: Session) -> dict[str, Any]:
        existing_eval = session.scalar(
            select(Evaluation).where(Evaluation.fingerprint == fp)
        )
        if existing_eval is None:
            new_eval = Evaluation(
                id=uuid.uuid4(),
                application_id=application_id,
                profile_version_id=profile_id,
                criteria_version_id=criteria_version_id,
                embedding_generation_id=generation_id,
                fingerprint=fp,
                compatibility_key=comp_key,
                as_of_date=as_of_date,
                inputs=inputs_dict,
                results=results_dict,
                metrics=metrics_dict,
                created_at=utcnow(),
            )
            session.add(new_eval)
            session.flush()
            eval_id = new_eval.id
        else:
            eval_id = existing_eval.id

        app_row = session.scalar(
            select(Application).where(Application.id == application_id).with_for_update()
        )
        if app_row is not None:
            app_row.current_evaluation_id = eval_id
            session.flush()

        return {
            "evaluation_id": str(eval_id),
            "fingerprint": fp,
            "application_id": str(application_id),
        }

    with ctx.factory.begin() as session:
        ctx.queue.publish(session, lease, guard, write)


registry.register(KIND_APPLICATION_EVALUATE, handle_application_evaluate)
