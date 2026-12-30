"""Export simulated runs for the demo dashboard (evidence level E1).

    python demo/export_demo.py        # writes demo/site/data.json

Every number comes from the shipped packs, engine and margin check running
against the sandbox plants. The true value is recorded only to draw it beside
the estimate; the engine never receives it. Needs the `sandbox` extra (PyBaMM).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path
from statistics import NormalDist

import numpy as np

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Interval,
    Measurement,
    MeasurementFrame,
    Quality,
)
from statetwin.engine import ValidityPolicy, guarded_step, pack_callables
from statetwin.evaluation.holdout import (
    HoldoutWiring,
    _build_filter,
    _initial_distribution,
    bess_wiring,
    engine_wiring,
    power_module_wiring,
    transformer_wiring,
)
from statetwin.margin.engine import assess_margin
from statetwin.sandbox.plants import create_plant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

OUT = Path(__file__).parent / "site" / "data.json"
SEED = 20261230  # a public demo seed, never the secret holdout seed
POINTS = 120  # samples kept per run, for a page that loads fast
Z90 = NormalDist().inv_cdf(0.95)
START = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Case:
    """One demo run: a load sequence plus what is different about it."""

    id: str
    title: str
    note: str
    load: tuple[float, ...]  # equal-length segments
    constants: Mapping[str, float] = field(default_factory=dict)
    plant: Mapping[str, float] = field(default_factory=dict)
    lost: tuple[float, float] | None = None  # sensors silent, as run fractions


@dataclass(frozen=True)
class Demo:
    """One asset: its wiring, the variable shown, its limit and its cases."""

    id: str
    product: str
    title: str
    variable: str
    label: str
    limit: str
    sensors: str  # what the twin receives, in words
    load_key: str
    load_label: str
    load_unit: str
    load_scale: float
    duration_s: float
    wiring: HoldoutWiring
    cases: tuple[Case, ...]


@dataclass(frozen=True)
class Sample:
    """What the page shows at one moment."""

    truth: float
    value: float | None
    half: float | None  # half-width of the 90% range
    status: str  # from the margin check
    reason: str


def tenths(kelvin: float) -> int:
    """Tenths of a degree Celsius: display precision, as small integers."""
    return round((kelvin - 273.15) * 10)


def runs_of(values: list) -> list[list]:
    """Run-length form, [count, value], for series that rarely change."""
    return [[len(list(group)), value] for value, group in groupby(values)]


def _sensor(wiring: HoldoutWiring, name: str, outputs, commanded, noise) -> float:  # noqa: ANN001
    """One noisy sensor reading in the pack's own unit."""
    value = outputs[wiring.plant_output_for_sensor.get(name, name)]
    value *= wiring.sensor_scale.get(name, 1.0)
    if name in wiring.sensor_offset:
        value -= commanded[wiring.sensor_offset[name]]
    return float(value + noise[name])


def run_case(demo: Demo, case: Case) -> dict[str, object]:
    """Simulate one case, estimate it from its sensors, and check the margin."""
    wiring = demo.wiring
    template = wiring.sample_scenarios(SEED, 1)[0]
    step_s = template.step_s
    constants = {
        name: series.at(0.0) for name, series in template.inputs.items() if name != demo.load_key
    } | dict(case.constants)
    segment_s = demo.duration_s / len(case.load)

    def profile(t_s: float) -> dict[str, float]:
        load = case.load[min(int(t_s / segment_s), len(case.load) - 1)]
        return {**constants, demo.load_key: load}

    plant = create_plant(wiring.plant_name, **case.plant)
    config = RunConfig(step_s=step_s, duration_s=demo.duration_s, seed=SEED)
    result = FixedStepRunner(plant, config, inputs=profile).run()

    pack = wiring.pack_factory()
    domain = pack.domain()
    observable = list(pack.observable_states())
    sensors = [observable[channel] for channel in wiring.sensor_channels]
    parameters = np.array([p.value for p in pack.parameters().values()], dtype=float)
    predict, measure = pack_callables(pack, parameters, sensor_channels=wiring.sensor_channels)
    policy = ValidityPolicy(input_ranges=domain.input_ranges)
    asset = Asset(
        asset_id=demo.id,
        device_type=pack.info.device_type,
        nameplate={},
        twinpack=f"{pack.info.name}@{pack.info.version}",
        bindings={},
    )
    limit = next(row for row in pack.limits(asset) if row.name == demo.limit)
    rng = np.random.default_rng(SEED)
    band = wiring.filter_settings.measurement_std
    truth_key = wiring.truth_for_variable[demo.variable]
    composed = wiring.composed.get(demo.variable)
    scale = wiring.estimate_scale[demo.variable]
    lost = case.lost or (2.0, 2.0)

    filt = None
    samples: list[Sample] = []
    inside = published = 0
    keep = max(1, (len(result.times) - 1) // POINTS)
    for i, t_s in enumerate(result.times):
        values = profile(t_s)
        outputs = result.outputs[i]
        noise = {name: float(rng.normal(0.0, band[name])) for name in sensors}
        u = dict(wiring.pack_inputs(values)) if wiring.pack_inputs else dict(values)
        for key, name in wiring.measured_inputs.items():
            u[key] = _sensor(wiring, name, outputs, u, noise)
        readings = {name: _sensor(wiring, name, outputs, u, noise) for name in sensors}
        silent = lost[0] <= t_s / demo.duration_s < lost[1]
        if silent:
            readings = dict.fromkeys(sensors, float("nan"))
        if filt is None:
            # The first frame starts the filter; so does the first frame after
            # a gap, because the state during the gap is unknown.
            frame = MeasurementFrame(
                asset_id=demo.id,
                measurements=[
                    Measurement(
                        asset_id=demo.id,
                        variable=name,
                        value=value,
                        unit=wiring.variable_units[name],
                        measured_at=START,
                        received_at=START,
                        quality=Quality.GOOD,
                    )
                    for name, value in {
                        **readings,
                        **{name: u[key] for name, key in wiring.frame_inputs.items()},
                    }.items()
                ],
            )
            initial = _initial_distribution(pack, wiring, frame)
            filt = _build_filter(initial, sensors, wiring.filter_settings, predict, measure)
            if i and i % keep == 0:
                truth = float(result.states[i][truth_key])
                samples.append(Sample(truth, None, None, "unavailable", "Restarting"))
            continue

        distribution, verdict = guarded_step(
            filt,
            u=np.array([u[name] for name in domain.input_ranges], dtype=float),
            dt=step_s,
            measurement=np.array([readings[name] for name in sensors], dtype=float),
            policy=policy,
            inputs=u,
        )
        now = START + timedelta(seconds=t_s)
        common = {
            "asset_id": demo.id,
            "variable": demo.variable,
            "unit": wiring.variable_units[demo.variable],
            "validity": verdict.validity,
            "reason": verdict.reason,
            "timestamp": now,
            "expires_at": now + timedelta(seconds=10 * step_s),
            "model_version": asset.twinpack,
            "evidence_level": pack.info.evidence_level,
            "data_window": DataWindow(start=START, end=now),
        }
        truth = float(result.states[i][truth_key])
        if distribution is None:
            estimate = Estimate(**common)
        else:
            means = dict(zip(distribution.names, distribution.mean, strict=True))
            if composed is not None:
                mean = composed.mean(means, u)
                offset = composed.input_offset_std
                std = composed.scored_std(
                    distribution.names,
                    filt.covariance,
                    offset_std=band[offset] if offset else None,
                )
            else:
                state = wiring.state_for_variable[demo.variable]
                mean = means[state]
                std = dict(zip(distribution.names, distribution.std, strict=True))[state]
            mean, std = mean * scale, std * scale
            interval = Interval(lower=mean - Z90 * std, upper=mean + Z90 * std)
            estimate = Estimate(**common, value=mean, interval_90=interval)
            published += 1
            inside += interval.contains(truth)
        report = assess_margin(
            estimate=estimate, limits=[limit], now=now, assumed_load="as commanded"
        )
        if i % keep == 0:
            strictest = report.strictest
            samples.append(
                Sample(
                    truth,
                    estimate.value,
                    None if estimate.value is None else Z90 * std,
                    strictest.status if strictest else report.status,
                    "No sensor data" if silent else estimate.reason,
                )
            )
        # The old filter refuses every silent frame. It is dropped at the last
        # one, so the next good frame starts a new filter.
        if silent and (t_s + step_s) / demo.duration_s >= lost[1]:
            filt = None

    return {
        "id": case.id,
        "title": case.title,
        "note": case.note,
        "inside_range": round(inside / published, 3),
        "limit": tenths(limit.value),
        "step_s": keep * step_s,
        "load": [round(value * demo.load_scale, 3) for value in case.load],
        "truth": [tenths(s.truth) for s in samples],
        "estimate": [None if s.value is None else tenths(s.value) for s in samples],
        "half_width": runs_of([None if s.half is None else round(s.half * 10) for s in samples]),
        "status": runs_of([s.status for s in samples]),
        "reason": runs_of([s.reason for s in samples]),
    }


_LOST_NOTE = (
    "All sensors go silent for a fifth of the run. The twin gives no number until data returns."
)


def demos() -> tuple[Demo, ...]:
    """The four assets whose packs are wired to the hidden test."""
    battery_load = (0.4, -0.3, 0.35, -0.4, 0.2, -0.25, 0.4, -0.35)
    engine_load = tuple(1e6 * f for f in (0.3, 0.55, 0.8, 0.6, 0.85, 0.45, 0.7, 0.35))
    transformer_load = (0.6, 0.8, 1.0, 0.9, 1.1, 0.8, 0.7, 0.5)
    module_load = (120.0, 250.0, 380.0, 200.0, 400.0, 300.0, 150.0, 260.0)
    module_fixed = {
        "duty_cycle": 0.6,
        "switching_frequency": 2000.0,
        "dc_link_voltage": 600.0,
        "heatsink_temperature": 313.15,
    }
    return (
        Demo(
            id="battery",
            product="ThermoPulse",
            title="Battery cell",
            variable="cell_core_temperature_max",
            label="Core temperature",
            limit="max_core_temperature",
            sensors="ambient temperature, terminal voltage and surface temperature. "
            "The core has no sensor.",
            load_key="current",
            load_label="Current (+ is discharge)",
            load_unit="A",
            load_scale=1.0,
            duration_s=3600.0,
            wiring=bess_wiring(),
            cases=(
                Case(
                    "normal",
                    "Normal cycle",
                    "Charge and discharge in turns at 25 °C.",
                    battery_load,
                    {"ambient_temperature": 298.15},
                    {"initial_soc": 0.5},
                ),
                Case(
                    "hot",
                    "Hot day",
                    "The same cycle at 45 °C ambient.",
                    battery_load,
                    {"ambient_temperature": 318.15},
                    {"initial_soc": 0.5},
                ),
                Case(
                    "lost",
                    "Sensors lost",
                    _LOST_NOTE,
                    battery_load,
                    {"ambient_temperature": 298.15},
                    {"initial_soc": 0.5},
                    (0.4, 0.6),
                ),
            ),
        ),
        Demo(
            id="generator",
            product="ThermoPulse",
            title="Generator, 1 MW",
            variable="exhaust_temperature",
            label="Exhaust temperature",
            limit="max_exhaust_temperature",
            sensors="ambient temperature, shaft speed and a slow exhaust thermocouple.",
            load_key="p_load",
            load_label="Electrical load",
            load_unit="kW",
            load_scale=1e-3,
            duration_s=1800.0,
            wiring=engine_wiring(),
            cases=(
                Case("normal", "Load steps", "Load moves between 300 and 850 kW.", engine_load),
                Case(
                    "swing",
                    "Hard swings",
                    "Load jumps between 15% and 95% of rated power.",
                    tuple(1e6 * f for f in (0.15, 0.95, 0.15, 0.95, 0.15, 0.95, 0.15, 0.95)),
                ),
                Case("lost", "Sensors lost", _LOST_NOTE, engine_load, lost=(0.4, 0.6)),
            ),
        ),
        Demo(
            id="transformer",
            product="PowerHubX",
            title="Transformer",
            variable="hot_spot_temperature",
            label="Winding hot spot",
            limit="max_hot_spot_temperature",
            sensors="ambient temperature, top-oil temperature and a noisy hot-spot probe. "
            "The hot spot is not fully hidden here.",
            load_key="load_factor",
            load_label="Load",
            load_unit="% of rated",
            load_scale=100.0,
            duration_s=14400.0,
            wiring=transformer_wiring(),
            cases=(
                Case(
                    "normal",
                    "Normal day",
                    "Load moves between 50% and 110% of rated at 25 °C.",
                    transformer_load,
                    {"ambient_temperature": 298.15},
                    {"ambient_k": 298.15},
                ),
                Case(
                    "overload",
                    "Overload",
                    "Load climbs to 150% of rated at 40 °C and crosses the limit.",
                    (0.7, 0.9, 1.1, 1.3, 1.5, 1.5, 1.0, 0.6),
                    {"ambient_temperature": 313.15},
                    {"ambient_k": 313.15},
                ),
                Case(
                    "lost",
                    "Sensors lost",
                    _LOST_NOTE,
                    transformer_load,
                    {"ambient_temperature": 298.15},
                    {"ambient_k": 298.15},
                    (0.4, 0.6),
                ),
            ),
        ),
        Demo(
            id="module",
            product="PowerHubX",
            title="Power module (IGBT)",
            variable="junction_temperature_max",
            label="Junction temperature",
            limit="max_junction_temperature",
            sensors="switching settings and case temperature. The junction has no sensor.",
            load_key="collector_current",
            load_label="Current",
            load_unit="A",
            load_scale=1.0,
            duration_s=120.0,
            wiring=power_module_wiring(),
            cases=(
                Case("normal", "Healthy", "A new module.", module_load, module_fixed),
                Case(
                    "worn",
                    "Worn joint",
                    "Heat leaves 50% less easily. The twin does not know this: a known weakness.",
                    module_load,
                    module_fixed,
                    {"rth_scale": 1.5},
                ),
                Case(
                    "lost", "Sensors lost", _LOST_NOTE, module_load, module_fixed, lost=(0.4, 0.6)
                ),
            ),
        ),
    )


def main() -> None:
    assets = []
    for demo in demos():
        cases = [run_case(demo, case) for case in demo.cases]
        for case in cases:
            print(demo.id, case["id"], case["inside_range"])
        assets.append(
            {
                "id": demo.id,
                "product": demo.product,
                "title": demo.title,
                "label": demo.label,
                "sensors": demo.sensors,
                "load_label": demo.load_label,
                "load_unit": demo.load_unit,
                "cases": cases,
            }
        )
    OUT.write_text(
        json.dumps({"assets": assets}, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
    )
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} kB)")


if __name__ == "__main__":
    main()
