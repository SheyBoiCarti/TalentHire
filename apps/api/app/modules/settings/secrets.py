"""Private opaque secret references with locked, atomic same-directory replacement.

The mapping file never leaves the server: refs are random UUIDs, keys are only
resolved on demand, and every mutation replaces a complete file or keeps the old
one. Crash states are therefore old or new complete JSON, never partial content.
"""

import fcntl
import json
import os
import stat
import uuid
from collections.abc import Callable
from pathlib import Path

from app.errors import AppError

MISSING = AppError("secret_ref_missing", 404, "Secret reference is unknown")
UNSAFE = AppError("secret_store_unsafe", 500, "Secret storage is not safe to use")
CORRUPT = AppError("secret_store_corrupt", 500, "Secret storage is unreadable")


def _validated_ref(ref: str) -> str:
    try:
        canonical = str(uuid.UUID(ref))
    except (ValueError, AttributeError, TypeError):
        raise MISSING from None
    if ref != canonical:
        raise MISSING
    return canonical


class SecretStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._validate_parent()

    def _validate_parent(self) -> None:
        try:
            info = os.stat(self.path.parent, follow_symlinks=False)
        except FileNotFoundError:
            raise UNSAFE from None
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_mode & 0o077 != 0
            or info.st_uid != os.getuid()
        ):
            raise UNSAFE

    def _open_lock(self, flags: int) -> int:
        self._validate_parent()
        lock_path = self.path.with_suffix(".lock")
        try:
            info = os.stat(lock_path, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError:
            raise UNSAFE from None
        else:
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_mode & 0o777 != 0o600
                or info.st_uid != os.getuid()
            ):
                raise UNSAFE
        try:
            return os.open(lock_path, flags | os.O_NOFOLLOW, 0o600)
        except OSError:
            raise UNSAFE from None

    def _validate_existing(self) -> None:
        try:
            info = os.stat(self.path, follow_symlinks=False)
        except FileNotFoundError:
            return
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o777 != 0o600
            or info.st_uid != os.getuid()
        ):
            raise UNSAFE

    def _read(self) -> dict[str, str]:
        self._validate_existing()
        try:
            source_fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return {}
        with os.fdopen(source_fd) as source:
            raw = source.read()
        try:
            values = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            raise CORRUPT from None
        if not isinstance(values, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in values.items()
        ):
            raise CORRUPT
        return values

    def _mutate(self, update: Callable[[dict[str, str]], object]) -> object:
        lock_fd = self._open_lock(os.O_CREAT | os.O_RDWR)
        temp = self.path.with_name("." + uuid.uuid4().hex + ".tmp")
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            values = self._read()
            result = update(values)
            target_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(target_fd, "w") as target:
                json.dump(values, target, separators=(",", ":"))
                target.flush()
                os.fsync(target.fileno())
            os.replace(temp, self.path)
            directory_fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            return result
        finally:
            # Cleanup never masks a failed write and never retains secret values.
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            os.close(lock_fd)

    def put(self, key: str) -> str:
        ref = str(uuid.uuid4())

        def insert(values: dict[str, str]) -> str:
            values[ref] = key
            return ref

        self._mutate(insert)
        return ref

    def get(self, ref: str) -> str:
        validated = _validated_ref(ref)
        lock_fd = self._open_lock(os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_SH)
            values = self._read()
            key = values.get(validated)
            if key is None:
                raise MISSING
            return key
        finally:
            os.close(lock_fd)

    def remove(self, ref: str) -> None:
        validated = _validated_ref(ref)

        def drop(values: dict[str, str]) -> None:
            values.pop(validated, None)

        self._mutate(drop)

    def unreferenced(self, active_refs: set[str]) -> set[str]:
        lock_fd = self._open_lock(os.O_CREAT | os.O_RDWR)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_SH)
            values = self._read()
            return set(values) - set(active_refs)
        finally:
            os.close(lock_fd)
