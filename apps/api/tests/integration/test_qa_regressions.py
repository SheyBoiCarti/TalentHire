"""Integration regression tests for TH-01 through TH-13."""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import text

from app.integrations.ai.errors import ProviderError
from app.integrations.ai.ports import Provenance, StructuredResult
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileVersion
from app.modules.evaluation.ranking import advance_rankings
from app.modules.evaluation.ranking_scoring import RANKING_VERSION
from app.modules.evaluation.work_evidence import ExperienceScopeDecisions
from app.modules.retrieval.models import EmbeddingGeneration
from app.modules.retrieval.reindex import ReindexService
from app.modules.settings import service as settings_service
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import ConfigWrite, ProbeResult
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import SettingsService
from app.modules.vacancies.criteria import normalize_legacy_criterion
from app.modules.vacancies.suggestion_models import SuggestionRun
from app.workers.main import heartbeat
from tests.fixtures.synthetic_documents import make_docx, make_pdf, make_scan_pdf


def _configure_llm(db_factory: Any, *, revision: int = 1) -> None:
    with db_factory.begin() as session:
        setting = session.get(AISetting, 1)
        if setting is None:
            setting = AISetting(id=1)
            session.add(setting)
        setting.llm = {
            "config": {
                "provider": "openrouter",
                "model": "anthropic/claude-haiku-5.5",
                "hosted": True,
                "destination_consent": True,
                "adapter_revision": "1",
            },
            "key_ref": "synthetic-key-ref",
        }
        setting.llm_revision = revision


def _configure_embeddings(db_factory: Any, identity: str) -> None:
    with db_factory.begin() as session:
        gen = EmbeddingGeneration(identity_hash=identity, dimension=2, identity={})
        session.add(gen)
        session.flush()
        setting = session.get_one(AISetting, 1)
        setting.active_generation_id = gen.id
        setting.embedding_revision = 1
        setting.embedding = {"config": {"provider": "ollama", "model": "emb", "hosted": False}}


def _scope_response(request, schema, match):
    criteria = json.loads(request.blocks[0].text)
    records = json.loads(request.blocks[1].text)
    decisions = []
    for criterion in criteria:
        for record in records:
            quote = match(criterion["scope_description"], record["evidence_excerpts"])
            decisions.append({
                "criterion_id": criterion["criterion_id"], "record_id": record["record_id"],
                "decision": "include" if quote else "exclude", "quote": quote,
            })
    return _assessment_response(request, schema, decisions)


def _assessment_response(request, schema, decisions):
    return StructuredResult(
        schema.model_validate({"decisions": decisions}),
        Provenance("fixture", "local", "m", "1", request.prompt_revision), {},
    )


def _requirements_response(request, schema, find_quote):
    decisions = []
    passages = {block.id: block.text for block in request.blocks[1:]}
    for requirement in json.loads(request.blocks[0].text):
        state, quote, action, obj, passage_id = "no_evidence", "", "", "", ""
        for pid in requirement["allowed_passages"]:
            match = find_quote(requirement, passages[pid])
            if match:
                state, quote, action, obj = match
                passage_id = pid
                break
        decisions.append({
            "criterion_id": requirement["criterion_id"], "state": state,
            "passage_id": passage_id, "quote": quote, "action": action, "object": obj,
        })
    return _assessment_response(request, schema, decisions)


def _drain(ctx: WorkerContext) -> None:
    while run_once(ctx, registry):
        pass
    advance_rankings(ctx.factory)
    while run_once(ctx, registry):
        pass
    advance_rankings(ctx.factory)


def _create_vacancy(client: Any, title: str = "Data Reliability Engineer", description: str = "") -> str:
    resp = client.post("/api/v1/vacancies", json={"title": title, "description": description})
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


def _approve_criteria(client: Any, vacancy_id: str, criteria: list[dict[str, Any]]) -> int:
    rev = client.get(f"/api/v1/vacancies/{vacancy_id}").json()["revision"]
    resp = client.post(
        f"/api/v1/vacancies/{vacancy_id}/criteria/draft/approve",
        json={"expected_revision": rev, "criteria": [normalize_legacy_criterion(c) for c in criteria]},
    )
    assert resp.status_code == 200, resp.text
    return int(resp.json()["ordinal"])


def test_th01_provider_failure_vs_parser_failure_and_retry_recovery(client, db_factory) -> None:
    _configure_llm(db_factory, revision=1)
    vacancy_id = _create_vacancy(client)
    base = f"/api/v1/vacancies/{vacancy_id}"

    readable_pdf = make_pdf("I used Python to build daily pipelines.")
    blank_pdf = make_scan_pdf(1)

    upload = client.post(
        f"{base}/uploads",
        files=[
            ("files", ("Aria Bennett.pdf", readable_pdf, "application/pdf")),
            ("files", ("Oscar Vale unreadable.pdf", blank_pdf, "application/pdf")),
        ],
    )
    assert upload.status_code == 202
    aria_receipt, oscar_receipt = upload.json()["receipts"]

    class _FailingProvider:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            raise ProviderError("unsupported_model")

    ctx = WorkerContext(
        factory=db_factory,
        queue=Queue(db_factory, registry),
        provider_factory=_FailingProvider(),
    )
    _drain(ctx)

    ranking = client.get(f"{base}/ranking?mode=all").json()
    assert ranking["counts"]["extraction_failed"] == 1
    assert ranking["counts"]["needs_file"] == 1

    failed_page = client.get(f"{base}/ranking?mode=extraction_failed").json()
    assert [a["application_id"] for a in failed_page["applicants"]] == [aria_receipt["application_id"]]
    assert failed_page["applicants"][0]["error"] == "unsupported_model"

    needs_file_page = client.get(f"{base}/ranking?mode=needs_file").json()
    assert [a["application_id"] for a in needs_file_page["applicants"]] == [oscar_receipt["application_id"]]
    assert needs_file_page["applicants"][0]["error"] == "empty_document"

    # Recover provider settings and retry Aria's existing application/document without re-uploading
    _configure_llm(db_factory, revision=2)

    class _WorkingProvider:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            block = request.blocks[0]
            s = block.text.index("Python")
            value = schema.model_validate({
                "suggested_display_name": "Aria Bennett",
                "attributes": [{
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [{"block_id": block.id, "start": s, "end": s + 6, "excerpt": "Python"}],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                }],
            })
            return StructuredResult(value, Provenance("openrouter", "https://openrouter.ai/api/v1", "gpt-4.1-mini", "1", "extract_v2"), {})

    retry = client.post(f"{base}/applications/{aria_receipt['application_id']}/cv/retry")
    assert retry.status_code == 202
    ctx_ok = WorkerContext(
        factory=db_factory,
        queue=Queue(db_factory, registry),
        provider_factory=_WorkingProvider(),
    )
    _drain(ctx_ok)

    _approve_criteria(client, vacancy_id, [{
        "id": str(uuid4()),
        "name": "Python",
        "priority": "mandatory",
        "weight": 100,
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "Python"},
    }])
    _drain(ctx_ok)

    recovered = client.get(f"{base}/ranking?mode=all").json()
    assert recovered["counts"]["extraction_failed"] == 0
    assert recovered["counts"]["needs_file"] == 1
    assert recovered["counts"]["ranked"] == 1
    aria_row = next(a for a in recovered["applicants"] if a["application_id"] == aria_receipt["application_id"])
    assert aria_row["score"] == 100
    assert aria_row["candidate_id"] == aria_receipt["candidate_id"]


def test_th02_unrelated_citation_stays_unscoreable_and_earns_zero_through_approval(client, db_factory) -> None:
    _configure_llm(db_factory)
    vacancy_id = _create_vacancy(client)
    base = f"/api/v1/vacancies/{vacancy_id}"
    cv_pdf = make_pdf("Kubernetes is listed in my skills inventory.")
    upload = client.post(f"{base}/uploads", files=[("files", ("Aria.pdf", cv_pdf, "application/pdf"))])
    receipt = upload.json()["receipts"][0]

    class _CrossCitedLLM:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            block = request.blocks[0]
            span = {"block_id": block.id, "start": 0, "end": len(block.text), "excerpt": block.text}
            value = schema.model_validate({
                "suggested_display_name": "Aria Bennett",
                "attributes": [
                    {"kind": "skill", "facts": {"name": "Kubernetes"}, "evidence": [span]},
                    {"kind": "skill", "facts": {"name": "Python"}, "evidence": [span]},
                ],
            })
            return StructuredResult(value, Provenance("openrouter", "https://openrouter.ai/api/v1", "gemini", "1", "extract_v2"), {})

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_CrossCitedLLM())
    _drain(ctx)

    profile = client.get(f"/api/v1/profiles/{receipt['candidate_id']}").json()
    k8s = next(a for a in profile["attributes"] if a["facts"]["name"] == "Kubernetes")
    py = next(a for a in profile["attributes"] if a["facts"]["name"] == "Python")
    assert k8s["scoreable"] is True
    assert py["scoreable"] is False
    assert py["unscoreable_reason"] == "unrelated_evidence"

    # Approving profile keeps unrelated Python unscoreable
    approved = client.post(f"/api/v1/profiles/{profile['id']}/approve", json={"expected_revision": profile["revision"]})
    assert approved.status_code == 200
    py_approved = next(a for a in approved.json()["attributes"] if a["facts"]["name"] == "Python")
    assert py_approved["scoreable"] is False

    _approve_criteria(client, vacancy_id, [{
        "id": str(uuid4()),
        "name": "Python",
        "priority": "mandatory",
        "weight": 100,
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "Python"},
    }])
    _drain(ctx)

    match = client.get(f"{base}/applications/{receipt['application_id']}/match").json()
    assert match["score"] is None
    assert match["criteria"][0]["earned_points"] == 0


def test_th03_correction_refreshes_match_without_losing_shortlist_or_notes(client, db_factory) -> None:
    _configure_llm(db_factory)
    vacancy_id = _create_vacancy(client)
    base = f"/api/v1/vacancies/{vacancy_id}"
    cv_pdf = make_pdf("Data Engineer | Juniper Ledger | Full-time | January 2020 - December 2023. I used Python.")
    receipt = client.post(f"{base}/uploads", files=[("files", ("Aria.pdf", cv_pdf, "application/pdf"))]).json()["receipts"][0]

    class _AriaLLM:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            if schema is ExperienceScopeDecisions:
                return _scope_response(
                    request, schema,
                    lambda _, excerpts: "I used Python." if any("I used Python." in ex for ex in excerpts) else "",
                )
            block = request.blocks[0]
            value = schema.model_validate({
                "suggested_display_name": "Aria Bennett",
                "attributes": [{
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [{"block_id": block.id, "start": block.text.index("I used"), "end": len(block.text), "excerpt": "I used Python."}],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                }],
            })
            return StructuredResult(value, Provenance("openrouter", "https://openrouter.ai/api/v1", "gemini", "1", "extract_v2"), {})

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_AriaLLM())
    _drain(ctx)

    _approve_criteria(client, vacancy_id, [{
        "id": str(uuid4()),
        "name": "Applied Python duration",
        "priority": "mandatory",
        "weight": 100,
        "evaluation_strategy": "skill_specific_experience",
        "evaluation_config": {
            "skill": "Python",
            "minimum_months": 24,
            "accepted_work_types": ["full_time"],
            "duration_policy_version": "calendar_month_union_v1",
        },
    }])
    _drain(ctx)

    app_id = receipt["application_id"]
    assert client.post(
        f"/api/v1/applications/{app_id}/review",
        json={"shortlisted": True, "reason": "Strong CV", "note": "Keep this note"},
    ).status_code == 201

    match_before = client.get(f"{base}/applications/{app_id}/match").json()
    profile = client.get(f"/api/v1/profiles/{match_before['correction_profile_id']}").json()
    full_block = match_before["document"]["blocks"][0]
    corr = client.post(
        f"/api/v1/profiles/{profile['id']}/correct-for-ranking",
        json={
            "expected_revision": profile["revision"],
            "reason": "Link dated employment record",
            "attributes": [
                {
                    "kind": "employment",
                    "facts": {
                        "title": "Data Engineer",
                        "employer": "Juniper Ledger",
                        "work_type": "full_time",
                        "start_date": {"value": "2020-01", "precision": "month"},
                        "end_date": {"value": "2023-12", "precision": "month"},
                        "skills": ["Python"],
                    },
                    "evidence": [{
                        "block_id": full_block["anchor"],
                        "start": 0,
                        "end": len(full_block["text"]),
                        "excerpt": full_block["text"],
                    }],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                    "confirmed": False,
                },
            ],
        },
    )
    assert corr.status_code == 201, corr.text
    _drain(ctx)

    match_after = client.get(f"{base}/applications/{app_id}/match").json()
    assert match_after["score"] == 100
    assert match_after["shortlisted"] is True
    reviews = client.get(f"/api/v1/applications/{app_id}/reviews").json()
    assert reviews[0]["note"] == "Keep this note"


def test_th04_pool_22_cvs_with_repeated_short_invalid_offsets_ranks_all_22(client, db_factory) -> None:
    _configure_llm(db_factory)
    vacancy_id = _create_vacancy(client, "Platform Support")
    base = f"/api/v1/vacancies/{vacancy_id}"
    _approve_criteria(
        client,
        vacancy_id,
        [
            {"id": str(uuid4()), "name": "SQL", "priority": "mandatory", "weight": 50, "evaluation_strategy": "skill_presence", "evaluation_config": {"skill": "SQL"}},
            {"id": str(uuid4()), "name": "Python", "priority": "mandatory", "weight": 50, "evaluation_strategy": "skill_presence", "evaluation_config": {"skill": "Python"}},
        ],
    )

    batch1_files = [
        (
            f"Candidate-{i:02}.pdf",
            make_pdf(
                f"Candidate {i}\nPlatform Support Associate | Orchard Desk {i}\n"
                "Full-time | April 2022 - July 2025\n"
                "Skills: SQL and ticket triage.\n"
                "I used SQL to investigate customer-reported reconciliation issues."
            ),
        )
        for i in range(1, 21)
    ]
    batch2_files = [
        (
            f"{name}.pdf",
            make_pdf(
                f"{name}\nPlatform Support Associate | Orchard Desk\n"
                "Full-time | April 2022 - July 2025\n"
                "Skills: SQL, Python and ticket triage.\n"
                "I used SQL to investigate customer-reported reconciliation issues.\n"
                "I built Python tooling to reproduce production data discrepancies."
            ),
        )
        for name in ("Vera Park", "Wes Finch")
    ]

    r1 = client.post(f"{base}/uploads", files=[("files", (n, b, "application/pdf")) for n, b in batch1_files])
    assert r1.status_code == 202
    r2 = client.post(f"{base}/uploads", files=[("files", (n, b, "application/pdf")) for n, b in batch2_files])
    assert r2.status_code == 202

    class _PoolLLM:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            block = request.blocks[0]
            attrs: list[dict[str, Any]] = [
                # Repeated bare "SQL" with invalid offsets (like Nico Field / Rhea Flint)
                {
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": [{"block_id": block.id, "start": 5, "end": 8, "excerpt": "SQL"}],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                }
            ]
            if "Python" in block.text:
                py_sent = "I built Python tooling to reproduce production data discrepancies."
                s = block.text.index(py_sent)
                attrs.append({
                    "kind": "skill",
                    "facts": {"name": "Python"},
                    "evidence": [{"block_id": block.id, "start": s, "end": s + len(py_sent), "excerpt": py_sent}],
                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False},
                })
            value = schema.model_validate({"suggested_display_name": block.text.splitlines()[0], "attributes": attrs})
            return StructuredResult(value, Provenance("openrouter", "https://openrouter.ai/api/v1", "gemini", "1", "extract_v2"), {})

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_PoolLLM())
    _drain(ctx)

    top = client.get(f"{base}/ranking?mode=top").json()
    assert top["counts"]["ranked"] == 22
    assert top["counts"]["insufficient"] == 0
    assert top["total_matching"] == 22
    assert len(top["applicants"]) == 20
    assert {a["name"] for a in top["applicants"][:2]} == {"Vera Park", "Wes Finch"}
    assert [a["score"] for a in top["applicants"][:2]] == [100.0, 100.0]
    assert all(a["score"] == 50.0 for a in top["applicants"][2:])


def test_th05_dismiss_single_suggestion_succeeds_while_others_remain(client, db_factory) -> None:
    desc = "Required: Python, SQL, and Kubernetes."
    vacancy_id = _create_vacancy(client, "Data Reliability Engineer", desc)
    p1_id = uuid4()
    p2_id = uuid4()
    run_id = uuid4()

    with db_factory.begin() as session:
        session.add(
            SuggestionRun(
                id=run_id,
                vacancy_id=uuid.UUID(vacancy_id),
                description_revision=0,
                llm_revision=1,
                provenance={"prompt_revision": "draft_v5"},
                job_id=uuid4(),
                draft={
                    "proposals": [
                        {
                            "id": str(p1_id),
                            "name": "Python",
                            "evaluation_strategy": "skill_presence",
                            "evaluation_config": {"skill": "Python"},
                            "source": {"block_id": "description:0", "start": 10, "end": 16, "excerpt": "Python"},
                            "clarifications": [],
                        },
                        {
                            "id": str(p2_id),
                            "name": "Kubernetes",
                            "evaluation_strategy": "skill_presence",
                            "evaluation_config": {"skill": "Kubernetes"},
                            "source": {"block_id": "description:0", "start": 27, "end": 37, "excerpt": "Kubernetes"},
                            "clarifications": [],
                        },
                    ],
                    "requirements_to_review": [],
                },
                stale=False,
                review_edited=False,
            )
        )

    # Save copied draft criteria onto the vacancy first
    rev = client.get(f"/api/v1/vacancies/{vacancy_id}").json()["revision"]
    copied_criteria = [{
        "id": str(uuid4()),
        "name": "Python",
        "priority": "mandatory",
        "weight": 100,
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "Python"},
    }]
    save_draft = client.put(
        f"/api/v1/vacancies/{vacancy_id}/criteria/draft",
        json={"expected_revision": rev, "criteria": copied_criteria},
    )
    assert save_draft.status_code == 200, save_draft.text

    # Dismiss one proposal while another remains -> previously HTTP 500
    dismiss_one = client.delete(f"/api/v1/vacancies/{vacancy_id}/suggestions/{run_id}?proposal_id={p2_id}")
    assert dismiss_one.status_code == 200, dismiss_one.text
    assert [p["id"] for p in dismiss_one.json()["draft"]["proposals"]] == [str(p1_id)]

    # Reload confirms persistence
    reloaded = client.get(f"/api/v1/vacancies/{vacancy_id}/suggestions").json()
    assert [p["id"] for p in reloaded["draft"]["proposals"]] == [str(p1_id)]

    # Dismiss final proposal also works
    dismiss_last = client.delete(f"/api/v1/vacancies/{vacancy_id}/suggestions/{run_id}?proposal_id={p1_id}")
    assert dismiss_last.status_code == 200, dismiss_last.text
    assert dismiss_last.json()["draft"]["proposals"] == []

    # Clear all suggestions also works and keeps copied draft criteria intact
    clear_all = client.delete(f"/api/v1/vacancies/{vacancy_id}/suggestions/{run_id}")
    assert clear_all.status_code == 200, clear_all.text
    assert clear_all.json()["draft"]["proposals"] == []

    vacancy_after = client.get(f"/api/v1/vacancies/{vacancy_id}").json()
    assert vacancy_after["latest_draft"] is not None
    assert len(vacancy_after["latest_draft"]["criteria"]) == 1
    assert vacancy_after["latest_draft"]["criteria"][0]["name"] == "Python"


def test_th06_duplicate_cv_detection_across_batches_within_batch_concurrent_and_override(client, db_factory) -> None:
    _configure_llm(db_factory)
    vacancy_id = _create_vacancy(client)
    other_vacancy_id = _create_vacancy(client, "Other Role")
    mara_pdf = make_pdf("Mara Velas\nData Engineer")
    other_pdf = make_pdf("Different candidate bytes")

    # 1. Initial upload with batch_id
    batch_id = str(uuid4())
    first = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads?batch_id={batch_id}",
        files=[("files", ("Mara Velas.pdf", mara_pdf, "application/pdf"))],
    )
    assert first.status_code == 202
    r_first = first.json()["receipts"][0]
    assert r_first["status"] == "accepted"

    # 2. Same-batch replay still returns original receipt
    replay = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads?batch_id={batch_id}",
        files=[("files", ("Mara Velas.pdf", mara_pdf, "application/pdf"))],
    )
    assert replay.status_code == 202
    assert replay.json() == first.json()

    # 3. New batch with identical bytes in the same vacancy surfaces duplicate
    second = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads",
        files=[("files", ("Mara copy.pdf", mara_pdf, "application/pdf"))],
    )
    assert second.status_code == 202
    r_dup = second.json()["receipts"][0]
    assert r_dup["status"] == "duplicate"
    assert r_dup["error"] == "duplicate_cv"
    assert r_dup["application_id"] == r_first["application_id"]
    assert r_dup["candidate_id"] == r_first["candidate_id"]
    assert r_dup["document_id"] == r_first["document_id"]

    # 4. Different file sharing the same filename is accepted as distinct
    same_name = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads",
        files=[("files", ("Mara Velas.pdf", other_pdf, "application/pdf"))],
    )
    assert same_name.status_code == 202
    assert same_name.json()["receipts"][0]["status"] == "accepted"
    assert same_name.json()["receipts"][0]["application_id"] != r_first["application_id"]

    # 5. Repeated identical files inside one batch: first accepted, second duplicate
    batch_dup_pdf = make_pdf("Repeated in same batch")
    in_batch = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads",
        files=[
            ("files", ("a.pdf", batch_dup_pdf, "application/pdf")),
            ("files", ("b.pdf", batch_dup_pdf, "application/pdf")),
        ],
    )
    assert [r["status"] for r in in_batch.json()["receipts"]] == ["accepted", "duplicate"]

    # 6. Overlapping concurrent submissions of same bytes in same vacancy serialize cleanly
    concurrent_pdf = make_pdf("Concurrent duplicate test")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(
            client.post,
            f"/api/v1/vacancies/{vacancy_id}/uploads",
            files=[("files", ("c1.pdf", concurrent_pdf, "application/pdf"))],
        )
        f2 = pool.submit(
            client.post,
            f"/api/v1/vacancies/{vacancy_id}/uploads",
            files=[("files", ("c2.pdf", concurrent_pdf, "application/pdf"))],
        )
        res1, res2 = f1.result().json()["receipts"][0], f2.result().json()["receipts"][0]
    assert sorted([res1["status"], res2["status"]]) == ["accepted", "duplicate"]

    # 7. Deliberate allow_duplicates=true creates a second application
    forced = client.post(
        f"/api/v1/vacancies/{vacancy_id}/uploads?allow_duplicates=true",
        files=[("files", ("Mara Velas.pdf", mara_pdf, "application/pdf"))],
    )
    assert forced.status_code == 202
    assert forced.json()["receipts"][0]["status"] == "accepted"
    assert forced.json()["receipts"][0]["application_id"] != r_first["application_id"]

    # 8. Separate vacancy allows uploading the same CV bytes
    other_vac = client.post(
        f"/api/v1/vacancies/{other_vacancy_id}/uploads",
        files=[("files", ("Mara Velas.pdf", mara_pdf, "application/pdf"))],
    )
    assert other_vac.status_code == 202
    assert other_vac.json()["receipts"][0]["status"] == "accepted"


def test_th08_reindex_confirmation_counts_only_current_approved_active_profiles(
    client, db_factory, tmp_path, monkeypatch
) -> None:
    monkeypatch.setitem(
        settings_service.PROBERS,
        "embedding",
        lambda cfg, key, **kw: ProbeResult(ok=True, dimension=3, identity="https://probed.example"),
    )
    service = SettingsService(db_factory, SecretStore(tmp_path / "secrets.json"))
    service.save(
        "embedding",
        ConfigWrite(
            provider="ollama",
            model="embed-v1",
            base_url="http://localhost:11434",
            hosted=False,
            destination_consent=False,
            dimension=3,
            expected_revision=0,
        ),
        expected_revision=0,
    )

    # Active candidate with two consecutive approved revisions (v1 then v2),
    # second active approved candidate (1 revision), and 1 deleting candidate (1 revision).
    with db_factory.begin() as session:
        from app.modules.documents.models import Document

        cand = Candidate(display_name="Active Two Approvals", status="active", revision=0)
        cand2 = Candidate(display_name="Active Second Candidate", status="active", revision=0)
        deleted_cand = Candidate(display_name="Deleted Candidate", status="deleting", revision=0)
        session.add_all([cand, cand2, deleted_cand])
        session.flush()

        doc1 = Document(
            id=uuid4(),
            candidate_id=cand.id,
            storage_key=uuid4(),
            safe_filename="a.pdf",
            media_type="application/pdf",
            sha256="h1",
            size_bytes=10,
            status="parsed",
        )
        doc2 = Document(
            id=uuid4(),
            candidate_id=deleted_cand.id,
            storage_key=uuid4(),
            safe_filename="d.pdf",
            media_type="application/pdf",
            sha256="h2",
            size_bytes=10,
            status="parsed",
        )
        doc3 = Document(
            id=uuid4(),
            candidate_id=cand2.id,
            storage_key=uuid4(),
            safe_filename="b.pdf",
            media_type="application/pdf",
            sha256="h3",
            size_bytes=10,
            status="parsed",
        )
        session.add_all([doc1, doc2, doc3])
        session.flush()

        pv1 = ProfileVersion(
            id=uuid4(),
            candidate_id=cand.id,
            document_id=doc1.id,
            ordinal=1,
            revision=0,
            base_candidate_revision=0,
            status="approved",
            provenance={},
        )
        pv2 = ProfileVersion(
            id=uuid4(),
            candidate_id=cand.id,
            document_id=doc1.id,
            ordinal=2,
            revision=0,
            base_candidate_revision=1,
            base_approved_profile_id=pv1.id,
            status="approved",
            provenance={},
        )
        pv_cand2 = ProfileVersion(
            id=uuid4(),
            candidate_id=cand2.id,
            document_id=doc3.id,
            ordinal=1,
            revision=0,
            base_candidate_revision=0,
            status="approved",
            provenance={},
        )
        pv_del = ProfileVersion(
            id=uuid4(),
            candidate_id=deleted_cand.id,
            document_id=doc2.id,
            ordinal=1,
            revision=0,
            base_candidate_revision=0,
            status="approved",
            provenance={},
        )
        session.add_all([pv1, pv2, pv_cand2, pv_del])
        session.flush()
        cand.approved_profile_version_id = pv2.id
        cand2.approved_profile_version_id = pv_cand2.id
        deleted_cand.approved_profile_version_id = pv_del.id

    reindex_status = ReindexService(db_factory).status()
    assert reindex_status.total == 2

    # Provider change confirmation matches reindex target count (2, not 4)
    resp = client.put(
        "/api/v1/settings/embedding",
        json={
            "provider": "ollama",
            "model": "embed-v2",
            "base_url": "http://localhost:11434",
            "hosted": False,
            "destination_consent": False,
            "expected_revision": 1,
            "confirm_reindex": False,
        },
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "reindex_confirmation_required"
    assert resp.json()["error"]["details"] == {"affected_count": 2}

    regen = client.post(
        "/api/v1/settings/embedding/regenerate",
        json={"expected_revision": 1, "confirm_reindex": False},
    )
    assert regen.status_code == 409
    assert regen.json()["error"]["details"] == {"affected_count": 2}


def test_th09_missing_hosted_consent_returns_actionable_validation_error(client) -> None:
    payload = {
        "provider": "openrouter",
        "model": "openai/gpt-4.1-mini",
        "hosted": True,
        "destination_consent": False,
        "api_key": "sk-test",
    }
    test_resp = client.post("/api/v1/settings/llm/test", json=payload)
    assert test_resp.status_code == 422
    assert test_resp.json()["error"]["code"] == "validation_error"
    assert "https://openrouter.ai/api/v1" in test_resp.json()["error"]["message"]
    assert "consent" in test_resp.json()["error"]["message"].lower()

    save_resp = client.put("/api/v1/settings/llm", json={**payload, "expected_revision": 0})
    assert save_resp.status_code == 422
    assert "https://openrouter.ai/api/v1" in save_resp.json()["error"]["message"]


def test_th10_and_th11_mateo_docx_denial_with_alternatives_and_team_work_passage(client, db_factory) -> None:
    _configure_llm(db_factory)
    _configure_embeddings(db_factory, "th11-gen")

    vacancy_id = _create_vacancy(client)
    base = f"/api/v1/vacancies/{vacancy_id}"
    mateo_docx = make_docx([
        "MATEO RIVERS",
        "Data Engineer | Fern Lab | Education",
        "Full-time | January 2024 - June 2024",
        "Skills inventory: Python, SQL, spreadsheets.",
        "I have never performed SQL query optimization.",
        "My team maintained a production data API. I documented user feedback.",
    ])
    receipt = client.post(
        f"{base}/uploads",
        files=[("files", ("Mateo Rivers.docx", mateo_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    ).json()["receipts"][0]

    class _MateoProvider:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] if "data API" in t else [0.0, 1.0] for t in texts]

        def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.0]

        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            if "attributes" in schema.model_fields:
                denial_block = next(b for b in request.blocks if "never performed SQL" in b.text)
                val = schema.model_validate({
                    "suggested_display_name": "MATEO RIVERS",
                    "attributes": [{
                        "kind": "skill",
                        "facts": {"name": "SQL"},
                        "evidence": [{"block_id": denial_block.id, "start": 0, "end": len(denial_block.text), "excerpt": denial_block.text}],
                        "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": True},
                    }],
                })
                return StructuredResult(val, Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"), {})
            def find_quote(requirement, passage):
                if "SQL" in requirement["requirement"] and "never performed SQL" in passage:
                    return "related", "I have never performed SQL query optimization.", "", ""
                if "data APIs" in requirement["requirement"] and "My team maintained" in passage:
                    return "demonstrated", "My team maintained a production data API.", "maintained", "production data API"
                return None

            return _requirements_response(request, schema, find_quote)

    _approve_criteria(
        client,
        vacancy_id,
        [
            {
                "id": str(uuid4()),
                "name": "SQL query optimization",
                "priority": "mandatory",
                "weight": 50,
                "evaluation_strategy": "skill_context",
                "evaluation_config": {
                    "skill": "SQL",
                    "alternative_skills": ["PostgreSQL", "MySQL"],
                    "evidence_terms": [["query optimization"], ["production"]],
                },
            },
            {
                "id": str(uuid4()),
                "name": "Built production data APIs",
                "priority": "preferred",
                "weight": 50,
                "evaluation_strategy": "work_evidence",
                "evaluation_config": {"requirement": "Built and maintained production data APIs"},
            },
        ],
    )
    provider = _MateoProvider()
    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=provider)
    _drain(ctx)

    match = client.get(f"{base}/applications/{receipt['application_id']}/match").json()
    assert match["score"] is None
    sql_crit, api_crit = match["criteria"]
    assert sql_crit["state"] == "needs_review"
    assert sql_crit["citations"][0]["excerpt"] == "I have never performed SQL query optimization."

    assert api_crit["state"] == "needs_review"
    assert api_crit["earned_points"] == 0
    assert api_crit["reason_code"] == "work_evidence_related"
    assert "My team maintained a production data API" in api_crit["citations"][0]["excerpt"]


def test_th12_worker_health_distinguishes_database_from_worker_availability(client, db_factory) -> None:
    # Base health reports database ready even when no worker heartbeat exists
    assert client.get("/api/v1/health").json() == {"status": "ok", "database": "ready"}
    wh_missing = client.get("/api/v1/health/worker")
    assert wh_missing.status_code == 200
    assert wh_missing.json()["worker"] == "unavailable"

    # Stale heartbeat (> 60s old) reports unavailable
    with db_factory.begin() as session:
        stale_ts = datetime.now(UTC) - timedelta(seconds=120)
        session.execute(
            text(
                "INSERT INTO worker_heartbeat(singleton, last_seen_at) VALUES(true, :ts) "
                "ON CONFLICT(singleton) DO UPDATE SET last_seen_at = EXCLUDED.last_seen_at"
            ),
            {"ts": stale_ts},
        )
    wh_stale = client.get("/api/v1/health/worker").json()
    assert wh_stale["worker"] == "unavailable"
    assert wh_stale["last_seen_at"] is not None

    # Live worker heartbeat reports ready
    heartbeat(db_factory)
    wh_ready = client.get("/api/v1/health/worker").json()
    assert wh_ready["worker"] == "ready"
    assert wh_ready["last_seen_at"] is not None


def test_th13_match_status_reflects_settled_and_pending_revisions(client, db_factory) -> None:
    _configure_llm(db_factory)
    vacancy_id = _create_vacancy(client)
    base = f"/api/v1/vacancies/{vacancy_id}"
    cv_pdf = make_pdf("Built SQL reports.")
    receipt = client.post(f"{base}/uploads", files=[("files", ("Candidate.pdf", cv_pdf, "application/pdf"))]).json()["receipts"][0]
    app_id = receipt["application_id"]

    class _SimpleLLM:
        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            block = request.blocks[0]
            s = block.text.index("SQL")
            val = schema.model_validate({
                "suggested_display_name": "Candidate",
                "attributes": [{
                    "kind": "skill",
                    "facts": {"name": "SQL"},
                    "evidence": [{"block_id": block.id, "start": s, "end": s + 3, "excerpt": "SQL"}],
                    "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                }],
            })
            return StructuredResult(val, Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"), {})

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_SimpleLLM())

    # While extraction job is queued -> pending is True
    queued_status = client.get(f"{base}/applications/{app_id}/match/status").json()
    assert queued_status["pending"] is True

    _drain(ctx)
    _approve_criteria(client, vacancy_id, [{
        "id": str(uuid4()),
        "name": "SQL",
        "priority": "mandatory",
        "weight": 100,
        "evaluation_strategy": "skill_presence",
        "evaluation_config": {"skill": "SQL"},
    }])
    pending_eval = client.get(f"{base}/applications/{app_id}/match/status").json()
    assert pending_eval["pending"] is True

    _drain(ctx)
    settled = client.get(f"{base}/applications/{app_id}/match/status").json()
    assert settled["pending"] is False
    assert settled["criteria_version"] == 1
    assert settled["shortlisted"] is False
    assert settled["review_count"] == 0

    # Second-tab review action updates review_count & shortlisted in lightweight status
    assert client.post(
        f"/api/v1/applications/{app_id}/review",
        json={"shortlisted": True, "reason": "Shortlisted in tab 2", "note": "Good"},
    ).status_code == 201
    updated = client.get(f"{base}/applications/{app_id}/match/status").json()
    assert updated["shortlisted"] is True
    assert updated["review_count"] == 1
    assert updated["pending"] is False


def _make_multiline_pdf(pages: list[str]) -> bytes:
    import io

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for page_text in pages:
        page = writer.add_blank_page(width=400, height=400)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})
        })
        ops = ["BT /F1 12 Tf 10 350 Td"]
        for idx, line in enumerate(page_text.splitlines()):
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if idx > 0:
                ops.append("0 -14 Td")
            ops.append(f"({escaped}) Tj")
        ops.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_th_l01_aria_imperfect_oscar_replacement_and_extraction_gaps_end_to_end(client, db_factory) -> None:
    _configure_llm(db_factory)
    _configure_embeddings(db_factory, "th-l01-gen")

    vacancy_id = _create_vacancy(client, "Data Reliability Engineer")
    base = f"/api/v1/vacancies/{vacancy_id}"

    aria_p1 = (
        "ARIA BENNETT\n"
        "Data Engineer | Juniper Ledger | Financial Services\n"
        "Full-time | January 2020 - December 2023\n"
        "I used Python to build and maintain daily ledger ingestion pipelines.\n"
        "I performed SQL query optimization for production reconciliation jobs.\n"
        "I built and maintained production data APIs for account reconciliation.\n"
        "Contract Data Engineer | March 2021 - February 2022\n"
        "I used Python for parallel batch-processing work during that period."
    )
    aria_p2 = (
        "ARIA BENNETT | EDUCATION AND CERTIFICATIONS\n"
        "Bachelor of Science in Computer Science, North Harbor College, 2018\n"
        "AWS Certified Data Engineer - Associate, 2024\n"
        "Kubernetes is listed in my skills inventory."
    )
    oscar_p1 = (
        "OSCAR VALE\n"
        "Data Engineer | Birch Trading | Financial Services\n"
        "Full-time | January 2021 - June 2023\n"
        "I used Python for reconciliation and SQL query optimization in production.\n"
        "Bachelor of Science in Computer Science, Granite College, 2017\n"
        "I built and maintained production data APIs for cash reconciliation."
    )
    unrepaired_p1 = (
        "UNREPAIRED CANDIDATE\n"
        "I used Python for reporting."
    )

    aria_pdf = _make_multiline_pdf([aria_p1, aria_p2])
    oscar_blank = make_scan_pdf(1)
    oscar_good = _make_multiline_pdf([oscar_p1])
    unrepaired_pdf = _make_multiline_pdf([unrepaired_p1])

    upload = client.post(
        f"{base}/uploads",
        files=[
            ("files", ("Aria Bennett.pdf", aria_pdf, "application/pdf")),
            ("files", ("Oscar Vale.pdf", oscar_blank, "application/pdf")),
            ("files", ("Unrepaired.pdf", unrepaired_pdf, "application/pdf")),
        ],
    )
    assert upload.status_code == 202
    aria_receipt, oscar_receipt, unrepaired_receipt = upload.json()["receipts"]

    # Replace Oscar's blank PDF and verify original application_id is preserved
    replaced = client.post(
        f"{base}/applications/{oscar_receipt['application_id']}/cv",
        files={"files": ("Oscar Vale replacement.pdf", oscar_good, "application/pdf")},
    )
    assert replaced.status_code == 202
    assert replaced.json()["application_id"] == oscar_receipt["application_id"]

    def _span(block_id: str, src: str, text: str) -> dict[str, Any]:
        s = src.index(text)
        return {"block_id": block_id, "start": s, "end": s + len(text), "excerpt": text}

    class _Provider:
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] if "data API" in t else [0.0, 1.0] for t in texts]

        def embed_query(self, text: str) -> list[float]:
            return [1.0, 0.0]

        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            if schema is ExperienceScopeDecisions:
                def scope_quote(scope, excerpts):
                    term = {
                        "Using Python": "I used Python", "Role: Data Engineer": "Data Engineer",
                        "Industry: Financial Services": "Financial Services",
                    }[scope]
                    return next((line for ex in excerpts for line in ex.splitlines() if term in line), "")

                return _scope_response(request, schema, scope_quote)
            if "decisions" in schema.model_fields:
                def find_quote(requirement, passage):
                    query = requirement["requirement"]
                    for line in passage.splitlines():
                        if "SQL" in query and "SQL query optimization" in line:
                            action = "performed" if "I performed" in line else "used"
                            return "demonstrated", line, action, "SQL query optimization"
                        if "Computer Science" in query and "Bachelor of Science" in line:
                            return "demonstrated", line, "", ""
                        if "AWS" in query and "AWS Certified" in line:
                            return "demonstrated", line, "", ""
                        if "data APIs" in query and "I built and maintained production data APIs" in line:
                            return "demonstrated", line, "built", "production data APIs"
                    return None

                return _requirements_response(request, schema, find_quote)

            all_text = "\n".join(b.text for b in request.blocks)
            if request.prompt_revision == "extract_v2_evidence_repair":
                if "ARIA BENNETT" in all_text:
                    return StructuredResult(
                        schema.model_validate({
                            "attributes": [
                                {
                                    "kind": "employment",
                                    "facts": {
                                        "title": "Data Engineer",
                                        "employer": "Juniper Ledger",
                                        "industry": "Financial Services",
                                        "work_type": "full_time",
                                        "start_date": {"value": "2020-01", "precision": "month"},
                                        "end_date": {"value": "2023-12", "precision": "month"},
                                        "skills": ["Python", "SQL"],
                                        "role_labels": ["Data Engineer"],
                                    },
                                    "evidence": [
                                        _span("pdf:p1:b1", aria_p1, "Data Engineer | Juniper Ledger | Financial Services"),
                                        _span("pdf:p1:b1", aria_p1, "Full-time | January 2020 - December 2023"),
                                        _span("pdf:p1:b1", aria_p1, "I used Python to build and maintain daily ledger ingestion pipelines."),
                                        _span("pdf:p1:b1", aria_p1, "I performed SQL query optimization for production reconciliation jobs."),
                                    ],
                                },
                                {
                                    "kind": "employment",
                                    "facts": {
                                        "title": "Data Engineer",
                                        "work_type": "contract",
                                        "start_date": {"value": "2021-03", "precision": "month"},
                                        "end_date": {"value": "2022-02", "precision": "month"},
                                        "skills": ["Python"],
                                    },
                                    "evidence": [
                                        _span("pdf:p1:b1", aria_p1, "Contract Data Engineer | March 2021 - February 2022"),
                                        _span("pdf:p1:b1", aria_p1, "I used Python for parallel batch-processing work during that period."),
                                    ],
                                },
                                {
                                    "kind": "education",
                                    "facts": {
                                        "degree": "Bachelor of Science",
                                        "field_of_study": "Computer Science",
                                        "institution": "North Harbor College",
                                        "end_date": {"value": "2018", "precision": "year"},
                                    },
                                    "evidence": [_span("pdf:p2:b1", aria_p2, "Bachelor of Science in Computer Science, North Harbor College, 2018")],
                                },
                                {
                                    "kind": "certification",
                                    "facts": {
                                        "name": "AWS Certified Data Engineer - Associate",
                                        "issue_date": {"value": "2024", "precision": "year"},
                                    },
                                    "evidence": [_span("pdf:p2:b1", aria_p2, "AWS Certified Data Engineer - Associate, 2024")],
                                },
                                {
                                    "kind": "skill",
                                    "facts": {"name": "Python"},
                                    "evidence": [_span("pdf:p1:b1", aria_p1, "I used Python to build and maintain daily ledger ingestion pipelines.")],
                                    "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                                },
                            ]
                        }),
                        Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2_evidence_repair"),
                        {},
                    )
                return StructuredResult(
                    schema.model_validate({"attributes": []}),
                    Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2_evidence_repair"),
                    {},
                )

            if "ARIA BENNETT" in all_text:
                return StructuredResult(
                    schema.model_validate({
                        "suggested_display_name": "ARIA BENNETT",
                        "attributes": [
                            {
                                "kind": "employment",
                                "facts": {
                                    "title": "Data Engineer",
                                    "employer": "Juniper Ledger",
                                    "industry": "Financial Services",
                                    "work_type": "full_time",
                                    "start_date": {"value": "2020-01", "precision": "month"},
                                    "end_date": {"value": "2023-12", "precision": "month"},
                                    "skills": ["Python", "SQL"],
                                    "role_labels": ["Data Engineer"],
                                },
                                "evidence": [_span("pdf:p1:b1", aria_p1, "I used Python to build and maintain daily ledger ingestion pipelines.")],
                            },
                            {
                                "kind": "employment",
                                "facts": {
                                    "title": "Data Engineer",
                                    "work_type": "contract",
                                    "start_date": {"value": "2021-03", "precision": "month"},
                                    "end_date": {"value": "2022-02", "precision": "month"},
                                    "skills": ["Python"],
                                },
                                "evidence": [_span("pdf:p1:b1", aria_p1, "I used Python for parallel batch-processing work during that period.")],
                            },
                            {
                                "kind": "education",
                                "facts": {"degree": "Bachelor of Science", "field_of_study": "Computer Science", "institution": "North Harbor College", "end_date": {"value": "2018", "precision": "year"}},
                                "evidence": [],
                            },
                            {
                                "kind": "certification",
                                "facts": {"name": "AWS Certified Data Engineer - Associate", "issue_date": {"value": "2024", "precision": "year"}},
                                "evidence": [],
                            },
                            {
                                "kind": "skill",
                                "facts": {"name": "Python"},
                                "evidence": [
                                    {"block_id": "pdf:p1:b1", "start": 36, "end": 42, "excerpt": "Python"},
                                    {"block_id": "pdf:p1:b1", "start": 167, "end": 173, "excerpt": "Python"},
                                ],
                                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                            },
                            {
                                "kind": "skill",
                                "facts": {"name": "Kubernetes"},
                                "evidence": [_span("pdf:p2:b1", aria_p2, "Kubernetes is listed in my skills inventory.")],
                            },
                            {
                                "kind": "skill",
                                "facts": {"name": "SQL"},
                                "evidence": [_span("pdf:p1:b1", aria_p1, "I performed SQL query optimization for production reconciliation jobs.")],
                                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                            },
                        ],
                    }),
                    Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"),
                    {},
                )
            if "OSCAR VALE" in all_text:
                joined = (
                    "Data Engineer | Birch Trading | Financial Services\n"
                    "Full-time | January 2021 - June 2023\n"
                    "I used Python for reconciliation and SQL query optimization in production.\n"
                    "I built and maintained production data APIs for cash reconciliation."
                )
                return StructuredResult(
                    schema.model_validate({
                        "suggested_display_name": "OSCAR VALE",
                        "attributes": [
                            {
                                "kind": "employment",
                                "facts": {
                                    "title": "Data Engineer",
                                    "employer": "Birch Trading",
                                    "industry": "Financial Services",
                                    "work_type": "full_time",
                                    "start_date": {"value": "2021-01", "precision": "month"},
                                    "end_date": {"value": "2023-06", "precision": "month"},
                                    "skills": [],
                                },
                                "evidence": [{"block_id": "pdf:p1:b1", "start": 28, "end": 207, "excerpt": joined}],
                            },
                            {
                                "kind": "skill",
                                "facts": {"name": "Python"},
                                "evidence": [_span("pdf:p1:b1", oscar_p1, "I used Python for reconciliation and SQL query optimization in production.")],
                                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                            },
                            {
                                "kind": "skill",
                                "facts": {"name": "SQL"},
                                "evidence": [_span("pdf:p1:b1", oscar_p1, "I used Python for reconciliation and SQL query optimization in production.")],
                                "claim_context": {"claim_type": "contextual_evidence", "responsibility": "individual"},
                            },
                            {
                                "kind": "education",
                                "facts": {"degree": "Bachelor of Science", "field_of_study": "Computer Science", "institution": "Granite College", "end_date": {"value": "2017", "precision": "year"}},
                                "evidence": [_span("pdf:p1:b1", oscar_p1, "Bachelor of Science in Computer Science, Granite College, 2017")],
                            },
                        ],
                    }),
                    Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"),
                    {},
                )
            return StructuredResult(
                schema.model_validate({
                    "suggested_display_name": "UNREPAIRED CANDIDATE",
                    "attributes": [{
                        "kind": "employment",
                        "facts": {
                            "title": "Data Engineer",
                            "work_type": "full_time",
                            "start_date": {"value": "2020-01", "precision": "month"},
                            "end_date": {"value": "2023-12", "precision": "month"},
                            "skills": ["Python"],
                        },
                        "evidence": [_span("pdf:p1:b1", unrepaired_p1, "I used Python for reporting.")],
                    }],
                }),
                Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"),
                {},
            )

    _approve_criteria(
        client,
        vacancy_id,
        [
            {"id": str(uuid4()), "name": "Applied Python duration", "priority": "mandatory", "weight": 20, "evaluation_strategy": "skill_specific_experience", "evaluation_config": {"skill": "Python", "minimum_months": 24, "accepted_work_types": ["full_time"], "duration_policy_version": "calendar_month_union_v1"}},
            {"id": str(uuid4()), "name": "SQL query optimization", "priority": "mandatory", "weight": 25, "evaluation_strategy": "skill_context", "evaluation_config": {"skill": "SQL", "alternative_skills": ["PostgreSQL", "MySQL"], "evidence_terms": [["query optimization", "query tuning"], ["production"]]}},
            {"id": str(uuid4()), "name": "Computer Science degree", "priority": "mandatory", "weight": 10, "evaluation_strategy": "qualification", "evaluation_config": {"accepted_names": ["Computer Science"]}},
            {"id": str(uuid4()), "name": "AWS Data Engineer certification", "priority": "preferred", "weight": 10, "evaluation_strategy": "certification", "evaluation_config": {"accepted_names": ["AWS Certified Data Engineer - Associate"]}},
            {"id": str(uuid4()), "name": "Built production data APIs", "priority": "preferred", "weight": 15, "evaluation_strategy": "work_evidence", "evaluation_config": {"requirement": "Built and maintained production data APIs"}},
            {"id": str(uuid4()), "name": "Overall professional experience", "priority": "preferred", "weight": 5, "evaluation_strategy": "total_work_experience", "evaluation_config": {"minimum_months": 24, "accepted_work_types": ["full_time", "contract"], "duration_policy_version": "calendar_month_union_v1"}},
            {"id": str(uuid4()), "name": "Data Engineer role duration", "priority": "preferred", "weight": 5, "evaluation_strategy": "role_relevant_experience", "evaluation_config": {"accepted_roles": ["Data Engineer"], "minimum_months": 24, "accepted_work_types": ["full_time"], "duration_policy_version": "calendar_month_union_v1"}},
            {"id": str(uuid4()), "name": "Financial Services tenure", "priority": "preferred", "weight": 5, "evaluation_strategy": "industry_specific_experience", "evaluation_config": {"accepted_industries": ["Financial Services"], "minimum_months": 24, "accepted_work_types": ["full_time"], "duration_policy_version": "calendar_month_union_v1"}},
            {"id": str(uuid4()), "name": "Kubernetes familiarity", "priority": "preferred", "weight": 5, "evaluation_strategy": "skill_presence", "evaluation_config": {"skill": "Kubernetes"}},
        ],
    )

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_Provider())
    _drain(ctx)

    aria_match = client.get(f"{base}/applications/{aria_receipt['application_id']}/match").json()
    assert aria_match["score"] == 100
    assert [c["earned_points"] for c in aria_match["criteria"]] == [20, 25, 10, 10, 15, 5, 5, 5, 5]

    oscar_match = client.get(f"{base}/applications/{oscar_receipt['application_id']}/match").json()
    assert oscar_match["score"] == 85
    assert [c["earned_points"] for c in oscar_match["criteria"]] == [20, 25, 10, 0, 15, 5, 5, 5, 0]

    unrepaired_match = client.get(f"{base}/applications/{unrepaired_receipt['application_id']}/match").json()
    assert unrepaired_match["score"] is None
    assert unrepaired_match["criteria"][0]["earned_points"] == 0
    unrepaired_profile = client.get(f"/api/v1/profiles/{unrepaired_receipt['candidate_id']}").json()
    assert set(unrepaired_profile["attributes"][0]["extraction_gaps"]) >= {"title", "work_type", "start_date", "end_date"}


def test_th_r01_workspace_upgrade_and_th_l02_mateo_inventory_with_denial(client, db_factory) -> None:
    from app.modules.candidates.profile_models import ProfileAttribute
    from app.modules.evaluation.ranking_models import RankingResult, RankingRun

    _configure_llm(db_factory)
    _configure_embeddings(db_factory, "workspace-upgrade")
    vacancy_id = _create_vacancy(client, "Python and SQL Engineer")
    base = f"/api/v1/vacancies/{vacancy_id}"

    colleague_docx = make_docx([
        "Colleague Boundary",
        "I built dashboards, while a colleague used Python to automate production reconciliation.",
    ])
    personal_docx = make_docx([
        "Personal Boundary",
        "I used Python to automate production reconciliation.",
    ])
    mateo_docx = make_docx([
        "MATEO RIVERS",
        "Skills inventory: Python, SQL, spreadsheets.",
        "I have never performed SQL query optimization.",
    ])

    upload = client.post(
        f"{base}/uploads",
        files=[
            ("files", ("Colleague Boundary.docx", colleague_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("Personal Boundary.docx", personal_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("Mateo Rivers.docx", mateo_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ],
    )
    assert upload.status_code == 202
    col_r, per_r, mat_r = upload.json()["receipts"]

    class _Provider:
        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

        def generate_structured_output(self, request: Any, schema: Any) -> StructuredResult:
            if "decisions" in schema.model_fields:
                def find_quote(requirement, passage):
                    query = requirement["requirement"]
                    if "Python" in query and "production reconciliation" in passage:
                        return "demonstrated", passage, "used", "Python"
                    if "SQL" in query and "never performed SQL" in passage:
                        return "related", passage, "", ""
                    return None

                return _requirements_response(request, schema, find_quote)
            text = "\n".join(b.text for b in request.blocks)
            if "colleague used Python" in text:
                b = next(blk for blk in request.blocks if "colleague used Python" in blk.text)
                val = schema.model_validate({
                    "attributes": [{
                        "kind": "skill",
                        "facts": {"name": "Python"},
                        "evidence": [{"block_id": b.id, "start": 0, "end": len(b.text), "excerpt": b.text}],
                        "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                    }]
                })
            elif "I used Python" in text:
                b = next(blk for blk in request.blocks if "I used Python" in blk.text)
                val = schema.model_validate({
                    "attributes": [{
                        "kind": "skill",
                        "facts": {"name": "Python"},
                        "evidence": [{"block_id": b.id, "start": 0, "end": len(b.text), "excerpt": b.text}],
                        "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                    }]
                })
            else:
                inv_b = next(blk for blk in request.blocks if "Skills inventory" in blk.text)
                den_b = next(blk for blk in request.blocks if "never performed SQL" in blk.text)
                val = schema.model_validate({
                    "suggested_display_name": "MATEO RIVERS",
                    "attributes": [
                        {
                            "kind": "skill",
                            "facts": {"name": "SQL"},
                            "evidence": [{"block_id": inv_b.id, "start": 0, "end": len(inv_b.text), "excerpt": inv_b.text}],
                            "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
                        },
                        {
                            "kind": "skill",
                            "facts": {"name": "SQL query optimization"},
                            "evidence": [{"block_id": den_b.id, "start": 0, "end": len(den_b.text), "excerpt": den_b.text}],
                            "claim_context": {"claim_type": "self_reported_claim", "responsibility": "individual", "negated": True},
                        },
                    ],
                })
            return StructuredResult(val, Provenance("openrouter", "https://openrouter.ai/api/v1", "m", "1", "extract_v2"), {})

    ctx = WorkerContext(factory=db_factory, queue=Queue(db_factory, registry), provider_factory=_Provider())
    _drain(ctx)

    _approve_criteria(
        client,
        vacancy_id,
        [
            {"id": str(uuid4()), "name": "Python in production", "priority": "mandatory", "weight": 50, "evaluation_strategy": "skill_context", "evaluation_config": {"skill": "Python", "evidence_terms": [["production"]]}},
            {"id": str(uuid4()), "name": "SQL query optimization", "priority": "preferred", "weight": 30, "evaluation_strategy": "skill_context", "evaluation_config": {"skill": "SQL", "alternative_skills": ["PostgreSQL", "MySQL"], "evidence_terms": [["query optimization", "query tuning"], ["production"]]}},
            {"id": str(uuid4()), "name": "SQL presence", "priority": "preferred", "weight": 20, "evaluation_strategy": "skill_presence", "evaluation_config": {"skill": "SQL"}},
        ],
    )

    # Simulate an existing pre-upgrade workspace:
    # 1. Colleague profile attribute was previously stored as contextual_evidence/individual
    # 2. Colleague is shortlisted with a note and approved profile
    # 3. Stored RankingRun exists at rules_v5:automatic_v2 giving Colleague 50 points
    col_profile = client.get(f"/api/v1/profiles/{col_r['candidate_id']}").json()
    col_pv_id = uuid.UUID(col_profile["id"])
    with db_factory.begin() as session:
        col_attr = session.query(ProfileAttribute).filter_by(profile_version_id=col_pv_id).one()
        col_attr.claim_context = {"claim_type": "contextual_evidence", "responsibility": "individual", "negated": False}
    assert client.post(
        f"/api/v1/profiles/{col_profile['id']}/approve",
        json={"expected_revision": col_profile["revision"]},
    ).status_code == 200
    assert client.post(
        f"/api/v1/applications/{col_r['application_id']}/review",
        json={"shortlisted": True, "reason": "Prior review", "note": "Preserved upgrade note"},
    ).status_code == 201

    with db_factory.begin() as session:
        from app.modules.vacancies.models import Vacancy
        vac = session.get_one(Vacancy, uuid.UUID(vacancy_id))
        old_run = RankingRun(
            vacancy_id=vac.id,
            criteria_version_id=vac.active_criteria_version_id,
            scoring_version="rules_v5:automatic_v2",
            as_of_date=datetime.now(UTC).date(),
            published_at=datetime.now(UTC),
        )
        session.add(old_run)
        session.flush()
        session.add(
            RankingResult(
                run_id=old_run.id,
                application_id=uuid.UUID(col_r["application_id"]),
                profile_id=col_pv_id,
                profile_ordinal=1,
                score=50,
                required_gaps=[],
                breakdown=[],
                provenance={"scoring_version": "rules_v5:automatic_v2"},
            )
        )

    # Trigger workspace upgrade re-ranking
    _drain(ctx)

    col_match = client.get(f"{base}/applications/{col_r['application_id']}/match").json()
    assert col_match["scoring_version"].startswith(RANKING_VERSION)
    assert col_match["score"] is None
    assert col_match["criteria"][0]["earned_points"] == 0
    assert col_match["criteria"][0]["reason_code"] == "work_evidence_related"
    assert col_match["shortlisted"] is True
    assert col_match["application_id"] == col_r["application_id"]
    assert client.get(f"/api/v1/applications/{col_r['application_id']}/reviews").json()[0]["note"] == "Preserved upgrade note"
    assert client.get(f"/api/v1/profiles/{col_profile['id']}").json()["status"] == "approved"

    per_match = client.get(f"{base}/applications/{per_r['application_id']}/match").json()
    assert per_match["criteria"][0]["earned_points"] == 50

    mat_match = client.get(f"{base}/applications/{mat_r['application_id']}/match").json()
    sql_opt, sql_pres = mat_match["criteria"][1], mat_match["criteria"][2]
    assert sql_opt["earned_points"] == 0
    assert sql_opt["state"] == "needs_review"
    assert sql_opt["citations"][0]["excerpt"] == "I have never performed SQL query optimization."
    assert sql_pres["earned_points"] == 20
    assert sql_pres["state"] == "supported"
    assert sql_pres["citations"][0]["excerpt"] == "Skills inventory: Python, SQL, spreadsheets."
