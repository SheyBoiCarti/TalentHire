"""Unit tests for upload service batch limits, error logging, and demo manifest resolution."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app import config
from app.errors import AppError
from app.modules.documents.router import parse_multipart_stream
from app.modules.documents.schemas import StagedFile
from app.modules.documents.upload import UploadService, _get_demo_allowed_hashes
from tests.fixtures.synthetic_documents import make_pdf


def test_process_batch_rejects_exceeding_max_files(tmp_path: Path) -> None:
    factory = MagicMock()
    store = MagicMock()
    queue = MagicMock()
    service = UploadService(factory, store, queue)

    vacancy_id = uuid4()
    dummy_file = tmp_path / "test.pdf"
    dummy_file.write_bytes(make_pdf())

    # Create 51 staged files when default max is 50
    staged = [
        StagedFile(
            path=dummy_file,
            size=100,
            sha256="abc",
            filename=f"file_{i}.pdf",
            content_type="application/pdf",
        )
        for i in range(51)
    ]

    with pytest.raises(AppError) as exc_info:
        service.process_batch(vacancy_id, staged)

    assert exc_info.value.code == "too_many_files"
    assert exc_info.value.status == 413
    assert "exceeds maximum allowed limit of 50 files" in exc_info.value.message

    # upload alias behaves identically
    with pytest.raises(AppError) as exc_info_alias:
        service.upload(vacancy_id, staged)
    assert exc_info_alias.value.code == "too_many_files"
    assert exc_info_alias.value.status == 413


def test_process_batch_respects_custom_max_upload_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = MagicMock()
    store = MagicMock()
    queue = MagicMock()
    service = UploadService(factory, store, queue)

    vacancy_id = uuid4()
    dummy_file = tmp_path / "test.pdf"
    dummy_file.write_bytes(make_pdf())

    monkeypatch.setattr(
        config, "settings", config.settings.model_copy(update={"max_upload_files": 5})
    )

    staged = [
        StagedFile(
            path=dummy_file,
            size=100,
            sha256="abc",
            filename=f"file_{i}.pdf",
            content_type="application/pdf",
        )
        for i in range(6)
    ]

    with pytest.raises(AppError) as exc_info:
        service.process_batch(vacancy_id, staged)

    assert exc_info.value.code == "too_many_files"
    assert exc_info.value.status == 413
    assert "exceeds maximum allowed limit of 5 files" in exc_info.value.message


def test_process_batch_logs_unhandled_exceptions(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    factory = MagicMock()
    store = MagicMock()
    queue = MagicMock()
    service = UploadService(factory, store, queue)

    from app.modules.settings.models import AISetting
    from app.modules.vacancies.models import Vacancy

    session = factory.begin.return_value.__enter__.return_value
    session.scalar.side_effect = [
        AISetting(llm={"config": {
            "provider": "mock", "model": "synthetic-v1", "hosted": False,
            "destination_consent": False, "adapter_revision": "1",
        }}),
        Vacancy(status="open"),
    ]
    session.get.return_value = None

    dummy_file = tmp_path / "valid.pdf"
    dummy_file.write_bytes(make_pdf())

    staged = [
        StagedFile(
            path=dummy_file,
            size=len(dummy_file.read_bytes()),
            sha256="sha123",
            filename="crash_document.pdf",
            content_type="application/pdf",
        )
    ]

    store.check_storage_budget.side_effect = RuntimeError("Could not reserve file storage")

    with caplog.at_level(logging.ERROR):
        batch = service.process_batch(uuid4(), staged)

    assert len(batch.receipts) == 1
    receipt = batch.receipts[0]
    assert receipt.status == "rejected"
    assert receipt.error == "processing_failed"

    # Verify exception was logged with traceback and expected message format
    assert any(
        "Upload processing failed for file crash_document.pdf" in record.message
        and record.exc_info is not None
        for record in caplog.records
    )


def test_demo_manifest_resolution_from_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_file = tmp_path / "custom_manifest.json"
    manifest_file.write_text('{"allowed_sha256": ["hash_111", "hash_222"]}', encoding="utf-8")

    monkeypatch.setattr(
        config, "settings", config.settings.model_copy(update={"demo_manifest_path": manifest_file})
    )

    hashes = _get_demo_allowed_hashes()
    assert hashes == {"hash_111", "hash_222"}


def test_demo_manifest_fallback_when_path_not_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    non_existent = tmp_path / "does_not_exist.json"
    monkeypatch.setattr(
        config, "settings", config.settings.model_copy(update={"demo_manifest_path": non_existent})
    )

    # Should fall back to repo fixtures
    hashes = _get_demo_allowed_hashes()
    assert isinstance(hashes, set)


@pytest.mark.anyio
async def test_parse_multipart_stream_max_files_enforced(tmp_path: Path) -> None:
    boundary = b"boundary123"
    parts = []
    for i in range(3):
        header = f'Content-Disposition: form-data; name="files"; filename="file_{i}.pdf"\r\n'.encode()
        parts.append(
            b"--boundary123\r\n"
            + header
            + b"Content-Type: application/pdf\r\n\r\n"
            b"%PDF-1.4 dummy\r\n"
        )
    parts.append(b"--boundary123--\r\n")
    body = b"".join(parts)

    async def stream_generator() -> AsyncGenerator[bytes, None]:
        yield body

    # max_files=2 should raise too_many_files
    with pytest.raises(AppError) as exc_info:
        await parse_multipart_stream(
            stream_generator(),
            boundary=boundary,
            tmp_dir=tmp_path,
            max_files=2,
        )
    assert exc_info.value.code == "too_many_files"
    assert exc_info.value.status == 413


@pytest.mark.anyio
@pytest.mark.parametrize("body", [
    b"--boundary--\r\n",
    (
        b'--boundary\r\nContent-Disposition: form-data; name="files"; filename="cv.pdf"\r\n\r\n'
        b"%PDF-1.4 fake\r\n--boundary--\r\n"
    ),
])
async def test_multipart_bound_includes_epilogue(tmp_path: Path, body: bytes) -> None:
    async def stream() -> AsyncGenerator[bytes, None]:
        yield body
        yield b"trailing bytes"

    with pytest.raises(AppError) as error:
        await parse_multipart_stream(
            stream(), b"boundary", tmp_path, max_request_bytes=len(body) + 1,
        )
    assert error.value.code == "request_too_large"
