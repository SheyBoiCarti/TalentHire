"""T019 integration tests for manual review decisions, history, and evaluation independence."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.evaluation.models import Evaluation
from app.modules.retrieval.models import EmbeddingGeneration, ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import SkillConfig, SkillPresenceCriterion
from app.modules.vacancies.models import CriteriaVersion, Vacancy


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ReviewCase:
    def __init__(
        self,
        client: TestClient,
        application_id: str,
        evaluation_id: str,
        vacancy_id: str,
        candidate_id: str,
        db: Session,
    ) -> None:
        self.client = client
        self.application_id = application_id
        self.evaluation_id = evaluation_id
        self.vacancy_id = vacancy_id
        self.candidate_id = candidate_id
        self.db = db

    def get_evaluation(self) -> dict[str, Any]:
        response = self.client.get(f"/api/v1/evaluations/{self.evaluation_id}")
        assert response.status_code == 200
        return response.json()


@pytest.fixture
def review_case(client: TestClient, db: Session) -> ReviewCase:
    # 1. AI Setting and Embedding Generation
    gen = EmbeddingGeneration(
        id=uuid.uuid4(),
        identity_hash="review_test_gen_hash",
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

    # 2. Vacancy with Approved Criteria
    vac = Vacancy(
        id=uuid.uuid4(),
        title="Senior Review Engineer",
        description="Must know Python",
        status="open",
        revision=1,
    )
    db.add(vac)
    db.flush()

    crit = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="Python Skill",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="Python"),
    )
    cv = CriteriaVersion(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        ordinal=1,
        revision=1,
        status="approved",
        criteria=[crit.model_dump(mode="json")],
    )
    db.add(cv)
    db.flush()
    vac.active_criteria_version_id = cv.id
    db.flush()

    # 3. Candidate with Approved Profile and Indexed
    cand = Candidate(id=uuid.uuid4(), display_name="Review Candidate", status="active", revision=1)
    db.add(cand)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        storage_key=uuid.uuid4(),
        safe_filename="candidate.pdf",
        media_type="application/pdf",
        sha256="aabbccddeeff11223344",
        size_bytes=1024,
        status="parsed",
    )
    db.add(doc)
    db.flush()

    sb = SourceBlock(id=uuid.uuid4(), document_id=doc.id, anchor="p1", text="Python expert", ordinal=0)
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
        provenance={"provider": "mock"},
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

    # 4. Application
    app = Application(
        id=uuid.uuid4(),
        vacancy_id=vac.id,
        candidate_id=cand.id,
        revision=0,
        desired_input_revision=0,
    )
    db.add(app)
    db.flush()

    # 5. Evaluation snapshot
    eval_row = Evaluation(
        id=uuid.uuid4(),
        application_id=app.id,
        profile_version_id=pv.id,
        criteria_version_id=cv.id,
        embedding_generation_id=gen.id,
        fingerprint="fp_review_test_unique",
        compatibility_key={
            "vacancy_id": str(vac.id),
            "criteria_version_id": str(cv.id),
            "embedding_generation_id": str(gen.id),
            "rule_version": "rules_v1",
            "scoring_version": "scoring_v1",
        },
        as_of_date=datetime.now(UTC).date(),
        inputs={"desired_input_revision": 0},
        results={
            str(crit.id): {
                "criterion_id": str(crit.id),
                "name": crit.name,
                "evaluation_strategy": crit.evaluation_strategy,
                "priority": crit.priority,
                "weight": crit.weight,
                "state": "supported",
                "points": 100,
                "reasons": ["demonstrated"],
                "evidence_ids": [],
                "facts": {"matched_skills": ["python"]},
            }
        },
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

    return ReviewCase(
        client=client,
        application_id=str(app.id),
        evaluation_id=str(eval_row.id),
        vacancy_id=str(vac.id),
        candidate_id=str(cand.id),
        db=db,
    )


def test_manual_shortlist_does_not_change_evaluation(review_case: ReviewCase) -> None:
    c = review_case
    before = c.get_evaluation()
    response = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Synthetic note", "reason": "Recruiter choice"},
    )
    assert response.status_code == 201
    after = c.get_evaluation()
    assert after["fingerprint"] == before["fingerprint"]
    assert after["metrics"] == before["metrics"]

    # Verify review summary is projected on applications list
    list_res = c.client.get(f"/api/v1/vacancies/{c.vacancy_id}/applications")
    assert list_res.status_code == 200
    app_item = list_res.json()["items"][0]
    assert app_item["review_summary"] is not None
    assert app_item["review_summary"]["shortlisted"] is True
    assert app_item["review_summary"]["latest_note"] == "Synthetic note"
    assert app_item["review_summary"]["latest_reason"] == "Recruiter choice"
    assert app_item["review_summary"]["updated_at"] is not None


def test_review_append_history_order(review_case: ReviewCase) -> None:
    c = review_case

    # 1. Action 1: Shortlist with note and reason
    r1 = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "First note", "reason": "Initial review"},
    )
    assert r1.status_code == 201

    # 2. Action 2: Note-only (shortlisted: null, no reason required)
    r2 = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": None, "note": "Second note only"},
    )
    assert r2.status_code == 201
    assert r2.json()["shortlisted"] is None
    assert r2.json()["note"] == "Second note only"

    # 3. Action 3: Reject (shortlisted: false, reason required)
    r3 = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": False, "note": "Final rejection note", "reason": "Failed phone screen"},
    )
    assert r3.status_code == 201

    # GET /applications/{id}/reviews returns history in ascending chronological order
    hist_res = c.client.get(f"/api/v1/applications/{c.application_id}/reviews")
    assert hist_res.status_code == 200
    history = hist_res.json()
    assert len(history) == 3

    assert history[0]["shortlisted"] is True
    assert history[0]["note"] == "First note"
    assert history[0]["reason"] == "Initial review"

    assert history[1]["shortlisted"] is None
    assert history[1]["note"] == "Second note only"
    assert history[1]["reason"] == ""

    assert history[2]["shortlisted"] is False
    assert history[2]["note"] == "Final rejection note"
    assert history[2]["reason"] == "Failed phone screen"

    # Verify summary projects latest nonnull shortlist + latest note
    summary_res = c.client.get(f"/api/v1/vacancies/{c.vacancy_id}/applications")
    summary = summary_res.json()["items"][0]["review_summary"]
    assert summary["shortlisted"] is False
    assert summary["latest_note"] == "Final rejection note"
    assert summary["latest_reason"] == "Failed phone screen"


def test_empty_reason_rejected_when_shortlist_changes(review_case: ReviewCase) -> None:
    c = review_case

    # Initial set requires reason
    r_empty = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Note without reason", "reason": ""},
    )
    assert r_empty.status_code == 422
    assert r_empty.json()["error"]["code"] == "validation_error"

    r_whitespace = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Note", "reason": "   "},
    )
    assert r_whitespace.status_code == 422

    # Note-only with empty reason is permitted
    r_note_only = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": None, "note": "Initial note only", "reason": ""},
    )
    assert r_note_only.status_code == 201

    # Valid initial set
    r_valid = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Initial shortlist", "reason": "Meets criteria"},
    )
    assert r_valid.status_code == 201

    # Change boolean status from True -> False requires reason
    r_change_empty = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": False, "note": "Rejecting", "reason": ""},
    )
    assert r_change_empty.status_code == 422
    assert r_change_empty.json()["error"]["code"] == "validation_error"

    # Same status True -> True does not change status, reason not mandatory
    r_same = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Re-confirming shortlist", "reason": ""},
    )
    assert r_same.status_code == 201


def test_deleting_candidate_returns_404(review_case: ReviewCase) -> None:
    c = review_case

    # Set candidate status to deleting directly in DB
    cand = c.db.get(Candidate, uuid.UUID(c.candidate_id))
    cand.status = "deleting"
    c.db.commit()

    # POST review on deleting candidate returns 404
    r_post = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Attempt review", "reason": "Some reason"},
    )
    assert r_post.status_code == 404
    assert r_post.json()["error"]["code"] == "not_found"

    # GET reviews on deleting candidate returns 404
    r_get = c.client.get(f"/api/v1/applications/{c.application_id}/reviews")
    assert r_get.status_code == 404
    assert r_get.json()["error"]["code"] == "not_found"


def test_html_note_rendered_inert(review_case: ReviewCase) -> None:
    c = review_case

    html_payload = "<script>alert('xss')</script><b>Bold content</b>"
    html_reason = "<img src='x' onerror='alert(1)'>Valid reason"

    response = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": html_payload, "reason": html_reason},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["note"] == html_payload
    assert data["reason"] == html_reason

    # Stored verbatim, not sanitized or stripped
    list_res = c.client.get(f"/api/v1/applications/{c.application_id}/reviews")
    assert list_res.status_code == 200
    assert list_res.json()[0]["note"] == html_payload
    assert list_res.json()[0]["reason"] == html_reason


def test_maximum_sizes(review_case: ReviewCase) -> None:
    c = review_case

    # Note exceeding 10000 characters
    r_note_too_long = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": None, "note": "x" * 10001, "reason": ""},
    )
    assert r_note_too_long.status_code == 422
    assert r_note_too_long.json()["error"]["code"] == "validation_error"

    # Reason exceeding 2000 characters
    r_reason_too_long = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Valid note", "reason": "r" * 2001},
    )
    assert r_reason_too_long.status_code == 422
    assert r_reason_too_long.json()["error"]["code"] == "validation_error"

    # Boundary valid lengths (10000 note, 2000 reason)
    r_valid_boundary = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "x" * 10000, "reason": "r" * 2000},
    )
    assert r_valid_boundary.status_code == 201
    assert len(r_valid_boundary.json()["note"]) == 10000
    assert len(r_valid_boundary.json()["reason"]) == 2000


def test_review_action_immutability(db_factory: Any, review_case: ReviewCase) -> None:
    c = review_case
    r = c.client.post(
        f"/api/v1/applications/{c.application_id}/review",
        json={"shortlisted": True, "note": "Immutability check", "reason": "Initial"},
    )
    assert r.status_code == 201
    action_id = r.json()["id"]

    # 1. UPDATE prohibited on review_actions
    with pytest.raises(DBAPIError) as exc_update, db_factory.begin() as session:
        session.execute(
            text("UPDATE review_actions SET note = 'tampered' WHERE id = :id"),
            {"id": action_id},
        )
    assert "Review actions are append-only" in str(exc_update.value)

    # 2. Direct DELETE prohibited on review_actions
    with pytest.raises(DBAPIError) as exc_del, db_factory.begin() as session:
        session.execute(
            text("DELETE FROM review_actions WHERE id = :id"),
            {"id": action_id},
        )
    assert "Review actions are append-only" in str(exc_del.value)

    # 3. Spoofed app.cleanup_candidate_id without candidate.status='deleting' cannot bypass
    with pytest.raises(DBAPIError) as exc_fake, db_factory.begin() as session:
        session.execute(
            text("SELECT set_config('app.cleanup_candidate_id', :cand_id, true)"),
            {"cand_id": c.candidate_id},
        )
        session.execute(
            text("DELETE FROM review_actions WHERE id = :id"),
            {"id": action_id},
        )
    assert "Review actions are append-only" in str(exc_fake.value)

    # 4. Verified candidate cleanup permits cascade deletion
    with db_factory.begin() as session:
        session.execute(
            text("UPDATE candidates SET status = 'deleting' WHERE id = :id"),
            {"id": c.candidate_id},
        )
        session.execute(
            text("SELECT set_config('app.cleanup_candidate_id', :id, true)"),
            {"id": c.candidate_id},
        )
        session.execute(
            text("DELETE FROM candidates WHERE id = :id"),
            {"id": c.candidate_id},
        )
        count = session.scalar(
            select(text("COUNT(*)")).select_from(text("review_actions")).where(text("id = :id")),
            {"id": action_id},
        )
        assert count == 0

