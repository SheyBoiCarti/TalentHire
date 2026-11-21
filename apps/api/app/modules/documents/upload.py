"""T009 upload service: atomic per-file candidate/application/document creation and extraction enqueueing."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path
from typing import cast

from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.errors import AppError
from app.jobs.handlers.documents import KIND_DOCUMENT_EXTRACT
from app.jobs.queue import Queue
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.documents.models import Document
from app.modules.documents.schemas import StagedFile, UploadBatch, UploadReceipt
from app.modules.documents.security import (
    candidate_name_from_filename,
    sanitize_filename,
    sniff_media_type,
    validate_zip_safety,
)
from app.modules.documents.storage import MAX_FILE_BYTES, DocumentStore
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.vacancies.models import Vacancy

logger = logging.getLogger(__name__)


def _load_manifest_hashes(p: Path) -> set[str]:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        hashes = set(data.get("allowed_sha256", []))
        for file_info in data.get("files", {}).values():
            if isinstance(file_info, dict) and "sha256" in file_info:
                hashes.add(file_info["sha256"])
            elif isinstance(file_info, str):
                hashes.add(file_info)
        return hashes
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return set()


def _get_demo_allowed_hashes() -> set[str]:
    if config.settings.demo_manifest_path is not None and config.settings.demo_manifest_path.is_file():
        hashes = _load_manifest_hashes(config.settings.demo_manifest_path)
        if hashes:
            return hashes

    candidates = [
        config.settings.synthetic_fixtures_root / "demo_manifest.json",
        Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "demo_manifest.json",
    ]
    for p in candidates:
        if p.is_file():
            hashes = _load_manifest_hashes(p)
            if hashes:
                return hashes
    return set()


def _check_llm_ready(setting_row: AISetting | None) -> None:
    if setting_row is None or setting_row.llm is None:
        raise AppError("ai_not_configured", 409, "LLM capability is not configured")
    try:
        stored = StoredCapability.model_validate(setting_row.llm)
    except (ValueError, TypeError):
        raise AppError("ai_not_configured", 409, "Stored LLM settings are invalid")
    if stored.config.hosted and not stored.config.destination_consent:
        raise AppError("ai_not_configured", 409, "Hosted LLM requires destination consent")
    if stored.config.hosted and stored.key_ref is None:
        raise AppError("ai_not_configured", 409, "Hosted LLM requires an API key")


def _check_vacancy(vacancy: Vacancy | None) -> None:
    if vacancy is None:
        raise AppError("not_found", 404, "Vacancy not found")
    if vacancy.status != "open":
        raise AppError("vacancy_closed", 409, "Closed vacancies cannot accept applications")


class UploadService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        store: DocumentStore,
        queue: Queue,
    ) -> None:
        self.factory = factory
        self.store = store
        self.queue = queue

    def preflight(self, vacancy_id: uuid.UUID) -> None:
        """Validate vacancy open and LLM ready before reading large bodies."""
        with self.factory() as session:
            vacancy = session.get(Vacancy, vacancy_id)
            _check_vacancy(vacancy)
            settings_row = session.get(AISetting, 1)
            _check_llm_ready(settings_row)

    def process_batch(
        self,
        vacancy_id: uuid.UUID,
        spooled_files: list[StagedFile],
    ) -> UploadBatch:
        max_files = config.settings.max_upload_files
        if len(spooled_files) > max_files:
            raise AppError("too_many_files", 413, f"Upload batch exceeds maximum allowed limit of {max_files} files")

        # Initial request-wide preflight
        self.preflight(vacancy_id)

        receipts: list[UploadReceipt] = []
        is_demo = config.settings.app_demo_mode == "synthetic"
        allowed_demo_hashes = _get_demo_allowed_hashes() if is_demo else None

        for idx, staged in enumerate(spooled_files):
            # Demo mode validation against manifest
            if is_demo and allowed_demo_hashes is not None and staged.sha256 not in allowed_demo_hashes:
                receipts.append(
                    UploadReceipt(
                        ordinal=idx,
                        filename=staged.filename,
                        status="rejected",
                        error="demo_file_not_allowed",
                    )
                )
                continue

            # Cheap pre-validations
            if staged.size > MAX_FILE_BYTES:
                receipts.append(
                    UploadReceipt(
                        ordinal=idx,
                        filename=staged.filename,
                        status="rejected",
                        error="file_too_large",
                    )
                )
                continue

            try:
                media_type = sniff_media_type(staged.path)
            except AppError as exc:
                receipts.append(
                    UploadReceipt(
                        ordinal=idx,
                        filename=staged.filename,
                        status="rejected",
                        error=exc.code,
                    )
                )
                continue
            except (OSError, ValueError):
                receipts.append(
                    UploadReceipt(
                        ordinal=idx,
                        filename=staged.filename,
                        status="rejected",
                        error="invalid_file",
                    )
                )
                continue

            # DOCX ZIP safety
            if "word" in media_type or "docx" in media_type:
                try:
                    validate_zip_safety(staged.path)
                except AppError as exc:
                    receipts.append(
                        UploadReceipt(
                            ordinal=idx,
                            filename=staged.filename,
                            status="rejected",
                            error=exc.code,
                        )
                    )
                    continue
                except (OSError, ValueError):
                    receipts.append(
                        UploadReceipt(
                            ordinal=idx,
                            filename=staged.filename,
                            status="rejected",
                            error="invalid_archive",
                        )
                    )
                    continue

            safe_filename = sanitize_filename(staged.filename)
            candidate_name = candidate_name_from_filename(staged.filename)

            # Atomic per-file transaction
            committed_key: uuid.UUID | None = None
            try:
                with self.factory() as session:

                    @event.listens_for(session, "after_rollback")
                    def cleanup_on_rollback(sess: Session) -> None:
                        for k in sess.info.get("committed_keys", []):
                            self.store.unlink(cast(uuid.UUID, k))

                    with session.begin():
                        # 1. Lock settings
                        setting_row = session.execute(
                            select(AISetting).where(AISetting.id == 1).with_for_update()
                        ).scalar_one_or_none()
                        _check_llm_ready(setting_row)

                        # 2. Lock vacancy
                        vacancy = session.execute(
                            select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
                        ).scalar_one_or_none()
                        _check_vacancy(vacancy)

                        # 3. Reserve storage
                        self.store.check_storage_budget(session, staged.size)

                        # 4. Create new candidate
                        candidate = Candidate(
                            display_name=candidate_name,
                            status="active",
                            revision=0,
                        )
                        session.add(candidate)
                        session.flush()
                        session.execute(
                            select(Candidate).where(Candidate.id == candidate.id).with_for_update()
                        ).scalar_one()

                        # 5. Create application
                        application = Application(
                            vacancy_id=vacancy_id,
                            candidate_id=candidate.id,
                            revision=0,
                            desired_input_revision=0,
                        )
                        session.add(application)
                        session.flush()

                        # 6. Commit staged file
                        doc_key = uuid.uuid4()
                        self.store.commit(staged, doc_key)
                        committed_key = doc_key
                        session.info.setdefault("committed_keys", []).append(doc_key)

                        # 7. Insert document
                        doc_id = uuid.uuid4()
                        document = Document(
                            id=doc_id,
                            candidate_id=candidate.id,
                            storage_key=doc_key,
                            safe_filename=safe_filename,
                            media_type=media_type,
                            sha256=staged.sha256,
                            size_bytes=staged.size,
                            status="pending",
                        )
                        session.add(document)
                        session.flush()

                        # 8. Enqueue extract job
                        payload = {
                            "document_id": str(doc_id),
                            "candidate_id": str(candidate.id),
                            "application_id": str(application.id),
                        }
                        llm_rev = setting_row.llm_revision if setting_row else None
                        job = self.queue.enqueue(
                            session,
                            kind=KIND_DOCUMENT_EXTRACT,
                            payload=payload,
                            key=f"document.extract:{doc_id}",
                            candidate_id=candidate.id,
                            llm_revision=llm_rev,
                        )

                    receipts.append(
                        UploadReceipt(
                            ordinal=idx,
                            filename=staged.filename,
                            status="accepted",
                            candidate_id=candidate.id,
                            application_id=application.id,
                            document_id=doc_id,
                            job_id=job.id,
                        )
                    )
            except Exception as exc:
                logger.exception(
                    "Upload processing failed for file %s: %s", staged.filename, exc  # noqa: TRY401
                )
                if committed_key is not None:
                    self.store.unlink(committed_key)
                error_code = getattr(exc, "code", None) or "processing_failed"
                receipts.append(
                    UploadReceipt(
                        ordinal=idx,
                        filename=staged.filename,
                        status="rejected",
                        error=str(error_code),
                    )
                )

        return UploadBatch(receipts=receipts)

    upload = process_batch
