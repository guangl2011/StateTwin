"""Run a TwinPack over a sandbox scenario set for evaluation (I04-9, REQ-EVL-01).

The bridge between the I02 sandbox, the I04 engine and the scorer: for each
scenario it simulates the plant, feeds the engine the plant's observable
outputs as measurements, and pairs every published estimate (or abstain)
with the truth at the same step. The engine never sees the truth — only
evaluation reads it, and only here, to pair after the fact.

Deliberate, stated limits (the harness is evaluation tooling, not a product):

- One-plant systems: a set with more plants needs per-asset wiring the
  gate tooling adds later (I04-11 reuses this harness per asset).
- Inputs are constants per scenario run, defaulting to rest (zero) — the
  honest default a scenario set can state explicitly via `--inputs`.
- Measurements are the plant's exact outputs; sensor effects belong to the
  scenario layer and reach the engine through recorded frames, not here.
- The sandbox clock is relative seconds; timestamps are pinned to a fixed
  epoch so the same run keeps its identity (REQ-ENG-07).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import NormalDist

import numpy as np

from statetwin.contracts import (
    DataWindow,
    Estimate,
    Interval,
    Measurement,
    MeasurementFrame,
    Quality,
    StateDistribution,
    Validity,
)
from statetwin.engine import UnscentedKalmanFilter, ValidityPolicy, guarded_step, pack_callables
from statetwin.evaluation.runs import SamplePair
from statetwin.sandbox.runner import FixedStepRunner
from statetwin.sandbox.topology import load_scenario
from statetwin.twinpacks import TwinPack

# Sandbox clocks count seconds from a scenario's t0; the report's timestamps
# are pinned to one fixed epoch so equal runs stay byte-identical.
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)

# The two-sided 90% interval is mean +/- z * std with z = Phi^-1(0.95).
_Z_90 = NormalDist().inv_cpf if False else NormalDist().inv_cdf(0.95)


@dataclass(frozen=True)
class FilterSettings:
    """The filter tuning the caller states — nothing here invents one.

    The pack interface carries parameters with sources but no noise model,
    so the process and measurement standard deviations are explicit inputs,
    demanded of whoever runs the evaluation.
    """

    process_std: Mapping[str, float]
    measurement_std: Mapping[str, float]
    alpha: float = 1.0
    beta: float = 2.0
    kappa: float = 0.0


@dataclass
class ScenarioRunData:
    """What one scenario run produced, ready for `runs.score_run`."""

    scenario_id: str
    scenario_name: str
    seed: int
    pairs: list[SamplePair] = field(default_factory=list)
    steps: int = 0
    out_of_domain_steps: int = 0
    out_of_domain_flagged: int = 0
    n_estimates: int = 0
    n_traceable: int = 0


def run_pack_on_scenarios(
    pack: TwinPack,
    scenario_paths: Sequence[str],
    *,
    seed: int,
    filter_settings: FilterSettings,
    measurement_units: Mapping[str, str],
    inputs: Mapping[str, float] | None = None,
    truth_map: Mapping[str, str] | None = None,
    asset_id: str = "evaluation-asset",
) -> list[ScenarioRunData]:
    """Run the pack on every scenario and pair its estimates with the truth."""
    return [
        _run_one(
            pack,
            path,
            seed=seed,
            filter_settings=filter_settings,
            measurement_units=measurement_units,
            inputs=inputs or {},
            truth_map=truth_map or {},
            asset_id=asset_id,
        )
        for path in scenario_paths
    ]


def _run_one(
    pack: TwinPack,
    scenario_path: str,
    *,
    seed: int,
    filter_settings: FilterSettings,
    measurement_units: Mapping[str, str],
    inputs: Mapping[str, float],
    truth_map: Mapping[str, str],
    asset_id: str,
) -> ScenarioRunData:
    spec = load_scenario(scenario_path, seed=seed)
    system = spec.build_system()
    aliases = system.plant_aliases
    if len(aliases) != 1:
        raise ValueError(
            f"scenario '{spec.id}': the evaluation harness runs one-plant systems, "
            f"got {len(aliases)} plants ({', '.join(aliases)})"
        )
    alias = aliases[0]

    domain = pack.domain()
    input_names = list(domain.input_ranges)
    values = {name: float(inputs.get(name, 0.0)) for name in input_names}
    u_vector = np.array([values[name] for name in input_names], dtype=float)
    # The pack's step/measure convention orders u as its declared domain does.
    profile_inputs = {f"{alias}.{name}": value for name, value in values.items()}

    observable = list(pack.observable_states())
    missing_units = [name for name in observable if name not in measurement_units]
    if missing_units:
        raise ValueError(
            f"measurement_units needs an SI unit for observable state(s) "
            f"{missing_units} of pack '{pack.info.name}'"
        )
    parameters = np.array(
        [parameter.value for parameter in pack.parameters().values()], dtype=float
    )
    predict, measure = pack_callables(pack, parameters)
    policy = ValidityPolicy(input_ranges=domain.input_ranges)

    run = ScenarioRunData(scenario_id=spec.id, scenario_name=Path(scenario_path).name, seed=seed)
    result = FixedStepRunner(
        system, spec.run_config(), inputs=lambda _t: dict(profile_inputs)
    ).run()
    run.steps = len(result.times) - 1
    if run.steps < 1:
        raise ValueError(f"scenario '{spec.id}': needs at least one estimation step")

    filt: UnscentedKalmanFilter | None = None
    state_names: tuple[str, ...] = ()
    for i in range(1, len(result.times)):
        timestamp = _EPOCH + timedelta(seconds=result.times[i])
        window = DataWindow(start=_EPOCH + timedelta(seconds=result.times[0]), end=timestamp)
        frame, measurement = _frame(
            alias, observable, measurement_units, result.outputs[i], timestamp, asset_id
        )
        if filt is None:
            initial = pack.initial_state(frame)
            state_names = tuple(initial.names)
            filt = _build_filter(initial, observable, filter_settings, predict, measure)
            continue  # the initial frame sets the filter; no estimate yet

        assert filt is not None  # narrowed above
        distribution, verdict = guarded_step(
            filt,
            u=u_vector,
            dt=spec.step_s,
            measurement=measurement,
            policy=policy,
            inputs=values,
        )
        out_of_domain = any(
            not domain.input_ranges[name].contains(values[name]) for name in input_names
        )
        if out_of_domain:
            run.out_of_domain_steps += 1
            if verdict.validity is not Validity.IN_DOMAIN:
                run.out_of_domain_flagged += 1

        for name in observable:
            truth = _truth(result.states[i], name, truth_map, alias, spec.id)
            if distribution is None:
                run.pairs.append(SamplePair(variable=name, truth=truth, estimate=None))
                continue
            index = state_names.index(name)
            mean = float(distribution.mean[index])
            std = float(distribution.std[index])
            estimate = Estimate(
                asset_id=asset_id,
                variable=name,
                value=mean,
                unit=measurement_units[name],
                interval_90=Interval(lower=mean - _Z_90 * std, upper=mean + _Z_90 * std),
                validity=verdict.validity,
                reason=verdict.reason,
                timestamp=timestamp,
                expires_at=timestamp + timedelta(seconds=spec.step_s),
                model_version=pack.info.version,
                evidence_level=pack.info.evidence_level,
                data_window=window,
            )
            run.pairs.append(SamplePair(variable=name, truth=truth, estimate=estimate))
            run.n_estimates += 1
            if estimate.model_version and estimate.data_window is not None:
                run.n_traceable += 1
    return run


def _frame(
    alias: str,
    observable: Sequence[str],
    units: Mapping[str, str],
    outputs: Mapping[str, float],
    timestamp: datetime,
    asset_id: str,
) -> tuple[MeasurementFrame, np.ndarray]:
    """One measurement frame from the plant's observable outputs."""
    values: list[float] = []
    measurements: list[Measurement] = []
    for name in observable:
        key = f"{alias}.{name}"
        if key not in outputs:
            raise ValueError(
                f"plant '{alias}' does not report '{key}' for observable state '{name}' "
                f"(has: {sorted(outputs)})"
            )
        value = float(outputs[key])
        values.append(value)
        measurements.append(
            Measurement(
                asset_id=asset_id,
                variable=name,
                value=value,
                unit=units[name],
                measured_at=timestamp,
                received_at=timestamp,
                quality=Quality.GOOD,
            )
        )
    return MeasurementFrame(asset_id=asset_id, measurements=measurements), np.array(
        values, dtype=float
    )


def _build_filter(
    initial: StateDistribution,
    observable: Sequence[str],
    settings: FilterSettings,
    predict,
    measure,  # noqa: ANN001 - the pack_callables pair
) -> UnscentedKalmanFilter:
    missing_process = [name for name in initial.names if name not in settings.process_std]
    missing_measurement = [name for name in observable if name not in settings.measurement_std]
    if missing_process or missing_measurement:
        raise ValueError(
            f"filter settings are incomplete: process_std needs {missing_process or '[]'}, "
            f"measurement_std needs {missing_measurement or '[]'}"
        )
    n = len(initial.names)
    process = np.diag([settings.process_std[name] ** 2 for name in initial.names])
    measurement = np.diag([settings.measurement_std[name] ** 2 for name in observable])
    if measurement.shape != (len(observable), len(observable)) or process.shape != (n, n):
        raise ValueError("filter covariance shapes do not match the pack's state")
    return UnscentedKalmanFilter(
        names=list(initial.names),
        initial_mean=np.asarray(initial.mean, dtype=float),
        initial_cov=np.diag(np.asarray(initial.std, dtype=float) ** 2),
        process_noise=process,
        measurement_noise=measurement,
        predict=predict,
        measure=measure,
        alpha=settings.alpha,
        beta=settings.beta,
        kappa=settings.kappa,
    )


def _truth(
    state: Mapping[str, float],
    name: str,
    truth_map: Mapping[str, str],
    alias: str,
    scenario_id: str,
) -> float:
    key = truth_map.get(name, f"{alias}.{name}")
    if key not in state:
        raise ValueError(
            f"scenario '{scenario_id}': no truth for '{name}' under key '{key}' "
            f"(state keys: {sorted(state)})"
        )
    return float(state[key])
