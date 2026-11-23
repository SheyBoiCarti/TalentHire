"""T009 upload service: atomic per-file candidate/application/document creation and extraction enqueueing."""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.errors import AppError
from app.jobs.handlers.documents import KIND_DOCUMENT_EXTRACT
from app.jobs.queue import Queue
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.documents.models import CVUploadBatch, CVUploadReceipt, Document
from app.modules.documents.schemas import (
    StagedFile,
    UploadBatch,
    UploadBatchRead,
    UploadHistory,
    UploadReceipt,
)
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
from app.pagination import paginate_query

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

    def _receipts(
        self, session: Session, batch_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, list[UploadReceipt]]:
        rows = session.scalars(
            select(CVUploadReceipt)
            .outerjoin(Candidate, Candidate.id == CVUploadReceipt.candidate_id)
            .where(
                CVUploadReceipt.batch_id.in_(batch_ids),
                or_(CVUploadReceipt.candidate_id.is_(None), Candidate.status == "active"),
            )
            .order_by(CVUploadReceipt.ordinal)
        )
        receipts: dict[uuid.UUID, list[UploadReceipt]] = defaultdict(list)
        for row in rows:
            receipts[row.batch_id].append(UploadReceipt.model_validate(row.payload))
        return receipts

    def _replay(
        self, session: Session, vacancy_id: uuid.UUID, batch_id: uuid.UUID
    ) -> UploadBatch | None:
        batch = session.get(CVUploadBatch, batch_id)
        if batch is None:
            return None
        if batch.vacancy_id != vacancy_id:
            raise AppError("upload_id_conflict", 409, "This upload ID belongs to a different vacancy")
        return UploadBatch(receipts=self._receipts(session, [batch_id]).get(batch_id, []))

    def replay(self, vacancy_id: uuid.UUID, batch_id: uuid.UUID) -> UploadBatch | None:
        with self.factory() as session:
            return self._replay(session, vacancy_id, batch_id)

    def history(self, vacancy_id: uuid.UUID, cursor: str | None, limit: int) -> UploadHistory:
        with self.factory() as session:
            if session.get(Vacancy, vacancy_id) is None:
                raise AppError("not_found", 404, "Vacancy not found")
            page, next_cursor = paginate_query(
                session=session,
                statement=select(CVUploadBatch).where(CVUploadBatch.vacancy_id == vacancy_id),
                created_at_col=CVUploadBatch.created_at,
                id_col=CVUploadBatch.id,
                cursor=cursor,
                limit=limit,
            )
            receipts = self._receipts(session, [batch.id for batch in page])
            return UploadHistory(
                items=[
                    UploadBatchRead(
                        id=batch.id, created_at=batch.created_at, receipts=receipts.get(batch.id, [])
                    )
                    for batch in page
                ],
                next_cursor=next_cursor,
            )

    def _media_type(self, staged: StagedFile, demo_hashes: set[str] | None) -> str:
        if staged.size > MAX_FILE_BYTES:
            raise AppError("file_too_large", 413, "File exceeds the size limit")
        if demo_hashes is not None and staged.sha256 not in demo_hashes:
            raise AppError("demo_file_not_allowed", 422, "Only bundled synthetic CVs are allowed")
        try:
            media_type = sniff_media_type(staged.path)
        except (OSError, ValueError) as exc:
            raise AppError("invalid_file", 422, "File could not be read") from exc
        if "word" in media_type or "docx" in media_type:
            try:
                validate_zip_safety(staged.path)
            except (OSError, ValueError) as exc:
                raise AppError("invalid_archive", 422, "Document archive could not be read") from exc
        return media_type

    def _accept_file(
        self,
        session: Session,
        vacancy_id: uuid.UUID,
        staged: StagedFile,
        ordinal: int,
        media_type: str,
        llm_revision: int | None,
        stored_keys: list[uuid.UUID],
    ) -> UploadReceipt:
        savepoint = session.begin_nested()
        doc_key = uuid.uuid4()
        try:
            self.store.check_storage_budget(session, staged.size)
            candidate = Candidate(display_name=candidate_name_from_filename(staged.filename), status="active")
            session.add(candidate)
            session.flush()

            application = Application(vacancy_id=vacancy_id, candidate_id=candidate.id)
            session.add(application)
            session.flush()

            self.store.commit(staged, doc_key)
            stored_keys.append(doc_key)

            document = Document(
                id=uuid.uuid4(),
                candidate_id=candidate.id,
                storage_key=doc_key,
                safe_filename=sanitize_filename(staged.filename),
                media_type=media_type,
                sha256=staged.sha256,
                size_bytes=staged.size,
                status="pending",
            )
            session.add(document)
            session.flush()
            job = self.queue.enqueue(
                session,
                kind=KIND_DOCUMENT_EXTRACT,
                payload={
                    "document_id": str(document.id),
                    "candidate_id": str(candidate.id),
                    "application_id": str(application.id),
                },
                key=f"document.extract:{document.id}",
                candidate_id=candidate.id,
                llm_revision=llm_revision,
            )
            receipt = UploadReceipt(
                ordinal=ordinal,
                filename=document.safe_filename,
                status="accepted",
                candidate_id=candidate.id,
                application_id=application.id,
                document_id=document.id,
                job_id=job.id,
            )
            savepoint.commit()
            return receipt
        except Exception:
            savepoint.rollback()
            if stored_keys and stored_keys[-1] == doc_key:
                self.store.unlink(stored_keys.pop())
            raise

    def process_batch(
        self,
        vacancy_id: uuid.UUID,
        spooled_files: list[StagedFile],
        batch_id: uuid.UUID | None = None,
    ) -> UploadBatch:
        max_files = config.settings.max_upload_files
        if len(spooled_files) > max_files:
            raise AppError("too_many_files", 413, f"Upload batch exceeds maximum allowed limit of {max_files} files")

        batch_id = batch_id or uuid.uuid4()
        demo_hashes = _get_demo_allowed_hashes() if config.settings.app_demo_mode == "synthetic" else None
        stored_keys: list[uuid.UUID] = []
        receipts: list[UploadReceipt] = []
        try:
            with self.factory.begin() as session:
                setting = session.scalar(select(AISetting).where(AISetting.id == 1).with_for_update())
                vacancy = session.scalar(select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update())
                previous = self._replay(session, vacancy_id, batch_id)
                if previous is not None:
                    return previous
                _check_vacancy(vacancy)
                _check_llm_ready(setting)

                session.add(CVUploadBatch(id=batch_id, vacancy_id=vacancy_id))
                session.flush()
                for ordinal, staged in enumerate(spooled_files):
                    try:
                        media_type = self._media_type(staged, demo_hashes)
                        receipt = self._accept_file(
                            session, vacancy_id, staged, ordinal, media_type,
                            setting.llm_revision if setting else None, stored_keys,
                        )
                    except AppError as exc:
                        receipt = UploadReceipt(
                            ordinal=ordinal, filename=sanitize_filename(staged.filename),
                            status="rejected", error=exc.code,
                        )
                    except Exception:
                        logger.exception("Upload processing failed for file %s", sanitize_filename(staged.filename))
                        receipt = UploadReceipt(
                            ordinal=ordinal, filename=sanitize_filename(staged.filename),
                            status="rejected", error="processing_failed",
                        )
                    receipts.append(receipt)
                    session.add(CVUploadReceipt(
                        batch_id=batch_id, ordinal=ordinal, candidate_id=receipt.candidate_id,
                        payload=receipt.model_dump(mode="json"),
                    ))
            return UploadBatch(receipts=receipts)
        except Exception:
            for key in stored_keys:
                self.store.unlink(key)
            raise

    upload = process_batch
