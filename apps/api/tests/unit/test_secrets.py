"""T005 secret store: private round trip, atomic replacement, safe errors."""

import os
import threading
from pathlib import Path

import pytest

from app.errors import AppError
from app.modules.settings.secrets import (
    CORRUPT,
    MISSING,
    UNSAFE,
    SecretStore,
    corrupt_error,
    missing_error,
    unsafe_error,
)


def test_secret_write_is_private_and_round_trips(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    ref = store.put("synthetic-secret")
    assert ref != "synthetic-secret"
    assert store.get(ref) == "synthetic-secret"
    assert os.stat(tmp_path / "secrets.json").st_mode & 0o777 == 0o600
    store.remove(ref)
    assert ref not in store.unreferenced(set())


def test_concurrent_writers_preserve_both_refs(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    refs: list[str] = []
    lock = threading.Lock()

    def write(tag: int) -> None:
        ref = store.put(f"secret-{tag}")
        with lock:
            refs.append((ref, f"secret-{tag}"))

    threads = [threading.Thread(target=write, args=(tag,)) for tag in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len({ref for ref, _ in refs}) == 8
    for ref, key in refs:
        assert store.get(ref) == key
    assert store.unreferenced({ref for ref, _ in refs}) == set()


def test_unknown_or_malformed_ref_is_safe_missing(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    with pytest.raises(AppError) as raised:
        store.get("../../etc/passwd")
    assert raised.value.code == "secret_ref_missing"
    with pytest.raises(AppError) as raised:
        store.get("00000000-0000-0000-0000-000000000000")
    assert raised.value.code == "secret_ref_missing"


def test_symlink_and_bad_mode_are_rejected(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    store.put("synthetic-secret")
    (tmp_path / "link.json").symlink_to(tmp_path / "secrets.json")

    rogue = SecretStore(tmp_path / "rogue.json")
    rogue.put("synthetic-secret")
    os.chmod(tmp_path / "rogue.json", 0o644)

    for path in (tmp_path / "link.json", tmp_path / "rogue.json"):
        reader = SecretStore(path)
        with pytest.raises(AppError) as raised:
            reader.get("00000000-0000-0000-0000-000000000000")
        assert raised.value.code == "secret_store_unsafe"


def test_malformed_json_is_a_safe_error_never_reset(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = SecretStore(path)
    ref = store.put("synthetic-secret")
    path.write_text("{not json")
    with pytest.raises(AppError) as raised:
        store.get(ref)
    assert raised.value.code == "secret_store_corrupt"
    assert path.read_text() == "{not json"


def test_unreferenced_reports_stale_refs(tmp_path: Path) -> None:
    store = SecretStore(tmp_path / "secrets.json")
    keep = store.put("synthetic-secret")
    stale = store.put("synthetic-stale")
    assert store.unreferenced({keep}) == {stale}


def test_parent_directory_must_be_private_and_owned(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o755)
    with pytest.raises(AppError) as raised:
        SecretStore(shared / "secrets.json")
    assert raised.value.code == "secret_store_unsafe"

    linked = tmp_path / "linked"
    linked.symlink_to(shared, target_is_directory=True)
    with pytest.raises(AppError) as raised:
        SecretStore(linked / "secrets.json")
    assert raised.value.code == "secret_store_unsafe"


def test_lock_file_must_be_private_regular_and_owned(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = SecretStore(path)
    ref = store.put("synthetic-secret")

    lock = path.with_suffix(".lock")
    os.chmod(lock, 0o644)
    with pytest.raises(AppError) as raised:
        store.get(ref)
    assert raised.value.code == "secret_store_unsafe"

    lock.unlink()
    lock.symlink_to(path)
    with pytest.raises(AppError) as raised:
        store.put("synthetic-other")
    assert raised.value.code == "secret_store_unsafe"


def test_parent_directory_runtime_permission_tampering_is_rejected(tmp_path: Path) -> None:
    secret_dir = tmp_path / "private_dir"
    store = SecretStore(secret_dir / "secrets.json")
    ref = store.put("synthetic-secret")
    assert store.get(ref) == "synthetic-secret"

    os.chmod(secret_dir, 0o755)
    with pytest.raises(AppError) as raised:
        store.get(ref)
    assert raised.value.code == "secret_store_unsafe"

    with pytest.raises(AppError) as raised:
        store.put("another-secret")
    assert raised.value.code == "secret_store_unsafe"

    os.chmod(secret_dir, 0o700)
    assert store.get(ref) == "synthetic-secret"


def test_exception_instances_are_fresh_and_not_singletons(tmp_path: Path) -> None:
    # 1. Factory functions produce distinct objects
    m1, m2 = missing_error(), missing_error()
    u1, u2 = unsafe_error(), unsafe_error()
    c1, c2 = corrupt_error(), corrupt_error()
    assert m1 is not m2
    assert u1 is not u2
    assert c1 is not c2

    # Backward compatibility module-level constants exist
    assert MISSING.code == "secret_ref_missing"
    assert UNSAFE.code == "secret_store_unsafe"
    assert CORRUPT.code == "secret_store_corrupt"

    # 2. Sequential raises produce distinct instances with isolated tracebacks
    store = SecretStore(tmp_path / "secrets.json")
    errors: list[AppError] = []
    for _ in range(5):
        try:
            store.get("00000000-0000-0000-0000-000000000000")
        except AppError as exc:
            errors.append(exc)

    assert len({id(e) for e in errors}) == 5
    for err in errors:
        assert err.code == "secret_ref_missing"


def test_toctou_fd_validation_and_cleanup(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = SecretStore(path)
    ref = store.put("synthetic-secret")

    # Change permissions after store was created
    os.chmod(path, 0o644)

    # Calling get() triggers _read() which opens with O_NOFOLLOW and validates fstat(fd)
    with pytest.raises(AppError) as raised:
        store.get(ref)
    assert raised.value.code == "secret_store_unsafe"

    # Verify no file descriptor leak occurs across repeated failed validations
    initial_fd_count = len(list(Path("/proc/self/fd").iterdir()))
    for _ in range(20):
        with pytest.raises(AppError):
            store.get(ref)
    final_fd_count = len(list(Path("/proc/self/fd").iterdir()))
    # The fd count must not grow by 20 descriptors
    assert final_fd_count <= initial_fd_count + 2


def test_toctou_symlink_swap_caught_by_nofollow(tmp_path: Path) -> None:
    path = tmp_path / "secrets.json"
    store = SecretStore(path)
    ref = store.put("synthetic-secret")

    # Replace file with a symlink to simulate TOCTOU symlink attack
    target = tmp_path / "target.json"
    target.write_text("{}")
    os.chmod(target, 0o600)
    path.unlink()
    path.symlink_to(target)

    with pytest.raises(AppError) as raised:
        store.get(ref)
    assert raised.value.code == "secret_store_unsafe"


