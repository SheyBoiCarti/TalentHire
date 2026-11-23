"""T018 integration tests for applicant summary, status, jobs and evaluation readiness."""

from __future__ import annotations

import uuid

from app.common.time import utcnow
from app.jobs.models import Job
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.scoring import RULE_VERSION
from app.modules.retrieval.models import EmbeddingGeneration, ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import SkillConfig, SkillPresenceCriterion
from app.modules.vacancies.models import CriteriaVersion, Vacancy


def test_summary_no_current_pointer_returns_null_metrics(client):
    v_res = client.post("/api/v1/vacancies", json={"title": "Summary Test Role"})
    assert v_res.status_code == 201
    vac_id = v_res.json()["id"]

    c_res = client.post("/api/v1/candidates", json={"display_name": "Applicant Alice"})
    assert c_res.status_code == 201
    cand_id = c_res.json()["id"]

    a_res = client.post(f"/api/v1/vacancies/{vac_id}/applications", json={"candidate_id": cand_id})
    assert a_res.status_code == 201
    app_data = a_res.json()

    assert app_data["candidate_display_name"] == "Applicant Alice"
    assert app_data["profile_id"] is None
    assert app_data["profile_status"] == "missing"
    assert app_data["current_evaluation"] is None
    assert app_data["latest_job"] is None
    assert app_data["review_summary"] is None

    list_res = client.get(f"/api/v1/vacancies/{vac_id}/applications")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    assert items[0]["current_evaluation"] is None
    assert items[0]["candidate_display_name"] == "Applicant Alice"


def test_summary_deleting_candidate_excluded(client, db):
    v_res = client.post("/api/v1/vacancies", json={"title": "Deleting Test Role"})
    vac_id = v_res.json()["id"]

    c1_res = client.post("/api/v1/candidates", json={"display_name": "Active Bob"})
    c2_res = client.post("/api/v1/candidates", json={"display_name": "Deleting Charlie"})
    c1_id = c1_res.json()["id"]
    c2_id = c2_res.json()["id"]

    client.post(f"/api/v1/vacancies/{vac_id}/applications", json={"candidate_id": c1_id})
    client.post(f"/api/v1/vacancies/{vac_id}/applications", json={"candidate_id": c2_id})

    # Mark candidate 2 as deleting directly
    c2 = db.get(Candidate, uuid.UUID(c2_id))
    c2.status = "deleting"
    db.commit()

    list_res = client.get(f"/api/v1/vacancies/{vac_id}/applications")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    assert items[0]["candidate_id"] == c1_id
    assert items[0]["candidate_display_name"] == "Active Bob"


def test_summary_latest_failed_job_retained_safe_code(client, db):
    v_res = client.post("/api/v1/vacancies", json={"title": "Job Test Role"})
    vac_id = v_res.json()["id"]

    c_res = client.post("/api/v1/candidates", json={"display_name": "Applicant Dana"})
    cand_id = c_res.json()["id"]

    a_res = client.post(f"/api/v1/vacancies/{vac_id}/applications", json={"candidate_id": cand_id})
    app_id = a_res.json()["id"]

    # Enqueue a failed job associated with this application
    failed_job = Job(
        id=uuid.uuid4(),
        kind="document.extract",
        payload={"application_id": app_id, "candidate_id": cand_id},
        candidate_id=uuid.UUID(cand_id),
        idempotency_key=f"extract:{app_id}",
        status="failed",
        attempt=1,
        safe_error="document_parse_failed",
    )
    db.add(failed_job)
    db.commit()

    list_res = client.get(f"/api/v1/vacancies/{vac_id}/applications")
    assert list_res.status_code == 200
    items = list_res.json()["items"]
    assert len(items) == 1
    job = items[0]["latest_job"]
    assert job is not None
    assert job["status"] == "failed"
    assert job["safe_error"] == "document_parse_failed"


def test_summary_pagination_stable(client):
    v_res = client.post("/api/v1/vacancies", json={"title": "Pagination Role"})
    vac_id = v_res.json()["id"]

    app_ids = []
    for i in range(5):
        c_res = client.post("/api/v1/candidates", json={"display_name": f"Candidate {i:02d}"})
        a_res = client.post(f"/api/v1/vacancies/{vac_id}/applications", json={"candidate_id": c_res.json()["id"]})
        app_ids.append(a_res.json()["id"])

    # Page 1 (limit 2)
    p1 = client.get(f"/api/v1/vacancies/{vac_id}/applications?limit=2").json()
    assert len(p1["items"]) == 2
    assert p1["next_cursor"] is not None

    # Page 2 (limit 2)
    p2 = client.get(f"/api/v1/vacancies/{vac_id}/applications?limit=2&cursor={p1['next_cursor']}").json()
    assert len(p2["items"]) == 2
    assert p2["next_cursor"] is not None

    # Page 3 (limit 2)
    p3 = client.get(f"/api/v1/vacancies/{vac_id}/applications?limit=2&cursor={p2['next_cursor']}").json()
    assert len(p3["items"]) == 1
    assert p3["next_cursor"] is None

    seen_ids = [item["id"] for item in p1["items"] + p2["items"] + p3["items"]]
    assert len(set(seen_ids)) == 5
    assert seen_ids == app_ids


def test_summary_current_only_when_desired_inputs_valid(client, db):
    # Setup generation & settings
    gen = EmbeddingGeneration(
        id=uuid.uuid4(),
        identity_hash="hash_summary_123",
        dimension=2,
        identity={"provider": "mock", "model": "mock-emb"},
        regeneration_nonce=0,
    )
    db.add(gen)
    db.flush()

    setting = db.get(AISetting, 1)
    if setting is None:
        setting = AISetting(id=1)
        db.add(setting)
    setting.active_generation_id = gen.id
    setting.embedding_revision = 1
    db.flush()

    # Vacancy with criteria
    vac = Vacancy(id=uuid.uuid4(), title="Python Dev", description="desc", status="open", revision=1)
    db.add(vac)
    db.flush()

    crit = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="Python Presence",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="Python"),
    )
    cv = CriteriaVersion(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        ordinal=1,
        status="approved",
        revision=1,
        criteria=[crit.model_dump(mode="json")],
    )
    db.add(cv)
    db.flush()
    vac.active_criteria_version_id = cv.id
    db.flush()

    # Candidate with approved profile and ready index
    cand = Candidate(id=uuid.uuid4(), display_name="Elena", status="active", revision=1)
    db.add(cand)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        storage_key=uuid.uuid4(),
        safe_filename="cv.pdf",
        media_type="application/pdf",
        sha256="fake_sha",
        size_bytes=500,
        status="parsed",
    )
    db.add(doc)
    db.flush()

    sb = SourceBlock(id=uuid.uuid4(), document_id=doc.id, anchor="b0", text="Python expert", ordinal=0)
    db.add(sb)
    db.flush()

    pv = ProfileVersion(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        document_id=doc.id,
        ordinal=1,
        revision=1,
        base_candidate_revision=1,
        status="approved",
        provenance={"p": "mock"},
    )
    db.add(pv)
    db.flush()

    cand.approved_profile_version_id = pv.id
    db.flush()

    p_idx = ProfileIndex(
        profile_version_id=pv.id,
        generation_id=gen.id,
        state="ready",
        expected_count=1,
    )
    db.add(p_idx)
    db.flush()

    # Application
    app = Application(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        candidate_id=cand.id,
        revision=0,
        desired_input_revision=0,
    )
    db.add(app)
    db.flush()

    # Create Evaluation snapshot
    eval_row = Evaluation(
        id=uuid.uuid4(),
        application_id=app.id,
        profile_version_id=pv.id,
        criteria_version_id=cv.id,
        embedding_generation_id=gen.id,
        fingerprint="fp_test_123",
        compatibility_key={
            "vacancy_id": str(vac.id),
            "criteria_version_id": str(cv.id),
            "embedding_generation_id": str(gen.id),
            "rule_version": RULE_VERSION,
            "scoring_version": "scoring_v1",
        },
        as_of_date=utcnow().date(),
        inputs={"desired_input_revision": 0},
        results={},
        metrics={
            "assessed_match": "100.00",
            "demonstrated_match": "100.00",
            "coverage": 100,
            "mandatory_unresolved": False,
            "coverage_review": False,
        },
    )
    db.add(eval_row)
    db.flush()
    app.current_evaluation_id = eval_row.id
    db.commit()

    # 1. Matching desired_input_revision -> current is True
    res1 = client.get(f"/api/v1/vacancies/{vac.id}/applications")
    assert res1.status_code == 200
    item1 = res1.json()["items"][0]
    assert item1["index_status"] == "ready"
    assert item1["profile_status"] == "approved"
    assert item1["current_evaluation"] is not None
    assert item1["current_evaluation"]["current"] is True
    assert item1["current_evaluation"]["metrics"]["demonstrated_match"] == "100.00"

    # 2. Advance desired_input_revision on application -> current is False
    app_db = db.get(Application, app.id)
    app_db.desired_input_revision = 1
    db.commit()

    res2 = client.get(f"/api/v1/vacancies/{vac.id}/applications")
    assert res2.status_code == 200
    item2 = res2.json()["items"][0]
    assert item2["current_evaluation"] is None
    historical = item2["latest_historical_evaluation"]
    assert historical["id"] == str(eval_row.id)
    assert historical["current"] is False
