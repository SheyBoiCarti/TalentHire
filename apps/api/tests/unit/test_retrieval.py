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
    CertificationCriterion,
    CredentialConfig,
    DurationConfig,
    IndustryConfig,
    IndustrySpecificExperienceCriterion,
    QualificationCriterion,
    RoleConfig,
    RoleRelevantExperienceCriterion,
    ScopedSkillConfig,
    SkillConfig,
    SkillContextCriterion,
    SkillPresenceCriterion,
    SkillSpecificExperienceCriterion,
    TotalWorkExperienceCriterion,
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


def test_match_structured_role_relevant_handles_none_facts() -> None:
    criterion = RoleRelevantExperienceCriterion(
        id=uuid.uuid4(),
        name="Role Requirement",
        priority="mandatory",
        weight=10,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["Software Engineer", "Backend Developer"],
        ),
    )

    # 1. facts contains explicit None for role_labels, title, and skills
    attr_null_fields = _make_attr(
        "employment",
        {"title": None, "role_labels": None, "skills": None, "industry": None},
    )

    # 2. role_labels contains None alongside valid string
    attr_null_in_list = _make_attr(
        "employment",
        {"title": None, "role_labels": [None, "software engineer"]},
    )

    # 3. title is None but role_labels matches
    attr_matched_role = _make_attr(
        "employment",
        {"title": None, "role_labels": ["Backend Developer"]},
    )

    # 4. empty facts dict
    attr_empty = _make_attr("employment", {})

    # 5. Non-employment kind
    attr_skill = _make_attr("skill", {"name": "Python"})

    matched = _match_structured(
        criterion,
        [attr_null_fields, attr_null_in_list, attr_matched_role, attr_empty, attr_skill],
    )

    matched_ids = {m.id for m in matched}
    assert attr_null_fields.id not in matched_ids
    assert attr_empty.id not in matched_ids
    assert attr_skill.id not in matched_ids
    assert attr_null_in_list.id in matched_ids
    assert attr_matched_role.id in matched_ids
    assert len(matched) == 2


def test_match_structured_skill_specific_handles_none_facts() -> None:
    criterion = SkillSpecificExperienceCriterion(
        id=uuid.uuid4(),
        name="Python Experience",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_specific_experience",
        evaluation_config=ScopedSkillConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            skill="python",
        ),
    )

    # 1. facts contains explicit None for skills
    attr_null_skills = _make_attr("employment", {"skills": None})

    # 2. skills contains None alongside valid string
    attr_null_in_skills = _make_attr("employment", {"skills": [None, "Python"]})

    # 3. skill attribute with None name and canonical_name
    attr_null_skill_name = _make_attr("skill", {"name": None, "canonical_name": None})

    # 4. skill attribute matching target
    attr_matching_skill = _make_attr("skill", {"name": "Python", "canonical_name": None})

    matched = _match_structured(
        criterion,
        [attr_null_skills, attr_null_in_skills, attr_null_skill_name, attr_matching_skill],
    )

    matched_ids = {m.id for m in matched}
    assert attr_null_skills.id not in matched_ids
    assert attr_null_skill_name.id not in matched_ids
    assert attr_null_in_skills.id in matched_ids
    assert attr_matching_skill.id in matched_ids
    assert len(matched) == 2


def test_match_structured_industry_handles_none_facts() -> None:
    criterion = IndustrySpecificExperienceCriterion(
        id=uuid.uuid4(),
        name="Fintech Experience",
        priority="mandatory",
        weight=10,
        evaluation_strategy="industry_specific_experience",
        evaluation_config=IndustryConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_industries=["Fintech", "Banking"],
        ),
    )

    attr_null_ind = _make_attr("employment", {"industry": None})
    attr_match_ind = _make_attr("employment", {"industry": "Fintech"})
    attr_nomatch = _make_attr("employment", {"industry": "Healthcare"})

    matched = _match_structured(criterion, [attr_null_ind, attr_match_ind, attr_nomatch])
    assert len(matched) == 1
    assert matched[0].id == attr_match_ind.id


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


def test_match_structured_skill_context_handles_none_facts() -> None:
    criterion = SkillContextCriterion(
        id=uuid.uuid4(),
        name="Postgres Context",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_context",
        evaluation_config=SkillConfig(skill="postgresql"),
    )

    attr_null_name = _make_attr("skill", {"name": None, "canonical_name": None})
    attr_match = _make_attr("skill", {"canonical_name": "postgresql"})

    matched = _match_structured(criterion, [attr_null_name, attr_match])
    assert len(matched) == 1
    assert matched[0].id == attr_match.id


def test_match_structured_qualification_handles_none_facts() -> None:
    criterion = QualificationCriterion(
        id=uuid.uuid4(),
        name="Degree",
        priority="mandatory",
        weight=10,
        evaluation_strategy="qualification",
        evaluation_config=CredentialConfig(accepted_names=["Bachelor of Science", "BSc"]),
    )

    attr_null_fields = _make_attr(
        "education",
        {"name": None, "degree": None, "field_of_study": None},
    )
    attr_match_degree = _make_attr(
        "education",
        {"name": None, "degree": "Bachelor of Science", "field_of_study": None},
    )

    matched = _match_structured(criterion, [attr_null_fields, attr_match_degree])
    assert len(matched) == 1
    assert matched[0].id == attr_match_degree.id


def test_match_structured_certification_handles_none_facts() -> None:
    criterion = CertificationCriterion(
        id=uuid.uuid4(),
        name="Cert",
        priority="mandatory",
        weight=10,
        evaluation_strategy="certification",
        evaluation_config=CredentialConfig(accepted_names=["AWS Architect"]),
    )

    attr_null_cert = _make_attr("certification", {"name": None})
    attr_match_cert = _make_attr("certification", {"name": "AWS Architect"})

    matched = _match_structured(criterion, [attr_null_cert, attr_match_cert])
    assert len(matched) == 1
    assert matched[0].id == attr_match_cert.id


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

    c_qual = QualificationCriterion(
        id=uuid.uuid4(),
        name="Degree",
        priority="mandatory",
        weight=10,
        evaluation_strategy="qualification",
        evaluation_config=CredentialConfig(accepted_names=["BSc", "MSc"]),
    )
    assert _criterion_query_text(c_qual) == "BSc, MSc"

    c_exp = TotalWorkExperienceCriterion(
        id=uuid.uuid4(),
        name="Work Experience",
        priority="mandatory",
        weight=10,
        evaluation_strategy="total_work_experience",
        evaluation_config=DurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )
    assert _criterion_query_text(c_exp) == "Work Experience"

    c_role = RoleRelevantExperienceCriterion(
        id=uuid.uuid4(),
        name="Role",
        priority="mandatory",
        weight=10,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["Engineer", "Developer"],
        ),
    )
    assert _criterion_query_text(c_role) == "Engineer, Developer"

    c_ind = IndustrySpecificExperienceCriterion(
        id=uuid.uuid4(),
        name="Industry",
        priority="mandatory",
        weight=10,
        evaluation_strategy="industry_specific_experience",
        evaluation_config=IndustryConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_industries=["Fintech"],
        ),
    )
    assert _criterion_query_text(c_ind) == "Fintech"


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

    criterion = RoleRelevantExperienceCriterion(
        id=uuid.uuid4(),
        name="Lead Role",
        priority="mandatory",
        weight=10,
        evaluation_strategy="role_relevant_experience",
        evaluation_config=RoleConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
            accepted_roles=["Lead Developer"],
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

    c_context = SkillContextCriterion.model_construct(
        id=uuid.uuid4(),
        name="Skill Context",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_context",
        evaluation_config=SkillConfig.model_construct(skill=None),
    )
    assert _criterion_query_text(c_context) == ""

    c_specific = SkillSpecificExperienceCriterion.model_construct(
        id=uuid.uuid4(),
        name="Skill Specific",
        priority="mandatory",
        weight=10,
        evaluation_strategy="skill_specific_experience",
        evaluation_config=ScopedSkillConfig.model_construct(skill=None),
    )
    assert _criterion_query_text(c_specific) == ""
