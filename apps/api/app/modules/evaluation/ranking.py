"""Advance and serve full-vacancy rankings using existing extraction output."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Select, String, cast, func, null, select, text, true
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, sessionmaker

from app.common.time import utcnow
from app.errors import AppError
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.modules.applications.models import Application, ReviewAction
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.models import CVUploadBatch, CVUploadReceipt, Document, SourceBlock
from app.modules.documents.schemas import SourceBlockDTO
from app.modules.evaluation.duration import Relevance
from app.modules.evaluation.ranking_models import RankingResult, RankingRun
from app.modules.evaluation.ranking_schemas import (
    MatchDetail,
    MatchDocument,
    MatchStatus,
    RankedApplicant,
    RankedCriterion,
    RankingCounts,
    RankingPage,
    RankingState,
    RejectedUpload,
)
from app.modules.evaluation.ranking_scoring import RANKING_VERSION, evaluate_cv
from app.modules.evaluation.work_evidence import (
    EXPERIENCE_SCOPE_REVISION,
    WORK_EVIDENCE_REVISION,
    WorkEvidenceResult,
)
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    Criterion,
    ExperienceDurationCriterion,
    RequirementEvidenceCriterion,
    parse_stored_criteria,
)
from app.modules.vacancies.models import CriteriaVersion, Vacancy

RANKING_BATCH_SIZE = 32
FILE_ERROR_CODES = frozenset({
    "encrypted_pdf",
    "page_limit_exceeded",
    "empty_document",
    "character_limit_exceeded",
    "corrupted_document",
    "parser_timeout",
    "parser_failed",
    "input_too_large",
})


@dataclass
class RankingInputs:
    app_id: UUID
    candidate_id: UUID
    name: str
    document_id: UUID | None
    filename: str | None
    profile_id: UUID | None
    job_id: UUID | None
    job_status: str | None
    error: str | None
    shortlisted: bool
    latest_note: str | None

    def state(self, *, active: bool, scored: bool, score: Decimal | None) -> RankingState:
        if self.document_id is None:
            return "no_cv"
        if self.job_status in {"queued", "running"}:
            return "processing"
        if self.profile_id is None:
            if self.error and self.error not in FILE_ERROR_CODES:
                return "extraction_failed"
            return "needs_file"
        if not active:
            return "awaiting_criteria"
        if not scored:
            return "processing"
        return "ranked" if score is not None else "insufficient"


def _inputs(vacancy_id: UUID, *, include_notes: bool = False) -> Select[Any]:
    fallback_doc = (
        select(Document.id)
        .where(Document.candidate_id == Application.candidate_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(1)
        .correlate(Application)
        .scalar_subquery()
    )
    latest_profile = (
        select(ProfileVersion.id, ProfileVersion.pending_display_name)
        .where(
            ProfileVersion.document_id == Document.id, ProfileVersion.candidate_id == Candidate.id
        )
        .order_by(ProfileVersion.ordinal.desc())
        .limit(1)
        .lateral()
    )
    latest_job = (
        select(Job.id, Job.status, Job.safe_error)
        .where(
            Job.kind == "document.extract",
            Job.payload["document_id"].astext == cast(Document.id, String),
        )
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(1)
        .lateral()
    )
    shortlist = (
        select(ReviewAction.shortlisted)
        .where(ReviewAction.application_id == Application.id, ReviewAction.shortlisted.is_not(None))
        .order_by(ReviewAction.created_at.desc(), ReviewAction.id.desc())
        .limit(1)
        .correlate(Application)
        .scalar_subquery()
    )
    note = (
        (
            select(func.left(ReviewAction.note, 250))
            .where(ReviewAction.application_id == Application.id, ReviewAction.note != "")
            .order_by(ReviewAction.created_at.desc(), ReviewAction.id.desc())
            .limit(1)
            .correlate(Application)
            .scalar_subquery()
        )
        if include_notes
        else null()
    )
    return (
        select(
            Application.id,
            Candidate.id,
            func.coalesce(latest_profile.c.pending_display_name, Candidate.display_name),
            Document.id,
            Document.safe_filename,
            latest_profile.c.id,
            latest_job.c.id,
            latest_job.c.status,
            latest_job.c.safe_error,
            func.coalesce(shortlist, False),
            note,
        )
        .select_from(Application)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .outerjoin(Document, Document.id == func.coalesce(Application.cv_document_id, fallback_doc))
        .outerjoin(latest_profile, true())
        .outerjoin(latest_job, true())
        .where(
            Application.vacancy_id == vacancy_id,
            Application.removed_at.is_(None),
            Candidate.status == "active",
        )
    )


def _target(session: Session, vacancy: Vacancy, scoring_version: str) -> RankingRun | None:
    if vacancy.active_criteria_version_id is None:
        return None
    return session.scalar(
        select(RankingRun).where(
            RankingRun.criteria_version_id == vacancy.active_criteria_version_id,
            RankingRun.scoring_version == scoring_version,
        )
    )


def _published(session: Session, vacancy: Vacancy) -> RankingRun | None:
    return session.scalar(
        select(RankingRun)
        .where(RankingRun.vacancy_id == vacancy.id, RankingRun.published_at.is_not(None))
        .order_by(RankingRun.published_at.desc(), RankingRun.id.desc())
        .limit(1)
    )


def _source_map(blocks: list[SourceBlock]) -> dict[str, str]:
    # Historical citations may use the source block UUID.
    return {**{b.anchor: b.text for b in blocks}, **{str(b.id): b.text for b in blocks}}


def _ranking_configuration(
    session: Session, vacancy: Vacancy
) -> tuple[list[Criterion], AISetting | None, str, bool, bool]:
    if vacancy.active_criteria_version_id is None:
        return [], None, RANKING_VERSION, False, False
    version = session.get_one(CriteriaVersion, vacancy.active_criteria_version_id)
    criteria = parse_stored_criteria(version.criteria)
    needs_req = any(
        isinstance(c, RequirementEvidenceCriterion) and c.weight > 0 for c in criteria
    )
    needs_scope = any(
        isinstance(c, ExperienceDurationCriterion)
        and c.weight > 0
        and bool(c.evaluation_config.scope_description.strip())
        for c in criteria
    )
    if not (needs_req or needs_scope):
        return criteria, None, RANKING_VERSION, False, False
    setting = session.get(AISetting, 1)
    revisions = f"{setting.llm_revision}:{setting.embedding_revision}" if setting else "0:0"
    return (
        criteria,
        setting,
        f"{RANKING_VERSION}:{WORK_EVIDENCE_REVISION}:{EXPERIENCE_SCOPE_REVISION}:{revisions}",
        needs_req,
        needs_scope,
    )


def _advance(session: Session, vacancy: Vacancy, queue: Queue) -> bool:
    criteria_id = vacancy.active_criteria_version_id
    if criteria_id is None:
        return False
    criteria, setting, scoring_version, needs_req, needs_scope = _ranking_configuration(
        session, vacancy
    )
    run = _target(session, vacancy, scoring_version)
    if run is None:
        run = RankingRun(
            vacancy_id=vacancy.id,
            criteria_version_id=criteria_id,
            scoring_version=scoring_version,
            as_of_date=utcnow().date(),
        )
        # The first run can show provisional matches as they arrive.
        if _published(session, vacancy) is None:
            run.published_at = utcnow()
        session.add(run)
        session.flush()

    inputs = [RankingInputs(*row) for row in session.execute(_inputs(vacancy.id))]
    scored = {
        (app_id, profile_id)
        for app_id, profile_id in session.execute(
            select(RankingResult.application_id, RankingResult.profile_id).where(
                RankingResult.run_id == run.id
            )
        )
    }
    pending = [
        item
        for item in inputs
        if item.profile_id
        and (item.app_id, item.profile_id) not in scored
        and item.job_status not in {"queued", "running"}
    ]
    batch = pending[:RANKING_BATCH_SIZE]
    evidence_by_app: dict[UUID, dict[str, WorkEvidenceResult]] = {}
    scopes_by_app: dict[UUID, dict[str, dict[str, Relevance]]] = {}
    enqueued = False
    can_retrieve = bool(
        setting is not None and setting.embedding and setting.active_generation_id
    )
    ai_ready = setting is not None and bool(setting.llm) and (
        needs_scope or (needs_req and can_retrieve)
    )
    if batch and ai_ready and setting is not None:
        from app.jobs.handlers.work_evidence import KIND_WORK_EVIDENCE, work_evidence_job_key

        keys = [work_evidence_job_key(run.id, i.app_id, i.profile_id) for i in batch if i.profile_id]
        jobs = {job.idempotency_key: job for job in session.scalars(
            select(Job).where(Job.kind == KIND_WORK_EVIDENCE, Job.idempotency_key.in_(keys))
        )}
        ready = []
        for item in batch:
            if item.profile_id is None:
                continue
            key = work_evidence_job_key(run.id, item.app_id, item.profile_id)
            job = jobs.get(key)
            if job is None:
                try:
                    queue.enqueue(
                        session, kind=KIND_WORK_EVIDENCE, key=key, candidate_id=item.candidate_id,
                        llm_revision=setting.llm_revision,
                        embedding_revision=setting.embedding_revision if needs_req and can_retrieve else None,
                        payload={"run_id": str(run.id), "application_id": str(item.app_id),
                                 "profile_id": str(item.profile_id)},
                    )
                except AppError as error:
                    if error.code != "queue_full":
                        raise
                else:
                    enqueued = True
            elif job.status in {"succeeded", "failed", "cancelled"}:
                if job.status == "succeeded" and job.result is not None:
                    evidence_by_app[item.app_id] = {
                        key: WorkEvidenceResult.model_validate(value)
                        for key, value in job.result.get("evidence", {}).items()
                    }
                    if "experience_scopes" in job.result:
                        scopes_by_app[item.app_id] = job.result["experience_scopes"]
                ready.append(item)
        batch = ready

    if batch:
        profiles = {
            p.id: p
            for p in session.scalars(
                select(ProfileVersion).where(
                    ProfileVersion.id.in_([item.profile_id for item in batch])
                )
            )
        }
        attributes: dict[UUID, list[ReviewedAttributeRead]] = defaultdict(list)
        for attr in session.scalars(
            select(ProfileAttribute)
            .where(ProfileAttribute.profile_version_id.in_(profiles))
            .order_by(ProfileAttribute.created_at, ProfileAttribute.id)
        ):
            attributes[attr.profile_version_id].append(ReviewedAttributeRead.from_model(attr))
        blocks: dict[UUID, list[SourceBlock]] = defaultdict(list)
        for block in session.scalars(
            select(SourceBlock)
            .where(SourceBlock.document_id.in_({p.document_id for p in profiles.values()}))
            .order_by(SourceBlock.ordinal)
        ):
            blocks[block.document_id].append(block)
        for item in batch:
            profile = profiles.get(item.profile_id) if item.profile_id else None
            if profile is None:
                continue
            breakdown, gaps, score = evaluate_cv(
                criteria,
                attributes[profile.id],
                _source_map(blocks[profile.document_id]),
                run.as_of_date,
                evidence_by_app.get(item.app_id),
                scopes_by_app.get(item.app_id),
            )
            session.add(
                RankingResult(
                    run_id=run.id,
                    application_id=item.app_id,
                    profile_id=profile.id,
                    profile_ordinal=profile.ordinal,
                    score=score,
                    required_gaps=gaps,
                    breakdown=breakdown,
                    provenance={
                        "assessment": "automatic_cv_evidence",
                        "profile": profile.provenance,
                        "scoring_version": run.scoring_version,
                    },
                )
            )

    if (
        run.published_at is None
        and len(pending) == len(batch)
        and all(item.job_status not in {"queued", "running"} for item in inputs)
    ):
        run.published_at = utcnow()
    return bool(batch) or enqueued


def advance_rankings(factory: sessionmaker[Session]) -> bool:
    """Process a bounded slice for each open vacancy, independently of web requests."""
    with factory() as session:
        ids = list(
            session.scalars(
                select(Vacancy.id).where(
                    Vacancy.status == "open", Vacancy.active_criteria_version_id.is_not(None)
                )
            )
        )
    progressed = False
    queue = Queue(factory, registry)
    for vacancy_id in ids:
        with factory.begin() as session:
            vacancy = session.scalar(
                select(Vacancy)
                .where(Vacancy.id == vacancy_id, Vacancy.status == "open")
                .with_for_update(skip_locked=True)
            )
            if vacancy is not None and _advance(session, vacancy, queue):
                progressed = True
    return progressed


def _vacancy(session: Session, vacancy_id: UUID) -> Vacancy:
    vacancy = session.get(Vacancy, vacancy_id)
    if vacancy is None:
        raise AppError("not_found", 404, "Vacancy not found")
    return vacancy


def _ordinal(session: Session, criteria_id: UUID | None) -> int | None:
    return session.scalar(select(CriteriaVersion.ordinal).where(CriteriaVersion.id == criteria_id))


def get_ranking(
    session: Session,
    vacancy_id: UUID,
    *,
    search: str,
    offset: int,
    limit: int,
    mode: str,
) -> RankingPage:
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    vacancy = _vacancy(session, vacancy_id)
    displayed = _published(session, vacancy)
    _, _, scoring_version, _, _ = _ranking_configuration(session, vacancy)
    target = _target(session, vacancy, scoring_version)
    inputs = [
        RankingInputs(*row)
        for row in session.execute(_inputs(vacancy.id, include_notes=mode == "shortlist"))
    ]
    displayed_rows: dict[UUID, tuple[Decimal | None, list[str]]] = {}
    if displayed:
        for app_id, score, gaps in session.execute(
            select(RankingResult.application_id, RankingResult.score, RankingResult.required_gaps)
            .where(RankingResult.run_id == displayed.id)
            .ext(distinct_on(RankingResult.application_id))
            .order_by(RankingResult.application_id, RankingResult.profile_ordinal.desc())
        ):
            displayed_rows[app_id] = (score, gaps)
    target_rows: dict[tuple[UUID, UUID], Decimal | None] = {}
    if target:
        target_rows = {
            (app_id, profile_id): score
            for app_id, profile_id, score in session.execute(
                select(
                    RankingResult.application_id, RankingResult.profile_id, RankingResult.score
                ).where(RankingResult.run_id == target.id)
            )
        }
    counts = RankingCounts()
    ranked: list[RankedApplicant] = []
    for item in inputs:
        key = (item.app_id, item.profile_id) if item.profile_id else None
        state = item.state(
            active=vacancy.active_criteria_version_id is not None,
            scored=key is not None and key in target_rows,
            score=target_rows.get(key) if key else None,
        )
        if (
            vacancy.status == "closed"
            and state == "processing"
            and item.job_status not in {"queued", "running"}
        ):
            state = "awaiting_criteria"
        setattr(counts, state, getattr(counts, state) + 1)
        score, gaps = displayed_rows.get(item.app_id, (None, []))
        if (
            item.app_id in displayed_rows
            and state == "awaiting_criteria"
            and vacancy.status == "closed"
        ):
            state = "ranked" if score is not None else "insufficient"
        ranked.append(
            RankedApplicant(
                application_id=item.app_id,
                candidate_id=item.candidate_id,
                name=item.name,
                rank=None,
                score=float(score) if score is not None else None,
                required_gaps=gaps,
                state=state,
                shortlisted=item.shortlisted,
                latest_note=item.latest_note,
                filename=item.filename,
                error=item.error,
                job_id=item.job_id,
            )
        )
    ranked.sort(
        key=lambda row: (
            row.score is None,
            -(row.score or 0),
            str(row.application_id),
        )
    )
    rank = 0
    for row in ranked:
        if row.score is not None:
            rank += 1
            row.rank = rank
    rejected = [
        RejectedUpload(
            batch_id=r.batch_id,
            ordinal=r.ordinal,
            filename=r.payload["filename"],
            error=r.payload.get("error"),
        )
        for r in session.scalars(
            select(CVUploadReceipt)
            .join(CVUploadBatch, CVUploadBatch.id == CVUploadReceipt.batch_id)
            .where(
                CVUploadBatch.vacancy_id == vacancy.id,
                CVUploadReceipt.payload["status"].astext == "rejected",
            )
            .order_by(CVUploadBatch.created_at.desc(), CVUploadReceipt.ordinal)
        )
    ]
    counts.needs_file += len(rejected)
    search = search.strip().casefold()
    results = [
        app
        for app in ranked
        if (mode != "shortlist" or app.shortlisted)
        and (mode != "top" or app.rank is not None)
        and (mode != "needs_file" or app.state == "needs_file")
        and (mode != "extraction_failed" or app.state == "extraction_failed")
        and (mode != "insufficient" or app.state == "insufficient")
        and (
            not search or search in app.name.casefold() or search in (app.filename or "").casefold()
        )
    ]
    failed_uploads = (
        [r for r in rejected if not search or search in r.filename.casefold()]
        if mode == "needs_file"
        else []
    )
    rejected_start = max(0, offset - len(results))
    rejected_end = max(0, offset + limit - len(results))
    return RankingPage(
        applicants=results[offset : offset + limit],
        rejected_uploads=failed_uploads[rejected_start:rejected_end],
        counts=counts,
        active_criteria=_ordinal(session, vacancy.active_criteria_version_id),
        displayed_criteria=_ordinal(session, displayed.criteria_version_id) if displayed else None,
        scoring_version=displayed.scoring_version if displayed else None,
        in_progress=counts.processing > 0
        or (
            vacancy.status == "open"
            and vacancy.active_criteria_version_id is not None
            and (target is None or target.published_at is None)
        ),
        total_matching=len(results) + len(failed_uploads),
    )


def get_match(session: Session, vacancy_id: UUID, application_id: UUID) -> MatchDetail:
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    vacancy = _vacancy(session, vacancy_id)
    row = session.execute(_inputs(vacancy.id).where(Application.id == application_id)).one_or_none()
    if row is None:
        raise AppError("not_found", 404, "Application not found")
    item = RankingInputs(*row)
    run = _published(session, vacancy)
    evaluation = (
        session.scalar(
            select(RankingResult)
            .where(RankingResult.run_id == run.id, RankingResult.application_id == application_id)
            .order_by(RankingResult.profile_ordinal.desc())
            .limit(1)
        )
        if run
        else None
    )
    profile = session.get(ProfileVersion, evaluation.profile_id) if evaluation else None
    document_id = profile.document_id if profile else item.document_id
    document = session.get(Document, document_id) if document_id else None
    blocks = (
        list(
            session.scalars(
                select(SourceBlock)
                .where(SourceBlock.document_id == document_id)
                .order_by(SourceBlock.ordinal)
            )
        )
        if document_id
        else []
    )
    block_anchors = {str(block.id): block.anchor for block in blocks}
    criteria = (
        [RankedCriterion.model_validate(c) for c in evaluation.breakdown] if evaluation else []
    )
    for criterion in criteria:
        for span in criterion.citations:
            span.block_id = block_anchors.get(span.block_id, span.block_id)
    return MatchDetail(
        application_id=item.app_id,
        candidate_id=item.candidate_id,
        name=item.name,
        shortlisted=item.shortlisted,
        profile_id=evaluation.profile_id if evaluation else None,
        correction_profile_id=item.profile_id if document_id == item.document_id else None,
        criteria_version=_ordinal(session, run.criteria_version_id) if evaluation and run else None,
        scoring_version=run.scoring_version if evaluation and run else None,
        as_of_date=run.as_of_date if evaluation and run else None,
        score=float(evaluation.score) if evaluation and evaluation.score is not None else None,
        criteria=criteria,
        document=MatchDocument(
            id=document.id,
            filename=document.safe_filename,
            media_type=document.media_type,
            blocks=[
                SourceBlockDTO(anchor=b.anchor, ordinal=b.ordinal, text=b.text) for b in blocks
            ],
        )
        if document
        else None,
    )


def get_match_status(session: Session, vacancy_id: UUID, application_id: UUID) -> MatchStatus:
    """Return lightweight revision and pending-state metadata for MatchDialog conditional refresh."""
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    vacancy = _vacancy(session, vacancy_id)
    row = session.execute(_inputs(vacancy.id).where(Application.id == application_id)).one_or_none()
    if row is None:
        raise AppError("not_found", 404, "Application not found")
    item = RankingInputs(*row)
    displayed = _published(session, vacancy)
    _, _, scoring_version, _, _ = _ranking_configuration(session, vacancy)
    target = _target(session, vacancy, scoring_version)
    eval_row = (
        session.execute(
            select(RankingResult.profile_id)
            .where(
                RankingResult.run_id == displayed.id,
                RankingResult.application_id == application_id,
            )
            .order_by(RankingResult.profile_ordinal.desc())
            .limit(1)
        ).one_or_none()
        if displayed
        else None
    )
    eval_profile_id = eval_row[0] if eval_row else None
    eval_doc_id = (
        session.scalar(select(ProfileVersion.document_id).where(ProfileVersion.id == eval_profile_id))
        if eval_profile_id
        else item.document_id
    )
    target_scored_profile = (
        session.scalar(
            select(RankingResult.profile_id)
            .where(
                RankingResult.run_id == target.id,
                RankingResult.application_id == application_id,
                RankingResult.profile_id == item.profile_id,
            )
            .limit(1)
        )
        if target and item.profile_id
        else None
    )
    review_count = (
        session.scalar(
            select(func.count(ReviewAction.id)).where(ReviewAction.application_id == application_id)
        )
        or 0
    )
    pending = vacancy.status == "open" and (
        item.job_status in {"queued", "running"}
        or (
            item.profile_id is not None
            and vacancy.active_criteria_version_id is not None
            and (
                target is None
                or target.published_at is None
                or target_scored_profile != item.profile_id
            )
        )
    )
    return MatchStatus(
        profile_id=eval_profile_id,
        correction_profile_id=item.profile_id if eval_doc_id == item.document_id else None,
        criteria_version=_ordinal(session, displayed.criteria_version_id)
        if eval_profile_id and displayed
        else None,
        scoring_version=displayed.scoring_version if eval_profile_id and displayed else None,
        shortlisted=item.shortlisted,
        review_count=int(review_count),
        pending=pending,
    )
