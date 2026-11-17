"""Embedding protocol mappings and strict finite, nonzero unit-vector validation."""

from math import hypot, isfinite
from typing import Any
from urllib.parse import quote

from .errors import ProviderError
from .ports import ProviderConfig
from .transport import Transport


def validate_vector(vector: list[float], dimension: int) -> list[float]:
    try:
        valid_values = isinstance(vector, list) and all(
            type(x) in {int, float} and isfinite(x) for x in vector
        )
    except (OverflowError, TypeError, ValueError):
        valid_values = False
    if (
        not valid_values
        or not isinstance(vector, list)
        or type(dimension) is not int
        or dimension <= 0
        or len(vector) != dimension
    ):
        raise ProviderError("invalid_output")
    # Scale first: even hypot may overflow for a finite vector with a norm > DBL_MAX.
    scale = max(abs(x) for x in vector)
    if scale == 0:
        raise ProviderError("invalid_output")
    scaled = [x / scale for x in vector]
    norm = hypot(*scaled)
    return [x / norm for x in scaled]


class HTTPEmbeddings:
    def __init__(self, config: ProviderConfig, transport: Transport) -> None:
        self.config = config
        self.transport = transport
        self.observed_dimension: int | None = config.dimension
        self.usage: dict[str, int] = {}

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, query=False)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], query=True)[0]

    def _embed(self, texts: list[str], *, query: bool) -> list[list[float]]:
        if (
            not texts
            or len(texts) > 32
            or any(not isinstance(t, str) or not t for t in texts)
            or sum(len(t) for t in texts) > 100_000
        ):
            raise ProviderError("invalid_output")
        provider, model = self.config.provider, self.config.model
        payload: dict[str, Any]
        if provider == "gemini":
            mode = (
                (self.config.query_mode or "RETRIEVAL_QUERY")
                if query
                else (self.config.document_mode or "RETRIEVAL_DOCUMENT")
            )
            requests = [
                {"model": "models/" + model, "content": {"parts": [{"text": t}]}, "taskType": mode}
                for t in texts
            ]
            if query:
                path = "/v1beta/models/" + quote(model, safe="") + ":embedContent"
                payload = requests[0]
            else:
                path = "/v1beta/models/" + quote(model, safe="") + ":batchEmbedContents"
                payload = {"requests": requests}
        else:
            payload = {"model": model, "input": texts}
            path = "/api/embed" if provider == "ollama" else "/embeddings"
            if provider == "ollama":
                payload["truncate"] = False
            elif provider == "nvidia":
                payload["input_type"] = (
                    (self.config.query_mode or "query")
                    if query
                    else (self.config.document_mode or "passage")
                )
                payload["encoding_format"] = "float"
        response = self.transport.post(path, payload, limit=8 * 1024 * 1024)
        try:
            if provider == "gemini":
                vectors = (
                    [response["embedding"]["values"]]
                    if query
                    else [e["values"] for e in response["embeddings"]]
                )
            elif provider == "ollama":
                vectors = response["embeddings"]
            else:
                data = response["data"]
                if not isinstance(data, list) or len(data) != len(texts):
                    raise ValueError("count")
                indexes = [e["index"] for e in data]
                if any(type(i) is not int for i in indexes) or sorted(indexes) != list(
                    range(len(texts))
                ):
                    raise ValueError("indexes")
                vectors = [e["embedding"] for e in sorted(data, key=lambda e: e["index"])]
            if not isinstance(vectors, list) or len(vectors) != len(texts):
                raise ValueError("count")
            dimension = self.observed_dimension
            if dimension is None:
                dimension = len(vectors[0])
            normalized = [validate_vector(v, dimension) for v in vectors]
            self.observed_dimension = dimension
            raw_usage = response.get("usage", {})
            self.usage = (
                {k: v for k, v in raw_usage.items() if type(v) is int and v >= 0}
                if isinstance(raw_usage, dict)
                else {}
            )
            for key in ("prompt_eval_count", "eval_count"):
                value = response.get(key)
                if type(value) is int and value >= 0:
                    self.usage[key] = value
            return normalized
        except (KeyError, TypeError, IndexError, ValueError, OverflowError):
            raise ProviderError("invalid_output") from None
