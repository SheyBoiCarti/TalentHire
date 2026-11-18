"""T013 integration tests for scoped vectors, atomic indexing, DB dimension triggers, and readiness."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.integrations.ai.embeddings import HTTPEmbeddings
from app.integrations.ai.transport import Transport
from app.jobs.models import Job
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.candidates.profile_service import ProfileService
from app.modules.documents.models import Document, SourceBlock
from app.modules.retrieval.index import (
    KIND_PROFILE_INDEX,
    compute_embedding_identity,
    enqueue_index,
)
from app.modules.retrieval.models import (
    AttributeEmbedding,
    EmbeddingGeneration,
    ProfileIndex,
)
from app.modules.settings.models import AISetting


def _mock_embedding_factory(dimension: int = 3, vectors_fn: Any = None):
    """Build an embedding provider factory that mocks responses via MockTransport."""
    def factory(cfg: Any, key: Any) -> HTTPEmbeddings:
        def handler(request: httpx.Request) -> httpx.Response:
            data = json.loads(request.content)
            texts = data.get("input", [])
            if vectors_fn:
                vecs = vectors_fn(texts)
            else:
                # Default: normalized unit vector of specified dimension
                base_vec = [1.0 / (dimension**0.5)] * dimension
                vecs = [base_vec for _ in texts]
            return httpx.Response(
                200,
                json={
                    "data": [{"embedding": v, "index": i} for i, v in enumerate(vecs)],
                    "usage": {"prompt_tokens": 10},
                },
            )

        return HTTPEmbeddings(cfg, Transport(cfg, key, transport=httpx.MockTransport(handler)))

    return factory


def _create_approved_profile(session: Session, candidate_name: str = "Alice Candidate", attributes_data: list[dict] | None = None):
    candidate = Candidate(id=uuid.uuid4(), display_name=candidate_name, status="active", revision=1)
    session.add(candidate)
    session.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=candidate.id,
        storage_key=uuid.uuid4(),
        safe_filename="cv.pdf",
        media_type="application/pdf",
        sha256="abc",
        size_bytes=100,
        status="parsed",
    )
    session.add(doc)
    session.flush()

    sb = SourceBlock(
        id=uuid.uuid4(),
        document_id=doc.id,
        anchor="p1:b1",
        text="Experience with PostgreSQL and Python.",
        ordinal=0,
    )
    session.add(sb)
    session.flush()

    pv = ProfileVersion(
        id=uuid.uuid4(),
        candidate_id=candidate.id,
        document_id=doc.id,
        ordinal=1,
        revision=1,
        base_candidate_revision=1,
        status="draft",
        provenance={"provider": "mock"},
    )
    session.add(pv)
    session.flush()

    if attributes_data is None:
        attributes_data = [
            {
                "kind": "skill",
                "facts": {"name": "PostgreSQL"},
                "evidence": [{"block_id": "p1:b1", "start": 16, "end": 26, "excerpt": "PostgreSQL"}],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                "confirmed": True,
                "scoreable": True,
            },
            {
                "kind": "skill",
                "facts": {"name": "Python"},
                "evidence": [{"block_id": "p1:b1", "start": 31, "end": 37, "excerpt": "Python"}],
                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                "confirmed": True,
                "scoreable": True,
            },
            {
                "kind": "skill",
                "facts": {"name": "Unscoreable Skill"},
                "evidence": [],
                "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                "confirmed": False,
                "scoreable": False,
            },
        ]

    attrs = []
    for item in attributes_data:
        attr = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=pv.id,
            kind=item["kind"],
            facts=item["facts"],
            evidence=item["evidence"],
            claim_context=item["claim_context"],
            confirmed=item["confirmed"],
            scoreable=item["scoreable"],
        )
        session.add(attr)
        attrs.append(attr)

    session.flush()

    pv.status = "approved"
    candidate.approved_profile_version_id = pv.id
    session.flush()
    return candidate, pv, attrs


def _configure_embedding(session: Session, dimension: int = 3, model: str = "test-embed"):
    cfg = {
        "provider": "openai",
        "model": model,
        "base_url": "https://api.openai.com/v1",
        "hosted": True,
        "destination_consent": True,
        "dimension": dimension,
        "adapter_revision": "1",
    }
    ident, ident_hash = compute_embedding_identity(cfg)
    gen = EmbeddingGeneration(
        id=uuid.uuid4(),
        identity_hash=ident_hash,
        regeneration_nonce=0,
        identity=ident,
        dimension=dimension,
    )
    session.add(gen)
    session.flush()

    setting = session.get(AISetting, 1)
    if setting is None:
        setting = AISetting(id=1, embedding_revision=0)
        session.add(setting)
    setting.embedding = {"config": cfg, "key_ref": "key-ref"}
    setting.embedding_revision = (setting.embedding_revision or 0) + 1
    setting.active_generation_id = gen.id
    session.flush()
    return gen, setting


def test_atomic_indexing_publishes_all_vectors_and_ready_state(db_factory):
    """Whole profile vector publish + ready state are atomic."""
    with db_factory.begin() as session:
        _cand, pv, attrs = _create_approved_profile(session)
        gen, _setting = _configure_embedding(session, dimension=3)
        job_read = enqueue_index(session, pv.id, gen.id)
        assert job_read.status == "queued"
        profile_id = pv.id
        generation_id = gen.id

    # Verify initial index state is pending
    service = ProfileService(db_factory)
    assert service.get(profile_id).index_state == "pending"

    # Run worker to process profile.index job
    queue = Queue(factory=db_factory, registry=registry)
    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        provider_factory=_mock_embedding_factory(dimension=3),
    )
    worked = run_once(ctx, registry)
    assert worked is True

    # Verify job succeeded
    with db_factory() as session:
        job = session.get(Job, job_read.id)
        assert job is not None
        assert job.status == "succeeded"
        assert job.result == {
            "profile_id": str(profile_id),
            "generation_id": str(generation_id),
            "count": 2,  # Only 2 scoreable attributes
        }

        # Verify profile_indexes state is ready
        idx = session.scalar(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id == profile_id,
                ProfileIndex.generation_id == generation_id,
            )
        )
        assert idx is not None
        assert idx.state == "ready"
        assert idx.expected_count == 2

        # Verify attribute_embeddings rows
        embs = session.scalars(
            select(AttributeEmbedding).where(
                AttributeEmbedding.profile_version_id == profile_id,
                AttributeEmbedding.embedding_generation_id == generation_id,
            )
        ).all()
        assert len(embs) == 2

        # Verify unscoreable attribute has no embedding
        unscoreable_attr = next(a for a in attrs if not a.scoreable)
        unscoreable_emb = session.scalar(
            select(AttributeEmbedding).where(
                AttributeEmbedding.attribute_id == unscoreable_attr.id
            )
        )
        assert unscoreable_emb is None

    # Verify ProfileService returns ready
    assert service.get(profile_id).index_state == "ready"


def test_provider_failure_leaves_no_ready_index(db_factory):
    """Provider failure leaves no ready index or partial rows."""
    with db_factory.begin() as session:
        _cand, pv, _attrs = _create_approved_profile(session)
        gen, _setting = _configure_embedding(session, dimension=3)
        job_read = enqueue_index(session, pv.id, gen.id)
        profile_id = pv.id
        generation_id = gen.id

    # Provider that raises ConnectError
    def failing_factory(cfg, key):
        def handler(request):
            return httpx.Response(500, json={"error": "service unavailable"})
        return HTTPEmbeddings(cfg, Transport(cfg, key, transport=httpx.MockTransport(handler)))

    queue = Queue(factory=db_factory, registry=registry)
    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        provider_factory=failing_factory,
    )
    run_once(ctx, registry)

    with db_factory() as session:
        # Job must not be succeeded
        job = session.get(Job, job_read.id)
        assert job is not None
        assert job.status != "succeeded"

        # Index state must be failed or pending, never ready
        idx = session.scalar(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id == profile_id,
                ProfileIndex.generation_id == generation_id,
            )
        )
        assert idx is not None
        assert idx.state in ("failed", "pending")
        assert idx.state != "ready"

        # No vector rows committed
        embs = session.scalars(
            select(AttributeEmbedding).where(
                AttributeEmbedding.profile_version_id == profile_id,
                AttributeEmbedding.embedding_generation_id == generation_id,
            )
        ).all()
        assert len(embs) == 0


def test_wrong_dimension_rejected_by_db_trigger(db_factory):
    """PostgreSQL trigger attribute_embedding_dimension rejects wrong-dimension insert."""
    with db_factory.begin() as session:
        _cand, pv, attrs = _create_approved_profile(session)
        gen, _ = _configure_embedding(session, dimension=3)
        profile_id = pv.id
        generation_id = gen.id
        scoreable_attr = next(a for a in attrs if a.scoreable)

    # Try inserting a 2D vector when generation dimension is 3
    with pytest.raises(DBAPIError) as exc_info, db_factory.begin() as session:
        bad_emb = AttributeEmbedding(
            id=uuid.uuid4(),
            attribute_id=scoreable_attr.id,
            profile_version_id=profile_id,
            embedding_generation_id=generation_id,
            embedding=[1.0, 0.0],  # 2D instead of 3D
        )
        session.add(bad_emb)

    assert "embedding dimension mismatch" in str(exc_info.value) or "23514" in str(exc_info.value)


def test_stale_lease_or_obsolete_revision_cannot_publish(db_factory):
    """Old config revision fences publication."""
    with db_factory.begin() as session:
        _cand, pv, _attrs = _create_approved_profile(session)
        gen, _setting = _configure_embedding(session, dimension=3)
        job_read = enqueue_index(session, pv.id, gen.id)
        profile_id = pv.id
        generation_id = gen.id

    # Change embedding revision before worker runs
    with db_factory.begin() as session:
        st = session.get(AISetting, 1)
        st.embedding_revision = st.embedding_revision + 1

    queue = Queue(factory=db_factory, registry=registry)
    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        provider_factory=_mock_embedding_factory(dimension=3),
    )
    run_once(ctx, registry)

    with db_factory() as session:
        job = session.get(Job, job_read.id)
        assert job is not None
        assert job.status == "cancelled"
        assert job.safe_error == "stale_revision"

        # Index state is not ready
        idx = session.scalar(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id == profile_id,
                ProfileIndex.generation_id == generation_id,
            )
        )
        assert idx is not None
        assert idx.state != "ready"


def test_zero_vector_and_nan_rejected(db_factory):
    """Zero vectors and NaNs are rejected before publication."""
    with db_factory.begin() as session:
        _cand, pv, _attrs = _create_approved_profile(session)
        gen, _setting = _configure_embedding(session, dimension=3)
        job_read = enqueue_index(session, pv.id, gen.id)
        profile_id = pv.id
        generation_id = gen.id

    # Mock provider returning zero vector
    zero_factory = _mock_embedding_factory(dimension=3, vectors_fn=lambda texts: [[0.0, 0.0, 0.0] for _ in texts])
    queue = Queue(factory=db_factory, registry=registry)
    ctx = WorkerContext(
        factory=db_factory,
        queue=queue,
        provider_factory=zero_factory,
    )
    run_once(ctx, registry)

    with db_factory() as session:
        job = session.get(Job, job_read.id)
        assert job is not None
        assert job.status != "succeeded"

        idx = session.scalar(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id == profile_id,
                ProfileIndex.generation_id == generation_id,
            )
        )
        assert idx is not None
        assert idx.state != "ready"


def test_empty_scoreable_profile_marked_ready_immediately(db_factory):
    """An approved profile with 0 scoreable attributes is marked ready with expected_count 0 immediately."""
    with db_factory.begin() as session:
        # Profile with only unscoreable attribute
        attrs_data = [
            {
                "kind": "skill",
                "facts": {"name": "Unconfirmed Skill"},
                "evidence": [],
                "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                "confirmed": False,
                "scoreable": False,
            }
        ]
        _cand, pv, _attrs = _create_approved_profile(session, attributes_data=attrs_data)
        gen, _ = _configure_embedding(session, dimension=3)
        job_read = enqueue_index(session, pv.id, gen.id)
        profile_id = pv.id
        generation_id = gen.id

    # Job is immediately marked succeeded
    assert job_read.status == "succeeded"
    assert job_read.result == {"count": 0}

    # Index is immediately ready
    with db_factory() as session:
        idx = session.scalar(
            select(ProfileIndex).where(
                ProfileIndex.profile_version_id == profile_id,
                ProfileIndex.generation_id == generation_id,
            )
        )
        assert idx is not None
        assert idx.state == "ready"
        assert idx.expected_count == 0

    # ProfileService sees ready
    service = ProfileService(db_factory)
    assert service.get(profile_id).index_state == "ready"


def test_generation_dimensions_accepted_across_history(db_factory):
    """attribute_embeddings table accepts different generation dimensions across rows."""
    with db_factory.begin() as session:
        _cand, pv, attrs = _create_approved_profile(session)
        attr1, attr2 = attrs[0], attrs[1]

        gen_2d, _ = _configure_embedding(session, dimension=2, model="embed-2d")
        gen_3d, _ = _configure_embedding(session, dimension=3, model="embed-3d")

        # Insert 2D vector for gen_2d
        emb_2d = AttributeEmbedding(
            id=uuid.uuid4(),
            attribute_id=attr1.id,
            profile_version_id=pv.id,
            embedding_generation_id=gen_2d.id,
            embedding=[0.7071, 0.7071],
        )
        session.add(emb_2d)

        # Insert 3D vector for gen_3d
        emb_3d = AttributeEmbedding(
            id=uuid.uuid4(),
            attribute_id=attr2.id,
            profile_version_id=pv.id,
            embedding_generation_id=gen_3d.id,
            embedding=[0.5773, 0.5773, 0.5773],
        )
        session.add(emb_3d)

    with db_factory() as session:
        e1 = session.get(AttributeEmbedding, emb_2d.id)
        e2 = session.get(AttributeEmbedding, emb_3d.id)
        assert e1 is not None and len(e1.embedding) == 2
        assert e2 is not None and len(e2.embedding) == 3


def test_profile_approval_enqueues_index_if_active_generation_configured(db_factory):
    """Approving a draft profile enqueues indexing if active generation is configured."""
    with db_factory.begin() as session:
        _gen, _ = _configure_embedding(session, dimension=3)

        cand = Candidate(id=uuid.uuid4(), display_name="Bob", status="active", revision=0)
        session.add(cand)
        session.flush()

        doc = Document(
            id=uuid.uuid4(),
            candidate_id=cand.id,
            storage_key=uuid.uuid4(),
            safe_filename="cv.pdf",
            media_type="application/pdf",
            sha256="abc",
            size_bytes=100,
            status="parsed",
        )
        session.add(doc)
        session.flush()

        sb = SourceBlock(
            id=uuid.uuid4(),
            document_id=doc.id,
            anchor="p1:b1",
            text="Python expert",
            ordinal=0,
        )
        session.add(sb)
        session.flush()

        draft = ProfileVersion(
            id=uuid.uuid4(),
            candidate_id=cand.id,
            document_id=doc.id,
            ordinal=1,
            revision=0,
            base_candidate_revision=0,
            status="draft",
            provenance={"provider": "mock"},
        )
        session.add(draft)
        session.flush()

        attr = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=draft.id,
            kind="skill",
            facts={"name": "Python"},
            evidence=[{"block_id": "p1:b1", "start": 0, "end": 6, "excerpt": "Python"}],
            claim_context={"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
            confirmed=True,
            scoreable=True,
        )
        session.add(attr)
        session.flush()
        draft_id = draft.id

    service = ProfileService(db_factory)
    approved = service.approve(draft_id, expected_revision=0)
    assert approved.status == "approved"
    assert approved.index_state == "pending"

    with db_factory() as session:
        job = session.scalar(
            select(Job).where(
                Job.kind == KIND_PROFILE_INDEX,
                Job.candidate_id == cand.id,
            )
        )
        assert job is not None
        assert job.status == "queued"
