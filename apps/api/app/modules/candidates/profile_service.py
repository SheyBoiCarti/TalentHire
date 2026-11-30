"""T011 immutable profile service: review, correction, and approval."""

from __future__ import annotations

import uuid
from typing import Any, Literal, cast
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.modules.applications.invalidation import invalidate_applications
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_schemas import (
    ProfileRead,
    ReviewedAttributeInput,
    ReviewedAttributeRead,
)
from app.modules.candidates.service import require_active
from app.modules.documents.evidence import (
    resolve_attribute_evidence,
    ungrounded_fact_fields,
    validate_evidence,
)
from app.modules.documents.extraction import _is_facts_valid
from app.modules.documents.models import SourceBlock
from app.modules.retrieval.index import enqueue_index
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting


class ProfileService:
    def __init__(self, factory: Any) -> None:
        self.factory = factory

    def _ensure_factory(self) -> Any:
        return self.factory

    @staticmethod
    def _source_blocks(session: Session, document_id: UUID) -> dict[str, str]:
        rows = session.scalars(select(SourceBlock).where(SourceBlock.document_id == document_id))
        blocks: dict[str, str] = {}
        for row in rows:
            blocks[row.anchor] = row.text
            blocks[str(row.id)] = row.text
        return blocks

    def get(self, profile_id: UUID) -> ProfileRead:
        with self.factory() as session:
            pv = session.scalar(
                select(ProfileVersion).where(ProfileVersion.id == profile_id)
            )
            if pv is None:
                # Fallback: check if profile_id is a candidate_id
                cand = session.scalar(
                    select(Candidate).where(Candidate.id == profile_id)
                )
                if cand is not None and cand.status == "active":
                    pv = session.scalar(
                        select(ProfileVersion)
                        .where(ProfileVersion.candidate_id == profile_id)
                        .order_by(ProfileVersion.ordinal.desc())
                        .limit(1)
                    )
            if pv is None:
                raise AppError("not_found", 404, "Profile not found")

            candidate = session.scalar(
                select(Candidate).where(Candidate.id == pv.candidate_id)
            )
            if candidate is None or candidate.status != "active":
                raise AppError("not_found", 404, "Profile not found")

            attrs = session.scalars(
                select(ProfileAttribute)
                .where(ProfileAttribute.profile_version_id == pv.id)
                .order_by(ProfileAttribute.created_at, ProfileAttribute.id)
            ).all()

            doc_blocks = (
                self._source_blocks(session, pv.document_id)
                if any(not attr.scoreable and attr.evidence for attr in attrs)
                else {}
            )
            read_attrs = []
            for attr in attrs:
                reason_override: str | None = None
                if not attr.scoreable and attr.evidence:
                    valid_ev, ev_reason = validate_evidence(attr, doc_blocks)
                    if not valid_ev:
                        reason_override = (
                            "unrelated_evidence"
                            if ev_reason == "unrelated_evidence"
                            else "invalid_source_citation"
                        )
                field_gaps = (
                    ungrounded_fact_fields(attr)
                    if attr.scoreable and attr.kind in ("employment", "project")
                    else []
                )
                read_attrs.append(
                    ReviewedAttributeRead.from_model(
                        attr,
                        unscoreable_reason=reason_override,
                        extraction_gaps=field_gaps,
                    )
                )

            setting = session.get(AISetting, 1)
            active_gen_id = setting.active_generation_id if setting is not None else None
            index_state: Literal["not_configured", "pending", "ready", "failed"] = "not_configured"
            if active_gen_id is not None:
                idx = session.scalar(
                    select(ProfileIndex).where(
                        ProfileIndex.profile_version_id == pv.id,
                        ProfileIndex.generation_id == active_gen_id,
                    )
                )
                if idx is not None and idx.state in ("pending", "ready", "failed"):
                    index_state = cast(Literal["not_configured", "pending", "ready", "failed"], idx.state)
                else:
                    index_state = "pending"

            return ProfileRead(
                id=pv.id,
                candidate_id=pv.candidate_id,
                document_id=pv.document_id,
                ordinal=pv.ordinal,
                revision=pv.revision,
                status=pv.status,
                index_state=index_state,
                base_candidate_revision=pv.base_candidate_revision,
                base_approved_profile_id=pv.base_approved_profile_id,
                pending_display_name=pv.pending_display_name,
                provenance=pv.provenance,
                created_at=pv.created_at,
                attributes=read_attrs,
            )

    def correct(
        self,
        profile_id: UUID,
        *,
        expected_revision: int,
        reason: str,
        attributes: list[ReviewedAttributeInput],
        display_name: str | None = None,
        for_ranking: bool = False,
    ) -> ProfileRead:
        reason_clean = (reason or "").strip()
        if not (1 <= len(reason_clean) <= 2000):
            raise AppError("validation_error", 422, "Correction reason must be between 1 and 2000 characters")

        with self.factory.begin() as session:
            cid = session.scalar(
                select(ProfileVersion.candidate_id).where(ProfileVersion.id == profile_id)
            )
            if cid is None:
                raise AppError("not_found", 404, "Profile not found")

            # Locks candidate -> draft ProfileVersion FOR UPDATE
            candidate = require_active(session, cid, lock=True)

            draft = session.scalar(
                select(ProfileVersion).where(ProfileVersion.id == profile_id).with_for_update()
            )
            if draft is None:
                raise AppError("not_found", 404, "Profile not found")

            if for_ranking:
                latest = session.scalar(select(ProfileVersion.id).where(
                    ProfileVersion.candidate_id == cid, ProfileVersion.document_id == draft.document_id,
                ).order_by(ProfileVersion.ordinal.desc()).limit(1))
                if latest != draft.id:
                    raise AppError("stale_revision", 409, "Reload the latest extracted details")
            elif draft.status != "draft" and draft.id != candidate.approved_profile_version_id:
                raise AppError("invalid_state", 400, "Only drafts and the current approved profile can be corrected")
            if draft.revision != expected_revision:
                raise AppError("stale_revision", 409, "Profile revision conflict")

            doc_blocks = self._source_blocks(session, draft.document_id)
            original_attributes = [
                ReviewedAttributeInput(
                    kind=attr.kind, facts=attr.facts, evidence=attr.evidence,
                    claim_context=attr.claim_context, confirmed=attr.confirmed,
                )
                for attr in (ReviewedAttributeRead.from_model(a) for a in draft.attributes)
            ] if for_ranking else []

            # Validate attributes and derive scoreable server-side
            validated_attrs: list[dict[str, Any]] = []
            for attr in attributes:
                changed = for_ranking and attr not in original_attributes
                for span in attr.evidence:
                    if span.block_id not in doc_blocks and (changed or not for_ranking):
                        raise AppError(
                            "invalid_evidence",
                            422,
                            f"Evidence citation references block '{span.block_id}' not owned by document",
                        )

                attr = attr.model_copy(
                    update={"evidence": resolve_attribute_evidence(doc_blocks, attr)}
                )
                valid_ev, _ = validate_evidence(attr, doc_blocks)
                facts_ok = _is_facts_valid(attr.kind, attr.facts)
                if changed and not (valid_ev and facts_ok):
                    raise AppError("invalid_evidence", 422, "Corrected details need an exact passage from the original CV")
                claim_type = (
                    attr.claim_context.claim_type
                    if hasattr(attr.claim_context, "claim_type")
                    else (
                        attr.claim_context.get("claim_type")
                        if isinstance(attr.claim_context, dict)
                        else None
                    )
                )
                is_scoreable = bool(valid_ev and facts_ok and claim_type != "ambiguous")

                validated_attrs.append(
                    {
                        "id": uuid.uuid4(),
                        "kind": attr.kind,
                        "facts": attr.facts.model_dump(mode="json")
                        if isinstance(attr.facts, BaseModel)
                        else attr.facts,
                        "evidence": [
                            e.model_dump(mode="json") if isinstance(e, BaseModel) else e
                            for e in attr.evidence
                        ],
                        "claim_context": attr.claim_context.model_dump(mode="json")
                        if isinstance(attr.claim_context, BaseModel)
                        else attr.claim_context,
                        "confirmed": bool(attr.confirmed) and not changed,
                        "scoreable": is_scoreable,
                    }
                )

            latest_ordinal = session.scalar(
                select(func.coalesce(func.max(ProfileVersion.ordinal), 0)).where(
                    ProfileVersion.candidate_id == cid
                )
            ) or 0
            next_ordinal = latest_ordinal + 1

            pending_name = (
                display_name.strip()
                if display_name is not None and display_name.strip()
                else draft.pending_display_name
            )

            provenance = {**draft.provenance, "correction_reason": reason_clean}
            if for_ranking:
                provenance.update({"revision_origin": "recruiter_cv_correction", "supersedes": str(draft.id)})

            new_draft = ProfileVersion(
                id=uuid.uuid4(),
                candidate_id=cid,
                document_id=draft.document_id,
                ordinal=next_ordinal,
                revision=0,
                base_candidate_revision=candidate.revision,
                base_approved_profile_id=candidate.approved_profile_version_id,
                pending_display_name=pending_name,
                status="draft",
                provenance=provenance,
                extraction_job_id=None,
            )
            session.add(new_draft)
            session.flush()

            for va in validated_attrs:
                session.add(
                    ProfileAttribute(
                        id=va["id"],
                        profile_version_id=new_draft.id,
                        kind=va["kind"],
                        facts=va["facts"],
                        evidence=va["evidence"],
                        claim_context=va["claim_context"],
                        confirmed=va["confirmed"],
                        scoreable=va["scoreable"],
                    )
                )
            new_draft_id = new_draft.id

        return self.get(new_draft_id)

    def approve(self, profile_id: UUID, *, expected_revision: int) -> ProfileRead:
        with self.factory.begin() as session:
            # Lock order: settings singleton -> candidate -> applications -> profile/index -> jobs
            setting = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()

            cid = session.scalar(
                select(ProfileVersion.candidate_id).where(ProfileVersion.id == profile_id)
            )
            if cid is None:
                raise AppError("not_found", 404, "Profile not found")
            candidate = require_active(session, cid, lock=True)
            session.scalars(
                select(Application)
                .where(Application.candidate_id == cid)
                .order_by(Application.id)
                .with_for_update()
            ).all()
            draft = session.scalar(
                select(ProfileVersion).where(ProfileVersion.id == profile_id).with_for_update()
            )
            if draft is None:
                raise AppError("not_found", 404, "Profile not found")
            latest = session.scalar(
                select(ProfileVersion.ordinal)
                .where(
                    ProfileVersion.candidate_id == cid,
                    ProfileVersion.status == "draft",
                )
                .order_by(ProfileVersion.ordinal.desc())
                .limit(1)
            )
            if (
                draft.status != "draft"
                or draft.revision != expected_revision
                or draft.ordinal != latest
                or draft.base_candidate_revision != candidate.revision
                or draft.base_approved_profile_id != candidate.approved_profile_version_id
            ):
                raise AppError("stale_revision", 409, "Reload the latest profile draft")

            # Re-validate attribute invariants before approval
            doc_blocks = self._source_blocks(session, draft.document_id)

            attrs = session.scalars(
                select(ProfileAttribute).where(ProfileAttribute.profile_version_id == profile_id)
            ).all()
            for attr in attrs:
                if attr.scoreable:
                    valid_ev, _ = validate_evidence(attr, doc_blocks)
                    facts_ok = _is_facts_valid(attr.kind, attr.facts)
                    cc = attr.claim_context or {}
                    claim_type = (
                        cc.get("claim_type")
                        if isinstance(cc, dict)
                        else getattr(cc, "claim_type", None)
                    )
                    if not (valid_ev and facts_ok and claim_type != "ambiguous"):
                        attr.scoreable = False

            # Flush attribute updates while profile status is still 'draft'
            session.flush()

            draft.status = "approved"
            candidate.approved_profile_version_id = draft.id
            if draft.pending_display_name is not None:
                candidate.display_name = draft.pending_display_name
            candidate.revision += 1
            invalidate_applications(session, candidate_id=cid)

            if setting is not None and setting.active_generation_id is not None:
                enqueue_index(session, draft.id, setting.active_generation_id)

        return self.get(profile_id)
