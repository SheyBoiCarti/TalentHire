"""Capability-limited factories. No fallback, probing, network or implicit credentials."""

from .embeddings import HTTPEmbeddings
from .errors import ProviderError
from .llm import HTTPProvider
from .ports import EmbeddingProvider, LLMProvider, ProviderConfig
from .transport import Transport

LLM_PROVIDERS = frozenset({"openai", "openrouter", "custom", "anthropic", "gemini", "ollama", "mock"})
EMBEDDING_PROVIDERS = frozenset({"openai", "custom", "nvidia", "gemini", "ollama", "mock"})


def _validate(config: ProviderConfig, key: str | None, allowed: frozenset[str]) -> None:
    if not isinstance(config, ProviderConfig):
        raise ProviderError("missing_config")
    if (
        not isinstance(config.provider, str)
        or not isinstance(config.model, str)
        or (config.base_url is not None and not isinstance(config.base_url, str))
        or type(config.hosted) is not bool
        or type(config.destination_consent) is not bool
        or not isinstance(config.adapter_revision, str)
        or (config.document_mode is not None and not isinstance(config.document_mode, str))
        or (config.query_mode is not None and not isinstance(config.query_mode, str))
    ):
        raise ProviderError("missing_config")
    if config.provider not in allowed:
        raise ProviderError("unsupported_model")
    if (
        not config.model.strip()
        or len(config.model) > 256
        or config.model.startswith("models/")
        or not config.adapter_revision
        or config.adapter_revision != "1"
        or (
            config.dimension is not None
            and (type(config.dimension) is not int or not 1 <= config.dimension <= 65536)
        )
    ):
        raise ProviderError("missing_config")
    if key is not None and not isinstance(key, str):
        raise ProviderError("invalid_key")
    if config.hosted and config.provider != "mock" and (not key or not key.strip()):
        raise ProviderError("missing_config")
    if key is not None and (not isinstance(key, str) or any(ord(c) < 32 for c in key)):
        raise ProviderError("invalid_key")
    if config.provider == "nvidia" and (
        config.document_mode not in {None, "passage"} or config.query_mode not in {None, "query"}
    ):
        raise ProviderError("missing_config")
    if config.provider == "gemini" and (
        config.document_mode not in {None, "RETRIEVAL_DOCUMENT"}
        or config.query_mode not in {None, "RETRIEVAL_QUERY"}
    ):
        raise ProviderError("missing_config")
    if config.provider not in {"gemini", "nvidia"} and (
        config.document_mode is not None or config.query_mode is not None
    ):
        raise ProviderError("missing_config")


def build_llm(config: ProviderConfig, key: str | None) -> LLMProvider:
    _validate(config, key, LLM_PROVIDERS)
    if config.provider == "mock":
        from .mock import MockLLM

        return MockLLM(config)
    return HTTPProvider(config, Transport(config, key))


def build_embeddings(config: ProviderConfig, key: str | None) -> EmbeddingProvider:
    _validate(config, key, EMBEDDING_PROVIDERS)
    if config.provider == "mock":
        from .mock import MockEmbeddings

        return MockEmbeddings(config)
    return HTTPEmbeddings(config, Transport(config, key))
