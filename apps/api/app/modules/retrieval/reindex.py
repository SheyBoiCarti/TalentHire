"""T014 reindexing reconciliation service and status aggregation."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.models import Job
from app.jobs.schemas import JobRead
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.retrieval.index import enqueue_index
from app.modules.retrieval.models import ProfileIndex
from app.modules.settings.models import AISetting

KIND_GENERATION_RECONCILE = "generation.reconcile"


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

            total_approved = (
                session.scalar(
                    select(func.count(ProfileVersion.id))
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .where(
                        ProfileVersion.status == "approved",
                        Candidate.status == "active",
                        Candidate.approved_profile_version_id == ProfileVersion.id,
                    )
                )
                or 0
            )

            ready_count = (
                session.scalar(
                    select(func.count())
                    .select_from(ProfileIndex)
                    .join(ProfileVersion, ProfileVersion.id == ProfileIndex.profile_version_id)
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .where(
                        ProfileIndex.generation_id == gen_id,
                        ProfileIndex.state == "ready",
                        ProfileVersion.status == "approved",
                        Candidate.status == "active",
                        Candidate.approved_profile_version_id == ProfileVersion.id,
                    )
                )
                or 0
            )

            running_count = (
                session.scalar(
                    select(func.count())
                    .select_from(ProfileIndex)
                    .join(ProfileVersion, ProfileVersion.id == ProfileIndex.profile_version_id)
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .where(
                        ProfileIndex.generation_id == gen_id,
                        ProfileIndex.state == "running",
                        ProfileVersion.status == "approved",
                        Candidate.status == "active",
                        Candidate.approved_profile_version_id == ProfileVersion.id,
                    )
                )
                or 0
            )

            failed_count = (
                session.scalar(
                    select(func.count())
                    .select_from(ProfileIndex)
                    .join(ProfileVersion, ProfileVersion.id == ProfileIndex.profile_version_id)
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .where(
                        ProfileIndex.generation_id == gen_id,
                        ProfileIndex.state == "failed",
                        ProfileVersion.status == "approved",
                        Candidate.status == "active",
                        Candidate.approved_profile_version_id == ProfileVersion.id,
                    )
                )
                or 0
            )

            explicit_pending = (
                session.scalar(
                    select(func.count())
                    .select_from(ProfileIndex)
                    .join(ProfileVersion, ProfileVersion.id == ProfileIndex.profile_version_id)
                    .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
                    .where(
                        ProfileIndex.generation_id == gen_id,
                        ProfileIndex.state == "pending",
                        ProfileVersion.status == "approved",
                        Candidate.status == "active",
                        Candidate.approved_profile_version_id == ProfileVersion.id,
                    )
                )
                or 0
            )
            unindexed = max(0, total_approved - (ready_count + running_count + failed_count))
            pending_count = max(explicit_pending, unindexed)

            return ReindexStatusRead(
                pending=pending_count,
                running=running_count,
                ready=ready_count,
                failed=failed_count,
                total=total_approved,
                generation_id=gen_id,
            )

    def retry(self) -> JobRead:
        """Reset failed indexes and enqueue a reconciliation job for the active generation."""
        now = datetime.now(UTC)
        with self.factory() as session:
            setting = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if setting is None or setting.active_generation_id is None:
                raise AppError("not_configured", 400, "Embedding generation is not configured")

            gen_id = setting.active_generation_id

            failed_indexes = session.scalars(
                select(ProfileIndex).where(
                    ProfileIndex.generation_id == gen_id,
                    ProfileIndex.state == "failed",
                )
            ).all()
            for idx in failed_indexes:
                idx.state = "pending"
                idx.updated_at = now

            reconcile_key = f"{gen_id}:{setting.embedding_revision}:retry_{uuid.uuid4().hex[:8]}"
            job = Job(
                kind=KIND_GENERATION_RECONCILE,
                payload={"generation_id": str(gen_id), "after_profile_id": None},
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
    ) -> tuple[int, UUID | None]:
        """Reconcile one batch of up to `limit` approved active profiles."""
        stmt = (
            select(ProfileVersion.id, ProfileVersion.candidate_id)
            .join(Candidate, Candidate.id == ProfileVersion.candidate_id)
            .where(
                ProfileVersion.status == "approved",
                Candidate.status == "active",
                Candidate.approved_profile_version_id == ProfileVersion.id,
            )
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
            enqueue_index(session, p_id, generation_id)

        last_id = batch[-1][0] if count == limit else None
        return count, last_id
