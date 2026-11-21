#!/usr/bin/env python3
"""Generate OpenAPI and TypeScript together and check the committed artifacts."""
import os
import shutil
import subprocess
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "packages/api-types"
FILENAMES = ("openapi.json", "index.d.ts")


def generate(directory: Path, *, local: bool) -> None:
    if local:
        subprocess.run(
            [
                "uv", "run", "--project", "apps/api", "--frozen", "python",
                "scripts/export_openapi.py", "--output", str(directory / "openapi.json"),
            ],
            cwd=ROOT,
            check=True,
        )
        subprocess.run(
            [
                "node_modules/.bin/openapi-typescript",
                str(directory / "openapi.json"), "-o", str(directory / "index.d.ts"),
            ],
            cwd=ROOT / "apps/web",
            check=True,
        )
        return

    run = [
        "docker", "compose", "run", "--rm", "--no-deps",
        "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{directory}:/contracts",
    ]
    subprocess.run(
        [
            *run, "-v", f"{ROOT / 'scripts'}:/workspace/scripts:ro",
            "api", "python", "/workspace/scripts/export_openapi.py",
            "--output", "/contracts/openapi.json",
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            *run, "web", "node_modules/.bin/openapi-typescript",
            "/contracts/openapi.json", "-o", "/contracts/index.d.ts",
        ],
        cwd=ROOT,
        check=True,
    )


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update both generated artifacts")
    parser.add_argument("--local", action="store_true", help="Use installed local tools")
    args = parser.parse_args()

    with TemporaryDirectory(prefix="talentvector-contracts-") as tmp:
        directory = Path(tmp)
        generate(directory, local=args.local)
        if args.write:
            CONTRACTS.mkdir(parents=True, exist_ok=True)
            for name in FILENAMES:
                shutil.copyfile(directory / name, CONTRACTS / name)
            return
        drift = [
            str(target.relative_to(ROOT))
            for name in FILENAMES
            if not (target := CONTRACTS / name).is_file()
            or target.read_bytes() != (directory / name).read_bytes()
        ]
        if drift:
            raise SystemExit("Generated contracts changed: " + ", ".join(drift))
    print("Generated contracts match committed inputs")


if __name__ == "__main__":
    main()
