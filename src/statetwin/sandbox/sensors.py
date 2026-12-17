"""Virtual sensors: the eight measurement effects of REQ-SBX-04.

A virtual sensor wraps one true output channel of a plant and turns it
into the measurement an estimator would receive. `SensorSpec` switches
each effect on; left at its default, an effect is absent, so a test or
scenario isolates any one of them:

- noise: additive Gaussian with standard deviation `noise_std`
- bias: a constant additive offset
- drift: an offset that grows as `drift_rate_per_s` times the time
  since the sensor's first sample
- delay: the reading arrives `delay_s` later, a whole number of steps
- dropout: the reading is missing with probability `dropout_probability`
- stuck: from `stuck_after_s` on, the sensor repeats its last sampled value
- quantisation: the value rounds to a multiple of `quantisation_step`
- clock offset: the reading is timestamped `clock_offset_s` away from
  the true time

Effects compose in a fixed order inside `VirtualSensor`: the sensor
samples the true value, applies drift, bias, noise and quantisation,
decides dropout, holds the value when stuck, queues it for `delay_s`,
and stamps the reading with the offset clock. Randomness comes only
from the `numpy.random.Generator` handed to `reset` — the runner's
seeded generator (REQ-SBX-01), never numpy's global state. Draw order
is fixed: the noise draw, then the dropout uniform, at sample time.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, fields

import numpy as np


class UnknownEffectError(ValueError):
    """A sensor configuration named an effect that does not exist."""


@dataclass(frozen=True)
class SensorSpec:
    """The eight sensor effects, each neutral by default.

    SI units throughout: seconds for the time effects, seconds⁻¹ for the
    drift rate; the value effects carry the channel's own unit.
    """

    noise_std: float = 0.0
    bias: float = 0.0
    drift_rate_per_s: float = 0.0
    delay_s: float = 0.0
    dropout_probability: float = 0.0
    stuck_after_s: float | None = None
    quantisation_step: float = 0.0
    clock_offset_s: float = 0.0

    def __post_init__(self) -> None:
        if not (self.noise_std >= 0.0) or not math.isfinite(self.noise_std):
            raise ValueError(
                f"noise_std must be a non-negative finite number, got {self.noise_std}"
            )
        if not math.isfinite(self.bias):
            raise ValueError(f"bias must be finite, got {self.bias}")
        if not math.isfinite(self.drift_rate_per_s):
            raise ValueError(f"drift_rate_per_s must be finite, got {self.drift_rate_per_s}")
        if self.delay_s < 0.0 or not math.isfinite(self.delay_s):
            raise ValueError(f"delay_s must be non-negative and finite, got {self.delay_s}")
        if not (0.0 <= self.dropout_probability <= 1.0) or not math.isfinite(
            self.dropout_probability
        ):
            raise ValueError(
                f"dropout_probability must be a number in [0, 1], got {self.dropout_probability}"
            )
        if self.stuck_after_s is not None and (
            self.stuck_after_s < 0.0 or not math.isfinite(self.stuck_after_s)
        ):
            raise ValueError(
                f"stuck_after_s must be a non-negative finite number, got {self.stuck_after_s}"
            )
        if not (self.quantisation_step >= 0.0) or not math.isfinite(self.quantisation_step):
            raise ValueError(
                f"quantisation_step must be a non-negative finite number, "
                f"got {self.quantisation_step}"
            )
        if not math.isfinite(self.clock_offset_s):
            raise ValueError(f"clock_offset_s must be finite, got {self.clock_offset_s}")

    @classmethod
    def from_mapping(cls, effects: Mapping[str, float]) -> SensorSpec:
        """Build a spec from a scenario-style mapping of effect names to values.

        Unknown names are rejected rather than silently ignored: a
        misspelled effect in a scenario must fail loudly.
        """
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(effects) - known)
        if unknown:
            raise UnknownEffectError(
                f"unknown sensor effect(s) {unknown}; known effects: {sorted(known)}"
            )
        return cls(**effects)


@dataclass(frozen=True)
class SensorReading:
    """One measurement: the offset-clock time, and the value or None if missing."""

    time_s: float
    value: float | None


class VirtualSensor:
    """One sensor channel: samples truth, returns what the estimator receives."""

    def __init__(self, spec: SensorSpec, *, step_s: float) -> None:
        if not (step_s > 0.0) or not math.isfinite(step_s):
            raise ValueError(f"step_s must be a positive finite number, got {step_s}")
        self._spec = spec
        self._step_s = step_s
        # REQ-SBX-04: the delay is a whole number of fixed steps, so a
        # delayed reading is exactly the sample of an earlier step.
        delay_steps = spec.delay_s / step_s
        if abs(delay_steps - round(delay_steps)) > 1e-9:
            raise ValueError(
                f"delay_s must be a whole number of steps, got {spec.delay_s} s at step_s={step_s}"
            )
        self._delay_steps = round(delay_steps)
        self._rng: np.random.Generator | None = None
        self._queue: deque[float | None] = deque()
        self._held: float | None = None
        self._t_first: float | None = None
        self._t_last: float | None = None

    def reset(self, rng: np.random.Generator) -> None:
        """Attach the run's generator and forget all history."""
        self._rng = rng
        self._queue.clear()
        self._held = None
        self._t_first = None
        self._t_last = None

    def observe(self, t_s: float, true_value: float) -> SensorReading:
        """Sample the true value at `t_s` and return this step's reading."""
        if self._rng is None:
            raise RuntimeError("VirtualSensor.observe called before reset(rng)")
        if not math.isfinite(t_s):
            raise ValueError(f"t_s must be finite, got {t_s}")
        if self._t_last is not None and t_s < self._t_last:
            raise ValueError(f"observation times must not go backwards, got {t_s}")
        self._t_last = t_s
        self._queue.append(self._sample(t_s, true_value))
        # One sample is queued per observation, so once more than
        # `delay_steps` have accumulated, the front is this step's reading.
        value = self._queue.popleft() if len(self._queue) > self._delay_steps else None
        return SensorReading(time_s=t_s + self._spec.clock_offset_s, value=value)

    def _sample(self, t_s: float, true_value: float) -> float | None:
        spec = self._spec
        if self._t_first is None:
            self._t_first = t_s
        age = t_s - self._t_first
        # A stuck sensor measures nothing; it repeats its last sampled value.
        if (
            spec.stuck_after_s is not None
            and age >= spec.stuck_after_s
            and (self._held is not None)
        ):
            return self._held
        value = true_value + spec.drift_rate_per_s * age + spec.bias
        if spec.noise_std > 0.0:
            value += float(self._rng.normal(0.0, spec.noise_std))
        if spec.quantisation_step > 0.0:
            value = round(value / spec.quantisation_step) * spec.quantisation_step
        self._held = value
        if spec.dropout_probability > 0.0 and self._rng.uniform() < spec.dropout_probability:
            return None
        return value
