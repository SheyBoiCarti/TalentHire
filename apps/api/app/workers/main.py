import json
import logging
import signal
import sys
from datetime import UTC, datetime
from threading import Event, Thread
from time import monotonic
from types import FrameType
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db import SessionLocal
from app.jobs.queue import Queue
from app.jobs.registry import HandlerRegistry, registry
from app.jobs.worker import WorkerContext, run_once
from app.modules.evaluation.ranking import advance_rankings

logger = logging.getLogger(__name__)

MAX_CONSECUTIVE_FAILURES = 10
BASE_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 30.0


class JsonFormatter(logging.Formatter):
    """Formats log records as JSON with UTC timestamp, level, name, message, and exc_info."""

    def format(self, record: logging.LogRecord) -> str:
        log_data: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "name": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_data["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(log_data)


def configure_logging(app_env: str = "local") -> None:
    if app_env != "local":
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    else:
        logging.basicConfig(level=logging.INFO, force=True)


def calculate_backoff(
    consecutive_failures: int,
    base: float = BASE_BACKOFF_SECONDS,
    max_backoff: float = MAX_BACKOFF_SECONDS,
) -> float:
    return float(min(base * (2 ** max(0, consecutive_failures - 1)), max_backoff))


def heartbeat(factory: sessionmaker[Session] = SessionLocal) -> None:
    with factory.begin() as session:
        session.execute(
            text(
                "INSERT INTO worker_heartbeat(singleton,last_seen_at) VALUES(true,clock_timestamp()) "
                "ON CONFLICT(singleton) DO UPDATE SET last_seen_at=EXCLUDED.last_seen_at"
            )
        )


def heartbeat_loop(
    factory: sessionmaker[Session],
    context: WorkerContext,
    stopped: Event,
) -> None:
    while not stopped.is_set():
        try:
            heartbeat(factory)
        except SQLAlchemyError:
            logger.error("Worker heartbeat database unavailable")
            context.cancellation.set()

        active = context.active_lease
        if active is not None:
            try:
                ok = context.queue.heartbeat(active)
                if not ok:
                    context.cancellation.set()
            except SQLAlchemyError:
                context.cancellation.set()

        stopped.wait(20)


def run_worker_loop(
    context: WorkerContext,
    registry: HandlerRegistry,
    stopped: Event,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    base_backoff: float = BASE_BACKOFF_SECONDS,
    max_backoff: float = MAX_BACKOFF_SECONDS,
) -> None:
    context.cancellation.clear()
    consecutive_failures = 0
    next_ranking_check = 0.0
    while not stopped.is_set():
        try:
            ranked = False
            if monotonic() >= next_ranking_check:
                ranked = advance_rankings(context.factory)
                next_ranking_check = monotonic() + 1
            attempted = run_once(context, registry)
            consecutive_failures = 0
            if not attempted:
                if ranked:
                    next_ranking_check = 0
                elif not stopped.is_set():
                    stopped.wait(1.0)
        except Exception:
            consecutive_failures += 1
            logger.exception(
                "Error in worker main loop (consecutive failures: %d)",
                consecutive_failures,
            )
            if consecutive_failures >= max_consecutive_failures:
                logger.critical(
                    "Worker exceeded max consecutive failures (%d), exiting",
                    max_consecutive_failures,
                )
                sys.exit(1)
            backoff = calculate_backoff(consecutive_failures, base_backoff, max_backoff)
            if not stopped.is_set():
                stopped.wait(backoff)


def main() -> None:
    configure_logging(config.settings.app_env)
    stopped = Event()

    def stop(signum: int, frame: FrameType | None) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    queue = Queue(SessionLocal, registry)
    context = WorkerContext(factory=SessionLocal, queue=queue)
    context.cancellation.clear()

    with config.writer_lock(config.settings):
        logger.info("Worker started with %d registered handlers", len(registry.kinds()))

        heartbeat_thread = Thread(
            target=heartbeat_loop,
            args=(SessionLocal, context, stopped),
            daemon=True,
            name="worker-heartbeat",
        )
        heartbeat_thread.start()

        run_worker_loop(context, registry, stopped)

        heartbeat_thread.join(timeout=2.0)
    logger.info("Worker stopped")


if __name__ == "__main__":
    main()
