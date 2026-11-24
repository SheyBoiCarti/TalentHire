from collections.abc import Callable
from typing import Any

Handler = Callable[..., Any]

DEFINED_KINDS: set[str] = set()


class HandlerRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def register(self, kind: str, handler: Handler) -> None:
        if kind in self._handlers:
            raise ValueError(f"duplicate job kind: {kind}")
        self._handlers[kind] = handler

    def resolve(self, kind: str) -> Handler:
        return self._handlers[kind]

    def kinds(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))


registry = HandlerRegistry()

# Register handlers and populate defined kinds
from app.jobs.handlers.delete import KIND_CANDIDATE_DELETE  # noqa: F401
from app.jobs.handlers.documents import KIND_DOCUMENT_EXTRACT  # noqa: F401
from app.jobs.handlers.evaluate import KIND_APPLICATION_EVALUATE  # noqa: F401
from app.jobs.handlers.index import KIND_PROFILE_INDEX  # noqa: F401
from app.jobs.handlers.reindex import KIND_GENERATION_RECONCILE  # noqa: F401
from app.jobs.handlers.suggestions import KIND_VACANCY_SUGGEST  # noqa: F401
from app.jobs.handlers.work_evidence import KIND_WORK_EVIDENCE  # noqa: F401
