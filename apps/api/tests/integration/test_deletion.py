"""T022 integration tests: tombstone-first candidate deletion and crash safety."""

import datetime
import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db import get_session
from app.errors import AppError
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.main import create_app
from app.modules.applications.models import Application, ReviewAction
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.documents.storage import DocumentStore
from app.modules.evaluation.models import Evaluation
from app.modules.retrieval.models import AttributeEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.vacancies.models import CriteriaVersion, Vacancy
from tests.fixtures.synthetic_documents import make_pdf


@dataclass
class DeletionCase:
    first_id: UUID
    first_key: UUID
    second_id: UUID
    second_key: UUID
    second_bytes: bytes
    vacancy_id: UUID
    first_app_id: UUID
    first_pv_id: UUID
    first_eval_id: UUID
    client: TestClient
    factory: sessionmaker[Session]
    store: DocumentStore
    queue: Queue
    context: WorkerContext

    def run_cleanup_once(self) -> bool:
        return run_once(self.context, registry)

    def candidate_status(self, candidate_id: UUID) -> str | None:
        with self.factory() as session:
            cand = session.get(Candidate, candidate_id)
            return cand.status if cand is not None else None

    def document_count(self, candidate_id: UUID) -> int:
        with self.factory() as session:
            return (
                session.scalar(
                    select(func.count(Document.id)).where(Document.candidate_id == candidate_id)
                )
                or 0
            )


@pytest.fixture
def deletion_case(db_factory: sessionmaker[Session], tmp_path: Any, monkeypatch: Any) -> DeletionCase:
    docs_root = tmp_path / "documents"
    secrets_root = tmp_path / "secrets"
    current_settings = config.Settings(
        app_env="test",
        documents_root=docs_root,
        secrets_root=secrets_root,
    )
    monkeypatch.setattr(config, "settings", current_settings)

    store = DocumentStore(docs_root)
    queue = Queue(db_factory, registry)
    context = WorkerContext(factory=db_factory, queue=queue, document_store=store)

    app = create_app()

    def test_session():
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_session] = test_session

    first_id = uuid.uuid4()
    first_key = uuid.uuid4()
    second_id = uuid.uuid4()
    second_key = uuid.uuid4()
    vac_id = uuid.uuid4()
    app_id = uuid.uuid4()
    pv_id = uuid.uuid4()
    eval_id = uuid.uuid4()
    crit_id = uuid.uuid4()
    gen_id = uuid.uuid4()

    first_bytes = make_pdf("First candidate CV.")
    second_bytes = make_pdf("Second candidate CV.")

    # Write files to store
    (store.files_dir / str(first_key)).write_bytes(first_bytes)
    (store.files_dir / str(second_key)).write_bytes(second_bytes)

    with db_factory.begin() as session:
        # Embedding generation
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="test-hash",
            regeneration_nonce=0,
            identity={"provider": "mock"},
            dimension=2,
        )
        session.add(gen)

        # Vacancy and criteria
        vac = Vacancy(id=vac_id, title="Software Engineer", description="Build APIs", revision=1)
        session.add(vac)
        session.flush()

        crit = CriteriaVersion(
            id=crit_id,
            vacancy_id=vac.id,
            ordinal=1,
            status="approved",
            revision=1,
            criteria=[],
        )
        session.add(crit)
        session.flush()
        vac.active_criteria_version_id = crit.id

        # First candidate
        c1 = Candidate(id=first_id, display_name="Alice Smith", status="active", revision=1)
        session.add(c1)
        session.flush()

        d1 = Document(
            id=uuid.uuid4(),
            candidate_id=first_id,
            storage_key=first_key,
            safe_filename="alice_cv.pdf",
            media_type="application/pdf",
            sha256="testsha1",
            size_bytes=len(first_bytes),
            status="parsed",
        )
        session.add(d1)
        session.flush()

        sb1 = SourceBlock(
            id=uuid.uuid4(),
            document_id=d1.id,
            anchor="p1:b1",
            text="Alice CV text",
            ordinal=0,
        )
        session.add(sb1)

        pv1 = ProfileVersion(
            id=pv_id,
            candidate_id=first_id,
            document_id=d1.id,
            ordinal=1,
            revision=1,
            base_candidate_revision=1,
            status="draft",
            provenance={"provider": "mock"},
        )
        session.add(pv1)
        session.flush()

        pa1 = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=pv1.id,
            kind="skill",
            facts={"name": "Python"},
            evidence=[{"block_id": "p1:b1", "start": 0, "end": 8, "excerpt": "Python"}],
            claim_context={"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
            confirmed=True,
            scoreable=True,
        )
        session.add(pa1)
        session.flush()

        pv1.status = "approved"
        session.flush()
        c1.approved_profile_version_id = pv1.id

        pindex1 = ProfileIndex(
            profile_version_id=pv1.id,
            generation_id=gen.id,
            state="ready",
            expected_count=1,
        )
        session.add(pindex1)

        emb1 = AttributeEmbedding(
            attribute_id=pa1.id,
            profile_version_id=pv1.id,
            embedding_generation_id=gen.id,
            embedding=[0.1, 0.2],
        )
        session.add(emb1)

        app1 = Application(
            id=app_id,
            vacancy_id=vac.id,
            candidate_id=first_id,
            revision=1,
            desired_input_revision=1,
        )
        session.add(app1)
        session.flush()

        ev1 = Evaluation(
            id=eval_id,
            application_id=app1.id,
            profile_version_id=pv1.id,
            criteria_version_id=crit.id,
            embedding_generation_id=gen.id,
            fingerprint="fp-c1",
            compatibility_key={
                "vacancy_id": str(vac.id),
                "criteria_version_id": str(crit.id),
                "embedding_generation_id": str(gen.id),
                "rule_version": "v1",
                "scoring_version": "v1",
            },
            as_of_date=datetime.date(2025, 1, 1),
            inputs={},
            results={},
            metrics={"demonstrated_match": "90.00"},
        )
        session.add(ev1)
        session.flush()
        app1.current_evaluation_id = ev1.id

        rev1 = ReviewAction(
            id=uuid.uuid4(),
            application_id=app1.id,
            shortlisted=True,
            note="Strong candidate",
            reason="Good experience",
        )
        session.add(rev1)

        # Dependent queued job for candidate 1
        j_extract = Job(
            id=uuid.uuid4(),
            kind="document.extract",
            payload={"candidate_id": str(first_id), "document_id": str(d1.id)},
            candidate_id=first_id,
            idempotency_key=f"extract-{d1.id}",
            status="queued",
            attempt=0,
            available_at=datetime.datetime.now(datetime.UTC),
        )
        session.add(j_extract)

        # Second candidate
        c2 = Candidate(id=second_id, display_name="Bob Jones", status="active", revision=1)
        session.add(c2)
        session.flush()

        d2 = Document(
            id=uuid.uuid4(),
            candidate_id=second_id,
            storage_key=second_key,
            safe_filename="bob_cv.pdf",
            media_type="application/pdf",
            sha256="testsha2",
            size_bytes=len(second_bytes),
            status="parsed",
        )
        session.add(d2)
        session.flush()

        pv2 = ProfileVersion(
            id=uuid.uuid4(),
            candidate_id=second_id,
            document_id=d2.id,
            ordinal=1,
            revision=1,
            base_candidate_revision=1,
            status="approved",
            provenance={"provider": "mock"},
        )
        session.add(pv2)
        session.flush()
        c2.approved_profile_version_id = pv2.id

        app2 = Application(
            id=uuid.uuid4(),
            vacancy_id=vac.id,
            candidate_id=second_id,
            revision=1,
        )
        session.add(app2)

    with TestClient(app) as client:
        return DeletionCase(
            first_id=first_id,
            first_key=first_key,
            second_id=second_id,
            second_key=second_key,
            second_bytes=second_bytes,
            vacancy_id=vac_id,
            first_app_id=app_id,
            first_pv_id=pv_id,
            first_eval_id=eval_id,
            client=client,
            factory=db_factory,
            store=store,
            queue=queue,
            context=context,
        )


def test_unlink_failure_preserves_tombstone_and_metadata(
    deletion_case: DeletionCase, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = deletion_case
    response = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    def denied(key: Any) -> None:
        raise PermissionError("synthetic failure")

    monkeypatch.setattr(c.store, "unlink", denied)
    c.run_cleanup_once()
    assert c.client.get(f"/api/v1/candidates/{c.first_id}").status_code == 404
    assert c.candidate_status(c.first_id) == "deleting"
    assert c.document_count(c.first_id) > 0
    assert c.client.get(f"/api/v1/jobs/{job_id}").status_code == 200
    assert c.store.open(c.second_key).read() == c.second_bytes


def test_successful_deletion_cascades_after_all_files_unlinked(deletion_case: DeletionCase) -> None:
    c = deletion_case
    response = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    ran = c.run_cleanup_once()
    assert ran is True

    # 1. Physical document file must be gone
    assert (c.store.files_dir / str(c.first_key)).exists() is False

    # 2. Candidate row must be deleted from DB
    assert c.candidate_status(c.first_id) is None
    assert c.document_count(c.first_id) == 0

    # 3. Cleanup job is succeeded with {"deleted": True}
    job_resp = c.client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    job_data = job_resp.json()
    assert job_data["status"] == "succeeded"
    assert job_data["result"] == {"deleted": True}

    # 4. Subsequent DELETE yields 404
    assert c.client.delete(f"/api/v1/candidates/{c.first_id}").status_code == 404

    # 5. Candidate 2 is untouched
    assert c.candidate_status(c.second_id) == "active"
    assert (c.store.files_dir / str(c.second_key)).exists() is True


def test_repeated_delete_returns_existing_job(deletion_case: DeletionCase) -> None:
    c = deletion_case
    r1 = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert r1.status_code == 202
    job_id_1 = r1.json()["job_id"]

    r2 = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert r2.status_code == 202
    job_id_2 = r2.json()["job_id"]

    assert job_id_1 == job_id_2


def test_indirect_routes_hide_tombstoned_candidate(deletion_case: DeletionCase) -> None:
    c = deletion_case
    c.client.delete(f"/api/v1/candidates/{c.first_id}")

    # Direct GET returns 404
    assert c.client.get(f"/api/v1/candidates/{c.first_id}").status_code == 404

    # List candidates does not include deleting candidate
    list_resp = c.client.get("/api/v1/candidates")
    assert list_resp.status_code == 200
    candidate_ids = [item["id"] for item in list_resp.json()["items"]]
    assert str(c.first_id) not in candidate_ids
    assert str(c.second_id) in candidate_ids

    # Candidate profile returns 404
    assert c.client.get(f"/api/v1/candidates/{c.first_id}/profile").status_code == 404

    # Evaluation returns 404
    assert c.client.get(f"/api/v1/evaluations/{c.first_eval_id}").status_code == 404


def test_unlink_missing_file_succeeds(deletion_case: DeletionCase) -> None:
    c = deletion_case
    # Remove file from disk before deletion
    (c.store.files_dir / str(c.first_key)).unlink()

    response = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    ran = c.run_cleanup_once()
    assert ran is True

    # Candidate row deleted, cleanup job succeeded
    assert c.candidate_status(c.first_id) is None
    assert c.document_count(c.first_id) == 0
    job_resp = c.client.get(f"/api/v1/jobs/{job_id}")
    assert job_resp.status_code == 200
    assert job_resp.json()["status"] == "succeeded"


def test_unsafe_storage_key_rejected(deletion_case: DeletionCase) -> None:
    c = deletion_case
    with pytest.raises(AppError) as exc_info:
        c.store.unlink("../secret")
    assert exc_info.value.code == "invalid_file"

    with pytest.raises(AppError) as exc_info:
        c.store.unlink("/etc/shadow")
    assert exc_info.value.code == "invalid_file"


def test_other_jobs_redacted_and_cancelled_after_deletion(deletion_case: DeletionCase) -> None:
    c = deletion_case
    response = c.client.delete(f"/api/v1/candidates/{c.first_id}")
    assert response.status_code == 202
    job_id = response.json()["job_id"]

    c.run_cleanup_once()

    # Query all jobs for candidate 1
    with c.factory() as session:
        cand_jobs = session.scalars(
            select(Job).where(Job.candidate_id == c.first_id)
        ).all()
        for j in cand_jobs:
            if j.id == UUID(job_id):
                assert j.status == "succeeded"
                assert j.result == {"deleted": True}
            else:
                assert j.status == "cancelled"
                assert j.payload == {"redacted": True}

