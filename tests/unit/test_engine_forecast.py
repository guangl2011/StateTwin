"""Forecast for an assumed load (I04-5).

Spec section 5.3, last stage: "Forecast for an assumed load". The forecast
propagates a filtered posterior through the pack's predict model with the
measurement updates switched off, so the uncertainty ranges grow with time
instead of being corrected away — the "done when" of initiative I04-5. It
answers "where would the equipment drift to if the load went like this",
never "where will it be": the load is an assumption, and its own
uncertainty is stated and propagated, not hidden.

Truth comes from the I02 plants — written independently of the estimator
models (AGENTS.md rule 4) — and, for the nonlinear case, from the I03-1
PyBaMM battery plant.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

from statetwin.engine.forecast import forecast
from statetwin.engine.ukf import UnscentedKalmanFilter, pack_callables
from statetwin.sandbox.loads.profiles import JobLoad, PulseLoad, as_input_profile
from statetwin.sandbox.plants import HeatedMassPlant
from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

# The example pack's stated assumptions (tests/contract/heated_mass_pack.py):
# a steel block under free convection at a 293.15 K ambient.
C_THERMAL = 800.0  # J/K
H_A = 50.0  # W/K
T_AMBIENT = 293.15  # K


def heated_mass_predict(x: np.ndarray, u: np.ndarray, dt: float) -> np.ndarray:
    """The example pack's step, inline: dT/dt = (q - hA (T - Tamb)) / C."""
    temperature, power = x[0], u[0]
    return np.array([temperature + (power - H_A * (temperature - T_AMBIENT)) / C_THERMAL * dt])


def heated_mass_measure(x: np.ndarray, u: np.ndarray) -> np.ndarray:
    """The lump model's one sensor: surface temperature equals core."""
    return np.array([x[0]])


def filtered_heated_mass(
    steps: int, dt: float, seed: int
) -> tuple[UnscentedKalmanFilter, HeatedMassPlant, np.ndarray]:
    """Filter the example pack through a pulsed-load history on the plant.

    Returns the filter, the plant still holding its true state, and the
    last truth value. The plant provides the measurements; the estimator
    never reads plant internals.
    """
    plant = HeatedMassPlant()
    history = PulseLoad(peak_w=1200.0, period_s=120.0, pulse_s=30.0)
    meas_sigma = 0.5  # K, assumption: same order as the UKF tests'
    rng = np.random.default_rng(seed)
    f = UnscentedKalmanFilter(
        names=["surface_temperature"],
        initial_mean=[293.15],
        initial_cov=[[1.0]],
        process_noise=[[1e-4]],
        measurement_noise=[[meas_sigma**2]],
        predict=heated_mass_predict,
        measure=heated_mass_measure,
    )
    truth = 293.15
    for k in range(steps):
        power = history(k * dt)
        plant.step({"heating_power": power}, dt)
        truth = plant.state()["core_temperature"]
        y = np.array([truth + meas_sigma * rng.normal()])
        f.step(np.array([power]), dt=dt, measurement=y)
    return f, plant, np.array([truth])


# --- The done-when: ranges grow with time -----------------------------------


@pytest.mark.parametrize(
    ("process_noise", "input_uncertainty", "initial_cov"),
    [
        (None, {"heating_power": 100.0}, [[0.04]]),  # the load assumption is unsure
        ([[0.001]], None, [[1e-4]]),  # the state itself wanders
    ],
)
@pytest.mark.req("REQ-ENG-01")
def test_forecast_ranges_grow_with_time(process_noise, input_uncertainty, initial_cov):
    """Uncertainty grows with forecast time, from either stated source.

    Initial covariances sit below the model's steady-state spread, so the
    growth is monotone over the horizon (above it, an honest forecast
    narrows toward the same steady state — a stable system forgets).
    """
    fc = forecast(
        names=["surface_temperature"],
        mean=[350.0],
        cov=initial_cov,
        predict=heated_mass_predict,
        load=lambda t: {"heating_power": 0.0},
        input_names=("heating_power",),
        horizon_s=40.0,
        step_s=2.0,
        process_noise=process_noise,
        input_uncertainty=input_uncertainty,
    )
    stds = [step.distribution.std[0] for step in fc.steps]
    assert len(stds) == 20
    assert all(later > earlier for earlier, later in zip(stds, stds[1:], strict=False))
    assert stds[-1] > stds[0] * 1.2


# --- Tested against the simulated truth -------------------------------------


@pytest.mark.req("REQ-ENG-01")
def test_forecast_tracks_the_simulated_heated_mass_truth():
    """After a filtered history, the forecast follows the plant's truth.

    The plant keeps simulating under the assumed load; the forecast never
    sees the plant — only the posterior and the assumption — so agreement
    is evidence, not circularity.
    """
    dt = 2.0
    f, plant, _ = filtered_heated_mass(steps=150, dt=dt, seed=11)
    assert abs(f.mean[0] - plant.state()["core_temperature"]) < 1.0  # tracked the history

    assumed = as_input_profile(JobLoad(peak_w=600.0, start_s=0.0, stop_s=3600.0), "heating_power")
    fc = forecast(
        names=f.names,
        mean=f.mean,
        cov=f.covariance,
        predict=heated_mass_predict,
        load=assumed,
        input_names=("heating_power",),
        horizon_s=60.0,
        step_s=dt,
        process_noise=[[1e-4]],
        input_uncertainty={"heating_power": 50.0},
    )

    errors, truths = [], []
    for step in fc.steps:
        plant.step({"heating_power": 600.0}, dt)
        truths.append(plant.state()["core_temperature"])
        errors.append(step.distribution.mean[0] - truths[-1])

    rmse = float(np.sqrt(np.mean(np.square(errors))))
    assert rmse < 0.5  # K; the assumed load is the exact one the plant sees
    last = fc.steps[-1]
    band = 1.645 * last.distribution.std[0]  # the 90% range
    assert abs(last.distribution.mean[0] - truths[-1]) <= band
    assert last.distribution.std[0] > 0.0


@pytest.mark.req("REQ-ENG-01")
def test_forecast_mean_matches_the_closed_form_solution():
    """With no stated uncertainty the forecast is the analytical solution.

    Physics anchor (TEST_PLAN section 2): the pack's step is the Euler
    update of the lump model, whose exact discrete solution is
    T(k·dt) - T_ss = (1 - hA·dt/C)^k · (T0 - T_ss) — compared to machine
    precision, not to a trend.
    """
    power = 500.0
    step_s = 4.0
    t_ss = T_AMBIENT + power / H_A
    per_step = 1.0 - H_A * step_s / C_THERMAL
    fc = forecast(
        names=["surface_temperature"],
        mean=[350.0],
        cov=[[0.01]],
        predict=heated_mass_predict,
        load=lambda t: {"heating_power": power},
        input_names=("heating_power",),
        horizon_s=32.0,
        step_s=4.0,
    )
    for k, step in enumerate(fc.steps, start=1):
        expected = t_ss + per_step**k * (350.0 - t_ss)
        assert step.time_s == k * step_s
        assert step.distribution.mean[0] == pytest.approx(expected, rel=1e-12)
        # The state spread contracts by |per_step| = 0.75 per step under the
        # stable dynamics — an exact assumption with no process noise adds
        # nothing, so the honest range narrows. (The quadrature's absolute
        # round-off floor ~1e-11 matters once 0.75^k has shrunk the value;
        # rel=1e-6 still pins the contraction law.)
        assert step.distribution.std[0] == pytest.approx(0.1 * 0.75**k, rel=1e-6, abs=1e-11)


# --- The assumed load is the I02 profiles' seam ------------------------------


@pytest.mark.req("REQ-ENG-01")
def test_assumed_load_is_sampled_at_step_starts():
    """The profile is asked once per step, at the step's start time.

    The same convention the runner uses to feed plants
    (`as_input_profile`'s contract), so a scenario's load definition is
    the forecast's assumption without translation.
    """
    calls: list[float] = []

    def load(t_s: float) -> dict[str, float]:
        calls.append(t_s)
        return {"heating_power": 0.0}

    fc = forecast(
        names=["surface_temperature"],
        mean=[300.0],
        cov=[[0.01]],
        predict=heated_mass_predict,
        load=load,
        input_names=("heating_power",),
        horizon_s=10.0,
        step_s=2.0,
    )
    assert calls == [0.0, 2.0, 4.0, 6.0, 8.0]
    assert [step.time_s for step in fc.steps] == [2.0, 4.0, 6.0, 8.0, 10.0]
    # Each step records the assumption it ran on.
    assert all(step.inputs == {"heating_power": 0.0} for step in fc.steps)


# --- Purity and determinism ---------------------------------------------------


@pytest.mark.req("REQ-ENG-07")
def test_forecast_is_deterministic_and_does_not_mutate_its_inputs():
    """Same arguments, identical arrays; the posterior is left untouched.

    Runs on the bess pack's nonlinear predict model so the determinism
    claim covers the unscented path, not just the linear one.
    """
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    p = pack.parameter_vector()
    (predict, _) = pack_callables(pack, p)
    mean0, cov0 = np.array([0.5, 0.0, 298.15, 298.15]), np.diag([0.04, 0.04, 25.0, 4.0])
    kwargs: dict = dict(
        names=list(pack.observable_states()),
        mean=mean0,
        cov=cov0,
        predict=predict,
        load=lambda t: {"current": 10.0, "ambient_temperature": 298.15},
        input_names=("current", "ambient_temperature"),
        horizon_s=50.0,
        step_s=5.0,
        process_noise=np.diag([1e-6, 1e-3, 1e-3, 1e-2]),
        input_uncertainty={"current": 0.5},
    )
    first, second = forecast(**kwargs), forecast(**kwargs)
    for a, b in zip(first.steps, second.steps, strict=True):
        np.testing.assert_array_equal(a.distribution.mean, b.distribution.mean)
        np.testing.assert_array_equal(a.distribution.std, b.distribution.std)
    np.testing.assert_array_equal(mean0, np.array([0.5, 0.0, 298.15, 298.15]))
    np.testing.assert_array_equal(cov0, np.diag([0.04, 0.04, 25.0, 4.0]))


# --- The nonlinear case, against the PyBaMM plant -----------------------------


@dataclass
class BatteryNoise:
    """One-sigma noises, the UKF tests' values (stated assumptions)."""

    process: np.ndarray = field(default_factory=lambda: np.array([1e-6, 1e-3, 1e-3, 1e-2]))
    voltage: float = 0.02  # V
    temperature: float = 0.5  # K


pybamm = pytest.importorskip(
    "pybamm",
    reason=(
        "pybamm is the optional [sandbox] extra (REQ-SBX-10 battery plant); "
        "install with `pip install -e '.[dev,sandbox]'`"
    ),
)


@pytest.mark.req("REQ-ENG-01")
def test_forecast_tracks_the_pybamm_battery_truth():
    """The forecast follows the I03-1 plant's nonlinear truth.

    History: the UKF tracks the plant through ±2 A pulses exactly as in
    `test_engine_ukf.py`. Forecast: an assumed steady 2 A discharge with a
    stated 0.5 A uncertainty. The pack's linear OCV cannot reproduce the
    LFP curve, so SOC is not gated (the initiative's expected-difficulty
    note); the thermal states are gated.
    """
    from statetwin.sandbox.plants import create_plant

    plant = create_plant("battery", initial_soc=0.5)
    plant.reset(np.random.default_rng(0))
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=2.3 * 3600.0))
    p = pack.parameter_vector()
    noise = BatteryNoise()
    rng = np.random.default_rng(5)
    dt = 5.0
    predict_fn, measure_fn = pack_callables(pack, p, sensor_channels=(0, 1))
    f = UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=np.array([0.5, 0.0, 298.15, 298.15]),
        initial_cov=np.diag([0.04, 0.04, 25.0, 4.0]),
        process_noise=np.diag(noise.process),
        measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
        predict=predict_fn,
        measure=measure_fn,
    )
    for k in range(200):
        current = 2.0 * (1.0 if k % 40 < 20 else -1.0)
        u = np.array([current, 298.15])
        plant.step({"current": current, "ambient_temperature": 298.15}, dt)
        y = np.array(
            [
                plant.outputs()["terminal_voltage"] + noise.voltage * rng.normal(),
                plant.outputs()["surface_temperature"] + noise.temperature * rng.normal(),
            ]
        )
        f.step(u, dt=dt, measurement=y)

    fc = forecast(
        names=f.names,
        mean=f.mean,
        cov=f.covariance,
        predict=predict_fn,
        load=lambda t: {"current": 2.0, "ambient_temperature": 298.15},
        input_names=("current", "ambient_temperature"),
        horizon_s=120.0,
        step_s=dt,
        process_noise=np.diag(noise.process),
        input_uncertainty={"current": 0.5},
    )

    ts_errors, ts_truths = [], []
    for step in fc.steps:
        plant.step({"current": 2.0, "ambient_temperature": 298.15}, dt)
        ts_true = plant.outputs()["surface_temperature"]
        ts_truths.append(ts_true)
        ts_errors.append(step.distribution.mean[3] - ts_true)

    assert np.sqrt(np.mean(np.square(ts_errors))) < 2.0  # K, the UKF tests' gate
    for step, ts_true in zip(fc.steps, ts_truths, strict=True):
        band = 3.0 * step.distribution.std[3]
        assert abs(step.distribution.mean[3] - ts_true) <= band
    # The SOC range is wide and stays finite: honest, not confident (AGENTS.md).
    assert 0.0 < fc.steps[-1].distribution.std[0] < np.inf


# --- Refusals: bad assumptions are errors, not forecasts ----------------------


def make(**overrides: object) -> object:
    """A forecast call with valid defaults, overridden per test."""
    kwargs: dict = dict(
        names=["surface_temperature"],
        mean=[300.0],
        cov=[[0.01]],
        predict=heated_mass_predict,
        load=lambda t: {"heating_power": 0.0},
        input_names=("heating_power",),
        horizon_s=10.0,
        step_s=2.0,
    )
    kwargs.update(overrides)
    return forecast(**kwargs)


def test_missing_assumed_input_is_an_error():
    with pytest.raises(ValueError, match="heating_power"):
        make(load=lambda t: {"power": 0.0})


def test_non_finite_assumed_input_is_an_error():
    with pytest.raises(ValueError, match="finite"):
        make(load=lambda t: {"heating_power": float("nan")})


def test_horizon_must_be_a_whole_number_of_steps():
    with pytest.raises(ValueError, match="whole number"):
        make(horizon_s=11.0, step_s=2.0)


@pytest.mark.parametrize(("horizon_s", "step_s"), [(0.0, 2.0), (10.0, 0.0), (-5.0, 2.0)])
def test_non_positive_horizon_or_step_is_an_error(horizon_s, step_s):
    with pytest.raises(ValueError):
        make(horizon_s=horizon_s, step_s=step_s)


def test_unknown_input_uncertainty_key_is_an_error():
    with pytest.raises(ValueError, match="ambient"):
        make(input_uncertainty={"ambient_temperature": 1.0})


def test_negative_input_uncertainty_is_an_error():
    with pytest.raises(ValueError, match="uncertainty"):
        make(input_uncertainty={"heating_power": -1.0})


def test_mismatched_process_noise_shape_is_an_error():
    with pytest.raises(ValueError, match="process_noise"):
        make(process_noise=[[1e-4, 0.0]])


def test_empty_input_names_is_an_error():
    with pytest.raises(ValueError, match="input_names"):
        make(input_names=())
