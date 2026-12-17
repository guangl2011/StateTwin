"""Export contract models as JSON Schema files (REQ-CON-05).

`python scripts/factory/export_schemas.py` writes one JSON Schema per contract
model to `schemas/`. CI regenerates and fails when the checked-in files differ,
so a contract field changed without re-exporting cannot be merged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic.json_schema import models_json_schema

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Event,
    Forecast,
    Interval,
    Limit,
    Margin,
    Measurement,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    StateDistribution,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "schemas"

# Every exported contract model, in file order. Enums (Validity, EvidenceLevel,
# ...) are inlined into the models that use them, so they get no file of their
# own.
MODELS: tuple[type, ...] = (
    Asset,
    DataWindow,
    Estimate,
    Event,
    Forecast,
    Interval,
    Limit,
    Margin,
    Measurement,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    StateDistribution,
)
MODEL_NAMES: tuple[str, ...] = tuple(model.__name__ for model in MODELS)


def build_schemas() -> dict[str, dict]:
    """Build one self-contained JSON Schema dict per model, keyed by file name.

    Each file carries its own `definitions` section (nested models and enums
    it references), so every file validates on its own.
    """
    _, refs = models_json_schema(
        [(model, "validation") for model in MODELS],
        ref_template="#/definitions/{model}",
    )
    schemas: dict[str, dict] = {}
    for name in MODEL_NAMES:
        # Copy: refs is shared output; each file must own its definitions.
        schema = dict(refs["$defs"][name])
        referenced = _referenced_definitions(schema, refs["$defs"])
        if referenced:
            schema["definitions"] = {key: refs["$defs"][key] for key in sorted(referenced)}
        schemas[f"{name}.json"] = schema
    return schemas


def _referenced_definitions(schema: object, defs: dict[str, dict]) -> set[str]:
    """Collect the definition names a schema references, transitively."""
    found: set[str] = set()
    stack = [schema]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/definitions/"):
                key = ref.split("/", 2)[2]
                if key not in found and key in defs:
                    found.add(key)
                    stack.append(defs[key])
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _drift(built: dict[str, dict], schema_dir: Path) -> list[str]:
    """Return the file names that are missing, extra, or differ from `built`."""
    on_disk = {p.name for p in schema_dir.glob("*.json")} if schema_dir.is_dir() else set()
    stale = [
        name
        for name in sorted(set(built) | on_disk)
        if name not in on_disk
        or name not in built
        or json.loads((schema_dir / name).read_text(encoding="utf-8")) != built[name]
    ]
    return stale


def export(schema_dir: Path = SCHEMA_DIR) -> list[str]:
    """Write the schemas and return the names of files that changed."""
    schema_dir.mkdir(parents=True, exist_ok=True)
    built = build_schemas()
    changed = []
    for name, schema in sorted(built.items()):
        path = schema_dir / name
        text = json.dumps(schema, indent=2, sort_keys=True) + "\n"
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8")
            changed.append(name)
    for path in schema_dir.glob("*.json"):
        if path.name not in built:
            path.unlink()
    return changed


def check(root: Path = ROOT) -> list[str]:
    """Return the drifted file names under `root`/schemas, empty when fresh."""
    return _drift(build_schemas(), root / "schemas")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if schemas are outdated")
    parser.add_argument("--dir", type=Path, default=SCHEMA_DIR, help="schema output directory")
    args = parser.parse_args()
    if args.check:
        stale = _drift(build_schemas(), args.dir)
        for name in stale:
            print(f"outdated  schemas/{name}  (run: python scripts/factory/export_schemas.py)")
        return 1 if stale else 0
    changed = export(args.dir)
    for name in changed:
        print(f"wrote     {args.dir / name}")
    print(f"{len(changed)} file(s) written to {args.dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
