"""The fixed-step runner: the simulation clock and the run seed.

The runner owns everything a plant must not: the clock, the input
profile call and the run's single random generator (REQ-SBX-01). Every
randomness source in a sandbox run — plant variation (I02-7), sensor
effects (I02-3), faults (I02-4) — draws from the generator created
here from the seed; nothing reads numpy's global random state, so two
runs with one seed are identical on the same platform and dependency
versions.

Determinism rests on two habits this module keeps everywhere:

- float64 arithmetic in a fixed operation order (no reductions whose
  order could vary, no parallel accumulation);
- exact step arithmetic: the time of step i is `t0 + (i + 1) * step`,
  never a sum of accumulated additions, so the clock cannot drift.
"""

from __future__ import annotations

import inspect
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import numpy as np

from statetwin.sandbox.controller import Controller, validate_setpoints
from statetwin.sandbox.faults import FaultSchedule
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.variation import PlantVariation

InputProfile = Callable[[float], Mapping[str, float]]
"""Seconds since simulation start -> the inputs the plant is fed.

I02-5's load profiles (checkpoint drops, pulses, daily inference curves)
implement this; a plain function or lambda works too.
"""

RunSink = Callable[[float, dict[str, float], dict[str, float]], None]
"""An observer of each sample: (t_s, truth state, plant outputs).

The recorder (I02-2, REQ-SBX-02) is one sink. A sink only watches the
run: it must not mutate what it is handed or draw randomness, or the
run's determinism guarantee (REQ-SBX-01) is void.
"""


def _zero_inputs(t_s: float) -> Mapping[str, float]:
    return {}


def _varied_plant(
    plant: Plant,
    variation: PlantVariation,
    rng: np.random.Generator,
    base_kwargs: Mapping[str, object],
) -> tuple[Plant, dict[str, float]]:
    """Draw the varied parameters and rebuild the plant on them (REQ-SBX-03).

    The plant is rebuilt from `base_kwargs` (the caller's fixed settings)
    with the drawn values overriding the varied ones, so variation changes
    nothing the caller did not ask to vary. Varied names must be
    constructor keywords of the plant, so a typo in a scenario is an error
    at run start, not a silently unvaried plant.
    """
    drawn = variation.draw(rng)
    known = set(inspect.signature(type(plant).__init__).parameters) - {"self"}
    unknown = sorted(set(drawn) - known)
    if unknown:
        name = getattr(plant, "name", type(plant).__name__)
        raise ValueError(
            f"plant '{name}' has no parameter(s) {unknown} to vary; "
            f"known parameters: {sorted(known)}"
        )
    return type(plant)(**{**base_kwargs, **drawn}), drawn


@dataclass(frozen=True)
class RunConfig:
    """One run's clock and seed. Validation happens here, once."""

    step_s: float
    duration_s: float
    seed: int
    t0_s: float = 0.0

    def __post_init__(self) -> None:
        if not (self.step_s > 0.0) or not math.isfinite(self.step_s):
            raise ValueError(f"step_s must be a positive finite number, got {self.step_s}")
        if self.duration_s < 0.0 or not math.isfinite(self.duration_s):
            raise ValueError(
                f"duration_s must be a non-negative finite number, got {self.duration_s}"
            )
        if isinstance(self.seed, bool) or not isinstance(self.seed, int) or self.seed < 0:
            raise ValueError(f"seed must be a non-negative integer, got {self.seed!r}")
        if not math.isfinite(self.t0_s):
            raise ValueError(f"t0_s must be finite, got {self.t0_s}")

    @property
    def n_steps(self) -> int:
        """The number of whole fixed steps in the horizon.

        A duration that is not a whole number of steps rounds to the
        nearest step count; the step itself never stretches.
        """
        return round(self.duration_s / self.step_s)


@dataclass
class RunResult:
    """What one run produced: the truth, recorded at t0 and after each step.

    I02-2's recorder writes `states` to the truth file; I02-3 adds a
    parallel measurement channel derived from `outputs`. Until then,
    `to_json` is the canonical serialization used for byte-identical
    determinism checks.
    """

    config: RunConfig
    times: list[float] = field(default_factory=list)
    states: list[dict[str, float]] = field(default_factory=list)
    outputs: list[dict[str, float]] = field(default_factory=list)
    # The plant parameters this run drew from their distributions
    # (REQ-SBX-03). Empty when the run stated no variation. I02-2's
    # recorder writes this to the truth file alongside `states`.
    drawn_parameters: dict[str, float] = field(default_factory=dict)

    def to_json(self) -> str:
        """Canonical JSON of the run: same run, same string, byte for byte.

        Python's json module serializes floats with repr, which round-trips
        the exact double, so byte equality here means bit equality.
        """
        return json.dumps(
            {
                "step_s": self.config.step_s,
                "duration_s": self.config.duration_s,
                "seed": self.config.seed,
                "t0_s": self.config.t0_s,
                "times": self.times,
                "states": self.states,
                "outputs": self.outputs,
                "drawn_parameters": self.drawn_parameters,
            },
            sort_keys=True,
            separators=(",", ":"),
        )


class FixedStepRunner:
    """Runs a plant on a fixed-step clock under one seed."""

    def __init__(
        self,
        plant: Plant,
        config: RunConfig,
        inputs: InputProfile = _zero_inputs,
        sink: RunSink | None = None,
        variation: PlantVariation | None = None,
        plant_kwargs: Mapping[str, object] | None = None,
        controller: Controller | None = None,
        faults: FaultSchedule | None = None,
    ) -> None:
        self.plant = plant
        self.config = config
        self.inputs = inputs
        # Observational only: when None (the default) the run behaves
        # exactly as before the sink existed (REQ-SBX-01 tests keep
        # passing unchanged).
        self.sink = sink
        self.variation = variation
        # The external controller seam (REQ-SBX-07): when None (the
        # default) the run behaves exactly as without one. A controller
        # sees the plant's observable outputs only — never `state()` or
        # any other truth — and its validated setpoints merge into the
        # plant's inputs for the step.
        self.controller = controller
        # Fixed constructor settings the plant is rebuilt with when
        # variation redraws the varied ones (I02-6 passes YAML settings
        # through here).
        self.plant_kwargs = dict(plant_kwargs) if plant_kwargs else {}
        # Equipment faults on a schedule (I02-4, REQ-SBX-05). Purely
        # additive: when None (the default) the run behaves exactly as
        # before the fault seam existed.
        self.faults = faults
        # The run's single controlled randomness entry point (REQ-SBX-01):
        # reset, and from I02-3/I02-4 the sensor and fault models, all draw
        # from this one generator.
        self.rng = np.random.default_rng(config.seed)

    def run(self) -> RunResult:
        """Reset the plant and step it to the end of the horizon."""
        result = RunResult(config=self.config)
        if self.faults is not None:
            # Same seam as the sensors: any randomness the fault
            # schedule draws comes from the run's single generator
            # (REQ-SBX-01).
            self.faults.reset(self.rng)
        # Plant variation draws first, from the run's single generator
        # (REQ-SBX-01): same seed, same plant; the drawn values are truth
        # (REQ-SBX-03).
        plant = self.plant
        if self.variation is not None:
            plant, result.drawn_parameters = _varied_plant(
                self.plant, self.variation, self.rng, self.plant_kwargs
            )
        initial = plant.reset(self.rng)
        result.times.append(self.config.t0_s)
        result.states.append(dict(initial))
        result.outputs.append(dict(plant.outputs()))
        self._notify_sink(result)

        for i in range(self.config.n_steps):
            t = self.config.t0_s + i * self.config.step_s
            inputs = self.inputs(t)
            if not isinstance(inputs, Mapping):
                raise TypeError(
                    f"input profile must return a mapping of name to value, "
                    f"got {type(inputs).__name__} at t={t}"
                )
            inputs = dict(inputs)
            if self.controller is not None:
                # REQ-SBX-07: the controller faces the equipment through
                # outputs() — the observable surface — never state(). It
                # gets a fresh mapping, so it cannot mutate the run's
                # recorded data and void REQ-SBX-01 determinism.
                measurements = dict(plant.outputs())
                answer = self.controller.step(t, measurements)
                inputs.update(validate_setpoints(answer, profile_inputs=inputs))
            if self.faults is not None:
                # Faults active on this step patch the plant and may
                # return adjusted inputs (REQ-SBX-05). They act after
                # the controller: a degraded unit receives whatever it
                # is commanded, so reduced_efficiency scales the final
                # commanded power.
                inputs = self.faults.before_step(t, inputs, plant)
            plant.step(dict(inputs), self.config.step_s)
            result.times.append(self.config.t0_s + (i + 1) * self.config.step_s)
            result.states.append(dict(plant.state()))
            result.outputs.append(dict(plant.outputs()))
            self._notify_sink(result)
        return result

    def _notify_sink(self, result: RunResult) -> None:
        """Hand the newest sample to the sink, after it is in the result."""
        if self.sink is None:
            return
        i = len(result.times) - 1
        self.sink(result.times[i], result.states[i], result.outputs[i])
