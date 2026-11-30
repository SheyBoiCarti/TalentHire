"""T017 integration tests for immutable evaluation snapshots, lifecycle, and API endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.common.time import _utcnow
from app.db import get_session
from app.jobs.handlers.evaluate import handle_application_evaluate
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.jobs.worker import WorkerContext, run_once
from app.main import create_app
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.schemas import EvaluationRead
from app.modules.evaluation.service import EvaluationService
from app.modules.retrieval.models import AttributeEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import ProbeResult, ProviderWrite
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import PROBERS, SettingsService
from app.modules.vacancies.criteria import (
    SkillConfig,
    SkillPresenceCriterion,
)
from app.modules.vacancies.models import CriteriaVersion, Vacancy
from app.modules.vacancies.service import VacancyService


class MockEmbeddingProvider:
    def __init__(self, vec: list[float] | None = None) -> None:
        self.vec = vec or [1.0, 0.0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.vec for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.vec


class MockWorkerContext:
    def __init__(self, factory: Callable[[], Session], queue: Queue) -> None:
        self.factory = factory
        self.queue = queue
        self.provider_factory = lambda config, key: MockEmbeddingProvider()
        self.settings_service = None
        self.document_store = None


def _setup_test_environment(
    session: Session, criteria: list[dict[str, Any]] | None = None, *, include_employment: bool = False
) -> dict[str, Any]:
    """Create configured setting, generation, vacancy with approved criteria, and candidate with approved profile."""
    # 1. AI Setting and Embedding Generation
    gen = EmbeddingGeneration(
        id=uuid.uuid4(),
        identity_hash="test_identity_hash_123",
        dimension=2,
        identity={"provider": "mock", "model": "mock-emb"},
        regeneration_nonce=0,
    )
    session.add(gen)
    session.flush()

    setting = session.get(AISetting, 1)
    if setting is None:
        setting = AISetting(id=1)
        session.add(setting)
    setting.active_generation_id = gen.id
    setting.embedding = {
        "key_ref": None,
        "config": {
            "provider": "mock",
            "model": "mock-emb",
            "base_url": "http://127.0.0.1:11434",
            "hosted": False,
            "destination_consent": True,
            "dimension": 2,
            "document_mode": "document",
            "query_mode": "query",
            "adapter_revision": "mock_v1",
        },
    }
    setting.embedding_revision = 1
    session.flush()

    # 2. Vacancy with Approved Criteria
    vac = Vacancy(
        id=uuid.uuid4(),
        title="Senior SQL Engineer",
        description="SQL expert needed",
        status="open",
        revision=1,
    )
    session.add(vac)
    session.flush()

    crit_pres = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="SQL Presence",
        priority="mandatory",
        weight=50,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="SQL"),
    )
    crit_ctx = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="SQL Familiarity",
        priority="preferred",
        weight=50,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="SQL"),
    )

    crit_ver = CriteriaVersion(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        ordinal=1,
        status="approved",
        revision=1,
        criteria=criteria if criteria is not None else [crit_pres.model_dump(mode="json"), crit_ctx.model_dump(mode="json")],
    )
    session.add(crit_ver)
    session.flush()

    vac.active_criteria_version_id = crit_ver.id
    session.flush()

    # 3. Candidate with Document and Approved Profile
    cand = Candidate(id=uuid.uuid4(), display_name="Jane Doe", status="active", revision=1)
    session.add(cand)
    session.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        storage_key=uuid.uuid4(),
        safe_filename="resume.pdf",
        media_type="application/pdf",
        sha256="testsha256",
        size_bytes=1000,
        status="parsed",
    )
    session.add(doc)
    session.flush()

    sb = SourceBlock(
        id=uuid.uuid4(),
        document_id=doc.id,
        anchor="block-0",
        text="Demonstrated SQL query optimization in high-volume database.",
        ordinal=0,
    )
    session.add(sb)
    session.flush()

    pv = ProfileVersion(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        document_id=doc.id,
        ordinal=1,
        revision=1,
        base_candidate_revision=1,
        status="draft",
        provenance={"provider": "mock", "model": "mock-llm"},
    )
    session.add(pv)
    session.flush()

    pa = ProfileAttribute(
        id=uuid.uuid4(),
        profile_version_id=pv.id,
        kind="skill",
        facts={"name": "SQL"},
        evidence=[{"block_id": "block-0", "start": 0, "end": len("Demonstrated SQL"), "excerpt": "Demonstrated SQL"}],
        claim_context={"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
        confirmed=True,
        scoreable=True,
    )
    session.add(pa)
    session.flush()

    if include_employment:
        work = "Backend Developer | January 2020 - December 2021"
        session.add(SourceBlock(document_id=doc.id, anchor="employment", text=work, ordinal=1))
        session.add(ProfileAttribute(
            profile_version_id=pv.id, kind="employment", confirmed=True, scoreable=True,
            facts={
                "title": "Backend Developer",
                "start_date": {"value": "2020-01", "precision": "month"},
                "end_date": {"value": "2021-12", "precision": "month"},
                "work_type": "unknown",
            },
            evidence=[{"block_id": "employment", "start": 0, "end": len(work), "excerpt": work}],
            claim_context={"claim_type": "contextual_evidence", "responsibility": "individual"},
        ))

        session.flush()

    pv.status = "approved"
    cand.approved_profile_version_id = pv.id
    session.flush()

    # 4. Profile Index in ready state
    idx = ProfileIndex(
        profile_version_id=pv.id,
        generation_id=gen.id,
        state="ready",
        expected_count=1,
        created_at=_utcnow(),
        updated_at=_utcnow(),
    )
    session.add(idx)

    emb = AttributeEmbedding(
        id=uuid.uuid4(),
        attribute_id=pa.id,
        profile_version_id=pv.id,
        embedding_generation_id=gen.id,
        embedding=[1.0, 0.0],
        created_at=_utcnow(),
    )
    session.add(emb)
    session.flush()

    # 5. Application linking Vacancy and Candidate
    app = Application(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        candidate_id=cand.id,
        revision=1,
        desired_input_revision=1,
    )
    session.add(app)
    session.flush()

    return {
        "setting": setting,
        "generation": gen,
        "vacancy": vac,
        "criteria_version": crit_ver,
        "candidate": cand,
        "profile_version": pv,
        "attribute": pa,
        "application_id": app.id,
    }


def test_evaluations_immutability_triggers(db: Session, db_factory: Any):
    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app_id = env["application_id"]
        pv_id = env["profile_version"].id
        crit_id = env["criteria_version"].id
        gen_id = env["generation"].id
        cand_id = env["candidate"].id

        eval_row = Evaluation(
            id=uuid.uuid4(),
            application_id=app_id,
            profile_version_id=pv_id,
            criteria_version_id=crit_id,
            embedding_generation_id=gen_id,
            fingerprint="test_fp_immutable_1",
            compatibility_key={"rule_version": "rules_v1"},
            as_of_date=date(2025, 1, 1),
            inputs={},
            results={},
            metrics={"coverage": 100},
        )
        session.add(eval_row)
        session.flush()
        eval_id = eval_row.id

    # 1. UPDATE prohibited on evaluations
    with pytest.raises(DBAPIError) as exc_update, db_factory.begin() as session:
        session.execute(
            text("UPDATE evaluations SET fingerprint = 'tampered' WHERE id = :id"),
            {"id": eval_id},
        )
    assert "Evaluations are immutable" in str(exc_update.value)

    # 2. Direct DELETE prohibited on evaluations without tombstone verification
    with pytest.raises(DBAPIError) as exc_del, db_factory.begin() as session:
        session.execute(
            text("DELETE FROM evaluations WHERE id = :id"),
            {"id": eval_id},
        )
    assert "Evaluations are immutable" in str(exc_del.value)

    # 3. Setting app.cleanup_candidate_id without candidate.status='deleting' cannot bypass
    with pytest.raises(DBAPIError) as exc_fake, db_factory.begin() as session:
        session.execute(
            text("SELECT set_config('app.cleanup_candidate_id', :cand_id, true)"),
            {"cand_id": str(cand_id)},
        )
        session.execute(
            text("DELETE FROM evaluations WHERE id = :id"),
            {"id": eval_id},
        )
    assert "Evaluations are immutable" in str(exc_fake.value)

    # 4. Verified deleting candidate cleanup permits cascade deletion
    with db_factory.begin() as session:
        # Mark candidate status = 'deleting'
        session.execute(
            text("UPDATE candidates SET status = 'deleting' WHERE id = :id"),
            {"id": cand_id},
        )
        session.execute(
            text("SELECT set_config('app.cleanup_candidate_id', :id, true)"),
            {"id": str(cand_id)},
        )
        # Delete candidate triggers check_candidate_cleanup, setting app.deleting_candidate_verified
        session.execute(
            text("DELETE FROM candidates WHERE id = :id"),
            {"id": cand_id},
        )
        # Application and Evaluation cascade deleted successfully
        count = session.scalar(select(text("COUNT(*)")).select_from(text("evaluations")))
        assert count == 0


def test_cyclic_deferred_foreign_key(db_factory: Any):
    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app_id = env["application_id"]
        pv_id = env["profile_version"].id
        crit_id = env["criteria_version"].id
        gen_id = env["generation"].id

        eval_row = Evaluation(
            id=uuid.uuid4(),
            application_id=app_id,
            profile_version_id=pv_id,
            criteria_version_id=crit_id,
            embedding_generation_id=gen_id,
            fingerprint="test_fp_cyclic_1",
            compatibility_key={"rule_version": "rules_v1"},
            as_of_date=date(2025, 1, 1),
            inputs={},
            results={},
            metrics={"coverage": 100},
        )
        session.add(eval_row)
        session.flush()

        # Update application pointer to point to this evaluation
        app = session.get(Application, app_id)
        assert app is not None
        app.current_evaluation_id = eval_row.id
        session.flush()

    # Verify foreign key constraint fails if pointing to an evaluation of another application
    with pytest.raises(DBAPIError), db_factory.begin() as session:
        # Create a second application
        cand2 = Candidate(id=uuid.uuid4(), display_name="Other", status="active", revision=1)
        session.add(cand2)
        session.flush()
        app2 = Application(id=uuid.uuid4(), vacancy_id=env["vacancy"].id, candidate_id=cand2.id)
        session.add(app2)
        session.flush()

        # Attempt to set app2.current_evaluation_id to eval_row.id (which belongs to app1)
        app2.current_evaluation_id = eval_row.id
        session.flush()


def test_full_evaluation_lifecycle_and_caching(db_factory: Any):
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)

    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app_id = env["application_id"]

    # 1. First evaluation request: returns 202 JobRead
    req_res = service.request(app_id, as_of_date=date(2025, 1, 1))
    assert isinstance(req_res, JobRead)
    job_id = req_res.id

    # 2. Worker claims job and executes handle_application_evaluate
    now = _utcnow()
    lease = queue.claim(now=now)
    assert lease is not None
    assert lease.job_id == job_id

    ctx = MockWorkerContext(db_factory, queue)
    handle_application_evaluate(lease, ctx)

    # 3. Read evaluation snapshot via service
    with db_factory() as session:
        app = session.get(Application, app_id)
        assert app is not None
        assert app.current_evaluation_id is not None
        eval_id = app.current_evaluation_id

    eval_read = service.get(eval_id)
    assert isinstance(eval_read, EvaluationRead)
    assert eval_read.current is True
    assert eval_read.metrics.coverage == 100
    assert eval_read.metrics.assessed_match == "100"
    assert eval_read.metrics.demonstrated_match == "100"
    assert len(eval_read.results) == 2

    # 4. Duplicate request with identical inputs returns 200 EvaluationRead without enqueuing new job
    cached_res = service.request(app_id, as_of_date=date(2025, 1, 1))
    assert isinstance(cached_res, EvaluationRead)
    assert cached_res.id == eval_id


def test_manual_evaluation_scores_grounded_facts_and_flags_ai_criteria(client, db_factory):
    skill_id, credential_id, duration_id, scope_id = (str(uuid.uuid4()) for _ in range(4))
    criteria = [
        {
            "id": skill_id, "name": "SQL", "priority": "mandatory", "weight": 25,
            "evaluation_strategy": "skill_presence", "evaluation_config": {"skill": "SQL"},
        },
        {
            "id": credential_id, "name": "Degree", "priority": "preferred", "weight": 25,
            "evaluation_strategy": "qualification",
            "evaluation_config": {"accepted_names": ["Computer Science"]},
        },
        {
            "id": duration_id, "name": "Work tenure", "priority": "mandatory", "weight": 25,
            "evaluation_strategy": "experience_duration",
            "evaluation_config": {"minimum_months": 24},
        },
        {
            "id": scope_id, "name": "Engineering tenure", "priority": "preferred", "weight": 25,
            "evaluation_strategy": "experience_duration",
            "evaluation_config": {"minimum_months": 24, "scope_description": "Software engineering"},
        },
    ]
    with db_factory.begin() as session:
        env = _setup_test_environment(session, criteria, include_employment=True)
        env["setting"].embedding = None
        env["setting"].active_generation_id = None
        application_id = env["application_id"]
        vacancy_id = env["vacancy"].id

    workspace = client.get(f"/api/v1/vacancies/{vacancy_id}").json()
    assert workspace["active_criteria"]["criteria"][1]["evaluation_strategy"] == "requirement_evidence"
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)
    job = service.request(application_id, as_of_date=date(2025, 1, 1))
    assert isinstance(job, JobRead)
    assert run_once(WorkerContext(db_factory, queue))

    completed = queue.read(job.id)
    assert completed.status == "succeeded", completed.safe_error
    assert completed.result is not None
    snapshot = service.get(uuid.UUID(completed.result["evaluation_id"]))
    assert snapshot.current
    assert snapshot.embedding_generation_id is None
    assert snapshot.results[skill_id].state == "supported"
    assert snapshot.results[duration_id].state == "supported"
    assert snapshot.results[duration_id].facts.confirmed_months == 24
    for criterion_id in (credential_id, scope_id):
        assert snapshot.results[criterion_id].state == "needs_review"
        assert snapshot.results[criterion_id].reasons == ["ai_provider_required"]

    applications = client.get(f"/api/v1/vacancies/{vacancy_id}/applications").json()
    assert applications["items"][0]["current_evaluation_id"] == str(snapshot.id)


def test_batch_evaluation_and_partial_failures(db_factory: Any):
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)

    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app1_id = env["application_id"]
        vac_id = env["vacancy"].id

        # Application 2: candidate with no approved profile (invalid sibling)
        cand2 = Candidate(id=uuid.uuid4(), display_name="No Profile", status="active", revision=1)
        session.add(cand2)
        session.flush()
        app2 = Application(id=uuid.uuid4(), vacancy_id=vac_id, candidate_id=cand2.id)
        session.add(app2)
        session.flush()
        app2_id = app2.id

    # Batch evaluate
    receipts = service.request_batch(vac_id, [app1_id, app2_id])
    assert len(receipts) == 2

    # Sibling 1 accepted
    assert receipts[0].application_id == app1_id
    assert receipts[0].status == "queued"
    assert receipts[0].job_id is not None

    # Sibling 2 rejected with safe error code, does not cancel valid sibling 1
    assert receipts[1].application_id == app2_id
    assert receipts[1].status == "rejected"
    assert receipts[1].error == "no_approved_profile"


def test_batch_scope_rejects_other_vacancies_in_request_order(client, db_factory: Any):
    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        other_vacancy = Vacancy(title="Other vacancy")
        session.add(other_vacancy)
        session.flush()
        outside = Application(vacancy_id=other_vacancy.id, candidate_id=env["candidate"].id)
        session.add(outside)
        session.flush()
        foreign_id = str(outside.id)

    ids = [foreign_id, str(env["application_id"]), str(uuid.uuid4())]
    missing = client.post(f"/api/v1/vacancies/{uuid.uuid4()}/evaluate", json={"application_ids": ids})
    assert missing.status_code == 404
    response = client.post(
        f"/api/v1/vacancies/{env['vacancy'].id}/evaluate", json={"application_ids": ids}
    )
    assert response.status_code == 202
    receipts = response.json()
    assert [receipt["application_id"] for receipt in receipts] == ids
    assert [receipt["error"] for receipt in receipts] == [
        "application_not_found", None, "application_not_found",
    ]
    assert [receipt["status"] for receipt in receipts] == ["rejected", "queued", "rejected"]


def test_embedding_rotation_fences_queued_evaluation_without_invalidating_cache(db_factory: Any):
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)
    with db_factory.begin() as session:
        app_id = _setup_test_environment(session)["application_id"]

    requested_date = date(2025, 1, 1)
    old_job = service.request(app_id, as_of_date=requested_date)
    assert isinstance(old_job, JobRead)
    with db_factory.begin() as session:
        session.get(AISetting, 1).embedding_revision += 1

    calls: list[str] = []

    class CountingProvider(MockEmbeddingProvider):
        def embed_query(self, text: str) -> list[float]:
            calls.append(text)
            return super().embed_query(text)

    ctx = WorkerContext(db_factory, queue, provider_factory=CountingProvider())
    assert run_once(ctx)
    retired = queue.read(old_job.id)
    assert retired.status == "cancelled"
    assert retired.safe_error == "obsolete_input"
    assert calls == []

    new_job = service.request(app_id, as_of_date=requested_date)
    assert isinstance(new_job, JobRead)
    assert new_job.id != old_job.id
    assert run_once(ctx)
    assert queue.read(new_job.id).status == "succeeded"
    assert calls == []
    before_rotation = service.request(app_id, as_of_date=requested_date)
    with db_factory.begin() as session:
        session.get(AISetting, 1).embedding_revision += 1
    after_rotation = service.request(app_id, as_of_date=requested_date)
    assert isinstance(after_rotation, EvaluationRead)
    assert before_rotation == after_rotation


def test_clear_then_replace_embeddings_keeps_snapshot_available_as_history(
    client, db_factory, tmp_path, monkeypatch
):
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)
    with db_factory.begin() as session:
        env = _setup_test_environment(session)
    app_id = env["application_id"]
    job = service.request(app_id)
    assert isinstance(job, JobRead)
    assert run_once(WorkerContext(db_factory, queue, provider_factory=MockEmbeddingProvider()))
    complete = queue.read(job.id)
    assert complete.status == "succeeded"
    evaluation_id = complete.result["evaluation_id"]
    assert client.get(f"/api/v1/evaluations/{evaluation_id}").json()["current"] is True

    cleared = client.request("DELETE", "/api/v1/settings/embedding", json={"expected_revision": 1})
    assert cleared.status_code == 200
    assert cleared.json()["active_generation_id"] is None
    assert client.get(f"/api/v1/evaluations/{evaluation_id}").json()["current"] is False

    monkeypatch.setitem(PROBERS, "embedding", lambda *_: ProbeResult(ok=True, dimension=2))
    setting_service = SettingsService(db_factory, SecretStore(tmp_path / "secrets.json"))
    new_settings = setting_service.save(
        "embedding", ProviderWrite(provider="ollama", model="replacement", hosted=False),
        expected_revision=2,
    )
    assert new_settings.active_generation_id not in (None, env["generation"].id)
    applications = client.get(f"/api/v1/vacancies/{env['vacancy'].id}/applications")
    assert applications.status_code == 200
    item = applications.json()["items"][0]
    assert item["current_evaluation_id"] is None
    assert item["current_evaluation"] is None
    assert item["latest_historical_evaluation"]["id"] == evaluation_id
    assert item["latest_historical_evaluation"]["current"] is False
    assert client.get(f"/api/v1/evaluations/{evaluation_id}").json()["current"] is False


def test_invalidation_clears_current_pointer(db_factory: Any):
    queue = Queue(db_factory, registry)
    service = EvaluationService(db_factory, queue)

    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app_id = env["application_id"]
        vac_id = env["vacancy"].id

    # Run evaluation to completion
    req = service.request(app_id, as_of_date=date(2025, 1, 1))
    assert isinstance(req, JobRead)
    lease = queue.claim(now=_utcnow())
    assert lease is not None
    ctx = MockWorkerContext(db_factory, queue)
    handle_application_evaluate(lease, ctx)

    with db_factory() as session:
        app = session.get(Application, app_id)
        assert app is not None
        eval_id = app.current_evaluation_id
        assert eval_id is not None

    eval_before = service.get(eval_id)
    assert eval_before.current is True

    # Approve new criteria on vacancy -> invalidates applications
    vac_service = VacancyService(db_factory)
    crit_new = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="New SQL",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="SQL"),
    )
    draft_read = vac_service.save_draft(vac_id, criteria=[crit_new], expected_revision=1)
    vac_service.approve(vac_id, draft_read.id, expected_revision=2)

    # Historical evaluation snapshot remains readable, but current is now False
    eval_after = service.get(eval_id)
    assert eval_after.current is False


def test_http_routes(db_factory: Any):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_factory()

    with db_factory.begin() as session:
        env = _setup_test_environment(session)
        app_id = env["application_id"]
        vac_id = env["vacancy"].id

    client = TestClient(app, base_url="http://testserver")

    # POST /api/v1/applications/{id}/evaluate -> 202
    res_eval = client.post(
        f"/api/v1/applications/{app_id}/evaluate",
        json={"as_of_date": "2025-01-01"},
    )
    assert res_eval.status_code == 202
    assert "id" in res_eval.json()

    # Execute worker
    queue = Queue(db_factory, registry)
    lease = queue.claim(now=_utcnow())
    assert lease is not None
    ctx = MockWorkerContext(db_factory, queue)
    handle_application_evaluate(lease, ctx)

    with db_factory() as session:
        eval_id = session.get(Application, app_id).current_evaluation_id
        assert eval_id is not None

    # GET /api/v1/evaluations/{id} -> 200
    res_get = client.get(f"/api/v1/evaluations/{eval_id}")
    assert res_get.status_code == 200
    data = res_get.json()
    assert data["current"] is True
    assert data["metrics"]["coverage"] == 100

    # POST /api/v1/applications/{id}/evaluate again -> 200 existing evaluation
    res_cached = client.post(
        f"/api/v1/applications/{app_id}/evaluate",
        json={"as_of_date": "2025-01-01"},
    )
    assert res_cached.status_code == 200
    assert res_cached.json()["id"] == str(eval_id)

    # POST /api/v1/vacancies/{id}/evaluate batch
    res_batch = client.post(
        f"/api/v1/vacancies/{vac_id}/evaluate",
        json={"application_ids": [str(app_id)]},
    )
    assert res_batch.status_code == 202
    receipts = res_batch.json()
    assert len(receipts) == 1
    assert receipts[0]["application_id"] == str(app_id)
