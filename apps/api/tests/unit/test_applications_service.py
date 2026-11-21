"""Unit tests for applications service errors and batch loading."""

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4

from app.errors import AppError
from app.jobs.models import Job
from app.modules.applications.models import Application, ReviewAction
from app.modules.applications.schemas import ApplicationList
from app.modules.applications.service import (
    VACANCY_CLOSED,
    VACANCY_MISSING,
    ApplicationService,
    _read,
    _read_batch,
    vacancy_closed_error,
    vacancy_missing_error,
)
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.evaluation.models import Evaluation
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.vacancies.models import Vacancy


def test_applications_service_error_instances_are_fresh() -> None:
    e1 = vacancy_missing_error()
    e2 = vacancy_missing_error()
    assert e1 is not e2
    assert e1.code == "not_found"
    assert e1.status == 404

    c1 = vacancy_closed_error()
    c2 = vacancy_closed_error()
    assert c1 is not c2
    assert c1.code == "vacancy_closed"
    assert c1.status == 409

    # Backward compatibility module-level constants exist and have correct properties
    assert VACANCY_MISSING.code == "not_found"
    assert VACANCY_CLOSED.code == "vacancy_closed"


def test_application_service_raises_fresh_error_instances() -> None:
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = None
    session.get.return_value = None
    factory = MagicMock()
    factory.return_value.__enter__.return_value = session

    service = ApplicationService(factory)
    vid = uuid4()
    cid = uuid4()

    errors: list[AppError] = []
    for _ in range(5):
        try:
            service.attach(vid, cid)
        except AppError as exc:
            errors.append(exc)

    assert len(errors) == 5
    assert len({id(e) for e in errors}) == 5
    for err in errors:
        assert err.code == "not_found"

    errors.clear()
    for _ in range(5):
        try:
            service.list(vid)
        except AppError as exc:
            errors.append(exc)

    assert len(errors) == 5
    assert len({id(e) for e in errors}) == 5
    for err in errors:
        assert err.code == "not_found"


def test_read_batch_handles_empty():
    session = MagicMock()
    result = _read_batch(session, [])
    assert result == []
    # No DB queries should be made for empty list
    session.get.assert_not_called()
    session.scalars.assert_not_called()


def test_read_batch_single_and_multiple_applications():
    vid = uuid4()
    now = datetime.now(UTC)

    # Candidate 1: has approved profile, evaluation, job, review action
    c1_id = uuid4()
    pv1_id = uuid4()
    gen_id = uuid4()
    eval1_id = uuid4()
    job1_id = uuid4()
    app1_id = uuid4()

    c1 = Candidate(
        id=c1_id,
        display_name="Candidate One",
        status="active",
        approved_profile_version_id=pv1_id,
    )
    app1 = Application(
        id=app1_id,
        vacancy_id=vid,
        candidate_id=c1_id,
        revision=1,
        desired_input_revision=0,
        current_evaluation_id=eval1_id,
        created_at=now,
    )
    idx1 = ProfileIndex(
        profile_version_id=pv1_id,
        generation_id=gen_id,
        state="ready",
    )
    crit_id = uuid4()
    eval1 = Evaluation(
        id=eval1_id,
        application_id=app1_id,
        profile_version_id=pv1_id,
        criteria_version_id=crit_id,
        embedding_generation_id=gen_id,
        fingerprint="fp1",
        compatibility_key={
            "vacancy_id": str(vid),
            "criteria_version_id": str(crit_id),
            "embedding_generation_id": str(gen_id),
            "rule_version": "1.0",
            "scoring_version": "1.0",
        },
        as_of_date=now.date(),
        inputs={"desired_input_revision": 0},
        results={},
        metrics={"assessed_match": "92.5", "coverage": 100},
        created_at=now,
    )
    job1 = Job(
        id=job1_id,
        kind="evaluation",
        payload={"application_id": str(app1_id)},
        candidate_id=c1_id,
        status="succeeded",
        attempt=1,
        available_at=now,
        safe_error=None,
        result=None,
        created_at=now,
    )
    action1 = ReviewAction(
        id=uuid4(),
        application_id=app1_id,
        shortlisted=True,
        note="Top tier",
        reason="Exemplary background",
        created_at=now,
    )

    # Candidate 2: no approved profile, has draft profile, no eval, job by candidate_id
    c2_id = uuid4()
    pv2_id = uuid4()
    app2_id = uuid4()
    job2_id = uuid4()

    c2 = Candidate(
        id=c2_id,
        display_name="Candidate Two",
        status="active",
        approved_profile_version_id=None,
    )
    app2 = Application(
        id=app2_id,
        vacancy_id=vid,
        candidate_id=c2_id,
        revision=0,
        desired_input_revision=0,
        current_evaluation_id=None,
        created_at=now,
    )
    pv2 = ProfileVersion(
        id=pv2_id,
        candidate_id=c2_id,
        ordinal=2,
        status="draft",
    )
    job2 = Job(
        id=job2_id,
        kind="extract",
        payload={},
        candidate_id=c2_id,
        status="running",
        attempt=0,
        available_at=now,
        safe_error=None,
        result=None,
        created_at=now,
    )

    setting = AISetting(id=1, active_generation_id=gen_id)

    # Setup mock session to answer bulk queries
    session = MagicMock()

    def fake_get(model, pk):
        if model is AISetting and pk == 1:
            return setting
        return None

    session.get.side_effect = fake_get

    def fake_scalars(statement):
        result = MagicMock()
        stmt_str = str(statement)
        if "FROM candidates" in stmt_str or "from candidates" in stmt_str.lower():
            result.all.return_value = [c1, c2]
        elif "FROM profile_versions" in stmt_str or "from profile_versions" in stmt_str.lower():
            result.all.return_value = [pv2]
        elif "FROM profile_indexes" in stmt_str or "from profile_indexes" in stmt_str.lower():
            result.all.return_value = [idx1]
        elif "FROM evaluations" in stmt_str or "from evaluations" in stmt_str.lower():
            result.__iter__.return_value = [] if "DISTINCT ON" in stmt_str else [eval1]
        elif "FROM jobs" in stmt_str or "from jobs" in stmt_str.lower():
            result.all.return_value = [job1, job2]
            result.__iter__.return_value = [job1, job2]
        elif "FROM review_actions" in stmt_str or "from review_actions" in stmt_str.lower():
            result.all.return_value = [action1]
            result.__iter__.return_value = [action1]
        else:
            result.all.return_value = []
            result.__iter__.return_value = []
        return result

    session.scalars.side_effect = fake_scalars

    # 1. Test single application
    batch_single = _read_batch(session, [app1])
    assert len(batch_single) == 1
    r1 = batch_single[0]
    assert r1.id == app1_id
    assert r1.candidate_display_name == "Candidate One"
    assert r1.profile_id == pv1_id
    assert r1.profile_status == "approved"
    assert r1.index_status == "ready"
    assert r1.current_evaluation is not None
    assert r1.current_evaluation.metrics.assessed_match == "92.5"
    assert r1.latest_job is not None
    assert r1.latest_job.id == job1_id
    assert r1.review_summary is not None
    assert r1.review_summary.shortlisted is True
    assert r1.review_summary.latest_note == "Top tier"

    # 2. Test multiple applications in a single batch
    batch_multi = _read_batch(session, [app1, app2])
    assert len(batch_multi) == 2
    assert batch_multi[0].id == app1_id
    assert batch_multi[1].id == app2_id

    r2 = batch_multi[1]
    assert r2.candidate_display_name == "Candidate Two"
    assert r2.profile_id == pv2_id
    assert r2.profile_status == "draft"
    assert r2.index_status == "unindexed"
    assert r2.current_evaluation is None
    assert r2.latest_job is not None
    assert r2.latest_job.id == job2_id
    assert r2.latest_job.status == "running"
    assert r2.review_summary is None

    # 3. Test _read matches _read_batch
    read1 = _read(session, app1)
    assert read1 == r1


def test_application_service_list_uses_batch_loading():
    vid = uuid4()
    now = datetime.now(UTC)
    c_id = uuid4()
    app_id = uuid4()

    vacancy = Vacancy(id=vid, status="open", title="Software Engineer")
    candidate = Candidate(id=c_id, display_name="Alice", status="active")
    application = Application(
        id=app_id,
        vacancy_id=vid,
        candidate_id=c_id,
        revision=0,
        desired_input_revision=0,
        current_evaluation_id=None,
        created_at=now,
    )

    session = MagicMock()

    def fake_get(model, pk):
        if model is Vacancy and pk == vid:
            return vacancy
        if model is AISetting and pk == 1:
            return AISetting(id=1, active_generation_id=None)
        return None

    session.get.side_effect = fake_get

    # execute returns the applications page query
    exec_result = MagicMock()
    exec_result.scalars.return_value = [application]
    session.execute.return_value = exec_result

    def fake_scalars(statement):
        res = MagicMock()
        stmt_str = str(statement)
        if "FROM candidates" in stmt_str or "from candidates" in stmt_str.lower():
            res.all.return_value = [candidate]
        else:
            res.all.return_value = []
            res.__iter__.return_value = []
        return res

    session.scalars.side_effect = fake_scalars

    factory = MagicMock()
    factory.return_value.__enter__.return_value = session

    service = ApplicationService(factory)
    result = service.list(vid)

    assert isinstance(result, ApplicationList)
    assert len(result.items) == 1
    assert result.items[0].id == app_id
    assert result.items[0].candidate_display_name == "Alice"
    assert result.next_cursor is None


