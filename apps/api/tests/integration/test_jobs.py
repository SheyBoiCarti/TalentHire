"""T008 durable queue with token-fenced publication tests."""

import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import HandlerRegistry
from app.jobs.worker import WorkerContext, run_once


@dataclass
class QueueCase:
    queue: Queue
    factory: sessionmaker[Session]
    job_id: uuid.UUID
    _clock_holder: dict[str, datetime]

    @property
    def now(self) -> datetime:
        return self._clock_holder["now"]

    @now.setter
    def now(self, val: datetime) -> None:
        self._clock_holder["now"] = val


@pytest.fixture
def queue_case(db_factory):
    now = datetime.now(UTC)
    clock_holder = {"now": now}

    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)

    q = Queue(
        factory=db_factory,
        registry=reg,
        clock=lambda: clock_holder["now"],
        defined_kinds={"test.echo"},
    )

    with db_factory.begin() as session:
        read = q.enqueue(
            session,
            kind="test.echo",
            payload={"msg": "hello"},
            key=f"echo-{uuid.uuid4().hex}",
        )
        job_id = read.id

    return QueueCase(
        queue=q,
        factory=db_factory,
        job_id=job_id,
        _clock_holder=clock_holder,
    )


def test_expired_owner_cannot_publish(queue_case):
    from datetime import timedelta

    c = queue_case
    first = c.queue.claim(c.now)
    c.queue.reclaim(c.now + timedelta(seconds=121))
    second = c.queue.claim(c.now + timedelta(seconds=124))
    assert second.token != first.token
    writes = []
    with c.factory.begin() as session:
        ok = c.queue.publish(
            session, first, guard=lambda s: None, write=lambda s: writes.append("bad") or {}
        )
    assert ok is False
    assert writes == []


def test_concurrent_claim_exactly_one_wins(db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    q1 = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})
    q2 = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})

    with db_factory.begin() as session:
        q1.enqueue(
            session,
            kind="test.echo",
            payload={"task": 1},
            key="concurrent-key-1",
        )

    barrier = threading.Barrier(2)
    results = [None, None]

    def worker_claim(index, q):
        barrier.wait()
        results[index] = q.claim()

    t1 = threading.Thread(target=worker_claim, args=(0, q1))
    t2 = threading.Thread(target=worker_claim, args=(1, q2))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    winner = [r for r in results if r is not None]
    loser = [r for r in results if r is None]
    assert len(winner) == 1
    assert len(loser) == 1
    assert winner[0].kind == "test.echo"


def test_rollback_enqueue_leaves_no_job(db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})

    job_id = None
    with db_factory() as session:
        session.begin()
        read = q.enqueue(
            session,
            kind="test.echo",
            payload={"abort": True},
            key="rollback-key",
        )
        job_id = read.id
        session.rollback()

    with db_factory() as session:
        found = session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
        assert found is None


def test_idempotent_enqueue_returns_existing(db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})

    with db_factory.begin() as session:
        first = q.enqueue(
            session,
            kind="test.echo",
            payload={"foo": 1},
            key="idempotent-key",
        )

    with db_factory.begin() as session:
        second = q.enqueue(
            session,
            kind="test.echo",
            payload={"foo": 2},
            key="idempotent-key",
        )

    assert first.id == second.id
    assert first.kind == second.kind

    with db_factory() as session:
        count = session.execute(
            select(text("count(*)")).select_from(Job).where(Job.idempotency_key == "idempotent-key")
        ).scalar()
        assert count == 1


def test_heartbeat_conditions(queue_case):
    c = queue_case
    lease = c.queue.claim(c.now)
    assert lease is not None

    # Normal heartbeat extends lease
    ok = c.queue.heartbeat(lease, c.now + timedelta(seconds=10))
    assert ok is True

    # Heartbeat with wrong token fails
    fake_lease = type(lease)(
        job_id=lease.job_id,
        token=uuid.uuid4(),
        kind=lease.kind,
        payload=lease.payload,
        attempt=lease.attempt,
        lease_until=lease.lease_until,
    )
    assert c.queue.heartbeat(fake_lease, c.now + timedelta(seconds=15)) is False

    # Heartbeat after lease expired fails
    expired_time = c.now + timedelta(seconds=200)
    assert c.queue.heartbeat(lease, expired_time) is False


def test_third_expiry_terminal_failed(queue_case):
    c = queue_case
    # Claim 1 (attempt = 1)
    l1 = c.queue.claim(c.now)
    assert l1 is not None and l1.attempt == 1

    # Expire 1 -> reclaim (attempt 1 < 3 -> status='queued', attempt remains 1)
    reclaimed = c.queue.reclaim(c.now + timedelta(seconds=121))
    assert reclaimed == 1
    job = c.queue.read(c.job_id)
    assert job.status == "queued"
    assert job.attempt == 1

    # Claim 2 (attempt = 2)
    l2 = c.queue.claim(c.now + timedelta(seconds=125))
    assert l2 is not None and l2.attempt == 2

    # Expire 2 -> reclaim (attempt 2 < 3 -> status='queued', attempt remains 2)
    reclaimed = c.queue.reclaim(c.now + timedelta(seconds=250))
    assert reclaimed == 1
    job = c.queue.read(c.job_id)
    assert job.status == "queued"
    assert job.attempt == 2

    # Claim 3 (attempt = 3)
    l3 = c.queue.claim(c.now + timedelta(seconds=260))
    assert l3 is not None and l3.attempt == 3

    # Expire 3 -> reclaim (attempt 3 is not < 3 -> status='failed')
    reclaimed = c.queue.reclaim(c.now + timedelta(seconds=390))
    assert reclaimed == 1
    job = c.queue.read(c.job_id)
    assert job.status == "failed"
    assert job.safe_error == "lease_expired"


def test_immediate_permanent_error_vs_transient_backoff(db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    now = datetime.now(UTC)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"}, clock=lambda: now)

    # 1. Permanent error
    with db_factory.begin() as session:
        r1 = q.enqueue(session, kind="test.echo", payload={}, key="perm-key")
    lease1 = q.claim(now)
    assert lease1 is not None
    q.fail(lease1, ProviderError("invalid_key", retryable=False), now=now)
    job1 = q.read(r1.id)
    assert job1.status == "failed"
    assert job1.safe_error == "invalid_key"

    # 2. Transient error
    with db_factory.begin() as session:
        r2 = q.enqueue(session, kind="test.echo", payload={}, key="trans-key")
    lease2 = q.claim(now)
    assert lease2 is not None
    q.fail(lease2, ProviderError("rate_limited", retryable=True), now=now)
    job2 = q.read(r2.id)
    assert job2.status == "queued"
    assert job2.safe_error == "rate_limited"
    assert job2.available_at > now


def test_unknown_kind_enqueue_rejected(db_factory):
    reg = HandlerRegistry()
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"known.kind"})

    with pytest.raises(AppError) as exc_info, db_factory.begin() as session:
        q.enqueue(session, kind="unknown.kind", payload={}, key="bad-kind")
    assert exc_info.value.code == "unknown_job_kind"
    assert exc_info.value.status == 400


def test_unregistered_defined_kind_not_claimed(db_factory):
    reg = HandlerRegistry()  # Empty registry
    now = datetime.now(UTC)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"unregistered.kind"})

    with db_factory.begin() as session:
        read = q.enqueue(session, kind="unregistered.kind", payload={}, key="unreg-key")

    assert read.status == "queued"
    # Claim uses registry kinds by default (which is empty)
    lease = q.claim(now)
    assert lease is None

    # Even if claim is called with registry kinds explicitly
    assert q.claim(now, kinds=reg.kinds()) is None


def test_worker_run_once_invokes_registered_handler(db_factory):
    reg = HandlerRegistry()
    called = []

    def handle_echo(lease, ctx):
        called.append(lease.payload)
        with ctx.factory.begin() as session:
            ok = ctx.queue.publish(
                session, lease, guard=lambda s: None, write=lambda s: {"status": "all_done"}
            )
            assert ok is True

    reg.register("test.echo", handle_echo)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})

    with db_factory.begin() as session:
        read = q.enqueue(session, kind="test.echo", payload={"val": 42}, key="worker-key")

    ctx = WorkerContext(factory=db_factory, queue=q)
    attempted = run_once(ctx, reg)
    assert attempted is True
    assert len(called) == 1
    assert called[0] == {"val": 42}

    job = q.read(read.id)
    assert job.status == "succeeded"
    assert job.result == {"status": "all_done"}


def test_safe_error_no_secret_leakage(db_factory):
    reg = HandlerRegistry()
    secret = "sk-ant-secret-credential-value-999"

    def leaking_handler(lease, ctx):
        raise AppError("bad_auth", 401, f"Failed authentication with {secret}")

    reg.register("test.leak", leaking_handler)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.leak"})

    with db_factory.begin() as session:
        read = q.enqueue(session, kind="test.leak", payload={"test": True}, key="leak-key")

    ctx = WorkerContext(factory=db_factory, queue=q)
    run_once(ctx, reg)

    job = q.read(read.id)
    assert job.status == "failed"
    assert job.safe_error == "bad_auth"
    assert secret not in (job.safe_error or "")


def test_publish_obsolete_guard_cancels_job(queue_case):
    c = queue_case
    lease = c.queue.claim(c.now)
    assert lease is not None

    def guard_stale(session):
        raise AppError("stale_revision", 409, "Obsolete configuration")

    writes = []
    with c.factory.begin() as session:
        ok = c.queue.publish(
            session, lease, guard=guard_stale, write=lambda s: writes.append("bad") or {}
        )
    assert ok is False
    assert writes == []

    job = c.queue.read(c.job_id)
    assert job.status == "cancelled"
    assert job.safe_error == "stale_revision"


def test_publish_write_exception_rolls_back(queue_case):
    c = queue_case
    lease = c.queue.claim(c.now)
    assert lease is not None

    def failing_write(session):
        raise RuntimeError("database write error")

    with pytest.raises(RuntimeError), c.factory.begin() as session:
        c.queue.publish(
            session, lease, guard=lambda s: None, write=failing_write
        )

    job = c.queue.read(c.job_id)
    # The transaction rolled back, job remains running with lease intact
    assert job.status == "running"


def test_queue_full_budget(db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"})

    # Bulk insert 1000 queued jobs
    now = datetime.now(UTC)
    with db_factory.begin() as session:
        for i in range(1000):
            session.add(
                Job(
                    kind="test.echo",
                    payload={},
                    idempotency_key=f"bulk-{i}",
                    status="queued",
                    available_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )

    # 1001st enqueue fails
    with pytest.raises(AppError) as exc_info, db_factory.begin() as session:
        q.enqueue(session, kind="test.echo", payload={}, key="over-limit")
    assert exc_info.value.code == "queue_full"
    assert exc_info.value.status == 429


def test_job_http_api_endpoints(client, db_factory):
    reg = HandlerRegistry()
    reg.register("test.echo", lambda lease, ctx: None)
    now = datetime.now(UTC)
    q = Queue(factory=db_factory, registry=reg, defined_kinds={"test.echo"}, clock=lambda: now)

    # 1. Enqueue a job directly
    with db_factory.begin() as session:
        read = q.enqueue(
            session,
            kind="test.echo",
            payload={"super_secret": "my-secret-key"},
            key="api-job-key",
        )

    # 2. GET /jobs/{id}
    res = client.get(f"/api/v1/jobs/{read.id}")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["id"] == str(read.id)
    assert data["kind"] == "test.echo"
    assert data["status"] == "queued"
    assert data["attempt"] == 0
    # Payload is redacted
    assert "super_secret" not in str(data)
    assert "payload" not in data

    # 3. Retry queued job -> 409
    retry_res = client.post(f"/api/v1/jobs/{read.id}/retry")
    assert retry_res.status_code == 409
    assert retry_res.json()["error"]["code"] == "job_not_failed"

    # 4. Fail the job
    lease = q.claim(now)
    assert lease is not None
    q.fail(lease, ProviderError("invalid_key", retryable=False), now=now)
    assert q.read(read.id).status == "failed"

    # 5. Retry failed job -> 202
    retry_res = client.post(f"/api/v1/jobs/{read.id}/retry")
    assert retry_res.status_code == 202, retry_res.text
    retried_data = retry_res.json()
    assert retried_data["status"] == "queued"
    assert retried_data["attempt"] == 0
    assert retried_data["safe_error"] is None

    # 6. GET nonexistent job -> 404
    missing_res = client.get(f"/api/v1/jobs/{uuid.uuid4()}")
    assert missing_res.status_code == 404
    assert missing_res.json()["error"]["code"] == "not_found"
