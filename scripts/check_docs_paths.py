"""Enforce the repository's screenshot-only docs directory."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from collections.abc import Iterator

SCREENSHOT_PATH = re.compile(rb"docs/screenshots/[^/]+\.png")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def docs_entries(output: bytes, *, staged: bool) -> Iterator[tuple[bytes, bytes, bytes]]:
    for entry in output.split(b"\0"):
        if not entry:
            continue
        attributes, path = entry.split(b"\t", 1)
        mode, second, third = attributes.split()
        yield path, mode, second if staged else third


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", action="store_true", help="Also check every commit touching docs")
    args = parser.parse_args()

    entries = set(docs_entries(git("ls-files", "--stage", "-z", "--", "docs"), staged=True))
    if args.history:
        commits = git("rev-list", "--full-history", "HEAD", "--", "docs").decode().splitlines()
        for commit in commits:
            tree = git("ls-tree", "-r", "-z", commit, "--", "docs")
            entries.update(docs_entries(tree, staged=False))

    violations = set()
    for path, mode, oid in entries:
        name = os.fsdecode(path)
        if not SCREENSHOT_PATH.fullmatch(path) or mode not in {b"100644", b"100755"}:
            violations.add(f"{name!r} must be a regular PNG file directly in docs/screenshots/")
        elif not git("cat-file", "blob", oid.decode()).startswith(PNG_SIGNATURE):
            violations.add(f"{name!r} is missing the PNG file signature")

    for violation in sorted(violations):
        print(f"Docs path check: {violation}")
    return int(bool(violations))


if __name__ == "__main__":
    raise SystemExit(main())
