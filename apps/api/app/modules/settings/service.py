"""T005 settings service: probe first, then atomic revisioned activation.

Probes never hold a database transaction; activation compares the expected
capability revision under a row lock and increments only that capability.
"""

from collections.abc import Callable
from dataclasses import replace

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.factory import (
    EMBEDDING_PROVIDERS,
    LLM_PROVIDERS,
    build_embeddings,
    build_llm,
)
from app.integrations.ai.mock import PROBE_TEXT, synthetic_context
from app.integrations.ai.ports import (
    EmbeddingProvider,
    InputBlock,
    LLMProvider,
    LLMRequest,
    ProviderConfig,
)
from app.integrations.ai.transport import FIXED_URLS
from app.modules.applications.invalidation import invalidate_applications
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import (
    AISnapshot,
    Capability,
    CapabilitySettings,
    ConfigMeta,
    ProbeResult,
    ProviderWrite,
    SettingsRead,
    StoredCapability,
    provider_destination,
)
from app.modules.settings.secrets import SecretStore

CAPABILITIES = frozenset({"llm", "embedding"})

PROBE_SYSTEM = "Connection check. Reply with the required JSON only."
PROBE_PROMPT_REVISION = "settings-probe-v1"


class ProbeReply(BaseModel):
    ok: bool


def _embedding_identity(provider_config: ProviderConfig) -> str:
    if provider_config.provider == "mock":
        return "synthetic://bundled"
    return provider_config.base_url or FIXED_URLS.get(provider_config.provider, "")


def _llm_provider(
    provider_config: ProviderConfig, key: str | None, transport: object | None = None
) -> LLMProvider:
    if transport is not None:
        from app.integrations.ai.llm import HTTPProvider
        from app.integrations.ai.transport import Transport

        return HTTPProvider(provider_config, Transport(provider_config, key, transport=transport))  # type: ignore[arg-type]
    return build_llm(provider_config, key)


def _embeddings_provider(
    provider_config: ProviderConfig, key: str | None, transport: object | None = None
) -> EmbeddingProvider:
    if transport is not None:
        from app.integrations.ai.embeddings import HTTPEmbeddings
        from app.integrations.ai.transport import Transport

        return HTTPEmbeddings(
            provider_config, Transport(provider_config, key, transport=transport)  # type: ignore[arg-type]
        )
    return build_embeddings(provider_config, key)


def probe_llm(
    provider_config: ProviderConfig, key: str | None, *, transport: object | None = None
) -> ProbeResult:
    """Probe the fixed synthetic input; connection errors are safe results."""
    try:
        provider = _llm_provider(provider_config, key, transport)
        result = provider.generate_structured_output(
            LLMRequest(
                system=PROBE_SYSTEM,
                blocks=(InputBlock(id="probe", text=PROBE_TEXT),),
                prompt_revision=PROBE_PROMPT_REVISION,
            ),
            ProbeReply,
        )
        reply = result.value
        return ProbeResult(
            ok=isinstance(reply, ProbeReply) and bool(reply.ok),
            identity=result.provenance.endpoint_identity,
        )
    except ProviderError as error:
        return ProbeResult(ok=False, safe_error=error.code)


def probe_embeddings(
    provider_config: ProviderConfig, key: str | None, *, transport: object | None = None
) -> ProbeResult:
    try:
        provider = _embeddings_provider(provider_config, key, transport)
        document = provider.embed_documents([PROBE_TEXT])[0]
        query = provider.embed_query(PROBE_TEXT)
        if len(document) != len(query):
            raise ProviderError("invalid_output")
        return ProbeResult(
            ok=True, dimension=len(document), identity=_embedding_identity(provider_config)
        )
    except ProviderError as error:
        return ProbeResult(ok=False, safe_error=error.code)


# Module-level so tests can substitute safe fake probes per capability.
PROBERS: dict[str, Callable[..., ProbeResult]] = {
    "llm": probe_llm,
    "embedding": probe_embeddings,
}


def _run_probe(capability: str, provider_config: ProviderConfig, key: str | None) -> ProbeResult:
    current = config.settings
    if current.app_demo_mode == "synthetic":
        with synthetic_context(current.synthetic_fixtures_root):
            return PROBERS[capability](provider_config, key)
    return PROBERS[capability](provider_config, key)


class SettingsService:
    def __init__(
        self,
        factory: Callable[[], Session],
        secret_store: SecretStore,
        probers: dict[str, Callable[..., ProbeResult]] | None = None,
    ) -> None:
        self.factory = factory
        self.secret_store = secret_store
        self.probers = PROBERS if probers is None else probers

    # -- stored state helpers ------------------------------------------------

    def _stored(
        self, capability: Capability, row: AISetting | None
    ) -> StoredCapability | None:
        raw = (row.llm if capability == "llm" else row.embedding) if row is not None else None
        if raw is None:
            return None
        try:
            return StoredCapability.model_validate(raw)
        except ValueError:
            raise AppError("settings_corrupt", 500, "Stored settings are unreadable") from None

    @staticmethod
    def _revision(row: AISetting | None, capability: str) -> int:
        if row is None:
            return 0
        return row.llm_revision if capability == "llm" else row.embedding_revision

    def _capability_read(
        self, capability: Capability, row: AISetting | None
    ) -> CapabilitySettings:
        stored = self._stored(capability, row)
        providers = LLM_PROVIDERS if capability == "llm" else EMBEDDING_PROVIDERS
        if config.settings.app_demo_mode != "synthetic":
            providers = providers - {"mock"}
        return CapabilitySettings(
            config=stored.config if stored else None,
            has_key=stored.key_ref is not None if stored else False,
            revision=self._revision(row, capability),
            ready=stored is not None and (not stored.config.hosted or stored.key_ref is not None),
            supported_providers=sorted(providers),
        )

    # -- contract API --------------------------------------------------------

    def read(self) -> SettingsRead:
        with self.factory() as session:
            row = session.get(AISetting, 1)
            return SettingsRead(
                llm=self._capability_read("llm", row),
                embedding=self._capability_read("embedding", row),
                active_generation_id=row.active_generation_id if row is not None else None,
            )

    def snapshot(self, capabilities: set[str] | None = None) -> AISnapshot:
        with self.factory() as session:
            row = session.get(AISetting, 1)
            include_llm = capabilities is None or "llm" in capabilities
            include_embedding = capabilities is None or "embedding" in capabilities
            llm_stored = self._stored("llm", row) if include_llm else None
            emb_stored = self._stored("embedding", row) if include_embedding else None
            return AISnapshot(
                llm_revision=self._revision(row, "llm"),
                embedding_revision=self._revision(row, "embedding"),
                generation_id=row.active_generation_id if row is not None else None,
                llm=llm_stored.config if llm_stored is not None else None,
                embedding=emb_stored.config if emb_stored is not None else None,
            )

    @staticmethod
    def _reusable_ref(candidate: ProviderWrite, stored: StoredCapability | None) -> str | None:
        if (
            not candidate.clear_key
            and stored is not None
            and candidate.provider == stored.config.provider
            and candidate.hosted == stored.config.hosted
            and provider_destination(candidate.provider, candidate.base_url)
            == provider_destination(stored.config.provider, stored.config.base_url)
        ):
            return stored.key_ref
        return None

    def _resolve_key(self, candidate: ProviderWrite, reusable_ref: str | None) -> str | None:
        if candidate.api_key is not None and candidate.api_key.get_secret_value().strip():
            return candidate.api_key.get_secret_value()
        return self.secret_store.get(reusable_ref) if reusable_ref is not None else None

    def test(self, capability: Capability, candidate: ProviderWrite) -> ProbeResult:
        if capability not in CAPABILITIES:
            raise AppError("not_found", 404, "Unknown settings capability")
        with self.factory() as session:
            stored = self._stored(capability, session.get(AISetting, 1))
        key = self._resolve_key(candidate, self._reusable_ref(candidate, stored))
        return _run_probe(capability, candidate.provider_config(), key)

    def save(
        self,
        capability: Capability,
        candidate: ProviderWrite,
        expected_revision: int,
        confirm_reindex: bool = False,
    ) -> SettingsRead:
        if capability not in CAPABILITIES:
            raise AppError("not_found", 404, "Unknown settings capability")
        with self.factory() as session:
            row = session.get(AISetting, 1)
            stored = self._stored(capability, row)
            current_revision = self._revision(row, capability)
        if expected_revision != current_revision:
            raise AppError("stale_revision", 409, "Settings changed, reload and retry")
        reusable_ref = self._reusable_ref(candidate, stored)
        key = self._resolve_key(candidate, reusable_ref)
        provided = candidate.api_key is not None and candidate.api_key.get_secret_value().strip() != ""
        provider_config = candidate.provider_config()
        # The probe runs outside any transaction and never sends user text.
        result = _run_probe(capability, provider_config, key)
        if not result.ok:
            raise AppError(
                "probe_failed", 422, f"Provider probe failed: {result.safe_error or 'unavailable'}"
            )
        if capability == "embedding" and provider_config.dimension is None and result.dimension:
            provider_config = replace(provider_config, dimension=result.dimension)
        new_ref = self.secret_store.put(key) if provided and key is not None else None
        final_ref = new_ref if provided else reusable_ref
        try:
            self._activate(
                capability,
                provider_config,
                final_ref,
                expected_revision,
                confirm_reindex=confirm_reindex,
            )
        except BaseException:
            try:
                self._discard_unreferenced(new_ref)
            except AppError:
                pass
            raise
        if stored is not None and stored.key_ref != final_ref:
            self._discard_unreferenced(stored.key_ref)
        return self.read()

    def _activate(
        self,
        capability: Capability,
        provider_config: ProviderConfig,
        key_ref: str | None,
        expected_revision: int,
        confirm_reindex: bool = False,
    ) -> None:
        import uuid
        from datetime import UTC, datetime

        from sqlalchemy import func

        from app.jobs.handlers.reindex import KIND_GENERATION_RECONCILE
        from app.jobs.models import Job
        from app.modules.candidates.profile_models import ProfileVersion
        from app.modules.retrieval.index import compute_embedding_identity
        from app.modules.retrieval.models import EmbeddingGeneration

        with self.factory() as session:
            row = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if row is None:
                row = AISetting(id=1)
                session.add(row)
                session.flush()
            if expected_revision != self._revision(row, capability):
                raise AppError("stale_revision", 409, "Settings changed, reload and retry")
            payload = StoredCapability(
                config=ConfigMeta(
                    provider=provider_config.provider,
                    model=provider_config.model,
                    base_url=provider_config.base_url,
                    hosted=provider_config.hosted,
                    destination_consent=provider_config.destination_consent,
                    dimension=provider_config.dimension,
                    document_mode=provider_config.document_mode,
                    query_mode=provider_config.query_mode,
                    adapter_revision=provider_config.adapter_revision,
                ),
                key_ref=key_ref,
            )
            if capability == "llm":
                row.llm = payload.model_dump(mode="json")
                row.llm_revision = row.llm_revision + 1
            else:
                now = datetime.now(UTC)
                previous_generation_id = row.active_generation_id
                if provider_config.dimension and provider_config.dimension > 0:
                    ident, ident_hash = compute_embedding_identity(provider_config)
                    current_gen = (
                        session.get(EmbeddingGeneration, row.active_generation_id)
                        if row.active_generation_id
                        else None
                    )
                    current_hash = current_gen.identity_hash if current_gen else None

                    is_new_identity = (
                        current_hash != ident_hash
                        if current_gen is not None
                        else False
                    )

                    if is_new_identity:
                        # Count approved profiles that will be affected by identity switch
                        approved_count = (
                            session.scalar(
                                select(func.count(ProfileVersion.id)).where(
                                    ProfileVersion.status == "approved"
                                )
                            )
                            or 0
                        )
                        if approved_count > 0 and not confirm_reindex:
                            raise AppError(
                                "reindex_confirmation_required",
                                409,
                                "Reindexing required for active profiles",
                                details={"affected_count": approved_count},
                            )

                        gen = session.scalar(
                            select(EmbeddingGeneration).where(
                                EmbeddingGeneration.identity_hash == ident_hash,
                                EmbeddingGeneration.regeneration_nonce == 0,
                            )
                        )
                        if gen is None:
                            gen = EmbeddingGeneration(
                                id=uuid.uuid4(),
                                identity_hash=ident_hash,
                                regeneration_nonce=0,
                                identity=ident,
                                dimension=provider_config.dimension,
                            )
                            session.add(gen)
                            session.flush()

                        row.active_generation_id = gen.id
                        row.embedding = payload.model_dump(mode="json")
                        row.embedding_revision = row.embedding_revision + 1

                        # Enqueue durable reconciliation job
                        reconcile_key = f"{gen.id}:{row.embedding_revision}:start"
                        job = Job(
                            kind=KIND_GENERATION_RECONCILE,
                            payload={"generation_id": str(gen.id), "after_profile_id": None},
                            candidate_id=None,
                            idempotency_key=reconcile_key,
                            status="queued",
                            attempt=0,
                            available_at=now,
                            embedding_revision=row.embedding_revision,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(job)
                    else:
                        # Initial configuration or key rotation with same identity
                        gen = current_gen
                        if gen is None:
                            gen = session.scalar(
                                select(EmbeddingGeneration).where(
                                    EmbeddingGeneration.identity_hash == ident_hash,
                                    EmbeddingGeneration.regeneration_nonce == 0,
                                )
                            )
                            if gen is None:
                                gen = EmbeddingGeneration(
                                    id=uuid.uuid4(),
                                    identity_hash=ident_hash,
                                    regeneration_nonce=0,
                                    identity=ident,
                                    dimension=provider_config.dimension,
                                )
                                session.add(gen)
                                session.flush()
                            row.active_generation_id = gen.id

                        row.embedding = payload.model_dump(mode="json")
                        row.embedding_revision = row.embedding_revision + 1

                        # For existing generation with key rotation, enqueue reconciliation
                        # at new revision for unfinished profiles
                        reconcile_key = f"{gen.id}:{row.embedding_revision}:start"
                        job = Job(
                            kind=KIND_GENERATION_RECONCILE,
                            payload={"generation_id": str(gen.id), "after_profile_id": None},
                            candidate_id=None,
                            idempotency_key=reconcile_key,
                            status="queued",
                            attempt=0,
                            available_at=now,
                            embedding_revision=row.embedding_revision,
                            created_at=now,
                            updated_at=now,
                        )
                        session.add(job)
                else:
                    row.embedding = payload.model_dump(mode="json")
                    row.embedding_revision = row.embedding_revision + 1
                if row.active_generation_id != previous_generation_id:
                    invalidate_applications(session, all_current=True)
            session.commit()

    def regenerate_embeddings(
        self, expected_revision: int, confirm_reindex: bool = False
    ) -> SettingsRead:
        """Explicitly regenerate embeddings by incrementing generation nonce."""
        import uuid
        from datetime import UTC, datetime

        from sqlalchemy import func

        from app.jobs.handlers.reindex import KIND_GENERATION_RECONCILE
        from app.jobs.models import Job
        from app.modules.candidates.profile_models import ProfileVersion
        from app.modules.retrieval.models import EmbeddingGeneration

        with self.factory() as session:
            row = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if row is None or row.embedding is None or row.active_generation_id is None:
                raise AppError("not_configured", 400, "Embedding capability is not configured")
            if expected_revision != row.embedding_revision:
                raise AppError("stale_revision", 409, "Settings changed, reload and retry")

            current_gen = session.get(EmbeddingGeneration, row.active_generation_id)
            if current_gen is None:
                raise AppError("generation_not_found", 404, "Active embedding generation not found")

            approved_count = (
                session.scalar(
                    select(func.count(ProfileVersion.id)).where(ProfileVersion.status == "approved")
                )
                or 0
            )
            if approved_count > 0 and not confirm_reindex:
                raise AppError(
                    "reindex_confirmation_required",
                    409,
                    "Reindexing required for active profiles",
                    details={"affected_count": approved_count},
                )

            max_nonce = (
                session.scalar(
                    select(func.coalesce(func.max(EmbeddingGeneration.regeneration_nonce), 0)).where(
                        EmbeddingGeneration.identity_hash == current_gen.identity_hash
                    )
                )
                or 0
            )
            new_nonce = max_nonce + 1

            new_gen = EmbeddingGeneration(
                id=uuid.uuid4(),
                identity_hash=current_gen.identity_hash,
                regeneration_nonce=new_nonce,
                identity=current_gen.identity,
                dimension=current_gen.dimension,
            )
            session.add(new_gen)
            session.flush()

            row.active_generation_id = new_gen.id
            row.embedding_revision = row.embedding_revision + 1

            invalidate_applications(session, all_current=True)

            now = datetime.now(UTC)
            reconcile_key = f"{new_gen.id}:{row.embedding_revision}:start"
            job = Job(
                kind=KIND_GENERATION_RECONCILE,
                payload={"generation_id": str(new_gen.id), "after_profile_id": None},
                candidate_id=None,
                idempotency_key=reconcile_key,
                status="queued",
                attempt=0,
                available_at=now,
                embedding_revision=row.embedding_revision,
                created_at=now,
                updated_at=now,
            )
            session.add(job)
            session.commit()
        return self.read()

    def _discard_unreferenced(self, ref: str | None) -> None:
        """Retire a credential after the revision change fences old work."""
        if ref is None:
            return
        with self.factory() as session:
            row = session.get(AISetting, 1)
            for stored in (self._stored("llm", row), self._stored("embedding", row)):
                if stored is not None and stored.key_ref == ref:
                    return
        self.secret_store.remove(ref)

    def clear(self, capability: Capability, expected_revision: int) -> SettingsRead:
        if capability not in CAPABILITIES:
            raise AppError("not_found", 404, "Unknown settings capability")
        with self.factory() as session:
            row = session.execute(
                select(AISetting).where(AISetting.id == 1).with_for_update()
            ).scalar_one_or_none()
            if row is None:
                row = AISetting(id=1)
                session.add(row)
                session.flush()
            if expected_revision != self._revision(row, capability):
                raise AppError("stale_revision", 409, "Settings changed, reload and retry")
            stored = self._stored(capability, row)
            if capability == "llm":
                row.llm = None
                row.llm_revision = row.llm_revision + 1
            else:
                row.embedding = None
                row.embedding_revision = row.embedding_revision + 1
                row.active_generation_id = None
                invalidate_applications(session, all_current=True)
            session.commit()
        if stored is not None:
            self._discard_unreferenced(stored.key_ref)
        return self.read()
