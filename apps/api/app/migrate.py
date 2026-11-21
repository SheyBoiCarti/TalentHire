"""Serialize startup migrations on the same connection used by Alembic."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from app import config
from app.db import engine
from app.locks import MIGRATION_LOCK


def upgrade(database: Engine = engine) -> None:
    configuration = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with database.connect() as connection:
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK})
        # The advisory lock is session scoped and survives this commit. Alembic
        # needs a fresh transaction so that its schema changes actually commit.
        connection.commit()
        try:
            configuration.attributes["connection"] = connection
            command.upgrade(configuration, "head")
        finally:
            connection.rollback()
            connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK})
            connection.commit()


if __name__ == "__main__":
    with config.writer_lock(config.settings):
        upgrade()
