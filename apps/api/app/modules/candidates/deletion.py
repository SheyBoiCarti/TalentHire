from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.schemas import JobRead
from app.modules.applications.invalidation import invalidate_applications
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate

KIND_CANDIDATE_DELETE = "candidate.delete"


class DeletionService:
    def __init__(self, factory: sessionmaker[Session], queue: Queue) -> None:
        self.factory = factory
        self.queue = queue

    def request(self, candidate_id: UUID) -> JobRead:
        with self.factory.begin() as session:
            candidate = session.scalar(
                select(Candidate).where(Candidate.id == candidate_id).with_for_update()
            )
            if candidate is None:
                raise AppError("not_found", 404, "Candidate not found")
            session.scalars(
                select(Application)
                .where(Application.candidate_id == candidate_id)
                .order_by(Application.id)
                .with_for_update()
            ).all()
            if candidate.status != "deleting":
                candidate.status = "deleting"
                candidate.revision += 1
                invalidate_applications(session, candidate_id=candidate_id)
                jobs_to_cancel = session.scalars(
                    select(Job)
                    .where(
                        Job.candidate_id == candidate_id,
                        Job.kind != KIND_CANDIDATE_DELETE,
                        Job.status.in_(["queued", "running"]),
                    )
                    .order_by(Job.id)
                    .with_for_update()
                ).all()
                for j in jobs_to_cancel:
                    j.status = "cancelled"
                    j.lease_token = None
                    j.lease_until = None
                    j.safe_error = "candidate_deleting"
            cleanup_job = self.queue.enqueue(
                session,
                kind=KIND_CANDIDATE_DELETE,
                payload={"candidate_id": str(candidate_id)},
                key=str(candidate_id),
                retry_failed=True,
                candidate_id=candidate_id,
            )
            job_id = cleanup_job.id
        return self.queue.read(job_id)
