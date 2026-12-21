"""The holdout command on the real transformer pack and plant (I07-8).

The transformer wiring joins the I07-2 transformer pack to the I07-1
transformer plant the way the engine wiring joins the genset pair: sampled
load trajectories, the pack's own filter tuning, and scoring judged only by
acceptance/metrics.yaml. The filter tuning reuses the stated choices the
powerhubx-flex glue proved (process and measurement standard deviations,
the winding-rise prior) — one source of tuning, cited where they differ.

What these tests pin is the machinery — the wiring matches the pack's
documented state layout and measurement semantics, the sampler is
deterministic and inside its published ranges, and the command runs end to
end — not a passing score. Whether the pack meets the hot-spot target is a
gate finding, reported honestly either way.

No optional extras: the transformer plant is pure NumPy, so these run in CI.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.holdout import (
    SEED_ENV,
    main,
    transformer_wiring,
)


@pytest.mark.req("REQ-ENG-02")
def test_holdout_scores_transformer_end_to_end(monkeypatch, tmp_path: Path):
    """Two sampled transformer runs through the real command and metrics file."""
    monkeypatch.setenv(SEED_ENV, "2026")
    out = tmp_path / "holdout.json"
    code = main(["--packs", "transformer", "--runs", "2", "--out", str(out)])
    report = json.loads(out.read_text(encoding="utf-8"))
    assert code in (0, 1)
    assert set(report["packs"]) == {"transformer"}
    pack = report["packs"]["transformer"]
    assert pack["n_runs"] == 2
    names = {metric["name"] for metric in pack["metrics"]}
    # The common targets are judged, and the hot-spot RMSE carries the
    # yaml's own name (variable `hot_spot_temperature`, unit K) — no alias
    # needed when the pack's published name already matches.
    assert "interval_90_coverage" in names
    assert "false_abstention" in names
    assert "traceable_outputs" in names
    assert "holdout_runs_per_pack" in names
    assert "hot_spot_temperature_rmse_k" in names
    by_name = {metric["name"]: metric for metric in pack["metrics"]}
    row = by_name["hot_spot_temperature_rmse_k"]
    # The transformer target is an estimator-accuracy bound the holdout can
    # measure: the row must carry a real value and a real verdict — pass or
    # fail, never silently unmeasured (REQ-EVL-03).
    assert row["median"] is not None
    assert row["status"] in {"pass", "fail"}
    assert "seed" not in json.dumps(report).lower()


def test_transformer_wiring_state_layout_matches_the_pack():
    """The wiring hardcodes the pack's documented state layout.

    The pack's own equations (twinpacks/transformer/model.py module
    docstring): x = [To, Th] — kelvin rises over ambient; the published
    hot spot is T_ambient + To + Th. This test pins the wiring to them, so
    a layout or semantics change in the pack fails here instead of silently
    feeding the filter wrong channels.
    """
    from statetwin.twinpacks.transformer import TransformerEstimatorPack

    wiring = transformer_wiring()
    pack = wiring.pack_factory()
    assert isinstance(pack, TransformerEstimatorPack)
    p = np.array([parameter.value for parameter in pack.parameters().values()], dtype=float)

    oil_rise, winding_rise = 30.0, 10.0
    load, t_amb = 0.8, 298.15
    state = np.array([oil_rise, winding_rise])
    u = np.array([load, t_amb])

    measured = pack.measure(state, u, p)
    # The pack's documented measure: the absolute top-oil temperature
    # (ambient plus rise) and the hot-spot rise over ambient.
    assert measured[0] == pytest.approx(t_amb + oil_rise)
    assert measured[1] == pytest.approx(oil_rise + winding_rise)
    # Both channels are real sensors on the plant: the top-oil probe and
    # the fibre-optic hot-spot channel (the plant's outputs()).
    assert [pack.observable_states()[i] for i in wiring.sensor_channels] == [
        "top_oil_temperature",
        "hot_spot_temperature",
    ]
    # The state layout, and the composed hot-spot variable: the sum of the
    # two rises plus the known ambient input — the same assembly the
    # powerhubx-flex glue proved, stated here as wiring.
    assert wiring.state_names == ("top_oil_temperature", "winding_rise")
    composed = wiring.composed["hot_spot_temperature"]
    assert composed.states == (("top_oil_temperature", 1.0), ("winding_rise", 1.0))
    assert composed.input_offset == "ambient_temperature"
    # The ambient offset is a scenario-known quantity, not a sensor: it
    # carries no variance, so no offset std is stated — the scored hot-spot
    # interval stays the filter's posterior propagation alone.
    assert composed.input_offset_std is None
    # The truth key is the plant's own hot-spot state.
    assert wiring.truth_for_variable == {"hot_spot_temperature": "hot_spot_temperature"}
    # The pack starts the oil rise from its sensor; the wiring states the
    # wide prior for the winding rise (the flex glue's rated-gradient
    # prior, reused — filter tuning, not a measurement).
    assert set(wiring.priors) == {"winding_rise"}
    assert wiring.priors["winding_rise"].mean == pytest.approx(20.0)
    # The scenario drives the plant's load_factor port; the pack's domain
    # names the same quantity load_per_unit. The glue is stated, not
    # implicit, and the ambient passes through under its own name.
    glue = wiring.pack_inputs({"load_factor": 0.8, "ambient_temperature": 298.15})
    assert glue == {"load_per_unit": 0.8, "ambient_temperature": 298.15}


def test_transformer_sampler_is_deterministic_and_within_published_ranges():
    """The seed expands to runs deterministically; the sampled cases stay
    inside the ranges the holdout publishes (its own module constants)."""
    from statetwin.evaluation.holdout import (
        _TRF_AMBIENT_K,
        _TRF_DURATION_S,
        _TRF_LOAD_FACTOR,
        _TRF_SEGMENTS,
        _TRF_STEP_S,
        sample_transformer_scenarios,
    )

    first = sample_transformer_scenarios(11, 5)
    again = sample_transformer_scenarios(11, 5)
    other = sample_transformer_scenarios(12, 5)
    assert first == again
    assert [scenario.inputs for scenario in first] != [scenario.inputs for scenario in other]
    # Spawned streams are prefix-stable: run 0 does not move when the gate
    # asks for more runs.
    assert first[0] == sample_transformer_scenarios(11, 100)[0]
    for scenario in first:
        # The sampled ambient builds the plant (the rises are quoted over
        # it) and feeds the pack's glue and composed offset.
        ambient = scenario.inputs["ambient_temperature"]
        assert ambient.constant is not None
        assert scenario.plant_params == {"ambient_k": ambient.constant}
        segments = scenario.inputs["load_factor"].segments
        assert len(segments) == _TRF_SEGMENTS
        assert all(_TRF_LOAD_FACTOR[0] <= value <= _TRF_LOAD_FACTOR[1] for _, _, value in segments)
        assert _TRF_AMBIENT_K[0] <= ambient.constant <= _TRF_AMBIENT_K[1]
        assert scenario.run_seed >= 0
        assert scenario.duration_s == _TRF_DURATION_S
        assert scenario.step_s == _TRF_STEP_S


def test_transformer_wiring_prior_stays_inside_the_rise_guard():
    """The UKF's sigma points sweep the winding rise around its prior mean;
    a prior centred within one std of zero pushes points through the pack's
    non-negative-rise guard and the run dies (the guard is the pack's own
    honesty, AGENTS.md rule 6 — never a wiring bug to route around). The
    wiring's stated prior keeps the sigma spread inside the guard: the mean
    sits strictly above the std, and it still centres on the rated hot-spot
    gradient (gr * h = 14.5 * 1.4 = 20.3 K on the plant's defaults).
    """
    wiring = transformer_wiring()
    prior = wiring.priors["winding_rise"]
    assert prior.mean is not None
    assert prior.mean > prior.std
    assert abs(prior.mean - 20.3) < prior.std
