"""The five load-profile shapes of the scenario library (I02-5).

Each profile is a frozen dataclass whose `__call__` evaluates the shape
at a time. The analytic definitions below are the ones the tests
integrate against (`tests/unit/test_sandbox_load_profiles.py`); all
powers are watts, all times seconds.

- `CheckpointLoad`: training power `peak_w`, dropping to
  `peak_w * (1 - drop_fraction)` inside the half-open windows
  [k*period_s, k*period_s + drop_s) for k = 0, 1, 2, ... — a checkpoint
  is written, then training returns.
- `PulseLoad`: rectangular pulses of `peak_w` on the half-open windows
  [k*period_s, k*period_s + pulse_s) for k = 0, 1, 2, ..., zero between
  pulses.
- `JobLoad`: constant `peak_w` on the half-open window
  [start_s, stop_s), zero outside — a job's start and stop.
- `DailyInferenceLoad`: `base_w + amplitude_w * (1 - cos(2*pi*t / period_s)) / 2`,
  a smooth curve that starts at `base_w` and peaks at
  `base_w + amplitude_w` half a period in; `period_s` defaults to a day.
- `DemandPeakLoad`: standing `base_w` with one peak of `peak_w` on
  [at_s, at_s + peak_s).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass

InputProfile = Callable[[float], Mapping[str, float]]
LoadProfile = Callable[[float], float]

_SHAPES: dict[str, type] = {}


class UnknownLoadProfileError(ValueError):
    """Raised when a load-profile name is not in the registry."""


def _positive(name: str, value: float) -> None:
    if not (value > 0.0) or not math.isfinite(value):
        raise ValueError(f"{name} must be a positive finite number, got {value}")


def _non_negative(name: str, value: float) -> None:
    if value < 0.0 or not math.isfinite(value):
        raise ValueError(f"{name} must be a non-negative finite number, got {value}")


@dataclass(frozen=True)
class CheckpointLoad:
    """A training checkpoint: full power, a short drop, then return.

    Defaults are the `bess-checkpoint-hot-day` example's values
    (`docs/SANDBOX.md` section 6); `drop_s` (how long the checkpoint
    takes to write) is that example's missing piece.
    """

    peak_w: float = 500_000.0
    drop_fraction: float = 0.7
    period_s: float = 600.0
    drop_s: float = 60.0

    def __post_init__(self) -> None:
        _positive("peak_w", self.peak_w)
        if not (0.0 < self.drop_fraction < 1.0):
            raise ValueError(
                f"drop_fraction must be strictly between 0 and 1, got {self.drop_fraction}"
            )
        _positive("period_s", self.period_s)
        if not (0.0 < self.drop_s < self.period_s):
            raise ValueError(
                f"drop_s must be positive and shorter than period_s "
                f"({self.period_s}), got {self.drop_s}"
            )

    def __call__(self, t_s: float) -> float:
        # Python's % is always in [0, period_s), so the phase test is
        # well-defined for every t the runner produces (t >= 0).
        phase = t_s % self.period_s
        if phase < self.drop_s:
            return self.peak_w * (1.0 - self.drop_fraction)
        return self.peak_w


@dataclass(frozen=True)
class PulseLoad:
    """Synchronised rectangular pulses of full power."""

    peak_w: float = 250_000.0
    period_s: float = 120.0
    pulse_s: float = 10.0

    def __post_init__(self) -> None:
        _positive("peak_w", self.peak_w)
        _positive("period_s", self.period_s)
        if not (0.0 < self.pulse_s < self.period_s):
            raise ValueError(
                f"pulse_s must be positive and shorter than period_s "
                f"({self.period_s}), got {self.pulse_s}"
            )

    def __call__(self, t_s: float) -> float:
        phase = t_s % self.period_s
        if phase < self.pulse_s:
            return self.peak_w
        return 0.0


@dataclass(frozen=True)
class JobLoad:
    """One job: constant power from start to stop, nothing outside."""

    peak_w: float = 400_000.0
    start_s: float = 0.0
    stop_s: float = 3_600.0

    def __post_init__(self) -> None:
        _positive("peak_w", self.peak_w)
        _non_negative("start_s", self.start_s)
        if not (self.stop_s > self.start_s) or not math.isfinite(self.stop_s):
            raise ValueError(
                f"stop_s must be finite and later than start_s ({self.start_s}), got {self.stop_s}"
            )

    def __call__(self, t_s: float) -> float:
        if self.start_s <= t_s < self.stop_s:
            return self.peak_w
        return 0.0


@dataclass(frozen=True)
class DailyInferenceLoad:
    """A smooth daily inference curve: base with one raised-cosine hump."""

    base_w: float = 100_000.0
    amplitude_w: float = 150_000.0
    period_s: float = 86_400.0

    def __post_init__(self) -> None:
        _non_negative("base_w", self.base_w)
        _positive("amplitude_w", self.amplitude_w)
        _positive("period_s", self.period_s)

    def __call__(self, t_s: float) -> float:
        hump = (1.0 - math.cos(2.0 * math.pi * t_s / self.period_s)) / 2.0
        return self.base_w + self.amplitude_w * hump


@dataclass(frozen=True)
class DemandPeakLoad:
    """A standing base load with one short demand peak on top."""

    base_w: float = 1_000.0
    peak_w: float = 5_000.0
    at_s: float = 3_600.0
    peak_s: float = 50.0

    def __post_init__(self) -> None:
        _non_negative("base_w", self.base_w)
        if not (self.peak_w > self.base_w) or not math.isfinite(self.peak_w):
            raise ValueError(
                f"peak_w must be a finite number above base_w ({self.base_w}), got {self.peak_w}"
            )
        _non_negative("at_s", self.at_s)
        _positive("peak_s", self.peak_s)

    def __call__(self, t_s: float) -> float:
        if self.at_s <= t_s < self.at_s + self.peak_s:
            return self.peak_w
        return self.base_w


_SHAPES["gpu_checkpoint"] = CheckpointLoad
_SHAPES["pulse"] = PulseLoad
_SHAPES["job"] = JobLoad
_SHAPES["daily_inference"] = DailyInferenceLoad
_SHAPES["demand_peak"] = DemandPeakLoad


def create_load_profile(name: str, **kwargs: object) -> LoadProfile:
    """Build a registered load-profile shape by name.

    The names are the scenario-library load profiles (`docs/SANDBOX.md`
    section 6); the hook `docs` example calls `load: {profile: ...}` is
    I02-6's YAML scenario loader.
    """
    try:
        shape = _SHAPES[name]
    except KeyError:
        raise UnknownLoadProfileError(
            f"unknown load profile '{name}'; known profiles: {sorted(_SHAPES)}"
        ) from None
    return shape(**kwargs)  # type: ignore[arg-type] - registry holds LoadProfile types


def known_load_profiles() -> list[str]:
    """The registered profile names, sorted (stable error messages, tests)."""
    return sorted(_SHAPES)


def as_input_profile(profile: LoadProfile, key: str = "heating_power") -> InputProfile:
    """Adapt a load profile to the runner's input seam.

    The runner asks for inputs once per step start and feeds them held
    over the step, so the plant sees the profile sampled at
    `t = i * step_s` — the same series the energy tests integrate.
    """

    def inputs(t_s: float) -> Mapping[str, float]:
        return {key: profile(t_s)}

    return inputs
