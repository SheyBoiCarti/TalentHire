"""T009 upload service: atomic per-file candidate/application/document creation and extraction enqueueing."""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.errors import AppError
from app.jobs.handlers.documents import KIND_DOCUMENT_EXTRACT
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.schemas import JobRead
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.service import require_active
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

    def _find_vacancy_duplicate(
        self, session: Session, vacancy_id: uuid.UUID, sha256: str
    ) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID] | None:
        if not sha256:
            return None
        row = session.execute(
            select(Application.candidate_id, Application.id, Document.id)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(
                Document,
                or_(
                    Document.id == Application.cv_document_id,
                    and_(
                        Application.cv_document_id.is_(None),
                        Document.candidate_id == Application.candidate_id,
                    ),
                ),
            )
            .where(
                Application.vacancy_id == vacancy_id,
                Application.removed_at.is_(None),
                Candidate.status == "active",
                Document.sha256 == sha256,
            )
            .order_by(Application.created_at.asc(), Application.id.asc())
            .limit(1)
        ).first()
        if (
            row is not None
            and isinstance(row[0], uuid.UUID)
            and isinstance(row[1], uuid.UUID)
            and isinstance(row[2], uuid.UUID)
        ):
            return (row[0], row[1], row[2])
        return None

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
        stored_count = len(stored_keys)
        try:
            candidate = Candidate(display_name=candidate_name_from_filename(staged.filename), status="active")
            session.add(candidate)
            session.flush()

            application = Application(vacancy_id=vacancy_id, candidate_id=candidate.id)
            session.add(application)
            session.flush()

            document = self._store_document(session, application, staged, media_type, stored_keys)
            job = self._extract(session, application, document.id, llm_revision)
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
            if len(stored_keys) > stored_count:
                self.store.unlink(stored_keys.pop())
            raise

    def _store_document(
        self, session: Session, application: Application, staged: StagedFile,
        media_type: str, stored_keys: list[uuid.UUID],
    ) -> Document:
        self.store.check_storage_budget(session, staged.size)
        key = uuid.uuid4()
        self.store.commit(staged, key)
        stored_keys.append(key)
        document = Document(
            id=uuid.uuid4(), candidate_id=application.candidate_id, storage_key=key,
            safe_filename=sanitize_filename(staged.filename), media_type=media_type,
            sha256=staged.sha256, size_bytes=staged.size, status="pending",
        )
        session.add(document)
        application.cv_document_id = document.id
        session.flush()
        return document

    def _extract(
        self, session: Session, application: Application, document_id: uuid.UUID,
        llm_revision: int | None, *, retry: bool = False,
    ) -> JobRead:
        key = f"document.extract:{document_id}"
        if retry:
            key += f":{uuid.uuid4()}"
        return self.queue.enqueue(
            session, kind=KIND_DOCUMENT_EXTRACT, key=key,
            payload={
                "document_id": str(document_id), "candidate_id": str(application.candidate_id),
                "application_id": str(application.id),
            },
            candidate_id=application.candidate_id, llm_revision=llm_revision,
        )

    def _lock_upload(self, session: Session, vacancy_id: uuid.UUID) -> int:
        setting = session.get(AISetting, 1, with_for_update=True)
        _check_vacancy(session.get(Vacancy, vacancy_id, with_for_update=True))
        _check_llm_ready(setting)
        assert setting is not None
        return setting.llm_revision

    def _lock_application(self, session: Session, vacancy_id: uuid.UUID, application_id: uuid.UUID) -> Application:
        statement = select(Application).where(
            Application.id == application_id, Application.vacancy_id == vacancy_id,
            Application.removed_at.is_(None),
        )
        candidate_id = session.scalar(statement.with_only_columns(Application.candidate_id))
        if candidate_id is None:
            raise AppError("not_found", 404, "Application not found")
        require_active(session, candidate_id, lock=True)
        return session.scalars(statement.with_for_update()).one()

    def _document(self, session: Session, application: Application) -> Document | None:
        if application.cv_document_id:
            return session.get(Document, application.cv_document_id)
        return session.scalar(select(Document).where(Document.candidate_id == application.candidate_id)
                              .order_by(Document.created_at.desc(), Document.id.desc()).limit(1))

    def _latest_extract(self, session: Session, document_id: uuid.UUID) -> Job | None:
        return session.scalar(select(Job).where(
            Job.kind == KIND_DOCUMENT_EXTRACT, Job.payload["document_id"].astext == str(document_id),
        ).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))

    def retry(self, vacancy_id: uuid.UUID, application_id: uuid.UUID) -> JobRead:
        with self.factory.begin() as session:
            revision = self._lock_upload(session, vacancy_id)
            application = self._lock_application(session, vacancy_id, application_id)
            document = self._document(session, application)
            if document is None:
                raise AppError("not_found", 404, "CV not found")
            previous = self._latest_extract(session, document.id)
            if previous and previous.status in {"queued", "running", "succeeded"}:
                return self.queue.read(previous.id)
            return self._extract(session, application, document.id, revision, retry=True)

    def replace(
        self, vacancy_id: uuid.UUID, staged: StagedFile, *, application_id: uuid.UUID | None = None,
        batch_id: uuid.UUID | None = None, ordinal: int = 0,
    ) -> UploadReceipt:
        demo_hashes = _get_demo_allowed_hashes() if config.settings.app_demo_mode == "synthetic" else None
        media_type = self._media_type(staged, demo_hashes)
        stored_keys: list[uuid.UUID] = []
        try:
            with self.factory.begin() as session:
                revision = self._lock_upload(session, vacancy_id)
                if application_id is not None:
                    app = self._lock_application(session, vacancy_id, application_id)
                    previous = self._document(session, app)
                    if previous and previous.sha256 == staged.sha256:
                        job = self._latest_extract(session, previous.id)
                        if job and job.status in {"queued", "running", "succeeded"}:
                            return UploadReceipt(
                                ordinal=0, filename=previous.safe_filename, status="accepted",
                                candidate_id=app.candidate_id, application_id=app.id, document_id=previous.id, job_id=job.id,
                            )
                    doc = self._store_document(session, app, staged, media_type, stored_keys)
                    job_id = self._extract(session, app, doc.id, revision).id
                    return UploadReceipt(
                        ordinal=0, filename=doc.safe_filename, status="accepted",
                        candidate_id=app.candidate_id, application_id=app.id, document_id=doc.id, job_id=job_id,
                    )

                batch = session.get(CVUploadBatch, batch_id) if batch_id else None
                rejected = session.get(CVUploadReceipt, (batch_id, ordinal)) if batch and batch.vacancy_id == vacancy_id else None
                if rejected is None:
                    raise AppError("not_found", 404, "Upload receipt not found")
                if rejected.payload["status"] != "rejected":
                    return UploadReceipt.model_validate(rejected.payload)
                receipt = self._accept_file(session, vacancy_id, staged, ordinal, media_type, revision, stored_keys)
                rejected.candidate_id = receipt.candidate_id
                rejected.payload = receipt.model_dump(mode="json")
                return receipt
        except Exception:
            for key in stored_keys:
                self.store.unlink(key)
            raise

    def process_batch(
        self,
        vacancy_id: uuid.UUID,
        spooled_files: list[StagedFile],
        batch_id: uuid.UUID | None = None,
        *,
        allow_duplicates: bool = False,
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
                        duplicate = (
                            None
                            if allow_duplicates
                            else self._find_vacancy_duplicate(session, vacancy_id, staged.sha256)
                        )
                        if duplicate is not None:
                            cand_id, app_id, doc_id = duplicate
                            existing_job = self._latest_extract(session, doc_id)
                            receipt = UploadReceipt(
                                ordinal=ordinal,
                                filename=sanitize_filename(staged.filename),
                                status="duplicate",
                                candidate_id=cand_id,
                                application_id=app_id,
                                document_id=doc_id,
                                job_id=existing_job.id if existing_job else None,
                                error="duplicate_cv",
                            )
                        else:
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
