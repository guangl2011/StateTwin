"""The Plant interface: simulated equipment as the runner sees it.

The plant is the detailed model that generates the data; the estimator
never sees this code (SANDBOX.md section 1, AGENTS.md rule 4). The
interface is the seam the later sandbox tasks build on:

- I02-3 sensors read `outputs()` — the true signals — and add noise,
  bias, delay and the other effects on top.
- I02-4 faults perturb plants on a schedule, between `step` calls.
- I02-5 load profiles produce the inputs mapping `step()` receives.
- I02-6 builds systems of plants from YAML through the registry in
  `statetwin.sandbox.plants`.
- I02-7 draws varied parameters from the generator handed to `reset()`
  and reports the drawn values through `state()`, so they reach the
  truth file (REQ-SBX-03).

A plant must be deterministic: given the same constructor arguments,
the same generator in `reset()` and the same input sequence, every step
is identical. All randomness in a run flows from the one generator the
runner creates from the seed; a plant never touches numpy's global
random state (REQ-SBX-01).

The plant is sandbox-internal on purpose: it is the one place that may
model writes towards equipment, because the simulation *is* the
equipment. The read-only rule (REQ-ARC-04) still applies to everything
downstream — sources, adapters and service never gain a plant method.
"""

from __future__ import annotations

from typing import ClassVar, Protocol, runtime_checkable

import numpy as np


@runtime_checkable
class Plant(Protocol):
    """One piece of simulated equipment.

    `name` is the registry key that YAML topology (I02-6) and tests use
    to build the plant. Units are SI throughout (K, W, s).
    """

    name: ClassVar[str]

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        """Set the initial state and draw any random parameters.

        Returns the initial truth state (the mapping `state()` then
        returns). Every random draw the plant ever makes happens here,
        from `rng` — the run's single controlled source.
        """
        ...

    def step(self, inputs: dict[str, float], dt: float) -> None:
        """Advance the internal state by one fixed step of `dt` seconds.

        Deterministic: no randomness, no clock — the runner owns both.
        """
        ...

    def state(self) -> dict[str, float]:
        """The full internal state as truth (goes only to the truth file)."""
        ...

    def outputs(self) -> dict[str, float]:
        """The signals a sensor could observe (what I02-3 sensors transform)."""
        ...
