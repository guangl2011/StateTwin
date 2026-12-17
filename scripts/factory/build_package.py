"""Combine the spec and build instructions into one file to upload to Obvious."""

from __future__ import annotations

import argparse
import posixpath
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO_URL = "https://github.com/guangl2011/StateTwin/blob/main/"
PARTS = [
    "docs/BUILD_INSTRUCTIONS.md",
    "docs/PRODUCT_DESIGN_SPEC.md",
    "docs/SANDBOX.md",
    "docs/TEST_PLAN.md",
    "acceptance/metrics.yaml",
    "docs/BACKLOG.md",
    *(f"docs/initiatives/{p.name}" for p in sorted((ROOT / "docs/initiatives").glob("I*.md"))),
    "AGENTS.md",
]
LINK = re.compile(r"\]\((?!https?://|#)([^)]+)\)")


def convert(name: str, text: str) -> str:
    """Push headings down one level and point relative links at GitHub."""
    if not name.endswith(".md"):
        return f"## {name}\n\n```yaml\n{text.strip()}\n```\n"
    folder, out, fenced = posixpath.dirname(name), [], False
    for line in text.strip().splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            if line.startswith("#"):
                line = "#" + line
            line = LINK.sub(
                lambda m: f"]({REPO_URL}{posixpath.normpath(posixpath.join(folder, m[1]))})", line
            )
        out.append(line)
    return "\n".join(out) + "\n"


def build() -> str:
    contents = "\n".join(f"{n}. `{name}`" for n, name in enumerate(PARTS, 1))
    head = (
        "# StateTwin 1.0: product spec and build instructions\n\n"
        "Repository: https://github.com/guangl2011/StateTwin (branch `main`)\n\n"
        "This file is a copy of the repository documents below. "
        "If they differ, the repository is correct.\n\n" + contents + "\n"
    )
    parts = [convert(name, (ROOT / name).read_text(encoding="utf-8")) for name in PARTS]
    return "\n---\n\n".join([head, *parts])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    out = parser.parse_args().out
    out.write_text(build(), encoding="utf-8")
    print(f"Wrote {out}")
