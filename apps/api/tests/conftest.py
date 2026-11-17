"""Real isolated PostgreSQL fixtures; unit/host tests never request the database."""

from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import config
from app.db import get_session
from app.main import create_app
from app.migrate import upgrade


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("External HTTP requires an explicit MockTransport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.fixture(scope="session")
def db_engine():
    name = "tv_test_" + uuid4().hex
    application_url = config.settings.database_url
    admin = create_engine(application_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    engine = None
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        engine = create_engine(application_url.set(database=name), pool_pre_ping=True)
        upgrade(engine)
        yield engine
    finally:
        if engine is not None:
            engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def db_factory(db_engine):
    factory = sessionmaker(db_engine, expire_on_commit=False)
    yield factory
    with db_engine.begin() as connection:
        names = (
            connection.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename != 'alembic_version'"
                )
            )
            .scalars()
            .all()
        )
        if names:
            quoted = ", ".join('"' + name.replace('"', '""') + '"' for name in names)
            connection.execute(text("TRUNCATE " + quoted + " RESTART IDENTITY CASCADE"))


@pytest.fixture
def db(db_factory):
    with db_factory() as session:
        yield session


@pytest.fixture
def client(db_factory, monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        config,
        "settings",
        config.Settings(
            app_env="test", documents_root=tmp_path / "documents", secrets_root=tmp_path / "secrets"
        ),
    )
    app = create_app()

    def test_session():
        with db_factory() as session:
            yield session

    app.dependency_overrides[get_session] = test_session
    with TestClient(app) as test_client:
        yield test_client
