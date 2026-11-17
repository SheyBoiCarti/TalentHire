#!/usr/bin/env python3
"""Regenerate contracts and detect byte drift, including untracked/missing files."""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "packages/api-types" / name for name in ("openapi.json", "index.d.ts")]
before = {path: path.read_bytes() if path.exists() else None for path in FILES}
subprocess.run(["make", "contracts"], cwd=ROOT, check=True)
drift = [str(path.relative_to(ROOT)) for path in FILES if before[path] != path.read_bytes()]
if drift:
    raise SystemExit("Generated contracts changed: " + ", ".join(drift))
print("Generated contracts match committed inputs")
