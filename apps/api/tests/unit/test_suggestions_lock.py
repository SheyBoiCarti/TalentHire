"""Unit tests verifying suggestions service runs without row locking on settings."""

import uuid
from datetime import UTC, datetime
from unittest.mock import MagicMock

from app.jobs.schemas import JobRead
from app.modules.settings.models import AISetting
from app.modules.vacancies.models import Vacancy
from app.modules.vacancies.suggestions import KIND_VACANCY_SUGGEST, SuggestionService


def test_suggestions_request_does_not_lock_aisetting():
    vid = uuid.uuid4()
    setting = AISetting(
        id=1,
        llm={
            "config": {
                "provider": "openai",
                "model": "gpt-4",
                "hosted": False,
                "destination_consent": True,
                "adapter_revision": "rev1",
            }
        },
        llm_revision=3,
    )
    vacancy = Vacancy(
        id=vid,
        status="open",
        description="Software Engineer looking for Python expertise",
        description_revision=2,
    )

    executed_statements = []

    def fake_execute(statement, *args, **kwargs):
        executed_statements.append(statement)
        result = MagicMock()
        # Check table being queried
        stmt_str = str(statement)
        if "ai_settings" in stmt_str:
            result.scalar_one_or_none.return_value = setting
        elif "vacancies" in stmt_str:
            result.scalar_one_or_none.return_value = vacancy
        else:
            result.scalar_one_or_none.return_value = None
        return result

    session = MagicMock()
    session.execute.side_effect = fake_execute

    factory = MagicMock()
    factory.return_value.__enter__.return_value = session

    queue = MagicMock()
    fake_job = JobRead(
        id=uuid.uuid4(),
        kind=KIND_VACANCY_SUGGEST,
        status="queued",
        attempt=0,
        available_at=datetime.now(UTC),
    )
    queue.enqueue.return_value = fake_job

    service = SuggestionService(factory=factory, queue=queue)
    job = service.request(vid)

    assert job == fake_job
    assert len(executed_statements) == 2

    # Verify AISetting statement does NOT have with_for_update
    setting_stmt = executed_statements[0]
    assert "ai_settings" in str(setting_stmt)
    assert getattr(setting_stmt, "_for_update_arg", None) is None

    # Verify Vacancy statement DOES have with_for_update (per-vacancy concurrency protection)
    vacancy_stmt = executed_statements[1]
    assert "vacancies" in str(vacancy_stmt)
    assert getattr(vacancy_stmt, "_for_update_arg", None) is not None
