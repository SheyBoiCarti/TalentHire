"""T005 settings wire DTOs. Credentials are SecretStr and never serialized."""

from typing import TYPE_CHECKING, Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, model_validator

from app.integrations.ai.factory import EMBEDDING_PROVIDERS, LLM_PROVIDERS
from app.integrations.ai.transport import FIXED_URLS

if TYPE_CHECKING:
    from app.integrations.ai.ports import ProviderConfig

PROVIDERS = LLM_PROVIDERS | EMBEDDING_PROVIDERS
Capability = Literal["llm", "embedding"]


class ConfigMeta(BaseModel):
    """Stored nonsecret provider metadata; never includes any credential."""

    model_config = ConfigDict(extra="forbid")
    provider: str
    model: str
    base_url: str | None = None
    hosted: bool
    destination_consent: bool
    dimension: int | None = None
    document_mode: str | None = None
    query_mode: str | None = None
    adapter_revision: str


class StoredCapability(BaseModel):
    """The JSONB document shape: metadata plus an opaque secret ref only."""

    model_config = ConfigDict(extra="forbid")
    config: ConfigMeta
    key_ref: str | None = None


class CapabilitySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: ConfigMeta | None
    has_key: bool
    revision: int
    ready: bool
    supported_providers: list[str]


class SettingsRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    llm: CapabilitySettings
    embedding: CapabilitySettings
    active_generation_id: UUID | None


def provider_destination(provider: str, base_url: str | None) -> str | None:
    destination = base_url or FIXED_URLS.get(provider)
    return destination.rstrip("/") if destination else None


class AISnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    llm_revision: int
    embedding_revision: int
    generation_id: UUID | None = None
    llm: ConfigMeta | None = None
    embedding: ConfigMeta | None = None


class ProbeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: bool
    dimension: int | None = None
    identity: str | None = None
    safe_error: str | None = None
    scope: Literal["basic_connection", "embeddings"] | None = None


def _validate_destination(provider: str, base_url: str | None) -> str | None:
    destination = provider_destination(provider, base_url)
    if destination is None:
        return None
    lowered = destination.lower()
    if any(
        marker in lowered
        for marker in ("userinfo@", "://user:", "://pass:", "?", "#", "\\", " ")
    ) or not lowered.startswith(("http://", "https://")):
        raise ValueError("Endpoint URLs must be plain HTTP or HTTPS without credentials")
    return destination


class ProviderWrite(BaseModel):
    """Capability configuration fields shared by test and save requests."""

    model_config = ConfigDict(extra="forbid")
    provider: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    model: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
    base_url: Annotated[str | None, StringConstraints(max_length=2048)] = None
    hosted: bool = True
    destination_consent: bool = False
    dimension: int | None = Field(default=None, ge=1, le=65536)
    document_mode: Annotated[str | None, StringConstraints(max_length=64)] = None
    query_mode: Annotated[str | None, StringConstraints(max_length=64)] = None
    adapter_revision: Annotated[str, StringConstraints(min_length=1, max_length=32)] = "1"
    api_key: SecretStr | None = None
    clear_key: bool = False
    hosted_consent_destination: Annotated[str | None, StringConstraints(max_length=2048)] = None

    @model_validator(mode="after")
    def check_destination_consent(self) -> "ProviderWrite":
        if self.provider not in PROVIDERS:
            raise ValueError("Unsupported provider")
        if self.clear_key and self.api_key is not None:
            raise ValueError("Either supply a key or request clear, not both")
        destination = _validate_destination(self.provider, self.base_url)
        if self.hosted:
            supplied = self.hosted_consent_destination
            # Consent is bound to one normalized destination; a changed
            # destination always requires explicit consent for it again.
            if not self.destination_consent:
                target = destination or "the hosted destination"
                raise ValueError(
                    'Check "I consent to sending this capability\'s prompts to that destination" '
                    f"to allow requests to {target}."
                )
            if supplied is None or destination is None:
                target = destination or "the hosted destination"
                raise ValueError(
                    f"Confirm destination consent for {target} before continuing."
                )
            if supplied.strip().rstrip("/") != destination:
                raise ValueError(
                    f"Destination changed to {destination}. Confirm destination consent again."
                )
        elif self.hosted_consent_destination is not None:
            raise ValueError("Local providers do not accept a hosted consent destination")
        return self

    def provider_config(self) -> "ProviderConfig":
        from app.integrations.ai.ports import ProviderConfig

        return ProviderConfig(
            provider=self.provider,
            model=self.model,
            base_url=self.base_url,
            hosted=self.hosted,
            destination_consent=self.destination_consent,
            dimension=self.dimension,
            document_mode=self.document_mode,
            query_mode=self.query_mode,
            adapter_revision=self.adapter_revision,
        )


class TestWrite(ProviderWrite):
    pass


class ConfigWrite(ProviderWrite):
    expected_revision: int = Field(ge=0)
    confirm_reindex: bool = False


class RegenerateWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    confirm_reindex: bool = False


class ClearWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
