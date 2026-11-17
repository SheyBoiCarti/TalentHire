from datetime import UTC, datetime

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import get_session
from app.main import create_app
from app.routers import ROUTERS


def test_health_extension_revision_and_registered_routes(client, db):
    assert client.get("/api/v1/health").json() == {"status": "ok", "database": "ready"}
    assert db.scalar(text("SELECT extname FROM pg_extension WHERE extname='vector'")) == "vector"
    assert (
        db.scalar(text("SELECT version_num FROM alembic_version"))
        == ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    )
    paths = client.get("/openapi.json").json()["paths"]
    expected = {"/api/v1" + route.path for router in ROUTERS for route in router.routes}
    assert set(paths) == expected
    assert "/api/v1/health" in paths
    assert not any(word in path for path in paths for word in ("account", "session", "login"))


def test_recreating_api_preserves_manually_inserted_heartbeat(client, db_factory):
    sentinel = datetime(2001, 1, 1, tzinfo=UTC)
    with db_factory.begin() as session:
        session.execute(
            text("INSERT INTO worker_heartbeat(singleton,last_seen_at) VALUES(true,:ts)"),
            {"ts": sentinel},
        )
    app = create_app()

    def test_session():
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    with TestClient(app) as restarted:
        assert restarted.get("/api/v1/health").status_code == 200
    with db_factory() as session:
        assert session.scalar(text("SELECT last_seen_at FROM worker_heartbeat")) == sentinel


def test_migration_reentry_is_idempotent(db_engine):
    from app.migrate import upgrade

    upgrade(db_engine)
    upgrade(db_engine)
    with db_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 1


def test_worker_heartbeat_is_a_single_upserted_liveness_row(db_factory):
    from app.workers.main import heartbeat

    heartbeat(db_factory)
    with db_factory() as session:
        first = session.scalar(text("SELECT last_seen_at FROM worker_heartbeat WHERE singleton"))
    heartbeat(db_factory)
    with db_factory() as session:
        second = session.scalar(text("SELECT last_seen_at FROM worker_heartbeat WHERE singleton"))
        assert second >= first
        assert session.scalar(text("SELECT count(*) FROM worker_heartbeat")) == 1


def test_migration_waits_for_advisory_lock(db_engine):
    import os
    import subprocess
    import sys
    import time
    from uuid import uuid4

    from app.migrate import MIGRATION_LOCK

    marker = "tv_migrate_" + uuid4().hex
    url = db_engine.url.update_query_dict({"application_name": marker})
    process = None
    with db_engine.connect() as blocker:
        blocker.execute(text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK})
        blocker.commit()
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "app.migrate"],
                env={**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            deadline = time.monotonic() + 10
            waiting = False
            while time.monotonic() < deadline and process.poll() is None:
                with db_engine.connect() as observer:
                    waiting = observer.scalar(
                        text(
                            "SELECT EXISTS(SELECT 1 FROM pg_stat_activity "
                            "WHERE application_name=:marker AND wait_event='advisory')"
                        ),
                        {"marker": marker},
                    )
                if waiting:
                    break
                time.sleep(0.02)
            assert waiting, "Migration must wait on the PostgreSQL advisory lock"
        finally:
            blocker.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK})
            blocker.commit()
            if process is not None:
                try:
                    _output, errors = process.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                    raise
    assert process.returncode == 0, errors.decode()
