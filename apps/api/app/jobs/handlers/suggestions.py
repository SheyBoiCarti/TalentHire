"""T012 vacancy criteria suggestion job handler and execution."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.common.time import utcnow
from app.errors import AppError
from app.integrations.ai.errors import ProviderError
from app.integrations.ai.factory import build_llm
from app.integrations.ai.ports import (
    InputBlock,
    LLMProvider,
    LLMRequest,
    Provenance,
    ProviderConfig,
)
from app.jobs.models import Job
from app.jobs.registry import DEFINED_KINDS, registry
from app.jobs.schemas import Lease
from app.modules.settings.models import AISetting
from app.modules.settings.schemas import StoredCapability
from app.modules.settings.secrets import SecretStore
from app.modules.vacancies.models import Vacancy
from app.modules.vacancies.suggestion_models import SuggestionRun
from app.modules.vacancies.suggestion_schema import (
    SUGGESTION_PROMPT_REVISION,
    SuggestionDraft,
    validate_suggestion_sources,
)

KIND_VACANCY_SUGGEST = "vacancy.suggest"
DEFINED_KINDS.add(KIND_VACANCY_SUGGEST)

MAX_INPUT_CHARS = 100_000
# Hosted reasoning models count internal reasoning toward the completion budget.
MAX_OUTPUT_TOKENS = 16_384
PROMPT_PATH = Path(f"prompts/{SUGGESTION_PROMPT_REVISION}.txt")


def load_draft_prompt() -> str:
    """Load draft suggestions system prompt from repository or container paths."""
    candidates = [
        PROMPT_PATH,
        Path("/workspace") / PROMPT_PATH,
        Path("/workspace/apps/api") / PROMPT_PATH,
            Path(__file__).resolve().parents[5] / PROMPT_PATH,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    raise RuntimeError(f"Missing suggestion prompt: {PROMPT_PATH}")


def _resolve_llm_provider(ctx: Any, stored_llm: dict[str, Any]) -> LLMProvider:
    if ctx.provider_factory is not None:
        if hasattr(ctx.provider_factory, "generate_structured_output"):
            return cast(LLMProvider, ctx.provider_factory)
        if callable(ctx.provider_factory):
            try:
                stored = StoredCapability.model_validate(stored_llm)
                key = None
                if stored.key_ref:
                    try:
                        if ctx.settings_service and hasattr(ctx.settings_service, "secret_store"):
                            key = ctx.settings_service.secret_store.get(stored.key_ref)
                        else:
                            key = SecretStore(
                                config.settings.secrets_root / "secrets.json"
                            ).get(stored.key_ref)
                    except (KeyError, ValueError, OSError, AppError):
                        key = None
                return cast(LLMProvider, ctx.provider_factory(stored.config, key))
            except (TypeError, ValueError):
                try:
                    return cast(LLMProvider, ctx.provider_factory(stored_llm))
                except TypeError:
                    pass

    stored = StoredCapability.model_validate(stored_llm)
    key = None
    if stored.key_ref:
        try:
            if ctx.settings_service and hasattr(ctx.settings_service, "secret_store"):
                key = ctx.settings_service.secret_store.get(stored.key_ref)
            else:
                key = SecretStore(config.settings.secrets_root / "secrets.json").get(stored.key_ref)
        except (KeyError, ValueError, OSError, AppError):
            key = None
    provider_config = ProviderConfig(**stored.config.model_dump())
    return build_llm(provider_config, key)


def handle_vacancy_suggest(first: Any, second: Any) -> None:
    """Worker handler for vacancy criteria suggestion jobs."""
    if isinstance(first, Lease):
        lease: Lease = first
        ctx: Any = second
    else:
        ctx = first
        lease = second

    payload = lease.payload
    vacancy_id = uuid.UUID(payload["vacancy_id"])
    payload_desc_rev = int(payload["description_revision"])

    # 1. Pre-call guards outside long transactions
    with ctx.factory.begin() as session:
        setting = session.get(AISetting, 1)
        if setting is None or setting.llm is None:
            raise AppError("ai_not_configured", 409, "LLM capability is not configured")

        stale_error: str | None = None
        if lease.llm_revision is not None and setting.llm_revision != lease.llm_revision:
            stale_error = "stale_revision"

        vacancy = session.get(Vacancy, vacancy_id)
        if vacancy is None:
            stale_error = stale_error or "not_found"
        elif vacancy.status != "open":
            stale_error = stale_error or "vacancy_closed"
        elif vacancy.description_revision != payload_desc_rev:
            stale_error = stale_error or "stale_revision"

        if stale_error is not None:
            job = session.execute(
                select(Job).where(Job.id == lease.job_id).with_for_update()
            ).scalar_one_or_none()
            if job is not None and job.lease_token == lease.token:
                job.status = "cancelled"
                job.safe_error = stale_error
                job.lease_token = None
                job.lease_until = None
                job.updated_at = utcnow()
                session.flush()
            return

        stored_llm = setting.llm
        llm_rev = setting.llm_revision
        pinned_description = vacancy.description
        pinned_desc_rev = vacancy.description_revision

    # 2. Execution strictly outside DB transaction
    if len(pinned_description) > MAX_INPUT_CHARS:
        raise AppError(
            "input_too_large",
            422,
            f"Input text exceeds maximum length of {MAX_INPUT_CHARS} characters",
        )

    llm_provider = _resolve_llm_provider(ctx, stored_llm)
    block_id = f"description:{pinned_desc_rev}"
    input_blocks = (InputBlock(id=block_id, text=pinned_description),)
    base_prompt = load_draft_prompt()
    validated_draft: SuggestionDraft | None = None
    llm_provenance: Provenance | None = None
    generation_error: str | None = None
    repair_instruction = ""

    for attempt in range(2):
        try:
            request = LLMRequest(
                system=base_prompt + repair_instruction,
                blocks=input_blocks,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                prompt_revision=SUGGESTION_PROMPT_REVISION + ("_repair" if attempt else ""),
            )
            result = llm_provider.generate_structured_output(request, SuggestionDraft)
            raw_draft = SuggestionDraft.model_validate(result.value)
            validated_draft = validate_suggestion_sources(
                raw_draft, pinned_description, pinned_desc_rev, repair_offsets=True
            )
            llm_provenance = getattr(result, "provenance", None)
            break
        except AppError as exc:
            if exc.code != "invalid_output":
                raise
            if attempt == 1:
                generation_error = exc.code
                break
            repair_instruction = (
                "\nRepair: copy each excerpt verbatim from the supplied block. "
                "Choose a longer quote if it occurs more than once. Use the exact block ID, "
                "and set start and end to 0. "
                "Give at most four proposals and list other requirements for review."
            )
        except (ProviderError, ValidationError) as exc:
            if isinstance(exc, ProviderError) and exc.code not in {
                "invalid_output",
                "invalid_response",
            }:
                raise
            if attempt == 1:
                generation_error = "invalid_output"
                break
            repair_instruction = (
                "\nRepair: return one JSON object matching the required fields and types exactly. "
                "Give at most four proposals, with at most four short alternatives per evidence group. "
                "List other requirements for review and output JSON directly."
            )

    if validated_draft is None:
        # Preserve explicitly listed requirements even if the provider cannot produce a draft.
        validated_draft = validate_suggestion_sources(
            SuggestionDraft(), pinned_description, pinned_desc_rev
        )
        if not validated_draft.requirements_to_review:
            raise AppError("invalid_output", 422, "Suggestion output could not be validated")

    # 3. Publication transaction under locks
    prov: dict[str, Any] = {}
    if llm_provenance is not None:
        prov = {
            "provider": getattr(llm_provenance, "provider", "unknown"),
            "endpoint_identity": getattr(llm_provenance, "endpoint_identity", ""),
            "model": getattr(llm_provenance, "model", "unknown"),
            "adapter_revision": getattr(llm_provenance, "adapter_revision", "1"),
            "prompt_revision": getattr(
                llm_provenance, "prompt_revision", SUGGESTION_PROMPT_REVISION
            ),
        }
    prov.setdefault("prompt_revision", request.prompt_revision)
    if generation_error:
        provider_settings = StoredCapability.model_validate(stored_llm).config
        prov.update(
            provider=provider_settings.provider,
            model=provider_settings.model,
            generation_error=generation_error,
        )
    prov["llm_revision"] = llm_rev

    def guard(session: Session) -> None:
        # Lock hierarchy: settings -> vacancy -> job
        st = session.execute(
            select(AISetting).where(AISetting.id == 1).with_for_update()
        ).scalar_one_or_none()
        if st is None or st.llm is None:
            raise AppError("ai_not_configured", 409, "LLM capability is not configured")
        if lease.llm_revision is not None and st.llm_revision != lease.llm_revision:
            raise AppError("stale_revision", 409, "LLM settings revision has changed")

        vac = session.execute(
            select(Vacancy).where(Vacancy.id == vacancy_id).with_for_update()
        ).scalar_one_or_none()
        if vac is None:
            raise AppError("not_found", 404, "Vacancy not found")
        if vac.status != "open":
            raise AppError("vacancy_closed", 409, "Vacancy is not open")
        if vac.description_revision != payload_desc_rev:
            raise AppError("stale_revision", 409, "Vacancy description revision has changed")

    def write(session: Session) -> dict[str, Any]:
        existing = session.execute(
            select(SuggestionRun).where(SuggestionRun.job_id == lease.job_id)
        ).scalar_one_or_none()
        if existing is not None:
            return {"suggestion_run_id": str(existing.id)}

        run = SuggestionRun(
            id=uuid.uuid4(),
            vacancy_id=vacancy_id,
            description_revision=payload_desc_rev,
            llm_revision=llm_rev,
            provenance=prov,
            job_id=lease.job_id,
            draft=validated_draft.model_dump(mode="json"),
            stale=False,
        )
        session.add(run)
        session.flush()
        return {"suggestion_run_id": str(run.id)}

    with ctx.factory.begin() as session:
        ctx.queue.publish(session, lease, guard, write)


registry.register(KIND_VACANCY_SUGGEST, handle_vacancy_suggest)
