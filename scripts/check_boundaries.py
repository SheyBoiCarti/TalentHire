#!/usr/bin/env python3
"""Walk AST imports from pure domain roots, including project import dependencies."""
import ast
import sys
import tempfile
from pathlib import Path

FORBIDDEN = ("httpx", "fastapi", "starlette", "sqlalchemy", "psycopg", "requests", "app.integrations", "app.db", "app.config", "app.jobs", "app.workers")
PURE = ("modules/evaluation/types.py", "modules/evaluation/rules.py", "modules/evaluation/duration.py", "modules/evaluation/experience.py", "modules/evaluation/scoring.py", "modules/evaluation/matching.py", "modules/vacancies/criteria.py")


def check(root: Path, seeds: list[Path]) -> list[str]:
    violations: list[str] = []
    seen: set[Path] = set()

    def visit(path: Path) -> None:
        if path in seen or not path.exists():
            return
        seen.add(path)
        relative = path.relative_to(root)
        # Python executes every package initializer before the imported leaf module.
        for depth in range(len(relative.parts)):
            visit(root.joinpath(*relative.parts[:depth]) / "__init__.py")
        package = ["app", *relative.parts[:-1]]
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = package[: len(package) - node.level + 1] if node.level else []
                module = ".".join([*prefix, *([node.module] if node.module else [])])
                names = [module, *(module + "." + alias.name for alias in node.names)]
            for name in names:
                if (any(name == prefix or name.startswith(prefix + ".") for prefix in FORBIDDEN)
                    or name.split(".")[0] not in {*sys.stdlib_module_names, "pydantic", "app"}):
                    violations.append(f"{path}:{node.lineno}: forbidden import {name}")
                if name.startswith("app."):
                    target = root.joinpath(*name.split(".")[1:])
                    visit(target.with_suffix(".py"))
                    visit(target / "__init__.py")
    for seed in seeds:
        visit(seed)
    return violations


def self_test() -> None:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "rules.py").write_text("from app import helper\n")
        (root / "helper.py").write_text("import sqlalchemy.orm\n")
        assert check(root, [root / "rules.py"]), "Transitive forbidden import was missed"
        (root / "helper.py").write_text("from pydantic import BaseModel\nimport math\n")
        assert not check(root, [root / "rules.py"]), "Pure imports rejected"
        package = root / "domain" / "nested"
        package.mkdir(parents=True)
        (package / "types.py").write_text("from pydantic import BaseModel\n")
        (root / "domain" / "__init__.py").write_text("import httpx\n")
        (root / "rules.py").write_text("from app.domain.nested.types import Result\n")
        assert any("domain/__init__.py" in failure for failure in check(root, [root / "rules.py"])), (
            "Intermediate package initializer forbidden import was missed"
        )


if __name__ == "__main__":
    self_test()
    root = Path(__file__).resolve().parents[1] / "apps/api/app"
    failures = check(root, [root / name for name in PURE])
    if failures:
        raise SystemExit("\n".join(failures))
    print("Pure domain import boundaries pass (including synthetic self-test)")
