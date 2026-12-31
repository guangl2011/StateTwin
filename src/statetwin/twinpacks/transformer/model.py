"""Transformer estimator pack — IEEE C57.91 exponential hot-spot model (I07-2).

Spec 5.1 (transformer column): the estimator uses the exponential form in
IEEE C57.91-2011 section 7. `K` is load divided by rated load; both rises
are differences from a reference, in kelvin:

    tau_o * dTo/dt = dTo_rated * ((K^2*R + 1)/(R + 1))^n - To
    tau_w * dTh/dt = dTh_rated * K^(2*m) - Th
    T_hotspot      = T_ambient + To + Th

State x = [To, Th] (kelvin rises over ambient); inputs u = [K, T_amb]
(per-unit load 0-2, kelvin); parameters p in order:

    [r, t_ambient_ref, tau_o, tau_w, d_to_rated, d_th_rated, n, m,
     k_rated_current]

The oil node and the winding node are independent first-order lags — the
winding rise does not feed the oil equation in the exponential form the
spec pins (the guide's hot-spot rise over oil is referenced to the
*present* top-oil temperature implicitly through Th over oil). Each node
is linear in its own rise at constant load, so the closed form is a pure
exponential relaxation, proved in tests/physics/test_transformer_estimator.py.

Ambient enters only through the published hot-spot sum — the rises are
referenced to ambient, so the ODEs themselves are ambient-independent. This
matches the C57.91 form and keeps the state free of an ambient-offset axis.

Published states (spec): `hot_spot_temperature` when the top-oil sensor is
fitted; a `hot_spot_temperature_range` (wider, honest) when it is not
(REQ-TRF-02). The 1-D state layout is shared between the variants; only the
measurement channel and the published form differ.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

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
from statetwin.twinpacks.transformer.parameters import load_sourced_parameters

# Evidence level E1: validated only in simulation against a cited worked
# example (AGENTS.md rule 11). The model card carries the statement.
_INFO = PackInfo(
    name="transformer-estimator", version="0.1.0", device_type="transformer", evidence_level="E1"
)

# The sensorless variant publishes a range whose half-width is the steady
# top-oil rise the removed sensor would have pinned (REQ-TRF-02).
_OBSERVABLE_FITTED: tuple[str, ...] = ("top_oil_temperature", "hot_spot_temperature")
_OBSERVABLE_SENSORLESS: tuple[str, ...] = ("top_oil_temperature",)


class TransformerConfig(BaseModel):
    """Validated estimator parameters; non-physical values refuse to build."""

    model_config = ConfigDict(extra="forbid")

    # Ratio of load loss at rated current to no-load loss.
    r: float = Field(default=5.0, gt=0.0)
    # Reference ambient the rises are quoted against (K).
    t_ambient_ref: float = Field(default=298.15, gt=0.0)
    # Oil and winding time constants (s).
    tau_o: float = Field(default=7200.0, gt=0.0)
    tau_w: float = Field(default=300.0, gt=0.0)
    # Rated top-oil rise over ambient (K) and hot-spot rise over oil (K).
    d_to_rated: float = Field(default=55.0, gt=0.0)
    d_th_rated: float = Field(default=23.0, gt=0.0)
    # C57.91 Table 4 exponents for ONAN cooling.
    n: float = Field(default=0.8, gt=0.0)
    m: float = Field(default=0.8, gt=0.0)
    # Per-unit current limit, from the parameter table's definition entry.
    k_rated_current: float = Field(default=1.0, gt=0.0)


def oil_rise_target(k: float, r: float, d_to_rated: float, n: float) -> float:
    """Steady top-oil rise over ambient at load ratio K (C57.91 exponential form)."""
    return d_to_rated * ((k**2 * r + 1.0) / (r + 1.0)) ** n


def winding_rise_target(k: float, d_th_rated: float, m: float) -> float:
    """Steady hot-spot rise over top-oil at load ratio K."""
    return d_th_rated * k ** (2.0 * m)


class TransformerEstimatorPack:
    """Transformer estimator with top-oil and winding hot-spot lags."""

    info: PackInfo = _INFO

    # Both states are temperature rises, which cannot be negative. At light
    # load the winding rise is near zero, so filter probes dip below it: up to
    # 5.6 K in 12 simulated runs with the holdout's 3 K process noise. The
    # 10 K slack is an assumption: about three times that noise.
    probe_floor: tuple[tuple[float, float], ...] = ((0.0, 10.0), (0.0, 10.0))

    def __init__(self, config: TransformerConfig | None = None) -> None:
        self._config = config or TransformerConfig()
        self._sensorless = False
        # REQ-PCK-02: the sourced table is validated here, at pack load time,
        # so an entry without a source can never reach the engine.
        self._parameters = load_sourced_parameters(self._config)

    def config(self) -> TransformerConfig:
        return self._config

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        c = self._config
        return np.array(
            [
                c.r,
                c.t_ambient_ref,
                c.tau_o,
                c.tau_w,
                c.d_to_rated,
                c.d_th_rated,
                c.n,
                c.m,
                c.k_rated_current,
            ]
        )

    def without_top_oil_sensor(self) -> TransformerEstimatorPack:
        """A copy of the pack with the top-oil sensor removed (REQ-TRF-02).

        The pack still runs — the rises are the same states — but the
        hot-spot range widens by the steady top-oil rise the sensor would
        have pinned, instead of a point value. A copy, never a mutation:
        the fitted pack must keep publishing its point.
        """
        variant = TransformerEstimatorPack(self._config)
        variant._sensorless = True
        return variant

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from what the first frame actually determines.

        Only the top-oil rise is directly observable (through the oil
        temperature minus ambient); the winding rise has no sensor, so the
        filter (I04) converges on it. Claiming an initial value would be a
        guess (AGENTS.md rule 6).
        """
        oil = [m.value for m in first.measurements if m.variable == "top_oil_temperature"]
        ambient = [m.value for m in first.measurements if m.variable == "ambient_temperature"]
        if not oil:
            raise ValueError("transformer-estimator pack needs a top_oil_temperature measurement")
        if not ambient:
            raise ValueError("transformer-estimator pack needs an ambient_temperature measurement")
        rise = float(oil[0]) - float(ambient[0])
        # 2 K: assumed oil-temperature sensor noise band, not a measurement.
        # The name is the published channel the sensor determines.
        return StateDistribution(names=["top_oil_temperature"], mean=[rise], std=[2.0])

    def step(self, x, u, p, dt: float):
        if dt <= 0:
            raise ValueError(f"dt must be positive, got {dt}")
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        if np.any(x < 0):
            raise ValueError(
                f"temperature rises must stay non-negative, got {x}; a negative "
                "rise is not physical for a loaded transformer"
            )

        def derivative(state: np.ndarray) -> np.ndarray:
            k = max(0.0, u[0])
            t_o, t_w = state
            r, tau_o, tau_w, d_to, d_th, n, m = p[0], p[2], p[3], p[4], p[5], p[6], p[7]
            to_target = oil_rise_target(k, r, d_to, n)
            th_target = winding_rise_target(k, d_th, m)
            return np.array([(to_target - t_o) / tau_o, (th_target - t_w) / tau_w])

        # Classic RK4: the engine hands us one dt; the pack owns the accuracy.
        k1 = derivative(x)
        k2 = derivative(x + 0.5 * dt * k1)
        k3 = derivative(x + 0.5 * dt * k2)
        k4 = derivative(x + dt * k3)
        return x + (dt / 6.0) * (k1 + 2 * k2 + 2 * k3 + k4)

    def measure(self, x, u, p):
        """Sensor values in observable_states order.

        The top-oil channel is absolute oil temperature (ambient plus rise);
        the hot-spot channel is the deterministic state map the filter
        tracks — the pack never guesses it (AGENTS.md rule 6). Without the
        oil sensor the channel reads the unobserved rise (zero mean), the
        same convention the engine pack uses for its unobserved boost.
        """
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        if self._sensorless:
            return np.array([0.0])
        return np.array([u[1] + x[0], x[0] + x[1]])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        t_amb = float(u[1])
        if self._sensorless:
            # REQ-TRF-02: the hot spot is not determinable, so the pack
            # publishes a range, never a point. The half-width is the
            # steady top-oil rise the missing sensor would have pinned:
            # the winding rise is still tracked, the oil rise is not.
            r, d_to, n = float(p[0]), float(p[4]), float(p[6])
            k = max(0.0, float(u[0]))
            half = oil_rise_target(k, r, d_to, n)
            hot_spot = t_amb + float(x[1])
            return {
                "hot_spot_temperature_range": (hot_spot - half, hot_spot + half),
            }
        return {
            "hot_spot_temperature": t_amb + float(x[0]) + float(x[1]),
            "top_oil_temperature": t_amb + float(x[0]),
        }

    def steady_state(self, u, p) -> dict[str, float]:
        """The pack's equilibrium at one input, in SI units."""
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        k = max(0.0, float(u[0]))
        t_amb = float(u[1])
        r, d_to, d_th, n, m = float(p[0]), float(p[4]), float(p[5]), float(p[6]), float(p[7])
        to = oil_rise_target(k, r, d_to, n)
        th = winding_rise_target(k, d_th, m)
        return {
            "top_oil_temperature": t_amb + to,
            "hot_spot_temperature": t_amb + to + th,
        }

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: supervision limits, not setpoints.
        nameplate = asset.nameplate or {}
        return [
            Limit(
                name="max_hot_spot_temperature",
                value=float(nameplate.get("max_hot_spot_temperature_K", 383.15)),
                unit="K",
                source=(
                    "IEC 60076-7:2005 Table 3: 110 degC hot-spot limit for a "
                    "65 K average-winding-rise design, converted; nameplate "
                    "overrides"
                ),
                direction="upper",
            ),
            Limit(
                name="max_top_oil_temperature",
                value=float(nameplate.get("max_top_oil_temperature_K", 378.15)),
                unit="K",
                source=(
                    "assumption: 105 degC top-oil limit per IEC 60076-7:2005 "
                    "section 4's ageing discussion, converted; nameplate overrides"
                ),
                direction="upper",
            ),
            Limit(
                name="max_current_per_unit",
                value=float(nameplate.get("max_current_per_unit", 1.0)),
                unit="1",
                source=(
                    "assumption: continuous per-unit current limit of 1.0, the "
                    "nameplate rating; C57.91 short-time guidance is not a "
                    "continuous limit. Replace with the nameplate rating"
                ),
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                # Per-unit load 0 to 2.0: the overload range C57.91's
                # exponential form is stated for, and the tested range here.
                "load_per_unit": Interval(lower=0.0, upper=2.0),
                "ambient_temperature": Interval(lower=233.15, upper=323.15),
            }
        )

    def parameters(self) -> Mapping[str, Parameter]:
        """The sourced parameter map, loaded and validated at construction."""
        return dict(self._parameters)

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE_FITTED if not self._sensorless else _OBSERVABLE_SENSORLESS

    def example_asset(self) -> Asset:
        """A minimal Asset wired to this pack, for tests and tooling."""
        return Asset(
            asset_id="tx-01",
            device_type="transformer",
            nameplate={},
            twinpack=f"{self.info.name}@{self.info.version}",
            bindings={"top_oil_temperature": "bench", "ambient_temperature": "bench"},
        )
