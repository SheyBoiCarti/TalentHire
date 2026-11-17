#!/usr/bin/env python3
"""Export deterministic OpenAPI without starting services or touching the DB."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps/api"))
from app.main import create_app  # noqa: E402

output = ROOT / "packages/api-types/openapi.json"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n")
