"""List product requirements and the tests that prove them."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC_FILES = ("docs/PRODUCT_DESIGN_SPEC.md", "docs/SANDBOX.md")
ROW = re.compile(r"^\|\s*(REQ-[A-Z]+-\d{2})\s*\|\s*(.+?)\s*\|\s*$", re.M)


def requirements(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in SPEC_FILES:
        for req, text in ROW.findall((root / name).read_text(encoding="utf-8")):
            if req in found:
                raise ValueError(f"{req} is defined twice")
            found[req] = text
    return found


def _marked(node: ast.AST) -> list[str]:
    ids: list[str] = []
    for dec in getattr(node, "decorator_list", []):
        if (
            isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "req"
        ):
            ids += [a.value for a in dec.args if isinstance(a, ast.Constant)]
    return ids


def tests_by_requirement(root: Path) -> dict[str, list[str]]:
    links: dict[str, list[str]] = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for req in _marked(node):
                links.setdefault(req, []).append(f"{path.relative_to(root)}::{node.name}")
    return links


def build(root: Path) -> dict:
    reqs, links = requirements(root), tests_by_requirement(root)
    return {
        "total": len(reqs),
        "covered": {r: links[r] for r in reqs if r in links},
        "missing": {r: t for r, t in reqs.items() if r not in links},
        "unknown": sorted(set(links) - set(reqs)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="also write the result to this file")
    args = parser.parse_args()
    result = build(ROOT)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Requirements with a test: {len(result['covered'])} of {result['total']}")
    for req, text in result["missing"].items():
        print(f"  missing  {req}  {text}")
    for req in result["unknown"]:
        print(f"  ERROR    {req} is used by a test but not defined in the spec")
    return 1 if result["unknown"] else 0


if __name__ == "__main__":
    sys.exit(main())
