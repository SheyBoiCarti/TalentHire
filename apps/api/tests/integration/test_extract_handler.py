"""T010 integration tests for document extraction worker handler, DB constraints, and immutability triggers."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.integrations.ai.llm import HTTPProvider
from app.integrations.ai.transport import Transport
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.documents.storage import DocumentStore
from app.modules.settings.models import AISetting
from tests.fixtures.synthetic_documents import make_docx, make_pdf


@dataclass
class UploadCase:
    client: Any
    vacancy_id: str
    roots: Path
    factory: sessionmaker[Session]
    pdf_bytes: bytes
    docx_bytes: bytes


@pytest.fixture
def extract_case(client, db_factory):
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


def _mock_llm_factory(extracted_payload: dict[str, Any]):
    """Build a provider factory that mocks OpenAI responses via MockTransport."""
    def factory(cfg: Any, key: Any) -> HTTPProvider:
        def handler(request: httpx.Request) -> httpx.Response:
            content = json.dumps(extracted_payload)
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": content}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 20},
                },
            )
        return HTTPProvider(cfg, Transport(cfg, key, transport=httpx.MockTransport(handler)))
    return factory


def test_real_upload_and_worker_run_once_inserts_draft_atomically(extract_case):
    c = extract_case

    # 1. Real upload of PDF
    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[
            ("files", ("resume.pdf", c.pdf_bytes, "application/pdf")),
        ],
    )
    assert response.status_code == 202
    receipt = response.json()["receipts"][0]
    assert receipt["status"] == "accepted"
    job_id = uuid.UUID(receipt["job_id"])
    candidate_id = uuid.UUID(receipt["candidate_id"])
    document_id = uuid.UUID(receipt["document_id"])

    # Verify initial candidate display name
    with c.factory() as session:
        initial_cand = session.get(Candidate, candidate_id)
        assert initial_cand is not None
        original_display_name = initial_cand.display_name

    # 2. Worker execution with MockTransport returning structured extraction
    llm_output = {
        "suggested_display_name": "Suggested Alice",
        "attributes": [
            {
                "kind": "skill",
                "facts": {"name": "SQL"},
                "evidence": [{"block_id": "pdf:p1:b1", "start": 6, "end": 9, "excerpt": "SQL"}],
                "claim_context": {
                    "claim_type": "self_reported_claim",
                    "responsibility": "individual",
                    "negated": False,
                },
            }
        ],
    }

    store = DocumentStore(c.roots)
    queue = Queue(factory=c.factory, registry=registry)
    ctx = WorkerContext(
        factory=c.factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory(llm_output),
    )

    attempted = run_once(ctx, registry)
    assert attempted is True

    # 3. Verify Job status via API
    job_resp = c.client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    job_data = job_resp.json()
    assert job_data["status"] == "succeeded"
    profile_version_id = uuid.UUID(job_data["result"]["profile_version_id"])

    # 4. Verify DB state atomically inserted
    with c.factory() as session:
        # ProfileVersion
        pv = session.get(ProfileVersion, profile_version_id)
        assert pv is not None
        assert pv.status == "draft"
        assert pv.candidate_id == candidate_id
        assert pv.document_id == document_id
        assert pv.ordinal == 1
        assert pv.pending_display_name == "Suggested Alice"
        assert pv.extraction_job_id == job_id
        assert pv.base_approved_profile_id is None
        assert pv.provenance["provider"] == "openai"

        # Attributes
        attrs = session.execute(
            select(ProfileAttribute).where(ProfileAttribute.profile_version_id == pv.id)
        ).scalars().all()
        assert len(attrs) == 1
        assert attrs[0].kind == "skill"
        assert attrs[0].facts["name"] == "SQL"
        assert attrs[0].scoreable is True
        assert attrs[0].confirmed is False

        # Document
        doc = session.get(Document, document_id)
        assert doc is not None
        assert doc.status == "parsed"

        # Source blocks inserted
        blocks = session.execute(
            select(SourceBlock).where(SourceBlock.document_id == document_id)
        ).scalars().all()
        assert len(blocks) >= 1
        assert any(b.anchor == "pdf:p1:b1" and "SQL" in b.text for b in blocks)

        # Candidate display name was NOT overwritten
        cand = session.get(Candidate, candidate_id)
        assert cand is not None
        assert cand.display_name == original_display_name
        assert cand.display_name != "Suggested Alice"


def test_extraction_job_id_unique_prevents_duplicate_drafts_on_retry(extract_case):
    c = extract_case

    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("resume.pdf", c.pdf_bytes, "application/pdf"))],
    )
    receipt = response.json()["receipts"][0]
    candidate_id = uuid.UUID(receipt["candidate_id"])

    llm_output = {
        "suggested_display_name": "Suggested Alice",
        "attributes": [
            {
                "kind": "skill",
                "facts": {"name": "SQL"},
                "evidence": [{"block_id": "pdf:p1:b1", "start": 6, "end": 9, "excerpt": "SQL"}],
            }
        ],
    }

    store = DocumentStore(c.roots)
    queue = Queue(factory=c.factory, registry=registry)
    ctx = WorkerContext(
        factory=c.factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory(llm_output),
    )

    # First run succeeds
    run_once(ctx, registry)

    with c.factory() as session:
        count_first = session.execute(
            select(func.count(ProfileVersion.id)).where(ProfileVersion.candidate_id == candidate_id)
        ).scalar_one()
        assert count_first == 1

    # Second dispatch with no pending jobs returns False
    second_attempt = run_once(ctx, registry)
    assert second_attempt is False

    with c.factory() as session:
        count_after = session.execute(
            select(func.count(ProfileVersion.id)).where(ProfileVersion.candidate_id == candidate_id)
        ).scalar_one()
        assert count_after == 1


def test_stale_llm_revision_cancels_job(extract_case):
    c = extract_case

    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("resume.pdf", c.pdf_bytes, "application/pdf"))],
    )
    receipt = response.json()["receipts"][0]
    job_id = uuid.UUID(receipt["job_id"])
    candidate_id = uuid.UUID(receipt["candidate_id"])

    # Bump LLM revision in DB so job becomes stale
    with c.factory.begin() as session:
        setting = session.get(AISetting, 1)
        setting.llm_revision = 2

    store = DocumentStore(c.roots)
    queue = Queue(factory=c.factory, registry=registry)
    ctx = WorkerContext(
        factory=c.factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory({}),
    )

    # Worker runs and encounters stale revision
    run_once(ctx, registry)

    job_resp = c.client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.json()["status"] == "cancelled"
    assert job_resp.json()["safe_error"] == "stale_revision"

    # No profile version created
    with c.factory() as session:
        count = session.execute(
            select(func.count(ProfileVersion.id)).where(ProfileVersion.candidate_id == candidate_id)
        ).scalar_one()
        assert count == 0


def test_direct_sql_edit_of_approved_profile_or_attributes_rejected_by_triggers(extract_case):
    c = extract_case

    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("resume.pdf", c.pdf_bytes, "application/pdf"))],
    )
    receipt = response.json()["receipts"][0]
    candidate_id = uuid.UUID(receipt["candidate_id"])

    llm_output = {
        "suggested_display_name": "Suggested Alice",
        "attributes": [
            {
                "kind": "skill",
                "facts": {"name": "SQL"},
                "evidence": [{"block_id": "pdf:p1:b1", "start": 6, "end": 9, "excerpt": "SQL"}],
            }
        ],
    }

    store = DocumentStore(c.roots)
    queue = Queue(factory=c.factory, registry=registry)
    ctx = WorkerContext(
        factory=c.factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory(llm_output),
    )
    run_once(ctx, registry)

    # Approve the profile draft
    with c.factory.begin() as session:
        pv = session.execute(
            select(ProfileVersion).where(ProfileVersion.candidate_id == candidate_id)
        ).scalar_one()
        pv_id = pv.id
        pv.status = "approved"

    # 1. UPDATE on approved profile_versions is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("UPDATE profile_versions SET pending_display_name = 'Hacked' WHERE id = :id"),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # 2. DELETE on approved profile_versions when candidate is active is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("DELETE FROM profile_versions WHERE id = :id"),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # 3. Setting app.cleanup_candidate_id without candidate deleting is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text(f"SET LOCAL app.cleanup_candidate_id = '{candidate_id}'")
            )
            session.execute(
                text("DELETE FROM profile_versions WHERE id = :id"),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # 4. UPDATE on attributes belonging to approved profile is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("UPDATE attributes SET scoreable = false WHERE profile_version_id = :id"),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved attributes are immutable" in str(exc_info.value)

    # 5. INSERT into attributes for approved profile is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text(
                    "INSERT INTO attributes (id, profile_version_id, kind, facts, evidence, claim_context) "
                    "VALUES (gen_random_uuid(), :id, 'skill', '{\"name\": \"Rust\"}'::jsonb, '[]'::jsonb, '{}'::jsonb)"
                ),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved attributes are immutable" in str(exc_info.value)

    # 6. DELETE on attributes for approved profile is rejected
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("DELETE FROM attributes WHERE profile_version_id = :id"),
                {"id": pv_id},
            )
            session.flush()
        assert "Approved attributes are immutable" in str(exc_info.value)

    # 7. Relational cascade deletion requires candidate status='deleting' AND app.cleanup_candidate_id match
    with c.factory.begin() as session:
        cand = session.get(Candidate, candidate_id)
        cand.status = "deleting"

    # 7a. Deletion without app.cleanup_candidate_id fails
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("DELETE FROM candidates WHERE id = :id"),
                {"id": candidate_id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # 7b. Deletion with mismatched app.cleanup_candidate_id fails
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text(f"SET LOCAL app.cleanup_candidate_id = '{uuid.uuid4()}'")
            )
            session.execute(
                text("DELETE FROM candidates WHERE id = :id"),
                {"id": candidate_id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # 7c. Deletion with correct app.cleanup_candidate_id succeeds
    with c.factory.begin() as session:
        session.execute(text(f"SET LOCAL app.cleanup_candidate_id = '{candidate_id}'"))
        session.execute(
            text("DELETE FROM candidates WHERE id = :id"),
            {"id": candidate_id},
        )

    # Confirm candidate and child rows cascaded
    with c.factory() as session:
        assert session.get(Candidate, candidate_id) is None
        assert session.get(ProfileVersion, pv_id) is None


def test_tombstoned_candidate_cancels_job(extract_case):
    c = extract_case

    response = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/uploads",
        files=[("files", ("resume.pdf", c.pdf_bytes, "application/pdf"))],
    )
    receipt = response.json()["receipts"][0]
    job_id = uuid.UUID(receipt["job_id"])
    candidate_id = uuid.UUID(receipt["candidate_id"])

    # Tombstone candidate before worker execution
    with c.factory.begin() as session:
        cand = session.get(Candidate, candidate_id)
        assert cand is not None
        cand.status = "deleting"

    store = DocumentStore(c.roots)
    queue = Queue(factory=c.factory, registry=registry)
    ctx = WorkerContext(
        factory=c.factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory({}),
    )

    # Worker runs and encounters deleting candidate
    run_once(ctx, registry)

    job_resp = c.client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.json()["status"] == "cancelled"
    assert job_resp.json()["safe_error"] == "candidate_deleting"

    # No profile version created
    with c.factory() as session:
        count = session.execute(
            select(func.count(ProfileVersion.id)).where(ProfileVersion.candidate_id == candidate_id)
        ).scalar_one()
        assert count == 0

