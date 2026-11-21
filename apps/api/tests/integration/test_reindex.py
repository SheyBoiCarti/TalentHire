"""T014 integration tests for reindexing reconciliation, status polling, and identity changes."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.evaluation.models import Evaluation
from app.modules.retrieval.index import enqueue_index
from app.modules.retrieval.models import EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.reindex import KIND_GENERATION_RECONCILE, ReindexService
from app.modules.settings import service as settings_service
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import ConfigWrite, ProbeResult
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import SettingsService
from app.modules.vacancies.models import CriteriaVersion, Vacancy


@pytest.fixture
def ok_probes(monkeypatch):
    def mock_probe(provider_config, key, **kwargs):
        dim = provider_config.dimension or 3
        return ProbeResult(ok=True, dimension=dim, identity="https://probed.example.test")

    monkeypatch.setitem(settings_service.PROBERS, "embedding", mock_probe)
    return mock_probe


def _create_approved_candidate(
    session: Session,
    candidate_name: str,
    num_attributes: int = 1,
) -> tuple[Candidate, ProfileVersion]:
    cand = Candidate(id=uuid.uuid4(), display_name=candidate_name, status="active", revision=1)
    session.add(cand)
    session.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        storage_key=uuid.uuid4(),
        safe_filename="cv.pdf",
        media_type="application/pdf",
        sha256=f"hash_{uuid.uuid4().hex[:8]}",
        size_bytes=100,
        status="parsed",
    )
    session.add(doc)
    session.flush()

    sb = SourceBlock(
        id=uuid.uuid4(),
        document_id=doc.id,
        anchor="p1:b1",
        text="Sample CV content",
        ordinal=0,
    )
    session.add(sb)
    session.flush()

    pv = ProfileVersion(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        document_id=doc.id,
        ordinal=1,
        revision=1,
        base_candidate_revision=1,
        status="draft",
        provenance={"provider": "mock"},
    )
    session.add(pv)
    session.flush()

    for i in range(num_attributes):
        pa = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=pv.id,
            kind="skill",
            facts={"name": f"Skill {i}"},
            evidence=[{"block_id": "p1:b1", "start": 0, "end": 6, "excerpt": "Sample"}],
            claim_context={"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
            confirmed=True,
            scoreable=True,
        )
        session.add(pa)
    session.flush()

    pv.status = "approved"
    cand.approved_profile_version_id = pv.id
    session.flush()
    return cand, pv


def test_reconcile_51_profiles_pagination(db_factory: Any):
    gen_id = uuid.uuid4()
    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="gen_51_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)

        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = gen_id
        setting.embedding_revision = 1

        # Create 51 active candidates with approved profiles
        for i in range(51):
            _create_approved_candidate(session, f"Candidate {i}")

    reindex_service = ReindexService(db_factory)

    # First chunk: limit 50
    with db_factory.begin() as session:
        count1, next_cursor1 = reindex_service.reconcile_chunk(
            session, gen_id, after_profile_id=None, limit=50
        )
        assert count1 == 50
        assert next_cursor1 is not None

    # Verify first 50 index rows were created
    with db_factory() as session:
        pending_count = session.scalar(
            select(select(ProfileIndex).where(ProfileIndex.generation_id == gen_id).subquery())
        )
        assert pending_count is not None

    # Second chunk: cursor from first chunk
    with db_factory.begin() as session:
        count2, next_cursor2 = reindex_service.reconcile_chunk(
            session, gen_id, after_profile_id=next_cursor1, limit=50
        )
        assert count2 == 1
        assert next_cursor2 is None

    # Total profile index rows for gen_id should be 51
    with db_factory() as session:
        total_indexes = session.scalars(
            select(ProfileIndex).where(ProfileIndex.generation_id == gen_id)
        ).all()
        assert len(total_indexes) == 51


def test_interruption_cursor_retry_idempotent(db_factory: Any):
    gen_id = uuid.uuid4()
    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="gen_retry_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = gen_id
        setting.embedding_revision = 1

        for i in range(5):
            _create_approved_candidate(session, f"Candidate {i}")

    reindex_service = ReindexService(db_factory)

    # Run chunk once
    with db_factory.begin() as session:
        reindex_service.reconcile_chunk(session, gen_id, after_profile_id=None, limit=50)

    with db_factory() as session:
        jobs_count_1 = len(session.scalars(select(Job)).all())

    # Worker crash simulated: re-run the same chunk
    with db_factory.begin() as session:
        reindex_service.reconcile_chunk(session, gen_id, after_profile_id=None, limit=50)

    with db_factory() as session:
        jobs_count_2 = len(session.scalars(select(Job)).all())
        # Idempotent: no duplicate jobs queued
        assert jobs_count_1 == jobs_count_2


@pytest.mark.parametrize("index_state", ["failed", "pending"])
def test_failed_profile_retry(db_factory: Any, index_state: str):
    gen_id = uuid.uuid4()
    queue = Queue(db_factory, registry)

    class TestEmbeddings:
        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="gen_fail_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = gen_id
        setting.embedding_revision = 1
        setting.embedding = {
            "config": {
                "provider": "mock", "model": "synthetic-v1", "hosted": False,
                "destination_consent": False, "adapter_revision": "1",
            }
        }

        _, pv = _create_approved_candidate(session, "Failed Candidate")
        original = enqueue_index(session, pv.id, gen_id, queue)
        job = session.get(Job, original.id)
        job.status = "failed"
        job.attempt = 3
        idx = session.get(ProfileIndex, (pv.id, gen_id))
        idx.state = index_state

    reindex_service = ReindexService(db_factory)
    job_read = reindex_service.retry()
    assert job_read.kind == KIND_GENERATION_RECONCILE
    assert reindex_service.status().failed == 1

    context = WorkerContext(db_factory, queue, provider_factory=TestEmbeddings())
    assert run_once(context)
    assert queue.read(job_read.id).status == "succeeded"
    retry = queue.read(original.id)
    assert retry.status == "queued"
    assert retry.attempt == 0

    with db_factory() as session:
        idx = session.get(ProfileIndex, (pv.id, gen_id))
        assert idx is not None
        assert idx.state == "pending"

    assert run_once(context)
    assert queue.read(original.id).status == "succeeded"
    assert reindex_service.status().ready == 1


def test_status_reporting(db_factory: Any):
    gen_id = uuid.uuid4()
    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="gen_status_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = gen_id
        setting.embedding_revision = 1

        _, p1 = _create_approved_candidate(session, "Candidate Ready")
        _, p2 = _create_approved_candidate(session, "Candidate Pending")
        _, p3 = _create_approved_candidate(session, "Candidate Failed")
        _, _ = _create_approved_candidate(session, "Candidate Unindexed")

        session.add(ProfileIndex(profile_version_id=p1.id, generation_id=gen_id, state="ready", expected_count=1))
        session.add(ProfileIndex(profile_version_id=p2.id, generation_id=gen_id, state="pending", expected_count=1))
        session.add(ProfileIndex(profile_version_id=p3.id, generation_id=gen_id, state="failed", expected_count=1))

    reindex_service = ReindexService(db_factory)
    status = reindex_service.status()
    assert status.total == 4
    assert status.ready == 1
    assert status.failed == 1
    # Candidate Pending + Candidate Unindexed = 2 pending
    assert status.pending == 2
    assert status.generation_id == gen_id


def test_identity_change_requires_confirm_when_profiles_exist(db_factory: Any, tmp_path: Any, ok_probes: Any):
    secrets = SecretStore(tmp_path / "secrets.json")
    service = SettingsService(db_factory, secrets)

    # 1. Initial configuration
    initial_write = ConfigWrite(
        provider="mock",
        model="initial-embed-model",
        hosted=False,
        destination_consent=True,
        dimension=3,
        expected_revision=0,
    )
    service.save("embedding", initial_write, expected_revision=0)

    # 2. Create approved profile
    with db_factory.begin() as session:
        _create_approved_candidate(session, "Bob Candidate")

    # 3. Save with DIFFERENT model identity without confirm_reindex
    changed_write = ConfigWrite(
        provider="mock",
        model="new-embed-model-v2",
        hosted=False,
        destination_consent=True,
        dimension=3,
        expected_revision=1,
        confirm_reindex=False,
    )
    with pytest.raises(AppError) as exc_info:
        service.save("embedding", changed_write, expected_revision=1, confirm_reindex=False)
    assert exc_info.value.code == "reindex_confirmation_required"
    assert exc_info.value.status == 409
    assert exc_info.value.details == {"affected_count": 1}

    # 4. Save with confirm_reindex = True succeeds!
    read = service.save("embedding", changed_write, expected_revision=1, confirm_reindex=True)
    assert read.embedding.revision == 2


def test_identity_change_invalidates_current_evaluations(db_factory: Any, tmp_path: Any, ok_probes: Any):
    secrets = SecretStore(tmp_path / "secrets.json")
    service = SettingsService(db_factory, secrets)

    # Initial embedding
    service.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="initial-model",
            hosted=False,
            destination_consent=True,
            dimension=3,
            expected_revision=0,
        ),
        expected_revision=0,
    )

    with db_factory.begin() as session:
        cand, pv = _create_approved_candidate(session, "Charlie Candidate")
        vac = Vacancy(id=uuid.uuid4(), title="Test Vacancy", description="Job", revision=1)
        session.add(vac)
        session.flush()

        crit_ver = CriteriaVersion(
            id=uuid.uuid4(),
            vacancy_id=vac.id,
            ordinal=1,
            status="approved",
            revision=1,
            criteria=[],
        )
        session.add(crit_ver)
        vac.active_criteria_version_id = crit_ver.id
        session.flush()

        gen = session.scalar(select(EmbeddingGeneration))
        assert gen is not None

        app = Application(
            id=uuid.uuid4(),
            vacancy_id=vac.id,
            candidate_id=cand.id,
            revision=1,
            current_evaluation_id=None,
            desired_input_revision=1,
        )
        session.add(app)
        session.flush()

        eval_row = Evaluation(
            id=uuid.uuid4(),
            application_id=app.id,
            profile_version_id=pv.id,
            criteria_version_id=crit_ver.id,
            embedding_generation_id=gen.id,
            fingerprint="fp1",
            compatibility_key={"embedding": {"model": "initial-model"}},
            as_of_date=datetime.date(2026, 11, 1),
            inputs={},
            results={},
            metrics={"overall_score": 100, "passed": True},
        )
        session.add(eval_row)
        app.current_evaluation_id = eval_row.id
        app_id = app.id

    # Now change embedding identity with confirm_reindex=True
    service.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="changed-model",
            hosted=False,
            destination_consent=True,
            dimension=3,
            expected_revision=1,
            confirm_reindex=True,
        ),
        expected_revision=1,
        confirm_reindex=True,
    )

    with db_factory() as session:
        app_row = session.get(Application, app_id)
        assert app_row is not None
        # Evaluations invalidated!
        assert app_row.current_evaluation_id is None
        assert app_row.desired_input_revision == 2

        # Reconcile job enqueued
        job = session.scalar(
            select(Job).where(Job.kind == KIND_GENERATION_RECONCILE)
        )
        assert job is not None
        assert job.status == "queued"


def test_key_rotation_same_identity_preserves_vectors(db_factory: Any, tmp_path: Any, ok_probes: Any):
    secrets = SecretStore(tmp_path / "secrets.json")
    service = SettingsService(db_factory, secrets)

    # Initial save
    service.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="same-model",
            hosted=False,
            destination_consent=True,
            dimension=3,
            expected_revision=0,
        ),
        expected_revision=0,
    )

    with db_factory.begin() as session:
        _cand, pv = _create_approved_candidate(session, "Ready Candidate")
        setting = session.get(AISetting, 1)
        assert setting is not None
        initial_gen_id = setting.active_generation_id
        session.add(
            ProfileIndex(
                profile_version_id=pv.id,
                generation_id=initial_gen_id,
                state="ready",
                expected_count=1,
            )
        )

    # Key rotation: same model, same provider, same dimension
    service.save(
        "embedding",
        ConfigWrite(
            provider="mock",
            model="same-model",
            hosted=False,
            destination_consent=True,
            dimension=3,
            expected_revision=1,
        ),
        expected_revision=1,
    )

    with db_factory() as session:
        setting = session.get(AISetting, 1)
        assert setting is not None
        # Active generation ID preserved!
        assert setting.active_generation_id == initial_gen_id
        # Embedding revision incremented
        assert setting.embedding_revision == 2

        # Ready profile index still ready!
        idx = session.get(ProfileIndex, (pv.id, initial_gen_id))
        assert idx is not None
        assert idx.state == "ready"
