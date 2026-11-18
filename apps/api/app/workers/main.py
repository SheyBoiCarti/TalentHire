import logging
import signal
from threading import Event, Thread
from types import FrameType

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db import SessionLocal
from app.jobs.queue import Queue
from app.jobs.registry import registry
from app.jobs.worker import WorkerContext, run_once

logger = logging.getLogger(__name__)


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


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stopped = Event()

    def stop(signum: int, frame: FrameType | None) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    queue = Queue(SessionLocal, registry)
    context = WorkerContext(factory=SessionLocal, queue=queue)

    with config.writer_lock(config.settings):
        logger.info("Worker started with %d registered handlers", len(registry.kinds()))

        heartbeat_thread = Thread(
            target=heartbeat_loop,
            args=(SessionLocal, context, stopped),
            daemon=True,
            name="worker-heartbeat",
        )
        heartbeat_thread.start()

        while not stopped.is_set():
            try:
                attempted = run_once(context, registry)
                if not attempted:
                    stopped.wait(1.0)
            except Exception:
                logger.exception("Error in worker main loop")
                stopped.wait(1.0)

        heartbeat_thread.join(timeout=2.0)
    logger.info("Worker stopped")


if __name__ == "__main__":
    main()
