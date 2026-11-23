"""T008 durable queue with token-fenced publication."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.jobs.models import Job
from app.jobs.registry import DEFINED_KINDS, HandlerRegistry
from app.jobs.schemas import JobRead, Lease
from app.locks import QUEUE_MAINTENANCE_LOCK_ID

OBSOLETE_ERROR_CODES = frozenset({
    "stale_revision",
    "obsolete_input",
    "candidate_deleting",
    "not_found",
    "vacancy_closed",
    "criteria_stale",
    "obsolete",
})


class Queue:
    def __init__(
        self,
        factory: sessionmaker[Session],
        registry: HandlerRegistry,
        clock: Callable[[], datetime] | None = None,
        defined_kinds: set[str] | None = None,
    ) -> None:
        self.factory = factory
        self.registry = registry
        self.clock = clock
        self._defined_kinds = defined_kinds

    def _now(self) -> datetime:
        if self.clock is not None:
            return self.clock()
        return datetime.now(UTC)

    @property
    def allowed_kinds(self) -> set[str]:
        defined = self._defined_kinds if self._defined_kinds is not None else DEFINED_KINDS
        return set(defined) | set(self.registry.kinds())

    def _to_read(self, job: Job) -> JobRead:
        return JobRead(
            id=job.id,
            job_id=job.id,
            kind=job.kind,
            status=job.status,  # type: ignore[arg-type]
            attempt=job.attempt,
            available_at=job.available_at,
            safe_error=job.safe_error,
            result=job.result,
        )

    def enqueue(
        self,
        session: Session,
        *,
        kind: str,
        payload: dict[str, Any],
        key: str,
        candidate_id: uuid.UUID | None = None,
        llm_revision: int | None = None,
        embedding_revision: int | None = None,
        desired_input_revision: int | None = None,
        retry_terminal: bool = False,
        retry_failed: bool = False,
    ) -> JobRead:
        if kind not in self.allowed_kinds:
            raise AppError("unknown_job_kind", 400, f"Unknown job kind: {kind}")

        session.execute(text(f"SELECT pg_advisory_xact_lock({QUEUE_MAINTENANCE_LOCK_ID})"))

        existing = session.execute(
            select(Job).where(Job.kind == kind, Job.idempotency_key == key)
        ).scalar_one_or_none()
        if existing is not None:
            can_retry = (retry_terminal and existing.status in {"failed", "cancelled", "succeeded"}) or (
                retry_failed and existing.status == "failed"
            )
            if not can_retry:
                return self._to_read(existing)

        count = session.execute(
            select(func.count(Job.id)).where(Job.status.in_(["queued", "running"]))
        ).scalar_one()
        if count >= 1000:
            raise AppError("queue_full", 429, "Job queue is full")

        if existing is not None:
            return self._reset_for_retry(session, existing)

        now = self._now()
        job = Job(
            kind=kind,
            payload=payload,
            candidate_id=candidate_id,
            idempotency_key=key,
            status="queued",
            attempt=0,
            available_at=now,
            llm_revision=llm_revision,
            embedding_revision=embedding_revision,
            desired_input_revision=desired_input_revision,
            created_at=now,
            updated_at=now,
        )
        session.add(job)
        session.flush()
        return self._to_read(job)

    def claim(
        self,
        now: datetime | None = None,
        kinds: tuple[str, ...] | list[str] | set[str] | None = None,
    ) -> Lease | None:
        if now is None:
            now = self._now()
        if kinds is None:
            kinds = self.registry.kinds()
        kinds_list = list(kinds)
        if not kinds_list:
            return None

        token = uuid.uuid4()
        lease_until = now + timedelta(seconds=120)

        claim_sql = text("""
            WITH next_job AS (
              SELECT id FROM jobs
              WHERE status = 'queued' AND available_at <= :now AND kind = ANY(:kinds)
              ORDER BY available_at, id FOR UPDATE SKIP LOCKED LIMIT 1
            )
            UPDATE jobs j
            SET status = 'running',
                attempt = j.attempt + 1,
                lease_token = :token,
                lease_until = :lease_until,
                updated_at = clock_timestamp()
            FROM next_job
            WHERE j.id = next_job.id
            RETURNING j.id, j.kind, j.payload, j.attempt, j.lease_until, j.llm_revision,
                      j.embedding_revision, j.desired_input_revision, j.candidate_id
        """)

        with self.factory.begin() as session:
            row = session.execute(
                claim_sql,
                {
                    "now": now,
                    "kinds": kinds_list,
                    "token": token,
                    "lease_until": lease_until,
                },
            ).mappings().one_or_none()
            if row is None:
                return None
            return Lease(
                job_id=row["id"],
                token=token,
                kind=row["kind"],
                payload=row["payload"],
                attempt=row["attempt"],
                lease_until=row["lease_until"],
                llm_revision=row["llm_revision"],
                embedding_revision=row["embedding_revision"],
                desired_input_revision=row["desired_input_revision"],
                candidate_id=row["candidate_id"],
            )

    def heartbeat(self, lease: Lease, now: datetime | None = None) -> bool:
        if now is None:
            now = self._now()
        new_lease_until = now + timedelta(seconds=120)
        sql = text("""
            UPDATE jobs
            SET lease_until = :new_lease_until,
                updated_at = clock_timestamp()
            WHERE id = :id
              AND status = 'running'
              AND lease_token = :token
              AND lease_until > :now
            RETURNING id
        """)
        with self.factory.begin() as session:
            result = session.execute(
                sql,
                {
                    "id": lease.job_id,
                    "new_lease_until": new_lease_until,
                    "token": lease.token,
                    "now": now,
                },
            ).scalar_one_or_none()
            return result is not None

    def reclaim(self, now: datetime | None = None) -> int:
        if now is None:
            now = self._now()
        select_sql = text("""
            SELECT id, attempt
            FROM jobs
            WHERE status = 'running' AND lease_until <= :now
            ORDER BY available_at, id
            FOR UPDATE SKIP LOCKED
        """)
        reclaimed_count = 0
        with self.factory.begin() as session:
            rows = session.execute(select_sql, {"now": now}).mappings().all()
            for row in rows:
                job_id = row["id"]
                attempt = row["attempt"]
                if attempt < 3:
                    backoff_seconds = min(60, 2**attempt)
                    avail = now + timedelta(seconds=backoff_seconds)
                    update_sql = text("""
                        UPDATE jobs
                        SET status = 'queued',
                            available_at = :avail,
                            lease_token = NULL,
                            lease_until = NULL,
                            updated_at = clock_timestamp()
                        WHERE id = :id
                    """)
                    session.execute(update_sql, {"id": job_id, "avail": avail})
                else:
                    update_sql = text("""
                        UPDATE jobs
                        SET status = 'failed',
                            safe_error = 'lease_expired',
                            lease_token = NULL,
                            lease_until = NULL,
                            updated_at = clock_timestamp()
                        WHERE id = :id
                    """)
                    session.execute(update_sql, {"id": job_id})
                reclaimed_count += 1
        return reclaimed_count

    def publish(
        self,
        session: Session,
        lease: Lease,
        guard: Callable[[Session], None],
        write: Callable[[Session], dict[str, Any] | None],
        now: datetime | None = None,
    ) -> bool:
        if now is None:
            now = self._now()

        job = session.execute(
            select(Job).where(Job.id == lease.job_id).with_for_update()
        ).scalar_one_or_none()
        if job is None:
            return False

        if (
            job.status != "running"
            or job.lease_token != lease.token
            or job.lease_until is None
            or job.lease_until <= now
        ):
            return False

        try:
            guard(session)
        except AppError as exc:
            if exc.code in OBSOLETE_ERROR_CODES:
                job.status = "cancelled"
                job.safe_error = exc.code
                job.lease_token = None
                job.lease_until = None
                job.updated_at = now
                session.flush()
                return False
            raise

        result = write(session)
        job.status = "succeeded"
        job.result = result
        job.lease_token = None
        job.lease_until = None
        job.updated_at = now
        session.flush()
        return True

    def fail(self, lease: Lease, error: Any, now: datetime | None = None) -> None:
        if now is None:
            now = self._now()

        if isinstance(error, ProviderError):
            safe_code = error.code
            retryable = error.retryable
        elif isinstance(error, AppError):
            safe_code = error.code
            retryable = getattr(error, "retryable", False)
        elif isinstance(error, str):
            safe_code = error
            retryable = False
        else:
            safe_code = getattr(error, "code", "internal_error")
            retryable = bool(getattr(error, "retryable", False))

        with self.factory.begin() as session:
            job = session.execute(
                select(Job).where(Job.id == lease.job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None:
                return
            if job.status != "running" or job.lease_token != lease.token:
                return

            if retryable and job.attempt < 3:
                backoff_seconds = min(60, 2**job.attempt)
                job.status = "queued"
                job.available_at = now + timedelta(seconds=backoff_seconds)
                job.lease_token = None
                job.lease_until = None
                job.safe_error = safe_code
                job.updated_at = now
            else:
                obsolete = isinstance(error, AppError) and safe_code in OBSOLETE_ERROR_CODES
                job.status = "cancelled" if obsolete else "failed"
                job.lease_token = None
                job.lease_until = None
                job.safe_error = safe_code
                job.updated_at = now
            session.flush()

    def retry(self, job_id: uuid.UUID) -> JobRead:
        with self.factory.begin() as session:
            session.execute(text(f"SELECT pg_advisory_xact_lock({QUEUE_MAINTENANCE_LOCK_ID})"))
            count = session.execute(
                select(func.count(Job.id)).where(Job.status.in_(["queued", "running"]))
            ).scalar_one()
            if count >= 1000:
                raise AppError("queue_full", 429, "Job queue is full")

            job = session.execute(
                select(Job).where(Job.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if job is None:
                raise AppError("not_found", 404, "Job not found")
            if job.status != "failed":
                raise AppError(
                    "job_not_failed",
                    409,
                    f"Only failed jobs can be retried, current status is {job.status}",
                )

            return self._reset_for_retry(session, job)

    def _reset_for_retry(self, session: Session, job: Job) -> JobRead:
        now = self._now()
        job.status = "queued"
        job.attempt = 0
        job.available_at = now
        job.safe_error = None
        job.result = None
        job.lease_token = None
        job.lease_until = None
        job.updated_at = now
        session.flush()
        return self._to_read(job)

    def read(self, job_id: uuid.UUID) -> JobRead:
        with self.factory() as session:
            job = session.execute(select(Job).where(Job.id == job_id)).scalar_one_or_none()
            if job is None:
                raise AppError("not_found", 404, "Job not found")
            return self._to_read(job)
