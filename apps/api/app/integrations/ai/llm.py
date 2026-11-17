"""Thin LLM protocol mappings; all output is validated independently and strictly."""

import json
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, ValidationError

from .errors import ProviderError
from .ports import LLMRequest, Provenance, ProviderConfig, StructuredResult
from .transport import Transport, strict_json


class HTTPProvider:
    def __init__(self, config: ProviderConfig, transport: Transport) -> None:
        self.config = config
        self.transport = transport

    def generate_structured_output(
        self, request: LLMRequest, schema: type[BaseModel]
    ) -> StructuredResult:
        if len(request.system) + sum(
            len(b.text) + len(b.id) for b in request.blocks
        ) > 100_000 or len({b.id for b in request.blocks}) != len(request.blocks):
            raise ProviderError("invalid_output")
        definition = schema.model_json_schema()
        instruction = (
            request.system + "\nReturn only JSON matching this schema: " + json.dumps(definition)
        )
        text = json.dumps(
            [{"id": b.id, "text": b.text} for b in request.blocks], ensure_ascii=False
        )
        native = self.config.provider not in {"custom", "anthropic"}
        for attempt in range(2):
            path, payload = self._request(instruction, text, definition, native=native)
            try:
                response = self.transport.post(path, payload, limit=32_768)
            except ProviderError as error:
                if not error.schema_mode_unsupported or not native:
                    raise
                # Same endpoint/model, JSON prompt fallback if native schema mode is unavailable.
                native = False
                path, payload = self._request(instruction, text, definition, native=False)
                response = self.transport.post(path, payload, limit=32_768)
            try:
                content = self._content(response)
                if not isinstance(content, str):
                    raise TypeError("content")
                value = strict_json(content)
                if not isinstance(value, dict):
                    raise TypeError("object required")
                # Validate JSON itself so strict JSON-native date/tuple handling works in Pydantic.
                parsed = schema.model_validate_json(
                    json.dumps(value, allow_nan=False), strict=True, extra="forbid"
                )
                return StructuredResult(
                    value=parsed,
                    provenance=Provenance(
                        self.config.provider,
                        self.transport.policy.identity,
                        self.config.model,
                        self.config.adapter_revision,
                        request.prompt_revision,
                    ),
                    usage=self._usage(response),
                )
            except (
                KeyError,
                IndexError,
                TypeError,
                ValueError,
                ValidationError,
                RecursionError,
                AttributeError,
            ):
                if attempt:
                    raise ProviderError("invalid_output") from None
                # Never echo raw output or exception: safe schema instruction only.
                instruction += "\nRepair: previous output failed JSON/schema validation. Match required fields and types exactly."
        raise ProviderError("invalid_output")

    def _request(
        self, system: str, text: str, definition: dict[str, Any], *, native: bool = True
    ) -> tuple[str, dict[str, Any]]:
        provider = self.config.provider
        model = self.config.model
        if provider == "anthropic":
            return "/v1/messages", {
                "model": model,
                "system": system,
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": text}],
            }
        if provider == "gemini":
            generation: dict[str, Any] = {"maxOutputTokens": 4096}
            if native:
                generation.update(
                    responseMimeType="application/json", responseJsonSchema=definition
                )
            return "/v1beta/models/" + quote(model, safe="") + ":generateContent", {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": generation,
            }
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
        }
        if provider == "ollama":
            payload.update(stream=False, options={"num_predict": 4096})
            if native:
                payload["format"] = definition
            return "/api/chat", payload
        if native:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "structured_output", "strict": True, "schema": definition},
            }
        payload["max_completion_tokens" if provider == "openai" else "max_tokens"] = 4096
        return "/chat/completions", payload

    def _content(self, response: dict[str, Any]) -> str:
        if self.config.provider == "anthropic":
            return "".join(b["text"] for b in response["content"] if b.get("type") == "text")
        if self.config.provider == "gemini":
            return "".join(
                b["text"]
                for b in response["candidates"][0]["content"]["parts"]
                if "text" in b and not b.get("thought", False)
            )
        if self.config.provider == "ollama":
            return response["message"]["content"]  # type: ignore[no-any-return]
        return response["choices"][0]["message"]["content"]  # type: ignore[no-any-return]

    @staticmethod
    def _usage(response: dict[str, Any]) -> dict[str, int]:
        usage = response.get("usage", response.get("usageMetadata", {}))
        if not isinstance(usage, dict):
            return {}
        counts = {
            k: v for k, v in usage.items() if isinstance(k, str) and type(v) is int and v >= 0
        }
        for key in ("prompt_eval_count", "eval_count"):
            value = response.get(key)
            if type(value) is int and value >= 0:
                counts[key] = value
        return counts
