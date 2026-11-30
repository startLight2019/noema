"""CI guardrail checker: enforces <= 300 lines per file and core/ purity."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src" / "noema"
CORE_DIR = SRC_DIR / "core"
MAX_LINES = 300
FORBIDDEN_CORE_IMPORTS = frozenset({
    "openai",
    "anthropic",
    "fastapi",
    "uvicorn",
    "starlette",
    "mcp",
    "noema.agent",
    "noema.api",
    "noema.mcp",
})


def check_line_limits() -> list[str]:
    errors: list[str] = []
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        line_count = len(py_file.read_text(encoding="utf-8").splitlines())
        if line_count > MAX_LINES:
            rel = py_file.relative_to(ROOT)
            errors.append(f"[LINE-LIMIT] {rel}: {line_count} lines > {MAX_LINES}")
    return errors


def _imported_roots(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.add(node.module.split(".")[0])
            parts = node.module.split(".")
            if len(parts) >= 2:
                names.add(".".join(parts[:2]))
    return names


def check_core_purity() -> list[str]:
    errors: list[str] = []
    for py_file in sorted(CORE_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        violations = sorted(_imported_roots(tree) & FORBIDDEN_CORE_IMPORTS)
        if violations:
            rel = py_file.relative_to(ROOT)
            errors.append(f"[CORE-PURITY] {rel}: forbidden imports {violations}")
    return errors


def main() -> int:
    errors = [*check_line_limits(), *check_core_purity()]
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    print("Guardrails passed: all source files <= 300 lines and core/ is pure.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
