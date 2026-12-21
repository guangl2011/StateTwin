"""The holdout CLI (I04-11): gate scoring from a secret seed.

The command turns HOLDOUT_SEED into scenario runs, scores each pack against
acceptance/metrics.yaml and writes a summary that carries no seed and no
single-case results (SANDBOX.md section 7). These tests run the real command
on the heated-mass example pack — no optional extras needed — and pin the
two properties the gate review depends on: the status comes only from the
metrics file, and the output leaks nothing it must not.
"""

from __future__ import annotations

import importlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.holdout import (
    SEED_ENV,
    ComposedVariable,
    HoldoutError,
    HoldoutScenario,
    HoldoutWiring,
    InputSeries,
    holdout_status,
    main,
    sample_bess_scenarios,
)
from statetwin.evaluation.report import MetricResult

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIR = REPO_ROOT / "tests" / "contract"


@pytest.fixture(name="heated_mass_pack")
def fixture_heated_mass_pack():
    """Make the example pack importable as a plain module."""
    sys.path.insert(0, str(CONTRACT_DIR))
    try:
        yield importlib.import_module("heated_mass_pack")
    finally:
        sys.path.remove(str(CONTRACT_DIR))
        sys.modules.pop("heated_mass_pack", None)


def _sample_heater_scenarios(seed: int, runs: int) -> list[HoldoutScenario]:
    """Sample initial temperatures; the simplest stand-in holdout set."""
    children = np.random.SeedSequence(entropy=seed).spawn(runs)
    scenarios = []
    for index, child in enumerate(children):
        rng = np.random.default_rng(child)
        scenarios.append(
            HoldoutScenario(
                index=index,
                run_seed=int(child.generate_state(1, np.uint32)[0]),
                plant_params={"initial_temperature_k": float(rng.uniform(340.0, 360.0))},
                inputs={
                    "heating_power": InputSeries(constant=0.0),
                    "ambient_temperature": InputSeries(constant=293.15),
                },
                duration_s=30.0,
                step_s=1.0,
            )
        )
    return scenarios


def _heater_wiring(heated_mass_pack) -> HoldoutWiring:
    from statetwin.evaluation.harness import FilterSettings

    return HoldoutWiring(
        name="heated-mass",
        pack_factory=heated_mass_pack.HeatedMassPack,
        plant_name="heated_mass",
        sample_scenarios=_sample_heater_scenarios,
        filter_settings=FilterSettings(
            process_std={"surface_temperature": 0.05},
            measurement_std={"surface_temperature": 0.1},
        ),
        state_names=("surface_temperature",),
        priors={},
        sensor_channels=(0,),
        scored_variables=("surface_temperature",),
        state_for_variable={"surface_temperature": "surface_temperature"},
        truth_for_variable={"surface_temperature": "core_temperature"},
        variable_units={"surface_temperature": "K"},
        metric_aliases={},
        # The heater's filter state is already in the published unit.
        estimate_scale={"surface_temperature": 1.0},
    )


@pytest.fixture(name="metrics_ok")
def fixture_metrics_ok(tmp_path: Path) -> Path:
    """A metrics file whose only bound the run comfortably meets."""
    path = tmp_path / "metrics.yaml"
    path.write_text(
        "version: 1\npacks:\n  heated-mass:\n    surface_temperature_rmse_k: {max: 1000.0}\n",
        encoding="utf-8",
    )
    return path


def _run_holdout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    metrics: Path,
    heated_mass_pack,
    *,
    packs: str = "heated-mass",
    runs: int = 3,
    seed: str = "42",
    out_name: str = "holdout.json",
) -> tuple[int, dict]:
    """Run the real command and read back what it wrote."""
    monkeypatch.setenv(SEED_ENV, seed)
    out = tmp_path / out_name
    code = main(
        [
            "--packs",
            packs,
            "--runs",
            str(runs),
            "--metrics",
            str(metrics),
            "--out",
            str(out),
        ],
        wirings={"heated-mass": _heater_wiring(heated_mass_pack)},
    )
    return code, json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.req("REQ-ENG-02")
def test_scores_the_coverage_requirement(monkeypatch, heated_mass_pack, tmp_path: Path):
    """REQ-ENG-02 is scored through the command: the coverage metric carries
    the metrics file's 85-95% band and a measured verdict."""
    code, report = _run_holdout(
        monkeypatch, tmp_path, REPO_ROOT / "acceptance" / "metrics.yaml", heated_mass_pack
    )
    assert code in (0, 1)
    coverage = [
        metric
        for metric in report["packs"]["heated-mass"]["metrics"]
        if metric["name"] == "interval_90_coverage"
    ]
    assert len(coverage) == 1
    assert coverage[0]["target_min"] == 0.85
    assert coverage[0]["target_max"] == 0.95
    assert coverage[0]["status"] in ("pass", "fail")


def test_output_has_no_seed_and_no_single_cases(
    monkeypatch, metrics_ok, heated_mass_pack, tmp_path: Path
):
    """SANDBOX.md section 7: totals by pack only — never the seed, never one run."""
    _code, report = _run_holdout(monkeypatch, tmp_path, metrics_ok, heated_mass_pack)
    # The packs payload must not leak the seed or any case; the metrics_file
    # path is the caller's environment, not the tool's output data.
    assert "seed" not in json.dumps(report["packs"]).lower()
    assert set(report) == {
        "schema_version",
        "status",
        "metrics_file",
        "metrics_status",
        "packs",
    }
    pack = report["packs"]["heated-mass"]
    assert set(pack) == {"pack", "code_version", "n_runs", "status", "metrics", "aggregate"}
    assert pack["n_runs"] == 3


def test_missing_seed_env_fails_loudly(monkeypatch, metrics_ok, heated_mass_pack, tmp_path: Path):
    monkeypatch.delenv(SEED_ENV, raising=False)
    out = tmp_path / "holdout.json"
    with pytest.raises(HoldoutError, match="HOLDOUT_SEED"):
        main(
            [
                "--packs",
                "heated-mass",
                "--runs",
                "1",
                "--metrics",
                str(metrics_ok),
                "--out",
                str(out),
            ],
            wirings={"heated-mass": _heater_wiring(heated_mass_pack)},
        )
    assert not out.exists()


def test_status_comes_only_from_the_metrics_file(
    monkeypatch, metrics_ok, heated_mass_pack, tmp_path: Path
):
    """The same run passes with a loose bound and fails with a tight one."""
    tight = tmp_path / "tight.yaml"
    # An impossible bound (rmse is never negative) must flip the status to fail.
    tight.write_text(
        "version: 1\npacks:\n  heated-mass:\n    surface_temperature_rmse_k: {max: -1.0}\n",
        encoding="utf-8",
    )
    loose_code, loose = _run_holdout(monkeypatch, tmp_path, metrics_ok, heated_mass_pack)
    assert loose_code == 0
    assert loose["status"] == "pass"
    assert loose["packs"]["heated-mass"]["status"] == "pass"

    tight_code, tight_report = _run_holdout(
        monkeypatch, tmp_path, tight, heated_mass_pack, out_name="tight.json"
    )
    assert tight_code == 1
    assert tight_report["status"] == "fail"
    assert tight_report["packs"]["heated-mass"]["status"] == "fail"


def test_runs_below_the_yaml_minimum_fail(monkeypatch, heated_mass_pack, tmp_path: Path):
    """holdout_runs_per_pack is a yaml target like any other."""
    gate_size = tmp_path / "gate.yaml"
    gate_size.write_text(
        "version: 1\ncommon:\n  holdout_runs_per_pack: {min: 10}\n",
        encoding="utf-8",
    )
    code, report = _run_holdout(monkeypatch, tmp_path, gate_size, heated_mass_pack, runs=3)
    assert code == 1
    assert report["status"] == "fail"
    runs_metric = [
        metric
        for metric in report["packs"]["heated-mass"]["metrics"]
        if metric["name"] == "holdout_runs_per_pack"
    ]
    assert len(runs_metric) == 1
    assert runs_metric[0]["scope"] == "common"
    assert runs_metric[0]["median"] == 3.0
    assert runs_metric[0]["target_min"] == 10.0
    assert runs_metric[0]["status"] == "fail"


def test_same_seed_gives_the_same_output(monkeypatch, metrics_ok, heated_mass_pack, tmp_path: Path):
    first_code, first = _run_holdout(monkeypatch, tmp_path, metrics_ok, heated_mass_pack, seed="7")
    second_code, second = _run_holdout(
        monkeypatch, tmp_path, metrics_ok, heated_mass_pack, seed="7", out_name="second.json"
    )
    assert first_code == second_code
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_unknown_pack_name_fails_loudly(monkeypatch, metrics_ok, heated_mass_pack, tmp_path: Path):
    monkeypatch.setenv(SEED_ENV, "42")
    with pytest.raises(SystemExit):
        main(
            [
                "--packs",
                "no-such-pack",
                "--runs",
                "1",
                "--metrics",
                str(metrics_ok),
                "--out",
                str(tmp_path / "holdout.json"),
            ],
            wirings={"heated-mass": _heater_wiring(heated_mass_pack)},
        )


def test_all_runs_only_packs_with_targets_and_code(monkeypatch, heated_mass_pack, tmp_path: Path):
    """'all' means: a yaml target AND a wiring. Targets without code are skipped."""
    both = tmp_path / "both.yaml"
    both.write_text(
        "version: 1\n"
        "packs:\n"
        "  heated-mass:\n"
        "    surface_temperature_rmse_k: {max: 1000.0}\n"
        "  turbine:\n"
        "    surge_margin_rmse: {max: 0.03}\n",
        encoding="utf-8",
    )
    code, report = _run_holdout(monkeypatch, tmp_path, both, heated_mass_pack, packs="all", runs=2)
    assert code == 0
    assert set(report["packs"]) == {"heated-mass"}
    assert report["skipped"] == {"turbine": "acceptance targets but no pack wiring"}


@pytest.mark.req("REQ-ENG-02")
def test_bess_sampler_is_deterministic_and_within_published_ranges():
    """The seed expands to runs deterministically; the sampled cases stay
    inside the ranges the holdout publishes (its own module constants)."""
    first = sample_bess_scenarios(11, 5)
    again = sample_bess_scenarios(11, 5)
    other = sample_bess_scenarios(12, 5)
    assert first == again
    assert [scenario.plant_params for scenario in first] != [
        scenario.plant_params for scenario in other
    ]
    # Spawned streams are prefix-stable: run 0 does not move when the gate
    # asks for more runs.
    assert first[0] == sample_bess_scenarios(11, 100)[0]
    for scenario in first:
        assert 0.3 <= scenario.plant_params["initial_soc"] <= 0.7
        ambient = scenario.inputs["ambient_temperature"]
        assert ambient.constant is not None and 293.15 <= ambient.constant <= 323.15
        segments = scenario.inputs["current"].segments
        assert segments and all(-0.4 <= value <= 0.4 for _, _, value in segments)
        assert scenario.run_seed >= 0
        assert scenario.duration_s == 3600.0 and scenario.step_s == 1.0


def test_metric_status_never_fails_on_unmeasured():
    """A target with no computed value is reported, not failed (REQ-EVL-03)."""
    unmeasured = MetricResult(
        name="extra_limit_violations_vs_fixed", scope="common", median=None, worst_tail=None
    )
    passing = MetricResult(
        name="interval_90_coverage",
        scope="common",
        median=0.9,
        worst_tail=0.88,
        target_min=0.85,
        target_max=0.95,
        status="pass",
    )
    assert holdout_status([unmeasured]) == "pass"
    assert holdout_status([unmeasured, passing]) == "pass"
    failing = MetricResult(
        name="interval_90_coverage",
        scope="common",
        median=0.5,
        worst_tail=0.4,
        target_min=0.85,
        target_max=0.95,
        status="fail",
        reason="below the minimum",
    )
    assert holdout_status([unmeasured, failing]) == "fail"


class TestComposedVariableOffsetStd:
    """A composed variable's measured offset joins the scored std in quadrature.

    The junction composition's offset is the measured case temperature: a
    sensor with a declared band. Dropping that band from the scored std
    published an interval that did not cover case-sensor error — the
    model card's own stated limitation. The offset std propagates through
    the composition's sensitivity (its weight is 1.0), so it joins the
    posterior quadratic form in quadrature, never linearly.
    """

    def test_offset_std_joins_in_quadrature(self):
        composed = ComposedVariable(
            states=(("a", 1.0), ("b", 2.0)),
            input_offset="case_temperature",
            input_offset_std="case_temperature",
        )
        names = ["a", "b"]
        covariance = np.diag([3.0**2, 0.0])
        posterior = composed.std_from_covariance(names, covariance)
        scored = composed.scored_std(names, covariance, offset_std=0.5)
        # quadrature: sqrt(3^2 + 0.5^2), never 3 + 0.5
        assert scored == pytest.approx(math.sqrt(3.0**2 + 0.5**2))
        assert scored > posterior

    def test_no_offset_std_leaves_the_posterior_alone(self):
        composed = ComposedVariable(states=(("a", 1.0),))
        names = ["a"]
        covariance = np.diag([3.0**2])
        assert composed.scored_std(names, covariance, offset_std=None) == pytest.approx(3.0)

    def test_zero_offset_std_is_the_posterior(self):
        composed = ComposedVariable(states=(("a", 1.0),), input_offset="x", input_offset_std="x")
        covariance = np.diag([3.0**2])
        assert composed.scored_std(["a"], covariance, offset_std=0.0) == pytest.approx(3.0)

    def test_negative_offset_std_is_rejected(self):
        composed = ComposedVariable(states=(("a", 1.0),), input_offset_std="x")
        with pytest.raises(HoldoutError, match="offset std"):
            composed.scored_std(["a"], np.diag([1.0]), offset_std=-0.5)
