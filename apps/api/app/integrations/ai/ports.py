"""Application-owned DTOs and capability ports, independent of transport protocols."""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True)
class ProviderConfig:
    provider: str
    model: str
    base_url: str | None = None
    hosted: bool = True
    destination_consent: bool = False
    dimension: int | None = None
    document_mode: str | None = None
    query_mode: str | None = None
    adapter_revision: str = "1"


@dataclass(frozen=True)
class Provenance:
    provider: str
    endpoint_identity: str
    model: str
    adapter_revision: str
    prompt_revision: str


@dataclass(frozen=True)
class InputBlock:
    id: str
    text: str


@dataclass(frozen=True)
class LLMRequest:
    system: str
    blocks: tuple[InputBlock, ...]
    prompt_revision: str
    max_output_tokens: int = 4096


@dataclass(frozen=True)
class StructuredResult:
    value: BaseModel
    provenance: Provenance
    usage: dict[str, int]


class LLMProvider(Protocol):
    def generate_structured_output(
        self, request: LLMRequest, schema: type[BaseModel]
    ) -> StructuredResult: ...


class EmbeddingProvider(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...
