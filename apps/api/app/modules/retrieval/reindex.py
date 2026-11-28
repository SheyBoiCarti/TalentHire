"""T014 reindexing reconciliation service and status aggregation."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.models import Job
from app.jobs.schemas import JobRead
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.retrieval.index import KIND_PROFILE_INDEX, enqueue_index
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting

KIND_GENERATION_RECONCILE = "generation.reconcile"


def eligible_approved_profiles_where() -> tuple[Any, ...]:
    """Return canonical WHERE clauses for current approved profiles of active candidates."""
    return (
        ProfileVersion.status == "approved",
        Candidate.status == "active",
        Candidate.approved_profile_version_id == ProfileVersion.id,
    )


def count_eligible_approved_profiles(session: Session) -> int:
    """Count current approved profiles of active candidates eligible for indexing."""
    return (
        session.scalar(
            select(func.count(ProfileVersion.id))
            .select_from(ProfileVersion)
            .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
            .where(*eligible_approved_profiles_where())
        )
        or 0
    )


class ReindexStatusRead(BaseModel):
    """Aggregate index status across all approved active profiles for the current generation."""

    model_config = ConfigDict(extra="forbid")

    pending: int
    running: int
    ready: int
    failed: int
    total: int
    generation_id: UUID | None


class ReindexService:
    """Manages index status reporting and chunked profile index reconciliation."""

    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    def status(self) -> ReindexStatusRead:
        """Report counts (pending, running, ready, failed, total) for the active generation only."""
        with self.factory() as session:
            setting = session.get(AISetting, 1)
            if setting is None or setting.active_generation_id is None:
                return ReindexStatusRead(
                    pending=0,
                    running=0,
                    ready=0,
                    failed=0,
                    total=0,
                    generation_id=None,
                )

            gen_id = setting.active_generation_id

            job_key = func.concat(ProfileVersion.id, ":", gen_id, ":", setting.embedding_revision)
            # A terminal job with an unfinished index can occur after expired
            # leases or an earlier reconciliation. Make that work retryable in the UI.
            state = case(
                (ProfileIndex.state == "ready", "ready"),
                (
                    or_(
                        ProfileIndex.state == "failed",
                        Job.status.in_(("failed", "cancelled", "succeeded")),
                    ),
                    "failed",
                ),
                (or_(ProfileIndex.state == "running", Job.status == "running"), "running"),
                else_="pending",
            )
            counts: dict[str, int] = {
                status: count
                for status, count in session.execute(
                    select(state, func.count())
                    .select_from(ProfileVersion)
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .outerjoin(
                        ProfileIndex,
                        and_(
                            ProfileIndex.profile_version_id == ProfileVersion.id,
                            ProfileIndex.generation_id == gen_id,
                        ),
                    )
                    .outerjoin(
                        Job,
                        and_(Job.kind == KIND_PROFILE_INDEX, Job.idempotency_key == job_key),
                    )
                    .where(*eligible_approved_profiles_where())
                    .group_by(state)
                )
            }

            return ReindexStatusRead(
                pending=counts.get("pending", 0),
                running=counts.get("running", 0),
                ready=counts.get("ready", 0),
                failed=counts.get("failed", 0),
                total=sum(counts.values()),
                generation_id=gen_id,
            )

    def retry(self) -> JobRead:
        """Enqueue a reconciliation sweep that retries failed work in bounded chunks."""
        now = datetime.now(UTC)
        with self.factory() as session:
            setting = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if setting is None or setting.active_generation_id is None:
                raise AppError("not_configured", 400, "Embedding generation is not configured")

            gen_id = setting.active_generation_id

            retry_id = uuid.uuid4().hex
            reconcile_key = f"{gen_id}:{setting.embedding_revision}:retry:{retry_id}"
            job = Job(
                kind=KIND_GENERATION_RECONCILE,
                payload={
                    "generation_id": str(gen_id),
                    "after_profile_id": None,
                    "retry_id": retry_id,
                },
                candidate_id=None,
                idempotency_key=reconcile_key,
                status="queued",
                attempt=0,
                available_at=now,
                embedding_revision=setting.embedding_revision,
                created_at=now,
                updated_at=now,
            )
            session.add(job)
            session.commit()

            return JobRead(
                id=job.id,
                kind=job.kind,
                status=job.status,  # type: ignore[arg-type]
                attempt=job.attempt,
                available_at=job.available_at,
                safe_error=job.safe_error,
                result=job.result,
            )

    def reconcile_chunk(
        self,
        session: Session,
        generation_id: UUID,
        after_profile_id: UUID | None = None,
        limit: int = 50,
        *,
        retry_terminal: bool = False,
    ) -> tuple[int, UUID | None]:
        """Reconcile one batch of up to `limit` approved active profiles."""
        stmt = (
            select(ProfileVersion.id, ProfileVersion.candidate_id)
            .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
            .where(*eligible_approved_profiles_where())
            .order_by(ProfileVersion.id.asc())
            .limit(limit)
        )
        if after_profile_id is not None:
            stmt = stmt.where(ProfileVersion.id > after_profile_id)

        batch = session.execute(stmt).all()
        count = len(batch)
        if count == 0:
            return 0, None

        for p_id, _ in batch:
            idx = session.scalar(
                select(ProfileIndex).where(
                    ProfileIndex.profile_version_id == p_id,
                    ProfileIndex.generation_id == generation_id,
                )
            )
            if idx is not None and idx.state == "ready":
                continue

            # Idempotently enqueue missing or non-ready profile index
            enqueue_index(session, p_id, generation_id, retry_terminal=retry_terminal)

        last_id = batch[-1][0] if count == limit else None
        return count, last_id
