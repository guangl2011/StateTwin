"""Enforce the import rules in section 3.1 of the product design spec."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "statetwin"
ALLOWED = {
    "contracts": set(),
    "twinpacks": {"contracts"},
    "sandbox": {"contracts"},
    "engine": {"contracts", "twinpacks"},
    "margin": {"contracts", "twinpacks"},
    "evaluation": {"contracts", "sandbox", "engine", "margin", "twinpacks"},
    "sources": {"contracts"},
    "adapters": {"contracts", "engine", "margin", "twinpacks"},
    "service": {"contracts", "twinpacks", "engine", "margin", "sources", "adapters"},
}
SIMULATOR_ONLY = {"pybamm"}


def _imports(path: Path, package: list[str]) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join(base + ([node.module] if node.module else []))
            names |= {module} | {f"{module}.{a.name}" for a in node.names}
    return names


def violations(src: Path) -> list[str]:
    found = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src)
        if len(rel.parts) == 1:
            continue
        module = rel.parts[0]
        if module not in ALLOWED:
            found.append(f"{rel}: '{module}' is not in the module table")
            continue
        for name in _imports(path, ["statetwin", *rel.parts[:-1]]):
            parts = name.split(".")
            if parts[0] == "statetwin" and len(parts) > 1 and parts[1] in ALLOWED:
                if parts[1] != module and parts[1] not in ALLOWED[module]:
                    found.append(f"{rel}: {module} must not import {parts[1]}")
            if parts[0] in SIMULATOR_ONLY and module != "sandbox":
                found.append(f"{rel}: only sandbox may import {parts[0]}")
    return sorted(set(found))


@pytest.mark.req("REQ-ARC-01", "REQ-ARC-02")
def test_modules_import_only_what_the_spec_allows():
    assert violations(SRC) == []


@pytest.mark.parametrize(
    ("module", "code"),
    [
        ("engine", "from statetwin.sandbox import plants"),
        ("engine", "from statetwin import sandbox"),
        ("engine", "from ..sandbox import plants"),
        ("engine", "from .. import sandbox"),
        ("sandbox", "import statetwin.twinpacks.bess"),
        ("twinpacks", "import pybamm"),
        ("unlisted", "x = 1"),
    ],
)
def test_the_check_catches_violations(tmp_path, module, code):
    (tmp_path / module).mkdir()
    (tmp_path / module / "bad.py").write_text(code)
    assert violations(tmp_path)


def test_the_check_accepts_allowed_imports(tmp_path):
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "ok.py").write_text("from ..contracts import Estimate\nimport numpy")
    assert violations(tmp_path) == []
