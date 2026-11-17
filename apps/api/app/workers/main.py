import logging
import signal
from threading import Event
from types import FrameType

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db import SessionLocal
from app.jobs.registry import registry

logger = logging.getLogger(__name__)


def heartbeat(factory: sessionmaker[Session] = SessionLocal) -> None:
    with factory.begin() as session:
        session.execute(
            text(
                "INSERT INTO worker_heartbeat(singleton,last_seen_at) VALUES(true,clock_timestamp()) "
                "ON CONFLICT(singleton) DO UPDATE SET last_seen_at=EXCLUDED.last_seen_at"
            )
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    stopped = Event()

    def stop(signum: int, frame: FrameType | None) -> None:
        stopped.set()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with config.writer_lock(config.settings):
        logger.info("Worker started with %d registered handlers", len(registry.kinds()))
        while not stopped.is_set():
            try:
                heartbeat()
            except SQLAlchemyError:
                logger.error("Worker heartbeat database unavailable")
            stopped.wait(20)
    logger.info("Worker stopped")


if __name__ == "__main__":
    main()
