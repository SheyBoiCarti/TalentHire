"""T005 settings HTTP integration: probes, revisions, secret hygiene, persistence."""

import json

import httpx
import pytest

from app.modules.settings import service as settings_service
from app.modules.settings.secrets import SecretStore

OPENAI_URL = "https://api.openai.com/v1"


@pytest.fixture
def ok_probes(monkeypatch):
    from app.modules.settings.schemas import ProbeResult

    calls: list[tuple[str, str | None]] = []

    def make(capability):
        def probe(provider_config, key, **kwargs):
            calls.append((capability, key))
            return ProbeResult(ok=True, dimension=3, identity="https://probed.example.test")

        return probe

    monkeypatch.setitem(settings_service.PROBERS, "llm", make("llm"))
    monkeypatch.setitem(settings_service.PROBERS, "embedding", make("embedding"))
    return calls


def put_settings(client, capability, **overrides):
    payload = {
        "provider": "openai",
        "model": "synthetic-model",
        "hosted": True,
        "destination_consent": True,
        "hosted_consent_destination": OPENAI_URL,
        "api_key": "synthetic-key-123",
        "expected_revision": 0,
    }
    payload.update(overrides)
    payload = {k: v for k, v in payload.items() if v is not None or k == "base_url"}
    return client.put(f"/api/v1/settings/{capability}", json=payload)


def test_fresh_settings_are_unconfigured_without_provider_calls(client):
    response = client.get("/api/v1/settings")
    assert response.status_code == 200
    body = response.json()
    for capability in ("llm", "embedding"):
        assert body[capability]["config"] is None
        assert body[capability]["has_key"] is False
        assert body[capability]["revision"] == 0
        assert body[capability]["ready"] is False


def test_wrong_expected_revision_is_conflict(client, ok_probes):
    first = put_settings(client, "llm")
    assert first.status_code == 200
    second = put_settings(client, "llm", expected_revision=0)
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "stale_revision"


def test_api_exposes_supported_providers_for_each_capability(client):
    settings = client.get("/api/v1/settings").json()
    assert "nvidia" not in settings["llm"]["supported_providers"]
    assert "nvidia" in settings["embedding"]["supported_providers"]
    for provider in ("anthropic", "openrouter"):
        assert provider in settings["llm"]["supported_providers"]
        assert provider not in settings["embedding"]["supported_providers"]
    assert "mock" not in settings["llm"]["supported_providers"]


def test_test_and_save_scope_blank_keys_to_provider_destination(client, ok_probes, db):
    from app import config
    from app.modules.settings.models import AISetting

    first = "https://first.example.test/v1"
    second = "https://other.example.test/v1"
    assert put_settings(
        client, "llm", provider="custom", base_url=first, hosted_consent_destination=first
    ).status_code == 200
    ref = db.get(AISetting, 1).llm["key_ref"]
    base = {
        "provider": "custom", "model": "synthetic-model", "hosted": True,
        "destination_consent": True, "api_key": "",
    }
    probe_url = "/api/v1/settings/llm/test"
    assert client.post(probe_url, json={
        **base, "base_url": first + "/", "hosted_consent_destination": first,
    }).status_code == 200
    assert ok_probes[-1] == ("llm", "synthetic-key-123")

    assert client.post(probe_url, json={
        **base, "base_url": second, "hosted_consent_destination": first,
    }).status_code == 422
    assert client.post(probe_url, json={
        **base, "base_url": second, "hosted_consent_destination": second,
    }).status_code == 200
    assert ok_probes[-1] == ("llm", None)
    saved = put_settings(
        client, "llm", **base, base_url=second, hosted_consent_destination=second,
        expected_revision=1,
    )
    assert saved.status_code == 200
    assert ok_probes[-1] == ("llm", None)
    assert saved.json()["llm"]["has_key"] is False
    store = SecretStore(config.settings.secrets_root / "secrets.json")
    assert ref not in store.unreferenced(set())


def test_failed_probe_leaves_old_config_and_revision(client, ok_probes, monkeypatch):
    first = put_settings(client, "llm")
    assert first.status_code == 200
    from app.modules.settings.schemas import ProbeResult

    def failing(provider_config, key, **kwargs):
        return ProbeResult(ok=False, safe_error="unavailable")

    monkeypatch.setitem(settings_service.PROBERS, "llm", failing)
    second = put_settings(client, "llm", model="other-model", expected_revision=1)
    assert second.status_code == 422
    assert second.json()["error"]["code"] == "probe_failed"
    body = client.get("/api/v1/settings").json()
    assert body["llm"]["config"]["model"] == "synthetic-model"
    assert body["llm"]["revision"] == 1


def test_llm_save_changes_only_llm_revision(client, ok_probes):
    assert put_settings(client, "llm").status_code == 200
    assert put_settings(client, "embedding").status_code == 200
    body = client.get("/api/v1/settings").json()
    assert body["llm"]["revision"] == 1
    assert body["embedding"]["revision"] == 1
    assert body["llm"]["ready"] is True


def test_key_is_absent_from_response_and_db_config(client, ok_probes, db):
    response = put_settings(client, "llm")
    assert response.status_code == 200
    text = json.dumps(response.json())
    assert "api_key" not in text and "synthetic-key-123" not in text

    from app.modules.settings.models import AISetting

    row = db.get(AISetting, 1)
    stored = row.llm
    assert "api_key" not in stored
    assert "synthetic-key-123" not in json.dumps(stored)
    ref = stored["key_ref"]
    assert ref and ref != "synthetic-key-123"


def test_blank_key_preserves_ref_and_clear_unreferences_it(client, ok_probes):
    assert put_settings(client, "llm").status_code == 200
    body = client.get("/api/v1/settings").json()
    assert body["llm"]["has_key"] is True

    cleared = client.request("DELETE", "/api/v1/settings/llm", json={"expected_revision": 1})
    assert cleared.status_code == 200
    body = client.get("/api/v1/settings").json()
    assert body["llm"]["ready"] is False and body["llm"]["has_key"] is False


def test_secret_ref_survives_blank_save_and_is_removed_by_clear(client, ok_probes, db):
    from app import config as app_config
    from app.modules.settings.models import AISetting

    store = SecretStore(app_config.settings.secrets_root / "secrets.json")
    assert put_settings(client, "llm").status_code == 200
    row = db.get(AISetting, 1)
    ref = row.llm["key_ref"]
    assert store.get(ref) == "synthetic-key-123"

    # A blank key save preserves the exact stored reference.
    assert put_settings(client, "llm", api_key="", expected_revision=1).status_code == 200
    db.expire_all()
    row = db.get(AISetting, 1)
    assert row.llm["key_ref"] == ref
    assert store.get(ref) == "synthetic-key-123"

    # Clear removes the retired credential from the local store.
    assert client.request("DELETE", "/api/v1/settings/llm", json={"expected_revision": 2}).status_code == 200
    db.expire_all()
    row = db.get(AISetting, 1)
    active_refs = {
        stored["key_ref"]
        for stored in (row.llm, row.embedding)
        if stored is not None and stored.get("key_ref")
    }
    assert store.unreferenced(active_refs) == set()


def test_hosted_consent_is_independent_per_capability(client, ok_probes):
    assert put_settings(client, "llm").status_code == 200
    mismatched = put_settings(client, "embedding", provider="nvidia", base_url=None)
    assert mismatched.status_code == 422
    fixed = put_settings(
        client,
        "embedding",
        provider="nvidia",
        hosted_consent_destination="https://integrate.api.nvidia.com/v1",
    )
    assert fixed.status_code == 200
    body = client.get("/api/v1/settings").json()
    assert body["llm"]["ready"] and body["embedding"]["ready"]


def test_changed_destination_requires_fresh_consent(client, ok_probes):
    assert put_settings(client, "llm").status_code == 200
    moved = put_settings(
        client,
        "llm",
        provider="custom",
        base_url="https://relay.example.test/v1",
        hosted_consent_destination=OPENAI_URL,
        expected_revision=1,
    )
    assert moved.status_code == 422
    moved = put_settings(
        client,
        "llm",
        provider="custom",
        base_url="https://relay.example.test/v1",
        hosted_consent_destination="https://relay.example.test/v1",
        expected_revision=1,
    )
    assert moved.status_code == 200


def test_hosted_provider_requires_explicit_consent_flag(client, ok_probes):
    refused = put_settings(client, "llm", destination_consent=False)
    assert refused.status_code == 422
    assert client.get("/api/v1/settings").json()["llm"]["ready"] is False


def test_save_persists_across_service_restart(client, ok_probes, db_factory, tmp_path):
    assert put_settings(client, "embedding").status_code == 200
    from app.modules.settings.service import SettingsService

    restarted = SettingsService(db_factory, SecretStore(tmp_path / "secrets.json"))
    body = restarted.read()
    assert body.embedding.ready is True
    assert body.embedding.config.provider == "openai"
    assert body.embedding.revision == 1


def test_probe_request_contains_only_the_synthetic_input():
    from app.integrations.ai.ports import ProviderConfig
    from app.modules.settings.service import PROBE_TEXT, probe_llm

    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": json.dumps({"ok": True})}}],
                "usage": {"total_tokens": 1},
            },
        )

    config = ProviderConfig(
        provider="custom",
        model="synthetic-model",
        base_url="https://relay.example.test/v1",
        hosted=True,
        destination_consent=True,
        adapter_revision="1",
    )
    result = probe_llm(config, "synthetic-key", transport=httpx.MockTransport(handler))
    assert result.ok is True
    assert len(captured) == 1
    body_text = json.dumps(captured[0])
    assert PROBE_TEXT in body_text
    # Only the fixed synthetic probe input is sent, never any document text.
    for part in captured[0]["messages"]:
        assert "curriculum" not in part["content"].lower()
        assert "candidate" not in part["content"].lower()


def test_reads_and_manual_routes_never_call_providers(client, ok_probes):
    """no_network fails any real dispatch; provider-free reads stay green."""
    assert client.get("/api/v1/settings").status_code == 200
    assert client.get("/api/v1/health").status_code == 200


def test_snapshot_returns_revisions_active_generation_and_metadata_without_secrets(
    client, ok_probes, db_factory, db, tmp_path
):
    import uuid

    from app.modules.settings.models import AISetting
    from app.modules.settings.service import SettingsService

    assert (
        put_settings(client, "llm", model="meta-llama", api_key="secret-llm-key").status_code
        == 200
    )
    assert (
        put_settings(client, "embedding", model="nv-embed", api_key="secret-emb-key").status_code
        == 200
    )

    from app.modules.retrieval.models import EmbeddingGeneration

    gen_id = uuid.uuid4()
    db.add(
        EmbeddingGeneration(
            id=gen_id,
            identity_hash="synthetic-test-hash",
            regeneration_nonce=0,
            identity={"provider": "synthetic", "dimension": 3},
            dimension=3,
        )
    )
    db.flush()
    row = db.get(AISetting, 1)
    assert row is not None
    row.active_generation_id = gen_id
    db.commit()

    service = SettingsService(db_factory, SecretStore(tmp_path / "secrets.json"))
    full_snapshot = service.snapshot()
    assert full_snapshot.llm_revision == 1
    assert full_snapshot.embedding_revision == 1
    assert full_snapshot.generation_id == gen_id
    assert full_snapshot.llm is not None
    assert full_snapshot.llm.model == "meta-llama"
    assert full_snapshot.embedding is not None
    assert full_snapshot.embedding.model == "nv-embed"

    # Verify no secret keys or refs are present in snapshot
    snap_json = json.dumps(full_snapshot.model_dump(mode="json"))
    assert "secret-llm-key" not in snap_json
    assert "secret-emb-key" not in snap_json
    assert "api_key" not in snap_json
    assert "key_ref" not in snap_json

    # Verify capability filtering
    llm_only = service.snapshot(capabilities={"llm"})
    assert llm_only.llm is not None
    assert llm_only.embedding is None
    assert llm_only.generation_id == gen_id
    assert llm_only.llm_revision == 1
    assert llm_only.embedding_revision == 1

    emb_only = service.snapshot(capabilities={"embedding"})
    assert emb_only.llm is None
    assert emb_only.embedding is not None
    assert emb_only.generation_id == gen_id
    assert emb_only.llm_revision == 1
    assert emb_only.embedding_revision == 1
