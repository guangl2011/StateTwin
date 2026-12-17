"""Load profiles: the power a scenario's load draws over time (I02-5).

A load profile is a deterministic function of seconds since simulation
start returning power in watts. Profiles never draw randomness — a run's
only randomness source is the generator the runner creates from the seed
(REQ-SBX-01) — so the same profile gives the same series everywhere.

Each profile is a closed-form shape with validated parameters; the
analytic definition each one is tested against lives in its class
docstring and in `tests/unit/test_sandbox_load_profiles.py`.

`as_input_profile` adapts a profile to the runner's input seam: the
runner asks for the plant's inputs once per step start, so the plant
sees the power sampled at `t = i * step_s` held over the step.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from statetwin.sandbox.loads.profiles import (
    CheckpointLoad,
    DailyInferenceLoad,
    DemandPeakLoad,
    JobLoad,
    PulseLoad,
    UnknownLoadProfileError,
    as_input_profile,
    create_load_profile,
    known_load_profiles,
)

InputProfile = Callable[[float], Mapping[str, float]]
"""Seconds since simulation start -> the inputs the plant is fed."""

LoadProfile = Callable[[float], float]
"""Seconds since simulation start -> the load's power in watts."""

__all__ = [
    "CheckpointLoad",
    "DailyInferenceLoad",
    "DemandPeakLoad",
    "InputProfile",
    "JobLoad",
    "LoadProfile",
    "PulseLoad",
    "UnknownLoadProfileError",
    "as_input_profile",
    "create_load_profile",
    "known_load_profiles",
]
