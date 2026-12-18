"""The thermopulse-dynamic reference system and its scenarios (I05-4).

The merged reference system (docs/SANDBOX.md section 5): a reciprocating-
engine genset (I05-2) and the PyBaMM LFP cell (I03-1) share one electrical
bus (I05-1) serving a GPU load. Like the battery-only system (I03-7), the
system is data, not code (REQ-SBX-06): one topology YAML plus development
and regression scenarios under `src/statetwin/sandbox/scenarios/`. These
tests run the checked-in files themselves.

Scenario glue (this file, the I03-7 pattern): the I02-5 load profiles
produce watts. The demand feeds the bus's `p_load` directly. The battery's
stated bus power (its scenario `battery_power` profile, discharge positive)
converts to the cell's current at the 3.2 V nameplate nominal voltage —
the I03-7 convention: nameplate data, the one thing the simulator and the
estimator pack share. The engine is commanded with the demand net of the
battery's power (the genset carries what the buffer does not); its actual
delivered power reaches the bus through the topology's connection. Any
transient mismatch between the two sources and the demand is reported by
the bus as `p_unmet`/`p_surplus` — never silently clipped.

From load to margin (the task's done-when): each device's estimator pack
runs over the merged run's measurements through the I04 engine (UKF), and
the I04-7 margin engine assesses the distance to the pack's limits from
the estimate. The engine never sees truth — only the plant's observable
outputs (AGENTS.md rule 4); truth is read solely to pair physics checks
after the fact.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pytest

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Interval,
    Measurement,
    MeasurementFrame,
    Quality,
    StateDistribution,
    Validity,
)
from statetwin.engine import (
    Forecast,
    ForecastStep,
    UnscentedKalmanFilter,
    ValidityPolicy,
    guarded_step,
    pack_callables,
)
from statetwin.engine import forecast as engine_forecast
from statetwin.evaluation.holdout import bess_wiring
from statetwin.margin.engine import assess_margin
from statetwin.sandbox.loads import create_load_profile
from statetwin.sandbox.runner import FixedStepRunner
from statetwin.sandbox.topology import load_scenario, load_topology
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.gen import GeneratorEstimatorPack

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "src" / "statetwin" / "sandbox" / "scenarios"
THERMOPULSE_YAML = SCENARIOS_DIR / "thermopulse-dynamic.yaml"
DEV_DIR = SCENARIOS_DIR / "dev"
REGRESSION_DIR = SCENARIOS_DIR / "regression"

# Nameplate data shared with the estimator packs (AGENTS.md rule 4): the
# cell's nominal voltage for the W->A conversion (twinpacks/bess), the
# genset's rated frequency and real power (twinpacks/gen, datasheet
# EM0777-01).
NOMINAL_VOLTAGE_V = 3.2
F_RATED_HZ = 50.0
P_RATED_W = 1.0e6
OMEGA_RATED = 1500.0 * 2.0 * np.pi / 60.0

# The cell's nameplate capacity (Prada2013, shared with the pack): the
# coulomb-counting expectation for the scenario's stated battery duty.
CAPACITY_AH = 2.3

AMBIENT_K = 298.15

# One-sided 90% quantile: the same unfavourable bound the margin engine
# uses, so the test's intervals are the kind it is meant to judge.
_Z90 = 1.6448536269514722

# ISO 8528-5:2018 class G2 figures (acceptance/metrics.yaml, the I05-2
# plant's cited reference): the steady-state frequency band and the
# load-increase dip and recovery limits, reused here unchanged.
G2_STEADY_FREQUENCY_BAND = 0.015
G2_FREQUENCY_DIP = 0.10
G2_FREQUENCY_RECOVERY_S = 5.0
G2_RECOVERY_BAND = 0.02

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)

pybamm_installed = find_spec("pybamm") is not None
requires_pybamm = pytest.mark.skipif(
    not pybamm_installed,
    reason="pybamm is the optional [sandbox] extra; install with pip install -e '.[dev,sandbox]'",
)


# --- Scenario glue -----------------------------------------------------------


def _system_inputs(spec) -> Callable[[float], dict[str, float]]:
    """Turn a scenario's `load`, `battery_power` and `ambient` sections
    into the merged system's external inputs.

    The demand (watts) feeds `bus.p_load`. The battery's stated bus power
    (watts, discharge positive) feeds `bus.p_battery` and converts to the
    cell's current at the nameplate nominal voltage. The engine is
    commanded with the demand net of the battery's power.
    """
    load = dict(spec.extra["load"])
    profile_name = load.pop("profile")
    load_profile = create_load_profile(profile_name, **load)

    batt = dict(spec.extra["battery_power"])
    batt_name = batt.pop("profile")
    batt_profile = create_load_profile(batt_name, **batt)

    ambient = dict(spec.extra.get("ambient", {}))
    ambient_k = float(ambient.get("kelvin", AMBIENT_K))
    # Both packs declare the same tested ambient range; a scenario beyond
    # it is a scenario error, not a run.
    if not 233.15 <= ambient_k <= 323.15:
        raise ValueError(
            f"ambient {ambient_k} K is outside the packs' tested range 233.15-323.15 K"
        )

    def inputs(t_s: float) -> dict[str, float]:
        p_load = float(load_profile(t_s))
        p_batt = float(batt_profile(t_s))
        return {
            "bus.p_load": p_load,
            "bus.p_battery": p_batt,
            "generator.p_load": max(0.0, p_load - p_batt),
            "battery.current": p_batt / NOMINAL_VOLTAGE_V,
            "battery.ambient_temperature": ambient_k,
        }

    return inputs


def _run_scenario(path: Path, seed: int = 0):
    spec = load_scenario(path, seed=seed)
    system = spec.build_system()
    runner = FixedStepRunner(system, spec.run_config(), inputs=_system_inputs(spec))
    return runner.run(), _system_inputs(spec)


# The datasheet's own fuel points (EM0777-01, cited by twinpacks/gen and
# the I05-2 plant): genset output load fraction vs fuel power. The glue
# assumes the governor holds the steady-state fuel for the load — the
# assumption ramp_limits.py states. The plant's actual fuel differs by its
# own stated friction assumption; that mismatch is model mismatch the
# filter absorbs (the shaft speed is a direct sensor).
_LOAD_FRACTIONS = (0.0, 0.25, 0.50, 0.75, 1.00)
_FUEL_L_PER_H = (0.0, 74.0, 126.7, 183.0, 249.0)
_FUEL_POWER_W = tuple(litres * 0.850 * 42.780e6 / 3600.0 for litres in _FUEL_L_PER_H)


def _datasheet_fuel_w(load_w: float) -> float:
    """Fuel power the datasheet's points assign to a genset load (pure)."""
    return float(np.interp(load_w / P_RATED_W, _LOAD_FRACTIONS, _FUEL_POWER_W))


# --- Estimator glue: the I04 engine over the merged run ----------------------


def _generator_asset() -> Asset:
    return Asset(
        asset_id="tp-generator",
        device_type="generator",
        nameplate={"rated_power_W": P_RATED_W, "rated_speed_rpm": 1500.0},
        twinpack="generator-estimator@0.1.0",
        bindings={"shaft_speed": "scenario", "exhaust_temperature": "scenario"},
    )


def _battery_asset() -> Asset:
    return Asset(
        asset_id="tp-battery",
        device_type="battery",
        nameplate={},
        twinpack="battery-estimator@0.1.0",
        bindings={"terminal_voltage": "scenario", "surface_temperature": "scenario"},
    )


def _generator_settings() -> tuple[dict[str, float], dict[str, float]]:
    """Assumed filter tuning for the generator chain (not an acceptance
    target): process standard deviations are per-step model-mismatch
    allowances; the measurement standard deviations reuse the pack's own
    stated speed-sensor band (1 % of rated, initial_state) and an assumed
    1 K thermocouple noise."""
    process = {"omega": 1.0, "pr_im": 0.2, "T_exh": 5.0, "T_sens": 1.0}
    measurement = {"shaft_speed_ratio": 0.01, "exhaust_temperature": 1.0}
    return process, measurement


def _generator_initial(frame: MeasurementFrame) -> StateDistribution:
    """The generator filter's honest start.

    The pack's initial_state states the measured speed ratio (1 % band)
    and the lagged exhaust temperature (25 K band). The full filter-state
    layout x = [omega, pr_im, T_exh, T_sens] adds the unmeasured boost
    ratio (no sensor; a wide assumed band around the no-load ratio 1.0)
    and the sensor state (the thermocouple reads the gas).
    """
    ratio = next(m.value for m in frame.measurements if m.variable == "shaft_speed_ratio")
    exhaust = next(m.value for m in frame.measurements if m.variable == "exhaust_temperature")
    return StateDistribution(
        names=["omega", "pr_im", "T_exh", "T_sens"],
        mean=[ratio * OMEGA_RATED, 1.0, exhaust, exhaust],
        std=[0.01 * OMEGA_RATED, 0.3, 25.0, 1.0],
    )


def _battery_initial(pack: BatteryEstimatorPack, frame: MeasurementFrame) -> StateDistribution:
    """The battery filter's honest start, widened to the pack's state
    layout with the holdout wiring's stated priors (one source of tuning)."""
    wiring = bess_wiring()
    base = pack.initial_state(frame)
    given_mean = dict(zip(base.names, (float(v) for v in base.mean), strict=False))
    given_std = dict(zip(base.names, (float(v) for v in base.std), strict=False))
    surface = next(m.value for m in frame.measurements if m.variable == "surface_temperature")
    names: list[str] = []
    mean: list[float] = []
    std: list[float] = []
    for state_name in wiring.state_names:
        if state_name in given_mean:
            mean.append(given_mean[state_name])
            std.append(given_std[state_name])
        else:
            prior = wiring.priors[state_name]
            # mean=None centres the prior on the surface measurement —
            # the one quantity every pack start actually senses.
            mean.append(prior.mean if prior.mean is not None else surface)
            std.append(prior.std)
        names.append(state_name)
    return StateDistribution(names=names, mean=mean, std=std)


def _filter_over_run(
    pack,
    result,
    *,
    state_names: tuple[str, ...],
    initial: StateDistribution,
    sensor_channels: tuple[int, ...],
    process_std: dict[str, float],
    measurement_std: dict[str, float],
    inputs_fn: Callable[[float], dict[str, float]],
    u_of_inputs: Callable[[dict[str, float]], tuple[np.ndarray, dict[str, float]]],
    sensor_of_output: dict[str, Callable[[dict[str, float]], float]],
):
    """Run the I04 engine over one merged-system run's measurements.

    The filter sees only the plant's observable outputs (converted to the
    pack's sensor channels); the inputs u are the scenario's known command
    values, sampled at the step start (the runner's own convention). Truth
    is never read here. Returns the filter and the per-step
    (distribution, verdict) pairs.
    """
    observable = list(pack.observable_states())
    sensor_names = [observable[c] for c in sensor_channels]
    parameters = np.array([p.value for p in pack.parameters().values()], dtype=float)
    predict, measure = pack_callables(pack, parameters, sensor_channels=list(sensor_channels))
    policy = ValidityPolicy(input_ranges=pack.domain().input_ranges)
    filt = UnscentedKalmanFilter(
        names=list(state_names),
        initial_mean=np.asarray(initial.mean, dtype=float),
        initial_cov=np.diag(np.asarray(initial.std, dtype=float) ** 2),
        process_noise=np.diag([process_std[name] ** 2 for name in state_names]),
        measurement_noise=np.diag([measurement_std[name] ** 2 for name in sensor_names]),
        predict=predict,
        measure=measure,
    )

    steps: list[tuple[float, StateDistribution | None, object]] = []
    for i in range(1, len(result.times)):
        t_s = result.times[i]
        outputs = result.outputs[i]
        sensor_values = np.array([sensor_of_output[name](outputs) for name in sensor_names])
        u_vector, values = u_of_inputs(inputs_fn(result.times[i - 1]))
        distribution, verdict = guarded_step(
            filt,
            u=u_vector,
            dt=1.0,
            measurement=sensor_values,
            policy=policy,
            inputs=values,
        )
        steps.append((t_s, distribution, verdict))
    return filt, steps


def _make_estimate(
    *,
    asset: Asset,
    variable: str,
    unit: str,
    mean: float,
    std: float,
    t_s: float,
    step_s: float,
    pack,
    validity: Validity,
) -> Estimate:
    timestamp = _EPOCH + timedelta(seconds=t_s)
    return Estimate(
        asset_id=asset.asset_id,
        variable=variable,
        value=float(mean),
        unit=unit,
        interval_90=Interval(lower=mean - _Z90 * std, upper=mean + _Z90 * std),
        validity=validity,
        reason="",
        timestamp=timestamp,
        expires_at=timestamp + timedelta(seconds=step_s),
        model_version=pack.info.version,
        evidence_level=pack.info.evidence_level,
        data_window=DataWindow(start=_EPOCH, end=timestamp),
    )


def _limits_in_unit(pack, asset: Asset, unit: str):
    """The pack's limits in one unit: the margin engine refuses to compare
    across units, so a margin is assessed against the matching subset."""
    return [limit for limit in pack.limits(asset) if limit.unit == unit]


# --- The reference system is data (REQ-SBX-06) -------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-06")
def test_thermopulse_topology_loads_from_yaml():
    spec = load_topology(THERMOPULSE_YAML)
    assert spec.id == "thermopulse-dynamic"
    system = spec.build_system()
    # Definition order: the engine, the cell, the bus between them.
    assert system.plant_aliases == ("generator", "battery", "bus")
    assert len(system.connections) == 1
    system.reset(np.random.default_rng(0))
    outputs = system.outputs()
    # The engine's delivered power reaches the bus; the bus reports the
    # dispatch; the cell reports its electrochemistry.
    assert "generator.p_generator" in outputs
    assert "bus.p_delivered" in outputs
    assert "battery.terminal_voltage" in outputs


# --- The development scenarios -----------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-08")
def test_dev_baseline_runs_one_hour_and_serves_the_load():
    result, _ = _run_scenario(DEV_DIR / "thermopulse-baseline.yaml")
    assert len(result.times) == 3601

    # The charge balance through the merged system: the cell's coulomb
    # counter matches the scenario's stated battery duty (1.84 W = C/4 at
    # the 3.2 V nameplate, 10 s of every 120 s -> 300 s on in the hour).
    soc0 = result.states[0]["battery.soc"]
    soc1 = result.states[-1]["battery.soc"]
    expected = 0.575 * 300.0 / (3600.0 * CAPACITY_AH)
    assert soc0 - soc1 == pytest.approx(expected, abs=0.005)

    # The bus served the 300 kW job: the unmet energy stays a small
    # fraction of the delivered energy. The bound is derived, not tuned:
    # the engine's G2 transient (a <= 10 % dip for <= 5 s, cited) touches
    # the supply only at the job's start step, two orders of magnitude
    # below the hour's delivered energy.
    delivered = result.states[-1]["bus.energy_delivered_j"]
    unmet = result.states[-1]["bus.energy_unmet_j"]
    assert delivered == pytest.approx(300_000.0 * 3600.0, rel=0.01)
    assert unmet <= 0.01 * delivered

    # The genset settles inside the published G2 steady-state band
    # (acceptance/metrics.yaml's cited figure) while carrying the job.
    settled = np.array([o["generator.frequency_hz"] for o in result.outputs[-60:]])
    assert np.max(np.abs(settled - F_RATED_HZ)) <= G2_STEADY_FREQUENCY_BAND * F_RATED_HZ


@requires_pybamm
@pytest.mark.req("REQ-SBX-10")
def test_dev_demand_peak_step_stays_inside_the_g2_limits():
    result, _ = _run_scenario(DEV_DIR / "thermopulse-demand-peak.yaml")
    assert len(result.times) == 3601

    times = np.array(result.times)
    frequency = np.array([o["generator.frequency_hz"] for o in result.outputs])
    t_step = 1800.0

    # Pre-step settled frequency, then the transient the 300->600 kW step
    # produces through the bus (the same G2 judgement the I05-2 plant
    # tests make on the bare machine).
    pre = (times >= t_step - 10.0) & (times < t_step)
    f_pre = float(np.mean(frequency[pre]))
    after = times >= t_step
    dip = (f_pre - float(np.min(frequency[after]))) / F_RATED_HZ
    assert dip <= G2_FREQUENCY_DIP, f"frequency dip {dip:.4f}"

    # Recovery: the first time the frequency re-enters the G2 band around
    # the pre-step value (alpha_f = 2 %), within the cited 5 s.
    band = G2_RECOVERY_BAND * F_RATED_HZ
    inside = np.abs(frequency[after] - f_pre) <= band
    first_inside = int(np.argmax(inside))
    recovery = float(times[after][first_inside]) - t_step
    assert recovery <= G2_FREQUENCY_RECOVERY_S, f"frequency recovery {recovery:.2f} s"

    # The bus reported the transient honestly: the demand was served
    # within the derived 1 % bound (see the baseline test).
    delivered = result.states[-1]["bus.energy_delivered_j"]
    unmet = result.states[-1]["bus.energy_unmet_j"]
    assert unmet <= 0.01 * delivered


# --- The bus's conservation identity, from recorded truth (REQ-SBX-08) -------


@pytest.mark.req("REQ-SBX-08")
@requires_pybamm
def test_bus_conservation_identity_holds_at_every_step():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml")

    for i in range(1, len(result.times)):
        dt = result.times[i] - result.times[i - 1]
        # The bus's step i was fed the engine's *previous* output (the
        # zero-order hold at the step boundary) and the glue's inputs at
        # the step start.
        p_gen = result.outputs[i - 1]["generator.p_generator"]
        glue = inputs_fn(result.times[i - 1])
        p_batt = glue["bus.p_battery"]
        p_load = glue["bus.p_load"]
        supply = p_gen + p_batt

        before = result.states[i - 1]
        after = result.states[i]
        expected = {
            "bus.energy_in_j": supply * dt,
            "bus.energy_delivered_j": min(p_load, supply) * dt,
            "bus.energy_unmet_j": max(0.0, p_load - supply) * dt,
            "bus.energy_surplus_j": max(0.0, supply - p_load) * dt,
        }
        for key, want in expected.items():
            got = after[key] - before[key]
            assert got == pytest.approx(want, rel=1e-9, abs=1e-9), (
                f"{key} at step {i}: counter advanced {got:.6g} J, "
                f"port powers account for {want:.6g} J"
            )


# --- The regression mirrors ---------------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-06")
@pytest.mark.parametrize(
    "name",
    ["thermopulse-baseline.yaml", "thermopulse-demand-peak.yaml"],
)
def test_regression_mirrors_are_small_and_fast(name):
    result, _ = _run_scenario(REGRESSION_DIR / name)
    # Ten simulated minutes at 1 s steps.
    assert len(result.times) == 601


@requires_pybamm
@pytest.mark.req("REQ-SBX-01")
def test_same_scenario_and_seed_give_identical_runs():
    first, _ = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml", seed=17)
    second, _ = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml", seed=17)
    assert first.to_json() == second.to_json()


# --- From load to margin, both devices (the task's done-when) -----------------


@requires_pybamm
@pytest.mark.req("REQ-MAR-05")
def test_battery_pack_runs_from_load_to_margin_through_the_bus():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml")
    pack = BatteryEstimatorPack()
    wiring = bess_wiring()

    frame = MeasurementFrame(
        asset_id="tp-battery",
        measurements=[
            Measurement(
                asset_id="tp-battery",
                variable="terminal_voltage",
                value=float(result.outputs[0]["battery.terminal_voltage"]),
                unit="V",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="tp-battery",
                variable="surface_temperature",
                value=float(result.outputs[0]["battery.surface_temperature"]),
                unit="K",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
        ],
    )
    initial = _battery_initial(pack, frame)

    def u_of_inputs(glue: dict[str, float]):
        u = np.array([glue["battery.current"], glue["battery.ambient_temperature"]])
        values = {"current": glue["battery.current"], "ambient_temperature": AMBIENT_K}
        return u, values

    filt, steps = _filter_over_run(
        pack,
        result,
        state_names=wiring.state_names,
        initial=initial,
        sensor_channels=wiring.sensor_channels,
        process_std=dict(wiring.filter_settings.process_std),
        measurement_std=dict(wiring.filter_settings.measurement_std),
        inputs_fn=inputs_fn,
        u_of_inputs=u_of_inputs,
        sensor_of_output={
            "terminal_voltage": lambda o: o["battery.terminal_voltage"],
            "surface_temperature": lambda o: o["battery.surface_temperature"],
        },
    )

    # The chain never abstains: the scenario stays inside the pack's
    # declared domain, so an abstention would be a false one.
    for t_s, distribution, verdict in steps:
        assert distribution is not None, f"the filter diverged at t={t_s}"
        assert verdict.validity is Validity.IN_DOMAIN, f"t={t_s}: {verdict.reason}"

    # The estimate is honest: paired with the plant's truth after the
    # fact (the evaluation harness's own convention — the filter itself
    # never saw it), the final 90 % interval contains the recorded core
    # temperature. At this light duty the core is only weakly observable
    # through the surface sensor, so the posterior is wider than its
    # prior — the filter saying so is correct, not a failure.
    names = list(filt.names)
    i_core = names.index("cell_core_temperature")
    mean = float(filt.mean[i_core])
    std = float(np.sqrt(filt.covariance[i_core, i_core]))
    truth = float(result.states[-1]["battery.core_temperature"])
    assert mean - _Z90 * std <= truth <= mean + _Z90 * std, (
        f"the final 90 % interval [{mean - _Z90 * std:.2f}, "
        f"{mean + _Z90 * std:.2f}] K misses the recorded core temperature "
        f"{truth:.2f} K"
    )

    # Margin: the distance from the unfavourable end of the 90 % range to
    # the pack's core-temperature limit (REQ-MAR-01), flagged not fit to
    # relax any limit at evidence level E1 (REQ-MAR-05).
    estimate = _make_estimate(
        asset=_battery_asset(),
        variable="cell_core_temperature_max",
        unit="K",
        mean=mean,
        std=std,
        t_s=result.times[-1],
        step_s=1.0,
        pack=pack,
        validity=steps[-1][2].validity,
    )
    report = assess_margin(
        estimate=estimate,
        limits=_limits_in_unit(pack, _battery_asset(), "K"),
        now=estimate.timestamp,
        assumed_load="the scenario's 300 kW GPU job and C/4 buffer duty",
    )
    assert report.status == "available"
    assert report.strictest is not None
    assert report.strictest.headroom > 0.0
    assert report.may_relax_limit is False


@requires_pybamm
@pytest.mark.req("REQ-MAR-05")
def test_battery_margin_states_the_assumed_load_on_time_to_limit():
    """REQ-MAR-03: a forecast-based margin states the load it assumed.

    The final battery posterior is propagated 600 s under the assumed
    continuation of the buffer duty (its peak current, held); the core
    temperature stays far below the limit, so the honest time-to-limit is
    "not reached" — None, never a guessed number.
    """
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml")
    pack = BatteryEstimatorPack()
    wiring = bess_wiring()
    frame = MeasurementFrame(
        asset_id="tp-battery",
        measurements=[
            Measurement(
                asset_id="tp-battery",
                variable="terminal_voltage",
                value=float(result.outputs[0]["battery.terminal_voltage"]),
                unit="V",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="tp-battery",
                variable="surface_temperature",
                value=float(result.outputs[0]["battery.surface_temperature"]),
                unit="K",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
        ],
    )

    def u_of_inputs(glue: dict[str, float]):
        u = np.array([glue["battery.current"], glue["battery.ambient_temperature"]])
        values = {"current": glue["battery.current"], "ambient_temperature": AMBIENT_K}
        return u, values

    filt, steps = _filter_over_run(
        pack,
        result,
        state_names=wiring.state_names,
        initial=_battery_initial(pack, frame),
        sensor_channels=wiring.sensor_channels,
        process_std=dict(wiring.filter_settings.process_std),
        measurement_std=dict(wiring.filter_settings.measurement_std),
        inputs_fn=inputs_fn,
        u_of_inputs=u_of_inputs,
        sensor_of_output={
            "terminal_voltage": lambda o: o["battery.terminal_voltage"],
            "surface_temperature": lambda o: o["battery.surface_temperature"],
        },
    )
    assert steps[-1][1] is not None

    parameters = np.array([p.value for p in pack.parameters().values()], dtype=float)
    predict, _ = pack_callables(pack, parameters)
    # Assumed load: the buffer duty's peak current, held for the horizon
    # (10 % assumed uncertainty on the current, stated here).
    assumed_current = 1.84 / NOMINAL_VOLTAGE_V

    def load(t_s: float) -> dict[str, float]:
        return {"current": assumed_current, "ambient_temperature": AMBIENT_K}

    fc = engine_forecast(
        names=list(filt.names),
        mean=filt.mean,
        cov=filt.covariance,
        predict=predict,
        load=load,
        input_names=["current", "ambient_temperature"],
        horizon_s=600.0,
        step_s=1.0,
        process_noise=filt.process_noise,
        input_uncertainty={"current": 0.1 * assumed_current},
    )
    # The margin engine reads the estimated variable's name off the
    # forecast steps; the wiring's state->variable map renames the pack's
    # filter state to the published variable.
    renamed = Forecast(
        steps=tuple(
            ForecastStep(
                time_s=step.time_s,
                inputs=step.inputs,
                distribution=StateDistribution(
                    names=[
                        "cell_core_temperature_max" if n == "cell_core_temperature" else n
                        for n in step.distribution.names
                    ],
                    mean=step.distribution.mean,
                    std=step.distribution.std,
                ),
            )
            for step in fc.steps
        )
    )

    names = list(filt.names)
    i_core = names.index("cell_core_temperature")
    estimate = _make_estimate(
        asset=_battery_asset(),
        variable="cell_core_temperature_max",
        unit="K",
        mean=float(filt.mean[i_core]),
        std=float(np.sqrt(filt.covariance[i_core, i_core])),
        t_s=result.times[-1],
        step_s=1.0,
        pack=pack,
        validity=steps[-1][2].validity,
    )
    report = assess_margin(
        estimate=estimate,
        limits=_limits_in_unit(pack, _battery_asset(), "K"),
        now=estimate.timestamp,
        assumed_load="the buffer duty's peak current (C/4), held for 600 s",
        forecast=renamed,
    )
    assert report.status == "available"
    strictest = report.strictest
    assert strictest is not None
    assert strictest.assumed_load == "the buffer duty's peak current (C/4), held for 600 s"
    # A light-duty cell at ~300 K does not reach the 331.15 K core limit
    # within a 600 s horizon: not reached, not "never".
    assert strictest.time_to_limit_p50 is None
    assert strictest.time_to_limit_p10 is None


@requires_pybamm
@pytest.mark.req("REQ-MAR-05")
def test_generator_pack_runs_from_load_to_margin_through_the_bus():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "thermopulse-baseline.yaml")
    pack = GeneratorEstimatorPack()

    frame = MeasurementFrame(
        asset_id="tp-generator",
        measurements=[
            Measurement(
                asset_id="tp-generator",
                variable="shaft_speed_ratio",
                value=float(result.outputs[0]["generator.frequency_hz"]) / F_RATED_HZ,
                unit="1",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="tp-generator",
                variable="exhaust_temperature",
                value=float(result.outputs[0]["generator.exhaust_temperature_k"]),
                unit="K",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
        ],
    )
    process_std, measurement_std = _generator_settings()

    def u_of_inputs(glue: dict[str, float]):
        p_load_gen = glue["generator.p_load"]
        u = np.array([_datasheet_fuel_w(p_load_gen), p_load_gen, AMBIENT_K])
        values = {
            "fuel_power": u[0],
            "load_power": p_load_gen,
            "ambient_temperature": AMBIENT_K,
        }
        return u, values

    filt, steps = _filter_over_run(
        pack,
        result,
        state_names=("omega", "pr_im", "T_exh", "T_sens"),
        initial=_generator_initial(frame),
        sensor_channels=(0, 2),
        process_std=process_std,
        measurement_std=measurement_std,
        inputs_fn=inputs_fn,
        u_of_inputs=u_of_inputs,
        sensor_of_output={
            "shaft_speed_ratio": lambda o: o["generator.frequency_hz"] / F_RATED_HZ,
            "exhaust_temperature": lambda o: o["generator.exhaust_temperature_k"],
        },
    )

    for t_s, distribution, verdict in steps:
        assert distribution is not None, f"the filter diverged at t={t_s}"
        assert verdict.validity is Validity.IN_DOMAIN, f"t={t_s}: {verdict.reason}"

    # Plausibility against the cited bounds (not an accuracy target): the
    # speed estimate stays inside the G2 transient envelope, the exhaust
    # estimate between ambient and the datasheet's full-load stack point.
    names = list(filt.names)
    i_omega = names.index("omega")
    i_exh = names.index("T_exh")
    speed_ratio = float(filt.mean[i_omega]) / OMEGA_RATED
    assert 0.85 < speed_ratio < 1.15
    exhaust = float(filt.mean[i_exh])
    assert AMBIENT_K < exhaust < 464.6 + 273.15

    t_end = result.times[-1]
    last_validity = steps[-1][2].validity

    # Exhaust-temperature margin: the estimate against the pack's K limit.
    exhaust_estimate = _make_estimate(
        asset=_generator_asset(),
        variable="exhaust_temperature",
        unit="K",
        mean=exhaust,
        std=float(np.sqrt(filt.covariance[i_exh, i_exh])),
        t_s=t_end,
        step_s=1.0,
        pack=pack,
        validity=last_validity,
    )
    exhaust_report = assess_margin(
        estimate=exhaust_estimate,
        limits=_limits_in_unit(pack, _generator_asset(), "K"),
        now=exhaust_estimate.timestamp,
        assumed_load="the scenario's 300 kW GPU job",
    )
    assert exhaust_report.status == "available"
    assert exhaust_report.strictest is not None
    assert exhaust_report.strictest.headroom > 0.0
    assert exhaust_report.may_relax_limit is False

    # Shaft-speed margin: the filter's omega state maps linearly to the
    # published ratio (the pack's own outputs() convention); both speed
    # limits are ratios, so one report carries both, strictest first
    # (REQ-MAR-02). At steady load the lower G2 bound is the nearer one.
    ratio_estimate = _make_estimate(
        asset=_generator_asset(),
        variable="shaft_speed_ratio",
        unit="1",
        mean=speed_ratio,
        std=float(np.sqrt(filt.covariance[i_omega, i_omega])) / OMEGA_RATED,
        t_s=t_end,
        step_s=1.0,
        pack=pack,
        validity=last_validity,
    )
    speed_report = assess_margin(
        estimate=ratio_estimate,
        limits=_limits_in_unit(pack, _generator_asset(), "1"),
        now=ratio_estimate.timestamp,
        assumed_load="the scenario's 300 kW GPU job",
    )
    assert speed_report.status == "available"
    assert len(speed_report.margins) == 2
    headrooms = [m.headroom for m in speed_report.margins]
    assert headrooms == sorted(headrooms), "margins must be strictest first"
    assert speed_report.strictest is not None
    assert speed_report.strictest.limit_name == "min_shaft_speed_ratio"
    assert speed_report.strictest.headroom > 0.0
    assert speed_report.may_relax_limit is False
