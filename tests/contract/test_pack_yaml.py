"""Invalid-input cases for the pack.yaml loader and the Parameter model.

The loader is the declaration of record for REQ-PCK-04: a malformed
declaration must fail loudly, never fall back to a default. Parameter units
compose the contracts SI registry, so non-SI units are rejected there too
(REQ-CON-03 policy, REQ-PCK-02).
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from statetwin.twinpacks import PackYamlError, Parameter, load_pack_yaml

VALID = """\
name: heated-mass
version: 0.1.0
device_type: heated_mass
evidence_level: E1
domain:
  heating_power:
    min: 0.0
    max: 2000.0
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "pack.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(PackYamlError, match="not found"):
        load_pack_yaml(tmp_path / "pack.yaml")


def test_unknown_top_level_key_raises(tmp_path: Path) -> None:
    path = write(tmp_path, VALID + "domian:\n  heating_power: {min: 0, max: 1}\n")
    with pytest.raises(PackYamlError, match="unknown keys"):
        load_pack_yaml(path)


def test_missing_domain_raises(tmp_path: Path) -> None:
    header = "name: heated-mass\nversion: 0.1.0\ndevice_type: heated_mass\nevidence_level: E1\n"
    path = write(tmp_path, header)
    with pytest.raises(PackYamlError):
        load_pack_yaml(path)


def test_empty_domain_raises(tmp_path: Path) -> None:
    path = write(tmp_path, VALID + "  extra_range: {}\n")
    with pytest.raises(PackYamlError):
        load_pack_yaml(path)


def test_domain_with_no_ranges_raises(tmp_path: Path) -> None:
    header = "name: heated-mass\nversion: 0.1.0\ndevice_type: heated_mass\nevidence_level: E1\n"
    path = write(tmp_path, header + "domain: {}\n")
    with pytest.raises(PackYamlError, match="at least one input range"):
        load_pack_yaml(path)


def test_inverted_range_raises(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        VALID.replace("min: 0.0\n    max: 2000.0", "min: 3000.0\n    max: 2000.0"),
    )
    with pytest.raises(PackYamlError, match="must not exceed"):
        load_pack_yaml(path)


def test_unknown_evidence_level_raises(tmp_path: Path) -> None:
    path = write(tmp_path, VALID.replace("evidence_level: E1", "evidence_level: E9"))
    with pytest.raises(PackYamlError):
        load_pack_yaml(path)


def test_non_mapping_top_level_raises(tmp_path: Path) -> None:
    path = write(tmp_path, "- just\n- a\n- list\n")
    with pytest.raises(PackYamlError, match="mapping"):
        load_pack_yaml(path)


def test_parameter_rejects_non_si_unit() -> None:
    with pytest.raises(ValidationError, match="REQ-CON-03"):
        Parameter(value=1.0, unit="kWh", uncertainty=0.0, source="assumption: test")


def test_parameter_rejects_blank_source() -> None:
    with pytest.raises(ValidationError):
        Parameter(value=1.0, unit="J/K", uncertainty=0.0, source="")
