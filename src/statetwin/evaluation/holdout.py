"""The holdout evaluation command (I04-11, REQ-ENG-02 scoring).

    python -m statetwin.evaluation.holdout --packs all --runs 100 \
        --out .factory/holdout.json

Gate tooling per SANDBOX.md section 7: the secret ``HOLDOUT_SEED`` expands
into scenario runs by sampling loads, weather and starting conditions from
the ranges this module publishes, each pack runs on its sandbox plant, and
the pass/fail status comes only from ``acceptance/metrics.yaml``. The output
holds ``{"status": ..., "packs": {...}}`` — totals per pack, medians and
worst-10% tails. It never contains the seed or any single case, so a failed
gate cannot be tuned against and the seed never leaves the environment.

Stated limits (the same honesty the harness carries):

- Measurements are the plant's exact outputs; sensor effects belong to the
  scenario layer and reach the engine through recorded frames, not here.
  ``measurement_std`` in the wiring is the sensors' published noise, so the
  filter's uncertainty model is the declared one.
- Loads, weather and starting conditions are sampled; neither wired plant
  publishes plant-parameter variation distributions or a fault catalogue
  yet (SANDBOX.md section 6's example is illustrative), so the samplers
  draw none — extending them is reviewed against section 7.
- One pack per run set: the wiring pairs one pack with one plant.

A wiring is deliberately explicit about everything that joins a pack to a
plant — state layout, sensor channels, truth keys, filter noise, the wide
priors for states the pack honestly refuses to guess. Those are wiring
choices with citations, not physical parameters: every bound still lives
only in the metrics file.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable, Mapping, Sequence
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
from statetwin.evaluation.aggregate import AggregateScore, MetricStats, aggregate_runs
from statetwin.evaluation.harness import FilterSettings
from statetwin.evaluation.metrics import AcceptanceTargets, load_acceptance_targets
from statetwin.evaluation.report import (
    MetricResult,
    _aggregate_to_dict,
    _code_version,
    _judge,
    _metric_lookup,
    _target_for,
    _unmeasured,
)
from statetwin.evaluation.runs import RunObservations, SamplePair, score_run
from statetwin.sandbox.plants import create_plant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.twinpacks import TwinPack

SCHEMA_VERSION = 1
SEED_ENV = "HOLDOUT_SEED"

# Sandbox clocks count seconds from a scenario's t0; timestamps are pinned to
# one fixed epoch so the same run keeps its identity (as in the harness).
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)

# The two-sided 90% interval is mean +/- z * std with z = Phi^-1(0.95).
_Z_90 = NormalDist().inv_cdf(0.95)


class HoldoutError(ValueError):
    """A loud configuration failure: missing seed, unknown pack, bad wiring."""


# --- Scenario model: plain numbers, never results ----------------------------


@dataclass(frozen=True)
class InputSeries:
    """One plant input over a run: a constant or piecewise-constant segments."""

    constant: float | None = None
    segments: tuple[tuple[float, float, float], ...] = ()  # (start_s, stop_s, value)

    def __post_init__(self) -> None:
        if (self.constant is None) == (not self.segments):
            raise ValueError("an input series needs exactly one of a constant or segments")

    def at(self, t_s: float) -> float:
        if self.segments:
            for start, stop, value in self.segments:
                if start <= t_s < stop:
                    return value
            return self.segments[-1][2]  # zero-order hold past the last segment
        assert self.constant is not None  # narrowed by __post_init__
        return self.constant


@dataclass(frozen=True)
class HoldoutScenario:
    """One sampled case: what varies, as plain numbers — never a result.

    ``run_seed`` is this run's own seed for the sandbox's single randomness
    entry point (plant reset and any variation draw, REQ-SBX-01); it is
    derived from the holdout seed and never written anywhere.
    """

    index: int
    run_seed: int
    plant_params: Mapping[str, float]
    inputs: Mapping[str, InputSeries]
    duration_s: float
    step_s: float

    def __post_init__(self) -> None:
        if self.run_seed < 0:
            raise ValueError(f"run_seed must be non-negative, got {self.run_seed}")
        if self.duration_s <= 0.0 or self.step_s <= 0.0:
            raise ValueError(
                f"duration_s and step_s must be positive, got {self.duration_s}, {self.step_s}"
            )


SampleScenarios = Callable[[int, int], list[HoldoutScenario]]


# --- Wiring: one pack joined to one plant ------------------------------------


@dataclass(frozen=True)
class Prior:
    """A wide, stated prior for a state the pack's ``initial_state`` cannot give.

    ``mean=None`` centres the prior on a first-frame measurement: the
    wiring's ``prior_sensor`` names which sensor (default the surface
    temperature — the one quantity every pack start actually senses).
    """

    std: float
    mean: float | None = None


@dataclass(frozen=True)
class HoldoutWiring:
    """Everything the holdout needs to run one pack against its sandbox plant.

    ``state_names`` is the pack's full filter-state layout in ``step`` order —
    the pack documents it; the layout test pins the wiring to the pack's own
    equations. ``scored_variables`` are the observables scored against plant
    truth; a measured channel without a truth key (a terminal voltage, say)
    is a sensor, not a scored variable.
    """

    name: str  # the pack's key in acceptance/metrics.yaml
    pack_factory: Callable[[], TwinPack]
    plant_name: str
    sample_scenarios: SampleScenarios
    filter_settings: FilterSettings
    state_names: tuple[str, ...]
    priors: Mapping[str, Prior]
    sensor_channels: tuple[int, ...]  # indices into observable_states()
    scored_variables: tuple[str, ...]
    state_for_variable: Mapping[str, str]
    truth_for_variable: Mapping[str, str]
    variable_units: Mapping[str, str]
    metric_aliases: Mapping[str, str] = field(default_factory=dict)
    # Published-value scaling, per scored variable: the filter state's unit
    # to the published variable's unit. The engine's speed state is rad/s
    # while the published variable is a ratio to rated; the wiring states
    # the one conversion instead of the runner guessing it.
    estimate_scale: Mapping[str, float] = field(default_factory=dict)
    # Sensor name -> the plant output key that sensor reads. Identity when
    # the plant's output names match the pack's observable names (bess);
    # the genset plant publishes frequency_hz, not shaft_speed_ratio.
    plant_output_for_sensor: Mapping[str, str] = field(default_factory=dict)
    # Scenario inputs (keyed by plant port) -> the pack's domain inputs.
    # None means identity: the bess scenario inputs are already domain-keyed.
    # The engine's glue feeds the pack the datasheet's load-to-fuel points
    # because the plant's governor, not the scenario, decides the fuel.
    pack_inputs: Callable[[Mapping[str, float]], dict[str, float]] | None = None
    # Sensor scale, per sensor name: the plant output's unit to the sensor's
    # published unit. The genset plant publishes frequency_hz while the
    # pack's speed sensor is a ratio to rated; the wiring states the one
    # conversion. Names absent here read the plant output unchanged (bess).
    sensor_scale: Mapping[str, float] = field(default_factory=dict)
    # The measurement a mean=None prior centres on, per prior state. The
    # default is the surface temperature — the one quantity every pack
    # start actually senses (the Prior docstring's original rule); the
    # engine's priors centre on its own sensors instead.
    prior_sensor: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for mapping_name, mapping in (
            ("state_for_variable", self.state_for_variable),
            ("truth_for_variable", self.truth_for_variable),
            ("variable_units", self.variable_units),
        ):
            missing = set(self.scored_variables) - set(mapping)
            if missing:
                raise HoldoutError(f"wiring '{self.name}': {mapping_name} lacks {sorted(missing)}")
        missing_scale = set(self.scored_variables) - set(self.estimate_scale)
        if missing_scale:
            raise HoldoutError(
                f"wiring '{self.name}': estimate_scale lacks {sorted(missing_scale)}"
            )


# --- The bess wiring ---------------------------------------------------------
#
# Sampled ranges: the published ranges the holdout set draws from. They are
# scenario-set choices, stated here and reviewed against SANDBOX.md section 7 —
# not physical parameters, and not acceptance targets.

# Starting charge: the middle of the cell's usable window; the plant requires
# strictly (0, 1) and the parameter set's voltage window ends at both points.
_BESS_INITIAL_SOC = (0.3, 0.7)
# Weather: the warm half of the pack's tested ambient range (233.15-323.15 K,
# twinpacks/bess/pack.yaml) where the reference scenarios run — the Prada2013
# set is calibrated around its 298.15 K reference, so the cold half would test
# the simulator, not the estimator.
_BESS_AMBIENT_K = (293.15, 323.15)
# Load: +/-0.4 A is about +/-0.17C for the 2.3 Ah reference cell — inside the
# pack's tested -50..100 A, and it keeps a one-hour run inside the plant's
# 2.0-3.6 V window (at most 0.17 SOC of swing from any start in the window).
_BESS_CURRENT_A = (-0.4, 0.4)
_BESS_SEGMENTS = 8
_BESS_DURATION_S = 3600.0
_BESS_STEP_S = 1.0

# The sandbox reference cell's nameplate capacity (Prada2013, shared with the
# plant as nameplate data — the one thing the simulator and the estimator
# share). The pack's BatteryConfig default models a 100 Ah module; against
# the 2.3 Ah cell that would make coulomb counting incomparable.
_BESS_CELL_CAPACITY_AS = 2.3 * 3600.0


def sample_bess_scenarios(seed: int, runs: int) -> list[HoldoutScenario]:
    """Expand the holdout seed into `runs` battery scenarios.

    Spawned seed streams are prefix-stable: scenario k is the same whether
    the gate asks for 10 runs or 100, so a longer gate never re-rolls the
    cases a shorter one scored.
    """
    if runs < 1:
        raise HoldoutError(f"a holdout needs at least one run, got {runs}")
    children = np.random.SeedSequence(entropy=seed).spawn(runs)
    scenarios = []
    for index, child in enumerate(children):
        rng = np.random.default_rng(child)
        initial_soc = float(rng.uniform(*_BESS_INITIAL_SOC))
        ambient_k = float(rng.uniform(*_BESS_AMBIENT_K))
        bounds = np.linspace(0.0, _BESS_DURATION_S, _BESS_SEGMENTS + 1)
        segments = tuple(
            (float(bounds[k]), float(bounds[k + 1]), float(rng.uniform(*_BESS_CURRENT_A)))
            for k in range(_BESS_SEGMENTS)
        )
        scenarios.append(
            HoldoutScenario(
                index=index,
                run_seed=int(child.generate_state(1, np.uint32)[0]),
                plant_params={"initial_soc": initial_soc},
                inputs={
                    "current": InputSeries(segments=segments),
                    "ambient_temperature": InputSeries(constant=ambient_k),
                },
                duration_s=_BESS_DURATION_S,
                step_s=_BESS_STEP_S,
            )
        )
    return scenarios


def bess_wiring() -> HoldoutWiring:
    """The battery wiring: the shipped pack against the PyBaMM reference cell.

    Stated choices (reviewed against SANDBOX.md section 7):

    - Capacity is the reference cell's nameplate (see the constant above);
      every other pack parameter stays at its sourced default.
    - measurement_std is the sensors' published noise (the regression
      scenarios' sensor sections: 0.002 V, 0.3 K).
    - process_std is the per-step model-mismatch allowance, stated here:
      coulomb counting is exact given the known current; the polarisation
      and thermal states get the stated slack.
    - Priors: the pack's initial_state honestly starts only the surface
      temperature; the wiring adds wide, stated priors for the hidden
      states. A wide start is the correct answer while the filter converges.
    """
    from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack

    def pack_factory() -> BatteryEstimatorPack:
        return BatteryEstimatorPack(BatteryConfig(capacity_as=_BESS_CELL_CAPACITY_AS))

    return HoldoutWiring(
        name="bess",
        pack_factory=pack_factory,
        plant_name="battery",
        sample_scenarios=sample_bess_scenarios,
        filter_settings=FilterSettings(
            process_std={
                "soc": 1e-7,
                "V1": 1e-3,
                "cell_core_temperature": 0.05,
                "surface_temperature": 0.05,
            },
            measurement_std={"terminal_voltage": 0.002, "surface_temperature": 0.3},
        ),
        # The pack's documented state layout: x = [soc, V1, Tc, Ts].
        state_names=("soc", "V1", "cell_core_temperature", "surface_temperature"),
        priors={
            "soc": Prior(mean=0.5, std=0.2),  # wide: the pack refuses to guess soc
            "V1": Prior(mean=0.0, std=0.01),
            "cell_core_temperature": Prior(std=0.5),  # starts with the surface
        },
        sensor_channels=(0, 1),
        scored_variables=("surface_temperature", "soc", "cell_core_temperature_max"),
        state_for_variable={
            "surface_temperature": "surface_temperature",
            "soc": "soc",
            "cell_core_temperature_max": "cell_core_temperature",
        },
        truth_for_variable={
            "surface_temperature": "surface_temperature",
            "soc": "soc",
            "cell_core_temperature_max": "core_temperature",
        },
        variable_units={
            "terminal_voltage": "V",
            "surface_temperature": "K",
            "soc": "1",
            "cell_core_temperature_max": "K",
        },
        # The pack's observable is cell_core_temperature_max; the metrics file
        # names the bound cell_core_temperature_rmse_k. The alias is wiring —
        # the bound itself lives only in the yaml.
        metric_aliases={"cell_core_temperature_max_rmse_k": "cell_core_temperature_rmse_k"},
        # The bess filter states are already in the published units.
        estimate_scale={
            "surface_temperature": 1.0,
            "soc": 1.0,
            "cell_core_temperature_max": 1.0,
        },
    )


# --- The engine wiring -------------------------------------------------------
#
# Sampled ranges: the published ranges the holdout set draws from. They are
# scenario-set choices, stated here and reviewed against SANDBOX.md section 7 —
# not physical parameters, and not acceptance targets.

# Load: the middle of the genset's load range. The plant rejects negative
# loads and the pack's domain ends at rated power; the datasheet's own
# points stop at 100 %, so the sampled band is 10-90 % of rated.
_ENGINE_RATED_POWER_W = 1.0e6  # nameplate: EM0777-01, shared with the pack
_ENGINE_LOAD_FRACTION = (0.1, 0.9)
# Weather: the pack's tested ambient range (233.15-323.15 K); the genset
# plant takes ambient as a constructor setting, held constant per run.
_ENGINE_AMBIENT_K = 298.15  # the datasheet's reference ambient class
_ENGINE_SEGMENTS = 8
_ENGINE_DURATION_S = 1800.0
_ENGINE_STEP_S = 1.0


def sample_engine_scenarios(seed: int, runs: int) -> list[HoldoutScenario]:
    """Expand the holdout seed into `runs` genset scenarios.

    Spawned seed streams are prefix-stable, as in the bess sampler: scenario
    k is the same whether the gate asks for 10 runs or 100.
    """
    if runs < 1:
        raise HoldoutError(f"a holdout needs at least one run, got {runs}")
    children = np.random.SeedSequence(entropy=seed).spawn(runs)
    scenarios = []
    for index, child in enumerate(children):
        rng = np.random.default_rng(child)
        bounds = np.linspace(0.0, _ENGINE_DURATION_S, _ENGINE_SEGMENTS + 1)
        segments = tuple(
            (
                float(bounds[k]),
                float(bounds[k + 1]),
                float(rng.uniform(*_ENGINE_LOAD_FRACTION)) * _ENGINE_RATED_POWER_W,
            )
            for k in range(_ENGINE_SEGMENTS)
        )
        scenarios.append(
            HoldoutScenario(
                index=index,
                run_seed=int(child.generate_state(1, np.uint32)[0]),
                # The genset plant publishes no variation distributions
                # (module docstring): the scenario draws nothing.
                plant_params={},
                inputs={
                    # The plant's load port, in W.
                    "p_load": InputSeries(segments=segments),
                    "ambient_temperature": InputSeries(constant=_ENGINE_AMBIENT_K),
                },
                duration_s=_ENGINE_DURATION_S,
                step_s=_ENGINE_STEP_S,
            )
        )
    return scenarios


def _datasheet_fuel_w(load_w: float) -> float:
    """Fuel power the EM0777-01 datasheet points assign to a genset load.

    The same four cited points the I05-4 reference-system glue uses: the
    governor, not the scenario, decides the plant's actual fuel, so the
    estimator's fuel input is the datasheet's steady-state figure for the
    commanded load. The plant's own fuel differs by its stated friction
    assumption — that mismatch is model mismatch the filter absorbs (the
    shaft speed is a direct sensor).
    """
    load_fractions = (0.0, 0.25, 0.50, 0.75, 1.00)
    fuel_l_per_h = (0.0, 74.0, 126.7, 183.0, 249.0)
    fuel_power_w = tuple(litres * 0.850 * 42.780e6 / 3600.0 for litres in fuel_l_per_h)
    return float(np.interp(load_w / _ENGINE_RATED_POWER_W, load_fractions, fuel_power_w))


def engine_wiring() -> HoldoutWiring:
    """The generator wiring: the shipped pack against the genset plant.

    Stated choices (reviewed against SANDBOX.md section 7):

    - The scenario drives the plant's load port; the pack's fuel input is
      the datasheet's steady-state figure for that load (`pack_inputs`
      below), because the plant's governor — not the scenario — decides
      the fuel. The plant's actual fuel differs by its stated friction
      assumption; that mismatch is model mismatch the filter absorbs.
    - measurement_std reuses the pack's own stated speed-sensor band
      (1 % of rated, initial_state) and the I05-4 glue's assumed 1 K
      thermocouple noise.
    - process_std is the per-step model-mismatch allowance, the I05-4
      glue's stated values: the speed state carries the governor's
      unmodelled action, the thermal states the exhaust-shape slack.
    - Priors: the pack's initial_state honestly starts nothing under the
      filter-state names (it publishes the measured speed ratio and the
      lagged thermocouple reading); the wiring adds wide, stated priors
      for all four states, centred on the first frame's sensors where one
      exists.
    """
    from statetwin.twinpacks.gen import GeneratorEstimatorPack

    def pack_factory() -> GeneratorEstimatorPack:
        return GeneratorEstimatorPack()

    def pack_inputs(scenario_inputs: Mapping[str, float]) -> dict[str, float]:
        return {
            "fuel_power": _datasheet_fuel_w(scenario_inputs["p_load"]),
            "load_power": scenario_inputs["p_load"],
            "ambient_temperature": scenario_inputs["ambient_temperature"],
        }

    return HoldoutWiring(
        name="engine",
        pack_factory=pack_factory,
        plant_name="reciprocating_engine",
        sample_scenarios=sample_engine_scenarios,
        filter_settings=FilterSettings(
            process_std={"omega": 1.0, "pr_im": 0.2, "T_exh": 5.0, "T_sens": 1.0},
            measurement_std={"shaft_speed_ratio": 0.01, "exhaust_temperature": 1.0},
        ),
        # The pack's documented state layout: x = [omega, pr_im, T_exh, T_sens].
        state_names=("omega", "pr_im", "T_exh", "T_sens"),
        priors={
            "omega": Prior(std=1.0),  # centres on the speed sensor (rad/s)
            "pr_im": Prior(mean=1.0, std=0.3),  # wide: no boost sensor
            "T_exh": Prior(std=25.0),  # centres on the thermocouple
            "T_sens": Prior(std=1.0),  # centres on the thermocouple
        },
        sensor_channels=(0, 2),
        scored_variables=("shaft_speed_ratio", "exhaust_temperature"),
        state_for_variable={
            "shaft_speed_ratio": "omega",
            "exhaust_temperature": "T_exh",
        },
        truth_for_variable={
            "shaft_speed_ratio": "speed_pu",
            "exhaust_temperature": "exhaust_temperature_k",
        },
        variable_units={
            "shaft_speed_ratio": "1",
            "exhaust_temperature": "K",
        },
        # The speed state is rad/s; the published variable is a ratio to
        # rated. The wiring states the one conversion; the exhaust state
        # is already in kelvin.
        estimate_scale={
            "shaft_speed_ratio": 1.0 / 1500.0 / (2.0 * np.pi / 60.0),
            "exhaust_temperature": 1.0,
        },
        # The genset plant publishes frequency_hz, not shaft_speed_ratio.
        plant_output_for_sensor={
            "shaft_speed_ratio": "frequency_hz",
            "exhaust_temperature": "exhaust_temperature_k",
        },
        # The plant's speed sensor is a frequency; the pack's is a ratio to
        # rated (50 Hz synchronous). The wiring states the one conversion.
        sensor_scale={"shaft_speed_ratio": 1.0 / 50.0},
        # The speed prior centres on the speed sensor; the thermal priors
        # on the thermocouple. The engine has no surface sensor.
        prior_sensor={
            "omega": "shaft_speed_ratio",
            "T_exh": "exhaust_temperature",
            "T_sens": "exhaust_temperature",
        },
        pack_inputs=pack_inputs,
    )


_WIRINGS: Mapping[str, HoldoutWiring] = {"bess": bess_wiring(), "engine": engine_wiring()}


# --- Running one pack ---------------------------------------------------------


def _input_profile(inputs: Mapping[str, InputSeries]) -> Callable[[float], dict[str, float]]:
    def profile(t_s: float) -> dict[str, float]:
        return {name: series.at(t_s) for name, series in inputs.items()}

    return profile


def _initial_distribution(
    pack: TwinPack, wiring: HoldoutWiring, frame: MeasurementFrame
) -> StateDistribution:
    """The pack's own honest start, widened to the full filter-state layout."""
    base = pack.initial_state(frame)
    given_mean = dict(zip(base.names, (float(value) for value in base.mean), strict=False))
    given_std = dict(zip(base.names, (float(value) for value in base.std), strict=False))
    names: list[str] = []
    means: list[float] = []
    stds: list[float] = []
    for state_name in wiring.state_names:
        if state_name in given_mean:
            means.append(given_mean[state_name])
            stds.append(given_std[state_name])
        else:
            prior = wiring.priors.get(state_name)
            if prior is None:
                raise HoldoutError(
                    f"wiring '{wiring.name}': the pack starts no '{state_name}' state and "
                    "the wiring states no prior for it"
                )
            sensor_name = wiring.prior_sensor.get(state_name, "surface_temperature")
            sensor_value = next(
                (m.value for m in frame.measurements if m.variable == sensor_name), None
            )
            # Centre in the state's unit: a sensor published in a different
            # unit (the speed ratio vs the rad/s state) is divided by the
            # scored variable's estimate_scale, the same conversion the
            # published estimate applies in reverse.
            scale = next(
                (
                    wiring.estimate_scale[variable]
                    for variable, state in wiring.state_for_variable.items()
                    if state == state_name
                ),
                1.0,
            )
            mean = (
                prior.mean
                if prior.mean is not None
                else (sensor_value / scale if sensor_value is not None else None)
            )
            if mean is None:
                raise HoldoutError(
                    f"wiring '{wiring.name}': the prior for '{state_name}' centres on the "
                    f"'{sensor_name}' measurement, but the first frame has none"
                )
            means.append(float(mean))
            stds.append(prior.std)
        names.append(state_name)
    return StateDistribution(names=names, mean=means, std=stds)


def _build_filter(
    initial: StateDistribution,
    sensor_names: Sequence[str],
    settings: FilterSettings,
    predict,
    measure,  # noqa: ANN001 - the pack_callables pair
) -> UnscentedKalmanFilter:
    missing_process = [name for name in initial.names if name not in settings.process_std]
    missing_measurement = [name for name in sensor_names if name not in settings.measurement_std]
    if missing_process or missing_measurement:
        raise HoldoutError(
            f"filter settings are incomplete: process_std needs {missing_process or '[]'}, "
            f"measurement_std needs {missing_measurement or '[]'}"
        )
    return UnscentedKalmanFilter(
        names=list(initial.names),
        initial_mean=np.asarray(initial.mean, dtype=float),
        initial_cov=np.diag(np.asarray(initial.std, dtype=float) ** 2),
        process_noise=np.diag([settings.process_std[name] ** 2 for name in initial.names]),
        measurement_noise=np.diag([settings.measurement_std[name] ** 2 for name in sensor_names]),
        predict=predict,
        measure=measure,
        alpha=settings.alpha,
        beta=settings.beta,
        kappa=settings.kappa,
    )


def _run_scenario(
    wiring: HoldoutWiring, pack: TwinPack, scenario: HoldoutScenario
) -> RunObservations:
    """One sampled case: simulate the plant, feed the engine, pair with truth.

    The engine never sees the truth — sensors only; truth is read solely to
    pair estimates after the fact, as the harness and recorder do.
    """
    plant = create_plant(wiring.plant_name, **scenario.plant_params)
    config = RunConfig(
        step_s=scenario.step_s, duration_s=scenario.duration_s, seed=scenario.run_seed
    )
    result = FixedStepRunner(plant, config, inputs=_input_profile(scenario.inputs)).run()
    steps = len(result.times) - 1
    if steps < 1:
        raise HoldoutError(f"holdout run {scenario.index}: needs at least one estimation step")

    domain = pack.domain()
    input_names = list(domain.input_ranges)
    observable = list(pack.observable_states())
    sensor_names = [observable[channel] for channel in wiring.sensor_channels]
    missing_units = [
        name
        for name in set(sensor_names) | set(wiring.scored_variables)
        if name not in wiring.variable_units
    ]
    if missing_units:
        raise HoldoutError(f"wiring '{wiring.name}': variable_units lacks {missing_units}")
    parameters = np.array(
        [parameter.value for parameter in pack.parameters().values()], dtype=float
    )
    predict, measure = pack_callables(
        pack, parameters, sensor_channels=list(wiring.sensor_channels)
    )
    policy = ValidityPolicy(input_ranges=domain.input_ranges)

    frame = MeasurementFrame(
        asset_id="holdout",
        measurements=[
            Measurement(
                asset_id="holdout",
                variable=name,
                value=float(result.outputs[0][wiring.plant_output_for_sensor.get(name, name)])
                * wiring.sensor_scale.get(name, 1.0),
                unit=wiring.variable_units[name],
                measured_at=_EPOCH,
                received_at=_EPOCH,
                quality=Quality.GOOD,
            )
            for name in sensor_names
        ],
    )
    filt = _build_filter(
        _initial_distribution(pack, wiring, frame),
        sensor_names,
        wiring.filter_settings,
        predict,
        measure,
    )

    pairs: list[SamplePair] = []
    out_of_domain_steps = 0
    out_of_domain_flagged = 0
    n_estimates = 0
    n_traceable = 0
    for i in range(1, len(result.times)):
        t_s = result.times[i]
        timestamp = _EPOCH + timedelta(seconds=t_s)
        window = DataWindow(start=_EPOCH + timedelta(seconds=result.times[0]), end=timestamp)
        values = {name: series.at(t_s) for name, series in scenario.inputs.items()}
        pack_u = wiring.pack_inputs(values) if wiring.pack_inputs else values
        u_vector = np.array([pack_u[name] for name in input_names], dtype=float)
        sensor_values = np.array(
            [
                float(result.outputs[i][wiring.plant_output_for_sensor.get(name, name)])
                * wiring.sensor_scale.get(name, 1.0)
                for name in sensor_names
            ],
            dtype=float,
        )
        distribution, verdict = guarded_step(
            filt,
            u=u_vector,
            dt=scenario.step_s,
            measurement=sensor_values,
            policy=policy,
            inputs=pack_u,
        )
        if any(not domain.input_ranges[name].contains(pack_u[name]) for name in input_names):
            out_of_domain_steps += 1
            if verdict.validity is not Validity.IN_DOMAIN:
                out_of_domain_flagged += 1

        for variable in wiring.scored_variables:
            key = wiring.truth_for_variable[variable]
            if key not in result.states[i]:
                raise HoldoutError(
                    f"holdout run {scenario.index}: the plant truth has no '{key}' "
                    f"for scored variable '{variable}' (state keys: {sorted(result.states[i])})"
                )
            truth = float(result.states[i][key])
            if distribution is None:
                pairs.append(SamplePair(variable=variable, truth=truth, estimate=None))
                continue
            index = distribution.names.index(wiring.state_for_variable[variable])
            mean = float(distribution.mean[index]) * wiring.estimate_scale[variable]
            std = float(distribution.std[index]) * wiring.estimate_scale[variable]
            estimate = Estimate(
                asset_id="holdout",
                variable=variable,
                value=mean,
                unit=wiring.variable_units[variable],
                interval_90=Interval(lower=mean - _Z_90 * std, upper=mean + _Z_90 * std),
                validity=verdict.validity,
                reason=verdict.reason,
                timestamp=timestamp,
                expires_at=timestamp + timedelta(seconds=scenario.step_s),
                model_version=pack.info.version,
                evidence_level=pack.info.evidence_level,
                data_window=window,
            )
            pairs.append(SamplePair(variable=variable, truth=truth, estimate=estimate))
            n_estimates += 1
            if estimate.model_version and estimate.data_window is not None:
                n_traceable += 1
    return RunObservations(
        pairs=pairs,
        steps=steps,
        out_of_domain_steps=out_of_domain_steps,
        out_of_domain_flagged=out_of_domain_flagged,
        n_estimates=n_estimates,
        n_traceable=n_traceable,
    )


# --- Judging and the output ---------------------------------------------------


def holdout_status(metrics: Sequence[MetricResult]) -> str:
    """``fail`` when a metric with a target fails; ``unmeasured`` never fails.

    The status comes only from acceptance/metrics.yaml: no bound in code can
    create a failure, and no missing bound creates a pass either — it is
    reported as unmeasured for the gate review to read (REQ-EVL-03).
    """
    return "fail" if any(metric.status == "fail" for metric in metrics) else "pass"


def evaluate_holdout_metrics(
    aggregate: AggregateScore,
    targets: AcceptanceTargets,
    *,
    wiring: HoldoutWiring,
) -> list[MetricResult]:
    """Judge one pack's aggregate against the metrics file.

    report.py's private lookup and judging are reused deliberately: the
    holdout must judge exactly as the report does, so pass/fail has one
    source of truth rather than a second implementation to drift.
    """
    lookup = _metric_lookup(aggregate, wiring.variable_units)
    lookup = {wiring.metric_aliases.get(name, name): entry for name, entry in lookup.items()}
    n_runs = float(aggregate.n_runs)
    lookup["holdout_runs_per_pack"] = (MetricStats(median=n_runs, worst_tail=n_runs), "common")
    results = [
        _judge(name, stats, _target_for(targets, wiring.name, name), scope)
        for name, (stats, scope) in lookup.items()
    ]
    seen = set(lookup)
    for name in targets.common:
        if name not in seen:
            results.append(_unmeasured(name, "common"))
    for name in targets.packs.get(wiring.name, {}):
        if name not in seen:
            results.append(_unmeasured(name, "pack"))
    return results


def run_holdout(
    packs: Sequence[str],
    runs: int,
    seed: int,
    *,
    metrics_path: str,
    wirings: Mapping[str, HoldoutWiring],
) -> dict:
    """Run the requested packs on their holdout sets; return the output dict.

    Pure with respect to the seed: the same seed gives the same dict, and
    nothing derived from the seed (the seed itself, the per-run seeds, the
    cases) is in the output — only per-pack totals judged by the yaml.
    """
    if runs < 1:
        raise HoldoutError(f"a holdout needs at least one run, got {runs}")
    targets = load_acceptance_targets(metrics_path)

    if "all" in packs:
        if len(packs) > 1:
            raise HoldoutError("'all' cannot be combined with named packs")
        selected = sorted(set(targets.packs) & set(wirings))
        skipped = {
            name: "acceptance targets but no pack wiring"
            for name in sorted(set(targets.packs) - set(wirings))
        }
    else:
        unknown = [name for name in packs if name not in wirings]
        if unknown:
            known = ", ".join(sorted(wirings)) or "none"
            raise HoldoutError(
                f"unknown pack(s) {', '.join(unknown)}; wired packs: {known} (or use 'all')"
            )
        selected = list(dict.fromkeys(packs))
        skipped = {}

    out_packs: dict[str, dict] = {}
    for name in selected:
        wiring = wirings[name]
        pack = wiring.pack_factory()
        scenarios = wiring.sample_scenarios(seed, runs)
        scores = [score_run(_run_scenario(wiring, pack, scenario)) for scenario in scenarios]
        aggregate = aggregate_runs(scores)
        metrics = evaluate_holdout_metrics(aggregate, targets, wiring=wiring)
        out_packs[name] = {
            "pack": {
                "name": pack.info.name,
                "version": pack.info.version,
                "device_type": pack.info.device_type,
                "evidence_level": pack.info.evidence_level,
            },
            "code_version": _code_version(),
            "n_runs": aggregate.n_runs,
            "status": holdout_status(metrics),
            "metrics": [metric.to_dict() for metric in metrics],
            "aggregate": _aggregate_to_dict(aggregate),
        }

    output: dict = {
        "schema_version": SCHEMA_VERSION,
        "status": (
            "fail" if any(pack["status"] == "fail" for pack in out_packs.values()) else "pass"
        ),
        "metrics_file": str(metrics_path),
        "metrics_status": str(targets.status or "unspecified"),
        "packs": out_packs,
    }
    if skipped:
        output["skipped"] = skipped
    return output


# --- The command ---------------------------------------------------------------


def main(
    argv: Sequence[str] | None = None,
    *,
    wirings: Mapping[str, HoldoutWiring] | None = None,
) -> int:
    """Run the holdout; write the summary. Exit 1 when the status is fail."""
    parser = argparse.ArgumentParser(
        prog="python -m statetwin.evaluation.holdout",
        description=(
            "Gate scoring from the HOLDOUT_SEED environment seed: run wired packs on "
            "sampled scenarios, judged only by acceptance/metrics.yaml. The output "
            "carries no seed and no single-case results. Exits 1 when the status is fail."
        ),
    )
    parser.add_argument("--packs", required=True, nargs="+", help="pack keys (e.g. bess) or 'all'")
    parser.add_argument("--runs", type=int, default=100, help="holdout runs per pack")
    parser.add_argument("--metrics", default="acceptance/metrics.yaml")
    parser.add_argument("--out", default=".factory/holdout.json")

    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    wirings = _WIRINGS if wirings is None else wirings

    seed_text = os.environ.get(SEED_ENV, "").strip()
    if not seed_text:
        raise HoldoutError(
            f"the holdout needs an integer seed in the {SEED_ENV} environment variable; "
            "the seed stays secret and is never written to the output"
        )
    seed = int(seed_text)

    if "all" not in args.packs:
        unknown = [name for name in args.packs if name not in wirings]
        if unknown:
            known = ", ".join(sorted(wirings)) or "none"
            parser.error(f"unknown pack(s) {', '.join(unknown)}; wired packs: {known}")

    output = run_holdout(args.packs, args.runs, seed, metrics_path=args.metrics, wirings=wirings)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print(f"status: {output['status']}")
    return 0 if output["status"] == "pass" else 1


if __name__ == "__main__":  # pragma: no cover - manual runs
    raise SystemExit(main())
