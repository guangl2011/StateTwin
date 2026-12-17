"""Random plant variation (REQ-SBX-03).

Every run draws plant parameters from a stated distribution that differs
from the estimator's values, and the drawn values reach the truth file
through the runner's output seam (`RunResult.drawn_parameters`, serialized
by `to_json` — I02-2's recorder absorbs the file format).
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.variation import Normal, PlantVariation


def _config(seed: int = 7) -> RunConfig:
    return RunConfig(step_s=0.1, duration_s=1.0, seed=seed)


def _variation() -> PlantVariation:
    # The estimator (and the example pack) assumes c_thermal = 800 J/K and
    # h_a = 50 W/K; the plant draws from distributions centred on, but
    # different from, those values.
    return PlantVariation(
        {
            "c_thermal": Normal(mean=800.0, sigma=40.0),
            "h_a": Normal(mean=50.0, sigma=2.5),
        }
    )


# --- REQ-SBX-03: draws from a stated distribution, recorded as truth ---------


@pytest.mark.req("REQ-SBX-03")
def test_run_draws_parameters_and_records_them():
    result = FixedStepRunner(HeatedMassPlant(), _config(), variation=_variation()).run()
    drawn = result.drawn_parameters
    assert set(drawn) == {"c_thermal", "h_a"}
    # The draw differs from the estimator's value (sigma > 0), and stays
    # within a sane multiple of it.
    assert drawn["c_thermal"] != 800.0
    assert drawn["h_a"] != 50.0
    assert abs(drawn["c_thermal"] - 800.0) < 6 * 40.0
    assert abs(drawn["h_a"] - 50.0) < 6 * 2.5


@pytest.mark.req("REQ-SBX-03")
def test_drawn_values_reach_the_truth_serialization():
    result = FixedStepRunner(HeatedMassPlant(), _config(), variation=_variation()).run()
    payload = json.loads(result.to_json())
    assert payload["drawn_parameters"] == result.drawn_parameters
    assert payload["drawn_parameters"]["c_thermal"] != 800.0


@pytest.mark.req("REQ-SBX-03")
def test_variation_matches_the_stated_distribution_statistics():
    # The draws must come from the stated distribution, not anywhere:
    # over many seeds the sample mean sits near the stated mean.
    variation = _variation()
    draws = [variation.draw(np.random.default_rng(seed))["c_thermal"] for seed in range(400)]
    observed = sum(draws) / len(draws)
    assert abs(observed - 800.0) < 10 * (40.0 / len(draws) ** 0.5)


@pytest.mark.req("REQ-SBX-03")
def test_variation_draws_are_independent_of_mapping_order():
    # Determinism (REQ-SBX-01) means the rng stream must not depend on the
    # order the distributions were written in.
    a = PlantVariation({"c_thermal": Normal(800.0, 40.0), "h_a": Normal(50.0, 2.5)}).draw(
        np.random.default_rng(3)
    )
    b = PlantVariation({"h_a": Normal(50.0, 2.5), "c_thermal": Normal(800.0, 40.0)}).draw(
        np.random.default_rng(3)
    )
    assert a == b


# --- REQ-SBX-01: the seed still controls everything --------------------------


@pytest.mark.req("REQ-SBX-01")
def test_same_seed_gives_same_draws_and_identical_runs():
    first = FixedStepRunner(HeatedMassPlant(), _config(7), variation=_variation()).run()
    second = FixedStepRunner(HeatedMassPlant(), _config(7), variation=_variation()).run()
    assert first.drawn_parameters == second.drawn_parameters
    assert first.to_json() == second.to_json()


@pytest.mark.req("REQ-SBX-01")
def test_different_seeds_give_different_draws():
    first = FixedStepRunner(HeatedMassPlant(), _config(7), variation=_variation()).run()
    second = FixedStepRunner(HeatedMassPlant(), _config(8), variation=_variation()).run()
    assert first.drawn_parameters != second.drawn_parameters


@pytest.mark.req("REQ-SBX-01")
def test_variation_is_drawn_from_the_runner_generator_not_the_global_state():
    np.random.seed(1234)
    seeded = FixedStepRunner(HeatedMassPlant(), _config(7), variation=_variation()).run()
    assert (
        seeded.drawn_parameters
        == FixedStepRunner(HeatedMassPlant(), _config(7), variation=_variation())
        .run()
        .drawn_parameters
    )


def test_without_variation_the_seam_stays_empty():
    result = FixedStepRunner(HeatedMassPlant(), _config()).run()
    assert result.drawn_parameters == {}
    assert json.loads(result.to_json())["drawn_parameters"] == {}


def test_variation_actually_changes_the_trajectory():
    # The drawn values must reach the plant, not just the record: a varied
    # run on a different c_thermal cools at a different rate.
    plain = FixedStepRunner(HeatedMassPlant(initial_temperature_k=313.15), _config()).run()
    varied = FixedStepRunner(
        HeatedMassPlant(initial_temperature_k=313.15),
        _config(),
        variation=_variation(),
        plant_kwargs={"initial_temperature_k": 313.15},
    ).run()
    assert plain.states != varied.states
    # And the trajectory matches a plant built directly on the drawn values.
    rebuilt = HeatedMassPlant(initial_temperature_k=313.15, **varied.drawn_parameters)
    replay = FixedStepRunner(rebuilt, _config()).run()
    assert replay.states == varied.states


# --- Invalid input is rejected ----------------------------------------------


def test_unknown_parameter_is_rejected():
    runner = FixedStepRunner(
        HeatedMassPlant(),
        _config(),
        variation=PlantVariation({"thermal_mass": Normal(800.0, 40.0)}),
    )
    with pytest.raises(ValueError, match="thermal_mass"):
        runner.run()


def test_unknown_parameter_error_names_the_plant():
    runner = FixedStepRunner(
        HeatedMassPlant(),
        _config(),
        variation=PlantVariation({"no_such": Normal(1.0, 0.1)}),
    )
    with pytest.raises(ValueError, match="heated_mass"):
        runner.run()


@pytest.mark.parametrize("sigma", [-40.0, -1e-9, float("nan"), float("inf")])
def test_negative_or_non_finite_sigma_is_rejected(sigma):
    with pytest.raises(ValueError, match="sigma"):
        Normal(mean=800.0, sigma=sigma)


def test_missing_distribution_is_rejected():
    with pytest.raises(ValueError, match="distribution"):
        PlantVariation({})


def test_non_finite_mean_is_rejected():
    with pytest.raises(ValueError, match="mean"):
        Normal(mean=float("nan"), sigma=1.0)
