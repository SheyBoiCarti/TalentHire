"""Unit tests for applications service errors."""

from unittest.mock import MagicMock
from uuid import uuid4

from app.errors import AppError
from app.modules.applications.service import (
    VACANCY_CLOSED,
    VACANCY_MISSING,
    ApplicationService,
    vacancy_closed_error,
    vacancy_missing_error,
)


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

