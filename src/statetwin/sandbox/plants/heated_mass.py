"""The heated-mass plant: the I01-4 example device, simulated.

Same lumped model as the example pack in `tests/contract/heated_mass_pack.py`
— one state, one sensor — used as the sandbox's test plant (initiative I02).
The parameter values are the example pack's stated assumptions, not measured
data (AGENTS.md rule 5):

    dT/dt = (q - h_a * (T - T_ambient)) / c_thermal

The plant code is written independently in the simulator; no model code is
shared with any pack (AGENTS.md rule 4).
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register


@register
class HeatedMassPlant:
    """A single lump of heated metal, cooled by free convection."""

    name: ClassVar[str] = "heated_mass"

    def __init__(
        self,
        *,
        c_thermal: float = 800.0,
        h_a: float = 50.0,
        ambient_k: float = 293.15,
        initial_temperature_k: float = 293.15,
    ) -> None:
        if not (c_thermal > 0.0) or not math.isfinite(c_thermal):
            raise ValueError(f"c_thermal must be a positive number, got {c_thermal}")
        if not (h_a > 0.0) or not math.isfinite(h_a):
            raise ValueError(f"h_a must be a positive number, got {h_a}")
        if not all(math.isfinite(v) for v in (ambient_k, initial_temperature_k)):
            raise ValueError("temperatures must be finite")
        self._c_thermal = float(c_thermal)
        self._h_a = float(h_a)
        self._ambient = float(ambient_k)
        self._initial = float(initial_temperature_k)
        self._temperature = float(initial_temperature_k)

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # The generator is accepted (and unused for now) so that I02-7's
        # random parameter variation can draw here without an interface
        # change; the plant itself draws nothing yet.
        del rng
        self._temperature = self._initial
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0):
            raise ValueError(f"dt must be positive, got {dt}")
        power = float(inputs.get("heating_power", 0.0))
        d_temperature = (power - self._h_a * (self._temperature - self._ambient)) / (
            self._c_thermal
        )
        self._temperature = self._temperature + d_temperature * dt

    def state(self) -> dict[str, float]:
        return {"core_temperature": self._temperature}

    def outputs(self) -> dict[str, float]:
        # The lump model makes the surface equal to the core, as in the pack.
        return {"surface_temperature": self._temperature}
