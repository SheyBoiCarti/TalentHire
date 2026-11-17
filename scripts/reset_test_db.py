#!/usr/bin/env python3
"""Reset ONLY the disposable test-compose database before an e2e scenario.

Refuses to run outside the test Compose project: APP_ENV must be test, the
database host must be the internal service name and the database must be the
test project's default. There is no production reset HTTP route.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))

from sqlalchemy import text  # noqa: E402

from app.config import Settings  # noqa: E402


def main() -> int:
    settings = Settings(app_env="test")
    if (
        settings.app_env != "test"
        or settings.database_url.host != "db"
        or settings.database_url.database != "talentvector"
    ):
        print("Refusing to reset: not the disposable test Compose database")
        return 2
    from sqlalchemy import create_engine

    engine = create_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            names = connection.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' "
                    "AND tablename != 'alembic_version'"
                )
            ).scalars().all()
            if names:
                quoted = ", ".join('"' + name.replace('"', '""') + '"' for name in names)
                connection.execute(
                    text("TRUNCATE " + quoted + " RESTART IDENTITY CASCADE")
                )
        print("Test database reset:", ", ".join(sorted(names)) if names else "empty")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
