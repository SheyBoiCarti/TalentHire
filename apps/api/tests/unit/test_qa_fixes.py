"""Unit regression tests covering TH-01 through TH-11 domain and validation fixes."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.integrations.ai.ports import LLMRequest, Provenance, ProviderConfig, StructuredResult
from app.modules.candidates.profile_schemas import ReviewedAttributeRead
from app.modules.documents.evidence import ground_skill_citation, validate_evidence
from app.modules.documents.extraction import extract_profile
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.documents.schemas import SourceBlockDTO
from app.modules.evaluation.ranking import RankingInputs
from app.modules.evaluation.ranking_scoring import evaluate_cv
from app.modules.evaluation.work_evidence import assess_work_evidence, search_work_evidence
from app.modules.settings.schemas import ConfigWrite
from app.modules.settings.schemas import TestWrite as ProviderTestWrite
from app.modules.settings.service import probe_llm
from app.modules.vacancies.criteria import CriterionSet, WorkEvidenceConfig, WorkEvidenceCriterion


class _StubLLM:
    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
        return StructuredResult(
            value=self.payload,
            provenance=Provenance("openrouter", "https://openrouter.ai/api/v1", "test", "1", request.prompt_revision),
            usage={},
        )


def test_th01_ranking_inputs_separates_provider_failures_from_file_failures() -> None:
    doc_id = uuid4()
    job_id = uuid4()
    for provider_err in ("unsupported_model", "unavailable", "rate_limited", "invalid_key", "invalid_output"):
        item = RankingInputs(
            app_id=uuid4(),
            candidate_id=uuid4(),
            name="Aria Bennett",
            document_id=doc_id,
            filename="Aria Bennett.pdf",
            profile_id=None,
            job_id=job_id,
            job_status="failed",
            error=provider_err,
            shortlisted=False,
            latest_note=None,
        )
        assert item.state(active=True, scored=False, score=None) == "extraction_failed"

    for file_err in ("empty_document", "corrupted_document", "encrypted_pdf", "page_limit_exceeded"):
        item = RankingInputs(
            app_id=uuid4(),
            candidate_id=uuid4(),
            name="Oscar Vale",
            document_id=doc_id,
            filename="Oscar Vale unreadable.pdf",
            profile_id=None,
            job_id=job_id,
            job_status="failed",
            error=file_err,
            shortlisted=False,
            latest_note=None,
        )
        assert item.state(active=True, scored=False, score=None) == "needs_file"


def test_th01_probe_llm_reports_basic_connection_scope() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"ok": True})}}]})

    cfg = ProviderConfig(
        provider="openai",
        model="gpt-4.1-mini",
        base_url=None,
        hosted=True,
        destination_consent=True,
        adapter_revision="1",
    )
    res = probe_llm(cfg, "key", transport=httpx.MockTransport(handler))
    assert res.ok is True
    assert res.scope == "basic_connection"


def test_th02_unrelated_citations_rejected_and_duplicates_collapsed() -> None:
    page1 = "I used Python to build and maintain daily ledger ingestion pipelines."
    page2 = "Kubernetes is listed in my skills inventory."
    blocks = [
        SourceBlockDTO(anchor="pdf:p1:b1", text=page1, ordinal=0),
        SourceBlockDTO(anchor="pdf:p2:b1", text=page2, ordinal=1),
    ]
    k8s_span = {"block_id": "pdf:p2:b1", "start": 0, "end": len(page2), "excerpt": page2}
    py_span = {"block_id": "pdf:p1:b1", "start": 0, "end": len(page1), "excerpt": page1}

    profile = extract_profile(
        blocks,
        _StubLLM({
            "suggested_display_name": "Aria Bennett",
            "attributes": [
                {"kind": "skill", "facts": {"name": "Kubernetes"}, "evidence": [k8s_span]},
                {"kind": "skill", "facts": {"name": "Python"}, "evidence": [k8s_span]},
                {"kind": "skill", "facts": {"name": "SQL"}, "evidence": [k8s_span]},
                {"kind": "education", "facts": {"field_of_study": "Computer Science"}, "evidence": [k8s_span]},
                {"kind": "skill", "facts": {"name": "Python"}, "evidence": [py_span]},
                {"kind": "skill", "facts": {"name": "Python"}, "evidence": [py_span]},
            ],
        }),
    )

    k8s_attrs = [a for a in profile.attributes if getattr(a.facts, "name", None) == "Kubernetes"]
    py_attrs = [a for a in profile.attributes if getattr(a.facts, "name", None) == "Python"]
    sql_attrs = [a for a in profile.attributes if getattr(a.facts, "name", None) == "SQL"]
    edu_attrs = [a for a in profile.attributes if a.kind == "education"]

    assert len(k8s_attrs) == 1
    assert k8s_attrs[0].scoreable is True
    assert len(sql_attrs) == 1 and sql_attrs[0].scoreable is False
    assert len(edu_attrs) == 1 and edu_attrs[0].scoreable is False
    # One unrelated Python (unscoreable) and one deduplicated valid Python (scoreable)
    assert len(py_attrs) == 2
    assert sum(1 for a in py_attrs if a.scoreable) == 1
    assert sum(1 for a in py_attrs if not a.scoreable) == 1

    # Alias relevance still works (Postgres -> PostgreSQL)
    pg_block = {"b1": "Built Postgres replication."}
    valid_alias, reason = validate_evidence(
        {
            "kind": "skill",
            "facts": {"name": "PostgreSQL"},
            "evidence": [{"block_id": "b1", "start": 0, "end": len(pg_block["b1"]), "excerpt": pg_block["b1"]}],
        },
        pg_block,
    )
    assert valid_alias is True and reason is None

    # Ranking never awards points on an unrelated citation even if scoreable=True
    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "Python",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_presence",
            "evaluation_config": {"skill": "Python"},
        }]
    }).criteria
    forced_unrelated = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "Python"},
        evidence=[EvidenceSpan(**k8s_span)],
        scoreable=True,
    )
    breakdown, _, total = evaluate_cv(criteria, [forced_unrelated], {"pdf:p2:b1": page2}, date(2026, 11, 27))
    assert total is None
    assert breakdown[0]["earned_points"] == 0


def test_th03_aria_dated_python_and_contextual_sql_earn_full_points() -> None:
    p1 = (
        "ARIA BENNETT\n"
        "Data Engineer | Juniper Ledger | Financial Services\n"
        "Full-time | January 2020 - December 2023\n"
        "I used Python to build and maintain daily ledger ingestion pipelines.\n"
        "I performed SQL query optimization for production reconciliation jobs.\n"
        "I built and maintained production data APIs for account reconciliation.\n"
        "Contract Data Engineer | March 2021 - February 2022\n"
        "I used Python for parallel batch-processing work during that period."
    )
    p2 = (
        "ARIA BENNETT | EDUCATION AND CERTIFICATIONS\n"
        "Bachelor of Science in Computer Science, North Harbor College, 2018\n"
        "AWS Certified Data Engineer - Associate, 2024\n"
        "Kubernetes is listed in my skills inventory."
    )
    blocks = [
        SourceBlockDTO(anchor="pdf:p1:b1", text=p1, ordinal=0),
        SourceBlockDTO(anchor="pdf:p2:b1", text=p2, ordinal=1),
    ]
    role1_end = p1.index("\nContract Data Engineer")
    role1_span = {"block_id": "pdf:p1:b1", "start": 0, "end": role1_end, "excerpt": p1[:role1_end]}
    sql_line = "I performed SQL query optimization for production reconciliation jobs."
    sql_start = p1.index(sql_line)
    sql_span = {"block_id": "pdf:p1:b1", "start": sql_start, "end": sql_start + len(sql_line), "excerpt": sql_line}
    py_line = "I used Python to build and maintain daily ledger ingestion pipelines."
    py_start = p1.index(py_line)
    py_span = {"block_id": "pdf:p1:b1", "start": py_start, "end": py_start + len(py_line), "excerpt": py_line}

    # Reproduce LLM omitting employment.skills and classifying Aria's SQL sentence as self_reported_claim
    profile = extract_profile(
        blocks,
        _StubLLM({
            "suggested_display_name": "ARIA BENNETT",
            "attributes": [
                {
                    "kind": "employment",
                    "facts": {
                        "title": "Data Engineer",
                        "employer": "Juniper Ledger",
                        "industry": "Financial Services",
                        "work_type": "full_time",
                        "start_date": {"value": "2020-01", "precision": "month"},
                        "end_date": {"value": "2023-12", "precision": "month"},
                        "skills": [],
                    },
                    "evidence": [role1_span],
                },
                {
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [py_span],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": [sql_span],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                },
            ],
        }),
    )

    emp = next(a for a in profile.attributes if a.kind == "employment")
    assert "Python" in emp.facts.skills
    sql_attr = next(a for a in profile.attributes if a.kind == "skill" and a.facts.name == "SQL")
    assert sql_attr.claim_context.claim_type == "contextual_evidence"

    criteria = CriterionSet.model_validate({
        "criteria": [
            {
                "id": str(uuid4()),
                "name": "Applied Python duration",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_specific_experience",
                "evaluation_config": {
                    "skill": "Python",
                    "minimum_months": 24,
                    "accepted_work_types": ["full_time"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
            {
                "id": str(uuid4()),
                "name": "SQL query optimization",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_context",
                "evaluation_config": {
                    "skill": "SQL",
                    "alternative_skills": ["PostgreSQL", "MySQL"],
                    "evidence_terms": [["query optimization", "query tuning"], ["production"]],
                },
            },
        ]
    }).criteria

    reviewed = [
        ReviewedAttributeRead.from_model({"id": uuid4(), **attr.model_dump()})
        for attr in profile.attributes
    ]
    breakdown, gaps, total = evaluate_cv(
        criteria, reviewed, {"pdf:p1:b1": p1, "pdf:p2:b1": p2}, date(2026, 11, 27)
    )
    assert total == Decimal(100)
    assert gaps == []
    assert [b["earned_points"] for b in breakdown] == [50, 50]


def test_th03_team_and_negated_skills_in_employment_earn_zero_duration_and_context_credit() -> None:
    block_text = (
        "MATEO RIVERS\n"
        "Data Engineer | Fern Lab | Education\n"
        "Full-time | January 2020 - December 2023\n"
        "Skills: Python, SQL.\n"
        "My team used Python for ETL pipelines.\n"
        "I never used Python in production.\n"
        "My team used SQL for reporting."
    )
    role_span = {"block_id": "b1", "start": 0, "end": len(block_text), "excerpt": block_text}
    team_py = "My team used Python for ETL pipelines."
    neg_py = "I never used Python in production."
    team_sql = "My team used SQL for reporting."
    list_py = "Skills: Python, SQL."

    def _span(text: str) -> dict[str, Any]:
        s = block_text.index(text)
        return {"block_id": "b1", "start": s, "end": s + len(text), "excerpt": text}

    # Even if the LLM mistakenly attaches contextual_evidence/individual to team or negated spans,
    # _link_work_skills must NOT promote them into employment.facts.skills.
    profile = extract_profile(
        [SourceBlockDTO(anchor="b1", text=block_text, ordinal=0)],
        _StubLLM({
            "suggested_display_name": "MATEO RIVERS",
            "attributes": [
                {
                    "kind": "employment",
                    "facts": {
                        "title": "Data Engineer",
                        "employer": "Fern Lab",
                        "work_type": "full_time",
                        "start_date": {"value": "2020-01", "precision": "month"},
                        "end_date": {"value": "2023-12", "precision": "month"},
                        "skills": [],
                    },
                    "evidence": [role_span],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [_span(list_py)],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [_span(team_py)],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "team", "negated": False},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [_span(neg_py)],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": True},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": [_span(team_sql)],
                    # Misclassified individual responsibility on team-subject text must still be blocked
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                },
            ],
        }),
    )

    emp = next(a for a in profile.attributes if a.kind == "employment")
    assert emp.facts.skills == []

    criteria = CriterionSet.model_validate({
        "criteria": [
            {
                "id": str(uuid4()),
                "name": "Applied Python duration",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_specific_experience",
                "evaluation_config": {
                    "skill": "Python",
                    "minimum_months": 12,
                    "accepted_work_types": ["full_time"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
            {
                "id": str(uuid4()),
                "name": "Python ETL context",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_context",
                "evaluation_config": {
                    "skill": "Python",
                    "evidence_terms": [["ETL", "pipelines"]],
                },
            },
        ]
    }).criteria

    # Also verify direct evaluation of an employment attribute with negated/team Python citations
    # inside an otherwise individual employment record awards 0 points for duration and context.
    emp_only = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={
            "title": "Data Engineer",
            "work_type": "full_time",
            "start_date": {"value": "2020-01", "precision": "month"},
            "end_date": {"value": "2023-12", "precision": "month"},
            "skills": [],
        },
        evidence=[EvidenceSpan(**role_span)],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=False),
        scoreable=True,
    )
    breakdown, gaps, total = evaluate_cv(criteria, [emp_only], {"b1": block_text}, date(2026, 11, 27))
    assert total is None
    assert [b["earned_points"] for b in breakdown] == [0, 0]
    assert set(gaps) == {"Applied Python duration", "Python ETL context"}


def test_th04_repeated_short_citations_recover_qualified_cv_without_guessing_or_crediting_denial() -> None:
    nico_text = (
        "Nico Field\n"
        "Platform Support Associate | Orchard Desk 14\n"
        "Full-time | April 2022 - July 2025\n"
        "Skills: SQL and ticket triage.\n"
        "I used SQL to investigate customer-reported reconciliation issues."
    )
    # ground_skill_citation must NOT guess which repeated "SQL" occurrence invalid offsets meant
    ambiguous = ground_skill_citation(
        {"pdf:p1:b1": nico_text},
        EvidenceSpan(block_id="pdf:p1:b1", start=75, end=80, excerpt="SQL"),
    )
    assert (ambiguous.start, ambiguous.end) == (75, 80)

    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL presence",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_presence",
            "evaluation_config": {"skill": "SQL"},
        }]
    }).criteria

    # 1. Repeated-token fixture with invalid offsets recovers via exact verified source passages
    repeated_attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "SQL"},
        evidence=[ambiguous],
        claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual"),
        scoreable=False,
    )
    breakdown, gaps, total = evaluate_cv(criteria, [repeated_attr], {"pdf:p1:b1": nico_text}, date(2026, 11, 27))
    assert total == Decimal(100)
    assert gaps == []
    assert breakdown[0]["state"] == "supported"
    assert [c["excerpt"] for c in breakdown[0]["citations"]] == [
        "Skills: SQL and ticket triage.",
        "I used SQL to investigate customer-reported reconciliation issues.",
    ]

    # 2. Explicit denial is never credited (even if offsets were invalid)
    denial_text = "Skills: none.\nI have no experience with SQL."
    denial_attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "SQL"},
        evidence=[EvidenceSpan(block_id="pdf:p1:b1", start=0, end=3, excerpt="SQL")],
        scoreable=False,
    )
    denial_bd, denial_gaps, denial_total = evaluate_cv(
        criteria, [denial_attr], {"pdf:p1:b1": denial_text}, date(2026, 11, 27)
    )
    assert denial_total == Decimal(0)
    assert denial_bd[0]["state"] == "contradicted"
    assert denial_gaps == ["SQL presence"]
    assert denial_bd[0]["citations"][0]["excerpt"] == "I have no experience with SQL."

    # 3. Ambiguous skill claim with valid exact span (scoreable=False) MUST remain not_demonstrated
    ambig_text = "Course syllabus mentioned SQL."
    ambig_attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "SQL"},
        evidence=[EvidenceSpan(block_id="pdf:p1:b1", start=0, end=len(ambig_text), excerpt=ambig_text)],
        claim_context=ClaimContext(claim_type="ambiguous", responsibility="unknown"),
        scoreable=False,
    )
    ambig_bd, ambig_gaps, ambig_total = evaluate_cv(
        criteria, [ambig_attr], {"pdf:p1:b1": ambig_text}, date(2026, 11, 27)
    )
    assert ambig_total is None
    assert ambig_bd[0]["state"] == "not_demonstrated"
    assert ambig_bd[0]["earned_points"] == 0
    assert ambig_gaps == ["SQL presence"]

    # 4. Additional negation phrasings ("SQL: none", "Zero SQL experience") are never credited,
    # while "zero-downtime SQL migrations" stays positive.
    for phrase in ("SQL: none", "Zero SQL experience"):
        neg_bd, _, neg_total = evaluate_cv(
            criteria,
            [
                ReviewedAttributeRead(
                    id=uuid4(),
                    kind="skill",
                    facts={"name": "SQL"},
                    evidence=[EvidenceSpan(block_id="pdf:p1:b1", start=0, end=3, excerpt="SQL")],
                    scoreable=False,
                )
            ],
            {"pdf:p1:b1": f"Skills summary\n{phrase}"},
            date(2026, 11, 27),
        )
        assert neg_total == Decimal(0)
        assert neg_bd[0]["state"] == "contradicted"

    pos_phrase = "Built zero-downtime SQL migrations."
    pos_bd, _, pos_total = evaluate_cv(
        criteria,
        [
            ReviewedAttributeRead(
                id=uuid4(),
                kind="skill",
                facts={"name": "SQL"},
                evidence=[EvidenceSpan(block_id="pdf:p1:b1", start=99, end=102, excerpt="SQL")],
                scoreable=False,
            )
        ],
        {"pdf:p1:b1": f"Skills: SQL\n{pos_phrase}"},
        date(2026, 11, 27),
    )
    assert pos_total == Decimal(100)
    assert pos_bd[0]["state"] == "supported"


def test_th09_hosted_consent_errors_name_destination_and_control() -> None:
    for schema_cls in (ProviderTestWrite, ConfigWrite):
        extra = {"expected_revision": 0} if schema_cls is ConfigWrite else {}
        with pytest.raises(ValidationError) as exc_info:
            schema_cls(
                provider="openrouter",
                model="openai/gpt-4.1-mini",
                hosted=True,
                destination_consent=False,
                **extra,
            )
        msg = str(exc_info.value)
        assert "https://openrouter.ai/api/v1" in msg
        assert "I consent to sending this capability's prompts to that destination" in msg

    # Local provider succeeds without hosted consent
    local = ProviderTestWrite(
        provider="ollama",
        model="llama3.2",
        base_url="http://localhost:11434",
        hosted=False,
        destination_consent=False,
    )
    assert local.hosted is False


def test_th10_unknown_alternatives_preserve_verified_denial_citation() -> None:
    denial = "I have never performed SQL query optimization."
    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL query optimization",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {
                "skill": "SQL",
                "alternative_skills": ["PostgreSQL", "MySQL"],
                "evidence_terms": [["query optimization"], ["production"]],
            },
        }]
    }).criteria
    attrs = [
        ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "SQL"},
            evidence=[EvidenceSpan(block_id="docx:p5", start=0, end=len(denial), excerpt=denial)],
            claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=True),
            confirmed=True,
            scoreable=True,
        )
    ]
    breakdown, gaps, total = evaluate_cv(criteria, attrs, {"docx:p5": denial}, date(2026, 11, 27))
    assert total is None
    assert gaps == ["SQL query optimization"]
    row = breakdown[0]
    assert row["state"] == "not_demonstrated"
    assert row["earned_points"] == 0
    assert row["citations"][0]["excerpt"] == denial
    assert row["facts"]["contradicted_skills"] == ["SQL"]
    assert row["facts"]["unresolved_alternatives"] == ["PostgreSQL", "MySQL"]
    assert "SQL" in row["reason"]
    assert "PostgreSQL" in row["reason"] and "MySQL" in row["reason"]


def test_th11_mateo_team_work_passage_surfaces_as_related_with_zero_points() -> None:
    mateo_blocks = {
        "docx:p1": "MATEO RIVERS",
        "docx:p2": "Data Engineer | Fern Lab | Education",
        "docx:p3": "Full-time | January 2024 - June 2024",
        "docx:p4": "Skills inventory: Python, SQL, spreadsheets.",
        "docx:p5": "I have never performed SQL query optimization.",
        "docx:p6": "My team maintained a production data API. I documented user feedback.",
        "docx:p7": "Bachelor of Arts in History, Cedar College, 2020",
        "docx:p8": "No AWS certifications.",
    }
    criterion = WorkEvidenceCriterion(
        id=uuid4(),
        name="Built production data APIs",
        priority="preferred",
        weight=20,
        evaluation_strategy="work_evidence",
        evaluation_config=WorkEvidenceConfig(requirement="Built and maintained production data APIs"),
    )

    class _Emb:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] if "data API" in t else [0.0, 1.0] for t in texts]

        def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.0]

    class _LLMMisclassifiedTeam:
        def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
            reqs = json.loads(request.blocks[0].text)
            cid = reqs[0]["criterion_id"]
            pid = reqs[0]["allowed_passages"][0]
            val = schema.model_validate({
                "decisions": [{
                    "criterion_id": cid,
                    "state": "demonstrated",
                    "passage_id": pid,
                    "quote": "My team maintained a production data API.",
                    "action": "maintained",
                    "object": "production data API",
                }]
            })
            return StructuredResult(val, Provenance("test", "local", "m", "1", "test"), {})

    class _LLMNoEvidence:
        def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
            reqs = json.loads(request.blocks[0].text)
            cid = reqs[0]["criterion_id"]
            val = schema.model_validate({
                "decisions": [{
                    "criterion_id": cid,
                    "state": "no_evidence",
                    "passage_id": "",
                    "quote": "",
                    "action": "",
                    "object": "",
                }]
            })
            return StructuredResult(val, Provenance("test", "local", "m", "1", "test"), {})

    for llm in (_LLMMisclassifiedTeam(), _LLMNoEvidence()):
        res = search_work_evidence([criterion], mateo_blocks, _Emb(), llm, 2)
        outcome, citations = assess_work_evidence(res[str(criterion.id)], mateo_blocks)
        assert outcome.state == "needs_review"
        assert outcome.points is None
        assert outcome.reasons == ("work_evidence_related",)
        assert citations and "My team maintained a production data API" in citations[0].excerpt

    # Individual ownership example (Aria) still earns full points
    aria_blocks = {"pdf:p1:b1": "I built and maintained production data APIs for account reconciliation."}

    class _LLMAria:
        def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
            reqs = json.loads(request.blocks[0].text)
            cid = reqs[0]["criterion_id"]
            pid = reqs[0]["allowed_passages"][0]
            val = schema.model_validate({
                "decisions": [{
                    "criterion_id": cid,
                    "state": "demonstrated",
                    "passage_id": pid,
                    "quote": aria_blocks["pdf:p1:b1"],
                    "action": "built",
                    "object": "production data APIs",
                }]
            })
            return StructuredResult(val, Provenance("test", "local", "m", "1", "test"), {})

    aria_res = search_work_evidence([criterion], aria_blocks, _Emb(), _LLMAria(), 2)
    aria_outcome, aria_citations = assess_work_evidence(aria_res[str(criterion.id)], aria_blocks)
    assert aria_outcome.state == "supported"
    assert aria_outcome.points == 100
    assert aria_citations[0].excerpt == aria_blocks["pdf:p1:b1"]
