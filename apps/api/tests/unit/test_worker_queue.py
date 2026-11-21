"""Unit tests for Worker Queue, Cancellation, Reliability & Logging (Task 3)."""

import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime
from threading import Event
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import sessionmaker

from app.errors import AppError
from app.jobs.handlers.delete import handle_candidate_delete
from app.jobs.queue import Queue
from app.jobs.registry import HandlerRegistry
from app.jobs.schemas import JobRead, Lease
from app.jobs.worker import WorkerContext, run_once
from app.modules.documents.storage import DocumentStore
from app.workers.main import (
    JsonFormatter,
    calculate_backoff,
    configure_logging,
    run_worker_loop,
)


def test_queue_now_with_callable_and_none() -> None:
    """ISSUE-027: Queue._now() strictly requires Callable[[], datetime] | None."""
    reg = HandlerRegistry()
    mock_factory = MagicMock(spec=sessionmaker)

    # When clock is None: returns current UTC time
    q_none = Queue(factory=mock_factory, registry=reg, clock=None)
    now = q_none._now()
    assert isinstance(now, datetime)
    assert now.tzinfo is not None

    # When clock is a callable: invokes the callable
    fixed_time = datetime(2026, 4, 15, 10, 30, 0, tzinfo=UTC)
    q_callable = Queue(factory=mock_factory, registry=reg, clock=lambda: fixed_time)
    assert q_callable._now() == fixed_time


def test_job_read_deprecated_job_id() -> None:
    """ISSUE-046: JobRead job_id marked as deprecated while backwards compatible."""
    job_id = uuid.uuid4()
    now = datetime.now(UTC)

    # Default job_id is None if omitted
    job_read = JobRead(
        id=job_id,
        kind="test.job",
        status="queued",
        attempt=0,
        available_at=now,
    )
    assert job_read.id == job_id
    assert job_read.model_dump()["job_id"] is None

    # Populated job_id is accepted
    job_read_with_id = JobRead(
        id=job_id,
        job_id=job_id,
        kind="test.job",
        status="queued",
        attempt=0,
        available_at=now,
    )
    assert job_read_with_id.id == job_id
    assert job_read_with_id.model_dump()["job_id"] == job_id
    with pytest.warns(DeprecationWarning, match="Use id instead"):
        assert job_read_with_id.job_id == job_id

    schema = JobRead.model_json_schema()["properties"]["job_id"]
    assert schema["deprecated"] is True
    assert "Deprecated" in schema["description"]


def test_worker_cancellation_cleared_on_run_once() -> None:
    """ISSUE-020: Transient cancellation must be cleared at start of run_once."""
    reg = HandlerRegistry()
    mock_queue = MagicMock(spec=Queue)
    mock_queue.claim.return_value = None  # idle

    context = WorkerContext(factory=MagicMock(spec=sessionmaker), queue=mock_queue)
    context.cancellation.set()
    assert context.cancellation.is_set()

    # run_once should clear cancellation even if no job is claimed
    dispatched = run_once(context, reg)
    assert dispatched is False
    assert not context.cancellation.is_set()


def test_worker_cancellation_cleared_at_loop_start() -> None:
    """ISSUE-020: Worker cancellation flag cleared when starting loop."""
    reg = HandlerRegistry()
    mock_queue = MagicMock(spec=Queue)
    context = WorkerContext(factory=MagicMock(spec=sessionmaker), queue=mock_queue)
    context.cancellation.set()
    assert context.cancellation.is_set()

    stopped = Event()
    stopped.set()  # Stop immediately so loop terminates without iteration

    run_worker_loop(context, reg, stopped)
    assert not context.cancellation.is_set()


def test_worker_backoff_calculation() -> None:
    """ISSUE-006: Exponential backoff calculation capping at 30s."""
    assert calculate_backoff(0) == 1.0
    assert calculate_backoff(1) == 1.0
    assert calculate_backoff(2) == 2.0
    assert calculate_backoff(3) == 4.0
    assert calculate_backoff(4) == 8.0
    assert calculate_backoff(5) == 16.0
    assert calculate_backoff(6) == 30.0
    assert calculate_backoff(7) == 30.0
    assert calculate_backoff(10) == 30.0


def test_worker_backoff_escalation_and_exit_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISSUE-006: Worker escalates backoff on consecutive failures and exits at threshold."""
    mock_queue = MagicMock(spec=Queue)
    context = WorkerContext(factory=MagicMock(spec=sessionmaker), queue=mock_queue)
    reg = HandlerRegistry()
    stopped = Event()

    wait_calls: list[float] = []

    def mock_wait(timeout: float | None = None) -> bool:
        if timeout is not None:
            wait_calls.append(timeout)
        return False

    monkeypatch.setattr(stopped, "wait", mock_wait)

    call_count = 0

    def failing_run_once(ctx: WorkerContext, registry: HandlerRegistry | None = None) -> bool:
        nonlocal call_count
        call_count += 1
        raise RuntimeError(f"Database error {call_count}")

    monkeypatch.setattr("app.workers.main.run_once", failing_run_once)

    # Threshold of 5 consecutive failures triggers sys.exit(1)
    with pytest.raises(SystemExit) as exc_info:
        run_worker_loop(context, reg, stopped, max_consecutive_failures=5)

    assert exc_info.value.code == 1
    assert call_count == 5
    # First 4 failures back off: 1.0, 2.0, 4.0, 8.0. 5th failure exits.
    assert wait_calls == [1.0, 2.0, 4.0, 8.0]


def test_worker_failure_counter_reset_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISSUE-006: Consecutive failure counter resets to zero on successful run_once loop."""
    mock_queue = MagicMock(spec=Queue)
    context = WorkerContext(factory=MagicMock(spec=sessionmaker), queue=mock_queue)
    reg = HandlerRegistry()
    stopped = Event()

    wait_calls: list[float] = []

    def mock_wait(timeout: float | None = None) -> bool:
        if timeout is not None:
            wait_calls.append(timeout)
        return False

    monkeypatch.setattr(stopped, "wait", mock_wait)

    sequence: list[object] = [
        RuntimeError("failure 1"),
        RuntimeError("failure 2"),
        True,  # success: run_once returns True and resets counter
        RuntimeError("failure after reset"),
    ]

    def stepping_run_once(ctx: WorkerContext, registry: HandlerRegistry | None = None) -> bool:
        if sequence:
            item = sequence.pop(0)
            if isinstance(item, Exception):
                raise item
            return bool(item)
        stopped.set()
        return False

    monkeypatch.setattr("app.workers.main.run_once", stepping_run_once)

    run_worker_loop(context, reg, stopped, max_consecutive_failures=10)

    # Sequence of backoffs:
    # 1st failure: 1.0s
    # 2nd failure: 2.0s
    # Success: resets consecutive_failures to 0
    # Next failure: 1.0s (not 4.0s!)
    assert wait_calls == [1.0, 2.0, 1.0]


def test_json_formatter_standard_and_exception() -> None:
    """ISSUE-044: JsonFormatter produces valid JSON with timestamp, level, name, message, exc_info."""
    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="test.worker",
        level=logging.INFO,
        pathname="worker.py",
        lineno=42,
        msg="Processed job %s",
        args=("abc-123",),
        exc_info=None,
    )

    output = formatter.format(record)
    parsed = json.loads(output)
    assert parsed["name"] == "test.worker"
    assert parsed["level"] == "INFO"
    assert parsed["message"] == "Processed job abc-123"
    assert "timestamp" in parsed
    assert parsed["timestamp"].endswith("+00:00") or parsed["timestamp"].endswith("Z")
    assert "exc_info" not in parsed

    # Test with exception info
    try:
        raise ValueError("simulated worker failure")
    except ValueError:
        exc_record = logging.LogRecord(
            name="test.worker",
            level=logging.ERROR,
            pathname="worker.py",
            lineno=50,
            msg="Task failed",
            args=(),
            exc_info=sys.exc_info(),
        )

    exc_output = formatter.format(exc_record)
    exc_parsed = json.loads(exc_output)
    assert exc_parsed["level"] == "ERROR"
    assert "exc_info" in exc_parsed
    assert "ValueError: simulated worker failure" in exc_parsed["exc_info"]


def test_configure_logging_environments() -> None:
    """ISSUE-044: configure_logging selects JsonFormatter for non-local environments."""
    # Test production environment
    configure_logging("production")
    root_handlers = logging.getLogger().handlers
    assert any(isinstance(h.formatter, JsonFormatter) for h in root_handlers)

    # Test local environment
    configure_logging("local")
    root_handlers = logging.getLogger().handlers
    assert not any(isinstance(h.formatter, JsonFormatter) for h in root_handlers)


def test_candidate_delete_timeout_safety(monkeypatch: pytest.MonkeyPatch) -> None:
    """ISSUE-034: Candidate deletion handler raises 409 active_jobs_remaining without unlinking files on timeout."""
    candidate_id = uuid.uuid4()
    job_id = uuid.uuid4()
    other_job_id = uuid.uuid4()
    file_key = uuid.uuid4()

    lease = Lease(
        job_id=job_id,
        token=uuid.uuid4(),
        kind="candidate.delete",
        payload={"candidate_id": str(candidate_id)},
        attempt=1,
        lease_until=datetime.now(UTC),
    )

    mock_store = MagicMock(spec=DocumentStore)
    mock_store.unlink = MagicMock()

    mock_candidate = MagicMock()
    mock_candidate.status = "deleting"

    mock_session = MagicMock()
    mock_session.get.return_value = mock_candidate

    # Return file_key for Step 1 (owned keys), and other_job_id for Step 2 (running jobs)
    step1_done = False

    def mock_scalars(query: object) -> MagicMock:
        nonlocal step1_done
        res = MagicMock()
        if not step1_done:
            step1_done = True
            res.all.return_value = [file_key]
        else:
            # Active jobs still running
            res.all.return_value = [other_job_id]
        return res

    mock_session.scalars = mock_scalars

    mock_factory = MagicMock()
    mock_factory.return_value.__enter__.return_value = mock_session

    mock_queue = MagicMock()
    ctx = MagicMock()
    ctx.factory = mock_factory
    ctx.document_store = mock_store
    ctx.queue = mock_queue

    # Fast forward time.sleep so test runs instantaneously
    monkeypatch.setattr(time, "sleep", lambda _: None)

    # Passing timeout=0.0 triggers deadline expiration immediately while still verifying active jobs
    with pytest.raises(AppError) as exc_info:
        handle_candidate_delete(lease, ctx, timeout=0.0)

    assert exc_info.value.code == "active_jobs_remaining"
    assert exc_info.value.status == 409

    # CRITICAL: Files must NOT have been unlinked!
    mock_store.unlink.assert_not_called()


def test_worker_context_type_safety() -> None:
    """ISSUE-039: WorkerContext fields have explicit types and default to None."""
    mock_factory = MagicMock(spec=sessionmaker)
    mock_queue = MagicMock(spec=Queue)

    ctx = WorkerContext(factory=mock_factory, queue=mock_queue)
    assert ctx.settings_service is None
    assert ctx.provider_factory is None
    assert ctx.document_store is None
    assert isinstance(ctx.cancellation, Event)
    assert ctx.active_lease is None
