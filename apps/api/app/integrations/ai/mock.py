"""Explicit synthetic-only providers. No filename-based acceptance or real-data fallback."""

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ValidationError

from app import config as app_config

from .embeddings import validate_vector
from .errors import ProviderError
from .ports import LLMRequest, Provenance, ProviderConfig, StructuredResult

PROBE_TEXT = "TalentVector synthetic connection probe v1"
DEMO_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "demo_manifest.json"
_context: ContextVar[Path | None] = ContextVar("synthetic_ai_fixtures", default=None)


@contextmanager
def synthetic_context(fixtures: Path) -> Iterator[None]:
    """Call only from explicitly selected synthetic demo/CLI, never normal settings."""
    token = _context.set(fixtures)
    try:
        yield
    finally:
        _context.reset(token)


def load_demo_manifest() -> dict[str, Any] | None:
    try:
        data = json.loads(DEMO_MANIFEST_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("synthetic") is True:
            return cast(dict[str, Any], data)
    except (OSError, ValueError):
        pass
    return None


def _demo_fixture_output(request: LLMRequest, text: str) -> dict[str, Any] | None:
    manifest = load_demo_manifest()
    if manifest is None:
        return None
    digest = hashlib.sha256(text.encode()).hexdigest()
    for fixture in manifest["files"].values():
        if fixture.get("blocks_sha256") != digest:
            continue
        attributes = []
        blocks = {block.id: block.text for block in request.blocks}
        for claim in fixture["claims"]:
            evidence = []
            for span in claim["evidence"]:
                text_block = blocks.get(span["block_anchor"])
                if text_block is None or text_block[span["start"]:span["end"]] != span["excerpt"]:
                    raise ProviderError("invalid_output")
                evidence.append({
                    "block_id": span["block_anchor"],
                    "start": span["start"],
                    "end": span["end"],
                    "excerpt": span["excerpt"],
                })
            attributes.append({**claim, "evidence": evidence})
        return {"suggested_display_name": fixture["display_name"], "attributes": attributes}
    return None


def _manifest(config: ProviderConfig) -> dict[str, Any]:
    root = _context.get()
    if root is None and app_config.settings.app_demo_mode == "synthetic":
        root = app_config.settings.synthetic_fixtures_root
    if root is None or config.hosted or config.model != "synthetic-v1":
        raise ProviderError("missing_config")
    try:
        manifest = json.loads((root / "manifest.json").read_bytes())
        if manifest["synthetic"] is not True:
            raise ValueError("synthetic")
        for filename in ("cv.txt", "vacancy.json"):
            if (
                hashlib.sha256((root / filename).read_bytes()).hexdigest()
                != manifest["files"][filename]
            ):
                raise ValueError("digest")
        return manifest  # type: ignore[no-any-return]
    except (OSError, KeyError, ValueError, TypeError):
        raise ProviderError("invalid_output") from None


class MockLLM:
    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        _manifest(config)

    def generate_structured_output(
        self, request: LLMRequest, schema: type[BaseModel]
    ) -> StructuredResult:
        manifest = _manifest(self.config)
        text = "\n".join(b.text for b in request.blocks)
        probe = text == PROBE_TEXT
        is_extract = "attributes" in getattr(schema, "model_fields", {})
        is_suggest = "proposals" in getattr(schema, "model_fields", {})
        is_decisions = "decisions" in getattr(schema, "model_fields", {})
        demo_fixture = _demo_fixture_output(request, text) if is_extract else None
        value: dict[str, Any]
        if probe:
            value = {"ok": True}
        elif is_suggest:
            proposals: list[dict[str, Any]] = []
            for b in request.blocks:
                b_text = b.text
                if "SQL" in b_text:
                    s = b_text.find("SQL")
                    e = s + 3
                    proposals.append({
                        "name": "SQL",
                        "evaluation_strategy": "skill_presence",
                        "evaluation_config": {"skill": "SQL"},
                        "source": {"block_id": b.id, "start": s, "end": e, "excerpt": "SQL"},
                        "clarifications": [],
                        "priority": None,
                        "weight": None,
                    })
                elif "Python" in b_text:
                    s = b_text.find("Python")
                    e = s + 6
                    proposals.append({
                        "name": "Python",
                        "evaluation_strategy": "skill_presence",
                        "evaluation_config": {"skill": "Python"},
                        "source": {"block_id": b.id, "start": s, "end": e, "excerpt": "Python"},
                        "clarifications": [],
                        "priority": None,
                        "weight": None,
                    })
                elif b_text.strip():
                    words = b_text.strip().split()
                    word = words[0]
                    s = b_text.find(word)
                    e = s + len(word)
                    proposals.append({
                        "name": word,
                        "evaluation_strategy": "skill_presence",
                        "evaluation_config": {"skill": word},
                        "source": {"block_id": b.id, "start": s, "end": e, "excerpt": word},
                        "clarifications": [],
                        "priority": None,
                        "weight": None,
                    })
            if not proposals and request.blocks:
                b = request.blocks[0]
                proposals.append({
                    "name": "General",
                    "evaluation_strategy": "skill_presence",
                    "evaluation_config": {"skill": "General"},
                    "source": {"block_id": b.id, "start": 0, "end": min(len(b.text), 7), "excerpt": b.text[:7]},
                    "clarifications": [],
                    "priority": None,
                    "weight": None,
                })
            value = {"proposals": proposals}
        elif is_decisions and getattr(schema, "__name__", "") == "ExperienceScopeDecisions":
            criteria_list = json.loads(request.blocks[0].text)
            records_list = json.loads(request.blocks[1].text)
            if not any("TALENTVECTOR OFFLINE DEMO" in " ".join(r.get("evidence_excerpts") or []) for r in records_list):
                raise ProviderError("invalid_output")
            scope_decisions: list[dict[str, Any]] = []
            for crit in criteria_list:
                for rec in records_list:
                    excerpts = rec.get("evidence_excerpts") or []
                    scope_decisions.append({
                        "criterion_id": crit["criterion_id"],
                        "record_id": rec["record_id"],
                        "decision": "include" if excerpts else "unresolved",
                        "quote": excerpts[0] if excerpts else "",
                    })
            value = {"decisions": scope_decisions}
        elif is_decisions:
            passages_by_id = {b.id: b.text for b in request.blocks[1:]}
            if not any("TALENTVECTOR OFFLINE DEMO" in txt for txt in passages_by_id.values()):
                raise ProviderError("invalid_output")
            reqs = json.loads(request.blocks[0].text)
            decisions: list[dict[str, Any]] = []
            for req in reqs:
                allowed_ids = req.get("allowed_passages") or []
                req_text = str(req.get("requirement") or "").casefold()
                chosen_pid = ""
                chosen_line = ""
                for pid in allowed_ids:
                    p_text = passages_by_id.get(pid, "")
                    for line in p_text.splitlines():
                        line_cf = line.casefold()
                        if (
                            ("python" in req_text and "python" in line_cf)
                            or ("testing" in req_text and "testing" in line_cf)
                            or ("rest api" in req_text and "rest api" in line_cf)
                        ):
                            chosen_pid = pid
                            chosen_line = line.strip()
                            break
                    if chosen_line:
                        break
                if not chosen_line:
                    decisions.append({
                        "criterion_id": req["criterion_id"],
                        "state": "no_evidence",
                        "passage_id": "",
                        "quote": "",
                        "action": "",
                        "object": "",
                    })
                elif chosen_line.startswith(("Skills:", "Our team")):
                    decisions.append({
                        "criterion_id": req["criterion_id"],
                        "state": "related",
                        "passage_id": chosen_pid,
                        "quote": chosen_line,
                        "action": "",
                        "object": "",
                    })
                else:
                    words = chosen_line.split()
                    action = words[1] if len(words) > 2 and words[0] == "I" else words[0]
                    work_object = " ".join(words[2:4]) if len(words) > 3 and words[0] == "I" else chosen_line
                    decisions.append({
                        "criterion_id": req["criterion_id"],
                        "state": "demonstrated",
                        "passage_id": chosen_pid,
                        "quote": chosen_line,
                        "action": action,
                        "object": work_object,
                    })
            value = {"decisions": decisions}
        elif demo_fixture is not None:
            value = demo_fixture
        elif is_extract:
            attrs = []
            for b in request.blocks:
                b_text = b.text
                if "Built SQL reports." in b_text:
                    s = b_text.find("Built SQL reports.")
                    e = s + len("Built SQL reports.")
                    attrs.append({
                        "kind": "skill",
                        "facts": {"name": "SQL"},
                        "evidence": [{"block_id": b.id, "start": s, "end": e, "excerpt": "Built SQL reports."}],
                        "claim_context": {
                            "claim_type": "self_reported_claim",
                            "responsibility": "individual",
                            "negated": False,
                        },
                    })
                elif "SQL" in b_text:
                    s = b_text.find("SQL")
                    e = s + 3
                    attrs.append({
                        "kind": "skill",
                        "facts": {"name": "SQL"},
                        "evidence": [{"block_id": b.id, "start": s, "end": e, "excerpt": "SQL"}],
                        "claim_context": {
                            "claim_type": "self_reported_claim",
                            "responsibility": "individual",
                            "negated": False,
                        },
                    })
                elif b_text.strip():
                    words = b_text.strip().split()
                    word = words[0]
                    s = b_text.find(word)
                    e = s + len(word)
                    attrs.append({
                        "kind": "skill",
                        "facts": {"name": word},
                        "evidence": [{"block_id": b.id, "start": s, "end": e, "excerpt": word}],
                        "claim_context": {
                            "claim_type": "self_reported_claim",
                            "responsibility": "individual",
                            "negated": False,
                        },
                    })
            if not attrs and request.blocks:
                b = request.blocks[0]
                attrs.append({
                    "kind": "skill",
                    "facts": {"name": "General"},
                    "evidence": [{"block_id": b.id, "start": 0, "end": min(len(b.text), 7), "excerpt": b.text[:7]}],
                    "claim_context": {
                        "claim_type": "self_reported_claim",
                        "responsibility": "individual",
                        "negated": False,
                    },
                })
            value = {
                "suggested_display_name": "Synthetic Candidate",
                "attributes": attrs,
            }
        else:
            if hashlib.sha256(text.encode()).hexdigest() != manifest["llm_blocks_sha256"]:
                raise ProviderError("invalid_output")
            if tuple(b.id for b in request.blocks) != ("line:1", "line:2", "line:3", "line:4"):
                raise ProviderError("invalid_output")
            claims = []
            for block_id, excerpt, kind in [
                ("line:2", "SQL", "presence"),
                ("line:3", "I wrote SQL queries to reconcile invoices.", "individual"),
                (
                    "line:4",
                    "Our team delivered a fraud platform; my individual contribution is unspecified.",
                    "team",
                ),
            ]:
                # Offsets are computed by the caller from the verbatim excerpt;
                # the mock, like a real provider, only returns excerpt text.
                claims.append({"kind": kind, "block_id": block_id, "excerpt": excerpt})
            value = {"claims": claims}
        try:
            parsed = schema.model_validate(value, strict=True, extra="forbid")
        except ValidationError:
            raise ProviderError("invalid_output") from None
        return StructuredResult(
            parsed,
            Provenance(
                "mock",
                "synthetic://bundled",
                self.config.model,
                self.config.adapter_revision,
                request.prompt_revision,
            ),
            {"synthetic_calls": 1},
        )


class MockEmbeddings:
    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        _manifest(config)
        self.observed_dimension = 3
        if config.dimension not in {None, 3}:
            raise ProviderError("invalid_output")
        self.usage = {"synthetic_calls": 0}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        manifest = _manifest(self.config)
        demo_manifest = load_demo_manifest()
        allowed_hashes = set(manifest.get("allowed_text_sha256", []))
        if demo_manifest:
            allowed_hashes.update(demo_manifest.get("allowed_text_sha256", []))
        demo_vector_inputs = set(demo_manifest.get("vector_inputs", [])) if demo_manifest else set()
        if demo_manifest:
            for fixture in demo_manifest["files"].values():
                demo_vector_inputs.update(fixture.get("vector_inputs", []))

        if not texts or len(texts) > 32:
            raise ProviderError("invalid_output")
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if text != PROBE_TEXT and digest not in allowed_hashes and text not in demo_vector_inputs:
                raise ProviderError("invalid_output")
            vectors.append(validate_vector([1.0 + b for b in bytes.fromhex(digest)[:3]], 3))
        self.usage["synthetic_calls"] += 1
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
