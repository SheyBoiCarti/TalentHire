"""Unit tests for retrieval and search subsystems (ISSUE-004 and ISSUE-018)."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.errors import AppError
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.retrieval.models import EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.search import require_ready
from app.modules.retrieval.service import (
    RetrievalService,
    _criterion_query_text,
    _match_structured,
)
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    ExperienceDurationConfig,
    ExperienceDurationCriterion,
    RequirementEvidenceConfig,
    RequirementEvidenceCriterion,
    SkillConfig,
    SkillPresenceCriterion,
)


def _setup_require_ready_mocks(
    expected_count: int = 5,
) -> tuple[MagicMock, uuid.UUID, uuid.UUID, MagicMock, MagicMock, MagicMock, MagicMock]:
    profile_id = uuid.uuid4()
    generation_id = uuid.uuid4()
    candidate_id = uuid.uuid4()

    profile = MagicMock(spec=ProfileVersion)
    profile.id = profile_id
    profile.candidate_id = candidate_id
    profile.status = "approved"

    candidate = MagicMock(spec=Candidate)
    candidate.id = candidate_id
    candidate.status = "active"
    candidate.approved_profile_version_id = profile_id

    idx = MagicMock(spec=ProfileIndex)
    idx.profile_version_id = profile_id
    idx.generation_id = generation_id
    idx.state = "ready"
    idx.expected_count = expected_count

    gen = MagicMock(spec=EmbeddingGeneration)
    gen.id = generation_id
    gen.dimension = 1536

    session = MagicMock()
    session.get.side_effect = lambda model, ident: gen if model is EmbeddingGeneration else idx

    return session, profile_id, generation_id, profile, candidate, idx, gen


# ---------------------------------------------------------------------------
# ISSUE-004: Transaction Leak & Broken Queue Atomicity in require_ready
# ---------------------------------------------------------------------------


def test_require_ready_flushes_instead_of_commits_on_expected_count_mismatch() -> None:
    session, profile_id, generation_id, profile, candidate, idx, _ = _setup_require_ready_mocks(5)
    # scoreable_count = 3 (mismatch with idx.expected_count = 5)
    session.scalar.side_effect = [profile, candidate, idx, 3]

    with pytest.raises(AppError) as exc_info:
        require_ready(session, profile_id, generation_id)

    assert exc_info.value.code == "index_integrity"
    assert exc_info.value.status == 409
    assert idx.state == "failed"
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_require_ready_flushes_instead_of_commits_on_actual_count_mismatch() -> None:
    session, profile_id, generation_id, profile, candidate, idx, _ = _setup_require_ready_mocks(5)
    # scoreable_count = 5, actual_count = 4 (mismatch with idx.expected_count = 5)
    session.scalar.side_effect = [profile, candidate, idx, 5, 4]

    with pytest.raises(AppError) as exc_info:
        require_ready(session, profile_id, generation_id)

    assert exc_info.value.code == "index_integrity"
    assert exc_info.value.status == 409
    assert idx.state == "failed"
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_require_ready_flushes_instead_of_commits_on_dimension_mismatch() -> None:
    session, profile_id, generation_id, profile, candidate, idx, _ = _setup_require_ready_mocks(5)
    # scoreable_count = 5, actual_count = 5, mismatched_dims = 1
    session.scalar.side_effect = [profile, candidate, idx, 5, 5, 1]

    with pytest.raises(AppError) as exc_info:
        require_ready(session, profile_id, generation_id)

    assert exc_info.value.code == "index_integrity"
    assert exc_info.value.status == 409
    assert idx.state == "failed"
    session.flush.assert_called_once()
    session.commit.assert_not_called()


def test_require_ready_success_does_not_commit_or_flush() -> None:
    session, profile_id, generation_id, profile, candidate, idx, _ = _setup_require_ready_mocks(5)
    # scoreable_count = 5, actual_count = 5, mismatched_dims = 0
    session.scalar.side_effect = [profile, candidate, idx, 5, 5, 0]

    require_ready(session, profile_id, generation_id)

    assert idx.state == "ready"
    session.flush.assert_not_called()
    session.commit.assert_not_called()


# ---------------------------------------------------------------------------
# ISSUE-018: Unhandled NoneType Iteration in Facts Parsing
# ---------------------------------------------------------------------------


def _make_attr(
    kind: str,
    facts: dict[str, Any] | None,
    confirmed: bool = True,
    scoreable: bool = True,
    evidence: list[dict[str, Any]] | None = None,
    claim_context: dict[str, Any] | None = None,
) -> ProfileAttribute:
    return ProfileAttribute(
        id=uuid.uuid4(),
        profile_version_id=uuid.uuid4(),
        kind=kind,
        facts=facts if facts is not None else {},
        evidence=evidence or [],
        claim_context=claim_context or {},
        confirmed=confirmed,
        scoreable=scoreable,
    )


def test_match_structured_skill_presence_handles_none_facts() -> None:
    criterion = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="Postgres Presence",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="postgresql"),
    )

    attr_null_name = _make_attr("skill", {"name": None, "canonical_name": None})
    attr_match_alias = _make_attr("skill", {"name": "postgres", "canonical_name": None})
    attr_nomatch = _make_attr("skill", {"name": "Java"})

    matched = _match_structured(criterion, [attr_null_name, attr_match_alias, attr_nomatch])
    assert len(matched) == 1
    assert matched[0].id == attr_match_alias.id


def test_match_structured_credential_retrieves_education_sections() -> None:
    criterion = RequirementEvidenceCriterion(
        id=uuid.uuid4(),
        name="Degree",
        priority="mandatory",
        weight=10,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(requirement="Bachelor of Science", kind="credential"),
    )

    attr_null_fields = _make_attr(
        "education",
        {"name": None, "degree": None, "field_of_study": None},
    )
    attr_match_degree = _make_attr(
        "education",
        {"name": None, "degree": "Bachelor of Science", "field_of_study": None},
    )

    unrelated = _make_attr("skill", {"name": "Python"})
    matched = _match_structured(criterion, [attr_null_fields, attr_match_degree, unrelated])
    assert [item.id for item in matched] == [attr_null_fields.id, attr_match_degree.id]


def test_criterion_query_text_all_criterion_types() -> None:
    c_skill = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="Skill",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="Python"),
    )
    assert _criterion_query_text(c_skill) == "Python"

    c_qual = RequirementEvidenceCriterion(
        id=uuid.uuid4(),
        name="Degree",
        priority="mandatory",
        weight=10,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(requirement="BSc or MSc", kind="credential"),
    )
    assert _criterion_query_text(c_qual) == "BSc or MSc"

    c_exp = ExperienceDurationCriterion(
        id=uuid.uuid4(),
        name="Work Experience",
        priority="mandatory",
        weight=10,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    assert _criterion_query_text(c_exp) == "Work Experience"

    c_role = ExperienceDurationCriterion(
        id=uuid.uuid4(),
        name="Role",
        priority="mandatory",
        weight=10,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            scope_description="Engineer or Developer",
        ),
    )
    assert _criterion_query_text(c_role) == "Engineer or Developer"

def test_retrieval_service_retrieve_full_flow_with_null_attributes() -> None:
    gen_id = uuid.uuid4()
    profile_id = uuid.uuid4()

    mock_setting = MagicMock(spec=AISetting)
    mock_setting.id = 1
    mock_setting.active_generation_id = gen_id
    mock_setting.embedding = {
        "provider": "mock",
        "model": "synthetic",
        "dimension": 2,
    }
    mock_setting.embedding_revision = 1

    mock_gen = MagicMock(spec=EmbeddingGeneration)
    mock_gen.id = gen_id
    mock_gen.dimension = 2

    attr = _make_attr(
        "employment",
        {"title": None, "role_labels": [None, "lead developer"], "skills": None},
    )

    mock_session = MagicMock()
    mock_session.get.side_effect = lambda model, ident: mock_setting if model == AISetting else mock_gen

    def mock_scalars(stmt: Any) -> MagicMock:
        mock_result = MagicMock()
        mock_result.all.return_value = [attr]
        return mock_result

    mock_session.scalars.side_effect = mock_scalars

    factory = MagicMock()
    factory.return_value.__enter__.return_value = mock_session

    mock_provider = MagicMock()
    mock_provider.embed_query.return_value = [1.0, 0.0]

    service = RetrievalService(factory=factory, provider_factory=mock_provider)

    criterion = ExperienceDurationCriterion(
        id=uuid.uuid4(),
        name="Lead Role",
        priority="mandatory",
        weight=10,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            scope_description="Lead Developer",
        ),
    )

    # Mock require_ready and search via monkeypatch
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.modules.retrieval.service.require_ready", lambda s, p, g: None)
        mp.setattr("app.modules.retrieval.service.search", lambda s, p, g, q, top_k: [])

        result = service.retrieve(profile_id, criterion)

    assert len(result.structured) == 1
    assert result.structured[0].id == attr.id
    assert len(result.semantic) == 0


def test_match_structured_handles_null_claim_context_and_evidence() -> None:
    criterion = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="Postgres Presence",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="postgresql"),
    )

    attr = ProfileAttribute(
        id=uuid.uuid4(),
        profile_version_id=uuid.uuid4(),
        kind="skill",
        facts={"name": "PostgreSQL"},
        evidence=[
            None,
            {"block_id": "b1", "start": 0, "end": 10, "excerpt": "PostgreSQL"},
        ],
        claim_context={"claim_type": None, "responsibility": None},
        confirmed=True,
        scoreable=True,
    )

    matched = _match_structured(criterion, [attr])
    assert len(matched) == 1
    result = matched[0]
    assert isinstance(result, ReviewedAttributeRead)
    assert result.id == attr.id
    assert result.claim_context.claim_type == "self_reported_claim"
    assert result.claim_context.responsibility == "individual"
    assert result.claim_context.negated is False
    assert len(result.evidence) == 1
    assert result.evidence[0].excerpt == "PostgreSQL"


def test_criterion_query_text_handles_null_skill() -> None:
    c_presence = SkillPresenceCriterion.model_construct(
        id=uuid.uuid4(),
        name="Skill Presence",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig.model_construct(skill=None),
    )
    assert _criterion_query_text(c_presence) == ""
