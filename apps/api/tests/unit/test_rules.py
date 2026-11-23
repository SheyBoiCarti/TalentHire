"""Unit tests for pure evidence-backed criterion rules (T015)."""

from uuid import UUID

import pytest

from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.rules import assess_fact
from app.modules.evaluation.types import POINTS, RuleResult, result
from app.modules.vacancies.criteria import (
    CertificationCriterion,
    CredentialConfig,
    QualificationCriterion,
    SkillConfig,
    SkillContextConfig,
    SkillContextCriterion,
    SkillPresenceCriterion,
)

FIXED_CRITERION_ID = UUID("00000000-0000-0000-0000-000000000001")
FIXED_ATTR_ID_1 = UUID("11111111-1111-1111-1111-111111111111")
FIXED_ATTR_ID_2 = UUID("22222222-2222-2222-2222-222222222222")


def sql_context_criterion() -> SkillContextCriterion:
    return SkillContextCriterion(
        id=FIXED_CRITERION_ID,
        name="SQL proficiency in production",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_context",
        evaluation_config=SkillConfig(skill="SQL"),
    )


def sql_presence_criterion() -> SkillPresenceCriterion:
    return SkillPresenceCriterion(
        id=FIXED_CRITERION_ID,
        name="SQL skill presence",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="SQL"),
    )


@pytest.mark.parametrize(
    ("excerpt", "state", "matched_count"),
    [
        ("I wrote Python scripts for Excel spreadsheets.", "needs_review", 1),
        ("I built REST APIs with Python for a prototype.", "needs_review", 2),
        ("I built REST APIs with Python, never in production.", "needs_review", 0),
        ("I built a production REST API with Python.", "supported", 3),
        ("Skills: Python, production REST API built.", "needs_review", 0),
        ("I built REST APIs with Python. I used Python in production.", "needs_review", 2),
    ],
)
def test_scoped_skill_context_requires_cited_work_example(
    excerpt: str, state: str, matched_count: int
) -> None:
    criterion = sql_context_criterion().model_copy(update={
        "name": "Build production REST APIs with Python",
        "evaluation_config": SkillContextConfig(
            skill="Python",
            evidence_terms=[["built", "wrote"], ["REST API", "REST APIs"], ["production"]],
        ),
    })
    attribute = skill("Python").model_copy(update={
        "evidence": [EvidenceSpan(block_id="cv", start=0, end=len(excerpt), excerpt=excerpt)],
    })
    assessed = assess_fact(criterion, [attribute])
    assert assessed.state == state
    assert assessed.points == (100 if state == "supported" else None)
    assert assessed.evidence_ids == (str(attribute.id),)
    assert len(assessed.facts["matched_evidence_terms"]) == matched_count


def cert_criterion(accepted_names: list[str] | None = None) -> CertificationCriterion:
    return CertificationCriterion(
        id=FIXED_CRITERION_ID,
        name="Cloud Certification",
        priority="mandatory",
        weight=100,
        evaluation_strategy="certification",
        evaluation_config=CredentialConfig(
            accepted_names=accepted_names or ["AWS Certified Solutions Architect"]
        ),
    )


def qual_criterion(accepted_names: list[str] | None = None) -> QualificationCriterion:
    return QualificationCriterion(
        id=FIXED_CRITERION_ID,
        name="Relevant Degree",
        priority="mandatory",
        weight=100,
        evaluation_strategy="qualification",
        evaluation_config=CredentialConfig(
            accepted_names=accepted_names or ["Computer Science", "Software Engineering"]
        ),
    )


def skill(
    name: str,
    claim_type: str = "contextual_evidence",
    responsibility: str = "individual",
    negated: bool = False,
    confirmed: bool = True,
    scoreable: bool = True,
    attr_id: UUID = FIXED_ATTR_ID_1,
) -> ReviewedAttributeRead:
    return ReviewedAttributeRead(
        id=attr_id,
        kind="skill",
        facts={"name": name},
        evidence=[
            EvidenceSpan(
                block_id="block-0",
                start=0,
                end=10,
                excerpt=f"Demonstrated {name} evidence in production environment.",
            )
        ],
        claim_context=ClaimContext(
            claim_type=claim_type,  # type: ignore[arg-type]
            responsibility=responsibility,  # type: ignore[arg-type]
            negated=negated,
        ),
        confirmed=confirmed,
        scoreable=scoreable,
    )


def credential(
    name: str,
    kind: str = "certification",
    confirmed: bool = True,
    scoreable: bool = True,
    attr_id: UUID = FIXED_ATTR_ID_1,
) -> ReviewedAttributeRead:
    facts = {"name": name} if kind == "certification" else {"degree": name}
    return ReviewedAttributeRead(
        id=attr_id,
        kind=kind,  # type: ignore[arg-type]
        facts=facts,
        evidence=[
            EvidenceSpan(
                block_id="block-1",
                start=0,
                end=len(name),
                excerpt=name,
            )
        ],
        claim_context=ClaimContext(
            claim_type="contextual_evidence",
            responsibility="individual",
            negated=False,
        ),
        confirmed=confirmed,
        scoreable=scoreable,
    )


def test_similarity_does_not_prove_context():
    result = assess_fact(
        sql_context_criterion(),
        [skill("SQL", claim_type="ambiguous", responsibility="team")],
    )
    assert isinstance(result, RuleResult)
    assert result.state == "needs_review"
    assert result.points is None
    assert result.reasons == ("ambiguous_responsibility",)
    assert result.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_absence_is_unknown_not_contradicted():
    result = assess_fact(sql_presence_criterion(), [])
    assert (result.state, result.points) == ("not_demonstrated", None)
    assert result.reasons == ("no_evidence",)
    assert result.evidence_ids == ()


def test_java_vs_javascript_mismatch():
    java_criterion = SkillPresenceCriterion(
        id=FIXED_CRITERION_ID,
        name="Java programming",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="Java"),
    )
    res = assess_fact(java_criterion, [skill("JavaScript")])
    assert res.state == "not_demonstrated"
    assert res.points is None
    assert res.reasons == ("no_evidence",)
    assert res.evidence_ids == ()


@pytest.mark.parametrize(
    "raw_name,target_skill",
    [
        ("postgres", "postgresql"),
        ("PostgreSQL", "postgres"),
        ("js", "javascript"),
        ("JavaScript", "js"),
        ("sql", "SQL"),
    ],
)
def test_alias_exact_success(raw_name: str, target_skill: str):
    criterion = SkillPresenceCriterion(
        id=FIXED_CRITERION_ID,
        name=f"Skill {target_skill}",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill=target_skill),
    )
    res = assess_fact(criterion, [skill(raw_name)])
    assert res.state == "supported"
    assert res.points == 100
    assert res.reasons == ("explicit_presence",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_explicit_negation_zero():
    res = assess_fact(sql_presence_criterion(), [skill("SQL", negated=True)])
    assert res.state == "contradicted"
    assert res.points == 0
    assert res.reasons == ("explicit_contrary",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_positive_negative_conflict_null():
    attr_pos = skill("SQL", negated=False, attr_id=FIXED_ATTR_ID_1)
    attr_neg = skill("SQL", negated=True, attr_id=FIXED_ATTR_ID_2)
    res = assess_fact(sql_presence_criterion(), [attr_pos, attr_neg])
    assert res.state == "conflicting_evidence"
    assert res.points is None
    assert res.reasons == ("conflicting_claims",)
    assert res.evidence_ids == tuple(sorted([str(FIXED_ATTR_ID_1), str(FIXED_ATTR_ID_2)]))


def test_self_report_presence_and_context():
    attr_self = skill("SQL", claim_type="self_reported_claim", responsibility="individual")
    res_presence = assess_fact(sql_presence_criterion(), [attr_self])
    assert res_presence.state == "supported"
    assert res_presence.points == 100
    assert res_presence.reasons == ("explicit_presence",)

    res_context = assess_fact(sql_context_criterion(), [attr_self])
    assert res_context.state == "partially_supported"
    assert res_context.points == 50
    assert res_context.reasons == ("claim_without_context",)


def test_individual_contribution_context():
    attr_contrib = skill("SQL", claim_type="contextual_evidence", responsibility="individual")
    res = assess_fact(sql_context_criterion(), [attr_contrib])
    assert res.state == "supported"
    assert res.points == 100
    assert res.reasons == ("individual_contribution",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_unconfirmed_evidence_unresolved():
    attr_unconfirmed = skill("SQL", confirmed=False)
    res = assess_fact(sql_presence_criterion(), [attr_unconfirmed])
    assert res.state == "needs_review"
    assert res.points is None
    assert res.reasons == ("unconfirmed_evidence",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_unsupported_no_anchor_unscoreable():
    attr_unscoreable = skill("SQL", scoreable=False)
    res = assess_fact(sql_presence_criterion(), [attr_unscoreable])
    assert res.state == "not_demonstrated"
    assert res.points is None
    assert res.reasons == ("unscoreable",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_certification_exact_match_supported():
    attr_cert = credential("AWS Certified Solutions Architect", kind="certification")
    res = assess_fact(cert_criterion(), [attr_cert])
    assert res.state == "supported"
    assert res.points == 100
    assert res.reasons == ("accepted_credential",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_certification_unlisted_equivalence_unknown():
    attr_cert = credential("Google Professional Cloud Architect", kind="certification")
    res = assess_fact(cert_criterion(), [attr_cert])
    assert res.state == "not_demonstrated"
    assert res.points is None
    assert res.reasons == ("no_evidence",)
    assert res.evidence_ids == ()


def test_qualification_exact_match_supported():
    attr_qual = credential("Computer Science", kind="education")
    res = assess_fact(qual_criterion(), [attr_qual])
    assert res.state == "supported"
    assert res.points == 100
    assert res.reasons == ("accepted_credential",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_points_mapping_and_constructor():
    assert POINTS == {
        "supported": 100,
        "partially_supported": 50,
        "contradicted": 0,
        "not_demonstrated": None,
        "needs_review": None,
        "conflicting_evidence": None,
    }
    r = result("supported", "test_reason", ["e2", "e1", "e1"], {"key": "val"})
    assert r.state == "supported"
    assert r.points == 100
    assert r.reasons == ("test_reason",)
    assert r.evidence_ids == ("e1", "e2")
    assert r.facts == {"key": "val"}


def test_evidence_ids_sorted_stable():
    attr1 = skill("SQL", attr_id=FIXED_ATTR_ID_2)
    attr2 = skill("SQL", attr_id=FIXED_ATTR_ID_1)
    res = assess_fact(sql_presence_criterion(), [attr1, attr2])
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1), str(FIXED_ATTR_ID_2))


def test_semantic_only_skill_context_produces_needs_review():
    """ISSUE-016: Semantic-only skill hit matches and triggers needs_review with reason='semantic_only'."""
    attr = ReviewedAttributeRead(
        id=FIXED_ATTR_ID_1,
        kind="skill",
        facts={"name": "Relational DBs", "semantic_only": True},
        evidence=[
            EvidenceSpan(block_id="b1", start=0, end=10, excerpt="Relational DBs experience")
        ],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    res = assess_fact(sql_context_criterion(), [attr])
    assert res.state == "needs_review"
    assert res.points is None
    assert res.reasons == ("semantic_only",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)
    assert res.facts.get("semantic_only_count") == 1


def test_semantic_denial_cannot_contradict_or_conflict_with_exact_evidence():
    semantic_denial = ReviewedAttributeRead(
        id=FIXED_ATTR_ID_1,
        kind="skill",
        facts={"name": "Java", "semantic_only": True},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=16, excerpt="I never used Java")],
        claim_context=ClaimContext(
            claim_type="contextual_evidence", responsibility="individual", negated=True
        ),
        confirmed=True,
        scoreable=True,
    )
    exact_claim = semantic_denial.model_copy(update={
        "id": FIXED_ATTR_ID_2,
        "facts": {"name": "SQL"},
        "claim_context": ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
    })
    criterion = sql_context_criterion()
    review = assess_fact(criterion, [semantic_denial])
    assert review.state == "needs_review"
    assert review.points is None
    with_exact = assess_fact(criterion, [semantic_denial, exact_claim])
    assert with_exact.state == "supported"
    assert with_exact.evidence_ids == (str(FIXED_ATTR_ID_2),)


def test_semantic_only_skill_presence_produces_needs_review():
    """ISSUE-016: Semantic-only skill match on presence criterion produces needs_review / semantic_only."""
    attr = ReviewedAttributeRead(
        id=FIXED_ATTR_ID_1,
        kind="skill",
        facts={"name": "RDBMS", "semantic_only": True},
        evidence=[
            EvidenceSpan(block_id="b1", start=0, end=10, excerpt="RDBMS experience")
        ],
        claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    res = assess_fact(sql_presence_criterion(), [attr])
    assert res.state == "needs_review"
    assert res.points is None
    assert res.reasons == ("semantic_only",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


def test_exact_match_takes_precedence_over_semantic_only_in_context():
    """When an exact contextual match is present, it is supported despite semantic-only hit."""
    attr_exact = skill("SQL", claim_type="contextual_evidence", responsibility="individual", attr_id=FIXED_ATTR_ID_1)
    attr_semantic = ReviewedAttributeRead(
        id=FIXED_ATTR_ID_2,
        kind="skill",
        facts={"name": "Postgres-related", "semantic_only": True},
        evidence=[
            EvidenceSpan(block_id="b1", start=0, end=10, excerpt="Related tool")
        ],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )
    res = assess_fact(sql_context_criterion(), [attr_exact, attr_semantic])
    assert res.state == "supported"
    assert res.points == 100
    assert res.reasons == ("individual_contribution",)
    assert res.evidence_ids == (str(FIXED_ATTR_ID_1),)


@pytest.mark.parametrize("kind", ["employment", "project"])
def test_nested_work_skill_uses_cited_evidence_without_upgrading_a_bare_claim(kind):
    exemplar = skill("SQL").model_copy(
        update={"kind": kind, "facts": {"skills": ["SQL"]}}
    )
    result_attributed = assess_fact(sql_context_criterion(), [exemplar])
    assert result_attributed.reasons == ("individual_contribution",)
    assert result_attributed.evidence_ids == (str(exemplar.id),)

    bare = exemplar.model_copy(update={
        "claim_context": ClaimContext(claim_type="self_reported_claim", responsibility="individual")
    })
    assert assess_fact(sql_context_criterion(), [bare]).reasons == ("claim_without_context",)

    unrelated = exemplar.model_copy(update={"evidence": skill("Python").evidence})
    assert assess_fact(sql_context_criterion(), [unrelated]).reasons == ("no_evidence",)


def test_work_record_citing_a_separate_skills_list_cannot_demonstrate_that_skill():
    claim = skill("SQL").model_copy(update={
        "kind": "employment",
        "facts": {"skills": ["SQL"]},
        "evidence": [
            EvidenceSpan(
                block_id="block-0", start=0, end=30,
                excerpt="I wrote Python services. Skills: SQL.",
            ),
        ],
    })
    assert assess_fact(sql_context_criterion(), [claim]).reasons == ("claim_without_context",)



def test_legacy_employment_claim_keeps_explicit_first_person_work_evidence():
    claim = skill("SQL", claim_type="self_reported_claim").model_copy(update={
        "kind": "employment",
        "facts": {"skills": ["SQL"]},
        "evidence": [
            EvidenceSpan(
                block_id="block-0", start=0, end=len("I wrote SQL queries for reporting."),
                excerpt="I wrote SQL queries for reporting.",
            ),
        ],
    })
    assert assess_fact(sql_context_criterion(), [claim]).reasons == ("individual_contribution",)
