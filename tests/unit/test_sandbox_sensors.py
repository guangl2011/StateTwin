"""Virtual sensor effects, each tested alone against its stated statistics (REQ-SBX-04).

Each effect test leaves the other seven at their neutral defaults, so a
failure names one effect. The statistics each test checks:

- noise: mean of (reading - truth) is zero, std matches `noise_std`
- bias: reading - truth equals the bias exactly, at every step
- drift: reading - truth equals `drift_rate_per_s` times the time since
  the sensor's first sample
- delay: the reading is the sample of exactly N whole steps earlier
- dropout: the fraction of missing readings matches the probability
- stuck: after the onset every reading is the same value
- quantisation: every reading is an exact multiple of the step
- clock offset: the reading time is the true time plus the offset

Randomness comes only from a seeded `numpy.random.Generator` — in the
integration test, the runner's own generator — never from numpy's
global state (REQ-SBX-01).
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.sensors import (
    SensorSpec,
    UnknownEffectError,
    VirtualSensor,
)

STEP_S = 0.1
SEED = 2026
N_DRAWS = 50_000


def _stream(
    spec: SensorSpec,
    values: list[float],
    seed: int = SEED,
) -> list:
    """Feed `values` at successive fixed steps; return the readings."""
    sensor = VirtualSensor(spec, step_s=STEP_S)
    sensor.reset(np.random.default_rng(seed))
    times = [(i + 1) * STEP_S for i in range(len(values))]
    return [sensor.observe(t, v) for t, v in zip(times, values, strict=True)]


def _constant(value: float, n: int) -> list[float]:
    return [value] * n


# --- noise -------------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_noise_mean_is_zero_and_std_matches_over_many_draws():
    spec = SensorSpec(noise_std=0.5)
    readings = _stream(spec, _constant(300.0, N_DRAWS))
    errors = np.array([r.value - 300.0 for r in readings])
    # 4-sigma bands for 50k draws: the mean's own std is ~0.002, the sample
    # std's ~0.0016, so these bounds are tight but seed-stable.
    assert abs(float(errors.mean())) < 0.01
    assert abs(float(errors.std()) - 0.5) < 0.01


@pytest.mark.req("REQ-SBX-04")
def test_noise_std_zero_leaves_the_value_untouched():
    spec = SensorSpec(noise_std=0.0)
    readings = _stream(spec, _constant(300.0, 5))
    assert all(r.value == 300.0 for r in readings)


# --- bias --------------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_bias_offsets_every_reading_by_exactly_the_bias():
    spec = SensorSpec(bias=1.25)
    readings = _stream(spec, _constant(300.0, 20))
    assert all(r.value == 301.25 for r in readings)


# --- drift -------------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_drift_grows_linearly_from_the_first_sample():
    rate_per_s = 2.0 / 3600.0  # 2 K per hour
    spec = SensorSpec(drift_rate_per_s=rate_per_s)
    values = _constant(300.0, 501)
    readings = _stream(spec, values)
    # First sample is at t=0.1 s, so drift is zero there and rate * age after.
    for k in (0, 50, 500):
        age = (k + 1) * STEP_S - STEP_S
        expected = 300.0 + rate_per_s * age
        assert readings[k].value == pytest.approx(expected, rel=1e-12)


# --- delay -------------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_delay_returns_the_sample_of_exactly_n_whole_steps_earlier():
    spec = SensorSpec(delay_s=0.3)  # 3 steps of 0.1 s
    values = [100.0 + i for i in range(10)]
    readings = _stream(spec, values)
    for k, reading in enumerate(readings):
        if k < 3:
            assert reading.value is None  # no sample has arrived yet
        else:
            assert reading.value == values[k - 3]


@pytest.mark.req("REQ-SBX-04")
def test_delay_zero_is_pass_through():
    spec = SensorSpec(delay_s=0.0)
    values = [100.0 + i for i in range(5)]
    readings = _stream(spec, values)
    assert [r.value for r in readings] == values


# --- dropout -----------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_dropout_missing_fraction_matches_the_probability():
    p = 0.3
    spec = SensorSpec(dropout_probability=p)
    readings = _stream(spec, _constant(300.0, N_DRAWS))
    missing = sum(1 for r in readings if r.value is None)
    # Binomial sd over 50k draws is ~103; 4 sd is ~410.
    assert abs(missing - p * N_DRAWS) < 500


@pytest.mark.req("REQ-SBX-04")
def test_dropout_zero_never_missing_and_one_always_missing():
    never = _stream(SensorSpec(dropout_probability=0.0), _constant(300.0, 50))
    always = _stream(SensorSpec(dropout_probability=1.0), _constant(300.0, 50))
    assert all(r.value is not None for r in never)
    assert all(r.value is None for r in always)


# --- stuck -------------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_stuck_freezes_the_value_after_the_onset():
    spec = SensorSpec(noise_std=0.2, stuck_after_s=2.0)
    values = [300.0 + 0.01 * i for i in range(40)]
    readings = _stream(spec, values)
    # Onset at 2.0 s is observation index 19; from there the held value repeats.
    after = [r.value for r in readings[19:]]
    assert len(set(after)) == 1
    before = [r.value for r in readings[:19]]
    assert len(set(before)) > 1  # the sensor was still measuring


# --- quantisation ------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_quantisation_rounds_to_exact_multiples_of_the_step():
    step = 0.5
    spec = SensorSpec(quantisation_step=step)
    values = [300.0, 300.26, 300.74, 299.99, 0.24, -1.5]
    readings = _stream(spec, values)
    assert [r.value for r in readings] == [300.0, 300.5, 300.5, 300.0, 0.0, -1.5]
    for reading in readings:
        assert reading.value / step == round(reading.value / step)  # exact multiple


@pytest.mark.req("REQ-SBX-04")
def test_quantisation_step_zero_is_off():
    spec = SensorSpec(quantisation_step=0.0)
    readings = _stream(spec, [300.2617])
    assert readings[0].value == 300.2617


# --- clock offset ------------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_clock_offset_shifts_the_reading_time_by_exactly_the_offset():
    for offset in (1.5, -0.7):
        spec = SensorSpec(clock_offset_s=offset)
        readings = _stream(spec, _constant(300.0, 5))
        times = [(i + 1) * STEP_S for i in range(5)]
        assert [r.time_s for r in readings] == [t + offset for t in times]


# --- all effects together stay deterministic (REQ-SBX-01) --------------------


def _run_with_sensor(seed: int):
    config = RunConfig(step_s=STEP_S, duration_s=10.0, seed=seed)
    runner = FixedStepRunner(HeatedMassPlant(), config, inputs=lambda t: {"heating_power": 1000.0})
    spec = SensorSpec(
        noise_std=0.05,
        bias=0.1,
        drift_rate_per_s=0.5 / 3600.0,
        delay_s=0.2,
        dropout_probability=0.05,
        stuck_after_s=5.0,
        quantisation_step=0.01,
        clock_offset_s=0.3,
    )
    sensor = VirtualSensor(spec, step_s=STEP_S)
    # The run's single seeded generator is the only randomness source.
    sensor.reset(runner.rng)
    result = runner.run()
    readings = [
        sensor.observe(t, out["surface_temperature"])
        for t, out in zip(result.times, result.outputs, strict=True)
    ]
    return readings


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-04")
def test_full_run_with_all_effects_is_seed_deterministic():
    first = _run_with_sensor(7)
    second = _run_with_sensor(7)
    assert [(r.time_s, r.value) for r in first] == [(r.time_s, r.value) for r in second]


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-04")
def test_a_different_seed_changes_the_sensor_readings():
    first = _run_with_sensor(7)
    second = _run_with_sensor(8)
    assert [(r.time_s, r.value) for r in first] != [(r.time_s, r.value) for r in second]


# --- invalid input -----------------------------------------------------------


@pytest.mark.req("REQ-SBX-04")
def test_negative_noise_std_is_rejected():
    with pytest.raises(ValueError, match="noise_std"):
        SensorSpec(noise_std=-0.1)


@pytest.mark.req("REQ-SBX-04")
def test_negative_delay_is_rejected():
    with pytest.raises(ValueError, match="delay_s"):
        SensorSpec(delay_s=-0.2)


@pytest.mark.req("REQ-SBX-04")
def test_dropout_probability_outside_unit_interval_is_rejected():
    with pytest.raises(ValueError, match="dropout_probability"):
        SensorSpec(dropout_probability=1.5)
    with pytest.raises(ValueError, match="dropout_probability"):
        SensorSpec(dropout_probability=-0.1)


@pytest.mark.req("REQ-SBX-04")
def test_negative_quantisation_step_is_rejected():
    with pytest.raises(ValueError, match="quantisation_step"):
        SensorSpec(quantisation_step=-1.0)


@pytest.mark.req("REQ-SBX-04")
def test_negative_stuck_onset_is_rejected():
    with pytest.raises(ValueError, match="stuck_after_s"):
        SensorSpec(stuck_after_s=-1.0)


@pytest.mark.req("REQ-SBX-04")
def test_unknown_effect_name_is_rejected():
    with pytest.raises(UnknownEffectError, match="sparkles"):
        SensorSpec.from_mapping({"noise_std": 0.1, "sparkles": 1.0})


@pytest.mark.req("REQ-SBX-04")
def test_delay_that_is_not_whole_steps_is_rejected():
    with pytest.raises(ValueError, match="whole number of steps"):
        VirtualSensor(SensorSpec(delay_s=0.25), step_s=STEP_S)


@pytest.mark.req("REQ-SBX-04")
def test_non_positive_step_is_rejected():
    with pytest.raises(ValueError, match="step_s"):
        VirtualSensor(SensorSpec(), step_s=0.0)


@pytest.mark.req("REQ-SBX-04")
def test_observe_before_reset_is_rejected():
    sensor = VirtualSensor(SensorSpec(noise_std=0.1), step_s=STEP_S)
    with pytest.raises(RuntimeError, match="reset"):
        sensor.observe(0.1, 300.0)
