"""The external controller step interface (REQ-SBX-07).

A product controller — the thing that would one day command real
equipment — runs against the sandbox through one seam: a `Controller`
is called once per fixed step with the time and the *measurements*,
and returns the setpoints it wants the plant's inputs to carry. It
never receives the plant's truth state (`state()`) or any other
internal quantity, only the same observable outputs the sensor and
measurement-file path carries.

The interface is deliberately narrow. A controller sees measurements
and may answer with setpoints; everything else about the run — clock,
seed, plant internals, truth — stays with the runner. Because a
controller is arbitrary product code, everything it returns is
validated before it reaches the plant: names must be strings, values
finite floats, and a setpoint may not collide with the input the load
profile already feeds the plant.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Protocol, runtime_checkable


class ControllerError(ValueError):
    """A controller returned something the step interface cannot use."""


@runtime_checkable
class Controller(Protocol):
    """One control decision per fixed step, from measurements alone.

    `step` receives the step time in seconds and the plant's observable
    outputs (the same values the measurements file records) as a fresh
    mapping the controller may keep or mutate without affecting the run.
    It returns the setpoints — a mapping of input name to value — to
    merge into the plant's inputs for this step; an empty mapping means
    "no change".
    """

    def step(self, t_s: float, measurements: Mapping[str, float]) -> Mapping[str, float]: ...


def validate_setpoints(
    setpoints: object,
    *,
    profile_inputs: Mapping[str, float],
) -> dict[str, float]:
    """Check the controller's answer and return it as plain floats.

    Raises `ControllerError` on anything that is not a mapping of
    string names to finite numbers, or on a name the load profile
    already feeds — one input, one owner.
    """
    if not isinstance(setpoints, Mapping):
        raise ControllerError(
            f"controller.step must return a mapping of input name to value, "
            f"got {type(setpoints).__name__}"
        )
    validated: dict[str, float] = {}
    for name, value in setpoints.items():
        if not isinstance(name, str) or not name:
            raise ControllerError(f"setpoint name must be a non-empty string, got {name!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ControllerError(f"setpoint {name!r} must be a number, got {value!r}")
        value = float(value)
        if not math.isfinite(value):
            raise ControllerError(f"setpoint {name!r} must be finite, got {value}")
        if name in profile_inputs:
            raise ControllerError(
                f"setpoint {name!r} collides with the input the run's load "
                f"profile feeds the plant; an input has one owner per step"
            )
        validated[name] = value
    return validated
