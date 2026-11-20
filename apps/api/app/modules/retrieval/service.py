"""T014 hybrid retrieval service: full structured scans merged with bounded semantic hits."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.errors import AppError
from app.integrations.ai.factory import build_embeddings
from app.integrations.ai.mock import synthetic_context
from app.integrations.ai.ports import EmbeddingProvider, ProviderConfig
from app.modules.candidates.profile_models import ProfileAttribute
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import AttributeKind, ClaimContext, EvidenceSpan
from app.modules.retrieval.aliases import canonical_skill
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.retrieval.search import SearchHit, require_ready, search
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.settings.secrets import SecretStore
from app.modules.vacancies.criteria import (
    CertificationCriterion,
    Criterion,
    IndustrySpecificExperienceCriterion,
    QualificationCriterion,
    RoleRelevantExperienceCriterion,
    SkillContextCriterion,
    SkillPresenceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
)


class RetrievalResult(BaseModel):
    """Hybrid retrieval result holding complete structured attributes and bounded semantic hits."""

    model_config = ConfigDict(extra="forbid")

    structured: list[ReviewedAttributeRead]
    semantic: list[SearchHit]


def _criterion_query_text(criterion: Criterion) -> str:
    if isinstance(criterion, (SkillPresenceCriterion, SkillContextCriterion)):
        return str(criterion.evaluation_config.skill or "")
    elif isinstance(criterion, (QualificationCriterion, CertificationCriterion)):
        return ", ".join(criterion.evaluation_config.accepted_names or [])
    elif isinstance(criterion, TotalWorkExperienceCriterion):
        return str(criterion.name)
    elif isinstance(criterion, RoleRelevantExperienceCriterion):
        return ", ".join(criterion.evaluation_config.accepted_roles or [])
    elif isinstance(criterion, IndustrySpecificExperienceCriterion):
        return ", ".join(criterion.evaluation_config.accepted_industries or [])
    elif isinstance(criterion, SkillSpecificExperienceCriterion):
        return str(criterion.evaluation_config.skill or "")
    return str(criterion.name)


def _match_structured(
    criterion: Criterion, attributes: Sequence[ProfileAttribute]
) -> list[ReviewedAttributeRead]:
    matched: list[ProfileAttribute] = []

    if isinstance(criterion, (SkillPresenceCriterion, SkillContextCriterion)):
        target = canonical_skill(criterion.evaluation_config.skill)
        for a in attributes:
            facts = a.facts or {}
            if a.kind == "skill":
                name = facts.get("name") or facts.get("canonical_name") or ""
                if canonical_skill(str(name)) == target:
                    matched.append(a)

    elif isinstance(criterion, QualificationCriterion):
        accepted = {
            n.strip().casefold()
            for n in (criterion.evaluation_config.accepted_names or [])
            if n
        }
        for a in attributes:
            facts = a.facts or {}
            if a.kind in ("education", "certification"):
                names = [
                    str(facts.get("name") or "").strip().casefold(),
                    str(facts.get("degree") or "").strip().casefold(),
                    str(facts.get("field_of_study") or "").strip().casefold(),
                ]
                if any(n in accepted for n in names if n):
                    matched.append(a)

    elif isinstance(criterion, CertificationCriterion):
        accepted = {
            n.strip().casefold()
            for n in (criterion.evaluation_config.accepted_names or [])
            if n
        }
        for a in attributes:
            facts = a.facts or {}
            if a.kind == "certification":
                name = str(facts.get("name") or "").strip().casefold()
                if name and name in accepted:
                    matched.append(a)

    elif isinstance(criterion, TotalWorkExperienceCriterion):
        for a in attributes:
            if a.kind == "employment":
                matched.append(a)

    elif isinstance(criterion, RoleRelevantExperienceCriterion):
        accepted_roles = {
            r.strip().casefold()
            for r in (criterion.evaluation_config.accepted_roles or [])
            if r
        }
        for a in attributes:
            facts = a.facts or {}
            if a.kind == "employment":
                title = str(facts.get("title") or "").strip().casefold()
                role_labels = [
                    str(lbl).strip().casefold()
                    for lbl in (facts.get("role_labels") or [])
                    if lbl is not None
                ]
                if (title and title in accepted_roles) or any(lbl in accepted_roles for lbl in role_labels):
                    matched.append(a)

    elif isinstance(criterion, IndustrySpecificExperienceCriterion):
        accepted_ind = {
            i.strip().casefold()
            for i in (criterion.evaluation_config.accepted_industries or [])
            if i
        }
        for a in attributes:
            facts = a.facts or {}
            if a.kind == "employment":
                ind = str(facts.get("industry") or "").strip().casefold()
                if ind and ind in accepted_ind:
                    matched.append(a)

    elif isinstance(criterion, SkillSpecificExperienceCriterion):
        target = canonical_skill(criterion.evaluation_config.skill)
        for a in attributes:
            facts = a.facts or {}
            if a.kind == "employment":
                skills = facts.get("skills") or []
                if any(canonical_skill(str(s)) == target for s in skills if s is not None):
                    matched.append(a)
            elif a.kind == "skill":
                name = facts.get("name") or facts.get("canonical_name") or ""
                if canonical_skill(str(name)) == target:
                    matched.append(a)

    return [
        ReviewedAttributeRead(
            id=a.id,
            kind=cast(AttributeKind, a.kind),
            facts=a.facts or {},
            evidence=[
                EvidenceSpan.model_validate(e) if isinstance(e, dict) else e
                for e in (a.evidence or [])
                if e is not None
            ],
            claim_context=(
                ClaimContext.model_validate(
                    {k: v for k, v in a.claim_context.items() if v is not None}
                )
                if isinstance(a.claim_context, dict)
                else (a.claim_context or ClaimContext())
            ),
            confirmed=a.confirmed,
            scoreable=a.scoreable,
            unscoreable_reason=None if a.scoreable else "not_scoreable",
        )
        for a in matched
    ]


class RetrievalService:
    """Retrieves structured evidence and bounded semantic hits for a given criterion."""

    def __init__(
        self,
        factory: Callable[[], Session],
        provider_factory: Any = None,
        settings_service: Any = None,
    ) -> None:
        self.factory = factory
        self.provider_factory = provider_factory
        self.settings_service = settings_service

    def _resolve_provider(self, stored_embedding: dict[str, Any]) -> EmbeddingProvider:
        if self.provider_factory is not None:
            if hasattr(self.provider_factory, "embed_query"):
                return cast(EmbeddingProvider, self.provider_factory)
            if callable(self.provider_factory):
                try:
                    stored = StoredCapability.model_validate(stored_embedding)
                    key = None
                    if stored.key_ref:
                        try:
                            if self.settings_service and hasattr(self.settings_service, "secret_store"):
                                key = self.settings_service.secret_store.get(stored.key_ref)
                            else:
                                key = SecretStore(
                                    config.settings.secrets_root / "secrets.json"
                                ).get(stored.key_ref)
                        except (KeyError, ValueError, OSError, AppError):
                            key = None
                    return cast(EmbeddingProvider, self.provider_factory(stored.config, key))
                except (TypeError, ValueError):
                    try:
                        return cast(EmbeddingProvider, self.provider_factory(stored_embedding))
                    except TypeError:
                        pass

        stored = StoredCapability.model_validate(stored_embedding)
        key = None
        if stored.key_ref:
            try:
                if self.settings_service and hasattr(self.settings_service, "secret_store"):
                    key = self.settings_service.secret_store.get(stored.key_ref)
                else:
                    key = SecretStore(config.settings.secrets_root / "secrets.json").get(stored.key_ref)
            except (KeyError, ValueError, OSError, AppError):
                key = None
        provider_config = ProviderConfig(**stored.config.model_dump())
        return build_embeddings(provider_config, key)

    def retrieve(
        self,
        profile_id: UUID,
        criterion: Criterion,
        top_k: int = 5,
    ) -> RetrievalResult:
        """Execute hybrid retrieval: structured scan + materialized cosine search."""
        if not (1 <= top_k <= 50):
            raise AppError("invalid_parameter", 422, "top_k must be between 1 and 50")

        # 1. First transaction: check readiness, load profile attributes, match structured
        with self.factory() as session:
            setting = session.get(AISetting, 1)
            if setting is None or setting.active_generation_id is None or setting.embedding is None:
                raise AppError("not_configured", 400, "Embedding generation is not configured")

            gen_id = setting.active_generation_id
            gen = session.get(EmbeddingGeneration, gen_id)
            if gen is None:
                raise AppError("generation_not_found", 404, "Active embedding generation not found")

            # Check profile and index readiness
            require_ready(session, profile_id, gen_id)

            # Structured retrieval scans ALL applicable typed attributes
            all_attrs = session.scalars(
                select(ProfileAttribute)
                .where(ProfileAttribute.profile_version_id == profile_id)
                .order_by(ProfileAttribute.id.asc())
            ).all()
            structured = _match_structured(criterion, all_attrs)

            stored_embedding = setting.embedding
            emb_revision = setting.embedding_revision

        # 2. Outside DB transaction: embed query text
        query_text = _criterion_query_text(criterion)
        provider = self._resolve_provider(stored_embedding)

        current_settings = config.settings
        if current_settings.app_demo_mode == "synthetic":
            with synthetic_context(current_settings.synthetic_fixtures_root):
                query_vec = provider.embed_query(query_text)
        else:
            query_vec = provider.embed_query(query_text)

        # 3. Second transaction: recheck settings & execute exact materialized search
        with self.factory() as session:
            setting = session.get(AISetting, 1)
            if (
                setting is None
                or setting.active_generation_id != gen_id
                or setting.embedding_revision != emb_revision
            ):
                raise AppError("obsolete_generation", 409, "Embedding generation changed during retrieval")

            # Verify profile and index are still ready under current generation
            require_ready(session, profile_id, gen_id)

            raw_semantic = search(session, profile_id, gen_id, query_vec, top_k=top_k)

            # Merge: structured first, then semantic deduplicated by attribute UUID
            structured_ids = {a.id for a in structured}
            semantic = [hit for hit in raw_semantic if hit.attribute_id not in structured_ids]

            return RetrievalResult(structured=structured, semantic=semantic)
