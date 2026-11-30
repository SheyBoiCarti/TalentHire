"""T012 integration tests for vacancy criteria suggestions as unapproved drafts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.ports import LLMRequest, Provenance, StructuredResult
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.jobs.worker import WorkerContext, run_once
from app.modules.settings.models import AISetting
from app.modules.vacancies.schemas import VacancyRead
from app.modules.vacancies.suggestion_models import SuggestionRun
from app.modules.vacancies.suggestion_schema import (
    ProposedCriterion,
    SourceSpan,
    SuggestionDraft,
    validate_suggestion_sources,
)


class MockSuggestionProvider:
    """Mock LLM Provider that returns given draft or generates a grounded draft from description."""

    def __init__(self, response: Any = None) -> None:
        self.response = response
        self.calls: list[LLMRequest] = []

    def generate_structured_output(
        self, request: LLMRequest, schema: type[Any]
    ) -> StructuredResult:
        self.calls.append(request)
        if isinstance(self.response, Exception):
            raise self.response

        if self.response is not None:
            if isinstance(self.response, SuggestionDraft):
                val = self.response
            elif isinstance(self.response, dict):
                val = SuggestionDraft.model_validate(self.response)
            elif isinstance(self.response, list):
                val = SuggestionDraft(proposals=self.response)
            else:
                val = self.response
        else:
            # Default auto-grounded proposal from request block
            block = request.blocks[0]
            b_text = block.text
            proposals = []
            if "SQL" in b_text:
                s = b_text.find("SQL")
                e = s + 3
                proposals.append(
                    ProposedCriterion(
                        name="SQL",
                        evaluation_strategy="skill_presence",
                        evaluation_config={"skill": "SQL"},
                        source=SourceSpan(
                            block_id=block.id, start=s, end=e, excerpt="SQL"
                        ),
                        clarifications=[],
                    )
                )
            elif b_text.strip():
                word = b_text.strip().split()[0]
                s = b_text.find(word)
                e = s + len(word)
                proposals.append(
                    ProposedCriterion(
                        name=word,
                        evaluation_strategy="skill_presence",
                        evaluation_config={"skill": word},
                        source=SourceSpan(
                            block_id=block.id, start=s, end=e, excerpt=word
                        ),
                        clarifications=[],
                    )
                )
            val = SuggestionDraft(proposals=proposals)

        return StructuredResult(
            value=val,
            provenance=Provenance(
                "mock",
                "synthetic://mock",
                "synthetic-v1",
                "1",
                request.prompt_revision,
            ),
            usage={"prompt_tokens": 15, "completion_tokens": 25},
        )


@dataclass
class SuggestionCase:
    client: Any
    vacancy: VacancyRead
    factory: sessionmaker[Session]
    worker_context: WorkerContext
    queue: Queue

    def get_vacancy(self) -> VacancyRead:
        resp = self.client.get(f"/api/v1/vacancies/{self.vacancy.id}")
        assert resp.status_code == 200, resp.text
        return VacancyRead.model_validate(resp.json())

    def update_description(self, new_description: str) -> VacancyRead:
        current = self.get_vacancy()
        resp = self.client.patch(
            f"/api/v1/vacancies/{self.vacancy.id}",
            json={
                "description": new_description,
                "expected_revision": current.revision,
            },
        )
        assert resp.status_code == 200, resp.text
        return VacancyRead.model_validate(resp.json())

    def run_suggestion(self, provider: Any = None) -> JobRead:
        resp = self.client.post(f"/api/v1/vacancies/{self.vacancy.id}/suggestions")
        assert resp.status_code == 202, resp.text
        job_data = resp.json()

        ctx = self.worker_context
        ctx.provider_factory = provider if provider is not None else MockSuggestionProvider()

        ran = run_once(ctx)
        assert ran is True

        job_resp = self.client.get(f"/api/v1/jobs/{job_data['id']}")
        assert job_resp.status_code == 200, job_resp.text
        return JobRead.model_validate(job_resp.json())


@pytest.fixture
def suggestion_case(client, db_factory):
    # 1. Configure AI settings with consented LLM capability
    with db_factory() as session:
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.llm = {
            "config": {
                "provider": "openai",
                "model": "synthetic-model",
                "hosted": True,
                "destination_consent": True,
                "adapter_revision": "1",
            },
            "key_ref": "synthetic-key-ref",
        }
        setting.llm_revision = 1
        session.commit()

    # 2. Create open vacancy with description
    desc = "We are seeking a Backend Developer with SQL proficiency and 3 years experience."
    resp = client.post(
        "/api/v1/vacancies",
        json={"title": "Data Engineer", "description": desc},
    )
    assert resp.status_code == 201, resp.text
    vacancy_data = resp.json()
    vacancy_id = vacancy_data["id"]

    # 3. Create approved manual criteria version (SQL 100%)
    criteria_payload = [
        {
            "id": str(uuid.uuid4()),
            "name": "SQL",
            "evaluation_strategy": "skill_presence",
            "evaluation_config": {"skill": "SQL"},
            "priority": "mandatory",
            "weight": 100,
        }
    ]
    draft_resp = client.put(
        f"/api/v1/vacancies/{vacancy_id}/criteria/draft",
        json={"criteria": criteria_payload, "expected_revision": vacancy_data["revision"]},
    )
    assert draft_resp.status_code == 200, draft_resp.text
    draft_id = draft_resp.json()["id"]

    # Read updated vacancy to get revision
    v_resp = client.get(f"/api/v1/vacancies/{vacancy_id}")
    approve_resp = client.post(
        f"/api/v1/vacancies/{vacancy_id}/criteria/{draft_id}/approve",
        json={"expected_revision": v_resp.json()["revision"]},
    )
    assert approve_resp.status_code == 200, approve_resp.text

    current_v = VacancyRead.model_validate(client.get(f"/api/v1/vacancies/{vacancy_id}").json())
    assert current_v.active_criteria_version_id is not None

    queue = Queue(db_factory, registry)
    worker_context = WorkerContext(
        factory=db_factory,
        queue=queue,
        provider_factory=MockSuggestionProvider(),
    )

    return SuggestionCase(
        client=client,
        vacancy=current_v,
        factory=db_factory,
        worker_context=worker_context,
        queue=queue,
    )


def test_description_edit_stales_suggestion_not_criteria(suggestion_case):
    """Matches lines 302-310 of phase-03 plan: description edit marks suggestions stale but preserves active criteria."""
    c = suggestion_case  # fixture creates approved manual SQL100 + description
    active_id = c.vacancy.active_criteria_version_id
    c.run_suggestion()  # dispatch actual worker using synthetic provider
    c.update_description("Synthetic changed description")
    result = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert result["stale"] is True
    assert c.get_vacancy().active_criteria_version_id == active_id


def test_hallucinated_anchor_rejected(suggestion_case):
    """Hallucinated span offsets or incorrect block_id are rejected with 422 invalid_output."""
    c = suggestion_case
    current = c.get_vacancy()

    # Anchor offsets out of range and mismatched excerpt
    bad_proposal = ProposedCriterion(
        name="Hallucinated Skill",
        evaluation_strategy="skill_presence",
        evaluation_config={"skill": "Hallucinated Skill"},
        source=SourceSpan(
            block_id=f"description:{current.description_revision}",
            start=9000,
            end=9010,
            excerpt="Hallucinated",
        ),
        clarifications=[],
    )
    bad_draft = SuggestionDraft(proposals=[bad_proposal])

    # Direct validation check
    with pytest.raises(AppError) as exc_info:
        validate_suggestion_sources(
            bad_draft, current.description, current.description_revision
        )
    assert exc_info.value.code == "invalid_output"
    assert exc_info.value.status == 422

    # Worker dispatch fails and safe_error is invalid_output
    job = c.run_suggestion(provider=MockSuggestionProvider(bad_draft))
    assert job.status == "failed"
    assert job.safe_error == "invalid_output"

    # No suggestion run published
    res = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert res is None


def test_ambiguous_experience_scope_requires_scope_flag(suggestion_case):
    """Ambiguous '3 years' requires scope clarification flag in proposal."""
    c = suggestion_case
    c.update_description("3 years experience required.")
    current = c.get_vacancy()

    s = current.description.find("3 years experience")
    e = s + len("3 years experience")

    proposal = ProposedCriterion(
        name="Experience",
        evaluation_strategy="experience_duration",
        evaluation_config={
            "minimum_months": 36,
            "accepted_work_types": [],
            "duration_policy_version": "calendar_month_union_v1",
        },
        source=SourceSpan(
            block_id=f"description:{current.description_revision}",
            start=s,
            end=e,
            excerpt="3 years experience",
        ),
        clarifications=["unspecified experience scope"],
        priority=None,
        weight=None,
    )
    provider = MockSuggestionProvider([proposal])
    job = c.run_suggestion(provider=provider)
    assert job.status == "succeeded"

    result = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert result is not None
    assert result["stale"] is False
    assert len(result["draft"]["proposals"]) == 1
    prop = result["draft"]["proposals"][0]
    assert "unspecified experience scope" in prop["clarifications"]
    assert prop["priority"] is None
    assert prop["weight"] is None


def test_explicit_distinct_durations_split_no_inferred_sum(suggestion_case):
    """'5 years including 2 software' produces two proposed criteria with no inferred sum 7."""
    c = suggestion_case
    desc = "5 years experience including 2 years software."
    c.update_description(desc)
    current = c.get_vacancy()

    s1 = desc.find("5 years experience")
    e1 = s1 + len("5 years experience")
    s2 = desc.find("2 years software")
    e2 = s2 + len("2 years software")

    proposals = [
        ProposedCriterion(
            name="Total Experience",
            evaluation_strategy="experience_duration",
            evaluation_config={
                "minimum_months": 60,
                "accepted_work_types": [],
                "duration_policy_version": "calendar_month_union_v1",
            },
            source=SourceSpan(
                block_id=f"description:{current.description_revision}",
                start=s1,
                end=e1,
                excerpt="5 years experience",
            ),
            clarifications=[],
        ),
        ProposedCriterion(
            name="Software Experience",
            evaluation_strategy="experience_duration",
            evaluation_config={
                "minimum_months": 24,
                "scope_description": "software",
                "accepted_work_types": [],
                "duration_policy_version": "calendar_month_union_v1",
            },
            source=SourceSpan(
                block_id=f"description:{current.description_revision}",
                start=s2,
                end=e2,
                excerpt="2 years software",
            ),
            clarifications=[],
        ),
    ]

    job = c.run_suggestion(provider=MockSuggestionProvider(proposals))
    assert job.status == "succeeded"

    result = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert len(result["draft"]["proposals"]) == 2
    months = [p["evaluation_config"]["minimum_months"] for p in result["draft"]["proposals"]]
    assert 60 in months
    assert 24 in months
    assert 84 not in months  # No inferred sum of 7 years


def test_compound_requirements_flagged_for_split(suggestion_case):
    """Compound AND/OR requirements are flagged for manual splitting."""
    c = suggestion_case
    desc = "Requires Python and AWS or Azure experience."
    c.update_description(desc)
    current = c.get_vacancy()

    s = desc.find("Python and AWS or Azure")
    e = s + len("Python and AWS or Azure")

    proposal = ProposedCriterion(
        name="Python and AWS/Azure",
        evaluation_strategy="skill_presence",
        evaluation_config={"skill": "Python"},
        source=SourceSpan(
            block_id=f"description:{current.description_revision}",
            start=s,
            end=e,
            excerpt="Python and AWS or Azure",
        ),
        clarifications=["compound requirement: manual split required"],
    )

    job = c.run_suggestion(provider=MockSuggestionProvider([proposal]))
    assert job.status == "succeeded"

    result = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert len(result["draft"]["proposals"]) == 1
    assert "compound requirement: manual split required" in result["draft"]["proposals"][0]["clarifications"]


def test_stale_description_during_worker_call_prevents_publication(suggestion_case):
    """Description change between lease and publication fences the job and cancels it."""
    c = suggestion_case
    resp = c.client.post(f"/api/v1/vacancies/{c.vacancy.id}/suggestions")
    assert resp.status_code == 202
    job_id = resp.json()["id"]

    # Claim job lease
    lease = c.queue.claim(kinds=("vacancy.suggest",))
    assert lease is not None
    assert lease.job_id == uuid.UUID(job_id)

    # Concurrently update description before publication
    c.update_description("Modified description while worker was thinking")

    # Now execute handler with claimed lease
    from app.jobs.handlers.suggestions import handle_vacancy_suggest

    c.worker_context.active_lease = lease
    c.worker_context.provider_factory = MockSuggestionProvider()
    handle_vacancy_suggest(lease, c.worker_context)

    # Job must be cancelled due to stale revision
    job_status = c.client.get(f"/api/v1/jobs/{job_id}").json()
    assert job_status["status"] == "cancelled"
    assert job_status["safe_error"] == "stale_revision"

    # No suggestion run inserted
    assert c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json() is None


def test_stale_provider_revision_prevents_publication(suggestion_case):
    """LLM settings change between lease and publication cancels job and prevents publication."""
    c = suggestion_case
    resp = c.client.post(f"/api/v1/vacancies/{c.vacancy.id}/suggestions")
    assert resp.status_code == 202
    job_id = resp.json()["id"]

    lease = c.queue.claim(kinds=("vacancy.suggest",))
    assert lease is not None

    # Bump settings llm_revision
    with c.factory() as session:
        st = session.get(AISetting, 1)
        st.llm_revision += 1
        session.commit()

    from app.jobs.handlers.suggestions import handle_vacancy_suggest

    c.worker_context.active_lease = lease
    c.worker_context.provider_factory = MockSuggestionProvider()
    handle_vacancy_suggest(lease, c.worker_context)

    job_status = c.client.get(f"/api/v1/jobs/{job_id}").json()
    assert job_status["status"] == "cancelled"
    assert job_status["safe_error"] == "stale_revision"
    assert c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json() is None


def test_closed_vacancy_and_empty_description_rejected(suggestion_case):
    """Closed vacancies cannot request suggestions, and empty descriptions are rejected."""
    c = suggestion_case

    # 1. Empty description
    v_empty = c.client.post("/api/v1/vacancies", json={"title": "Empty Desc Role", "description": ""}).json()
    resp_empty = c.client.post(f"/api/v1/vacancies/{v_empty['id']}/suggestions")
    assert resp_empty.status_code == 422
    assert resp_empty.json()["error"]["code"] == "empty_description"

    # 2. Closed vacancy
    c.client.patch(
        f"/api/v1/vacancies/{c.vacancy.id}",
        json={"status": "closed", "expected_revision": c.get_vacancy().revision},
    )
    resp_closed = c.client.post(f"/api/v1/vacancies/{c.vacancy.id}/suggestions")
    assert resp_closed.status_code == 409
    assert resp_closed.json()["error"]["code"] == "vacancy_closed"


def test_suggestion_recovers_offsets_for_unique_exact_excerpt(suggestion_case):
    c = suggestion_case
    vacancy = c.update_description("Résumé review requires SQL.")
    proposal = ProposedCriterion(
        name="SQL",
        evaluation_strategy="skill_presence",
        evaluation_config={"skill": "SQL"},
        source=SourceSpan(
            block_id=f"description:{vacancy.description_revision}",
            start=25,
            end=28,
            excerpt="SQL",
        ),
    )
    provider = MockSuggestionProvider(SuggestionDraft(proposals=[proposal]))
    job = c.run_suggestion(provider=provider)

    assert job.status == "succeeded"
    assert len(provider.calls) == 1
    response = c.client.get(f"/api/v1/vacancies/{vacancy.id}/suggestions")
    assert response.status_code == 200
    span = response.json()["draft"]["proposals"][0]["source"]
    assert (span["start"], span["end"]) == (23, 26)


def test_suggestion_preserves_priority_and_surfaces_uncovered_requirements(suggestion_case):
    c = suggestion_case
    vacancy = c.update_description(
        "Required qualifications\n"
        "- Experience building production APIs with Python.\n"
        "- Familiarity with Git.\n"
        "- Work-order documentation.\n"
        "\nNice to have\n"
        "- Familiarity with Docker.\n"
        "\nCandidates can learn Kubernetes on the job."
    )
    proposals = []
    for skill, strategy, excerpt in (
        ("Python", "requirement_evidence", "building production APIs with Python"),
        ("Git", "skill_presence", "Familiarity with Git."),
        ("Docker", "skill_presence", "Familiarity with Docker."),
    ):
        start = vacancy.description.index(excerpt)
        proposals.append(ProposedCriterion(
            name=skill, evaluation_strategy=strategy,
            evaluation_config=(
                {"requirement": excerpt, "kind": "work"} if strategy == "requirement_evidence"
                else {"skill": skill}
            ),
            source=SourceSpan(
                block_id=f"description:{vacancy.description_revision}", start=start,
                end=start + len(excerpt), excerpt=excerpt,
            ),
            weight=100,
        ))
    job = c.run_suggestion(provider=MockSuggestionProvider(proposals))
    assert job.status == "succeeded"
    draft = c.client.get(f"/api/v1/vacancies/{vacancy.id}/suggestions").json()["draft"]
    assert [(p["name"], p["priority"], p["weight"]) for p in draft["proposals"]] == [
        ("Python", "mandatory", None),
        ("Git", "mandatory", None),
        ("Docker", "optional", None),
    ]
    assert [item["excerpt"] for item in draft["requirements_to_review"]] == [
        "Work-order documentation.",
    ]


def test_older_prompt_suggestions_are_outdated(suggestion_case):
    c = suggestion_case
    job = c.run_suggestion()
    with c.factory.begin() as session:
        run = session.query(SuggestionRun).filter_by(job_id=job.id).one()
        run.provenance = {**run.provenance, "prompt_revision": "draft_v3"}

    draft = c.client.get(f"/api/v1/vacancies/{c.vacancy.id}/suggestions").json()
    assert draft["stale"] is True
    assert draft["draft"]["proposals"]


def test_failed_model_output_preserves_listed_requirements_for_review(suggestion_case):
    c = suggestion_case
    vacancy = c.update_description("Required qualifications\n- Work-order documentation.\n- Lockout/tagout.")
    provider = MockSuggestionProvider(ProviderError("invalid_output"))
    job = c.run_suggestion(provider=provider)
    assert job.status == "succeeded"
    assert len(provider.calls) == 2
    result = c.client.get(f"/api/v1/vacancies/{vacancy.id}/suggestions").json()
    assert result["provenance"]["generation_error"] == "invalid_output"
    assert result["provenance"]["prompt_revision"].endswith("_repair")
    assert result["draft"]["proposals"] == []
    assert [item["excerpt"] for item in result["draft"]["requirements_to_review"]] == [
        "Work-order documentation.",
        "Lockout/tagout.",
    ]


def test_request_suggestions_requeues_a_failed_job(suggestion_case):
    c = suggestion_case
    failed = c.run_suggestion(provider=MockSuggestionProvider(object()))
    assert failed.status == "failed"

    retried = c.run_suggestion()
    assert retried.id == failed.id
    assert retried.status == "succeeded"
    assert retried.safe_error is None
