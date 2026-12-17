"""Random plant variation: stated distributions, drawn per run (REQ-SBX-03).

The estimator assumes one parameter set; the plant runs on another. This
module states *how* they differ: every run draws each varied parameter
from a named distribution, from the run's single seeded generator, so the
same seed gives the same draws (REQ-SBX-01) and a different seed gives a
different plant. The drawn values are returned to the runner, which
records them with the truth (REQ-SBX-03).

Distributions are stated, not hidden: a `PlantVariation` is an explicit
mapping of parameter name to distribution, inspectable and serialisable,
so a scenario file (I02-6) or holdout generator can carry it verbatim.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Normal:
    """A normal distribution with the given mean and standard deviation.

    The stated distribution for one varied parameter. Sigma must be
    positive and finite — a zero sigma would silently draw the estimator's
    exact value, which is the bug REQ-SBX-03 exists to prevent.
    """

    mean: float
    sigma: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.mean):
            raise ValueError(f"mean must be finite, got {self.mean}")
        if not (self.sigma > 0.0) or not math.isfinite(self.sigma):
            raise ValueError(f"sigma must be a positive finite number, got {self.sigma}")

    def draw(self, rng: np.random.Generator) -> float:
        return float(rng.normal(self.mean, self.sigma))


@dataclass(frozen=True)
class PlantVariation:
    """Stated distributions for a plant's varied parameters.

    `parameters` maps a plant constructor argument (a keyword of the
    plant's `__init__`) to the distribution each run draws it from.
    Drawing sorts the names first, so the rng stream depends only on the
    set of varied parameters, never on mapping order (REQ-SBX-01).
    """

    parameters: Mapping[str, Normal]

    def __post_init__(self) -> None:
        if not self.parameters:
            raise ValueError(
                "at least one distribution must be stated; an empty "
                "PlantVariation would silently run the estimator's values"
            )
        for name, distribution in self.parameters.items():
            if not isinstance(distribution, Normal):
                raise TypeError(
                    f"variation for '{name}' must be a Normal distribution, "
                    f"got {type(distribution).__name__}"
                )

    def draw(self, rng: np.random.Generator) -> dict[str, float]:
        """Draw every varied parameter from `rng`, in sorted-name order."""
        return {name: self.parameters[name].draw(rng) for name in sorted(self.parameters)}
