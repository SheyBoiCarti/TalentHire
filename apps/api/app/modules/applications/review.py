"""T019 ReviewService: append-only review actions and notes."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.time import utcnow
from app.errors import AppError
from app.modules.applications.models import Application, ReviewAction
from app.modules.applications.schemas import ReviewRead
from app.modules.candidates.service import require_active

APP_NOT_FOUND = AppError("not_found", 404, "Application not found")
MAX_NOTE_LENGTH = 10000
MAX_REASON_LENGTH = 2000


class ReviewService:
    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory

    def append(
        self,
        application_id: UUID,
        shortlisted: bool | None = None,
        note: str = "",
        reason: str = "",
    ) -> ReviewRead:
        """Append a manual review action or note.

        Locks candidate -> application in contract order.
        Empty reason rejected when shortlist status changes.
        """
        note_str = note or ""
        reason_str = reason or ""

        if len(note_str) > MAX_NOTE_LENGTH:
            raise AppError("validation_error", 422, f"Note exceeds maximum length of {MAX_NOTE_LENGTH}")
        if len(reason_str) > MAX_REASON_LENGTH:
            raise AppError("validation_error", 422, f"Reason exceeds maximum length of {MAX_REASON_LENGTH}")

        with self.factory() as session:
            # 1. Discover candidate_id for contract-ordered lock
            app_meta = session.execute(
                select(Application.id, Application.candidate_id).where(
                    Application.id == application_id, Application.removed_at.is_(None)
                )
            ).first()
            if app_meta is None:
                raise APP_NOT_FOUND
            _, cand_id = app_meta[0], app_meta[1]

            # 2. Lock candidate (enforces active status and 404 on deleting)
            require_active(session, cand_id, lock=True)

            # 3. Lock application
            if session.scalar(select(Application).where(
                Application.id == application_id, Application.removed_at.is_(None),
            ).with_for_update()) is None:
                raise APP_NOT_FOUND

            # 4. Check shortlist change against prior review history
            prev_shortlist = session.scalar(
                select(ReviewAction.shortlisted)
                .where(
                    ReviewAction.application_id == application_id,
                    ReviewAction.shortlisted.is_not(None),
                )
                .order_by(ReviewAction.created_at.desc(), ReviewAction.id.desc())
                .limit(1)
            )

            shortlist_changed = shortlisted is not None and shortlisted != prev_shortlist
            if not shortlist_changed and not note_str.strip():
                raise AppError("validation_error", 422, "Add a note or change the shortlist decision")
            if shortlist_changed and not reason_str.strip():
                raise AppError("validation_error", 422, "Reason is required when changing shortlist status")

            # 5. Insert review_action (append-only)
            action = ReviewAction(
                id=uuid.uuid4(),
                application_id=application_id,
                shortlisted=shortlisted,
                note=note_str,
                reason=reason_str,
                created_at=utcnow(),
            )
            session.add(action)
            session.commit()

            return ReviewRead(
                id=action.id,
                application_id=action.application_id,
                shortlisted=action.shortlisted,
                note=action.note,
                reason=action.reason,
                created_at=action.created_at,
            )

    def list(self, application_id: UUID) -> list[ReviewRead]:
        """List chronological review actions for an application."""
        with self.factory() as session:
            app_meta = session.execute(
                select(Application.id, Application.candidate_id).where(
                    Application.id == application_id, Application.removed_at.is_(None)
                )
            ).first()
            if app_meta is None:
                raise APP_NOT_FOUND
            _, cand_id = app_meta[0], app_meta[1]

            # Enforce candidate active check
            require_active(session, cand_id, lock=False)

            actions = list(
                session.scalars(
                    select(ReviewAction)
                    .where(ReviewAction.application_id == application_id)
                    .order_by(ReviewAction.created_at.asc(), ReviewAction.id.asc())
                )
            )
            return [
                ReviewRead(
                    id=a.id,
                    application_id=a.application_id,
                    shortlisted=a.shortlisted,
                    note=a.note,
                    reason=a.reason,
                    created_at=a.created_at,
                )
                for a in actions
            ]
