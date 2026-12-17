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

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import numpy as np

from statetwin.sandbox.plants.base import Plant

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
    ) -> None:
        self.plant = plant
        self.config = config
        self.inputs = inputs
        # Observational only: when None (the default) the run behaves
        # exactly as before the sink existed (REQ-SBX-01 tests keep
        # passing unchanged).
        self.sink = sink
        # The run's single controlled randomness entry point (REQ-SBX-01):
        # reset, and from I02-3/I02-4 the sensor and fault models, all draw
        # from this one generator.
        self.rng = np.random.default_rng(config.seed)

    def run(self) -> RunResult:
        """Reset the plant and step it to the end of the horizon."""
        result = RunResult(config=self.config)
        initial = self.plant.reset(self.rng)
        result.times.append(self.config.t0_s)
        result.states.append(dict(initial))
        result.outputs.append(dict(self.plant.outputs()))
        self._notify_sink(result)

        for i in range(self.config.n_steps):
            t = self.config.t0_s + i * self.config.step_s
            inputs = self.inputs(t)
            if not isinstance(inputs, Mapping):
                raise TypeError(
                    f"input profile must return a mapping of name to value, "
                    f"got {type(inputs).__name__} at t={t}"
                )
            self.plant.step(dict(inputs), self.config.step_s)
            result.times.append(self.config.t0_s + (i + 1) * self.config.step_s)
            result.states.append(dict(self.plant.state()))
            result.outputs.append(dict(self.plant.outputs()))
            self._notify_sink(result)
        return result

    def _notify_sink(self, result: RunResult) -> None:
        """Hand the newest sample to the sink, after it is in the result."""
        if self.sink is None:
            return
        i = len(result.times) - 1
        self.sink(result.times[i], result.states[i], result.outputs[i])
