"""T006 real HTTP vacancy/criteria workflow and PostgreSQL immutability."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.vacancies.models import CriteriaVersion, Vacancy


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
