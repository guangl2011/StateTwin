"""Battery estimator pack (I03-2): equivalent circuit with two thermal nodes.

Spec 5.1, discharge current positive:

    dSOC/dt = -I / (3600 * Q_Ah)
    dV1/dt  = -V1/(R1*C1) + I/C1
    V       = OCV(SOC, Tc) - V1 - I*R0
    q       = I^2*R0 + V1^2/R1
    Cc*dTc/dt = q - (Tc - Ts)/Rcs
    Cs*dTs/dt = (Tc - Ts)/Rcs - (Ts - Tamb)/Rsa

State x = [soc, V1, Tc, Ts]; inputs u = [I, Tamb]; parameters p (in order):

    [capacity_as, r0, r1, c1, c_core, c_surface, rcs, rsa,
     ocv_mid, d_ocv_d_soc, d_ocv_d_t, t_ref]

capacity_as is the cell capacity in A*s (SI, AGENTS.md rule 7); `ocv_mid`
is the open-circuit voltage at SOC 0.5 and the reference temperature. The
OCV is a linear placeholder — honest but crude, to be replaced by the cited
LFP curve when I03-3 adds sourced parameters.

The simulator (I03-1) is separate code by design: this pack shares nothing
with it but the nameplate data (LFP, 100 Ah, 2.5/3.2/3.65 V limits).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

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

# Evidence level E1: validated only against its own analytical solution
# (AGENTS.md rule 11). The model card (I03-8) carries the full statement.
_INFO = PackInfo(
    name="battery-estimator", version="0.1.0", device_type="battery", evidence_level="E1"
)

# Nameplate data — the ONLY thing shared with the I03-1 simulator.
_NOMINAL_CAPACITY_AH = 100.0
_OCV_MID_V = 3.3  # near the LFP plateau mid-SOC at 25 degC
_OCV_SPAN_V = 0.6  # total swing 3.0-3.6 V across SOC at 25 degC
_D_OCV_D_T = -3.0e-4  # V/K, order of the LFP temperature coefficient

_PARAMETER_SOURCES = {
    "capacity": "nameplate: 100 Ah nominal LFP prismatic cell (shared with the I03-1 simulator)",
    "r0": "assumption: ~0.25 mOhm at 1C for a 100 Ah LFP cell; placeholder for I03-3 sourced data",
    "r1": "assumption: ~1.25 mOhm; placeholder for I03-3 sourced data",
    "c1": "assumption: polarisation time constant R1*C1 ~ 10 s; placeholder for I03-3",
    "c_core": "assumption: ~2 kg active mass at ~1000 J/(kg*K); placeholder for I03-3",
    "c_surface": "assumption: can and casing, ~0.4 kg equivalent; placeholder for I03-3",
    "rcs": "assumption: core-to-surface conductance ~2 W/K; placeholder for I03-3",
    "rsa": "assumption: free convection from the can, ~0.5 W/K; placeholder for I03-3",
    "ocv_mid": f"assumption: {_OCV_MID_V} V at SOC 0.5, 25 degC; LFP plateau; "
    "I03-3 replaces with a cited curve",
    "d_ocv_d_soc": "assumption: ~0.6 V span over full SOC; I03-3 replaces with a cited curve",
    "d_ocv_d_t": "assumption: -0.3 mV/K, order of the LFP temperature coefficient; I03-3 replaces",
}

_PARAMETER_UNITS = {
    # The pack suite composes units with '/'; '1' is the SI unit one.
    "capacity": "A*s/1",
    "r0": "V/A",
    "r1": "V/A",
    "c1": "A*s/V",
    "c_core": "J/K",
    "c_surface": "J/K",
    "rcs": "K/W",
    "rsa": "K/W",
    "ocv_mid": "V",
    "d_ocv_d_soc": "V",
    "d_ocv_d_t": "V/K",
}


class BatteryConfig(BaseModel):
    """Validated estimator parameters; non-physical values refuse to build."""

    model_config = ConfigDict(extra="forbid")

    # Electrical: capacity in A*s (SI), resistances positive, capacitance positive.
    capacity_as: float = Field(default=_NOMINAL_CAPACITY_AH * 3600.0, gt=0.0)
    r0: float = Field(default=0.00025, gt=0.0)
    r1: float = Field(default=0.00125, gt=0.0)
    c1: float = Field(default=8000.0, gt=0.0)  # R1*C1 = 10 s charge-transfer scale
    # Thermal: heat capacities and conductances positive.
    c_core: float = Field(default=2000.0, gt=0.0)
    c_surface: float = Field(default=400.0, gt=0.0)
    rcs: float = Field(default=0.5, gt=0.0)
    rsa: float = Field(default=2.0, gt=0.0)
    # Linear OCV placeholder.
    ocv_mid: float = Field(default=_OCV_MID_V, gt=0.0)
    d_ocv_d_soc: float = _OCV_SPAN_V
    d_ocv_d_t: float = _D_OCV_D_T
    t_ref: float = 298.15

    @model_validator(mode="after")
    def _physical(self) -> BatteryConfig:
        if self.capacity_as <= 0:
            raise ValueError("capacity must be positive")
        for name in ("r0", "r1", "rcs", "rsa"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")
        if self.c1 <= 0 or self.c_core <= 0 or self.c_surface <= 0:
            raise ValueError("capacitances and heat capacities must be positive")
        return self


# x = [soc, V1, Tc, Ts]; u = [I, Tamb]
_OBSERVABLE: tuple[str, ...] = (
    "terminal_voltage",
    "surface_temperature",
    "soc",
    "cell_core_temperature_max",
)


def _open_circuit_voltage(soc: float, t_core: float, p: np.ndarray) -> float:
    ocv_mid, k_soc, k_t, t_ref = p[8], p[9], p[10], p[11]
    return ocv_mid + k_soc * (soc - 0.5) + k_t * (t_core - t_ref)


class BatteryEstimatorPack:
    """Equivalent-circuit battery estimator with core and surface temperatures."""

    info: PackInfo = _INFO

    def __init__(self, config: BatteryConfig | None = None) -> None:
        self._config = config or BatteryConfig()

    def config(self) -> BatteryConfig:
        return self._config

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        c = self._config
        return np.array(
            [
                c.capacity_as,
                c.r0,
                c.r1,
                c.c1,
                c.c_core,
                c.c_surface,
                c.rcs,
                c.rsa,
                c.ocv_mid,
                c.d_ocv_d_soc,
                c.d_ocv_d_t,
                c.t_ref,
            ]
        )

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from what the first frame actually determines: the surface.

        SOC and the core temperature have no direct sensor; the filter (I04)
        converges on them. Claiming an initial value here would be a guess
        (AGENTS.md rule 6).
        """
        temps = [m.value for m in first.measurements if m.variable == "surface_temperature"]
        if not temps:
            raise ValueError(
                "battery-estimator pack needs a surface_temperature measurement to start"
            )
        return StateDistribution(names=["surface_temperature"], mean=[temps[0]], std=[0.5])

    def step(self, x, u, p, dt: float):
        if dt <= 0:
            raise ValueError(f"dt must be positive, got {dt}")
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)

        def derivative(state: np.ndarray) -> np.ndarray:
            _, v1, t_core, t_surface = state
            current, t_amb = u[0], u[1]
            capacity_as, r0, r1, c1, c_core, c_surface, rcs, rsa = p[:8]
            q_heat = current**2 * r0 + v1**2 / r1
            return np.array(
                [
                    -current / (3600.0 * capacity_as),
                    -v1 / (r1 * c1) + current / c1,
                    (q_heat - (t_core - t_surface) / rcs) / c_core,
                    ((t_core - t_surface) / rcs - (t_surface - t_amb) / rsa) / c_surface,
                ]
            )

        # Classic RK4: the engine hands us one dt; the pack owns the accuracy.
        k1 = derivative(x)
        k2 = derivative(x + 0.5 * dt * k1)
        k3 = derivative(x + 0.5 * dt * k2)
        k4 = derivative(x + dt * k3)
        return x + (dt / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)

    def measure(self, x, u, p):
        """Sensor values in observable_states order.

        The first two are the direct sensors (voltage, surface thermocouple);
        SOC and core temperature are the deterministic state map the filter
        tracks — the pack never guesses them (AGENTS.md rule 6).
        """
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        v = _open_circuit_voltage(x[0], x[2], p) - x[1] - u[0] * p[1]
        return np.array([v, x[3], x[0], x[2]])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        v = _open_circuit_voltage(x[0], x[2], p) - x[1] - u[0] * p[1]
        return {
            "terminal_voltage": float(v),
            "surface_temperature": float(x[3]),
            "soc": float(x[0]),
            "cell_core_temperature_max": float(x[2]),
        }

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: supervision limits, not setpoints.
        nameplate = asset.nameplate or {}
        return [
            Limit(
                name="max_core_temperature",
                value=331.15,  # 58 degC core, generic LFP prismatic assumption
                unit="K",
                source=(
                    "assumption: generic LFP prismatic core limit; placeholder for nameplate data"
                ),
                direction="upper",
            ),
            Limit(
                name="min_cell_voltage",
                value=float(nameplate.get("min_discharge_voltage_V", 2.5)),
                unit="V",
                source="nameplate: LFP discharge cutoff (shared with the I03-1 simulator)",
                direction="lower",
            ),
            Limit(
                name="max_cell_voltage",
                value=float(nameplate.get("max_charge_voltage_V", 3.65)),
                unit="V",
                source="nameplate: LFP charge cutoff (shared with the I03-1 simulator)",
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                "current": Interval(lower=-50.0, upper=100.0),  # charge / discharge, A
                "ambient_temperature": Interval(lower=233.15, upper=323.15),
            }
        )

    def parameters(self) -> Mapping[str, Parameter]:
        c = self._config
        values = {
            "capacity": c.capacity_as,
            "r0": c.r0,
            "r1": c.r1,
            "c1": c.c1,
            "c_core": c.c_core,
            "c_surface": c.c_surface,
            "rcs": c.rcs,
            "rsa": c.rsa,
            "ocv_mid": c.ocv_mid,
            "d_ocv_d_soc": c.d_ocv_d_soc,
            "d_ocv_d_t": c.d_ocv_d_t,
        }
        return {
            name: Parameter(
                value=value, unit=_PARAMETER_UNITS[name], source=_PARAMETER_SOURCES[name]
            )
            for name, value in values.items()
        }

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE
