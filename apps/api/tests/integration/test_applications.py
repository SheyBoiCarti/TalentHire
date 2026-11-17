"""T007 real candidate/application HTTP paths and invalidation."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.modules.applications.models import Application
from app.modules.applications.service import ApplicationService


def create_vacancy(client, title="Synthetic role"):
    response = client.post("/api/v1/vacancies", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def create_candidate(client, name="Synthetic One"):
    response = client.post("/api/v1/candidates", json={"display_name": name})
    assert response.status_code == 201, response.text
    return response.json()


def attach(client, vacancy_id, candidate_id):
    return client.post(
        f"/api/v1/vacancies/{vacancy_id}/applications", json={"candidate_id": candidate_id}
    )


def test_application_attach_is_idempotent(client):
    vacancy = create_vacancy(client)
    candidate = create_candidate(client)
    url = f"/api/v1/vacancies/{vacancy['id']}/applications"
    first = attach(client, vacancy["id"], candidate["id"])
    second = attach(client, vacancy["id"], candidate["id"])
    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert first.json()["id"] == second.json()["id"]
    assert [x["id"] for x in client.get(url).json()["items"]] == [first.json()["id"]]


def test_application_reads_have_no_fake_score_or_pointer(client):
    vacancy = create_vacancy(client)
    candidate = create_candidate(client)
    application = attach(client, vacancy["id"], candidate["id"]).json()
    assert application["current_evaluation_id"] is None
    assert application["desired_input_revision"] == 0
    assert application["revision"] == 0
    assert "score" not in application
    listed = client.get(f"/api/v1/vacancies/{vacancy['id']}/applications").json()["items"][0]
    assert listed == application


def test_missing_and_closed_vacancies_are_safe_errors(client):
    candidate = create_candidate(client)
    missing = attach(client, str(uuid.uuid4()), candidate["id"])
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    vacancy = create_vacancy(client)
    closed = client.patch(
        f"/api/v1/vacancies/{vacancy['id']}",
        json={"status": "closed", "expected_revision": vacancy["revision"]},
    )
    assert closed.status_code == 200
    refused = attach(client, vacancy["id"], candidate["id"])
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "vacancy_closed"
    assert client.get(f"/api/v1/vacancies/{vacancy['id']}/applications").status_code == 200


def test_missing_and_deleting_candidates_are_hidden(client, db):
    vacancy = create_vacancy(client)
    missing = attach(client, vacancy["id"], str(uuid.uuid4()))
    assert missing.status_code == 404

    candidate = create_candidate(client)
    assert attach(client, vacancy["id"], candidate["id"]).status_code == 201
    db.execute(
        text("UPDATE candidates SET status = 'deleting' WHERE id = :id"),
        {"id": uuid.UUID(candidate["id"])},
    )
    db.commit()

    assert client.get(f"/api/v1/candidates/{candidate['id']}").status_code == 404
    assert client.get("/api/v1/candidates").json()["items"] == []
    assert attach(client, vacancy["id"], candidate["id"]).status_code == 404
    assert client.get(f"/api/v1/vacancies/{vacancy['id']}/applications").json()["items"] == []


def test_same_display_name_stays_distinct(client):
    first = create_candidate(client, "Synthetic Same")
    second = create_candidate(client, "Synthetic Same")
    assert first["id"] != second["id"]
    names = [item["display_name"] for item in client.get("/api/v1/candidates").json()["items"]]
    assert names.count("Synthetic Same") == 2


def test_concurrent_attach_creates_one_row(client, db_factory):
    vacancy = create_vacancy(client)
    candidate = create_candidate(client)
    barrier = threading.Barrier(2)

    def attach_concurrently() -> bool:
        service = ApplicationService(db_factory)
        barrier.wait()
        return service.attach_result(
            uuid.UUID(vacancy["id"]), uuid.UUID(candidate["id"])
        )[1]

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [future.result() for future in [executor.submit(attach_concurrently) for _ in range(2)]]

    assert sorted(results) == [False, True]
    with db_factory() as session:
        rows = session.execute(
            text(
                "SELECT count(*) FROM applications WHERE vacancy_id = :vacancy "
                "AND candidate_id = :candidate"
            ),
            {
                "vacancy": uuid.UUID(vacancy["id"]),
                "candidate": uuid.UUID(candidate["id"]),
            },
        ).scalar_one()
    assert rows == 1


def test_application_cursor_is_bounded(client):
    vacancy = create_vacancy(client)
    candidates = [create_candidate(client, f"Person {index}") for index in range(3)]
    for candidate in candidates:
        assert attach(client, vacancy["id"], candidate["id"]).status_code == 201
    first = client.get(
        f"/api/v1/vacancies/{vacancy['id']}/applications", params={"limit": 2}
    ).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = client.get(
        f"/api/v1/vacancies/{vacancy['id']}/applications",
        params={"limit": 2, "cursor": first["next_cursor"]},
    ).json()
    assert len(second["items"]) == 1
    assert {item["candidate_id"] for item in first["items"] + second["items"]} == {
        candidate["id"] for candidate in candidates
    }
    invalid = client.get(
        f"/api/v1/vacancies/{vacancy['id']}/applications", params={"cursor": "broken"}
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_cursor"


def test_approval_invalidates_but_description_edit_does_not(client, db):
    vacancy = create_vacancy(client, "Role")
    candidate = create_candidate(client)
    application = attach(client, vacancy["id"], candidate["id"]).json()

    criterion = {
        "id": str(uuid.uuid4()),
        "name": "SQL",
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "SQL"},
        "priority": "mandatory",
        "weight": 100,
    }
    current = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    draft = client.put(
        f"/api/v1/vacancies/{vacancy['id']}/criteria/draft",
        json={"criteria": [criterion], "expected_revision": current["revision"]},
    )
    assert draft.status_code == 200, draft.text
    current = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    approved = client.post(
        f"/api/v1/vacancies/{vacancy['id']}/criteria/{draft.json()['id']}/approve",
        json={"expected_revision": current["revision"]},
    )
    assert approved.status_code == 200, approved.text

    db.expire_all()
    invalidated = db.get(Application, uuid.UUID(application["id"]))
    assert invalidated is not None
    assert invalidated.current_evaluation_id is None
    assert invalidated.desired_input_revision == 1

    current = client.get(f"/api/v1/vacancies/{vacancy['id']}").json()
    edited = client.patch(
        f"/api/v1/vacancies/{vacancy['id']}",
        json={"description": "Only the description changed", "expected_revision": current["revision"]},
    )
    assert edited.status_code == 200
    db.expire_all()
    unchanged = db.get(Application, uuid.UUID(application["id"]))
    assert unchanged is not None
    assert unchanged.desired_input_revision == 1


def test_invalidation_scope_must_be_explicit(db):
    from app.modules.applications.invalidation import invalidate_applications

    with pytest.raises(ValueError):
        invalidate_applications(db)
    with pytest.raises(ValueError):
        invalidate_applications(db, all_current=True, vacancy_id=uuid.uuid4())
