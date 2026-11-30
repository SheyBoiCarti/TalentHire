import json
from uuid import uuid4

import pytest

from app.integrations.ai.ports import Provenance, StructuredResult
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.evaluation.work_evidence import (
    assess_work_evidence,
    match_employment_scopes,
    search_work_evidence,
)
from app.modules.vacancies.criteria import (
    ExperienceDurationConfig,
    ExperienceDurationCriterion,
    RequirementEvidenceConfig,
    RequirementEvidenceCriterion,
)


class Embeddings:
    def __init__(self, expected_query="Built backend APIs", *, fail_embed_docs=False):
        self.expected_query = expected_query
        self.fail_embed_docs = fail_embed_docs

    def embed_documents(self, texts):
        if self.fail_embed_docs:
            raise AssertionError("embed_documents should not be called when precomputed passages match")
        assert all("example.com" not in text for text in texts)
        return [[1.0, 0.0] if "Express" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, text):
        assert text == self.expected_query
        return [1.0, 0.0]


class EvidenceModel:
    def __init__(self, quote, action="", work_object="", state="demonstrated"):
        self.quote = quote
        self.action = action
        self.work_object = work_object
        self.state = state

    def generate_structured_output(self, request, schema):
        requirements, closest, *_ = request.blocks
        assert "example.com" not in closest.text
        (criterion,) = json.loads(requirements.text)
        assert closest.id == criterion["allowed_passages"][0]
        value = schema.model_validate({"decisions": [{
            "criterion_id": criterion["criterion_id"], "state": self.state,
            "passage_id": closest.id, "quote": self.quote,
            "action": self.action, "object": self.work_object,
        }]})
        return StructuredResult(value, Provenance("test", "local", "fixture", "1", "test"), {})


@pytest.mark.parametrize(("source", "quote", "action", "work_object", "state"), [
    (
        "Shipped authenticated routes with Express for order status.",
        "Shipped authenticated routes with Express for order status.",
        "Shipped", "authenticated routes", "supported",
    ),
    ("Skills: .NET, Express", ".NET, Express", ".NET", "Express", "needs_review"),
    (
        "I never built authenticated routes with Express.",
        "built authenticated routes with Express", "built", "authenticated routes", "needs_review",
    ),
    (
        "Express routes were built by a colleague.",
        "Express routes were built", "built", "Express routes", "needs_review",
    ),
    (
        "I maintained dashboards with a colleague who built Express routes.",
        "built Express routes", "built", "Express routes", "needs_review",
    ),
    (
        "Shipped authenticated routes with Express. I did not maintain the database.",
        "Shipped authenticated routes with Express.", "Shipped", "authenticated routes", "supported",
    ),
    (
        "Maintained a Windows desktop app in .NET and Express.",
        "Built authenticated routes with Express", "Built", "authenticated routes", "needs_review",
    ),
])
def test_semantic_search_checks_the_selected_quote(source, quote, action, work_object, state):
    criterion = RequirementEvidenceCriterion(
        id=uuid4(), name="Backend", priority="mandatory", weight=100,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(requirement="Built backend APIs", kind="work"),
    )
    contact = "talent@example.com\n"
    blocks = {f"other-{i}": f"Helped with office administration task {i}." for i in range(8)}
    blocks["work"] = contact + source
    evidence = search_work_evidence([criterion], blocks, Embeddings(), EvidenceModel(quote, action, work_object), 2)
    outcome, citations = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == state
    if state == "supported":
        assert citations[0].excerpt == quote
        assert citations[0].start == len(contact) + source.index(quote)
    if quote not in source:
        assert outcome.reasons == ("work_evidence_unverified",)
        assert citations == []


def test_credential_intent_accepts_equivalent_degree_without_work_verbs_and_boosts_edu_blocks():
    """Bachelor of Arts in Computer Science, Minor in Business satisfies Bachelor's in CS without action verbs."""
    degree_line = "Bachelor of Arts in Computer Science, Minor in Business, State University, 2020"
    blocks = {f"work-{i}": f"Senior Python backend developer building distributed microservices {i}." for i in range(10)}
    blocks["edu"] = degree_line

    edu_attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="education",
        facts={"degree": "Bachelor of Arts", "field_of_study": "Computer Science, Minor in Business"},
        evidence=[EvidenceSpan(block_id="edu", start=0, end=len(degree_line), excerpt=degree_line)],
        claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual"),
        confirmed=True,
        scoreable=True,
    )

    class _CredentialEmb:
        def embed_documents(self, texts):
            # Intentionally score work blocks higher than edu block to verify credential boost includes edu!
            return [[1.0, 0.0] if "distributed microservices" in t else [0.0, 1.0] for t in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    class _CredentialLLM:
        def generate_structured_output(self, request, schema):
            reqs = json.loads(request.blocks[0].text)
            crit = reqs[0]
            assert crit["kind"] == "credential"
            passage_map = {b.id: b.text for b in request.blocks[1:]}
            edu_pid = next(pid for pid in crit["allowed_passages"] if degree_line in passage_map[pid])
            val = schema.model_validate({"decisions": [{
                "criterion_id": crit["criterion_id"],
                "state": "demonstrated",
                "passage_id": edu_pid,
                "quote": degree_line,
                "action": "",
                "object": "",
            }]})
            return StructuredResult(val, Provenance("test", "local", "fixture", "1", "test"), {})

    criterion = RequirementEvidenceCriterion(
        id=uuid4(),
        name="CS Degree",
        priority="mandatory",
        weight=100,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(
            requirement="Bachelor's degree in Computer Science, Software Development, or a related field",
            kind="credential",
        ),
    )
    evidence = search_work_evidence(
        [criterion], blocks, _CredentialEmb(), _CredentialLLM(), 2, attributes=[edu_attr]
    )
    outcome, citations = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == "supported"
    assert outcome.points == 100
    assert citations[0].excerpt == degree_line


def test_credential_intent_rejects_negated_degree_as_related():
    blocks = {"edu": "Did not complete Bachelor of Science in Computer Science."}
    criterion = RequirementEvidenceCriterion(
        id=uuid4(),
        name="CS Degree",
        priority="mandatory",
        weight=100,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(
            requirement="Bachelor's degree in Computer Science",
            kind="credential",
        ),
    )
    evidence = search_work_evidence(
        [criterion],
        blocks,
        Embeddings(expected_query="Bachelor's degree in Computer Science"),
        EvidenceModel("Bachelor of Science in Computer Science"),
        2,
    )
    outcome, _ = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == "needs_review"
    assert outcome.reasons == ("work_evidence_related",)


def test_general_intent_verifies_domain_background_without_action_verbs():
    blocks = {"work": "Five years operating inside HIPAA-regulated healthcare environments."}
    criterion = RequirementEvidenceCriterion(
        id=uuid4(),
        name="Healthcare domain",
        priority="mandatory",
        weight=100,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(
            requirement="Experience in regulated healthcare environments",
            kind="general",
        ),
    )
    evidence = search_work_evidence(
        [criterion],
        blocks,
        Embeddings(expected_query="Experience in regulated healthcare environments"),
        EvidenceModel(blocks["work"]),
        2,
    )
    outcome, citations = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == "supported"
    assert outcome.points == 100
    assert citations[0].excerpt == blocks["work"]


def test_external_passage_retrieval_avoids_embedding_documents_again():
    blocks = {"work": "Shipped authenticated routes with Express for order status."}
    criterion = RequirementEvidenceCriterion(
        id=uuid4(),
        name="Backend",
        priority="mandatory",
        weight=100,
        evaluation_strategy="requirement_evidence",
        evaluation_config=RequirementEvidenceConfig(requirement="Built backend APIs", kind="work"),
    )
    evidence = search_work_evidence(
        [criterion],
        blocks,
        Embeddings(fail_embed_docs=True),
        EvidenceModel(blocks["work"], "Shipped", "authenticated routes"),
        2,
        retrieve=lambda _query, _passages, _limit: [0],
    )
    outcome, _ = assess_work_evidence(evidence[str(criterion.id)], blocks)
    assert outcome.state == "supported"


@pytest.mark.parametrize(("quote", "expected"), [
    ("Backend Developer | FinTech", "include"),
    ("Software Engineer | Financial Services", "unresolved"),
    ("Store Clerk | Retail", "unresolved"),
])
def test_match_employment_scopes_verifies_verbatim_quotes_and_excludes_unrelated_roles(quote, expected):
    emp_backend = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={"title": "Backend Developer", "industry": "FinTech"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=27, excerpt="Backend Developer | FinTech")],
        scoreable=True,
    )
    emp_retail = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={"title": "Store Clerk", "industry": "Retail"},
        evidence=[EvidenceSpan(block_id="b2", start=0, end=20, excerpt="Store Clerk | Retail")],
        scoreable=True,
    )
    criterion = ExperienceDurationCriterion(
        id=uuid4(),
        name="Backend engineering experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=24,
            scope_description="Software Engineer in Financial Services",
        ),
    )

    class _ScopeLLM:
        def generate_structured_output(self, request, schema):
            crits = json.loads(request.blocks[0].text)
            recs = json.loads(request.blocks[1].text)
            decisions = []
            for rec in recs:
                if "Backend Developer" in rec["title"]:
                    decisions.append({
                        "criterion_id": crits[0]["criterion_id"],
                        "record_id": rec["record_id"],
                        "decision": "include",
                        "quote": quote,
                    })
                else:
                    decisions.append({
                        "criterion_id": crits[0]["criterion_id"],
                        "record_id": rec["record_id"],
                        "decision": "exclude",
                        "quote": "",
                    })
            return StructuredResult(
                schema.model_validate({"decisions": decisions}),
                Provenance("test", "local", "fixture", "1", "test"),
                {},
            )

    matches = match_employment_scopes(
        [criterion],
        [emp_backend, emp_retail],
        {"b1": "Backend Developer | FinTech", "b2": "Store Clerk | Retail"},
        _ScopeLLM(),
    )
    assert matches[str(criterion.id)][str(emp_backend.id)] == expected
    assert matches[str(criterion.id)][str(emp_retail.id)] == "exclude"
