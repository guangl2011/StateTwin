"""Load profiles: checkpoint, pulse, job start and stop, daily inference, demand peak.

Initiative I02-5. The docs assign no dedicated REQ- id to load profiles;
these tests are tagged REQ-SBX-01, the governing sandbox requirement for
the runner's input seam: a profile is a deterministic function of time
that draws no randomness, so two runs with one seed stay identical.

Each profile's analytic definition (all powers in W, times in s):

- `gpu_checkpoint`: power is `peak_w`, except in the drop windows
  [k*period_s, k*period_s + drop_s) for k = 0, 1, 2, ..., where it falls
  to `peak_w * (1 - drop_fraction)` (training pauses while a checkpoint
  is written, then returns).
- `pulse`: rectangular pulses of `peak_w` on [k*period_s,
  k*period_s + pulse_s) for k = 0, 1, 2, ..., zero between pulses.
- `job`: constant `peak_w` on [start_s, stop_s), zero outside — a job's
  start and stop.
- `daily_inference`: `base_w + amplitude_w * (1 - cos(2*pi*t / period_s)) / 2`,
  a smooth daily curve that starts at `base_w` and peaks at
  `base_w + amplitude_w` half a period in.
- `demand_peak`: `base_w` everywhere except on [at_s, at_s + peak_s),
  where it is `peak_w` — one short demand peak on a standing load.

Energy tests integrate the produced series as the runner consumes it —
a left Riemann sum over the fixed step grid — and compare against the
closed-form integral: exactly for the piecewise-constant profiles whose
breakpoints sit on the step grid, within a stated tolerance for the
smooth daily curve.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pytest

from statetwin.sandbox.loads import (
    CheckpointLoad,
    DailyInferenceLoad,
    DemandPeakLoad,
    JobLoad,
    PulseLoad,
    UnknownLoadProfileError,
    as_input_profile,
    create_load_profile,
    known_load_profiles,
)
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

LoadProfile = Callable[[float], float]


class InputSpyPlant:
    """Test double that records the inputs each step receives."""

    name = "input_spy"

    def __init__(self) -> None:
        self.received: list[dict[str, float]] = []

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        del rng
        self.received.clear()
        return {"x": 0.0}

    def step(self, inputs: dict[str, float], dt: float) -> None:
        del dt
        self.received.append(dict(inputs))

    def state(self) -> dict[str, float]:
        return {"x": 0.0}

    def outputs(self) -> dict[str, float]:
        return {"x_out": 0.0}


# --- Sampling helpers: consume a profile the way the runner does ------------


def _samples(profile: LoadProfile, step_s: float, duration_s: float) -> list[float]:
    """Power at each step start t = i*step_s, i = 0 .. n-1."""
    n = round(duration_s / step_s)
    return [profile(i * step_s) for i in range(n)]


def _energy(samples: list[float], step_s: float) -> float:
    """Left Riemann sum: the energy the plant receives over the horizon."""
    return math.fsum(samples) * step_s


# --- Checkpoint: drop and return --------------------------------------------


@pytest.mark.req("REQ-SBX-01")
def test_checkpoint_energy_and_peak_match_definition():
    profile = CheckpointLoad(peak_w=500_000.0, drop_fraction=0.7, period_s=600.0, drop_s=60.0)
    step_s, duration_s = 1.0, 3 * 600.0  # three whole periods, breakpoints on the grid
    samples = _samples(profile, step_s, duration_s)
    expected_energy = 500_000.0 * duration_s - 3 * 500_000.0 * 0.7 * 60.0
    assert _energy(samples, step_s) == pytest.approx(expected_energy, rel=1e-12)
    assert max(samples) == pytest.approx(500_000.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_checkpoint_drops_then_returns_to_peak():
    profile = CheckpointLoad(peak_w=500_000.0, drop_fraction=0.7, period_s=600.0, drop_s=60.0)
    assert profile(0.0) == pytest.approx(150_000.0, rel=1e-12)  # inside the first drop
    assert profile(59.0) == pytest.approx(150_000.0, rel=1e-12)
    assert profile(60.0) == pytest.approx(500_000.0, rel=1e-12)  # returned
    assert profile(600.0) == pytest.approx(150_000.0, rel=1e-12)  # next checkpoint


@pytest.mark.req("REQ-SBX-01")
def test_checkpoint_peak_is_peak_w_whenever_a_drop_ends_inside_the_horizon():
    # A horizon that ends mid-drop still saw the full peak before it.
    profile = CheckpointLoad(peak_w=500_000.0, drop_fraction=0.7, period_s=600.0, drop_s=60.0)
    samples = _samples(profile, 1.0, 630.0)
    assert max(samples) == pytest.approx(500_000.0, rel=1e-12)


@pytest.mark.parametrize(
    ("peak_w", "drop_fraction", "period_s", "drop_s"),
    [
        (-1.0, 0.7, 600.0, 60.0),  # negative amplitude
        (0.0, 0.7, 600.0, 60.0),  # zero amplitude
        (500_000.0, 0.0, 600.0, 60.0),  # no drop at all is not a checkpoint
        (500_000.0, 1.0, 600.0, 60.0),  # drop to exactly zero for the whole window
        (500_000.0, 0.7, 0.0, 60.0),  # zero period
        (500_000.0, 0.7, -600.0, 60.0),  # negative period
        (500_000.0, 0.7, 600.0, 0.0),  # zero drop duration
        (500_000.0, 0.7, 600.0, 600.0),  # drop window covers the whole period
        (500_000.0, 0.7, 600.0, 700.0),  # drop window longer than the period
        (float("nan"), 0.7, 600.0, 60.0),  # non-finite amplitude
    ],
)
def test_checkpoint_rejects_invalid_parameters(peak_w, drop_fraction, period_s, drop_s):
    with pytest.raises(ValueError):
        CheckpointLoad(peak_w=peak_w, drop_fraction=drop_fraction, period_s=period_s, drop_s=drop_s)


# --- Synchronised pulses -----------------------------------------------------


@pytest.mark.req("REQ-SBX-01")
def test_pulse_energy_and_peak_match_definition():
    profile = PulseLoad(peak_w=250_000.0, period_s=120.0, pulse_s=10.0)
    step_s, duration_s = 1.0, 5 * 120.0
    samples = _samples(profile, step_s, duration_s)
    expected_energy = 5 * 250_000.0 * 10.0  # five pulses of 10 s each
    assert _energy(samples, step_s) == pytest.approx(expected_energy, rel=1e-12)
    assert max(samples) == pytest.approx(250_000.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_pulse_is_on_only_during_its_window():
    profile = PulseLoad(peak_w=250_000.0, period_s=120.0, pulse_s=10.0)
    assert profile(0.0) == pytest.approx(250_000.0, rel=1e-12)
    assert profile(9.0) == pytest.approx(250_000.0, rel=1e-12)
    assert profile(10.0) == pytest.approx(0.0, rel=1e-12)
    assert profile(119.0) == pytest.approx(0.0, rel=1e-12)
    assert profile(120.0) == pytest.approx(250_000.0, rel=1e-12)  # next pulse


@pytest.mark.parametrize(
    ("peak_w", "period_s", "pulse_s"),
    [
        (-1.0, 120.0, 10.0),  # negative amplitude
        (0.0, 120.0, 10.0),  # zero amplitude
        (250_000.0, 0.0, 10.0),  # zero period
        (250_000.0, -120.0, 10.0),  # negative period
        (250_000.0, 120.0, 0.0),  # zero pulse width
        (250_000.0, 120.0, 120.0),  # pulse covers the whole period
        (250_000.0, 120.0, 130.0),  # pulse longer than the period
        (250_000.0, float("nan"), 10.0),  # non-finite period
    ],
)
def test_pulse_rejects_invalid_parameters(peak_w, period_s, pulse_s):
    with pytest.raises(ValueError):
        PulseLoad(peak_w=peak_w, period_s=period_s, pulse_s=pulse_s)


# --- Job start and stop ------------------------------------------------------


@pytest.mark.req("REQ-SBX-01")
def test_job_energy_and_peak_match_definition():
    profile = JobLoad(peak_w=400_000.0, start_s=100.0, stop_s=700.0)
    step_s, duration_s = 1.0, 1000.0
    samples = _samples(profile, step_s, duration_s)
    assert _energy(samples, step_s) == pytest.approx(400_000.0 * 600.0, rel=1e-12)
    assert max(samples) == pytest.approx(400_000.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_job_is_on_only_between_start_and_stop():
    profile = JobLoad(peak_w=400_000.0, start_s=100.0, stop_s=700.0)
    assert profile(0.0) == pytest.approx(0.0, rel=1e-12)
    assert profile(99.0) == pytest.approx(0.0, rel=1e-12)
    assert profile(100.0) == pytest.approx(400_000.0, rel=1e-12)
    assert profile(699.0) == pytest.approx(400_000.0, rel=1e-12)
    assert profile(700.0) == pytest.approx(0.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_job_horizon_ending_mid_job_still_sees_full_peak():
    profile = JobLoad(peak_w=400_000.0, start_s=100.0, stop_s=700.0)
    samples = _samples(profile, 1.0, 300.0)  # horizon ends inside the job
    assert max(samples) == pytest.approx(400_000.0, rel=1e-12)
    assert _energy(samples, 1.0) == pytest.approx(400_000.0 * 200.0, rel=1e-12)


@pytest.mark.parametrize(
    ("peak_w", "start_s", "stop_s"),
    [
        (-1.0, 100.0, 700.0),  # negative amplitude
        (0.0, 100.0, 700.0),  # zero amplitude
        (400_000.0, -1.0, 700.0),  # start before the run begins
        (400_000.0, 700.0, 700.0),  # zero duration
        (400_000.0, 700.0, 100.0),  # stop before start
        (400_000.0, float("nan"), 700.0),  # non-finite start
    ],
)
def test_job_rejects_invalid_parameters(peak_w, start_s, stop_s):
    with pytest.raises(ValueError):
        JobLoad(peak_w=peak_w, start_s=start_s, stop_s=stop_s)


# --- Daily inference curve ---------------------------------------------------


@pytest.mark.req("REQ-SBX-01")
def test_daily_inference_energy_and_peak_match_definition():
    base_w, amplitude_w, period_s = 100_000.0, 150_000.0, 86_400.0
    profile = DailyInferenceLoad(base_w=base_w, amplitude_w=amplitude_w, period_s=period_s)
    step_s, days = 60.0, 2  # 1-minute samples, two whole days
    duration_s = days * period_s
    samples = _samples(profile, step_s, duration_s)
    # Closed-form integral of the raised cosine over whole periods.
    expected_energy = days * (base_w + amplitude_w / 2.0) * period_s
    # The rectangular rule on a smooth periodic curve converges fast; 1e-9
    # relative is the stated tolerance at 1440 samples per period.
    assert _energy(samples, step_s) == pytest.approx(expected_energy, rel=1e-9)
    # The peak sits half a period in, exactly on the sample grid.
    assert max(samples) == pytest.approx(base_w + amplitude_w, rel=1e-9)


@pytest.mark.req("REQ-SBX-01")
def test_daily_inference_starts_at_base_and_peaks_half_a_period_in():
    profile = DailyInferenceLoad(base_w=100_000.0, amplitude_w=150_000.0, period_s=86_400.0)
    assert profile(0.0) == pytest.approx(100_000.0, rel=1e-12)
    assert profile(43_200.0) == pytest.approx(250_000.0, rel=1e-9)
    assert profile(86_400.0) == pytest.approx(100_000.0, rel=1e-12)  # next day begins


@pytest.mark.parametrize(
    ("base_w", "amplitude_w", "period_s"),
    [
        (-1.0, 150_000.0, 86_400.0),  # negative base
        (100_000.0, -1.0, 86_400.0),  # negative amplitude
        (100_000.0, 0.0, 86_400.0),  # zero amplitude: flat, not a curve
        (100_000.0, 150_000.0, 0.0),  # zero period
        (100_000.0, 150_000.0, -86_400.0),  # negative period
        (100_000.0, float("nan"), 86_400.0),  # non-finite amplitude
    ],
)
def test_daily_inference_rejects_invalid_parameters(base_w, amplitude_w, period_s):
    with pytest.raises(ValueError):
        DailyInferenceLoad(base_w=base_w, amplitude_w=amplitude_w, period_s=period_s)


# --- Demand peak -------------------------------------------------------------


@pytest.mark.req("REQ-SBX-01")
def test_demand_peak_energy_and_peak_match_definition():
    profile = DemandPeakLoad(base_w=1_000.0, peak_w=5_000.0, at_s=100.0, peak_s=50.0)
    step_s, duration_s = 1.0, 1_000.0
    samples = _samples(profile, step_s, duration_s)
    expected_energy = 1_000.0 * duration_s + (5_000.0 - 1_000.0) * 50.0
    assert _energy(samples, step_s) == pytest.approx(expected_energy, rel=1e-12)
    assert max(samples) == pytest.approx(5_000.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_demand_peak_is_base_outside_its_window():
    profile = DemandPeakLoad(base_w=1_000.0, peak_w=5_000.0, at_s=100.0, peak_s=50.0)
    assert profile(0.0) == pytest.approx(1_000.0, rel=1e-12)
    assert profile(99.0) == pytest.approx(1_000.0, rel=1e-12)
    assert profile(100.0) == pytest.approx(5_000.0, rel=1e-12)
    assert profile(149.0) == pytest.approx(5_000.0, rel=1e-12)
    assert profile(150.0) == pytest.approx(1_000.0, rel=1e-12)


@pytest.mark.req("REQ-SBX-01")
def test_demand_peak_horizon_before_the_peak_sees_only_base():
    profile = DemandPeakLoad(base_w=1_000.0, peak_w=5_000.0, at_s=100.0, peak_s=50.0)
    samples = _samples(profile, 1.0, 80.0)  # horizon ends before the peak
    assert max(samples) == pytest.approx(1_000.0, rel=1e-12)
    assert _energy(samples, 1.0) == pytest.approx(1_000.0 * 80.0, rel=1e-12)


@pytest.mark.parametrize(
    ("base_w", "peak_w", "at_s", "peak_s"),
    [
        (-1.0, 5_000.0, 100.0, 50.0),  # negative base
        (1_000.0, -5_000.0, 100.0, 50.0),  # negative peak amplitude
        (1_000.0, 1_000.0, 100.0, 50.0),  # peak not above base: no peak at all
        (1_000.0, 5_000.0, -1.0, 50.0),  # peak before the run begins
        (1_000.0, 5_000.0, 100.0, 0.0),  # zero peak duration
        (1_000.0, 5_000.0, 100.0, -50.0),  # negative peak duration
        (1_000.0, float("nan"), 100.0, 50.0),  # non-finite peak
    ],
)
def test_demand_peak_rejects_invalid_parameters(base_w, peak_w, at_s, peak_s):
    with pytest.raises(ValueError):
        DemandPeakLoad(base_w=base_w, peak_w=peak_w, at_s=at_s, peak_s=peak_s)


# --- The registry: name to profile ------------------------------------------


@pytest.mark.req("REQ-SBX-01")
@pytest.mark.parametrize(
    ("name", "cls"),
    [
        ("gpu_checkpoint", CheckpointLoad),
        ("pulse", PulseLoad),
        ("job", JobLoad),
        ("daily_inference", DailyInferenceLoad),
        ("demand_peak", DemandPeakLoad),
    ],
)
def test_registry_builds_each_profile_by_name(name, cls):
    assert isinstance(create_load_profile(name), cls)


def test_unknown_profile_name_is_rejected():
    with pytest.raises(UnknownLoadProfileError, match="unknown load profile"):
        create_load_profile("no_such_profile")
    assert "no_such_profile" not in known_load_profiles()


def test_registry_names_are_sorted_and_stable():
    assert known_load_profiles() == sorted(known_load_profiles())


def test_registry_rejects_non_positive_parameters_through_the_factory():
    with pytest.raises(ValueError, match="peak_w"):
        create_load_profile("gpu_checkpoint", peak_w=-1.0)


# --- The runner seam: profiles drive a plant, deterministically --------------


@pytest.mark.req("REQ-SBX-01")
def test_input_spy_satisfies_the_plant_protocol():
    assert isinstance(InputSpyPlant(), Plant)


@pytest.mark.req("REQ-SBX-01")
def test_profile_drives_the_runner_as_an_input_profile():
    profile = PulseLoad(peak_w=2_000.0, period_s=10.0, pulse_s=2.0)
    config = RunConfig(step_s=1.0, duration_s=30.0, seed=7)
    spy = InputSpyPlant()
    FixedStepRunner(spy, config, as_input_profile(profile)).run()
    # The runner feeds the profile's power at each step start; the series
    # the plant received is the profile sampled on the step grid.
    expected = _samples(profile, config.step_s, config.duration_s)
    assert spy.received == [{"heating_power": p} for p in expected]


@pytest.mark.req("REQ-SBX-01")
def test_two_runs_with_one_seed_and_one_profile_are_identical():
    profile = DailyInferenceLoad(base_w=100.0, amplitude_w=900.0, period_s=3600.0)
    config = RunConfig(step_s=0.5, duration_s=7200.0, seed=11)
    first = FixedStepRunner(HeatedMassPlant(), config, as_input_profile(profile)).run()
    np.random.seed(1234)  # ambient global state must have no influence
    second = FixedStepRunner(HeatedMassPlant(), config, as_input_profile(profile)).run()
    assert first.to_json() == second.to_json()
