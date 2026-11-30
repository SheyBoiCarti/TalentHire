"""Exercise uploads, worker extraction, ranking snapshots, and recruiter actions."""

from __future__ import annotations

import json
from time import perf_counter
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.integrations.ai.ports import Provenance, StructuredResult
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.evaluation.ranking import advance_rankings
from app.modules.evaluation.work_evidence import WorkEvidenceDecisions
from app.modules.retrieval.models import DocumentPassageEmbedding, EmbeddingGeneration
from app.modules.settings.models import AISetting
from tests.fixtures.synthetic_documents import make_pdf


class SyntheticExtractor:
    """Return source-grounded claims from the synthetic fixtures without network I/O."""

    def generate_structured_output(self, request, schema):
        blocks = [(block.id, line) for block in request.blocks for line in block.text.splitlines()]
        claims = [
            {
                "kind": "skill",
                "facts": {"name": skill},
                "evidence": [{"block_id": anchor, "start": 0, "end": 0, "excerpt": line}],
                "claim_context": {"negated": "No experience" in line},
            }
            for anchor, line in blocks
            for skill in ("SQL", "Python", "PostgreSQL", "Java")
            if skill in line and not (skill == "SQL" and "PostgreSQL" in line)
        ]
        return StructuredResult(
            value=schema.model_validate({"attributes": claims}),
            provenance=Provenance(
                provider="synthetic",
                model="fixture",
                endpoint_identity="local",
                adapter_revision="1",
                prompt_revision="extract_v2",
            ),
            usage={},
        )


class SyntheticWorkEvidenceProvider(SyntheticExtractor):
    def __init__(self):
        self.document_inputs = []
        self.query_inputs = []

    def embed_documents(self, texts):
        self.document_inputs.extend(texts)
        return [[1.0, 0.0] if "Express" in text else [0.0, 1.0] for text in texts]

    def embed_query(self, text):
        self.query_inputs.append(text)
        return [1.0, 0.0]

    def generate_structured_output(self, request, schema):
        if schema is not WorkEvidenceDecisions:
            return super().generate_structured_output(request, schema)
        (requirement,) = json.loads(request.blocks[0].text)
        passage = request.blocks[1]
        state, quote, action, work_object = "no_evidence", "", "", ""
        if "Implemented authenticated routes" in passage.text:
            state, quote = "demonstrated", passage.text.strip()
            action, work_object = "Implemented", "authenticated routes"
        elif "Skills:" in passage.text:
            state, quote = "related", passage.text.strip()
        return StructuredResult(
            value=schema.model_validate({"decisions": [{
                "criterion_id": requirement["criterion_id"], "state": state,
                "passage_id": passage.id if quote else "", "quote": quote,
                "action": action, "object": work_object,
            }]}),
            provenance=Provenance("synthetic", "local", "fixture", "1", request.prompt_revision),
            usage={},
        )


def _worker(factory):
    with factory.begin() as session:
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.llm = {
            "config": {
                "provider": "ollama",
                "model": "test",
                "hosted": False,
                "adapter_revision": "1",
                "destination_consent": False,
            }
        }
    return WorkerContext(
        factory=factory, queue=Queue(factory, registry), provider_factory=SyntheticExtractor()
    )


def _criteria(client, vacancy_id, requirements):
    base = f"/api/v1/vacancies/{vacancy_id}"
    revision = client.get(base).json()["revision"]
    response = client.post(
        f"{base}/criteria/draft/approve",
        json={
            "expected_revision": revision,
            "criteria": [
                {
                    "id": str(uuid4()),
                    "name": name,
                    "priority": "mandatory",
                    "weight": weight,
                    "evaluation_strategy": "skill_presence",
                    "evaluation_config": {"skill": name},
                }
                for name, weight in requirements
            ],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["ordinal"]


def _vacancy(client, title="Software engineer"):
    return client.post("/api/v1/vacancies", json={"title": title}).json()["id"]


def _upload(client, vacancy, files, *, allow_duplicates: bool = False):
    response = client.post(
        f"/api/v1/vacancies/{vacancy}/uploads",
        params={"allow_duplicates": "true"} if allow_duplicates else None,
        files=[("files", (name, content, "application/pdf")) for name, content in files],
    )
    assert response.status_code == 202, response.text
    return response.json()["receipts"]


def _drain(ctx):
    completed = 0
    while run_once(ctx):
        completed += 1
        if completed % 20 == 0:
            advance_rankings(ctx.factory)
    while advance_rankings(ctx.factory):
        pass


def test_semantic_work_criterion_ranks_paraphrased_work_and_cites_the_cv(client, db_factory):
    ctx = _worker(db_factory)
    provider = SyntheticWorkEvidenceProvider()
    ctx.provider_factory = provider
    vacancy = _vacancy(client)
    base = f"/api/v1/vacancies/{vacancy}"
    statement = "Implemented authenticated routes in Express.js for order creation and status updates."
    files = _upload(client, vacancy, [
        ("Work.pdf", make_pdf(statement)),
        ("List.pdf", make_pdf("Skills: .NET, Express.js")),
        ("Other.pdf", make_pdf("Maintained a Windows desktop application in .NET.")),
    ])
    revision = client.get(base).json()["revision"]
    activated = client.post(f"{base}/criteria/draft/approve", json={
        "expected_revision": revision,
        "criteria": [{
            "id": str(uuid4()), "name": "Backend API experience", "priority": "mandatory",
            "weight": 100, "evaluation_strategy": "requirement_evidence",
            "evaluation_config": {"requirement": "Built or maintained backend APIs"},
        }],
    })
    assert activated.status_code == 200, activated.text
    _drain(ctx)
    match_path = f"{base}/applications/{files[0]['application_id']}/match"
    assert client.get(match_path).json()["criteria"][0]["reason_code"] == "ai_provider_required"

    with db_factory.begin() as session:
        generation = EmbeddingGeneration(identity_hash="semantic-fixture", dimension=2, identity={})
        session.add(generation)
        session.flush()
        setting = session.get_one(AISetting, 1)
        setting.active_generation_id = generation.id
        setting.embedding_revision += 1
        setting.embedding = {"config": {"provider": "ollama", "model": "fixture"}}

    assert advance_rankings(ctx.factory)
    assert client.get(f"{base}/ranking").json()["in_progress"] is True
    _drain(ctx)

    ranking = client.get(f"{base}/ranking").json()
    assert ranking["in_progress"] is False
    assert ranking["counts"]["ranked"] == 1
    assert ranking["counts"]["insufficient"] == 2
    assert ranking["applicants"][0]["application_id"] == files[0]["application_id"]
    match = client.get(match_path).json()
    assert match["score"] == 100
    assert match["criteria"][0]["citations"] == [{
        "block_id": "pdf:p1:b1", "start": 0, "end": len(statement), "excerpt": statement,
    }]
    listed = client.get(f"{base}/applications/{files[1]['application_id']}/match").json()
    assert listed["score"] is None
    assert listed["criteria"][0]["reason_code"] == "work_evidence_related"
    unrelated = client.get(f"{base}/applications/{files[2]['application_id']}/match").json()
    assert unrelated["criteria"][0]["citations"] == []


    assert len(provider.document_inputs) == len(files)
    assert provider.query_inputs == ["Built or maintained backend APIs"]
    with db_factory() as session:
        assert session.scalar(select(func.count(DocumentPassageEmbedding.id))) == len(files)

    original = activated.json()["criteria"][0]
    original_requirement = original["evaluation_config"]["requirement"]
    new_requirement = "Implemented backend endpoints"
    for requirement, expected_queries in (
        (original_requirement, [original_requirement]),
        (new_requirement, [original_requirement, new_requirement]),
    ):
        revised = {**original, "name": "Backend development", "evaluation_config": {
            **original["evaluation_config"], "requirement": requirement,
        }}
        revision = client.get(base).json()["revision"]
        response = client.post(f"{base}/criteria/draft/approve", json={
            "expected_revision": revision, "criteria": [revised],
        })
        assert response.status_code == 200, response.text
        assert advance_rankings(ctx.factory)
        _drain(ctx)
        assert client.get(match_path).json()["score"] == 100
        assert len(provider.document_inputs) == len(files)
        assert provider.query_inputs == expected_queries


@pytest.mark.ranking_scale
def test_full_pool_1000_cvs_with_best_matches_in_final_batch(client, db_factory):
    ctx = _worker(db_factory)
    vacancy = _vacancy(client)
    _criteria(client, vacancy, [("SQL", 40), ("Python", 60)])
    basic = make_pdf("Built SQL reports.")
    strong = make_pdf("Built SQL and Python tools.")
    started = perf_counter()
    for batch in range(20):
        receipts = _upload(
            client,
            vacancy,
            [
                (
                    f"Applicant-{batch:02}-{index:02}.pdf",
                    strong if batch == 19 and index >= 30 else basic,
                )
                for index in range(50)
            ],
            allow_duplicates=True,
        )
        assert len(receipts) == 50 and all(r["status"] == "accepted" for r in receipts)
    # The production loop pairs extraction claims with periodic bounded ranking work.
    _drain(ctx)
    result = client.get(f"/api/v1/vacancies/{vacancy}/ranking").json()
    print(f"1,000 CV upload, extraction and ranking took {perf_counter() - started:.1f}s")
    assert result["counts"]["ranked"] == 1000
    assert result["total_matching"] == 1000
    assert result["in_progress"] is False
    assert len(result["applicants"]) == 20
    assert [(r["rank"], r["score"]) for r in result["applicants"]] == [
        (rank, 100) for rank in range(1, 21)
    ]
    assert all(row["name"].startswith("Applicant-19-") for row in result["applicants"])
    last = client.get(f"/api/v1/vacancies/{vacancy}/ranking?mode=all&offset=980").json()
    assert [(r["rank"], r["score"]) for r in last["applicants"]] == [
        (rank, 40) for rank in range(981, 1001)
    ]
    with db_factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ProfileVersion)
                .where(ProfileVersion.status == "approved")
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count()).select_from(ProfileAttribute).where(ProfileAttribute.confirmed)
            )
            == 0
        )


def test_ranking_breakdowns_recovery_and_history(client, db_factory):
    ctx = _worker(db_factory)
    vacancy = _vacancy(client)
    base = f"/api/v1/vacancies/{vacancy}"
    files = _upload(
        client,
        vacancy,
        [
            ("Full.pdf", make_pdf("Built SQL and Python tools.", pages=2)),
            ("Partial.pdf", make_pdf("Built SQL reports.")),
            ("Zero.pdf", make_pdf("No experience with Python.")),
            ("Unknown.pdf", make_pdf("Built Java tools.")),
            ("Damaged.pdf", b"%PDF-1.7\n"),
            ("Rejected.pdf", b"invalid document"),
        ],
    )
    _drain(ctx)
    waiting = client.get(f"{base}/ranking?mode=all").json()
    assert waiting["counts"]["awaiting_criteria"] == 4
    assert waiting["counts"]["needs_file"] == 2
    assert waiting["active_criteria"] is None
    assert _criteria(client, vacancy, [("SQL", 40), ("Python", 60)]) == 1
    _drain(ctx)
    first = client.get(f"{base}/ranking?mode=all").json()
    assert first["counts"] == {
        "ranked": 3,
        "insufficient": 1,
        "processing": 0,
        "needs_file": 2,
        "extraction_failed": 0,
        "awaiting_criteria": 0,
        "no_cv": 0,
    }
    for file, expected in zip(files, (100, 40, 0, None)):
        match = client.get(f"{base}/applications/{file['application_id']}/match").json()
        assert match["score"] == expected
        assert [c["maximum_points"] for c in match["criteria"]] == [40, 60]
        assert sum(c["earned_points"] for c in match["criteria"]) == (expected or 0)
        if expected == 0:
            assert match["criteria"][1]["state"] == "contradicted"
            assert match["criteria"][1]["citations"][0]["excerpt"] == "No experience with Python."
        if expected is None:
            assert match["criteria"][0]["citations"] == []
    full = files[0]
    app = full["application_id"]
    match_path = f"{base}/applications/{app}/match"
    assert client.get(match_path).json()["criteria"][0]["citations"][-1]["block_id"] == "pdf:p2:b1"
    assert client.get(f"/api/v1/documents/{full['document_id']}/content").status_code == 200
    assert (
        client.post(
            f"/api/v1/applications/{app}/review",
            json={
                "shortlisted": True,
                "reason": "Work sample",
                "note": "Follow up about availability",
            },
        ).status_code
        == 201
    )

    assert _criteria(client, vacancy, [("Java", 100)]) == 2
    provisional = client.get(f"{base}/ranking").json()
    assert provisional["active_criteria"] == 2 and provisional["displayed_criteria"] == 1
    assert provisional["in_progress"] and provisional["applicants"][0]["score"] == 100
    _drain(ctx)
    switched = client.get(f"{base}/ranking").json()
    assert switched["displayed_criteria"] == 2
    assert [r["application_id"] for r in switched["applicants"]] == [files[3]["application_id"]]
    assert (
        client.get(f"{base}/ranking?mode=shortlist").json()["applicants"][0]["application_id"]
        == app
    )
    assert (
        client.get(f"/api/v1/applications/{app}/reviews").json()[0]["note"]
        == "Follow up about availability"
    )

    assert _criteria(client, vacancy, [("PostgreSQL", 100)]) == 3
    damaged = files[4]
    cv_path = f"{base}/applications/{damaged['application_id']}/cv"
    retry = client.post(f"{cv_path}/retry")
    assert retry.status_code == 202
    _drain(ctx)
    assert client.get(f"{base}/ranking?mode=needs_file").json()["counts"]["needs_file"] == 2
    repaired = client.post(
        cv_path,
        files={"files": ("Repaired.pdf", make_pdf("Built PostgreSQL tools."), "application/pdf")},
    )
    assert repaired.status_code == 202, repaired.text
    assert repaired.json()["application_id"] == damaged["application_id"]
    rejected = client.get(f"{base}/ranking?mode=needs_file").json()["rejected_uploads"][0]
    replacement = client.post(
        f"{base}/uploads/{rejected['batch_id']}/{rejected['ordinal']}/replacement",
        files={"files": ("Replacement.pdf", make_pdf("Built Java tools."), "application/pdf")},
    )
    assert replacement.status_code == 202
    _drain(ctx)
    assert client.get(f"{base}/ranking").json()["counts"]["needs_file"] == 0

    # Remove an extracted detail from a scoreable profile with a sourced correction.
    other = _vacancy(client, "Second vacancy")
    attach = client.post(
        f"/api/v1/vacancies/{other}/applications", json={"candidate_id": full["candidate_id"]}
    )
    assert attach.status_code == 201
    assert _criteria(client, vacancy, [("SQL", 100)]) == 4
    _drain(ctx)
    match = client.get(match_path).json()
    profile = client.get(f"/api/v1/profiles/{match['correction_profile_id']}").json()
    attributes = [
        {key: attr[key] for key in ("kind", "facts", "evidence", "claim_context", "confirmed")}
        for attr in profile["attributes"]
    ]
    # Keep only the Python detail and its original citations. The SQL source remains reviewable.
    correction = client.post(
        f"/api/v1/profiles/{profile['id']}/correct-for-ranking",
        json={
            "expected_revision": profile["revision"],
            "reason": "Remove the incorrect SQL detail",
            "attributes": [attr for attr in attributes if attr["facts"]["name"] == "Python"],
        },
    )
    assert correction.status_code == 201, correction.text
    _drain(ctx)
    assert client.get(match_path).json()["score"] is None
    assert client.get(match_path).json()["criteria"][0]["citations"]
    assert client.get(f"/api/v1/applications/{app}/reviews").json()[0]["shortlisted"] is True

    corrected = correction.json()
    sourced = client.post(
        f"/api/v1/profiles/{corrected['id']}/correct-for-ranking",
        json={
            "expected_revision": corrected["revision"],
            "reason": "Restore the SQL claim from its original passage",
            "attributes": attributes,
        },
    )
    assert sourced.status_code == 201, sourced.text
    assert sourced.json()["provenance"]["supersedes"] == corrected["id"]
    _drain(ctx)
    restored = client.get(match_path).json()
    assert restored["score"] == 100
    assert restored["profile_id"] == sourced.json()["id"]
    assert restored["criteria"][0]["citations"][0]["excerpt"] == "Built SQL and Python tools."

    assert client.delete(f"{base}/applications/{app}").status_code == 204
    assert client.get(match_path).status_code == 404
    assert client.get(f"{base}/ranking?mode=shortlist").json()["applicants"] == []
    assert client.get(f"/api/v1/candidates/{full['candidate_id']}").status_code == 200
    assert client.get(f"/api/v1/documents/{full['document_id']}/content").status_code == 200
    assert (
        client.get(f"/api/v1/vacancies/{other}/applications").json()["items"][0]["candidate_id"]
        == full["candidate_id"]
    )
    links = client.get(f"/api/v1/candidates/{full['candidate_id']}/links").json()
    assert links["vacancies"] == [{"id": other, "title": "Second vacancy"}]
    assert links["documents"] == [{"id": full["document_id"], "filename": "Full.pdf"}]
