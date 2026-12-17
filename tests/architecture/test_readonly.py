"""Enforce the read-only rule towards equipment (REQ-ARC-04).

Scans the modules that sit on the data path from the outside world
(`sources`, `adapters`, `service`) and fails when a function or method
looks like it writes to, sets or commands equipment.

The check is AST-based rather than runtime attribute inspection, for the
same reasons as `test_boundaries.py`: it needs no imports (so empty
future packages such as `adapters` and `service` are scanned with no side
effects), it sees every definition without instantiating anything, and
synthetic violating code can be checked in `tmp_path` to prove the test
would really fail.

AST parsing alone cannot tell what a method *does*, so the detector
matches names against a deny-list of write verbs. That is deliberately a
blunt instrument: a plain-named method with a hidden side effect would
not be caught by any static name scan, which is what the human and
Claude reviews are for. The deny-list errs towards false positives; if a
legitimate name ever trips it, the name is the thing to discuss, not the
check to weaken (AGENTS.md hard rule 3).
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "statetwin"
# The packages that face equipment or speak for it. Everything else
# (contracts, engine, sandbox, ...) is out of scope for REQ-ARC-04.
READONLY_PACKAGES = ("sources", "adapters", "service")

# Name segments and substrings that mean "this writes to equipment".
WRITE_SEGMENTS = {
    "actuate",
    "adjust",
    "cmd",
    "command",
    "control",
    "override",
    "send",
    "set",
    "write",
}
# Compound names the segment split would miss ("set_setpoint" is caught
# by "set", but "apply_setpoint" and "push_setpoint" are not).
WRITE_SUBSTRINGS = ("setpoint",)


def _is_write_name(name: str) -> bool:
    lowered = name.lower()
    segments = {part for part in lowered.split("_") if part}
    if segments & WRITE_SEGMENTS:
        return True
    return any(marker in lowered for marker in WRITE_SUBSTRINGS)


def _functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    nodes = ast.walk(tree)
    return [node for node in nodes if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]


def write_violations(package_dir: Path) -> list[str]:
    """Return every function in `package_dir` with a write-style name."""
    found: list[str] = []
    for path in sorted(package_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in _functions(tree):
            if _is_write_name(node.name):
                found.append(f"{path.relative_to(package_dir)}: {node.name}")
    return sorted(found)


def package_dir(package: str) -> Path:
    return SRC / package


@pytest.mark.req("REQ-ARC-04")
def test_no_write_methods_towards_equipment():
    for package in READONLY_PACKAGES:
        assert write_violations(package_dir(package)) == [], (
            f"{package} must be read-only towards equipment (REQ-ARC-04)"
        )


@pytest.mark.parametrize("package", READONLY_PACKAGES)
def test_every_scoped_package_is_scanned(package):
    # A silently empty scan would make the check above vacuous.
    assert package_dir(package).is_dir()


@pytest.mark.parametrize(
    "name",
    [
        "set_setpoint",
        "setpoint",
        "apply_setpoint",
        "write_measurement",
        "send_command",
        "actuate_valve",
        "adjust_output",
        "control_mode",
        "override_limit",
        "push_setpoint",
    ],
)
def test_the_check_catches_write_names(name):
    assert _is_write_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "frames",
        "_parse",
        "read_frame",
        "latest_estimate",
        "parse_payload",
        "connect",
    ],
)
def test_the_check_accepts_read_names(name):
    assert not _is_write_name(name)


def test_the_check_fails_on_a_violating_file(tmp_path):
    (tmp_path / "bess.py").write_text(
        "class Source:\n    def set_setpoint(self, value): ...\n",
        encoding="utf-8",
    )
    assert write_violations(tmp_path) == ["bess.py: set_setpoint"]


def test_the_check_passes_on_a_clean_file(tmp_path):
    (tmp_path / "clean.py").write_text(
        "class Source:\n    def frames(self): ...\n",
        encoding="utf-8",
    )
    assert write_violations(tmp_path) == []
