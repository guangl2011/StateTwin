"""The one-command evaluation report (I04-9, REQ-EVL-01).

One command runs a pack on a scenario set and writes a JSON and a Markdown
report. This test runs the real command end to end on the heated-mass
example pack against the sandbox's heated-mass plant — the only pair that
needs no optional extras — and checks the written artefacts.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

from statetwin.evaluation.report import main

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIR = REPO_ROOT / "tests" / "contract"

SCENARIO_YAML = """\
id: heater-rest
duration_s: 60
step_s: 1.0
system:
  id: heater-only
  plants:
    heater:
      plant: heated_mass
      params:
        initial_temperature_k: 350.0
"""


@pytest.fixture(name="heated_mass_pack")
def fixture_heated_mass_pack():
    """Make the example pack importable as a plain module for --pack."""
    sys.path.insert(0, str(CONTRACT_DIR))
    try:
        yield importlib.import_module("heated_mass_pack")
    finally:
        sys.path.remove(str(CONTRACT_DIR))
        sys.modules.pop("heated_mass_pack", None)


@pytest.fixture(name="scenario_dir")
def fixture_scenario_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "scenarios"
    directory.mkdir()
    (directory / "heater-rest.yaml").write_text(SCENARIO_YAML, encoding="utf-8")
    return directory


def _argv(scenario_dir: Path, out_dir: Path) -> list[str]:
    return [
        "--pack",
        "heated_mass_pack:HeatedMassPack",
        "--scenarios",
        str(scenario_dir),
        "--seed",
        "42",
        "--process-std",
        "surface_temperature=0.05",
        "--measurement-std",
        "surface_temperature=0.1",
        "--units",
        "surface_temperature=K",
        "--truth-map",
        "surface_temperature=heater.core_temperature",
        "--metrics",
        str(REPO_ROOT / "acceptance" / "metrics.yaml"),
        "--out",
        str(out_dir),
    ]


@pytest.mark.req("REQ-EVL-01")
def test_one_command_runs_the_pack_and_writes_both_reports(
    heated_mass_pack, scenario_dir: Path, tmp_path: Path
):  # noqa: ARG001 - fixture makes the pack importable
    out_dir = tmp_path / "report"
    exit_code = main(_argv(scenario_dir, out_dir))
    assert exit_code == 0
    assert (out_dir / "evaluation_report.json").is_file()
    assert (out_dir / "evaluation_report.md").is_file()

    report = json.loads((out_dir / "evaluation_report.json").read_text(encoding="utf-8"))
    assert report["n_runs"] == 1
    assert report["provenance"]["seeds"] == [42]
    assert report["provenance"]["scenario_set"] == ["heater-rest.yaml"]
    assert report["provenance"]["pack"]["name"] == "heated-mass"
    assert report["provenance"]["data_type"] == "sandbox"

    # The estimator runs: a surface-temperature score exists and tracks the
    # plant far better than the pack's 2 K-scale limits (the model matches
    # the plant here, so the error stays small).
    variable = report["aggregate"]["variables"]["surface_temperature"]
    assert variable["rmse"]["median"] < 0.5
    assert report["aggregate"]["n_runs"] == 1


@pytest.mark.req("REQ-EVL-01")
def test_the_command_reports_each_scenario_separately(
    heated_mass_pack, scenario_dir: Path, tmp_path: Path
):  # noqa: ARG001 - fixture makes the pack importable
    second = scenario_dir / "heater-second.yaml"
    second.write_text(SCENARIO_YAML, encoding="utf-8")
    out_dir = tmp_path / "report"
    exit_code = main(_argv(scenario_dir, out_dir))
    assert exit_code == 0
    report = json.loads((out_dir / "evaluation_report.json").read_text(encoding="utf-8"))
    assert report["n_runs"] == 2
    assert report["provenance"]["scenario_set"] == ["heater-rest.yaml", "heater-second.yaml"]


@pytest.mark.req("REQ-EVL-01")
def test_unknown_pack_fails_loudly(scenario_dir: Path, tmp_path: Path):
    argv = _argv(scenario_dir, tmp_path / "report")
    argv[argv.index("heated_mass_pack:HeatedMassPack")] = "no_such_module:Pack"
    with pytest.raises(SystemExit):
        main(argv)
