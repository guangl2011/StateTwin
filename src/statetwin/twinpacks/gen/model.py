"""Reciprocating-engine generator estimator pack (I05-3, decision D-01).

Spec 5.1 (reciprocating column) — the main equation is

    J*w*dw/dt = P_engine - P_load

with the engine power from a Willans line over the fuel input and the
turbocharger as a first-order boost lag, tracked as an absolute pressure
ratio to ambient. State x = [omega, pr_im, T_exh, T_sens]; inputs u =
[P_fuel, P_load, T_amb]; parameters p in order:

    [j, p0_fuel, e_willans, p_rated, omega_rated, boost_ratio_rated,
     tau_tc, phi_exh, k_exh, tau_exh, tau_sens]

Equations (SI units throughout; pr_im is the manifold absolute-pressure
ratio, the SI-registry has no pascal composition):

    P_engine      = e_willans * max(0, P_fuel - p0_fuel)
    d(omega)/dt   = (P_engine - P_load) / (j * omega)          [omega > 0]
    pr_target     = 1 + (boost_ratio_rated - 1) * clip(P_engine/p_rated, 0, 1)
    d(pr_im)/dt   = (pr_target - pr_im) / tau_tc
    C_exh*dθ/dt   = phi_exh * P_fuel - k_exh * (T_exh - T_amb)   [θ = T_exh - T_amb]
    d(T_sens)/dt  = (T_exh - T_sens) / tau_sens                  [thermocouple lag]

The exhaust node is an energy balance by construction: phi_exh of the fuel
power arrives in the exhaust stream, k_exh carries it to ambient, and the
stored energy is C_exh*θ with C_exh = tau_exh*k_exh. The fuel map and the
exhaust parameters derive from the Caterpillar C32 datasheet EM0777-01 (see
parameters.py); REQ-GEN-01 is proved against that datasheet's points in
tests/physics/test_generator_steady_state.py, within the tolerance the model
card states.

The governor is NOT modelled: the fuel command is an input (a measurement in
the estimator's normal role). Ramp capability (REQ-GEN-02,
ramp_limits.py) therefore replays with a stated governor assumption.

Surge margin has no object here: it is defined on a turbine compressor map,
and D-01 chose a reciprocating engine (REQ-GEN-03).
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
from statetwin.twinpacks.gen.parameters import (
    FUEL_AT_RATED_W,
    K_EXHAUST_W_PER_K,
    PHI_EXHAUST,
    WILLANS_E,
    WILLANS_P0_W,
    load_sourced_parameters,
)

# Evidence level E1: validated only in simulation against cited public
# datasheet points (AGENTS.md rule 11). The model card carries the statement.
_INFO = PackInfo(
    name="generator-estimator", version="0.1.0", device_type="generator", evidence_level="E1"
)

# Assumed default exhaust supervision limit: the EM0777-01 full-load stack
# temperature (737.75 K) plus an assumed 40 K margin. Nameplate overrides.
_T_STACK_100_K = 464.6 + 273.15
_DEFAULT_MAX_EXHAUST_K = _T_STACK_100_K + 40.0

# ISO 8528-5:2018 class G2 transient frequency limits (Cummins white paper
# 5544386, table 1): +12 % of initial on a 100 % load decrease, -10 % of
# initial on a BMEP load increase.
_MAX_SPEED_RATIO = 1.12
_MIN_SPEED_RATIO = 0.90

# x = [omega, pr_im, T_exh, T_sens]; u = [P_fuel, P_load, T_amb]
# Shaft speed and boost are published as ratios (the contract's strict SI
# unit set has no 1/s or Pa composition); the internal state stays in rad/s.
_OBSERVABLE: tuple[str, ...] = (
    "shaft_speed_ratio",
    "intake_manifold_pressure_ratio",
    "exhaust_temperature",
)


def engine_power(p_fuel: float, p0_fuel: float, e_willans: float) -> float:
    """The Willans line: net power from fuel power, floored at zero."""
    return e_willans * max(0.0, p_fuel - p0_fuel)


class GeneratorConfig(BaseModel):
    """Validated estimator parameters; non-physical values refuse to build."""

    model_config = ConfigDict(extra="forbid")

    j: float = Field(default=600.0, gt=0.0)
    p0_fuel: float = Field(default=WILLANS_P0_W, ge=0.0)
    e_willans: float = Field(default=WILLANS_E, gt=0.0, le=1.0)
    p_rated: float = Field(default=1.0e6, gt=0.0)
    omega_rated: float = Field(default=1500.0 * 2.0 * np.pi / 60.0, gt=0.0)
    boost_ratio_rated: float = Field(default=300000.0 / 101325.0, gt=1.0)
    tau_tc: float = Field(default=3.0, gt=0.0)
    phi_exh: float = Field(default=PHI_EXHAUST, gt=0.0, le=1.0)
    k_exh: float = Field(default=K_EXHAUST_W_PER_K, gt=0.0)
    tau_exh: float = Field(default=30.0, gt=0.0)
    tau_sens: float = Field(default=2.0, gt=0.0)

    @model_validator(mode="after")
    def _physical(self) -> GeneratorConfig:
        if self.boost_ratio_rated <= 1.0:
            raise ValueError("boost_ratio_rated must exceed 1 (a turbocharger boosts)")
        return self


class CurveProvenance(BaseModel):
    """Provenance of one characteristic curve the pack ships (REQ-GEN-03).

    `scaled` is the honest label: True means the curve was fitted, scaled or
    generically assumed — never measured by this project. A reciprocating
    engine ships no compressor map, so there is nothing to cite for one.
    """

    model_config = ConfigDict(frozen=True)

    source: str
    scaled: bool


def _boost_target(output_w: float, p: np.ndarray) -> float:
    """Steady-state manifold pressure ratio: boost rising linearly with load."""
    boost_ratio_rated, p_rated = p[5], p[3]
    load_fraction = min(1.0, max(0.0, output_w / p_rated))
    return 1.0 + (boost_ratio_rated - 1.0) * load_fraction


class GeneratorEstimatorPack:
    """Reciprocating-engine generator estimator with boost and exhaust lags."""

    info: PackInfo = _INFO

    def __init__(self, config: GeneratorConfig | None = None) -> None:
        self._config = config or GeneratorConfig()
        # REQ-PCK-02: the sourced table is validated here, at pack load time,
        # so an entry without a source can never reach the engine.
        self._parameters = load_sourced_parameters(self._config)

    def config(self) -> GeneratorConfig:
        return self._config

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        c = self._config
        return np.array(
            [
                c.j,
                c.p0_fuel,
                c.e_willans,
                c.p_rated,
                c.omega_rated,
                c.boost_ratio_rated,
                c.tau_tc,
                c.phi_exh,
                c.k_exh,
                c.tau_exh,
                c.tau_sens,
            ]
        )

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from what the first frame actually determines.

        The boost ratio and the true exhaust gas temperature have no direct
        sensor (the thermocouple lags the gas); the filter (I04) converges
        on them. Claiming an initial value here would be a guess (AGENTS.md
        rule 6).
        """
        names: list[str] = []
        mean: list[float] = []
        std: list[float] = []
        speeds = [m.value for m in first.measurements if m.variable == "shaft_speed_ratio"]
        if speeds:
            # 1 % of rated: assumed speed-sensor noise band, not a measurement.
            names.append("shaft_speed_ratio")
            mean.append(float(speeds[0]))
            std.append(0.01)
        temps = [m.value for m in first.measurements if m.variable == "exhaust_temperature"]
        if temps:
            # The sensor reading lags the gas by tau_sens, so the gas
            # temperature carries a deliberately wide 25 K band (assumed).
            names.append("exhaust_temperature")
            mean.append(float(temps[0]))
            std.append(25.0)
        if not names:
            raise ValueError(
                "generator-estimator pack needs a shaft_speed or "
                "exhaust_temperature measurement to start"
            )
        return StateDistribution(names=names, mean=mean, std=std)

    def step(self, x, u, p, dt: float):
        if dt <= 0:
            raise ValueError(f"dt must be positive, got {dt}")
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        if x[0] <= 0:
            raise ValueError(
                f"shaft speed must stay positive, got {x[0]}; the pack cannot "
                "represent a stalled machine"
            )

        def derivative(state: np.ndarray) -> np.ndarray:
            omega, p_im, t_exh, _ = state
            p_fuel, p_load, t_amb = u[0], u[1], u[2]
            j, p0_fuel, e_willans = p[0], p[1], p[2]
            tau_tc, phi_exh, k_exh, tau_exh, tau_sens = p[6], p[7], p[8], p[9], p[10]
            p_engine = engine_power(p_fuel, p0_fuel, e_willans)
            c_exh = tau_exh * k_exh
            return np.array(
                [
                    (p_engine - p_load) / (j * omega),
                    (_boost_target(p_engine, p) - p_im) / tau_tc,
                    (phi_exh * p_fuel - k_exh * (t_exh - t_amb)) / c_exh,
                    (t_exh - state[3]) / tau_sens,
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

        Shaft speed (as a ratio to rated) and the boost ratio are direct
        sensors; the exhaust channel is the thermocouple reading (state
        T_sens), which lags the gas temperature the filter estimates.
        """
        x = np.asarray(x, dtype=float)
        p = np.asarray(p, dtype=float)
        return np.array([x[0] / p[4], x[1], x[3]])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        x = np.asarray(x, dtype=float)
        return {
            "shaft_speed_ratio": float(x[0] / np.asarray(p, dtype=float)[4]),
            "intake_manifold_pressure_ratio": float(x[1]),
            "exhaust_temperature": float(x[2]),
        }

    def steady_state(self, u, p) -> dict[str, float]:
        """The pack's equilibrium at one input, in SI units.

        Returns the output power, manifold pressure and exhaust temperature
        the model settles at. Shaft speed has no fuel-only fixed point — the
        governor closes that loop and is not modelled — so none is claimed.
        """
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        p_fuel, t_amb = u[0], u[2]
        p0_fuel, e_willans, phi_exh, k_exh = p[1], p[2], p[7], p[8]
        out = engine_power(p_fuel, p0_fuel, e_willans)
        return {
            "output_power": float(out),
            "intake_manifold_pressure_ratio": float(_boost_target(out, p)),
            "exhaust_temperature": float(t_amb + phi_exh * p_fuel / k_exh),
        }

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: supervision limits, not setpoints.
        # Speed limits are ratios of rated speed: the contract's Limit unit
        # set carries "1", and the ISO 8528-5 figures are stated as ratios.
        nameplate = asset.nameplate or {}
        return [
            Limit(
                name="max_shaft_speed_ratio",
                value=float(nameplate.get("max_shaft_speed_ratio_rated", _MAX_SPEED_RATIO)),
                unit="1",
                source=(
                    "ISO 8528-5:2018 class G2, transient frequency deviation on "
                    "a 100 % load decrease: <= +12 % of initial frequency "
                    "(Cummins white paper 5544386, table 1)"
                ),
                direction="upper",
            ),
            Limit(
                name="min_shaft_speed_ratio",
                value=float(nameplate.get("min_shaft_speed_ratio_rated", _MIN_SPEED_RATIO)),
                unit="1",
                source=(
                    "ISO 8528-5:2018 class G2, transient frequency deviation on "
                    "a BMEP load increase: <= -10 % of initial frequency "
                    "(Cummins white paper 5544386, table 1)"
                ),
                direction="lower",
            ),
            Limit(
                name="max_exhaust_temperature",
                value=float(nameplate.get("max_exhaust_temperature_K", _DEFAULT_MAX_EXHAUST_K)),
                unit="K",
                source=(
                    "assumption: EM0777-01 full-load stack temperature 737.75 K "
                    "plus an assumed 40 K margin; replace with the engine "
                    "manual's alarm setting via nameplate"
                ),
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                # Fuel input as fuel power (W): zero to the datasheet 100 %
                # load fuel rate of EM0777-01.
                "fuel_power": Interval(lower=0.0, upper=FUEL_AT_RATED_W),
                "load_power": Interval(lower=0.0, upper=1.0e6),
                "ambient_temperature": Interval(lower=233.15, upper=323.15),
            }
        )

    def parameters(self) -> Mapping[str, Parameter]:
        """The sourced parameter map, loaded and validated at construction."""
        return dict(self._parameters)

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE

    def curve_provenance(self) -> Mapping[str, CurveProvenance]:
        """Source and scaling label of every characteristic curve (REQ-GEN-03).

        The compressor-map clause is turbine-only: a reciprocating engine
        ships no compressor map and no surge margin, so none appears here.
        The provenance intent of REQ-GEN-03 is applied to the curves that do
        exist: every one states its source, and scaled or generic data says so.
        """
        return {
            "willans_fuel_map": CurveProvenance(
                source=(
                    "derived (scaled): least-squares Willans-line fit over the "
                    "four fuel-consumption points of EM0777-01 "
                    "(249.0/183.0/126.7/74.0 L/h at 100/75/50/25 % load, LHV "
                    "42780 kJ/kg, density 850 g/L); a fit, not engine data"
                ),
                scaled=True,
            ),
            "exhaust_temperature_curve": CurveProvenance(
                source=(
                    "derived (scaled): exhaust energy balance calibrated to the "
                    "single EM0777-01 full-load point (871 kW heat rejection, "
                    "464.6 degC stack temperature); the shape below full load is "
                    "generic and unvalidated"
                ),
                scaled=True,
            ),
            "boost_pressure_curve": CurveProvenance(
                source=(
                    "generic (scaled): manifold pressure rising linearly from "
                    "ambient to an assumed 300 kPa rated absolute pressure, "
                    "typical of a turbocharged-aftercooled large diesel; "
                    "EM0777-01 states no boost figure"
                ),
                scaled=True,
            ),
        }
