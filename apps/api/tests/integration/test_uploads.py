"""T009 integration tests for bounded uploads, storage transactions, and download streaming."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.jobs.models import Job
from app.modules.candidates.models import Candidate
from app.modules.documents.models import Document
from app.modules.settings.models import AISetting
from tests.fixtures.synthetic_documents import make_docx, make_pdf


@dataclass
class UploadCase:
    client: any
    vacancy_id: str
    roots: Path
    factory: sessionmaker[Session]
    pdf_bytes: bytes
    docx_bytes: bytes


@pytest.fixture
def upload_case(client, db_factory):
    # 1. Create open vacancy
    resp = client.post("/api/v1/vacancies", json={"title": "Platform Engineer"})
    assert resp.status_code == 201, resp.text
    vacancy_id = resp.json()["id"]

    # 2. Configure AI settings with LLM ready & destination consented
    with db_factory() as session:
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.llm = {
            "config": {
                "provider": "openai",
                "model": "synthetic-model",
                "hosted": True,
                "destination_consent": True,
                "adapter_revision": "1",
            },
            "key_ref": "synthetic-key-ref",
        }
        setting.llm_revision = 1
        session.commit()

    pdf_bytes = make_pdf("Built SQL reports.")
    docx_bytes = make_docx()

    return UploadCase(
        client=client,
        vacancy_id=vacancy_id,
        roots=config.settings.documents_root,
        factory=db_factory,
        pdf_bytes=pdf_bytes,
        docx_bytes=docx_bytes,
    )


def test_mixed_batch_has_ordered_owned_receipts(upload_case):
    c = upload_case
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[
            ("files", ("one.pdf", c.pdf_bytes, "application/pdf")),
            ("files", ("bad.pdf", b"not a PDF", "application/pdf")),
        ],
    )
    assert response.status_code == 202
    a, b = response.json()["receipts"]
    assert (a["ordinal"], a["status"], b["ordinal"], b["status"]) == (
        0,
        "accepted",
        1,
        "rejected",
    )
    for key in ("candidate_id", "application_id", "document_id", "job_id"):
        assert a[key] is not None
        assert b.get(key) is None
    assert c.client.get(f"/api/v1/jobs/{a['job_id']}").json()["status"] == "queued"


def test_corrupt_docx_is_rejected_between_valid_pdfs(upload_case):
    from io import BytesIO
    from zipfile import ZIP_STORED, ZipFile

    # Change part of a stored XML member while preserving the recorded checksum.
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document>synthetic</document>")
    corrupt = output.getvalue().replace(b"synthetic", b"synthetix", 1)
    c = upload_case
    second_pdf = make_pdf("Built Python reports.")
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[
            ("files", ("first.pdf", c.pdf_bytes, "application/pdf")),
            ("files", ("corrupt.docx", corrupt, "application/octet-stream")),
            ("files", ("last.pdf", second_pdf, "application/pdf")),
        ],
    )
    assert response.status_code == 202
    receipts = response.json()["receipts"]
    assert [receipt["status"] for receipt in receipts] == ["accepted", "rejected", "accepted"]
    assert receipts[1]["error"] == "invalid_archive"
    with c.factory() as session:
        assert session.scalar(select(func.count(Document.id))) == 2


def test_oversize_total_late_in_stream_leaves_zero_accepted_rows(upload_case):
    c = upload_case
    # Sending a stream or content-length exceeding 201 MiB
    headers = {"content-length": str(202 * 1024 * 1024), "content-type": "multipart/form-data; boundary=----boundary"}
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        headers=headers,
        content=b"----boundary--",
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"

    # Assert 0 accepted rows in database
    with c.factory() as session:
        cand_count = session.execute(select(func.count(Candidate.id))).scalar_one()
        doc_count = session.execute(select(func.count(Document.id))).scalar_one()
        assert cand_count == 0
        assert doc_count == 0

    # Assert 0 files in storage
    files_dir = c.roots / "files"
    if files_dir.exists():
        assert len(list(files_dir.iterdir())) == 0


def test_duplicate_filename_creates_distinct_candidates_and_keys(upload_case):
    c = upload_case
    other_pdf = make_pdf("Built Python reports.")
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[
            ("files", ("cv.pdf", c.pdf_bytes, "application/pdf")),
            ("files", ("cv.pdf", other_pdf, "application/pdf")),
        ],
    )
    assert response.status_code == 202
    a, b = response.json()["receipts"]
    assert a["status"] == "accepted" and b["status"] == "accepted"
    assert a["candidate_id"] != b["candidate_id"]
    assert a["document_id"] != b["document_id"]
    assert a["application_id"] != b["application_id"]
    assert a["job_id"] != b["job_id"]

    # Verify storage keys in DB are distinct
    with c.factory() as session:
        doc_a = session.get(Document, uuid.UUID(a["document_id"]))
        doc_b = session.get(Document, uuid.UUID(b["document_id"]))
        assert doc_a.storage_key != doc_b.storage_key


def test_db_rollback_removes_final_file(upload_case):
    c = upload_case

    # We inject a failure in queue.enqueue inside upload to trigger rollback
    from app.jobs.queue import Queue

    with patch.object(Queue, "enqueue", side_effect=RuntimeError("Simulated rollback")):
        response = c.client.post(
            f"/api/v1/vacancies/{c.vacancy_id}/uploads",
            files=[("files", ("test.pdf", c.pdf_bytes, "application/pdf"))],
        )
        assert response.status_code == 202
        receipt = response.json()["receipts"][0]
        assert receipt["status"] == "rejected"

    # Verify no file is left in the final files directory
    files_dir = c.roots / "files"
    if files_dir.exists():
        assert len(list(files_dir.iterdir())) == 0


def test_tombstoned_or_missing_candidate_download_returns_404(upload_case):
    c = upload_case
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("resume.pdf", c.pdf_bytes, "application/pdf"))],
    )
    assert response.status_code == 202
    doc_id = response.json()["receipts"][0]["document_id"]
    cand_id = response.json()["receipts"][0]["candidate_id"]

    # Download succeeds initially
    dl = c.client.get(f"/api/v1/documents/{doc_id}/content")
    assert dl.status_code == 200

    # Tombstone candidate (status='deleting')
    with c.factory() as session:
        cand = session.get(Candidate, uuid.UUID(cand_id))
        cand.status = "deleting"
        session.commit()

    # Download now returns 404
    dl2 = c.client.get(f"/api/v1/documents/{doc_id}/content")
    assert dl2.status_code == 404
    assert dl2.json()["error"]["code"] == "not_found"

    # Missing document ID returns 404
    dl_missing = c.client.get(f"/api/v1/documents/{uuid.uuid4()}/content")
    assert dl_missing.status_code == 404


def test_job_payload_contains_only_ids(upload_case):
    c = upload_case
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("report.pdf", c.pdf_bytes, "application/pdf"))],
    )
    assert response.status_code == 202
    r = response.json()["receipts"][0]
    job_id = r["job_id"]

    # Check payload from database
    with c.factory() as session:
        job = session.get(Job, uuid.UUID(job_id))
        assert set(job.payload.keys()) == {"document_id", "candidate_id", "application_id"}
        assert job.payload["document_id"] == r["document_id"]
        assert job.payload["candidate_id"] == r["candidate_id"]
        assert job.payload["application_id"] == r["application_id"]


def test_binary_download_sha_matches_uploaded_bytes(upload_case):
    c = upload_case
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("document_one.pdf", c.pdf_bytes, "application/pdf"))],
    )
    assert response.status_code == 202
    doc_id = response.json()["receipts"][0]["document_id"]

    dl = c.client.get(f"/api/v1/documents/{doc_id}/content")
    assert dl.status_code == 200
    assert hashlib.sha256(dl.content).hexdigest() == hashlib.sha256(c.pdf_bytes).hexdigest()
    assert dl.headers["content-type"] == "application/pdf"
    assert "document_one.pdf" in dl.headers["content-disposition"]


def test_unconfigured_or_closed_vacancy_returns_409(client, db_factory):
    # 1. Vacancy closed returns 409
    resp = client.post("/api/v1/vacancies", json={"title": "Closed Role"})
    v_id = resp.json()["id"]
    client.patch(f"/api/v1/vacancies/{v_id}", json={"status": "closed", "expected_revision": 0})

    # Configure AI settings
    with db_factory() as session:
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.llm = {
            "config": {
                "provider": "openai",
                "model": "synthetic-model",
                "hosted": True,
                "destination_consent": True,
                "adapter_revision": "1",
            },
            "key_ref": "ref",
        }
        setting.llm_revision = 1
        session.commit()

    pdf_bytes = make_pdf()
    res_closed = client.post(
        f"/api/v1/vacancies/{v_id}/uploads",
        files=[("files", ("one.pdf", pdf_bytes, "application/pdf"))],
    )
    assert res_closed.status_code == 409
    assert res_closed.json()["error"]["code"] == "vacancy_closed"

    # 2. Open vacancy with unconfigured AI settings returns 409
    resp2 = client.post("/api/v1/vacancies", json={"title": "Open Role"})
    v2_id = resp2.json()["id"]

    with db_factory() as session:
        setting = session.get(AISetting, 1)
        setting.llm = None
        session.commit()

    res_unconfigured = client.post(
        f"/api/v1/vacancies/{v2_id}/uploads",
        files=[("files", ("one.pdf", pdf_bytes, "application/pdf"))],
    )
    assert res_unconfigured.status_code == 409
    assert res_unconfigured.json()["error"]["code"] == "ai_not_configured"


def test_concurrent_upload_retries_share_one_committed_batch(upload_case):
    from concurrent.futures import ThreadPoolExecutor

    c = upload_case
    endpoint = f"/api/v1/vacancies/{c.vacancy_id}/uploads"
    batch_id = str(uuid.uuid4())

    def upload():
        return c.client.post(
            endpoint,
            params={"batch_id": batch_id},
            files=[("files", ("retry.pdf", c.pdf_bytes, "application/pdf"))],
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = [task.result() for task in (executor.submit(upload), executor.submit(upload))]
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    history = c.client.get(endpoint).json()["items"]
    assert len(history) == 1
    assert history[0]["id"] == batch_id
    assert history[0]["receipts"] == first.json()["receipts"]
    assert history[0]["receipts"][0]["status"] == "accepted"

    with c.factory() as session:
        assert session.scalar(select(func.count(Candidate.id))) == 1
        assert session.scalar(select(func.count(Document.id))) == 1
