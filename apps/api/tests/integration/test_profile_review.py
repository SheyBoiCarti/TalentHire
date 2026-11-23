"""T011 integration tests for profile review, correction, and immutable approval."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.errors import AppError
from app.integrations.ai.llm import HTTPProvider
from app.integrations.ai.transport import Transport
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_schemas import (
    ReviewedAttributeInput,
)
from app.modules.candidates.profile_service import ProfileService
from app.modules.documents.schema import ClaimContext, EvidenceSpan
from app.modules.documents.storage import DocumentStore
from app.modules.settings.models import AISetting
from tests.fixtures.synthetic_documents import make_pdf


def _mock_llm_factory(extracted_payload: dict[str, Any]):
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


@dataclass
class ProfileCase:
    service: ProfileService
    profile_id: uuid.UUID
    revision: int
    attributes: list[ReviewedAttributeInput]
    candidate_id: uuid.UUID
    vacancy_id: str
    factory: sessionmaker[Session]
    client: Any


@pytest.fixture
def profile_case(client, db_factory) -> ProfileCase:
    # 1. Create open vacancy
    resp = client.post("/api/v1/vacancies", json={"title": "Data Platform Engineer"})
    assert resp.status_code == 201, resp.text
    vacancy_id = resp.json()["id"]

    # 2. Configure AI settings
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

    # 3. PDF with text "Built SQL reports."
    pdf_bytes = make_pdf("Built SQL reports.")
    response = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads",
        files=[("files", ("resume.pdf", pdf_bytes, "application/pdf"))],
    )
    assert response.status_code == 202
    receipt = response.json()["receipts"][0]
    assert receipt["status"] == "accepted"
    job_id = uuid.UUID(receipt["job_id"])
    candidate_id = uuid.UUID(receipt["candidate_id"])

    # 4. Run worker to extract profile
    llm_output = {
        "suggested_display_name": "Alice Candidate",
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

    store = DocumentStore(config.settings.documents_root)
    queue = Queue(factory=db_factory, registry=registry)
    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        document_store=store,
        provider_factory=_mock_llm_factory(llm_output),
    )
    run_once(ctx, registry)

    job_resp = client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    assert job_resp.json()["status"] == "succeeded"
    profile_version_id = uuid.UUID(job_resp.json()["result"]["profile_version_id"])

    service = ProfileService(db_factory)
    initial_profile = service.get(profile_version_id)

    attributes = [
        ReviewedAttributeInput(
            kind=attr.kind,
            facts=attr.facts,
            evidence=attr.evidence,
            claim_context=attr.claim_context,
            confirmed=attr.confirmed,
        )
        for attr in initial_profile.attributes
    ]

    return ProfileCase(
        service=service,
        profile_id=profile_version_id,
        revision=initial_profile.revision,
        attributes=attributes,
        candidate_id=candidate_id,
        vacancy_id=vacancy_id,
        factory=db_factory,
        client=client,
    )


def test_stale_draft_cannot_replace_newer_approval(profile_case: ProfileCase):
    c = profile_case
    a = c.service.correct(
        c.profile_id,
        expected_revision=c.revision,
        reason="Synthetic correction",
        attributes=c.attributes,
        display_name=None,
    )
    b = c.service.correct(
        c.profile_id,
        expected_revision=c.revision,
        reason="Second independent correction",
        attributes=c.attributes,
        display_name=None,
    )
    c.service.approve(b.id, expected_revision=b.revision)

    with pytest.raises(AppError) as error:
        c.service.approve(a.id, expected_revision=a.revision)
    assert error.value.code == "stale_revision"


def test_correct_draft_copies_attributes_with_new_ordinal_and_validates_evidence(
    profile_case: ProfileCase,
):
    c = profile_case
    corrected = c.service.correct(
        c.profile_id,
        expected_revision=c.revision,
        reason="Updated candidate display name and confirmed skill",
        attributes=c.attributes,
        display_name="Alice Smith",
    )
    assert corrected.ordinal == 2
    assert corrected.revision == 0
    assert corrected.status == "draft"
    assert corrected.pending_display_name == "Alice Smith"
    assert (
        corrected.provenance.get("correction_reason")
        == "Updated candidate display name and confirmed skill"
    )
    assert len(corrected.attributes) == 1
    assert corrected.attributes[0].scoreable is True

    # Cross-document/invalid evidence span rejected
    invalid_attr = ReviewedAttributeInput(
        kind="skill",
        facts={"name": "Python"},
        evidence=[EvidenceSpan(block_id="nonexistent:block", start=0, end=6, excerpt="Python")],
        claim_context=ClaimContext(),
        confirmed=True,
    )
    with pytest.raises(AppError) as exc_info:
        c.service.correct(
            corrected.id,
            expected_revision=corrected.revision,
            reason="Invalid block evidence",
            attributes=[invalid_attr],
        )
    assert exc_info.value.code == "invalid_evidence"
    assert exc_info.value.status == 422


def test_recruiter_toggle_confirmed_true_without_valid_evidence_remains_scoreable_false(
    profile_case: ProfileCase,
):
    c = profile_case
    # Unscoreable attribute: missing evidence
    unsupported_attr = ReviewedAttributeInput(
        kind="skill",
        facts={"name": "Kubernetes"},
        evidence=[],
        claim_context=ClaimContext(),
        confirmed=True,
    )
    corrected = c.service.correct(
        c.profile_id,
        expected_revision=c.revision,
        reason="Recruiter manual claim without CV evidence",
        attributes=[unsupported_attr],
    )
    assert len(corrected.attributes) == 1
    attr = corrected.attributes[0]
    assert attr.confirmed is True
    assert attr.scoreable is False
    assert attr.unscoreable_reason == "missing_evidence"


def test_approval_updates_candidate_and_invalidates_applications(
    profile_case: ProfileCase,
):
    c = profile_case
    # 1. Attach candidate to vacancy (creating an application)
    attach_resp = c.client.post(
        f"/api/v1/vacancies/{c.vacancy_id}/applications",
        json={"candidate_id": str(c.candidate_id)},
    )
    assert attach_resp.status_code in (200, 201)
    app_id = uuid.UUID(attach_resp.json()["id"])

    # 2. Correct draft with display name
    corrected = c.service.correct(
        c.profile_id,
        expected_revision=c.revision,
        reason="Approving candidate profile",
        attributes=c.attributes,
        display_name="Alice Approved",
    )

    # 3. Approve corrected draft
    approved = c.service.approve(corrected.id, expected_revision=corrected.revision)
    assert approved.status == "approved"
    assert approved.id == corrected.id

    # 4. Verify candidate fields and revision
    with c.factory() as session:
        cand = session.get(Candidate, c.candidate_id)
        assert cand is not None
        assert cand.approved_profile_version_id == approved.id
        assert cand.display_name == "Alice Approved"
        assert cand.revision == 1

        # Verify application invalidation
        app = session.get(Application, app_id)
        assert app is not None
        assert app.current_evaluation_id is None
        assert app.desired_input_revision == 1
        assert app.revision == 1


def test_direct_sql_edit_of_approved_profile_attributes_rejected(
    profile_case: ProfileCase,
):
    c = profile_case
    approved = c.service.approve(c.profile_id, expected_revision=c.revision)
    assert approved.status == "approved"

    # Attempt direct SQL UPDATE on approved profile_versions
    with c.factory() as session:
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("UPDATE profile_versions SET pending_display_name = 'Hacked' WHERE id = :id"),
                {"id": approved.id},
            )
            session.flush()
        assert "Approved profiles are immutable" in str(exc_info.value)

    # Attempt direct SQL UPDATE on attributes of approved profile
    with c.factory() as session:
        attr_id = approved.attributes[0].id
        with pytest.raises(DBAPIError) as exc_info:
            session.execute(
                text("UPDATE attributes SET confirmed = true WHERE id = :id"),
                {"id": attr_id},
            )
            session.flush()
        assert "Approved attributes are immutable" in str(exc_info.value)


def test_404_when_candidate_is_tombstoned_or_missing(profile_case: ProfileCase):
    c = profile_case

    # Nonexistent profile
    missing_id = uuid.uuid4()
    with pytest.raises(AppError) as exc_info:
        c.service.get(missing_id)
    assert exc_info.value.status == 404

    resp = c.client.get(f"/api/v1/profiles/{missing_id}")
    assert resp.status_code == 404

    # Tombstone candidate (status='deleting')
    with c.factory.begin() as session:
        cand = session.get(Candidate, c.candidate_id)
        assert cand is not None
        cand.status = "deleting"

    # ProfileService operations fail with 404
    with pytest.raises(AppError) as exc_info:
        c.service.get(c.profile_id)
    assert exc_info.value.status == 404

    with pytest.raises(AppError) as exc_info:
        c.service.correct(
            c.profile_id,
            expected_revision=c.revision,
            reason="Correction on tombstoned candidate",
            attributes=c.attributes,
        )
    assert exc_info.value.status == 404

    with pytest.raises(AppError) as exc_info:
        c.service.approve(c.profile_id, expected_revision=c.revision)
    assert exc_info.value.status == 404

    # HTTP routes also return 404
    resp = c.client.get(f"/api/v1/profiles/{c.profile_id}")
    assert resp.status_code == 404


def test_review_approved_profile_repairs_unique_quote_offsets(profile_case: ProfileCase):
    c = profile_case
    approved = c.service.approve(c.profile_id, expected_revision=c.revision)
    claim = c.attributes[0]
    span = claim.evidence[0].model_copy(update={"start": 9999, "end": 10001})

    corrected = c.service.correct(
        approved.id,
        expected_revision=approved.revision,
        reason="Verified exact source quote",
        attributes=[claim.model_copy(update={"evidence": [span], "confirmed": True})],
    )

    assert corrected.status == "draft"
    assert corrected.base_approved_profile_id == approved.id
    assert corrected.attributes[0].evidence == claim.evidence
    assert corrected.attributes[0].confirmed
    assert corrected.attributes[0].scoreable
    assert c.service.get(approved.id) == approved
