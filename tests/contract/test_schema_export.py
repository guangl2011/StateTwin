"""REQ-CON-05: schemas are generated from the code, and CI fails when stale."""

import json
from pathlib import Path

import export_schemas
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "schemas"


@pytest.mark.req("REQ-CON-05")
def test_every_contract_model_has_a_schema_file():
    built = export_schemas.build_schemas()
    assert set(built) == {f"{name}.json" for name in export_schemas.MODEL_NAMES}
    assert len(export_schemas.MODEL_NAMES) >= 11  # I01-1 model list
    for name in export_schemas.MODEL_NAMES:
        path = SCHEMA_DIR / f"{name}.json"
        assert path.is_file(), f"missing schemas/{name}.json"
        schema = json.loads(path.read_text(encoding="utf-8"))
        assert schema.get("title") == name


@pytest.mark.req("REQ-CON-05")
def test_checked_in_schemas_match_regeneration():
    """The CI freshness check: a contract field changed without re-export fails here."""
    drift = export_schemas.check(ROOT)
    assert drift == []


def test_the_check_detects_a_stale_schema():
    built = export_schemas.build_schemas()
    stale = dict(built)
    first = next(iter(built))
    tampered = json.loads(json.dumps(built[first]))
    tampered["properties"]["__tampered__"] = {"type": "string"}
    stale[first] = tampered
    assert export_schemas._drift(stale, SCHEMA_DIR) == [first]


def test_the_check_detects_a_missing_and_an_extra_file(tmp_path):
    built = export_schemas.build_schemas()
    names = sorted(built)
    # one file missing on disk
    partial = tmp_path / "partial"
    partial.mkdir()
    for name in names[1:]:
        (partial / name).write_text(json.dumps(built[name]), encoding="utf-8")
    assert export_schemas._drift(built, partial) == [names[0]]
    # one extra file on disk
    extra = tmp_path / "extra"
    extra.mkdir()
    for name in names:
        (extra / name).write_text(json.dumps(built[name]), encoding="utf-8")
    (extra / "Ghost.json").write_text("{}", encoding="utf-8")
    assert export_schemas._drift(built, extra) == ["Ghost.json"]


def test_export_writes_the_same_bytes_the_check_compares(tmp_path):
    export_schemas.export(tmp_path)
    rebuilt = export_schemas._drift(export_schemas.build_schemas(), tmp_path)
    assert rebuilt == []
