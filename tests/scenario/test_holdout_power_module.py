"""The holdout command on the real power-module pack and plant (I07-8).

The power-module wiring joins the I07-4 power-module pack to the I07-3
power-module plant the way the engine wiring joins the genset pair: sampled
load trajectories, the pack's own filter tuning, and scoring judged only by
acceptance/metrics.yaml. The wiring states every choice the pack cannot
make itself — the sampled duty, frequency and heatsink bands, the case
sensor's noise, the wide priors for the branch rises — as wiring, and the
junction temperature is scored as a composed variable (case + the sum of
the four branch rises), the same assembly the pack's own outputs() proves.

What these tests pin is the machinery — the wiring matches the pack's
documented state layout, the sampler is deterministic and inside its
published ranges, and the command runs end to end — not a passing score.
Whether the pack meets the D-05 gates is a gate finding, reported honestly
either way. The D-05 rows that measure the pack against the datasheet (Zth
curve, steady-state RthJC, rainflow example, cycle-count mismatch) are
proven by the pack's physics tests, not by a sandbox run: the wiring leaves
them unmeasured — visible for the gate review, never silently dropped
(REQ-EVL-03).

No optional extras: the power-module plant is pure NumPy, so these run in CI.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.holdout import (
    SEED_ENV,
    main,
    power_module_wiring,
)


@pytest.mark.req("REQ-ENG-02")
def test_holdout_scores_power_module_end_to_end(monkeypatch, tmp_path: Path):
    """Two sampled power-module runs through the real command and metrics file."""
    monkeypatch.setenv(SEED_ENV, "2026")
    out = tmp_path / "holdout.json"
    code = main(["--packs", "power_module", "--runs", "2", "--out", str(out)])
    report = json.loads(out.read_text(encoding="utf-8"))
    assert code in (0, 1)
    assert set(report["packs"]) == {"power_module"}
    pack = report["packs"]["power_module"]
    assert pack["n_runs"] == 2
    names = {metric["name"] for metric in pack["metrics"]}
    assert "interval_90_coverage" in names
    assert "false_abstention" in names
    assert "traceable_outputs" in names
    assert "holdout_runs_per_pack" in names
    # The junction estimate is scored under the unit-suffixed name the yaml
    # convention gives it (variable `junction_temperature_max`, unit K).
    assert "junction_temperature_max_rmse_k" in names
    by_name = {metric["name"]: metric for metric in pack["metrics"]}
    row = by_name["junction_temperature_max_rmse_k"]
    # D-05 deliberately set NO junction-RMSE target (the draft records the
    # omission: inventing a cited-looking tolerance would violate AGENTS.md
    # rule 5). The row still carries the holdout's measured value, shown as
    # unmeasured for the gate review (REQ-EVL-03) — never dropped.
    assert row["median"] is not None
    assert row["status"] == "unmeasured"
    # The D-05 datasheet rows have no holdout measurement: they stay
    # visible as unmeasured, for the gate review to read beside the pack's
    # own model card and physics tests (REQ-EVL-03).
    datasheet_rows = {
        "zth_curve_relative_error",
        "steady_state_rthjc_k_per_w",
        "rainflow_reference_example_exact_match",
        "thermal_cycle_count_mismatch",
    }
    assert datasheet_rows <= set(names)
    assert all(by_name[name]["status"] == "unmeasured" for name in datasheet_rows)
    assert "seed" not in json.dumps(report).lower()


@pytest.mark.req("REQ-ENG-02")
def test_power_module_interval_propagates_the_case_sensor_band(monkeypatch, tmp_path: Path):
    """The scored junction interval carries the declared case-sensor band.

    The junction is composed as case + sum(rises), and the case temperature
    is a MEASURED channel with a declared 0.5 K band (the wiring's
    measurement_std). Propagating that band through the composition's
    sensitivity (weight 1.0) joins it in quadrature with the filter's
    posterior std, so the scored 90 % half-width must be at least the
    band's own 90 % contribution — never the posterior alone, which
    silently dropped case-sensor error (the model card's old limitation).
    """
    monkeypatch.setenv(SEED_ENV, "2026")
    out = tmp_path / "holdout.json"
    main(["--packs", "power_module", "--runs", "2", "--out", str(out)])
    report = json.loads(out.read_text(encoding="utf-8"))
    aggregate = report["packs"]["power_module"]["aggregate"]
    width = aggregate["variables"]["junction_temperature_max"]["mean_width"]["median"]
    # 2 * z90 * 0.5 K = 1.6449 K: the interval the declared case band alone
    # demands. The posterior term adds on top of it, never subtracts.
    assert width >= 2 * 1.6449 * 0.5


def test_power_module_wiring_state_layout_matches_the_pack():
    """The wiring hardcodes the pack's documented state layout.

    The pack's own equations (twinpacks/powermodule/model.py module
    docstring): x = [T1, T2, T3, T4] — the four branch rises over the case
    (K); the published junction temperature is T_case + sum(x). This test
    pins the wiring to them, so a layout or semantics change in the pack
    fails here instead of silently feeding the filter wrong channels.
    """
    from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack

    wiring = power_module_wiring()
    pack = wiring.pack_factory()
    assert isinstance(pack, PowerModuleEstimatorPack)
    p = np.array([parameter.value for parameter in pack.parameters().values()], dtype=float)

    rises = (10.0, 20.0, 5.0, 2.0)
    current, duty, f_sw, v_dc, t_case = 300.0, 0.8, 2000.0, 600.0, 350.15
    state = np.array(rises)
    u = np.array([current, duty, f_sw, v_dc, t_case])

    measured = pack.measure(state, u, p)
    # The pack's documented measure: the case sensor and the junction as
    # case plus the summed rises.
    assert measured[0] == pytest.approx(t_case)
    assert measured[1] == pytest.approx(t_case + sum(rises))
    # Only the case channel is a real sensor: the plant never publishes the
    # junction temperature — it is truth, and the pack's junction channel
    # is the deterministic state map the filter tracks.
    assert [pack.observable_states()[i] for i in wiring.sensor_channels] == ["case_temperature"]
    # The state layout, and the composed junction variable: the sum of the
    # four branch rises plus the measured case temperature — the same
    # assembly the pack's outputs() proves, stated here as wiring.
    assert wiring.state_names == (
        "branch_rise_1",
        "branch_rise_2",
        "branch_rise_3",
        "branch_rise_4",
    )
    composed = wiring.composed["junction_temperature_max"]
    assert composed.states == (
        ("branch_rise_1", 1.0),
        ("branch_rise_2", 1.0),
        ("branch_rise_3", 1.0),
        ("branch_rise_4", 1.0),
    )
    assert composed.input_offset == "case_temperature"
    # The case offset is a MEASURED quantity with a declared sensor band:
    # the scored junction interval must propagate that band (the wiring
    # names the sensor whose measurement_std joins the composed std in
    # quadrature) — the model card's case-sensor limitation, fixed at the
    # scoring path rather than hidden.
    assert composed.input_offset_std == "case_temperature"
    # The truth key is the plant's own junction state.
    assert wiring.truth_for_variable == {"junction_temperature_max": "junction_temperature"}
    # The pack starts the junction at the measured case temperature (a wide
    # spread over zero rises); the wiring states wide priors for every
    # branch rise — filter tuning, not a measurement.
    assert set(wiring.priors) == set(wiring.state_names)
    assert all(prior.mean == 0.0 for prior in wiring.priors.values())
    # The scenario drives the plant's ports; the pack's domain names the
    # same quantities — except the case temperature, which is the measured
    # case node (see measured_inputs), not a scenario command. The glue
    # maps the scenario's heatsink input to nothing: the plant's port.
    glue = wiring.pack_inputs(
        {
            "collector_current": 300.0,
            "duty_cycle": 0.8,
            "switching_frequency": 2000.0,
            "dc_link_voltage": 600.0,
        }
    )
    assert glue == {
        "collector_current": 300.0,
        "duty_cycle": 0.8,
        "switching_frequency": 2000.0,
        "dc_link_voltage": 600.0,
    }


def test_power_module_sampler_is_deterministic_and_within_published_ranges():
    """The seed expands to runs deterministically; the sampled cases stay
    inside the ranges the holdout publishes (its own module constants)."""
    from statetwin.evaluation.holdout import (
        _PWM_CURRENT_A,
        _PWM_DURATION_S,
        _PWM_DUTY,
        _PWM_HEATSINK_K,
        _PWM_SEGMENTS,
        _PWM_STEP_S,
        _PWM_SWITCHING_HZ,
        _PWM_VDC_V,
        sample_power_module_scenarios,
    )

    first = sample_power_module_scenarios(11, 5)
    again = sample_power_module_scenarios(11, 5)
    other = sample_power_module_scenarios(12, 5)
    assert first == again
    assert [scenario.inputs for scenario in first] != [scenario.inputs for scenario in other]
    # Spawned streams are prefix-stable: run 0 does not move when the gate
    # asks for more runs.
    assert first[0] == sample_power_module_scenarios(11, 100)[0]
    for scenario in first:
        assert scenario.plant_params == {}
        segments = scenario.inputs["collector_current"].segments
        assert len(segments) == _PWM_SEGMENTS
        assert all(_PWM_CURRENT_A[0] <= value <= _PWM_CURRENT_A[1] for _, _, value in segments)
        duty = scenario.inputs["duty_cycle"]
        assert duty.constant is not None
        assert _PWM_DUTY[0] <= duty.constant <= _PWM_DUTY[1]
        f_sw = scenario.inputs["switching_frequency"]
        assert f_sw.constant is not None
        assert _PWM_SWITCHING_HZ[0] <= f_sw.constant <= _PWM_SWITCHING_HZ[1]
        v_dc = scenario.inputs["dc_link_voltage"]
        assert v_dc.constant is not None
        assert _PWM_VDC_V[0] <= v_dc.constant <= _PWM_VDC_V[1]
        heatsink = scenario.inputs["heatsink_temperature"]
        assert heatsink.constant is not None
        assert _PWM_HEATSINK_K[0] <= heatsink.constant <= _PWM_HEATSINK_K[1]
        assert scenario.run_seed >= 0
        assert scenario.duration_s == _PWM_DURATION_S
        assert scenario.step_s == _PWM_STEP_S
