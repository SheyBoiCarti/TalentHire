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


def _nine_criteria() -> list[Any]:
    return CriterionSet.model_validate({
        "criteria": [
            {
                "id": str(uuid4()),
                "name": "Applied Python duration",
                "priority": "mandatory",
                "weight": 20,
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
                "weight": 25,
                "evaluation_strategy": "skill_context",
                "evaluation_config": {
                    "skill": "SQL",
                    "alternative_skills": ["PostgreSQL", "MySQL"],
                    "evidence_terms": [["query optimization", "query tuning"], ["production"]],
                },
            },
            {
                "id": str(uuid4()),
                "name": "Computer Science degree",
                "priority": "mandatory",
                "weight": 10,
                "evaluation_strategy": "qualification",
                "evaluation_config": {"accepted_names": ["Computer Science"]},
            },
            {
                "id": str(uuid4()),
                "name": "AWS Data Engineer certification",
                "priority": "preferred",
                "weight": 10,
                "evaluation_strategy": "certification",
                "evaluation_config": {"accepted_names": ["AWS Certified Data Engineer - Associate"]},
            },
            {
                "id": str(uuid4()),
                "name": "Built production data APIs",
                "priority": "preferred",
                "weight": 15,
                "evaluation_strategy": "work_evidence",
                "evaluation_config": {"requirement": "Built and maintained production data APIs"},
            },
            {
                "id": str(uuid4()),
                "name": "Overall professional experience",
                "priority": "preferred",
                "weight": 5,
                "evaluation_strategy": "total_work_experience",
                "evaluation_config": {
                    "minimum_months": 24,
                    "accepted_work_types": ["full_time", "contract"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
            {
                "id": str(uuid4()),
                "name": "Data Engineer role duration",
                "priority": "preferred",
                "weight": 5,
                "evaluation_strategy": "role_relevant_experience",
                "evaluation_config": {
                    "accepted_roles": ["Data Engineer"],
                    "minimum_months": 24,
                    "accepted_work_types": ["full_time"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
            {
                "id": str(uuid4()),
                "name": "Financial Services tenure",
                "priority": "preferred",
                "weight": 5,
                "evaluation_strategy": "industry_specific_experience",
                "evaluation_config": {
                    "accepted_industries": ["Financial Services"],
                    "minimum_months": 24,
                    "accepted_work_types": ["full_time"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
            {
                "id": str(uuid4()),
                "name": "Kubernetes familiarity",
                "priority": "preferred",
                "weight": 5,
                "evaluation_strategy": "skill_presence",
                "evaluation_config": {"skill": "Kubernetes"},
            },
        ]
    }).criteria


class _SequenceLLM:
    def __init__(self, payloads: list[Any]) -> None:
        self.payloads = list(payloads)
        self.calls: list[LLMRequest] = []

    def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
        self.calls.append(request)
        payload = self.payloads.pop(0)
        return StructuredResult(
            value=schema.model_validate(payload),
            provenance=Provenance("openrouter", "https://openrouter.ai/api/v1", "gemini", "1", request.prompt_revision),
            usage={},
        )


def test_th_l01_aria_imperfect_and_complete_shapes_and_oscar_noncontiguous_span() -> None:
    from app.modules.documents.evidence import ungrounded_fact_fields
    from app.modules.evaluation.work_evidence import SourceLocation, WorkEvidenceResult

    aria_p1 = (
        "ARIA BENNETT\n"
        "Data Engineer | Juniper Ledger | Financial Services\n"
        "Full-time | January 2020 - December 2023\n"
        "I used Python to build and maintain daily ledger ingestion pipelines.\n"
        "I performed SQL query optimization for production reconciliation jobs.\n"
        "I built and maintained production data APIs for account reconciliation.\n"
        "Contract Data Engineer | March 2021 - February 2022\n"
        "I used Python for parallel batch-processing work during that period."
    )
    aria_p2 = (
        "ARIA BENNETT | EDUCATION AND CERTIFICATIONS\n"
        "Bachelor of Science in Computer Science, North Harbor College, 2018\n"
        "AWS Certified Data Engineer - Associate, 2024\n"
        "Kubernetes is listed in my skills inventory."
    )
    aria_blocks = [
        SourceBlockDTO(anchor="pdf:p1:b1", text=aria_p1, ordinal=0),
        SourceBlockDTO(anchor="pdf:p2:b1", text=aria_p2, ordinal=1),
    ]
    aria_block_map = {"pdf:p1:b1": aria_p1, "pdf:p2:b1": aria_p2}

    def _span(block_id: str, text: str) -> dict[str, Any]:
        src = aria_block_map[block_id]
        s = src.index(text)
        return {"block_id": block_id, "start": s, "end": s + len(text), "excerpt": text}

    py_line = "I used Python to build and maintain daily ledger ingestion pipelines."
    contract_py_line = "I used Python for parallel batch-processing work during that period."
    sql_line = "I performed SQL query optimization for production reconciliation jobs."
    deg_line = "Bachelor of Science in Computer Science, North Harbor College, 2018"
    cert_line = "AWS Certified Data Engineer - Associate, 2024"
    k8s_line = "Kubernetes is listed in my skills inventory."

    # Shape 1: Aria imperfect extraction (short employment spans, empty credential evidence, invalid repeated Python offsets)
    aria_imperfect = {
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
                    "skills": ["Python", "SQL"],
                    "role_labels": ["Data Engineer"],
                },
                "evidence": [_span("pdf:p1:b1", py_line)],
            },
            {
                "kind": "employment",
                "facts": {
                    "title": "Data Engineer",
                    "work_type": "contract",
                    "start_date": {"value": "2021-03", "precision": "month"},
                    "end_date": {"value": "2022-02", "precision": "month"},
                    "skills": ["Python"],
                },
                "evidence": [_span("pdf:p1:b1", contract_py_line)],
            },
            {
                "kind": "education",
                "facts": {
                    "degree": "Bachelor of Science",
                    "field_of_study": "Computer Science",
                    "institution": "North Harbor College",
                    "end_date": {"value": "2018", "precision": "year"},
                },
                "evidence": [],
            },
            {
                "kind": "certification",
                "facts": {
                    "name": "AWS Certified Data Engineer - Associate",
                    "issue_date": {"value": "2024", "precision": "year"},
                },
                "evidence": [],
            },
            {
                "kind": "skill",
                "facts": {"name": "Python"},
                "evidence": [
                    {"block_id": "pdf:p1:b1", "start": 36, "end": 42, "excerpt": "Python"},
                    {"block_id": "pdf:p1:b1", "start": 167, "end": 173, "excerpt": "Python"},
                ],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
            },
            {
                "kind": "skill",
                "facts": {"name": "Kubernetes"},
                "evidence": [_span("pdf:p2:b1", k8s_line)],
            },
            {
                "kind": "skill",
                "facts": {"name": "SQL"},
                "evidence": [_span("pdf:p1:b1", sql_line)],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
            },
        ],
    }

    aria_repaired = {
        "attributes": [
            {
                "kind": "employment",
                "facts": aria_imperfect["attributes"][0]["facts"],
                "evidence": [
                    _span("pdf:p1:b1", "Data Engineer | Juniper Ledger | Financial Services"),
                    _span("pdf:p1:b1", "Full-time | January 2020 - December 2023"),
                    _span("pdf:p1:b1", py_line),
                    _span("pdf:p1:b1", sql_line),
                ],
            },
            {
                "kind": "employment",
                "facts": aria_imperfect["attributes"][1]["facts"],
                "evidence": [
                    _span("pdf:p1:b1", "Contract Data Engineer | March 2021 - February 2022"),
                    _span("pdf:p1:b1", contract_py_line),
                ],
            },
            {
                "kind": "education",
                "facts": aria_imperfect["attributes"][2]["facts"],
                "evidence": [_span("pdf:p2:b1", deg_line)],
            },
            {
                "kind": "certification",
                "facts": aria_imperfect["attributes"][3]["facts"],
                "evidence": [_span("pdf:p2:b1", cert_line)],
            },
            {
                "kind": "skill",
                "facts": {"name": "Python"},
                "evidence": [_span("pdf:p1:b1", py_line)],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
            },
        ]
    }

    llm1 = _SequenceLLM([aria_imperfect, aria_repaired])
    profile1 = extract_profile(aria_blocks, llm1)
    assert len(llm1.calls) == 2
    assert llm1.calls[1].prompt_revision == "extract_v2_evidence_repair"
    assert all(a.scoreable for a in profile1.attributes)

    criteria = _nine_criteria()
    we_crit = next(c for c in criteria if c.evaluation_strategy == "work_evidence")
    api_line = "I built and maintained production data APIs for account reconciliation."
    aria_we = {
        str(we_crit.id): WorkEvidenceResult(
            state="demonstrated",
            source=SourceLocation(
                block_id="pdf:p1:b1",
                start=aria_p1.index(api_line),
                end=aria_p1.index(api_line) + len(api_line),
            ),
        )
    }

    reviewed1 = [ReviewedAttributeRead.from_model({"id": uuid4(), **a.model_dump()}) for a in profile1.attributes]
    bd1, gaps1, total1 = evaluate_cv(criteria, reviewed1, aria_block_map, date(2026, 11, 28), aria_we)
    assert total1 == Decimal(100)
    assert gaps1 == []
    assert [row["earned_points"] for row in bd1] == [20, 25, 10, 10, 15, 5, 5, 5, 5]
    # Overlapping contract adds 0 months to Aria's 48-month total
    assert bd1[0]["facts"]["confirmed_months"] == 48
    assert bd1[5]["facts"]["confirmed_months"] == 48
    assert deg_line in bd1[2]["citations"][0]["excerpt"]
    assert cert_line in bd1[3]["citations"][0]["excerpt"]

    # Shape 2: Aria complete extraction -> 100/100 in 1 pass (no repair call needed)
    emp1_end = aria_p1.index("\nContract Data Engineer")
    aria_complete = {
        "suggested_display_name": "ARIA BENNETT",
        "attributes": [
            {
                "kind": "employment",
                "facts": aria_imperfect["attributes"][0]["facts"],
                "evidence": [{"block_id": "pdf:p1:b1", "start": aria_p1.index("Data Engineer"), "end": emp1_end, "excerpt": aria_p1[aria_p1.index("Data Engineer"):emp1_end]}],
            },
            {
                "kind": "employment",
                "facts": aria_imperfect["attributes"][1]["facts"],
                "evidence": [_span("pdf:p1:b1", "Contract Data Engineer | March 2021 - February 2022\n" + contract_py_line)],
            },
            aria_repaired["attributes"][2],
            aria_repaired["attributes"][3],
            aria_repaired["attributes"][4],
            aria_imperfect["attributes"][5],
            aria_imperfect["attributes"][6],
        ],
    }
    llm2 = _SequenceLLM([aria_complete])
    profile2 = extract_profile(aria_blocks, llm2)
    assert len(llm2.calls) == 1
    reviewed2 = [ReviewedAttributeRead.from_model({"id": uuid4(), **a.model_dump()}) for a in profile2.attributes]
    bd2, gaps2, total2 = evaluate_cv(criteria, reviewed2, aria_block_map, date(2026, 11, 28), aria_we)
    assert total2 == Decimal(100)
    assert gaps2 == []
    assert [row["earned_points"] for row in bd2] == [20, 25, 10, 10, 15, 5, 5, 5, 5]

    # Shape 3: Oscar noncontiguous joined span skipping intervening degree line -> 85/100 without repair call
    oscar_p1 = (
        "OSCAR VALE\n"
        "Data Engineer | Birch Trading | Financial Services\n"
        "Full-time | January 2021 - June 2023\n"
        "I used Python for reconciliation and SQL query optimization in production.\n"
        "Bachelor of Science in Computer Science, Granite College, 2017\n"
        "I built and maintained production data APIs for cash reconciliation."
    )
    oscar_blocks = [SourceBlockDTO(anchor="pdf:p1:b1", text=oscar_p1, ordinal=0)]
    oscar_joined = (
        "Data Engineer | Birch Trading | Financial Services\n"
        "Full-time | January 2021 - June 2023\n"
        "I used Python for reconciliation and SQL query optimization in production.\n"
        "I built and maintained production data APIs for cash reconciliation."
    )
    oscar_py_line = "I used Python for reconciliation and SQL query optimization in production."
    oscar_deg_line = "Bachelor of Science in Computer Science, Granite College, 2017"
    oscar_api_line = "I built and maintained production data APIs for cash reconciliation."
    oscar_payload = {
        "suggested_display_name": "OSCAR VALE",
        "attributes": [
            {
                "kind": "employment",
                "facts": {
                    "title": "Data Engineer",
                    "employer": "Birch Trading",
                    "industry": "Financial Services",
                    "work_type": "full_time",
                    "start_date": {"value": "2021-01", "precision": "month"},
                    "end_date": {"value": "2023-06", "precision": "month"},
                    "skills": [],
                },
                # Wrong offsets AND noncontiguous joined excerpt skipping degree line
                "evidence": [{"block_id": "pdf:p1:b1", "start": 28, "end": 207, "excerpt": oscar_joined}],
            },
            {
                "kind": "skill",
                "facts": {"name": "Python"},
                "evidence": [{"block_id": "pdf:p1:b1", "start": oscar_p1.index(oscar_py_line), "end": oscar_p1.index(oscar_py_line) + len(oscar_py_line), "excerpt": oscar_py_line}],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
            },
            {
                "kind": "skill",
                "facts": {"name": "SQL"},
                "evidence": [{"block_id": "pdf:p1:b1", "start": oscar_p1.index(oscar_py_line), "end": oscar_p1.index(oscar_py_line) + len(oscar_py_line), "excerpt": oscar_py_line}],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
            },
            {
                "kind": "education",
                "facts": {
                    "degree": "Bachelor of Science",
                    "field_of_study": "Computer Science",
                    "institution": "Granite College",
                    "end_date": {"value": "2017", "precision": "year"},
                },
                "evidence": [{"block_id": "pdf:p1:b1", "start": oscar_p1.index(oscar_deg_line), "end": oscar_p1.index(oscar_deg_line) + len(oscar_deg_line), "excerpt": oscar_deg_line}],
            },
        ],
    }
    llm3 = _SequenceLLM([oscar_payload])
    oscar_profile = extract_profile(oscar_blocks, llm3)
    assert len(llm3.calls) == 1
    oscar_emp = next(a for a in oscar_profile.attributes if a.kind == "employment")
    assert oscar_emp.scoreable is True
    assert len(oscar_emp.evidence) == 2
    assert all(oscar_p1[s.start:s.end] == s.excerpt for s in oscar_emp.evidence)
    assert "Python" in oscar_emp.facts.skills

    oscar_we = {
        str(we_crit.id): WorkEvidenceResult(
            state="demonstrated",
            source=SourceLocation(
                block_id="pdf:p1:b1",
                start=oscar_p1.index(oscar_api_line),
                end=oscar_p1.index(oscar_api_line) + len(oscar_api_line),
            ),
        )
    }
    oscar_reviewed = [ReviewedAttributeRead.from_model({"id": uuid4(), **a.model_dump()}) for a in oscar_profile.attributes]
    oscar_bd, oscar_gaps, oscar_total = evaluate_cv(
        criteria, oscar_reviewed, {"pdf:p1:b1": oscar_p1}, date(2026, 11, 28), oscar_we
    )
    assert oscar_total == Decimal(85)
    assert oscar_gaps == []
    assert [row["earned_points"] for row in oscar_bd] == [20, 25, 10, 0, 15, 5, 5, 5, 0]
    assert oscar_bd[0]["facts"]["confirmed_months"] == 30

    # Unsupported short work sentence without tied dates/work_type earns 0 duration & surfaces extraction gaps
    short_emp = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={
            "title": "Data Engineer",
            "work_type": "full_time",
            "start_date": {"value": "2020-01", "precision": "month"},
            "end_date": {"value": "2023-12", "precision": "month"},
            "skills": ["Python"],
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=len("I used Python for reporting."), excerpt="I used Python for reporting.")],
        scoreable=True,
    )
    assert set(ungrounded_fact_fields(short_emp)) >= {"title", "work_type", "start_date", "end_date"}
    short_bd, _, short_total = evaluate_cv(
        [criteria[0].model_copy(update={"weight": 100})],
        [short_emp],
        {"b1": "I used Python for reporting."},
        date(2026, 11, 28),
    )
    assert short_total is None
    assert short_bd[0]["earned_points"] == 0


def test_th_l01_two_adjacent_jobs_keep_distinct_dates_and_skills() -> None:
    cv_text = (
        "Data Engineer | Acme Corp | Financial Services\n"
        "Full-time | January 2020 - December 2021\n"
        "I used SQL for reporting.\n"
        "Analyst | Beta Corp | Retail\n"
        "Part-time | January 2022 - December 2023\n"
        "I used Python for automation."
    )
    def _span(text: str) -> dict[str, Any]:
        s = cv_text.index(text)
        return {"block_id": "b1", "start": s, "end": s + len(text), "excerpt": text}

    profile = extract_profile(
        [SourceBlockDTO(anchor="b1", text=cv_text, ordinal=0)],
        _StubLLM({
            "attributes": [
                {
                    "kind": "employment",
                    "facts": {
                        "title": "Data Engineer",
                        "employer": "Acme Corp",
                        "industry": "Financial Services",
                        "work_type": "full_time",
                        "start_date": {"value": "2020-01", "precision": "month"},
                        "end_date": {"value": "2021-12", "precision": "month"},
                        "skills": [],
                    },
                    "evidence": [_span("Data Engineer | Acme Corp | Financial Services\nFull-time | January 2020 - December 2021\nI used SQL for reporting.")],
                },
                {
                    "kind": "employment",
                    "facts": {
                        "title": "Analyst",
                        "employer": "Beta Corp",
                        "industry": "Retail",
                        "work_type": "part_time",
                        "start_date": {"value": "2022-01", "precision": "month"},
                        "end_date": {"value": "2023-12", "precision": "month"},
                        "skills": [],
                    },
                    "evidence": [_span("Analyst | Beta Corp | Retail\nPart-time | January 2022 - December 2023\nI used Python for automation.")],
                },
                {
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": [_span("I used SQL for reporting.")],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                },
                {
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [_span("I used Python for automation.")],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                },
            ]
        }),
    )
    emps = [a for a in profile.attributes if a.kind == "employment"]
    assert emps[0].facts.skills == ["SQL"]
    assert emps[1].facts.skills == ["Python"]

    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "Full-time Python",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_specific_experience",
            "evaluation_config": {
                "skill": "Python",
                "minimum_months": 12,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
            },
        }]
    }).criteria
    reviewed = [ReviewedAttributeRead.from_model({"id": uuid4(), **a.model_dump()}) for a in profile.attributes]
    bd, gaps, total = evaluate_cv(criteria, reviewed, {"b1": cv_text}, date(2026, 11, 28))
    assert total is None
    assert bd[0]["earned_points"] == 0
    assert gaps == ["Full-time Python"]


def test_th_r01_clause_actor_attribution_controls_and_stored_profiles() -> None:
    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "Python in production",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {"skill": "Python", "evidence_terms": [["production"]]},
        }]
    }).criteria

    personal_sent = "I used Python to automate production reconciliation."
    colleague_sent = "I built dashboards, while a colleague used Python to automate production reconciliation."

    # 1. Extraction + ranking on personal control vs colleague boundary (with self_reported_claim + individual)
    for sent, expected_points, expected_claim in [
        (personal_sent, 100, "contextual_evidence"),
        (colleague_sent, 0, "self_reported_claim"),
    ]:
        profile = extract_profile(
            [SourceBlockDTO(anchor="docx:p2", text=sent, ordinal=0)],
            _StubLLM({
                "attributes": [{
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [{"block_id": "docx:p2", "start": 0, "end": len(sent), "excerpt": sent}],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                }]
            }),
        )
        assert profile.attributes[0].claim_context.claim_type == expected_claim
        reviewed = [ReviewedAttributeRead.from_model({"id": uuid4(), **a.model_dump()}) for a in profile.attributes]
        bd, gaps, total = evaluate_cv(criteria, reviewed, {"docx:p2": sent}, date(2026, 11, 28))
        assert bd[0]["earned_points"] == expected_points
        if expected_points == 100:
            assert total == Decimal(100)
            assert gaps == []
        else:
            assert total is None
            assert gaps == ["Python in production"]

    # 2. Already-extracted/stored profile with claim_type="contextual_evidence", responsibility="individual"
    stored_colleague = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "Python"},
        evidence=[EvidenceSpan(block_id="docx:p2", start=0, end=len(colleague_sent), excerpt=colleague_sent)],
        claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=False),
        scoreable=True,
    )
    bd_stored, gaps_stored, total_stored = evaluate_cv(
        criteria, [stored_colleague], {"docx:p2": colleague_sent}, date(2026, 11, 28)
    )
    assert total_stored is None
    assert bd_stored[0]["earned_points"] == 0
    assert bd_stored[0]["reason_code"] == "ambiguous_responsibility"
    assert gaps_stored == ["Python in production"]

    # 3. Third-party, team, skills-list, denial vs individual-within-team clauses
    for rejected in (
        "I built dashboards and my teammate wrote Python scripts for production.",
        "I worked with a colleague who used Python in production.",
        "Python was used by a colleague in production.",
        "My team used Python in production.",
        "We used Python in production.",
        "Skills: Python, production.",
        "I never used Python in production.",
    ):
        attr = ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "Python"},
            evidence=[EvidenceSpan(block_id="b1", start=0, end=len(rejected), excerpt=rejected)],
            claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual"),
            scoreable=True,
        )
        bd_r, _, _ = evaluate_cv(criteria, [attr], {"b1": rejected}, date(2026, 11, 28))
        assert bd_r[0]["earned_points"] == 0, f"Expected 0 for: {rejected}"

    for accepted in (
        "Our team maintained the platform, and I used Python to automate production reconciliation.",
        "Working with my team, I used Python in production.",
        "My team built dashboards; I personally wrote Python scripts to automate production reconciliation.",
    ):
        attr = ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "Python"},
            evidence=[EvidenceSpan(block_id="b1", start=0, end=len(accepted), excerpt=accepted)],
            claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual"),
            scoreable=True,
        )
        bd_a, _, tot_a = evaluate_cv(criteria, [attr], {"b1": accepted}, date(2026, 11, 28))
        assert bd_a[0]["earned_points"] == 100, f"Expected 100 for: {accepted}"
        assert tot_a == Decimal(100)


def test_th_l02_preserves_context_specific_denials_and_alternatives_with_inventory() -> None:
    inv_line = "Skills inventory: Python, SQL, spreadsheets."
    denial_line = "I have never performed SQL query optimization."
    blocks = {"docx:p4": inv_line, "docx:p5": denial_line}

    sql_context_with_alts = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL query optimization",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {
                "skill": "SQL",
                "alternative_skills": ["PostgreSQL", "MySQL"],
                "evidence_terms": [["query optimization", "query tuning"], ["production"]],
            },
        }]
    }).criteria
    sql_context_no_alts = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL query optimization",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {
                "skill": "SQL",
                "alternative_skills": [],
                "evidence_terms": [["query optimization", "query tuning"], ["production"]],
            },
        }]
    }).criteria
    sql_presence = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL familiarity",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_presence",
            "evaluation_config": {"skill": "SQL"},
        }]
    }).criteria

    inventory_attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "SQL"},
        evidence=[EvidenceSpan(block_id="docx:p4", start=0, end=len(inv_line), excerpt=inv_line)],
        claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual", negated=False),
        scoreable=True,
    )

    for negated_name in ("SQL query optimization", "SQL"):
        denial_attr = ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": negated_name},
            evidence=[EvidenceSpan(block_id="docx:p5", start=0, end=len(denial_line), excerpt=denial_line)],
            claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual", negated=True),
            scoreable=True,
        )
        attrs = [inventory_attr, denial_attr]

        # 1. With alternatives -> 0 points, unresolved overall, denial linked, PostgreSQL/MySQL unresolved
        bd_alts, gaps_alts, total_alts = evaluate_cv(sql_context_with_alts, attrs, blocks, date(2026, 11, 28))
        assert total_alts is None
        assert gaps_alts == ["SQL query optimization"]
        assert bd_alts[0]["earned_points"] == 0
        assert bd_alts[0]["state"] == "not_demonstrated"
        assert [c["excerpt"] for c in bd_alts[0]["citations"]] == [denial_line]
        assert bd_alts[0]["citations"][0]["block_id"] == "docx:p5"
        assert bd_alts[0]["facts"]["contradicted_skills"] == ["SQL"]
        assert bd_alts[0]["facts"]["unresolved_alternatives"] == ["PostgreSQL", "MySQL"]

        # 2. Without alternatives -> verified contextual contradiction
        bd_no_alts, _, total_no_alts = evaluate_cv(sql_context_no_alts, attrs, blocks, date(2026, 11, 28))
        assert total_no_alts == Decimal(0)
        assert bd_no_alts[0]["state"] == "contradicted"
        assert bd_no_alts[0]["reason_code"] == "explicit_contrary"
        assert bd_no_alts[0]["citations"][0]["excerpt"] == denial_line

        # 3. Separate SQL presence check still accepts the skills-list entry
        bd_pres, gaps_pres, total_pres = evaluate_cv(sql_presence, attrs, blocks, date(2026, 11, 28))
        assert total_pres == Decimal(100)
        assert gaps_pres == []
        assert bd_pres[0]["state"] == "supported"
        assert bd_pres[0]["citations"][0]["excerpt"] == inv_line

        # 4. Verified PostgreSQL passage satisfying both context groups earns full points
        pg_line = "I performed PostgreSQL query optimization for production reconciliation jobs."
        pg_attr = ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "PostgreSQL"},
            evidence=[EvidenceSpan(block_id="docx:p6", start=0, end=len(pg_line), excerpt=pg_line)],
            claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=False),
            scoreable=True,
        )
        bd_pg, gaps_pg, total_pg = evaluate_cv(
            sql_context_with_alts, [*attrs, pg_attr], {**blocks, "docx:p6": pg_line}, date(2026, 11, 28)
        )
        assert total_pg == Decimal(100)
        assert gaps_pg == []
        assert bd_pg[0]["earned_points"] == 100
        assert bd_pg[0]["citations"][0]["excerpt"] == pg_line

        # 5. Conflicting claims about the same use preserve conflicting-evidence handling
        pos_sql = "I performed SQL query optimization in production."
        pos_attr = ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "SQL"},
            evidence=[EvidenceSpan(block_id="docx:p7", start=0, end=len(pos_sql), excerpt=pos_sql)],
            claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=False),
            scoreable=True,
        )
        bd_conf, _, total_conf = evaluate_cv(
            sql_context_no_alts, [*attrs, pos_attr], {**blocks, "docx:p7": pos_sql}, date(2026, 11, 28)
        )
        assert total_conf is None
        assert bd_conf[0]["state"] == "conflicting_evidence"
        assert bd_conf[0]["reason_code"] == "conflicting_claims"


def test_th_r01_work_evidence_downgrades_colleague_clause_even_when_llm_says_demonstrated() -> None:
    from app.modules.evaluation.work_evidence import search_work_evidence

    colleague_blocks = {
        "docx:p2": "I built dashboards, while a colleague built production data APIs."
    }
    criterion = WorkEvidenceCriterion(
        id=uuid4(),
        name="Built production data APIs",
        priority="mandatory",
        weight=100,
        evaluation_strategy="work_evidence",
        evaluation_config=WorkEvidenceConfig(requirement="Built and maintained production data APIs"),
    )

    class _Emb:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.0]

    class _LLMMisclassifiedColleague:
        def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
            reqs = json.loads(request.blocks[0].text)
            cid = reqs[0]["criterion_id"]
            pid = reqs[0]["allowed_passages"][0]
            val = schema.model_validate({
                "decisions": [{
                    "criterion_id": cid,
                    "state": "demonstrated",
                    "passage_id": pid,
                    "quote": colleague_blocks["docx:p2"],
                    "action": "built",
                    "object": "production data APIs",
                }]
            })
            return StructuredResult(val, Provenance("test", "local", "m", "1", "test"), {})

    res = search_work_evidence([criterion], colleague_blocks, _Emb(), _LLMMisclassifiedColleague(), 2)
    outcome, citations = assess_work_evidence(res[str(criterion.id)], colleague_blocks)
    assert outcome.state == "needs_review"
    assert outcome.points is None
    assert outcome.reasons == ("work_evidence_related",)
    assert citations[0].excerpt == colleague_blocks["docx:p2"]


@pytest.mark.parametrize(
    "denial_text",
    [
        "I have no experience with SQL or Python.",
        "I have never used SQL in my career.",
        "I do not know SQL well.",
    ],
)
def test_th_l02_general_denials_with_trailing_words_remain_contradicted(denial_text: str) -> None:
    from app.modules.evaluation.matching import is_context_specific_denial

    attr = ReviewedAttributeRead(
        id=uuid4(),
        kind="skill",
        facts={"name": "SQL"},
        evidence=[EvidenceSpan(block_id="b1", start=0, end=len(denial_text), excerpt=denial_text)],
        claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual", negated=True),
        scoreable=True,
    )
    assert is_context_specific_denial("SQL", attr) is False

    criteria = CriterionSet.model_validate({
        "criteria": [
            {
                "id": str(uuid4()),
                "name": "SQL presence",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_presence",
                "evaluation_config": {"skill": "SQL"},
            },
            {
                "id": str(uuid4()),
                "name": "SQL duration",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_specific_experience",
                "evaluation_config": {
                    "skill": "SQL",
                    "minimum_months": 12,
                    "accepted_work_types": ["full_time"],
                    "duration_policy_version": "calendar_month_union_v1",
                },
            },
        ]
    }).criteria

    bd, _, total = evaluate_cv(criteria, [attr], {"b1": denial_text}, date(2026, 11, 28))
    assert total == Decimal(0)
    assert [row["state"] for row in bd] == ["contradicted", "contradicted"]


@pytest.mark.parametrize("denial_name", ["SQL", "SQL query optimization"])
def test_th_l02_context_specific_denial_does_not_conflict_with_unrelated_skill_context(
    denial_name: str,
) -> None:
    reporting_text = "I used SQL for reporting."
    denial_text = "I have never performed SQL query optimization."
    blocks = {"b1": reporting_text, "b2": denial_text}

    criteria = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "SQL reporting",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "skill_context",
            "evaluation_config": {"skill": "SQL", "evidence_terms": [["reporting"]]},
        }]
    }).criteria

    attrs = [
        ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": "SQL"},
            evidence=[EvidenceSpan(block_id="b1", start=0, end=len(reporting_text), excerpt=reporting_text)],
            claim_context=ClaimContext(claim_type="contextual_evidence", responsibility="individual", negated=False),
            scoreable=True,
        ),
        ReviewedAttributeRead(
            id=uuid4(),
            kind="skill",
            facts={"name": denial_name},
            evidence=[EvidenceSpan(block_id="b2", start=0, end=len(denial_text), excerpt=denial_text)],
            claim_context=ClaimContext(claim_type="self_reported_claim", responsibility="individual", negated=True),
            scoreable=True,
        ),
    ]

    bd, gaps, total = evaluate_cv(criteria, attrs, blocks, date(2026, 11, 28))
    assert total == Decimal(100)
    assert gaps == []
    assert bd[0]["state"] == "supported"
    assert bd[0]["earned_points"] == 100
    assert bd[0]["citations"][0]["excerpt"] == reporting_text


def test_th_l01_field_in_source_agreement_between_extraction_gaps_and_ranking_scoring() -> None:
    from app.modules.documents.evidence import field_in_source, ungrounded_fact_fields

    # Multi-whitespace matches via boundary-aware pattern, while substring "IT" in "written" is rejected
    assert field_in_source("Data  Engineer", "Senior Data\nEngineer at Acme") is True
    assert field_in_source("IT", "Written reports in Python") is False

    excerpt = "Senior Data\nEngineer | Financial Services\nFull-time | Jan 2020 - Dec 2023"
    emp = ReviewedAttributeRead(
        id=uuid4(),
        kind="employment",
        facts={
            "title": "Data  Engineer",
            "industry": "Financial Services",
            "work_type": "full_time",
            "start_date": {"value": "2020-01", "precision": "month"},
            "end_date": {"value": "2023-12", "precision": "month"},
        },
        evidence=[EvidenceSpan(block_id="b1", start=0, end=len(excerpt), excerpt=excerpt)],
        scoreable=True,
    )
    assert ungrounded_fact_fields(emp) == []

    role_criterion = CriterionSet.model_validate({
        "criteria": [{
            "id": str(uuid4()),
            "name": "Data Engineer role",
            "priority": "mandatory",
            "weight": 100,
            "evaluation_strategy": "role_relevant_experience",
            "evaluation_config": {
                "accepted_roles": ["Data  Engineer"],
                "minimum_months": 24,
                "accepted_work_types": ["full_time"],
                "duration_policy_version": "calendar_month_union_v1",
            },
        }]
    }).criteria
    bd, gaps, total = evaluate_cv(role_criterion, [emp], {"b1": excerpt}, date(2026, 11, 28))
    assert total == Decimal(100)
    assert gaps == []
    assert bd[0]["earned_points"] == 100
