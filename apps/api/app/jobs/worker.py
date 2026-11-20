"""T008 job worker and execution loop."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.integrations.ai.ports import EmbeddingProvider, LLMProvider
from app.jobs.queue import Queue
from app.jobs.registry import HandlerRegistry
from app.jobs.schemas import Lease
from app.modules.documents.storage import DocumentStore
from app.modules.settings.service import SettingsService

logger = logging.getLogger(__name__)

Handler = Callable[[Lease, "WorkerContext"], None]
ProviderFactory = Callable[..., Any] | LLMProvider | EmbeddingProvider


@dataclass
class WorkerContext:
    factory: sessionmaker[Session]
    queue: Queue
    settings_service: SettingsService | None = None
    provider_factory: ProviderFactory | None = None
    document_store: DocumentStore | None = None
    cancellation: Event = field(default_factory=Event)
    active_lease: Lease | None = None


def run_once(context: WorkerContext, registry: HandlerRegistry | None = None) -> bool:
    """Claims and dispatches one eligible job.

    Returns False when idle and True when a dispatch was attempted.
    """
    context.cancellation.clear()
    reg = registry if registry is not None else context.queue.registry
    context.queue.reclaim()
    lease = context.queue.claim(kinds=reg.kinds())
    if lease is None:
        return False

    try:
        handler = reg.resolve(lease.kind)
    except KeyError:
        context.queue.fail(lease, AppError("unknown_handler", 500, "Unknown handler"))
        return True

    context.active_lease = lease
    try:
        handler(lease, context)
    except Exception as exc:
        logger.exception("Handler failed for job %s of kind %s", lease.job_id, lease.kind)
        context.queue.fail(lease, exc)
    finally:
        context.active_lease = None

    return True
