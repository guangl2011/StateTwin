"""The fixed-step runner and its seeded determinism (REQ-SBX-01)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig


class NoisyPlant:
    """Test double that draws an offset in `reset`, so the seed matters."""

    name = "noisy"

    def __init__(self, base: float = 300.0) -> None:
        self._base = base
        self._value = base

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        self._offset = float(rng.normal(0.0, 1.0))
        self._value = self._base + self._offset
        return self.state()

    def step(self, inputs, dt: float) -> None:
        self._value += dt

    def state(self) -> dict[str, float]:
        return {"value": self._value}

    def outputs(self) -> dict[str, float]:
        return {"value_out": self._value}


def _run(plant, seed: int = 7):
    config = RunConfig(step_s=0.1, duration_s=10.0, seed=seed)
    return FixedStepRunner(plant, config).run()


# --- REQ-SBX-01: two runs with one seed are identical -----------------------


@pytest.mark.req("REQ-SBX-01")
def test_same_seed_gives_identical_result_objects():
    first, second = _run(NoisyPlant()), _run(NoisyPlant())
    # Exact float equality, not approximately: every recorded value must be
    # the same bit pattern, not merely close.
    assert first.times == second.times
    assert first.states == second.states
    assert first.outputs == second.outputs


@pytest.mark.req("REQ-SBX-01")
def test_same_seed_gives_byte_identical_serialization():
    first, second = _run(NoisyPlant()), _run(NoisyPlant())
    assert first.to_json() == second.to_json()
    assert first.to_json().encode() == second.to_json().encode()


@pytest.mark.req("REQ-SBX-01")
def test_same_seed_on_the_heated_mass_is_identical():
    first, second = _run(HeatedMassPlant()), _run(HeatedMassPlant())
    assert first.times == second.times
    assert first.states == second.states
    assert first.to_json() == second.to_json()


@pytest.mark.req("REQ-SBX-01")
def test_different_seeds_give_different_output():
    # Guards against a runner that ignores the seed: the noisy plant draws
    # from the run's generator, so seed 7 and seed 8 must disagree.
    assert _run(NoisyPlant(), seed=7).states != _run(NoisyPlant(), seed=8).states


@pytest.mark.req("REQ-SBX-01")
def test_numpy_global_random_state_has_no_influence():
    # The run's only randomness source is the generator the runner creates
    # from the seed; nothing may read numpy's hidden global state.
    np.random.seed(1234)
    seeded_globally = _run(NoisyPlant())
    assert seeded_globally == _run(NoisyPlant())


# --- The fixed-step clock ---------------------------------------------------


def test_times_are_exact_step_arithmetic():
    result = _run(NoisyPlant())
    # t0 + i*step, never accumulated addition, so the clock cannot drift.
    expected = [0.0 + i * 0.1 for i in range(101)]  # 10.0 s / 0.1 s = 100 steps
    assert result.times == expected


def test_run_records_initial_state_then_each_step():
    result = _run(NoisyPlant())
    assert len(result.times) == len(result.states) == len(result.outputs) == 101
    assert result.outputs[0] == {"value_out": result.states[0]["value"]}


# --- Invalid input is rejected ---------------------------------------------


@pytest.mark.parametrize("step_s", [0.0, -0.1, float("nan"), float("inf")])
def test_rejects_non_positive_or_non_finite_step(step_s):
    with pytest.raises(ValueError, match="step_s"):
        RunConfig(step_s=step_s, duration_s=10.0, seed=1)


@pytest.mark.parametrize("duration_s", [-1.0, float("nan"), float("inf")])
def test_rejects_negative_or_non_finite_duration(duration_s):
    with pytest.raises(ValueError, match="duration_s"):
        RunConfig(step_s=0.1, duration_s=duration_s, seed=1)


@pytest.mark.parametrize("seed", [1.5, -1, True])
def test_rejects_bad_seeds(seed):
    with pytest.raises(ValueError, match="seed"):
        RunConfig(step_s=0.1, duration_s=10.0, seed=seed)


def test_input_profile_must_return_a_mapping():
    # An input profile returning None is a programming error the
    # runner must surface, not silently swallow.
    runner = FixedStepRunner(
        NoisyPlant(),
        RunConfig(step_s=0.1, duration_s=0.2, seed=1),
        inputs=lambda t: None,  # type: ignore[arg-type, return-value]
    )
    with pytest.raises(TypeError, match="mapping"):
        runner.run()


# --- Plant protocol conformance --------------------------------------------


def test_noisy_plant_satisfies_the_plant_protocol():
    assert isinstance(NoisyPlant(), Plant)


def test_runner_exposes_its_generator_for_later_sensor_models():
    # I02-3 sensors and I02-4 faults draw from this same generator; it is
    # the run's single controlled randomness entry point.
    runner = FixedStepRunner(NoisyPlant(), RunConfig(step_s=0.1, duration_s=0.1, seed=42))
    assert isinstance(runner.rng, np.random.Generator)
    # Seeded from the config, not from ambient entropy.
    assert runner.rng.uniform() == np.random.default_rng(42).uniform()


def test_to_json_round_trips_through_json():
    result = _run(NoisyPlant())
    parsed = json.loads(result.to_json())
    assert parsed["seed"] == 7
    assert len(parsed["times"]) == len(parsed["states"]) == 101
