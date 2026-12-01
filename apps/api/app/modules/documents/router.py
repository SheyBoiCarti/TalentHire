"""T009 documents router: bounded multipart upload and content streaming."""

from __future__ import annotations

import email
import re
import uuid
from collections.abc import AsyncGenerator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import Annotated, BinaryIO, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db import get_session
from app.errors import AppError
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.schemas import JobRead
from app.modules.candidates.models import Candidate
from app.modules.documents.models import Document
from app.modules.documents.schemas import StagedFile, UploadBatch, UploadHistory, UploadReceipt
from app.modules.documents.security import format_rfc5987_content_disposition
from app.modules.documents.storage import MAX_FILE_BYTES, DocumentStore
from app.modules.documents.upload import UploadService

router = APIRouter(tags=["documents"])


def get_upload_service(session: Annotated[Session, Depends(get_session)]) -> UploadService:
    store = DocumentStore(config.settings.documents_root)
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    queue = Queue(factory, registry)
    return UploadService(factory, store, queue)


@dataclass
class SpooledUpload:
    file: SpooledTemporaryFile[bytes]
    filename: str
    content_type: str | None


def extract_boundary(content_type: str) -> bytes:
    match = re.search(r'boundary=(?:"([^"\r\n]+)"|([^;\s\r\n]+))', content_type, re.IGNORECASE)
    if not match:
        raise AppError("invalid_request", 422, "Missing multipart boundary")
    boundary_str = match.group(1) or match.group(2)
    return boundary_str.strip().encode("latin1")


async def parse_multipart_stream(
    stream: AsyncGenerator[bytes, None],
    boundary: bytes,
    tmp_dir: Path,
    max_files: int | None = None,
    max_request_bytes: int = 201 * 1024 * 1024,
) -> list[SpooledUpload]:
    effective_max_files = (
        max_files if max_files is not None else config.settings.max_upload_files
    )
    delimiter = b"--" + boundary
    delim_crlf = b"\r\n" + delimiter
    delim_lf = b"\n" + delimiter
    min_keep = len(delim_crlf) + 2

    buf = bytearray()
    stream_iter = stream.__aiter__()
    total_streamed = 0
    files: list[SpooledUpload] = []

    async def read_next_chunk(*, buffer: bool = True) -> bool:
        nonlocal total_streamed
        try:
            chunk = await stream_iter.__anext__()
        except StopAsyncIteration:
            return False
        total_streamed += len(chunk)
        if total_streamed > max_request_bytes:
            raise AppError("request_too_large", 413, "Request body exceeds size limit")
        if buffer:
            buf.extend(chunk)
        return True

    async def drain_epilogue() -> None:
        buf.clear()
        while await read_next_chunk(buffer=False):
            pass

    spooled: SpooledTemporaryFile[bytes] | None = None
    completed = False
    try:
        # 1. Preamble & First boundary
        while True:
            pos = buf.find(delimiter)
            if pos != -1:
                del buf[: pos + len(delimiter)]
                break
            if len(buf) > 65536:
                raise AppError("invalid_request", 422, "Multipart boundary not found in preamble")
            if not await read_next_chunk():
                raise AppError("invalid_request", 422, "Premature end of multipart stream")

        while len(buf) < 2:
            if not await read_next_chunk():
                break

        if buf.startswith(b"--"):
            await drain_epilogue()
            completed = True
            return files
        if buf.startswith(b"\r\n"):
            del buf[:2]
        elif buf.startswith(b"\n"):
            del buf[:1]

        # 2. Read parts
        done = False
        field_count = 0
        while not done:
            field_count += 1
            if field_count > 1000:
                raise AppError("too_many_fields", 413, "Too many form fields")

            # Step A: Read headers until \r\n\r\n or \n\n
            while True:
                h_end = buf.find(b"\r\n\r\n")
                h_len = 4
                if h_end == -1:
                    h_end = buf.find(b"\n\n")
                    h_len = 2
                if h_end != -1:
                    header_bytes = bytes(buf[:h_end])
                    del buf[: h_end + h_len]
                    break
                if len(buf) > 65536:
                    raise AppError("invalid_request", 422, "Header exceeds maximum size")
                if not await read_next_chunk():
                    raise AppError("invalid_request", 422, "Premature end of headers")

            msg = email.message_from_bytes(header_bytes)
            filename = msg.get_filename()
            content_type = msg.get_content_type()
            spooled = None
            if filename is not None:
                if len(files) >= effective_max_files:
                    raise AppError("too_many_files", 413, f"Maximum {effective_max_files} files allowed")
                spooled = SpooledTemporaryFile(max_size=1024 * 1024, dir=str(tmp_dir))  # noqa: SIM115

            # Step B: Read body until delim_crlf or delim_lf
            while True:
                pos_crlf = buf.find(delim_crlf)
                pos_lf = buf.find(delim_lf)
                pos = -1
                match_len = 0
                if pos_crlf != -1 and (pos_lf == -1 or pos_crlf <= pos_lf):
                    pos = pos_crlf
                    match_len = len(delim_crlf)
                elif pos_lf != -1:
                    pos = pos_lf
                    match_len = len(delim_lf)

                if pos != -1:
                    if spooled is not None:
                        await run_in_threadpool(spooled.write, buf[:pos])
                    del buf[: pos + match_len]
                    if spooled is not None:
                        files.append(
                            SpooledUpload(
                                file=spooled,
                                filename=str(filename or "document"),
                                content_type=content_type,
                            )
                        )
                        spooled = None
                    break

                # Delimiter not found in current buf
                if len(buf) > min_keep:
                    flush_len = len(buf) - min_keep
                    if spooled is not None:
                        await run_in_threadpool(spooled.write, buf[:flush_len])
                    del buf[:flush_len]

                if not await read_next_chunk():
                    raise AppError("invalid_request", 422, "Premature end of multipart body")

            # Check for closing boundary '--'
            while len(buf) < 2:
                if not await read_next_chunk():
                    break

            if buf.startswith(b"--"):
                done = True
                break
            elif buf.startswith(b"\r\n"):
                del buf[:2]
            elif buf.startswith(b"\n"):
                del buf[:1]

        await drain_epilogue()
        for upload in files:
            await run_in_threadpool(upload.file.seek, 0)
        completed = True
        return files
    finally:
        if not completed:
            if spooled is not None:
                with suppress(OSError):
                    spooled.close()
            for f in files:
                with suppress(OSError):
                    f.file.close()


@router.post(
    "/vacancies/{vacancy_id}/uploads",
    response_model=UploadBatch,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_documents(
    vacancy_id: uuid.UUID,
    request: Request,
    upload_service: Annotated[UploadService, Depends(get_upload_service)],
    batch_id: uuid.UUID | None = None,
    allow_duplicates: bool = False,
) -> JSONResponse:
    store = upload_service.store
    if batch_id is not None:
        previous = await run_in_threadpool(upload_service.replay, vacancy_id, batch_id)
        if previous is not None:
            return JSONResponse(status_code=202, content=previous.model_dump(mode="json"))

    # 1. Initial preflight (cheap DB check before reading/spooling body)
    await run_in_threadpool(upload_service.preflight, vacancy_id)

    # 2. Extract boundary and parse multipart stream
    content_type_header = request.headers.get("content-type", "")
    boundary = extract_boundary(content_type_header)

    uploaded_files = await parse_multipart_stream(
        request.stream(),
        boundary=boundary,
        tmp_dir=store.tmp_dir,
        max_files=config.settings.max_upload_files,
        max_request_bytes=201 * 1024 * 1024,
    )

    if not uploaded_files:
        raise AppError("invalid_request", 422, "No files uploaded")

    batch = await run_in_threadpool(
        _stage_and_upload,
        upload_service,
        vacancy_id,
        uploaded_files,
        batch_id,
        allow_duplicates,
    )
    return JSONResponse(status_code=202, content=batch.model_dump(mode="json"))


@router.get("/vacancies/{vacancy_id}/uploads", response_model=UploadHistory)
def list_uploads(
    vacancy_id: uuid.UUID,
    upload_service: Annotated[UploadService, Depends(get_upload_service)],
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> UploadHistory:
    return upload_service.history(vacancy_id, cursor, limit)


@router.post("/vacancies/{vacancy_id}/applications/{application_id}/cv/retry", status_code=202)
def retry_document(
    vacancy_id: uuid.UUID, application_id: uuid.UUID,
    service: Annotated[UploadService, Depends(get_upload_service)],
) -> JobRead:
    return service.retry(vacancy_id, application_id)


async def _replacement(
    request: Request, service: UploadService, vacancy_id: uuid.UUID, *,
    application_id: uuid.UUID | None = None, batch_id: uuid.UUID | None = None, ordinal: int = 0,
) -> UploadReceipt:
    await run_in_threadpool(service.preflight, vacancy_id)
    uploads = await parse_multipart_stream(
        request.stream(), extract_boundary(request.headers.get("content-type", "")),
        service.store.tmp_dir, max_files=1, max_request_bytes=MAX_FILE_BYTES + 65536,
    )
    if not uploads:
        raise AppError("invalid_request", 422, "Choose a replacement CV")
    upload = uploads[0]

    def replace() -> UploadReceipt:
        with upload.file:
            staged = service.store.stage(cast(BinaryIO, upload.file), filename=upload.filename, content_type=upload.content_type)
        try:
            return service.replace(vacancy_id, staged, application_id=application_id, batch_id=batch_id, ordinal=ordinal)
        finally:
            staged.path.unlink(missing_ok=True)

    return await run_in_threadpool(replace)


@router.post("/vacancies/{vacancy_id}/applications/{application_id}/cv", status_code=202)
async def replace_document(
    vacancy_id: uuid.UUID, application_id: uuid.UUID, request: Request,
    service: Annotated[UploadService, Depends(get_upload_service)],
) -> UploadReceipt:
    return await _replacement(request, service, vacancy_id, application_id=application_id)


@router.post("/vacancies/{vacancy_id}/uploads/{batch_id}/{ordinal}/replacement", status_code=202)
async def replace_rejected_upload(
    vacancy_id: uuid.UUID, batch_id: uuid.UUID, ordinal: int, request: Request,
    service: Annotated[UploadService, Depends(get_upload_service)],
) -> UploadReceipt:
    return await _replacement(request, service, vacancy_id, batch_id=batch_id, ordinal=ordinal)


def _stage_and_upload(
    upload_service: UploadService,
    vacancy_id: uuid.UUID,
    uploaded_files: list[SpooledUpload],
    batch_id: uuid.UUID | None = None,
    allow_duplicates: bool = False,
) -> UploadBatch:
    store = upload_service.store
    staged_files: list[StagedFile] = []
    try:
        for uf in uploaded_files:
            uf.file.seek(0)
            try:
                staged = store.stage(
                    cast(BinaryIO, uf.file),
                    max_bytes=MAX_FILE_BYTES,
                    filename=uf.filename or "",
                    content_type=uf.content_type,
                )
                staged_files.append(staged)
            except AppError as exc:
                if exc.code == "file_too_large":
                    dummy_path = store.tmp_dir / f"oversize_{uuid.uuid4().hex}.tmp"
                    dummy_path.touch(mode=0o600)
                    staged_files.append(
                        StagedFile(
                            path=dummy_path,
                            size=MAX_FILE_BYTES + 1,
                            sha256="",
                            filename=uf.filename or "",
                            content_type=uf.content_type,
                        )
                    )
                    continue
                raise

        return upload_service.upload(
            vacancy_id, staged_files, batch_id, allow_duplicates=allow_duplicates
        )
    finally:
        for uf in uploaded_files:
            try:
                uf.file.close()
            except OSError:
                pass
        for staged in staged_files:
            if staged.path.exists():
                try:
                    staged.path.unlink()
                except OSError:
                    pass


def _load_active_document(document_id: uuid.UUID, session: Session) -> tuple[Document, dict[str, str]]:
    stmt = (
        select(Document, Candidate)
        .join(Candidate, Document.candidate_id == Candidate.id)
        .where(Document.id == document_id)
    )
    row = session.execute(stmt).first()
    if row is None:
        raise AppError("not_found", 404, "Document not found")
    doc, candidate = row
    if candidate.status != "active":
        raise AppError("not_found", 404, "Document not found")
    headers = {
        "Content-Disposition": format_rfc5987_content_disposition(doc.safe_filename),
        "Content-Length": str(doc.size_bytes),
    }
    return doc, headers


@router.get("/documents/{document_id}/content")
def get_document_content(
    document_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
) -> StreamingResponse:
    doc, headers = _load_active_document(document_id, session)
    store = DocumentStore(config.settings.documents_root)
    file_obj = store.open(doc.storage_key)
    return StreamingResponse(
        file_obj,
        media_type=doc.media_type,
        headers=headers,
    )


@router.head("/documents/{document_id}/content", include_in_schema=False)
def head_document_content(
    document_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    doc, headers = _load_active_document(document_id, session)
    return Response(media_type=doc.media_type, headers=headers)
