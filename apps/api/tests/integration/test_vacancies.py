"""T006 real HTTP vacancy/criteria workflow and PostgreSQL immutability."""

import datetime
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.jobs.models import Job
from app.modules.applications.models import Application, ReviewAction
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import CVUploadBatch, CVUploadReceipt, Document, SourceBlock
from app.modules.evaluation.models import Evaluation
from app.modules.evaluation.ranking_models import RankingResult, RankingRun
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.vacancies.models import CriteriaVersion, Vacancy
from app.modules.vacancies.suggestion_models import SuggestionRun


def create_vacancy(client, **overrides):
    payload = {"title": "Synthetic role", **overrides}
    response = client.post("/api/v1/vacancies", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def sql_criterion(**overrides):
    value = {
        "id": str(uuid.uuid4()),
        "name": "SQL",
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "SQL"},
        "priority": "mandatory",
        "weight": 100,
    }
    value.update(overrides)
    return value


def save_draft(client, vacancy, criteria, expected_revision):
    return client.put(
        f"/api/v1/vacancies/{vacancy['id']}/criteria/draft",
        json={"criteria": criteria, "expected_revision": expected_revision},
    )


def approve(client, vacancy, version, expected_revision):
    return client.post(
        f"/api/v1/vacancies/{vacancy['id']}/criteria/{version['id']}/approve",
        json={"expected_revision": expected_revision},
    )


def test_vacancy_http_works_without_ai_settings(client):
    vacancy = create_vacancy(client, description="")
    assert vacancy["description"] == ""
    assert vacancy["status"] == "open"
    assert vacancy["revision"] == 0
    assert vacancy["active_criteria_version_id"] is None
    assert vacancy["active_criteria"] is None
    assert vacancy["latest_draft"] is None

    detail = client.get(f"/api/v1/vacancies/{vacancy['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == vacancy["id"]

    listing = client.get("/api/v1/vacancies")
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()["items"]] == [vacancy["id"]]
    assert listing.json()["next_cursor"] is None

    assert client.get(f"/api/v1/vacancies/{uuid.uuid4()}").status_code == 404


def test_draft_approve_and_history(client, db):
    vacancy = create_vacancy(client, description="Build reliable systems.")
    draft_response = save_draft(client, vacancy, [sql_criterion()], vacancy["revision"])
    assert draft_response.status_code == 200, draft_response.text
    draft = draft_response.json()
    assert draft["status"] == "draft"
    assert draft["ordinal"] == 1

    refreshed = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert refreshed["revision"] == 1
    assert refreshed["latest_draft"]["id"] == draft["id"]

    approved_response = approve(client, vacancy, draft, refreshed["revision"])
    assert approved_response.status_code == 200, approved_response.text
    approved = approved_response.json()
    assert approved["status"] == "approved"

    detail = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert detail["active_criteria_version_id"] == draft["id"]
    assert detail["active_criteria"]["id"] == draft["id"]
    assert detail["latest_draft"] is None

    stored = db.get(CriteriaVersion, uuid.UUID(draft["id"]))
    approved_json = stored.criteria

    # Editing after approval creates a new draft without touching the snapshot.
    changed = sql_criterion(name="SQL (updated)")
    second = save_draft(client, vacancy, [changed], detail["revision"])
    assert second.status_code == 200, second.text
    assert second.json()["ordinal"] == 2
    db.expire_all()
    stored = db.get(CriteriaVersion, uuid.UUID(draft["id"]))
    assert stored.criteria == approved_json
    current = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert current["active_criteria"]["id"] == draft["id"]
    assert current["latest_draft"]["id"] == second.json()["id"]


def test_stale_revisions_are_conflicts(client):
    vacancy = create_vacancy(client)
    draft = save_draft(client, vacancy, [sql_criterion()], vacancy["revision"]).json()
    stale_approve = approve(client, vacancy, draft, expected_revision=0)
    assert stale_approve.status_code == 409
    assert stale_approve.json()["error"]["code"] == "stale_revision"

    refreshed = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert approve(client, vacancy, draft, refreshed["revision"]).status_code == 200

    stale_save = save_draft(client, vacancy, [sql_criterion()], refreshed["revision"])
    assert stale_save.status_code == 409
    assert stale_save.json()["error"]["code"] == "stale_revision"


def test_invalid_criteria_are_rejected(client):
    vacancy = create_vacancy(client)
    wrong = save_draft(
        client, vacancy, [sql_criterion(weight=99)], vacancy["revision"]
    )
    assert wrong.status_code == 422
    assert wrong.json()["error"]["code"] == "validation_error"
    detail = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert detail["latest_draft"] is None


def test_closed_vacancy_rejects_criteria_changes(client):
    vacancy = create_vacancy(client)
    draft = save_draft(client, vacancy, [sql_criterion()], vacancy["revision"]).json()
    detail = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    closed = client.patch(
        f"/api/v1/vacancies/{vacancy['id']}",
        json={"status": "closed", "expected_revision": detail["revision"]},
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    blocked_save = save_draft(
        client, vacancy, [sql_criterion()], closed.json()["revision"]
    )
    assert blocked_save.status_code == 409
    assert blocked_save.json()["error"]["code"] == "vacancy_closed"

    blocked_approve = approve(client, vacancy, draft, closed.json()["revision"])
    assert blocked_approve.status_code == 409
    assert blocked_approve.json()["error"]["code"] == "vacancy_closed"


def test_direct_sql_cannot_mutate_approved_criteria(client, db):
    vacancy = create_vacancy(client)
    draft = save_draft(client, vacancy, [sql_criterion()], vacancy["revision"]).json()
    detail = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    assert approve(client, vacancy, draft, detail["revision"]).status_code == 200

    version_id = uuid.UUID(draft["id"])
    stored = db.get(CriteriaVersion, version_id)
    assert stored is not None
    approved_criteria = stored.criteria

    with pytest.raises(DBAPIError, match="approved criteria are immutable"):
        db.execute(
            text("UPDATE criteria_versions SET criteria = '[]' WHERE id = :id"),
            {"id": version_id},
        )
    db.rollback()

    with pytest.raises(DBAPIError, match="approved criteria are immutable"):
        db.execute(
            text("DELETE FROM criteria_versions WHERE id = :id"),
            {"id": version_id},
        )
    db.rollback()

    stored = db.get(CriteriaVersion, version_id)
    assert stored is not None
    assert stored.criteria == approved_criteria


def test_description_edit_increments_only_description_revision(client):
    vacancy = create_vacancy(client, description="First")
    updated = client.patch(
        f"/api/v1/vacancies/{vacancy['id']}",
        json={"description": "Second", "expected_revision": 0},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["description"] == "Second"
    assert body["description_revision"] == 1
    assert body["revision"] == 1
    assert client.get("/api/v1/settings").json()["llm"]["ready"] is False


def test_list_cursor_is_bounded_and_opaque(client):
    created = [create_vacancy(client, title=f"Role {index}") for index in range(3)]
    first = client.get("/api/v1/vacancies", params={"limit": 2}).json()
    assert len(first["items"]) == 2
    assert first["next_cursor"]
    second = client.get(
        "/api/v1/vacancies", params={"limit": 2, "cursor": first["next_cursor"]}
    ).json()
    assert len(second["items"]) == 1
    assert {item["id"] for item in first["items"]} | {
        item["id"] for item in second["items"]
    } == {item["id"] for item in created}

    invalid = client.get("/api/v1/vacancies", params={"cursor": "not-a-cursor"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_cursor"
    too_many = client.get("/api/v1/vacancies", params={"limit": 101})
    assert too_many.status_code == 422


def test_criteria_pointer_must_reference_same_vacancy(client, db):
    first = create_vacancy(client, title="First")
    second = create_vacancy(client, title="Second")
    draft = save_draft(client, first, [sql_criterion()], first["revision"]).json()
    db.execute(
        text("UPDATE vacancies SET active_criteria_version_id = :version WHERE id = :id"),
        {"version": uuid.UUID(draft["id"]), "id": uuid.UUID(second["id"])},
    )
    with pytest.raises(DBAPIError):
        db.commit()
    db.rollback()
    # The row is still present and untouched.
    assert db.get(Vacancy, uuid.UUID(second["id"])) is not None


def test_delete_missing_vacancy_returns_404(client):
    response = client.delete(f"/api/v1/vacancies/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_delete_closed_vacancy_succeeds(client):
    vacancy = create_vacancy(client, title="Closing soon")
    closed = client.patch(
        f"/api/v1/vacancies/{vacancy['id']}",
        json={"status": "closed", "expected_revision": vacancy["revision"]},
    )
    assert closed.status_code == 200

    deleted = client.delete(f"/api/v1/vacancies/{vacancy['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/vacancies/{vacancy['id']}").status_code == 404
    assert client.delete(f"/api/v1/vacancies/{vacancy['id']}").status_code == 404


def test_delete_vacancy_cascades_dependent_records_and_preserves_candidates(client, db, db_factory):
    vac1 = create_vacancy(client, title="Role to delete", description="Build reliable APIs.")
    vac2 = create_vacancy(client, title="Surviving role", description="Keep running.")
    vac1_id = uuid.UUID(vac1["id"])
    vac2_id = uuid.UUID(vac2["id"])

    # Approved criteria v1 + pending draft v2 on vac1
    draft1 = save_draft(client, vac1, [sql_criterion()], vac1["revision"]).json()
    refreshed = client.get(f"/api/v1/vacancies/{vac1_id}").json()
    approved1 = approve(client, vac1, draft1, refreshed["revision"]).json()
    crit1_id = uuid.UUID(approved1["id"])
    after_approve = client.get(f"/api/v1/vacancies/{vac1_id}").json()
    draft2 = save_draft(
        client, vac1, [sql_criterion(name="SQL v2")], after_approve["revision"]
    ).json()
    crit2_id = uuid.UUID(draft2["id"])

    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="vac-del-hash",
            regeneration_nonce=0,
            identity={"provider": "mock"},
            dimension=2,
        )
        session.add(gen)
        session.flush()

        # Shared candidate (attached to vac1 and vac2) and vac1-only candidate
        cand_shared = Candidate(display_name="Shared Candidate", status="active", revision=1)
        cand_only = Candidate(display_name="Vac1 Only Candidate", status="active", revision=1)
        session.add_all([cand_shared, cand_only])
        session.flush()

        doc_shared = Document(
            id=uuid.uuid4(),
            candidate_id=cand_shared.id,
            storage_key=uuid.uuid4(),
            safe_filename="shared.pdf",
            media_type="application/pdf",
            sha256="sha-shared",
            size_bytes=123,
            status="parsed",
        )
        doc_only = Document(
            id=uuid.uuid4(),
            candidate_id=cand_only.id,
            storage_key=uuid.uuid4(),
            safe_filename="only.pdf",
            media_type="application/pdf",
            sha256="sha-only",
            size_bytes=456,
            status="pending",
        )
        session.add_all([doc_shared, doc_only])
        session.flush()

        session.add(
            SourceBlock(
                id=uuid.uuid4(),
                document_id=doc_shared.id,
                anchor="p1:b1",
                text="Built SQL services.",
                ordinal=0,
            )
        )

        pv_shared = ProfileVersion(
            id=uuid.uuid4(),
            candidate_id=cand_shared.id,
            document_id=doc_shared.id,
            ordinal=1,
            revision=1,
            base_candidate_revision=1,
            status="draft",
            provenance={"provider": "mock"},
        )
        session.add(pv_shared)
        session.flush()
        session.add(
            ProfileAttribute(
                id=uuid.uuid4(),
                profile_version_id=pv_shared.id,
                kind="skill",
                facts={"name": "SQL"},
                evidence=[{"block_id": "p1:b1", "start": 0, "end": 19, "excerpt": "Built SQL services."}],
                claim_context={"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                confirmed=True,
                scoreable=True,
            )
        )
        session.flush()
        pv_shared.status = "approved"
        cand_shared.approved_profile_version_id = pv_shared.id

        app_vac1_shared = Application(
            id=uuid.uuid4(),
            vacancy_id=vac1_id,
            candidate_id=cand_shared.id,
            revision=1,
            cv_document_id=doc_shared.id,
        )
        app_vac2_shared = Application(
            id=uuid.uuid4(),
            vacancy_id=vac2_id,
            candidate_id=cand_shared.id,
            revision=1,
            cv_document_id=doc_shared.id,
        )
        app_vac1_only = Application(
            id=uuid.uuid4(),
            vacancy_id=vac1_id,
            candidate_id=cand_only.id,
            revision=1,
            cv_document_id=doc_only.id,
        )
        session.add_all([app_vac1_shared, app_vac2_shared, app_vac1_only])
        session.flush()

        ev1 = Evaluation(
            id=uuid.uuid4(),
            application_id=app_vac1_shared.id,
            profile_version_id=pv_shared.id,
            criteria_version_id=crit1_id,
            embedding_generation_id=gen.id,
            fingerprint="fp-vac-del-1",
            compatibility_key={"rule_version": "v1"},
            as_of_date=datetime.date(2026, 1, 1),
            inputs={},
            results={},
            metrics={"demonstrated_match": "100.00"},
        )
        session.add(ev1)
        session.flush()
        app_vac1_shared.current_evaluation_id = ev1.id

        review1 = ReviewAction(
            id=uuid.uuid4(),
            application_id=app_vac1_shared.id,
            shortlisted=True,
            note="Great SQL background",
            reason="Shortlisted for call",
        )
        session.add(review1)

        run1 = RankingRun(
            id=uuid.uuid4(),
            vacancy_id=vac1_id,
            criteria_version_id=crit1_id,
            scoring_version="ranking_v1",
            as_of_date=datetime.date(2026, 1, 1),
        )
        session.add(run1)
        session.flush()
        session.add(
            RankingResult(
                run_id=run1.id,
                application_id=app_vac1_shared.id,
                profile_id=pv_shared.id,
                profile_ordinal=1,
                score=100,
                required_gaps=[],
                breakdown=[],
                provenance={},
            )
        )

        suggest_job_1 = Job(
            id=uuid.uuid4(),
            kind="vacancy.suggest",
            payload={"vacancy_id": str(vac1_id), "description_revision": 0},
            idempotency_key=f"suggest-{vac1_id}",
            status="queued",
        )
        eval_job_1 = Job(
            id=uuid.uuid4(),
            kind="application.evaluate",
            payload={"vacancy_id": str(vac1_id), "application_id": str(app_vac1_shared.id)},
            candidate_id=cand_shared.id,
            idempotency_key=f"eval-{app_vac1_shared.id}",
            status="running",
            lease_token=uuid.uuid4(),
            lease_until=datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=2),
        )
        work_job_1 = Job(
            id=uuid.uuid4(),
            kind="ranking.work_evidence",
            payload={"run_id": str(run1.id), "application_id": str(app_vac1_shared.id)},
            candidate_id=cand_shared.id,
            idempotency_key=f"work-{run1.id}",
            status="queued",
        )
        extract_job_only = Job(
            id=uuid.uuid4(),
            kind="document.extract",
            payload={"document_id": str(doc_only.id), "candidate_id": str(cand_only.id), "application_id": str(app_vac1_only.id)},
            candidate_id=cand_only.id,
            idempotency_key=f"extract-{doc_only.id}",
            status="queued",
        )
        suggest_job_2 = Job(
            id=uuid.uuid4(),
            kind="vacancy.suggest",
            payload={"vacancy_id": str(vac2_id), "description_revision": 0},
            idempotency_key=f"suggest-{vac2_id}",
            status="queued",
        )
        session.add_all([suggest_job_1, eval_job_1, work_job_1, extract_job_only, suggest_job_2])

        session.add(
            SuggestionRun(
                id=uuid.uuid4(),
                vacancy_id=vac1_id,
                description_revision=0,
                llm_revision=0,
                provenance={"provider": "mock"},
                job_id=suggest_job_1.id,
                draft={"proposals": [], "requirements_to_review": []},
            )
        )

        batch1 = CVUploadBatch(id=uuid.uuid4(), vacancy_id=vac1_id)
        session.add(batch1)
        session.flush()
        session.add(
            CVUploadReceipt(
                batch_id=batch1.id,
                ordinal=0,
                candidate_id=cand_only.id,
                payload={"ordinal": 0, "filename": "only.pdf", "status": "accepted"},
            )
        )

        shared_id = cand_shared.id
        only_id = cand_only.id
        doc_shared_id = doc_shared.id
        doc_only_id = doc_only.id
        pv_shared_id = pv_shared.id
        app_vac2_shared_id = app_vac2_shared.id
        suggest1_id = suggest_job_1.id
        eval1_id = eval_job_1.id
        work1_id = work_job_1.id
        extract_id = extract_job_only.id
        suggest2_id = suggest_job_2.id

    deleted = client.delete(f"/api/v1/vacancies/{vac1_id}")
    assert deleted.status_code == 204
    assert deleted.content == b""

    assert client.get(f"/api/v1/vacancies/{vac1_id}").status_code == 404
    assert client.delete(f"/api/v1/vacancies/{vac1_id}").status_code == 404
    listing = client.get("/api/v1/vacancies").json()
    assert [item["id"] for item in listing["items"]] == [str(vac2_id)]

    # Candidates, documents, profiles, and vac2 application remain intact
    links_shared = client.get(f"/api/v1/candidates/{shared_id}/links")
    assert links_shared.status_code == 200
    assert [v["id"] for v in links_shared.json()["vacancies"]] == [str(vac2_id)]
    assert [d["id"] for d in links_shared.json()["documents"]] == [str(doc_shared_id)]

    links_only = client.get(f"/api/v1/candidates/{only_id}/links")
    assert links_only.status_code == 200
    assert links_only.json()["vacancies"] == []
    assert [d["id"] for d in links_only.json()["documents"]] == [str(doc_only_id)]

    with db_factory() as session:
        assert session.get(Vacancy, vac1_id) is None
        assert session.get(CriteriaVersion, crit1_id) is None
        assert session.get(CriteriaVersion, crit2_id) is None
        assert session.scalar(select(func.count(SuggestionRun.id)).where(SuggestionRun.vacancy_id == vac1_id)) == 0
        assert session.scalar(select(func.count(Application.id)).where(Application.vacancy_id == vac1_id)) == 0
        assert session.scalar(select(func.count(Evaluation.id))) == 0
        assert session.scalar(select(func.count(ReviewAction.id))) == 0
        assert session.scalar(select(func.count(RankingRun.id)).where(RankingRun.vacancy_id == vac1_id)) == 0
        assert session.scalar(select(func.count(RankingResult.run_id))) == 0
        assert session.scalar(select(func.count(CVUploadBatch.id)).where(CVUploadBatch.vacancy_id == vac1_id)) == 0
        assert session.scalar(select(func.count(CVUploadReceipt.batch_id))) == 0

        assert session.get(Candidate, shared_id) is not None
        assert session.get(Candidate, only_id) is not None
        assert session.get(Document, doc_shared_id) is not None
        assert session.get(Document, doc_only_id) is not None
        assert session.get(ProfileVersion, pv_shared_id) is not None
        assert session.get(Application, app_vac2_shared_id) is not None

        for cancelled_id in (suggest1_id, eval1_id, work1_id):
            j = session.get(Job, cancelled_id)
            assert j is not None
            assert j.status == "cancelled"
            assert j.safe_error == "vacancy_deleted"
            assert j.lease_token is None

        for active_id in (extract_id, suggest2_id):
            j = session.get(Job, active_id)
            assert j is not None
            assert j.status == "queued"


def test_direct_sql_cannot_bypass_vacancy_cleanup_immutability(client, db_factory):
    vacancy = create_vacancy(client, title="Immutable guard test")
    vac_id = uuid.UUID(vacancy["id"])
    draft = save_draft(client, vacancy, [sql_criterion()], vacancy["revision"]).json()
    refreshed = client.get(f"/api/v1/vacancies/{vac_id}").json()
    approved = approve(client, vacancy, draft, refreshed["revision"]).json()
    crit_id = uuid.UUID(approved["id"])

    # Spoofed app.cleanup_vacancy_id cannot directly delete approved criteria
    with pytest.raises(DBAPIError, match="approved criteria are immutable"), db_factory.begin() as session:
        session.execute(
            text("SELECT set_config('app.cleanup_vacancy_id', :vac_id, true)"),
            {"vac_id": str(vac_id)},
        )
        session.execute(text("DELETE FROM criteria_versions WHERE id = :id"), {"id": crit_id})

    # Unverified DELETE FROM vacancies without app.cleanup_vacancy_id is blocked when approved criteria exist
    with pytest.raises(DBAPIError, match="approved criteria are immutable"), db_factory.begin() as session:
        session.execute(text("DELETE FROM vacancies WHERE id = :id"), {"id": vac_id})

    with db_factory() as session:
        assert session.get(Vacancy, vac_id) is not None
        assert session.get(CriteriaVersion, crit_id) is not None
