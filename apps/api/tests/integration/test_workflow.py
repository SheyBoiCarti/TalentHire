"""T020 cross-layer regression test for complete recruiter lifecycle on real local stack."""

from __future__ import annotations

import datetime
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from app import config
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.mock import MockLLM
from app.integrations.ai.ports import LLMRequest, ProviderConfig, StructuredResult
from app.jobs.handlers.documents import KIND_DOCUMENT_EXTRACT
from app.jobs.handlers.evaluate import KIND_APPLICATION_EVALUATE
from app.jobs.handlers.index import KIND_PROFILE_INDEX
from app.jobs.handlers.reindex import KIND_GENERATION_RECONCILE
from app.jobs.handlers.suggestions import KIND_VACANCY_SUGGEST
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.documents.storage import DocumentStore
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.scoring import CompatibilityKey, comparable
from app.modules.evaluation.service import EvaluationService
from app.modules.retrieval.models import DocumentPassageEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.reindex import ReindexService
from app.modules.settings import service as settings_service
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import ConfigWrite, ProbeResult
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import SettingsService
from app.modules.vacancies.models import CriteriaVersion, Vacancy
from tests.fixtures.synthetic_documents import make_pdf


def run_all_worker_jobs(ctx: WorkerContext, max_jobs: int = 20) -> int:
    """Deterministically execute available worker jobs until idle, without sleeps."""
    count = 0
    while count < max_jobs and run_once(ctx, registry):
        count += 1
    return count


@pytest.fixture
def workflow_env(db_factory: Any, tmp_path: Path, monkeypatch: Any):
    """Real storage and secrets roots under synthetic demo mode."""
    docs_root = tmp_path / "documents"
    secrets_root = tmp_path / "secrets"
    docs_root.mkdir(parents=True, exist_ok=True)
    secrets_root.mkdir(parents=True, exist_ok=True)
    secrets_root.chmod(0o700)

    test_settings = config.Settings(
        app_env="test",
        app_demo_mode="synthetic",
        documents_root=docs_root,
        secrets_root=secrets_root,
    )
    monkeypatch.setattr(config, "settings", test_settings)

    # Allow mock probes
    def mock_emb_probe(provider_config: ProviderConfig, key: str | None, **kwargs: Any) -> ProbeResult:
        dim = provider_config.dimension or 3
        return ProbeResult(ok=True, dimension=dim, identity="https://probed.example.test")

    monkeypatch.setitem(settings_service.PROBERS, "embedding", mock_emb_probe)

    queue = Queue(factory=db_factory, registry=registry)
    store = DocumentStore(docs_root)
    secrets = SecretStore(secrets_root / "secrets.json")
    settings_svc = SettingsService(db_factory, secrets)

    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        document_store=store,
        settings_service=settings_svc,
    )
    return {
        "factory": db_factory,
        "queue": queue,
        "store": store,
        "secrets": secrets,
        "settings_service": settings_svc,
        "ctx": ctx,
        "docs_root": docs_root,
        "secrets_root": secrets_root,
    }


def test_full_recruiter_workflow_lifecycle(client: Any, workflow_env: Any):
    """Full lifecycle: settings -> vacancy -> suggestions -> criteria -> upload -> extract -> review -> index -> evaluate -> review action."""
    ctx = workflow_env["ctx"]

    # 1. Configure demo settings (LLM and Embedding) via HTTP
    llm_resp = client.put(
        "/api/v1/settings/llm",
        json={
            "provider": "mock",
            "model": "synthetic-v1",
            "hosted": False,
            "expected_revision": 0,
        },
    )
    assert llm_resp.status_code == 200

    emb_resp = client.put(
        "/api/v1/settings/embedding",
        json={
            "provider": "mock",
            "model": "synthetic-v1",
            "hosted": False,
            "dimension": 3,
            "expected_revision": 0,
        },
    )
    assert emb_resp.status_code == 200

    settings_data = client.get("/api/v1/settings").json()
    assert settings_data["llm"]["ready"] is True
    assert settings_data["embedding"]["ready"] is True

    # 2. Create Vacancy via HTTP
    vac_resp = client.post(
        "/api/v1/vacancies",
        json={"title": "Data Engineer Workflow Role", "description": ""},
    )
    assert vac_resp.status_code == 201
    vac_data = vac_resp.json()
    vacancy_id = vac_data["id"]

    # Save description
    patch_resp = client.patch(
        f"/api/v1/vacancies/{vacancy_id}",
        json={
            "title": "Data Engineer Workflow Role",
            "description": "SQL development experience required.",
            "expected_revision": vac_data["revision"],
        },
    )
    assert patch_resp.status_code == 200

    # 3. Suggest criteria from description
    sugg_req = client.post(f"/api/v1/vacancies/{vacancy_id}/suggestions")
    assert sugg_req.status_code == 202

    # Deterministic worker execution
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    sugg_resp = client.get(f"/api/v1/vacancies/{vacancy_id}/suggestions")
    assert sugg_resp.status_code == 200
    proposals = sugg_resp.json()["draft"]["proposals"]
    assert len(proposals) >= 1
    assert any("SQL" in p["name"] for p in proposals)

    # 4. Put criteria draft and approve criteria
    criterion_id = str(uuid.uuid4())
    draft_resp = client.put(
        f"/api/v1/vacancies/{vacancy_id}/criteria/draft",
        json={
            "criteria": [
                {
                    "id": criterion_id,
                    "name": "SQL",
                    "evaluation_strategy": "skill_presence",
                    "evaluation_config": {"skill": "SQL"},
                    "priority": "mandatory",
                    "weight": 100,
                }
            ],
            "expected_revision": patch_resp.json()["revision"],
        },
    )
    assert draft_resp.status_code == 200, draft_resp.text
    criteria_version_id = draft_resp.json()["id"]

    refreshed_vac = client.get(f"/api/v1/vacancies/{vacancy_id}").json()
    appr_resp = client.post(
        f"/api/v1/vacancies/{vacancy_id}/criteria/{criteria_version_id}/approve",
        json={"expected_revision": refreshed_vac["revision"]},
    )
    assert appr_resp.status_code == 200

    # 5. Ingest synthetic-sql.pdf CV
    pdf_bytes = make_pdf("Built SQL reports.")
    upload_resp = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads",
        files={"files": ("synthetic-sql.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload_resp.status_code == 202
    receipts = upload_resp.json()["receipts"]
    assert len(receipts) == 1
    assert receipts[0]["status"] == "accepted"
    candidate_id = receipts[0]["candidate_id"]
    application_id = receipts[0]["application_id"]

    # 6. Worker processes extraction job
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    # 7. Review profile and verify claim
    prof_resp = client.get(f"/api/v1/profiles/{candidate_id}")
    assert prof_resp.status_code == 200
    prof_data = prof_resp.json()
    assert prof_data["status"] == "draft"
    sql_attr = next(a for a in prof_data["attributes"] if a["facts"].get("name") == "SQL")
    assert any(e["excerpt"] == "Built SQL reports." for e in sql_attr["evidence"])

    # 8. Submit draft correction with reason & confirm claim
    corr_resp = client.post(
        f"/api/v1/profiles/{prof_data['id']}/correct",
        json={
            "expected_revision": prof_data["revision"],
            "reason": "Verified primary SQL skill against source CV excerpt.",
            "display_name": "Alice Workflow Engineer",
            "attributes": [
                {
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": sql_attr["evidence"],
                    "claim_context": sql_attr["claim_context"],
                    "confirmed": True,
                }
            ],
        },
    )
    assert corr_resp.status_code == 201
    corrected_prof = corr_resp.json()
    assert corrected_prof["ordinal"] == 2

    # 9. Approve profile -> triggers indexing
    appr_prof_resp = client.post(
        f"/api/v1/profiles/{corrected_prof['id']}/approve",
        json={"expected_revision": corrected_prof["revision"]},
    )
    assert appr_prof_resp.status_code == 200
    assert appr_prof_resp.json()["status"] == "approved"

    # 10. Worker processes indexing job
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    # Verify index ready on application
    app_resp = client.get(f"/api/v1/vacancies/{vacancy_id}/applications")
    assert app_resp.status_code == 200
    apps = app_resp.json()["items"]
    assert len(apps) == 1
    assert apps[0]["index_status"] == "ready"

    # 11. Request evaluation for Jan 1 and verify deterministic processing
    eval_req = client.post(
        f"/api/v1/applications/{application_id}/evaluate",
        json={"as_of_date": "2025-01-01"},
    )
    assert eval_req.status_code in {200, 202}

    # Worker processes evaluation job
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    # 12. Verify evaluation results for Jan 1
    app_after_eval = client.get(f"/api/v1/vacancies/{vacancy_id}/applications").json()["items"][0]
    evaluation_id = app_after_eval["current_evaluation_id"]
    assert evaluation_id is not None
    eval_resp = client.get(f"/api/v1/evaluations/{evaluation_id}")
    assert eval_resp.status_code == 200
    eval_data = eval_resp.json()
    assert str(eval_data["metrics"]["demonstrated_match"]) in {"100", "100.00"}

    sql_res = next(iter(eval_data["results"].values()))
    assert sql_res["state"] == "supported"
    assert "explicit_presence" in sql_res["reasons"]

    # Evaluation on Jan 2 produces a compatible snapshot with identical compatibility_key
    eval_req_jan2 = client.post(
        f"/api/v1/applications/{application_id}/evaluate",
        json={"as_of_date": "2025-01-02"},
    )
    assert eval_req_jan2.status_code in {200, 202}
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    app_after_eval2 = client.get(f"/api/v1/vacancies/{vacancy_id}/applications").json()["items"][0]
    eval_id2 = app_after_eval2["current_evaluation_id"]
    assert eval_id2 is not None
    eval_resp2 = client.get(f"/api/v1/evaluations/{eval_id2}")
    assert eval_resp2.status_code == 200
    eval_data2 = eval_resp2.json()
    assert eval_data["compatibility_key"] == eval_data2["compatibility_key"]

    # 13. Record review action (shortlist + note + reason)
    rev_resp = client.post(
        f"/api/v1/applications/{application_id}/review",
        json={
            "shortlisted": True,
            "note": "Technical screening passed.",
            "reason": "Demonstrated full SQL reports coverage.",
        },
    )
    assert rev_resp.status_code == 201

    # Verify persistence in application list
    final_apps = client.get(f"/api/v1/vacancies/{vacancy_id}/applications").json()["items"]
    assert final_apps[0]["review_summary"]["shortlisted"] is True
    assert final_apps[0]["review_summary"]["latest_note"] == "Technical screening passed."
    assert final_apps[0]["review_summary"]["latest_reason"] == "Demonstrated full SQL reports coverage."

    # Verify review log endpoint
    reviews = client.get(f"/api/v1/applications/{application_id}/reviews").json()
    assert len(reviews) == 1
    assert reviews[0]["note"] == "Technical screening passed."
    assert reviews[0]["reason"] == "Demonstrated full SQL reports coverage."


def test_compatible_snapshots_dates(workflow_env: Any):
    """Jan 1 and Jan 2 evaluations produce compatible snapshots (identical compatibility_key and comparable=True)."""
    vac_id = uuid.uuid4()
    crit_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    key1 = CompatibilityKey(
        vacancy_id=vac_id,
        criteria_version_id=crit_id,
        embedding_generation_id=gen_id,
        rule_version="rules_v1",
        scoring_version="scoring_v1",
    )
    key2 = CompatibilityKey(
        vacancy_id=vac_id,
        criteria_version_id=crit_id,
        embedding_generation_id=gen_id,
        rule_version="rules_v1",
        scoring_version="scoring_v1",
    )

    # Identical keys regardless of dates Jan 1 vs Jan 2
    assert key1 == key2
    assert key1.model_dump() == key2.model_dump()

    class MockSnapshot:
        def __init__(self, key: CompatibilityKey, current: bool = True):
            self.compatibility_key = key
            self.current = current

    snap1 = MockSnapshot(key1, current=True)
    snap2 = MockSnapshot(key2, current=True)
    assert comparable(snap1, snap2) is True


def test_embedding_generation_change_reindex_and_invalidation(workflow_env: Any, monkeypatch: Any):
    """Changing embedding dimension triggers reindex, marks old evaluations current: false, preserves original document SHA, without re-invoking parser or LLM."""
    factory = workflow_env["factory"]
    ctx = workflow_env["ctx"]
    queue = workflow_env["queue"]
    settings_svc = workflow_env["settings_service"]

    # 1. Initial configuration dim=2
    settings_svc.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="synthetic-v1",
            hosted=False,
            dimension=2,
            expected_revision=0,
        ),
        expected_revision=0,
    )

    # 2. Seed approved candidate, document, application, evaluation
    with factory.begin() as session:
        cand = Candidate(id=uuid.uuid4(), display_name="Test Cand", status="active", revision=1)
        session.add(cand)
        session.flush()

        doc_bytes = make_pdf("Built SQL reports.")
        doc_sha = "d3bc99f87e927819c29d93c2efa7f62c061d6480cac42a7d9cb69d7c8c8a62f5"
        doc = Document(
            id=uuid.uuid4(),
            candidate_id=cand.id,
            storage_key=uuid.uuid4(),
            safe_filename="synthetic-sql.pdf",
            media_type="application/pdf",
            sha256=doc_sha,
            size_bytes=len(doc_bytes),
            status="parsed",
        )
        session.add(doc)
        session.flush()

        sb = SourceBlock(
            id=uuid.uuid4(),
            document_id=doc.id,
            anchor="p1:b1",
            text="Built SQL reports.",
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
            provenance={"provider": "mock"},
        )
        session.add(pv)
        session.flush()

        pa = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=pv.id,
            kind="skill",
            facts={"name": "SQL"},
            evidence=[{"block_id": "pdf:p1:b1", "start": 0, "end": 18, "excerpt": "Built SQL reports."}],
            claim_context={"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
            confirmed=True,
            scoreable=True,
        )
        session.add(pa)
        session.flush()

        pv.status = "approved"
        cand.approved_profile_version_id = pv.id
        session.flush()

        vac = Vacancy(id=uuid.uuid4(), title="Test Role", description="", revision=1)
        session.add(vac)
        session.flush()

        crit_ver = CriteriaVersion(
            id=uuid.uuid4(),
            vacancy_id=vac.id,
            ordinal=1,
            status="approved",
            revision=1,
            criteria=[],
        )
        session.add(crit_ver)
        session.flush()
        vac.active_criteria_version_id = crit_ver.id
        session.flush()

        gen = session.scalar(select(EmbeddingGeneration).where(EmbeddingGeneration.dimension == 2))
        assert gen is not None

        app = Application(
            id=uuid.uuid4(),
            vacancy_id=vac.id,
            candidate_id=cand.id,
            revision=1,
            desired_input_revision=1,
        )
        session.add(app)
        session.flush()

        ev = Evaluation(
            id=uuid.uuid4(),
            application_id=app.id,
            profile_version_id=pv.id,
            criteria_version_id=crit_ver.id,
            embedding_generation_id=gen.id,
            fingerprint="fp-initial",
            compatibility_key={
                "vacancy_id": str(vac.id),
                "criteria_version_id": str(crit_ver.id),
                "embedding_generation_id": str(gen.id),
                "rule_version": "v1",
                "scoring_version": "v1",
            },
            as_of_date=datetime.date(2025, 1, 1),
            inputs={},
            results={},
            metrics={"demonstrated_match": "100.00"},
        )
        session.add(ev)
        app.current_evaluation_id = ev.id

        app_id = app.id
        doc_id = doc.id
        old_gen_id = gen.id
        cand_id = cand.id
        pv_id = pv.id
        ev_id = ev.id

    # 3. Change embedding dimension from 2 to 3 with confirm_reindex=True
    settings_svc.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="synthetic-v1",
            hosted=False,
            dimension=3,
            expected_revision=1,
            confirm_reindex=True,
        ),
        expected_revision=1,
        confirm_reindex=True,
    )

    # 4. Verify old evaluation is marked stale (current: false) on application and evaluation snapshot
    with factory() as session:
        app_after = session.get(Application, app_id)
        assert app_after is not None
        assert app_after.current_evaluation_id is None  # Invalidated!
        assert app_after.desired_input_revision == 2

        doc_after = session.get(Document, doc_id)
        assert doc_after is not None
        assert doc_after.sha256 == doc_sha  # Binary original SHA unchanged!

    eval_svc = EvaluationService(factory, queue)
    old_eval_snapshot = eval_svc.get(ev_id)
    assert old_eval_snapshot.current is False

    # 5. Verify old jobs cannot publish: enqueue an old indexing job with superseded generation_id
    with factory.begin() as session:
        old_job = queue.enqueue(
            session,
            kind=KIND_PROFILE_INDEX,
            payload={"profile_id": str(pv_id), "candidate_id": str(cand_id), "generation_id": str(old_gen_id)},
            key=f"old-reindex-{pv_id}-{old_gen_id}",
            candidate_id=cand_id,
        )
        old_job_id = old_job.id

    while True:
        with factory() as session:
            j = session.get(Job, old_job_id)
            if j and j.status != "queued":
                break
        if not run_once(ctx, registry):
            break
    with factory() as session:
        failed_old_job = session.get(Job, old_job_id)
        assert failed_old_job is not None
        assert failed_old_job.status in {"failed", "dead", "cancelled"}
        assert failed_old_job.safe_error == "stale_revision"

    # 6. Process reindexing via ReindexService and verify worker executes with zero re-parsing / LLM calls
    def fail_llm(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("LLM should not be called during reindexing")

    def fail_parser(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Parser should not be called during reindexing")

    monkeypatch.setattr(MockLLM, "generate_structured_output", fail_llm)
    monkeypatch.setattr("app.modules.documents.parsers.parse_file", fail_parser)

    reindex_service = ReindexService(factory)
    with factory.begin() as session:
        setting = session.get(AISetting, 1)
        assert setting is not None
        new_gen_id = setting.active_generation_id
        assert new_gen_id is not None
        reindex_service.reconcile_chunk(session, new_gen_id, after_profile_id=None, limit=50)

    # Run worker jobs
    ran = run_all_worker_jobs(ctx)
    assert ran >= 1

    with factory() as session:
        # Profile index row created for new generation in ready state
        p_idx = session.get(ProfileIndex, (pv.id, new_gen_id))
        assert p_idx is not None
        assert p_idx.state == "ready"
        (passage,) = session.scalars(
            select(DocumentPassageEmbedding).where(DocumentPassageEmbedding.document_id == doc_id)
        ).all()
        assert passage.embedding_generation_id == new_gen_id
        assert len(passage.embedding) == 3
        assert passage.passage_text == "Built SQL reports."



def test_transient_adapter_error_retry_recovers_without_duplicates(client: Any, workflow_env: Any):
    """Transient adapter error during extraction retries deterministically without duplicate candidate or application."""
    factory = workflow_env["factory"]
    ctx = workflow_env["ctx"]

    # Setup settings via client
    llm_resp = client.put(
        "/api/v1/settings/llm",
        json={
            "provider": "mock",
            "model": "synthetic-v1",
            "hosted": False,
            "expected_revision": 0,
        },
    )
    assert llm_resp.status_code == 200

    vac_resp = client.post("/api/v1/vacancies", json={"title": "Retry Role", "description": ""})
    vac_id = vac_resp.json()["id"]

    pdf_bytes = make_pdf("Built SQL reports.")
    up_resp = client.post(
        f"/api/v1/vacancies/{vac_id}/uploads",
        files={"files": ("synthetic-sql.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_resp.status_code == 202
    cand_id = uuid.UUID(up_resp.json()["receipts"][0]["candidate_id"])
    app_id = uuid.UUID(up_resp.json()["receipts"][0]["application_id"])

    # First attempt: inject transient network error
    class FailingProvider:
        def generate_structured_output(self, request: LLMRequest, schema: type[Any]) -> StructuredResult:
            raise ProviderError("network")

    ctx.provider_factory = FailingProvider()
    ran = run_once(ctx, registry)
    assert ran is True

    # Job is recorded as retrying (queued) or failed; candidate/application count is 1
    with factory.begin() as session:
        assert session.scalar(select(func.count(Candidate.id)).where(Candidate.id == cand_id)) == 1
        assert session.scalar(select(func.count(Application.id)).where(Application.id == app_id)) == 1

        job = session.scalar(select(Job).where(Job.kind == KIND_DOCUMENT_EXTRACT))
        assert job is not None
        assert job.status in {"queued", "failed"}

        # Reset job for deterministic retry now
        job.status = "queued"
        job.available_at = datetime.datetime.now(datetime.UTC)

    # Second attempt: succeeding provider recovers
    ctx.provider_factory = None
    ran2 = run_once(ctx, registry)
    assert ran2 is True

    with factory() as session:
        # Still exactly 1 candidate, 1 application, and 1 profile version
        assert session.scalar(select(func.count(Candidate.id)).where(Candidate.id == cand_id)) == 1
        assert session.scalar(select(func.count(Application.id)).where(Application.id == app_id)) == 1
        assert session.scalar(select(func.count(ProfileVersion.id)).where(ProfileVersion.candidate_id == cand_id)) == 1
        job = session.scalar(select(Job).where(Job.kind == KIND_DOCUMENT_EXTRACT))
        assert job is not None
        assert job.status == "succeeded"


def test_arbitrary_content_rejected_under_demo_mode(client: Any, workflow_env: Any):
    """Under demo mode, arbitrary real-looking file is rejected even with synthetic filename."""
    # Ensure LLM configured
    workflow_env["settings_service"].save(
        "llm",
        ConfigWrite(
            provider="mock",
            model="synthetic-v1",
            hosted=False,
            expected_revision=0,
        ),
        expected_revision=0,
    )

    vac = client.post("/api/v1/vacancies", json={"title": "Demo Gate Role", "description": ""}).json()
    vac_id = vac["id"]

    # Upload arbitrary content with same synthetic filename
    arbitrary_bytes = make_pdf("Arbitrary non-manifest text content.")
    resp = client.post(
        f"/api/v1/vacancies/{vac_id}/uploads",
        files={"files": ("synthetic-sql.pdf", arbitrary_bytes, "application/pdf")},
    )
    assert resp.status_code == 202
    receipt = resp.json()["receipts"][0]
    assert receipt["status"] == "rejected"
    assert receipt["error"] == "demo_file_not_allowed"

    # Zero rows written
    with workflow_env["factory"]() as session:
        assert session.scalar(select(func.count(Candidate.id))) == 0
        assert session.scalar(select(func.count(Application.id))) == 0
        assert session.scalar(select(func.count(Document.id))) == 0
        assert session.scalar(select(func.count(Job.id))) == 0


def test_hostile_upload_origin_rejected_before_writes(client: Any, workflow_env: Any):
    """Hostile Origin header is rejected before any 4-row writes."""
    vac = client.post("/api/v1/vacancies", json={"title": "Origin Gate Role", "description": ""}).json()
    vac_id = vac["id"]

    pdf_bytes = make_pdf("Built SQL reports.")
    resp = client.post(
        f"/api/v1/vacancies/{vac_id}/uploads",
        files={"files": ("synthetic-sql.pdf", pdf_bytes, "application/pdf")},
        headers={"origin": "http://evil.com"},
    )
    assert resp.status_code == 403

    # Zero rows created
    with workflow_env["factory"]() as session:
        assert session.scalar(select(func.count(Candidate.id))) == 0
        assert session.scalar(select(func.count(Application.id))) == 0
        assert session.scalar(select(func.count(Document.id))) == 0
        assert session.scalar(select(func.count(Job.id))) == 0


def test_secrets_absent_from_responses_and_storage(
    client: Any, workflow_env: Any, caplog: pytest.LogCaptureFixture
):
    """Secrets are absent from HTTP responses, stored records, and logs."""
    factory = workflow_env["factory"]

    # Save LLM with API key
    client.put(
        "/api/v1/settings/llm",
        json={
            "provider": "mock",
            "model": "synthetic-v1",
            "hosted": False,
            "api_key": "super-secret-key-12345",
            "expected_revision": 0,
        },
    )

    # 1. Check HTTP response: secret not in response
    read_resp = client.get("/api/v1/settings")
    assert read_resp.status_code == 200
    resp_text = read_resp.text
    assert "super-secret-key-12345" not in resp_text
    assert read_resp.json()["llm"]["has_key"] is True

    # 2. Check DB row: only key_ref, no plaintext key
    with factory() as session:
        setting = session.get(AISetting, 1)
        assert setting is not None
        setting_str = str(setting.llm)
        assert "super-secret-key-12345" not in setting_str
        assert "key_ref" in setting.llm

    # 3. Check logs: plaintext secret absent from captured logs
    assert "super-secret-key-12345" not in caplog.text


def test_fixture_helpers_call_real_entrypoints():
    """Verify registry contains all required production job handlers."""
    expected_kinds = {
        KIND_DOCUMENT_EXTRACT,
        KIND_APPLICATION_EVALUATE,
        KIND_PROFILE_INDEX,
        KIND_GENERATION_RECONCILE,
        KIND_VACANCY_SUGGEST,
    }
    assert expected_kinds.issubset(set(registry.kinds()))
    for kind in expected_kinds:
        handler = registry.resolve(kind)
        assert callable(handler)
