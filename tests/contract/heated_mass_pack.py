"""Example pack: one lump of heated metal, cooled by free convection.

It exists to prove the pack contract suite (REQ-PCK-01 to 04) and to serve as
the template the battery (I02) and generator (I05) packs copy. The model is
deliberately minimal — a single state, one sensor — so the suite, not the
physics, is what is under test.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from statetwin.contracts import (
    Asset,
    Interval,
    Limit,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    StateDistribution,
)
from statetwin.twinpacks import Parameter

# Evidence level E1: this model is validated only against its own analytical
# solution in the sandbox (AGENTS.md rule 11).
_INFO = PackInfo(
    name="heated-mass", version="0.1.0", device_type="heated_mass", evidence_level="E1"
)

# x = [T] core temperature (K); u = [q] applied heating power (W);
# p = [C, hA] heat capacity (J/K) and cooling conductance (W/K).
_PARAMETERS: Mapping[str, Parameter] = {
    "c_thermal": Parameter(
        value=800.0,
        unit="J/K",
        uncertainty=40.0,
        source="assumption: steel block of ~120 kg at typical specific heat; "
        "placeholder for bench data",
    ),
    "h_a": Parameter(
        value=50.0,
        unit="W/K",
        uncertainty=10.0,
        source="assumption: free convection from a ~0.5 m^2 surface; placeholder for bench data",
    ),
}

# Only the surface temperature is measured, so only surface temperature is
# observable; the lump model makes it identical to the core state.
_OBSERVABLE: Sequence[str] = ("surface_temperature",)


class HeatedMassPack:
    """A single heated mass with one temperature sensor (the example pack)."""

    info: PackInfo = _INFO

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        temps = [m.value for m in first.measurements if m.variable == "surface_temperature"]
        if not temps:
            raise ValueError("heated-mass pack needs a surface_temperature measurement to start")
        # The single state is the measured temperature itself; the spread is
        # the sensor's stated quality band, not a model guess.
        return StateDistribution(names=["surface_temperature"], mean=[temps[0]], std=[0.5])

    def step(self, x, u, p, dt: float):
        if dt <= 0:
            raise ValueError(f"dt must be positive, got {dt}")
        temperature, power = x[0], u[0]
        c_thermal, h_a = p[0], p[1]
        d_temperature = (power - h_a * (temperature - 293.15)) / c_thermal
        return np.array([temperature + d_temperature * dt])

    def measure(self, x, u, p):
        return np.array([x[0]])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        return {"surface_temperature": float(x[0])}

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: this is a supervision limit, not a setpoint.
        return [
            Limit(
                name="max_surface_temperature",
                value=473.15,  # 200 degC, below the paint rating of a generic enclosure
                unit="K",
                source="assumption: generic enclosure paint rating; placeholder for nameplate data",
                direction="upper",
            )
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                "heating_power": Interval(lower=0.0, upper=2000.0),
                "ambient_temperature": Interval(lower=233.15, upper=323.15),
            }
        )

    def parameters(self) -> Mapping[str, Parameter]:
        return dict(_PARAMETERS)

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE
