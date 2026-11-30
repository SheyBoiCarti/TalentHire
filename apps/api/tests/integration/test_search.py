"""T014 integration tests for materialized pgvector search, scoped readiness, and hybrid retrieval."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.ports import EmbeddingProvider
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document, SourceBlock
from app.modules.retrieval.models import AttributeEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.search import require_ready, search
from app.modules.retrieval.service import RetrievalService
from app.modules.settings.models import AISetting
from app.modules.vacancies.criteria import (
    ExperienceDurationConfig,
    ExperienceDurationCriterion,
    SkillConfig,
    SkillPresenceCriterion,
)


class MockEmbeddingProvider(EmbeddingProvider):
    def __init__(self, query_vec: list[float] | None = None) -> None:
        self.query_vec = query_vec or [1.0, 0.0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.query_vec for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.query_vec


def _create_profile(session: Session, candidate_name: str, attributes: list[dict[str, Any]]) -> tuple[Candidate, ProfileVersion, list[ProfileAttribute]]:
    cand = Candidate(id=uuid.uuid4(), display_name=candidate_name, status="active", revision=1)
    session.add(cand)
    session.flush()

    doc = Document(
        id=uuid.uuid4(),
        candidate_id=cand.id,
        storage_key=uuid.uuid4(),
        safe_filename="cv.pdf",
        media_type="application/pdf",
        sha256="hash",
        size_bytes=100,
        status="parsed",
    )
    session.add(doc)
    session.flush()

    sb = SourceBlock(
        id=uuid.uuid4(),
        document_id=doc.id,
        anchor="p1:b1",
        text="Block content",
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

    profile_attrs: list[ProfileAttribute] = []
    for a in attributes:
        pa = ProfileAttribute(
            id=uuid.uuid4(),
            profile_version_id=pv.id,
            kind=a.get("kind", "skill"),
            facts=a.get("facts", {}),
            evidence=a.get("evidence", [{"block_id": "p1:b1", "start": 0, "end": 5, "excerpt": "Block"}]),
            claim_context=a.get("claim_context", {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False}),
            confirmed=a.get("confirmed", True),
            scoreable=a.get("scoreable", True),
        )
        session.add(pa)
        profile_attrs.append(pa)
    session.flush()

    pv.status = "approved"
    cand.approved_profile_version_id = pv.id
    session.flush()
    return cand, pv, profile_attrs


@dataclass
class SearchCase:
    service: RetrievalService
    profile_id: UUID
    generation_id: UUID
    criterion: Any
    expected_ids: list[UUID]
    other_ids: list[UUID]


@pytest.fixture
def search_case(db_factory: Any) -> SearchCase:
    with db_factory.begin() as session:
        # P1: 2 scoreable attributes
        _, p1, attrs1 = _create_profile(
            session,
            "Candidate 1",
            [
                {"kind": "skill", "facts": {"name": "React"}},
                {"kind": "skill", "facts": {"name": "Docker"}},
            ],
        )
        # G1: dimension 2
        g1 = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="g1_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(g1)
        session.flush()

        # Attribute embeddings for P1 / G1:
        # attrs1[0] -> [1.0, 0.0] (distance 0 to query [1.0, 0.0])
        # attrs1[1] -> [0.0, 1.0] (distance 1 to query [1.0, 0.0])
        session.add(
            AttributeEmbedding(
                id=uuid.uuid4(),
                attribute_id=attrs1[0].id,
                profile_version_id=p1.id,
                embedding_generation_id=g1.id,
                embedding=[1.0, 0.0],
            )
        )
        session.add(
            AttributeEmbedding(
                id=uuid.uuid4(),
                attribute_id=attrs1[1].id,
                profile_version_id=p1.id,
                embedding_generation_id=g1.id,
                embedding=[0.0, 1.0],
            )
        )
        session.add(
            ProfileIndex(
                profile_version_id=p1.id,
                generation_id=g1.id,
                state="ready",
                expected_count=2,
            )
        )

        # P2: 1 scoreable attribute
        _, p2, attrs2 = _create_profile(
            session,
            "Candidate 2",
            [
                {"kind": "skill", "facts": {"name": "Kubernetes"}},
            ],
        )

        # G2: dimension 3
        g2 = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="g2_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 3},
            dimension=3,
        )
        session.add(g2)
        session.flush()

        session.add(
            AttributeEmbedding(
                id=uuid.uuid4(),
                attribute_id=attrs2[0].id,
                profile_version_id=p2.id,
                embedding_generation_id=g2.id,
                embedding=[1.0, 0.0, 0.0],
            )
        )
        session.add(
            ProfileIndex(
                profile_version_id=p2.id,
                generation_id=g2.id,
                state="ready",
                expected_count=1,
            )
        )

        # G3: dimension 2 (for P2)
        g3 = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="g3_hash",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2, "extra": "other"},
            dimension=2,
        )
        session.add(g3)
        session.flush()

        session.add(
            AttributeEmbedding(
                id=uuid.uuid4(),
                attribute_id=attrs2[0].id,
                profile_version_id=p2.id,
                embedding_generation_id=g3.id,
                embedding=[1.0, 0.0],
            )
        )
        session.add(
            ProfileIndex(
                profile_version_id=p2.id,
                generation_id=g3.id,
                state="ready",
                expected_count=1,
            )
        )

        # Set active generation in ai_settings to G1
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = g1.id
        setting.embedding = {
            "config": {
                "provider": "mock",
                "model": "synthetic-model",
                "dimension": 2,
                "hosted": False,
                "destination_consent": True,
                "adapter_revision": "1",
            }
        }
        setting.embedding_revision = 1
        session.flush()

        p1_id = p1.id
        g1_id = g1.id
        expected_ids = [attrs1[0].id, attrs1[1].id]
        other_ids = [attrs2[0].id]

    mock_provider = MockEmbeddingProvider(query_vec=[1.0, 0.0])
    service = RetrievalService(db_factory, provider_factory=mock_provider)
    criterion = SkillPresenceCriterion(
        id=uuid.uuid4(),
        name="SQL skill",
        priority="mandatory",
        weight=100,
        evaluation_strategy="skill_presence",
        evaluation_config=SkillConfig(skill="SQL"),
    )

    return SearchCase(
        service=service,
        profile_id=p1_id,
        generation_id=g1_id,
        criterion=criterion,
        expected_ids=expected_ids,
        other_ids=other_ids,
    )


def test_search_materializes_scope_before_cosine(search_case: SearchCase):
    c = search_case
    result = c.service.retrieve(c.profile_id, c.criterion, top_k=5)
    assert [h.attribute_id for h in result.semantic] == c.expected_ids
    assert all(h.attribute_id not in c.other_ids for h in result.semantic)


def test_equal_distance_tie_uuid_order(db_factory: Any):
    with db_factory.begin() as session:
        # Create 2 attributes with exact same vector
        _, p, attrs = _create_profile(
            session,
            "Tie Candidate",
            [
                {"kind": "skill", "facts": {"name": "Skill A"}},
                {"kind": "skill", "facts": {"name": "Skill B"}},
            ],
        )
        gen = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="tie_gen",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        session.flush()

        for a in attrs:
            session.add(
                AttributeEmbedding(
                    id=uuid.uuid4(),
                    attribute_id=a.id,
                    profile_version_id=p.id,
                    embedding_generation_id=gen.id,
                    embedding=[1.0, 0.0],
                )
            )
        session.add(
            ProfileIndex(
                profile_version_id=p.id,
                generation_id=gen.id,
                state="ready",
                expected_count=2,
            )
        )
        p_id = p.id
        g_id = gen.id
        expected_order = sorted([attrs[0].id, attrs[1].id])

    with db_factory() as session:
        hits = search(session, p_id, g_id, query=[1.0, 0.0], top_k=5)
        assert len(hits) == 2
        assert [h.attribute_id for h in hits] == expected_order


def test_query_wrong_dimension_fails_before_sql(db_factory: Any, search_case: SearchCase):
    c = search_case
    with db_factory() as session, pytest.raises(ProviderError):
        search(session, c.profile_id, c.generation_id, query=[1.0, 0.0, 0.0], top_k=5)


def test_same_dimension_other_generation_excluded(db_factory: Any, search_case: SearchCase):
    c = search_case
    with db_factory() as session:
        hits = search(session, c.profile_id, c.generation_id, query=[1.0, 0.0], top_k=5)
        hit_ids = [h.attribute_id for h in hits]
        # P2 / G3 has dim 2 and [1.0, 0.0], but must NOT appear in P1 / G1 search
        for other_id in c.other_ids:
            assert other_id not in hit_ids


def test_corrupt_count_fails_readiness(db_factory: Any, search_case: SearchCase):
    c = search_case
    with db_factory.begin() as session:
        # Corrupt expected count in ProfileIndex
        idx = session.get(ProfileIndex, (c.profile_id, c.generation_id))
        assert idx is not None
        idx.expected_count = 999

    with db_factory() as session:
        with pytest.raises(AppError) as exc_info:
            require_ready(session, c.profile_id, c.generation_id)
        assert exc_info.value.code == "index_integrity"

    with db_factory() as session:
        idx = session.get(ProfileIndex, (c.profile_id, c.generation_id))
        assert idx is not None
        assert idx.state == "failed"


def test_corrupt_dimension_fails_readiness(db_factory: Any):
    with db_factory.begin() as session:
        _, p, attrs = _create_profile(
            session,
            "Corrupt Dim Candidate",
            [{"kind": "skill", "facts": {"name": "Corrupt Skill"}}],
        )
        gen = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="corrupt_dim_gen",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        session.flush()

        # Temporarily drop trigger to allow inserting invalid dimension vector
        session.execute(text("DROP TRIGGER IF EXISTS attribute_embedding_dimension ON attribute_embeddings"))
        session.execute(
            text(
                "INSERT INTO attribute_embeddings (id, attribute_id, profile_version_id, embedding_generation_id, embedding, created_at) "
                "VALUES (gen_random_uuid(), :aid, :pid, :gid, CAST('[1.0, 0.0, 0.0]' AS vector), clock_timestamp())"
            ),
            {"aid": attrs[0].id, "pid": p.id, "gid": gen.id},
        )
        session.add(
            ProfileIndex(
                profile_version_id=p.id,
                generation_id=gen.id,
                state="ready",
                expected_count=1,
            )
        )
        # Re-attach trigger
        session.execute(
            text(
                "CREATE TRIGGER attribute_embedding_dimension "
                "BEFORE INSERT OR UPDATE ON attribute_embeddings "
                "FOR EACH ROW EXECUTE FUNCTION check_embedding_dimension()"
            )
        )
        p_id = p.id
        g_id = gen.id

    with db_factory() as session:
        with pytest.raises(AppError) as exc_info:
            require_ready(session, p_id, g_id)
        assert exc_info.value.code == "index_integrity"

    with db_factory() as session:
        idx = session.get(ProfileIndex, (p_id, g_id))
        assert idx is not None
        assert idx.state == "failed"


def test_structured_employment_list_exceeds_k_remains_complete(db_factory: Any):
    with db_factory.begin() as session:
        employment_attrs = [
            {
                "kind": "employment",
                "facts": {
                    "title": f"Software Engineer {i}",
                    "employer": f"Company {i}",
                    "work_type": "full_time",
                },
                "scoreable": True,
            }
            for i in range(7)
        ]
        _, p, attrs = _create_profile(session, "Multi Employ Candidate", employment_attrs)

        gen = EmbeddingGeneration(
            id=uuid.uuid4(),
            identity_hash="multi_employ_gen",
            regeneration_nonce=0,
            identity={"provider": "mock", "dimension": 2},
            dimension=2,
        )
        session.add(gen)
        session.flush()

        for a in attrs:
            session.add(
                AttributeEmbedding(
                    id=uuid.uuid4(),
                    attribute_id=a.id,
                    profile_version_id=p.id,
                    embedding_generation_id=gen.id,
                    embedding=[1.0, 0.0],
                )
            )
        session.add(
            ProfileIndex(
                profile_version_id=p.id,
                generation_id=gen.id,
                state="ready",
                expected_count=7,
            )
        )

        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.active_generation_id = gen.id
        setting.embedding = {
            "config": {
                "provider": "mock",
                "model": "synthetic-model",
                "dimension": 2,
                "hosted": False,
                "destination_consent": True,
                "adapter_revision": "1",
            }
        }
        setting.embedding_revision = 1
        p_id = p.id

    service = RetrievalService(db_factory, provider_factory=MockEmbeddingProvider(query_vec=[1.0, 0.0]))
    criterion = ExperienceDurationCriterion(
        id=uuid.uuid4(),
        name="General Experience",
        priority="mandatory",
        weight=100,
        evaluation_strategy="experience_duration",
        evaluation_config=ExperienceDurationConfig(
            minimum_months=12,
            accepted_work_types=["full_time"],
            duration_policy_version="calendar_month_union_v1",
        ),
    )

    result = service.retrieve(p_id, criterion, top_k=5)
    # Structured employment list > K (7 > 5) remains complete!
    assert len(result.structured) == 7
