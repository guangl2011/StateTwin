"""The powerhubx-flex reference system and its scenarios (I07-5).

The third merged reference system (docs/SANDBOX.md section 5): the grid
as the primary source, the I07-1 transformer (IEC 60076-7 multi-node
thermal network) stepping down to the site, the I07-3 power module
(FF450R12ME4 electro-thermal network) as the converter stage's switch,
the I03-1 PyBaMM LFP cell as the buffer, and one electrical bus (I05-1)
serving a GPU load. Like the battery-only (I03-7) and thermopulse-dynamic
(I05-4) systems, the system is data, not code (REQ-SBX-06): one topology
YAML plus development and regression scenarios under
`src/statetwin/sandbox/scenarios/`. These tests run the checked-in files
themselves.

Scenario glue (this file, the I05-4 pattern): the I02-5 load profiles
produce watts. The demand feeds the bus's `p_load` directly. The
battery's stated bus power (its scenario `battery_power` profile,
discharge positive) converts to the cell's current at the 3.2 V
nameplate nominal voltage — the I03-7 convention: nameplate data, the
one thing the simulator and the estimator pack share. The grid serves
the demand net of the battery's power through the ideal grid source;
its per-unit share of the job's peak is the transformer's load factor
and the power module's operating point (collector current and duty
cycle) — a stated glue convention, documented in the YAML, not a
derived electrical path: one simulated IGBT switch carries ~900 W at
its rated point, while the site bus carries hundreds of kilowatts, so
the module rides the site duty the way the transformer's thermal state
rides its load factor. Any transient mismatch between the sources and
the demand is reported by the bus as `p_unmet`/`p_surplus` — never
silently clipped.

From load to margin (the task's done-when): each device with a merged
estimator pack — the transformer (I07-2) and the battery (I03-2) — runs
over the merged run's measurements through the I04 engine (UKF), and
the I04-7 margin engine assesses the distance to the pack's limits from
the estimate. The power module's pack is I07-4 (not merged yet); the
plant runs here and records its measured quantities, so its pack runs
the same chain when it lands. The engine never sees truth — only the
plant's observable outputs (AGENTS.md rule 4); truth is read solely to
pair physics checks after the fact.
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
    UnscentedKalmanFilter,
    ValidityPolicy,
    guarded_step,
    pack_callables,
)
from statetwin.evaluation.holdout import bess_wiring
from statetwin.margin.engine import assess_margin
from statetwin.sandbox.loads import create_load_profile
from statetwin.sandbox.power_balance import DEFAULT_TOLERANCE
from statetwin.sandbox.runner import FixedStepRunner
from statetwin.sandbox.topology import load_scenario, load_topology
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.transformer import TransformerEstimatorPack

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "src" / "statetwin" / "sandbox" / "scenarios"
POWERHUBX_YAML = SCENARIOS_DIR / "powerhubx-flex.yaml"
DEV_DIR = SCENARIOS_DIR / "dev"
REGRESSION_DIR = SCENARIOS_DIR / "regression"

# Nameplate data shared with the estimator packs (AGENTS.md rule 4): the
# cell's nominal voltage for the W->A conversion (twinpacks/bess), the
# module's rated collector current (FF450R12ME4 datasheet Table 3, cited
# by the I07-3 plant).
NOMINAL_VOLTAGE_V = 3.2
I_RATED_A = 450.0

# The site duty the glue scales: the job's peak demand. The grid draw at
# the peak is the demand net of the buffer duty — the per-unit share of
# this the transformer and the converter stage both see.
JOB_PEAK_W = 300_000.0
BUFFER_PEAK_W = 1.84

AMBIENT_K = 298.15
HEATSINK_K = 298.15

# The cell's nameplate capacity (Prada2013, shared with the pack): the
# coulomb-counting expectation for the scenario's stated battery duty.
CAPACITY_AH = 2.3

# One-sided 90% quantile: the same unfavourable bound the margin engine
# uses, so the test's intervals are the kind it is meant to judge.
_Z90 = 1.6448536269514722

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
    cell's current at the nameplate nominal voltage. The grid draw — the
    demand net of the battery's power — feeds the grid source; its
    per-unit share of the job's peak is the transformer's load factor and
    the converter stage's operating point.
    """
    load = dict(spec.extra["load"])
    profile_name = load.pop("profile")
    load_profile = create_load_profile(profile_name, **load)

    batt = dict(spec.extra["battery_power"])
    batt_name = batt.pop("profile")
    batt_profile = create_load_profile(batt_name, **batt)

    ambient = dict(spec.extra.get("ambient", {}))
    ambient_k = float(ambient.get("kelvin", AMBIENT_K))
    # Every pack declares the same tested ambient range; a scenario beyond
    # it is a scenario error, not a run.
    if not 233.15 <= ambient_k <= 323.15:
        raise ValueError(
            f"ambient {ambient_k} K is outside the packs' tested range 233.15-323.15 K"
        )
    heatsink_k = float(ambient.get("heatsink_kelvin", HEATSINK_K))

    def inputs(t_s: float) -> dict[str, float]:
        p_load = float(load_profile(t_s))
        p_batt = float(batt_profile(t_s))
        p_grid = max(0.0, p_load - p_batt)
        per_unit = p_grid / JOB_PEAK_W
        return {
            "bus.p_load": p_load,
            "bus.p_battery": p_batt,
            "grid_source.p_load": p_grid,
            "transformer.load_factor": per_unit,
            "power_module.collector_current": per_unit * I_RATED_A,
            "power_module.duty_cycle": per_unit,
            "power_module.heatsink_temperature": heatsink_k,
            "battery.current": p_batt / NOMINAL_VOLTAGE_V,
            "battery.ambient_temperature": ambient_k,
        }

    return inputs


def _run_scenario(path: Path, seed: int = 0):
    spec = load_scenario(path, seed=seed)
    system = spec.build_system()
    runner = FixedStepRunner(system, spec.run_config(), inputs=_system_inputs(spec))
    return runner.run(), _system_inputs(spec)


# --- The reference system is data (REQ-SBX-06) -------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-06")
def test_powerhubx_topology_loads_from_yaml():
    spec = load_topology(POWERHUBX_YAML)
    assert spec.id == "powerhubx-flex"
    system = spec.build_system()
    assert system.plant_aliases == (
        "grid_source",
        "transformer",
        "power_module",
        "battery",
        "bus",
    )
    # One electrical connection: the grid's delivery feeds the bus's
    # generation port. The transformer and the module take their duty as
    # external inputs; their thermal states ride along, they do not feed
    # back (the connection graph must stay acyclic).
    assert len(system.connections) == 1
    system.reset(np.random.default_rng(0))
    outputs = system.outputs()
    assert "transformer.hot_spot_temperature" in outputs
    assert "power_module.case_temperature" in outputs
    assert "battery.terminal_voltage" in outputs
    assert "bus.p_delivered" in outputs


# --- The development scenarios -----------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-08")
def test_dev_baseline_runs_one_hour_and_serves_the_load():
    result, _ = _run_scenario(DEV_DIR / "powerhubx-baseline.yaml")
    assert len(result.times) == 3601

    # The charge balance through the merged system: the cell's coulomb
    # counter matches the scenario's stated battery duty (1.84 W = C/4 at
    # the 3.2 V nameplate, 10 s of every 120 s -> 300 s on in the hour).
    soc0 = result.states[0]["battery.soc"]
    soc1 = result.states[-1]["battery.soc"]
    expected = 0.575 * 300.0 / (3600.0 * CAPACITY_AH)
    assert soc0 - soc1 == pytest.approx(expected, abs=0.005)

    # The grid served the 300 kW job through the bus: the unmet energy
    # stays a small fraction of the delivered energy (the grid is the
    # primary; only converter-scale transients could leave a gap).
    delivered = result.states[-1]["bus.energy_delivered_j"]
    unmet = result.states[-1]["bus.energy_unmet_j"]
    assert delivered == pytest.approx(JOB_PEAK_W * 3600.0, rel=0.01)
    assert unmet <= 0.01 * delivered

    # The converter stage ran at its rated operating point: the observed
    # collector current tracks the grid draw, which at the 300 kW peak is
    # essentially the full rating (the duty itself is truth, not output).
    current = np.array([o["power_module.collector_current"] for o in result.outputs[-60:]])
    assert np.all((current > 0.995 * I_RATED_A) & (current <= I_RATED_A))

    # The transformer rode the rated load: its hot spot settled between
    # ambient plus the rated rises and the pack's own 110 degC limit.
    hot_spot = np.array([o["transformer.hot_spot_temperature"] for o in result.outputs[-60:]])
    assert np.all(hot_spot > AMBIENT_K + 50.0)
    assert np.all(hot_spot < 383.15)


@requires_pybamm
@pytest.mark.req("REQ-SBX-08")
def test_dev_demand_peak_runs_the_converter_hot():
    result, _ = _run_scenario(DEV_DIR / "powerhubx-demand-peak.yaml")
    assert len(result.times) == 3601

    times = np.array(result.times)
    case = np.array([o["power_module.case_temperature"] for o in result.outputs])
    hot_spot = np.array([o["transformer.hot_spot_temperature"] for o in result.outputs])
    t_peak = 1800.0

    # Both thermal states rise with the demand peak and fall back after
    # it: the case climbs inside the peak window and returns towards its
    # pre-peak level; the hot spot climbs with the load factor step.
    pre = float(np.mean(case[times < t_peak - 60.0]))
    inside = float(np.max(case[(times >= t_peak) & (times < t_peak + 300.0)]))
    after = float(np.mean(case[times >= t_peak + 600.0]))
    assert inside > pre + 0.5
    assert after < inside - 0.25 * (inside - pre)

    # The hot spot just before the step (the plant starts at its rated
    # initial rises and relaxes towards the base load, so the whole
    # pre-window drifts; the 60 s before the step is the settled base).
    hot_inside = float(np.max(hot_spot[(times >= t_peak) & (times < t_peak + 300.0)]))
    hot_pre = float(np.mean(hot_spot[(times >= t_peak - 60.0) & (times < t_peak)]))
    assert hot_inside > hot_pre + 1.0

    # The bus reported the transient honestly: the demand was served
    # within the derived 1 % bound (the I05-4 convention).
    delivered = result.states[-1]["bus.energy_delivered_j"]
    unmet = result.states[-1]["bus.energy_unmet_j"]
    assert unmet <= 0.01 * delivered


# --- The bus's conservation identity, from recorded truth (REQ-SBX-08) -------


@pytest.mark.req("REQ-SBX-08")
@requires_pybamm
def test_bus_conservation_identity_holds_at_every_step():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml")

    for i in range(1, len(result.times)):
        dt = result.times[i] - result.times[i - 1]
        # The bus's step i was fed the grid's *previous* output (the
        # zero-order hold at the step boundary) and the glue's inputs at
        # the step start (the runner's own convention).
        p_gen = result.outputs[i - 1]["grid_source.p_delivered"]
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


@pytest.mark.req("REQ-SBX-08")
@requires_pybamm
def test_bus_ledger_closes_within_tolerance_at_every_step():
    """The recorded run's worst relative imbalance stays inside the
    0.5 % tolerance REQ-SBX-08 states."""
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml")
    worst = 0.0
    for i in range(1, len(result.times)):
        dt = result.times[i] - result.times[i - 1]
        p_gen = result.outputs[i - 1]["grid_source.p_delivered"]
        glue = inputs_fn(result.times[i - 1])
        supply = p_gen + glue["bus.p_battery"]
        p_load = glue["bus.p_load"]
        before = result.states[i - 1]
        after = result.states[i]
        for counter, power in (
            ("energy_in_j", supply),
            ("energy_delivered_j", min(p_load, supply)),
            ("energy_surplus_j", max(0.0, supply - p_load)),
            ("energy_unmet_j", max(0.0, p_load - supply)),
        ):
            delta = after[f"bus.{counter}"] - before[f"bus.{counter}"]
            residual = delta - power * dt
            scale = max(abs(power * dt), abs(delta), 1.0)
            worst = max(worst, abs(residual) / scale)
    assert worst <= DEFAULT_TOLERANCE, f"worst relative imbalance {worst:.3e}"


# --- The regression mirrors ---------------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-06")
@pytest.mark.parametrize(
    "name",
    ["powerhubx-baseline.yaml", "powerhubx-demand-peak.yaml"],
)
def test_regression_mirrors_are_small_and_fast(name):
    result, _ = _run_scenario(REGRESSION_DIR / name)
    # Ten simulated minutes at 1 s steps.
    assert len(result.times) == 601


@requires_pybamm
@pytest.mark.req("REQ-SBX-01")
def test_same_scenario_and_seed_give_identical_runs():
    first, _ = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml", seed=17)
    second, _ = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml", seed=17)
    assert first.to_json() == second.to_json()


# --- From load to margin, every merged pack (the task's done-when) ------------


def _transformer_asset() -> Asset:
    return Asset(
        asset_id="phx-transformer",
        device_type="transformer",
        nameplate={"max_current_per_unit": 1.2},
        twinpack="transformer-estimator@0.1.0",
        bindings={"top_oil_temperature": "scenario", "ambient_temperature": "scenario"},
    )


def _battery_asset() -> Asset:
    return Asset(
        asset_id="phx-battery",
        device_type="battery",
        nameplate={},
        twinpack="battery-estimator@0.1.0",
        bindings={"terminal_voltage": "scenario", "surface_temperature": "scenario"},
    )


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


@requires_pybamm
@pytest.mark.req("REQ-SBX-08")
def test_transformer_pack_runs_from_load_to_margin_through_the_bus():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml")
    pack = TransformerEstimatorPack()
    asset = _transformer_asset()

    frame = MeasurementFrame(
        asset_id=asset.asset_id,
        measurements=[
            Measurement(
                asset_id=asset.asset_id,
                variable="top_oil_temperature",
                value=float(result.outputs[0]["transformer.top_oil_temperature"]),
                unit="K",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id=asset.asset_id,
                variable="ambient_temperature",
                value=AMBIENT_K,
                unit="K",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
        ],
    )
    # The pack starts only the oil rise from its sensor (the one thing the
    # first frame determines); the winding rise gets a wide, stated prior
    # around the rated gradient — filter tuning, not a measurement.
    oil_rise = pack.initial_state(frame)
    initial = StateDistribution(
        names=["top_oil_temperature", "winding_rise"],
        mean=[float(oil_rise.mean[0]), 20.0],
        std=[float(oil_rise.std[0]), 3.0],
    )

    def u_of_inputs(glue: dict[str, float]):
        k = glue["transformer.load_factor"]
        u = np.array([k, AMBIENT_K])
        values = {"load_per_unit": k, "ambient_temperature": AMBIENT_K}
        return u, values

    filt, steps = _filter_over_run(
        pack,
        result,
        state_names=("top_oil_temperature", "winding_rise"),
        initial=initial,
        sensor_channels=(0, 1),
        process_std={"top_oil_temperature": 0.5, "winding_rise": 1.0},
        measurement_std={"top_oil_temperature": 2.0, "hot_spot_temperature": 2.0},
        inputs_fn=inputs_fn,
        u_of_inputs=u_of_inputs,
        sensor_of_output={
            "top_oil_temperature": lambda o: o["transformer.top_oil_temperature"],
            # The pack's hot-spot channel is the rise over ambient; the
            # plant reports the absolute temperature.
            "hot_spot_temperature": lambda o: o["transformer.hot_spot_temperature"] - AMBIENT_K,
        },
    )

    # The chain never abstains: the scenario stays inside the pack's
    # declared domain (per-unit load well under 2.0, ambient inside the
    # tested band), so an abstention would be a false one.
    for t_s, distribution, verdict in steps:
        assert distribution is not None, f"the filter diverged at t={t_s}"
        assert verdict.validity is Validity.IN_DOMAIN, f"t={t_s}: {verdict.reason}"

    # The estimate is honest: paired with the plant's truth after the
    # fact (the filter itself never saw it), the final 90 % interval
    # contains the recorded hot-spot temperature.
    names = list(filt.names)
    i_oil = names.index("top_oil_temperature")
    i_w = names.index("winding_rise")
    mean = AMBIENT_K + float(filt.mean[i_oil]) + float(filt.mean[i_w])
    std = float(np.sqrt(filt.covariance[i_oil, i_oil] + filt.covariance[i_w, i_w]))
    truth = float(result.states[-1]["transformer.hot_spot_temperature"])
    assert mean - _Z90 * std <= truth <= mean + _Z90 * std, (
        f"the final 90 % interval [{mean - _Z90 * std:.2f}, "
        f"{mean + _Z90 * std:.2f}] K misses the recorded hot-spot "
        f"{truth:.2f} K"
    )

    # Margin: the distance from the unfavourable end of the 90 % range to
    # the pack's hot-spot limit (REQ-MAR-01), flagged not fit to relax any
    # limit at evidence level E1 (REQ-MAR-05).
    estimate = _make_estimate(
        asset=asset,
        variable="hot_spot_temperature",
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
        limits=_limits_in_unit(pack, asset, "K"),
        now=estimate.timestamp,
        assumed_load="the scenario's 300 kW GPU job through the converter",
    )
    assert report.status == "available"
    assert report.strictest is not None
    assert report.strictest.headroom > 0.0
    assert report.may_relax_limit is False


@requires_pybamm
@pytest.mark.req("REQ-SBX-08")
def test_battery_pack_runs_from_load_to_margin_through_the_bus():
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml")
    pack = BatteryEstimatorPack()
    wiring = bess_wiring()

    frame = MeasurementFrame(
        asset_id="phx-battery",
        measurements=[
            Measurement(
                asset_id="phx-battery",
                variable="terminal_voltage",
                value=float(result.outputs[0]["battery.terminal_voltage"]),
                unit="V",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="phx-battery",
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

    for t_s, distribution, verdict in steps:
        assert distribution is not None, f"the filter diverged at t={t_s}"
        assert verdict.validity is Validity.IN_DOMAIN, f"t={t_s}: {verdict.reason}"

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
            mean.append(prior.mean if prior.mean is not None else surface)
            std.append(prior.std)
        names.append(state_name)
    return StateDistribution(names=names, mean=mean, std=std)


# --- I07-7: the battery pack version the I05 evidence used, reused here ------


@requires_pybamm
@pytest.mark.req("REQ-BES-04")
def test_the_i05_wired_battery_pack_runs_the_powerhubx_chain_unchanged():
    """REQ-BES-04's I07-7 proof: the pack the I05 holdout wiring constructs —
    the wiring the G1 evidence scored — drives the powerhubx-flex reference
    system through the I04 engine with zero adaptation. The REQ-SBX-08 test
    above proves a battery pack runs here; this one proves the I05 wiring's
    own pack does. If the pack or the wiring had to change for PowerHubX,
    the I07 plan says stop and ask the owner: it would mean the interface
    is wrong."""
    wiring = bess_wiring()
    pack = wiring.pack_factory()
    result, inputs_fn = _run_scenario(REGRESSION_DIR / "powerhubx-baseline.yaml")

    frame = MeasurementFrame(
        asset_id="phx-battery",
        measurements=[
            Measurement(
                asset_id="phx-battery",
                variable="terminal_voltage",
                value=float(result.outputs[0]["battery.terminal_voltage"]),
                unit="V",
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="phx-battery",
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

    # The I05 wiring runs the PowerHubX chain in-domain end to end: no
    # abstention, no adaptation, no fork.
    for t_s, distribution, verdict in steps:
        assert distribution is not None, f"the filter diverged at t={t_s}"
        assert verdict.validity is Validity.IN_DOMAIN, f"t={t_s}: {verdict.reason}"

    # And the estimate stays honest: the 90 % interval over the core
    # temperature contains the plant's recorded truth, read after the
    # fact (the filter itself never saw it).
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
