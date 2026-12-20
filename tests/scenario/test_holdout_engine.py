"""The holdout command on the real generator pack and plant (I05-7).

The engine wiring joins the I05-3 generator pack to the I05-2 genset plant
the same way the bess wiring joins the battery pair: sampled load
trajectories, the pack's own filter tuning, and scoring judged only by
acceptance/metrics.yaml. What these tests pin is the machinery — the wiring
matches the pack's documented state layout, the sampler is deterministic and
inside its published ranges, and the command runs end to end — not a passing
score. Whether the pack meets the targets is a gate finding, reported
honestly either way.

No optional extras: the genset plant is pure NumPy, so these run in CI.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.holdout import (
    _WIRINGS,
    SEED_ENV,
    _datasheet_fuel_w,
    engine_wiring,
    main,
)


@pytest.mark.req("REQ-ENG-02")
def test_holdout_scores_engine_end_to_end(monkeypatch, tmp_path: Path):
    """Two sampled genset runs through the real command and metrics file."""
    monkeypatch.setenv(SEED_ENV, "2026")
    out = tmp_path / "holdout.json"
    code = main(["--packs", "engine", "--runs", "2", "--out", str(out)])
    report = json.loads(out.read_text(encoding="utf-8"))
    assert code in (0, 1)
    assert set(report["packs"]) == {"engine"}
    pack = report["packs"]["engine"]
    assert pack["n_runs"] == 2
    names = {metric["name"] for metric in pack["metrics"]}
    # The common targets are judged for the engine too, and the scored
    # variables appear under their unit-suffixed rmse names.
    assert "interval_90_coverage" in names
    assert "false_abstention" in names
    assert "traceable_outputs" in names
    assert "holdout_runs_per_pack" in names
    assert "shaft_speed_ratio_rmse" in names
    assert "exhaust_temperature_rmse_k" in names
    # The ISO 8528-5 plant-class targets have no estimator output: they must
    # show up as unmeasured rows for the gate review, never silently vanish.
    iso_names = {
        "steady_state_voltage_deviation_ratio",
        "steady_state_frequency_band_ratio",
        "load_step_voltage_dip_ratio",
        "load_step_frequency_dip_ratio",
        "load_step_voltage_recovery_time_s",
        "load_step_frequency_recovery_time_s",
    }
    by_name = {metric["name"]: metric for metric in pack["metrics"]}
    assert iso_names <= set(names)
    assert all(by_name[name]["status"] == "unmeasured" for name in iso_names)
    assert "seed" not in json.dumps(report).lower()


def test_both_packs_are_wired():
    """G3 needs all four devices scoreable: 'all' means every wired pack.

    G1 wired bess and engine; I07-8 wires the transformer and power-module
    packs the same way, so the gate's `--packs all` scores all four.
    """
    assert set(_WIRINGS) == {"bess", "engine", "transformer", "power_module"}


def test_engine_wiring_state_layout_matches_the_pack():
    """The wiring hardcodes the pack's documented state layout.

    The pack's own equations (twinpacks/gen/model.py module docstring):
    x = [omega, pr_im, T_exh, T_sens], omega in rad/s. This test pins the
    wiring to them, so a layout change in the pack fails here instead of
    silently feeding the filter wrong channels.
    """
    from statetwin.twinpacks.gen import GeneratorEstimatorPack

    wiring = engine_wiring()
    pack = wiring.pack_factory()
    assert isinstance(pack, GeneratorEstimatorPack)
    p = np.array([parameter.value for parameter in pack.parameters().values()], dtype=float)
    omega_rated = float(p[4])

    omega, pr_im, t_exh, t_sens = omega_rated, 1.5, 700.0, 690.0
    p_fuel, p_load, t_amb = 1.0e6, 5.0e5, 298.15
    state = np.array([omega, pr_im, t_exh, t_sens])
    u = np.array([p_fuel, p_load, t_amb])

    measured = pack.measure(state, u, p)
    # The pack's documented measure: speed as a ratio to rated, the boost
    # ratio, and the thermocouple (lagged) temperature.
    assert measured[0] == pytest.approx(omega / omega_rated)
    assert measured[1] == pytest.approx(pr_im)
    assert measured[2] == pytest.approx(t_sens)
    # The sensor channels are the two real sensors, in observable order —
    # the boost ratio has no sensor and is filtered, not measured.
    assert [pack.observable_states()[i] for i in wiring.sensor_channels] == [
        "shaft_speed_ratio",
        "exhaust_temperature",
    ]
    # Every scored variable maps to a declared filter state and a plant
    # truth key, and the priors cover every state (the pack starts none of
    # them under its filter-state names).
    assert set(wiring.state_for_variable) == set(wiring.scored_variables)
    assert set(wiring.truth_for_variable) == set(wiring.scored_variables)
    assert wiring.state_names == ("omega", "pr_im", "T_exh", "T_sens")
    assert set(wiring.priors) == set(wiring.state_names)
    # The published speed variable is a ratio; the filter state is rad/s.
    # The wiring states the one conversion, and it is the nameplate ratio.
    assert wiring.estimate_scale["shaft_speed_ratio"] == pytest.approx(1.0 / omega_rated)
    # The plant publishes frequency_hz; the pack's speed sensor is a ratio
    # to rated. The wiring states that conversion too (50 Hz rated).
    assert wiring.sensor_scale["shaft_speed_ratio"] == pytest.approx(1.0 / 50.0)
    assert wiring.sensor_scale.get("exhaust_temperature", 1.0) == 1.0
    # The plant's load port is named p_load; the pack's domain names the
    # same quantity load_power, and the pack's fuel input is the datasheet's
    # steady-state figure for the load (the plant's governor decides the
    # real fuel). The glue is stated, not implicit.
    glue = wiring.pack_inputs({"p_load": 5.0e5, "ambient_temperature": 298.15})
    assert glue["load_power"] == 5.0e5
    assert glue["ambient_temperature"] == 298.15
    assert glue["fuel_power"] == pytest.approx(_datasheet_fuel_w(5.0e5))
    assert 0.0 < glue["fuel_power"] < 2.6e6


def test_engine_sampler_is_deterministic_and_within_published_ranges():
    """The seed expands to runs deterministically; the sampled cases stay
    inside the ranges the holdout publishes (its own module constants)."""
    from statetwin.evaluation.holdout import (
        _ENGINE_AMBIENT_K,
        _ENGINE_DURATION_S,
        _ENGINE_LOAD_FRACTION,
        _ENGINE_RATED_POWER_W,
        _ENGINE_SEGMENTS,
        _ENGINE_STEP_S,
        sample_engine_scenarios,
    )

    first = sample_engine_scenarios(11, 5)
    again = sample_engine_scenarios(11, 5)
    other = sample_engine_scenarios(12, 5)
    assert first == again
    assert [scenario.inputs for scenario in first] != [scenario.inputs for scenario in other]
    # Spawned streams are prefix-stable: run 0 does not move when the gate
    # asks for more runs.
    assert first[0] == sample_engine_scenarios(11, 100)[0]
    for scenario in first:
        assert scenario.plant_params == {}
        segments = scenario.inputs["p_load"].segments
        assert len(segments) == _ENGINE_SEGMENTS
        assert all(
            _ENGINE_LOAD_FRACTION[0] * _ENGINE_RATED_POWER_W
            <= value
            <= _ENGINE_LOAD_FRACTION[1] * _ENGINE_RATED_POWER_W
            for _, _, value in segments
        )
        ambient = scenario.inputs["ambient_temperature"]
        assert ambient.constant == _ENGINE_AMBIENT_K
        assert scenario.run_seed >= 0
        assert scenario.duration_s == _ENGINE_DURATION_S
        assert scenario.step_s == _ENGINE_STEP_S
