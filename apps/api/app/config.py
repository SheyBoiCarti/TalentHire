"""Validated immutable server configuration; constructing it performs no I/O."""

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(frozen=True, extra="ignore")
    app_env: Literal["local", "test", "production"] = "local"
    db_url: str = Field(
        default="postgresql+psycopg://talentvector:talentvector_local@db:5432/talentvector",
        validation_alias=AliasChoices("DATABASE_URL", "db_url"),
    )
    db_pool_size: int = Field(
        default=5,
        ge=1,
        validation_alias=AliasChoices("DATABASE_POOL_SIZE", "DB_POOL_SIZE", "db_pool_size"),
    )
    db_max_overflow: int = Field(
        default=10,
        ge=0,
        validation_alias=AliasChoices(
            "DATABASE_MAX_OVERFLOW", "DB_MAX_OVERFLOW", "db_max_overflow"
        ),
    )
    db_pool_timeout: int = Field(
        default=30,
        ge=1,
        validation_alias=AliasChoices("DATABASE_POOL_TIMEOUT", "DB_POOL_TIMEOUT", "db_pool_timeout"),
    )
    documents_root: Path = Path("/data/documents")
    secrets_root: Path = Path("/data/secrets")
    app_demo_mode: Literal["off", "synthetic"] = "off"
    synthetic_fixtures_root: Path = Path("/workspace/spikes/fixtures")
    demo_manifest_path: Path | None = None
    max_upload_files: int = 50
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    max_json_bytes: int = Field(default=1024 * 1024, ge=1, le=1024 * 1024)

    @field_validator("allowed_origins")
    @classmethod
    def loopback_origins(cls, value: str) -> str:
        origins = [part.strip() for part in value.split(",")]
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "Browser origins must be loopback origins without credentials or paths"
                )
            # Access also validates malformed/out-of-range ports.
            if parsed.port == 0:
                raise ValueError("Browser origin port must be positive")
        return ",".join(origins)

    @property
    def database_url(self) -> URL:
        if not self.db_url or not self.db_url.strip():
            raise ValueError("DATABASE_URL is not configured or is empty")
        return make_url(self.db_url)

    @property
    def browser_origins(self) -> frozenset[str]:
        origins = frozenset(part.strip() for part in self.allowed_origins.split(","))
        if self.app_env == "test":
            origins |= {"http://web:3000"}
        return origins


settings = Settings()


@contextmanager
def writer_lock(current: Settings) -> Iterator[None]:
    """Runtime writers share a lock; maintenance must obtain an exclusive lock."""
    for root in (current.documents_root, current.secrets_root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        root.chmod(0o700)
    descriptor = os.open(
        current.documents_root / ".writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    from app.db import writer_lock_manager
    from app.errors import AppError

    pg_locked = False
    try:
        fcntl.flock(descriptor, fcntl.LOCK_SH)
        try:
            pg_locked = writer_lock_manager.acquire_shared()
        except Exception:
            if current.app_env != "test":
                raise
        else:
            if not pg_locked:
                raise AppError("maintenance_running", 409, "Exclusive maintenance is running")
        yield
    finally:
        if pg_locked:
            writer_lock_manager.release_shared()
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
