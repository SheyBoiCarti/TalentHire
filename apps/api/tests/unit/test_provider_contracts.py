import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from app.integrations.ai.embeddings import HTTPEmbeddings
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.factory import build_embeddings, build_llm
from app.integrations.ai.llm import HTTPProvider
from app.integrations.ai.ports import InputBlock, LLMRequest, ProviderConfig
from app.integrations.ai.transport import EndpointPolicy, Transport


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: bool


REQUEST = LLMRequest(
    system="Extract synthetic facts",
    blocks=(InputBlock(id="p1", text="SYNTHETIC"),),
    prompt_revision="probe-1",
)
LLMS = ["openai", "openrouter", "custom", "anthropic", "gemini", "ollama"]
EMBEDS = ["openai", "custom", "nvidia", "gemini", "ollama"]


def config(preset, **kwargs):
    defaults = {
        "provider": preset,
        "model": "operator-model",
        "base_url": "https://custom.example/v1" if preset == "custom" else None,
        "hosted": preset != "ollama",
        "destination_consent": True,
        "dimension": 2,
        "document_mode": None,
        "query_mode": None,
        "adapter_revision": "1",
    }
    return ProviderConfig(**(defaults | kwargs))


def wire(provider, content='{"ok":true}'):
    return {
        "anthropic": {
            "content": [
                {"type": "thinking", "thinking": "ignored"},
                {"type": "text", "text": content},
            ]
        },
        "gemini": {"candidates": [{"content": {"parts": [{"text": content}]}}]},
        "ollama": {"message": {"content": content}},
    }.get(provider, {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 2}})


def transport(cfg, handler):
    return Transport(cfg, "secret", transport=httpx.MockTransport(handler), sleep=lambda _: None)


@pytest.mark.parametrize("provider", LLMS)
def test_llm_protocol(provider):
    seen = []
    cfg = config(provider)

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json=wire(provider))

    result = HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert result.value.ok
    assert result.provenance.model == "operator-model"
    req = seen[0]
    body = json.loads(req.content)
    assert req.method == "POST"
    if provider in ["openai", "openrouter", "custom"]:
        assert req.url.path.endswith("/chat/completions")
        assert req.headers["authorization"] == "Bearer secret"
        assert body["messages"][0]["role"] == "system"
        # Compatible routes use JSON instructions by default until operator selects native mode.
        assert "JSON" in body["messages"][0]["content"]
        if provider != "custom":
            assert body["response_format"]["json_schema"]["strict"] is True
            assert body["response_format"]["json_schema"]["schema"] == Answer.model_json_schema()
    elif provider == "anthropic":
        assert req.url.path == "/v1/messages"
        assert req.headers["x-api-key"] == "secret"
        assert req.headers["anthropic-version"]
        assert body["system"] and body["max_tokens"] <= 8192
    elif provider == "gemini":
        assert req.url.path.endswith(":generateContent")
        assert req.headers["x-goog-api-key"] == "secret"
        assert body["generationConfig"]["responseMimeType"] == "application/json"
    else:
        assert req.url.path == "/api/chat"
        assert body["stream"] is False and body["format"]["type"] == "object"


@pytest.mark.parametrize("provider", EMBEDS)
def test_embedding_protocol_and_modes(provider):
    seen = []
    cfg = config(provider)

    def handle(req):
        seen.append(req)
        body = json.loads(req.content)
        if provider == "gemini":
            return httpx.Response(
                200,
                json={"embeddings": [{"values": [3.0, 4.0]}, {"values": [4.0, 3.0]}]}
                if "requests" in body
                else {"embedding": {"values": [3.0, 4.0]}},
            )
        if provider == "ollama":
            return httpx.Response(200, json={"embeddings": [[3.0, 4.0]] * len(body["input"])})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": i, "embedding": [3.0, 4.0]}
                    for i in reversed(range(len(body["input"])))
                ]
            },
        )

    adapter = HTTPEmbeddings(cfg, transport(cfg, handle))
    assert adapter.embed_documents(["first", "second"])[0] == [0.6, 0.8]
    assert adapter.embed_query("query") == [0.6, 0.8]
    docs, query = [json.loads(x.content) for x in seen]
    if provider == "nvidia":
        assert seen[0].url.host == "integrate.api.nvidia.com"
        assert seen[0].url.path == "/v1/embeddings"
        assert docs["input_type"] == "passage" and query["input_type"] == "query"
    elif provider == "gemini":
        assert docs["requests"][0]["taskType"] == "RETRIEVAL_DOCUMENT"
        assert query["taskType"] == "RETRIEVAL_QUERY"
    elif provider == "ollama":
        assert docs["truncate"] is False
        assert seen[0].url.path == "/api/embed"


@pytest.mark.parametrize("provider", LLMS)
@pytest.mark.parametrize("bad", ["not json", '{"ok":"yes"}', '{"ok":true,"extra":1}', '{"ok":NaN}'])
def test_schema_repair_bounded(provider, bad):
    calls = []
    cfg = config(provider)

    def handle(req):
        calls.append(req)
        return httpx.Response(200, json=wire(provider, bad))

    with pytest.raises(ProviderError) as error:
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert error.value.code == "invalid_output"
    assert not error.value.retryable
    assert len(calls) == 2
    assert bad not in calls[-1].content.decode()


@pytest.mark.parametrize("provider", LLMS)
@pytest.mark.parametrize(
    "status,code,count,retryable",
    [
        (401, "invalid_key", 1, False),
        (403, "invalid_key", 1, False),
        (429, "rate_limited", 3, True),
        (503, "unavailable", 3, True),
        (302, "unavailable", 1, False),
        (400, "unsupported_model", 1, False),
    ],
)
def test_normalized_http_errors(provider, status, code, count, retryable):
    cfg = config(provider)
    if provider in {"custom", "anthropic"} and status == 400:
        count = 1
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(
            status, text="secret raw provider error", headers={"location": "http://169.254.169.254"}
        )

    with pytest.raises(ProviderError) as error:
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert (error.value.code, error.value.retryable) == (code, retryable)
    assert len(calls) == count
    assert "secret" not in str(error.value)


def test_timeout_retries_and_limits():
    cfg = config("openai")
    calls = []

    def handle(req):
        calls.append(req)
        raise httpx.ReadTimeout("secret")

    with pytest.raises(ProviderError) as error:
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert error.value.code == "unavailable" and len(calls) == 3
    oversized = lambda req: httpx.Response(200, content=b"x" * 32769)
    with pytest.raises(ProviderError, match="invalid_output"):
        HTTPProvider(cfg, transport(cfg, oversized)).generate_structured_output(REQUEST, Answer)


@pytest.mark.parametrize(
    "data",
    [
        [{"index": 0, "embedding": [3.0, 4.0]}, {"index": 0, "embedding": [3.0, 4.0]}],
        [{"index": 1, "embedding": [3.0, 4.0]}],
        [{"index": 0, "embedding": [1.0, 2.0, 3.0]}],
    ],
)
def test_embedding_indexes_dimensions(data):
    cfg = config("openai")
    with pytest.raises(ProviderError, match="invalid_output"):
        HTTPEmbeddings(
            cfg, transport(cfg, lambda req: httpx.Response(200, json={"data": data}))
        ).embed_documents(["a", "b"])


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example",
        "https://user:secret@custom.example",
        "https://custom.example/?key=secret",
        "https://custom.example/#fragment",
        "https://169.254.169.254",
        "https://127.0.0.1",
        "https://[::1]",
        "https://0.0.0.0",
    ],
)
def test_endpoint_rejects_unsafe(url):
    with pytest.raises(ProviderError):
        EndpointPolicy(config("custom", base_url=url))


def test_fixed_endpoint_and_capability_and_missing():
    for cfg, builder in [
        (config("nvidia"), build_llm),
        (config("anthropic"), build_embeddings),
        (config("openai", model=""), build_llm),
        (config("openai", base_url="https://evil.example"), build_llm),
        (config("custom", destination_consent=False), build_llm),
        (config("mock", hosted=False), build_llm),
    ]:
        with pytest.raises(ProviderError):
            builder(cfg, "secret")
    with pytest.raises(ProviderError, match="missing_config"):
        build_llm(config("openai"), None)


def test_dns_rebinding_pinned(monkeypatch):
    import socket

    from app.integrations.ai.transport import PinnedTransport

    cfg = config("custom")
    policy = EndpointPolicy(cfg)
    seen = []
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda self, req: seen.append(req) or httpx.Response(200),
    )
    pinned = PinnedTransport(policy)
    pinned.handle_request(httpx.Request("POST", "https://custom.example/v1/test"))
    assert seen[0].url.host == "93.184.216.34"
    assert seen[0].headers["host"] == "custom.example"
    assert seen[0].extensions["sni_hostname"] == "custom.example"
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))],
    )
    with pytest.raises(ProviderError):
        pinned.handle_request(httpx.Request("POST", "https://custom.example/v1/test"))
    assert len(seen) == 1


def test_no_startup_network_or_inference(monkeypatch):
    import socket

    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("startup DNS"))
    assert build_llm(config("openai"), "secret")
    assert build_embeddings(config("openai"), "secret")


@pytest.mark.parametrize("provider", LLMS)
def test_one_schema_repair_succeeds(provider):
    cfg = config(provider)
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(200, json=wire(provider, '{"ok":true}' if len(calls) == 2 else "{}"))

    result = HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert result.value.ok and len(calls) == 2


@pytest.mark.parametrize("provider", ["openai", "openrouter", "gemini", "ollama"])
def test_native_schema_unsupported_falls_back_same_model(provider):
    cfg = config(provider)
    calls = []

    def handle(req):
        calls.append(req)
        return (
            httpx.Response(
                400, json={"error": {"code": "unsupported_parameter", "param": "response_format"}}
            )
            if len(calls) == 1
            else httpx.Response(200, json=wire(provider))
        )

    assert (
        HTTPProvider(cfg, transport(cfg, handle))
        .generate_structured_output(REQUEST, Answer)
        .value.ok
    )
    assert len(calls) == 2
    first, second = (json.loads(r.content) for r in calls)
    if provider in {"openai", "openrouter"}:
        assert "response_format" in first and "response_format" not in second
        assert first["model"] == second["model"]
    elif provider == "gemini":
        assert "responseJsonSchema" not in second["generationConfig"]
    else:
        assert "format" not in second


@pytest.mark.parametrize("provider", LLMS)
@pytest.mark.parametrize(
    "variant", ["non_json_envelope", "malformed_envelope", "timeout", "oversized"]
)
def test_llm_error_variants(provider, variant):
    cfg = config(provider)
    calls = []

    def handle(req):
        calls.append(req)
        if variant == "timeout":
            raise httpx.ReadTimeout("secret")
        if variant == "oversized":
            return httpx.Response(200, content=b"x" * 32769)
        if variant == "non_json_envelope":
            return httpx.Response(200, content=b"not json")
        return httpx.Response(200, json={"wrong": []})

    with pytest.raises(ProviderError) as error:
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert error.value.code == ("unavailable" if variant == "timeout" else "invalid_output")
    assert len(calls) == (
        3 if variant == "timeout" else 2 if variant == "malformed_envelope" else 1
    )


@pytest.mark.parametrize("provider", EMBEDS)
@pytest.mark.parametrize(
    "variant,code,count",
    [
        ("auth", "invalid_key", 1),
        ("rate", "rate_limited", 3),
        ("timeout", "unavailable", 3),
        ("redirect", "unavailable", 1),
        ("non_json", "invalid_output", 1),
        ("wrong_schema", "invalid_output", 1),
        ("dimension", "invalid_output", 1),
        ("oversized", "invalid_output", 1),
    ],
)
def test_embedding_error_variants(provider, variant, code, count):
    cfg = config(provider)
    calls = []

    def handle(req):
        calls.append(req)
        if variant == "timeout":
            raise httpx.ReadTimeout("secret")
        if variant in {"auth", "rate", "redirect"}:
            return httpx.Response(
                {"auth": 401, "rate": 429, "redirect": 302}[variant],
                headers={"location": "https://evil.example"},
            )
        if variant in {"non_json", "oversized"}:
            return httpx.Response(
                200, content=b"bad" if variant == "non_json" else b"x" * (8 * 1024 * 1024 + 1)
            )
        if variant == "wrong_schema":
            return httpx.Response(200, json={"embeddings": "bad", "data": "bad"})
        value = [1.0, 2.0, 3.0]
        result = {
            "gemini": {"embedding": {"values": value}},
            "ollama": {"embeddings": [value]},
        }.get(provider, {"data": [{"index": 0, "embedding": value}]})
        return httpx.Response(200, json=result)

    with pytest.raises(ProviderError) as error:
        HTTPEmbeddings(cfg, transport(cfg, handle)).embed_query("synthetic")
    assert error.value.code == code and len(calls) == count


def test_mock_fixture_guards():
    from pathlib import Path

    from app.integrations.ai.mock import PROBE_TEXT, synthetic_context

    root = Path(__file__).resolve().parents[4] / "spikes" / "fixtures"
    cfg = config("mock", model="synthetic-v1", hosted=False, dimension=3)
    with synthetic_context(root):
        llm = build_llm(cfg, None)
        embeddings = build_embeddings(cfg, None)
        assert llm.generate_structured_output(
            LLMRequest(
                system="", blocks=(InputBlock(id="probe", text=PROBE_TEXT),), prompt_revision="1"
            ),
            Answer,
        ).value.ok
        for text in ["real CV renamed cv.txt", "arbitrary user text"]:
            with pytest.raises(ProviderError, match="invalid_output"):
                embeddings.embed_query(text)
            with pytest.raises(ProviderError, match="invalid_output"):
                llm.generate_structured_output(
                    LLMRequest(
                        system="", blocks=(InputBlock(id="line:1", text=text),), prompt_revision="1"
                    ),
                    Answer,
                )
    with pytest.raises(ProviderError, match="missing_config"):
        embeddings.embed_query(PROBE_TEXT)


@pytest.mark.parametrize(
    "field,value",
    [
        ("model", None),
        ("model", 1),
        ("provider", []),
        ("hosted", "false"),
        ("destination_consent", 1),
        ("base_url", 123),
        ("dimension", True),
        ("dimension", 0),
        ("adapter_revision", None),
        ("document_mode", []),
    ],
)
def test_malformed_config_safe(field, value):
    with pytest.raises(ProviderError):
        build_llm(config("openai", **{field: value}), "secret")


@pytest.mark.parametrize("provider", LLMS)
def test_non_string_content_rejected(provider):
    cfg = config(provider)
    with pytest.raises(ProviderError, match="invalid_output"):
        HTTPProvider(
            cfg, transport(cfg, lambda req: httpx.Response(200, json=wire(provider, {})))
        ).generate_structured_output(REQUEST, Answer)


def test_network_error_is_not_retried():
    cfg = config("custom")
    calls = []

    def handle(req):
        calls.append(req)
        raise httpx.ConnectError("secret")

    with pytest.raises(ProviderError) as error:
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert error.value.code == "unavailable" and not error.value.retryable
    assert len(calls) == 1


def test_client_resource_policy(monkeypatch):
    cfg = config("custom")
    original = httpx.Client
    seen = []

    def client(**kwargs):
        seen.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(httpx, "Client", client)
    HTTPProvider(
        cfg, transport(cfg, lambda r: httpx.Response(200, json=wire("custom")))
    ).generate_structured_output(REQUEST, Answer)
    assert seen[0]["trust_env"] is False and seen[0]["follow_redirects"] is False
    assert seen[0]["timeout"].read == 60


def test_cli_mock_and_parser_suitability(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4]))
    from spikes.vertical_slice import run

    output = run("mock", None, None, False)
    assert output["label"] == "SYNTHETIC / MOCK"
    assert output["anchors"]["valid"] == 3
    assert output["anchors"]["invalid"] == 0
    assert output["anchors"]["offsets_source"] == "computed_from_excerpts"
    resolved = {
        (span["kind"], span["block_id"], span["start"], span["end"])
        for span in output["anchors"]["resolved"]
    }
    assert resolved == {
        ("presence", "line:2", 8, 11),
        ("individual", "line:3", 58, 100),
        ("team", "line:4", 64, 143),
    }
    assert output["embedding_identity"]["dimension"] == 3
    assert output["parser_probe"]["pdf_text_ok"]
    assert output["parser_probe"]["docx_text_ok"]
    assert output["factual_vs_unresolved"]["team_individual_delivery"] == "needs_review"


def test_docx_safety_checks(monkeypatch):
    import io
    import zipfile
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4]))
    from lxml import etree
    from spikes.vertical_slice import docx_text_probe

    payloads = [
        {
            "word/document.xml": '<!DOCTYPE doc [<!ENTITY x SYSTEM "file:///etc/passwd">]><doc><p>&x;</p></doc>'
        },
        {
            "word/document.xml": "<doc><p>safe</p></doc>",
            "_rels/.rels": '<Relationships><Relationship TargetMode="External" Target="https://evil.example"/></Relationships>',
        },
        {"word/document.xml": "<doc><p>bad"},
        {"word/document.xml": "<doc><p>" + "x" * 200001 + "</p></doc>"},
        {"word/document.xml": "<doc><p>safe</p></doc>", "../bad.xml": "<bad/>"},
    ]
    for files in payloads:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            for name, body in files.items():
                archive.writestr(name, body)
        with pytest.raises((ValueError, etree.XMLSyntaxError)):
            docx_text_probe(stream.getvalue())
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "<doc><p>" + "x" * 100000 + "</p></doc>")
    with pytest.raises(ValueError, match="zip safety"):
        docx_text_probe(stream.getvalue())


def test_cli_preflights_both_independent_consents(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4]))
    from dataclasses import asdict

    from spikes import vertical_slice

    llm, embed = tmp_path / "llm.json", tmp_path / "embedding.json"
    llm.write_text(
        json.dumps(asdict(config("openai")) | {"key_env": "EXPLICIT_SYNTHETIC_TEST_KEY"})
    )
    embed.write_text(json.dumps(asdict(config("nvidia", destination_consent=False))))
    monkeypatch.setenv("EXPLICIT_SYNTHETIC_TEST_KEY", "secret")
    monkeypatch.setattr(
        vertical_slice,
        "build_llm",
        lambda *args: pytest.fail("no live construction before both consent preflights"),
    )
    with pytest.raises(ProviderError, match="missing_config"):
        vertical_slice.run("real", llm, embed, True)
    with pytest.raises(ProviderError, match="missing_config"):
        vertical_slice.run("real", llm, llm, False)


@pytest.mark.parametrize("provider", LLMS)
@pytest.mark.parametrize("status", [400, 404])
def test_model_error_does_not_trigger_schema_fallback(provider, status):
    cfg = config(provider)
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(
            status,
            json={"error": {"code": "model_not_found", "param": "model", "message": "secret"}},
        )

    with pytest.raises(ProviderError, match="unsupported_model"):
        HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(REQUEST, Answer)
    assert len(calls) == 1


def test_default_extra_schema_still_strict():
    class OrdinarySchema(BaseModel):
        ok: bool

    cfg = config("custom")
    with pytest.raises(ProviderError, match="invalid_output"):
        HTTPProvider(
            cfg,
            transport(
                cfg, lambda req: httpx.Response(200, json=wire("custom", '{"ok":true,"extra":1}'))
            ),
        ).generate_structured_output(REQUEST, OrdinarySchema)


def test_observed_dimension_is_pinned():
    cfg = config("custom", dimension=None)
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 0, "embedding": [1.0, 2.0] if len(calls) == 1 else [1.0, 2.0, 3.0]}
                ]
            },
        )

    embeddings = HTTPEmbeddings(cfg, transport(cfg, handle))
    assert len(embeddings.embed_query("synthetic")) == 2
    assert embeddings.observed_dimension == 2
    with pytest.raises(ProviderError, match="invalid_output"):
        embeddings.embed_query("synthetic")


def test_all_dns_addresses_validated(monkeypatch):
    import socket

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ProviderError):
        EndpointPolicy(config("custom")).resolve()


def test_mock_slice_requires_valid_extracted_claims(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4]))
    from spikes import vertical_slice

    from app.integrations.ai.ports import Provenance, StructuredResult

    class EmptyLLM:
        def generate_structured_output(self, request, schema):
            return StructuredResult(
                schema(claims=[]),
                Provenance("mock", "synthetic://bundled", "synthetic-v1", "1", "1"),
                {},
            )

    monkeypatch.setattr(vertical_slice, "build_llm", lambda *args: EmptyLLM())
    with pytest.raises(ProviderError, match="invalid_output"):
        vertical_slice.run("mock", None, None, False)


def test_ollama_available_usage_counters():
    cfg = config("ollama")
    llm = HTTPProvider(
        cfg,
        transport(
            cfg,
            lambda req: httpx.Response(
                200,
                json=wire("ollama")
                | {"prompt_eval_count": 11, "eval_count": 4, "total_duration": 1000},
            ),
        ),
    )
    assert llm.generate_structured_output(REQUEST, Answer).usage == {
        "prompt_eval_count": 11,
        "eval_count": 4,
    }
    embeddings = HTTPEmbeddings(
        cfg,
        transport(
            cfg,
            lambda req: httpx.Response(
                200, json={"embeddings": [[3.0, 4.0]], "prompt_eval_count": 8}
            ),
        ),
    )
    embeddings.embed_query("synthetic")
    assert embeddings.usage == {"prompt_eval_count": 8}


@pytest.mark.parametrize(
    "address,allowed", [("93.184.216.34", False), ("172.17.0.1", True), ("169.254.169.254", False)]
)
def test_host_gateway_local_resolution_policy(monkeypatch, address, allowed):
    import socket

    cfg = config("ollama", hosted=False, base_url="http://host.docker.internal:11434")
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 11434))],
    )
    if allowed:
        assert EndpointPolicy(cfg).resolve() == address
    else:
        with pytest.raises(ProviderError):
            EndpointPolicy(cfg).resolve()


def test_long_reasoning_response_retries_truncated_answer():
    from dataclasses import replace

    cfg = config("custom")
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        response = wire("custom")
        choice = response["choices"][0]
        choice["finish_reason"] = "length" if len(seen) == 1 else "stop"
        choice["message"]["reasoning_content"] = "reasoning " * 9000
        if len(seen) == 1:
            choice["message"]["content"] = '{"ok":false}'
        return httpx.Response(200, json=response)

    request = replace(REQUEST, max_output_tokens=16_384)
    result = HTTPProvider(cfg, transport(cfg, handle)).generate_structured_output(request, Answer)
    assert result.value.ok
    assert len(seen) == 2
    assert all(item["max_tokens"] == 16_384 for item in seen)
