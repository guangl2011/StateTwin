"""Chiller estimator pack — pinned efficiency curve with a recursive
condenser-fouling tracker (I08-4).

Spec 5.1 (chiller column): the estimator's equations are an energy
balance and a reference curve, written independently of the I08-3
simulator (AGENTS.md rule 4 — only the cited nameplate numbers are
shared, never model code). From the measurements alone — the flow-meter
heat computation, the power meter, and the three water probes — the pack:

1. reconstructs the evaporating temperature from the clean-evaporator
   conductance balance,

       T_ev = T_chw_mean - Q_ev / UA_ev_rating,

   where T_chw_mean comes from the measured leaving water and the
   entering water the measured capacity implies (T_chw_in =
   T_chw_out + Q_ev / (mdot cp));

2. inverts the PINNED efficiency curve to ask what condensing
   temperature the measured COP implies,

       COP_meas = Q_ev / W,   T_cd_implied = T_ev (1 + eta(phi)/COP_meas),

   with eta(phi) = eta_full (1 - sigma (1 - phi)) pinned at its
   calibrated rating-point values — the pack calibrates, it never refits
   eta/sigma per scenario, because a free curve hides fouling (D-08);

3. tracks the condenser fouling recursively: the model's condensing
   temperature given the area-normalised fouling resistance rho (K/W) is

       T_cd_model = T_cw_mean + Q_cd (1/UA_cd_rating + rho),  Q_cd = Q_ev + W,

   which is LINEAR in rho — so the innovation
   e = T_cd_implied - T_cd_model is a linear observation of rho with
   sensitivity H = Q_cd, and a scalar Kalman filter is the exact
   recursive tracker (not a static fit, which D-08 measured lagging 41 %
   on the natural-rate 90-day run);

4. publishes the COP with a 90 % interval propagated from the declared
   sensor uncertainties — the interval that widens when flow or
   temperature sensors degrade (REQ-CHL-01).

State x = [rho] (K/W — the fouling factor in m2*K/W divided by the
stated condenser design area; the area is not an allowed unit
composition, REQ-CON-03, and the relative-error gate is unchanged under
the normalisation because both sides derive the same area from the same
stated design heat flux). Inputs u in order (see INPUT_ORDER):
[Q_ev measured, W measured, T_chw_out, T_cw_in, T_cw_out].

Water specific heat: this pack evaluates the AHRI 551/591-2026 (SI)
equation 38 polynomial itself — a cited public standard equation, the
same coefficients the plant cites, evaluated in a separately written
implementation. The published cycle first law Q_cd = Q_ev + W (the
identity the plant enforces every step) is the pack's published ledger.

Evidence level E1: validated only in simulation against the merged
I08-3 plant (AGENTS.md rule 11). Scoring runs use dt <= 10 s — the
plant's 60 s default sits on an Euler stability edge and per-step COP
oscillates there (D-08).
"""

from __future__ import annotations

import math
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
from statetwin.twinpacks.chiller.parameters import (
    CONDENSER_AREA_M2,
    PARAMETER_ORDER,
    load_sourced_parameters,
    water_specific_heat,
)
from statetwin.twinpacks.chiller.targets import ChillerTargets, load_pack_targets

# Evidence level E1: validated only in simulation (AGENTS.md rule 11).
_INFO = PackInfo(
    name="chiller-estimator", version="0.1.0", device_type="chiller", evidence_level="E1"
)

# x = [rho] — the area-normalised condenser fouling resistance (K/W);
# u = [Q_ev, W, T_chw_out, T_cw_in, T_cw_out].
_OBSERVABLE: tuple[str, ...] = (
    "cop",
    "cop_interval_half_width_relative",
    "condensing_temperature",
    "condenser_fouling_resistance",
    "cooling_capacity",
    "compressor_power",
    "heat_rejection",
)

INPUT_ORDER: tuple[str, ...] = (
    "cooling_capacity",
    "compressor_power",
    "chilled_water_outlet_temperature",
    "condenser_water_inlet_temperature",
    "condenser_water_outlet_temperature",
)

# The D-08 degraded sensor scale (acceptance/metrics.yaml packs.chiller:
# "+2 % flow, +0.5 K on each water probe — the scenario noise scale").
# Not in the parameter table: it is the degradation scenario's noise
# scale, not a property of the machine or of the nominal sensors.
DEGRADED_FLOW_RELATIVE_STD = 0.02
DEGRADED_PROBE_STD_K = 0.5

# 90 % two-sided normal quantile — the interval the coverage gates score.
_Z_90 = 1.6449


def cop_relative_std(
    q_ev_w: float,
    delta_t_chw_k: float,
    sigma_flow: float,
    sigma_probe_k: float,
    sigma_power: float,
) -> float:
    """Relative one-sigma uncertainty of the measured COP (1).

    Q_ev is the flow-meter heat computation (AHRI section 5.1.3,
    Q_ev = mdot cp (Tin - Tout)): the flow term is relative, the two
    chilled-water probes enter through the temperature difference, the
    power meter is relative. COP = Q_ev / W propagates in quadrature.
    """
    if q_ev_w <= 0.0 or delta_t_chw_k <= 0.0:
        return 0.0
    sigma_q_rel = math.sqrt(sigma_flow**2 + (2.0**0.5 * sigma_probe_k / delta_t_chw_k) ** 2)
    return math.sqrt(sigma_q_rel**2 + sigma_power**2)


class ChillerEstimatorPack:
    """Chiller estimator: pinned efficiency curve, recursive fouling tracker."""

    info: PackInfo = _INFO

    def __init__(self, *, targets_path=None) -> None:
        # REQ-PCK-02: the sourced table is validated here, at pack load
        # time, so an entry without a source can never reach the engine.
        self._parameters = load_sourced_parameters()
        # The D-08 targets, read from acceptance/metrics.yaml at build
        # time — never hard-coded (see targets.py).
        self._targets = (
            load_pack_targets() if targets_path is None else load_pack_targets(targets_path)
        )

    # -- parameter access -------------------------------------------------

    def targets(self) -> ChillerTargets:
        """The D-08 acceptance targets the pack was built against."""
        return self._targets

    def parameters(self) -> Mapping[str, Parameter]:
        """The sourced parameter map, loaded and validated at construction."""
        return dict(self._parameters)

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        return np.array([float(self._parameters[name].value) for name in PARAMETER_ORDER])

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE

    # -- the protocol -----------------------------------------------------

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from the declared clean-machine prior.

        A new machine's fouling resistance is the rating's clean value;
        the spread is the declared prior, not a measurement — the first
        frames only confirm it (AGENTS.md rule 6).
        """
        del first  # the prior is declared; no frame quantity sets it
        p = self._parameters
        return StateDistribution(
            names=["condenser_fouling_resistance"],
            mean=[0.0],
            std=[float(p["fouling_prior_std"].value)],
        )

    def step(self, x, u, p, dt: float):
        """Propagate the health state over one step.

        The state is a random walk: fouling drift is imperceptible on the
        measurement timescale and is resolved through measurement updates
        (the filter's process noise, scaled by the declared drift std). A
        drift equation here would import the plant's asymptotic fouling
        model — AGENTS.md rule 4.
        """
        if not dt > 0.0:
            raise ValueError(f"dt must be positive, got {dt}")
        u = np.asarray(u, dtype=float)
        if not np.isfinite(u).all():
            raise ValueError(f"inputs must be finite, got {u}")
        x = np.asarray(x, dtype=float)
        return np.maximum(x, 0.0)

    def measure(self, x, u, p):
        """Sensor values in observable_states order.

        The direct sensors are the water probes, the flow-meter heat
        computation and the power meter; the condensing temperature and
        the fouling resistance are the deterministic state map the filter
        tracks (the pack never guesses them, AGENTS.md rule 6).
        """
        outputs = self.outputs(x, u, p)
        return np.array([outputs[name] for name in _OBSERVABLE])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        """The published states: the COP ledger, its 90 % interval, and the
        health state (REQ-PCK-05's accounts are cooling_capacity,
        compressor_power and heat_rejection)."""
        u = np.asarray(u, dtype=float)
        x = np.asarray(x, dtype=float)
        q_ev = float(u[0])
        w = float(u[1])
        q_cd = q_ev + w
        rho = float(np.maximum(x[0], 0.0))
        cop, half_width = self.cop_interval(list(u), degraded=False)
        return {
            "cop": cop,
            "cop_interval_half_width_relative": half_width,
            "condensing_temperature": self._model_condensing(u, rho, p),
            "condenser_fouling_resistance": rho,
            "cooling_capacity": q_ev,
            "compressor_power": w,
            "heat_rejection": q_cd,
        }

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: nameplate supervision limits only.
        nameplate = asset.nameplate or {}
        p = self._parameters
        rated = float(p["rated_capacity_w"].value)
        rated_cop = float(p["rated_cop"].value)
        return [
            Limit(
                name="max_cooling_capacity",
                value=float(nameplate.get("max_cooling_capacity_W", rated)),
                unit="W",
                source=(
                    f"Carrier 30XW-V catalog, preliminary performance data, model "
                    f"30XW-V160: {rated / 1000.0:.1f} kW rated capacity at the AHRI "
                    "rating conditions; nameplate overrides"
                ),
                direction="upper",
            ),
            Limit(
                name="max_compressor_power",
                value=float(nameplate.get("max_compressor_power_W", rated / rated_cop)),
                unit="W",
                source=(
                    "derived from the published rating point: rated capacity / "
                    f"full-load COP@AHRI ({rated / rated_cop / 1000.0:.1f} kW); "
                    "nameplate overrides"
                ),
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        """The tested operating range (REQ-PCK-04): the plant's tested
        envelope — the four AHRI load fractions, condenser water
        18.3-29.4 degC. Operation outside it is flagged extrapolated (or
        abstained) by the engine's validity gate; the model card states
        the corners."""
        return OperatingDomain(
            input_ranges={
                # The four AHRI part-load points, 25 %..100 % of rated.
                "cooling_capacity": Interval(lower=141_650.0, upper=566_600.0),
                # The scored envelope's compressor power, bounded outward
                # with margin (measured 11.6..99.9 kW across the points).
                "compressor_power": Interval(lower=11_000.0, upper=101_000.0),
                # The setpoint as held (279.85 K) plus 0.5 K control margin.
                "chilled_water_outlet_temperature": Interval(lower=279.35, upper=280.35),
                # The cited rating schedule: 18.3..29.4 degC.
                "condenser_water_inlet_temperature": Interval(lower=291.45, upper=302.55),
                # The measured leaving condenser water across the envelope
                # (292.7..308.2 K), bounded outward with margin.
                "condenser_water_outlet_temperature": Interval(lower=292.25, upper=308.65),
            }
        )

    def example_asset(self) -> Asset:
        """A minimal Asset wired to this pack, for tests and tooling."""
        return Asset(
            asset_id="ch-01",
            device_type="chiller",
            nameplate={},
            twinpack=f"{self.info.name}@{self.info.version}",
            bindings={"cooling_capacity": "flow_meter", "compressor_power": "power_meter"},
        )

    # -- the estimator's own API ------------------------------------------

    def cop_interval(self, u, *, degraded: bool = False) -> tuple[float, float]:
        """The measured COP and its 90 % interval half-width (relative).

        With `degraded` the declared sensor uncertainties are inflated to
        the D-08 degraded scale (+2 % flow, +0.5 K probes) — the interval
        that must widen under injected sensor degradation (REQ-CHL-01).
        """
        u = np.asarray(u, dtype=float)
        q_ev = float(u[0])
        w = float(u[1])
        if w <= 0.0 or q_ev <= 0.0:
            # No cooling duty: the COP is 0/0 — publish the plant's
            # convention (zero duty, zero COP) with no claimed interval.
            return 0.0, 0.0
        p = self._parameters
        sigma_flow = float(p["sensor_flow_relative_std"].value)
        sigma_probe = float(p["sensor_probe_std_k"].value)
        sigma_power = float(p["sensor_power_relative_std"].value)
        if degraded:
            sigma_flow = DEGRADED_FLOW_RELATIVE_STD
            sigma_probe = DEGRADED_PROBE_STD_K
        delta_t = self._chw_rise_k(q_ev, float(u[2]))
        sigma_rel = cop_relative_std(q_ev, delta_t, sigma_flow, sigma_probe, sigma_power)
        return q_ev / w, _Z_90 * sigma_rel

    def condenser_water_heat(self, t_cw_in_k: float, t_cw_out_k: float, p: np.ndarray) -> float:
        """The condenser water-side heat account (W): mdot cp (Tout - Tin),
        the measured account the REQ-PCK-05 closure is scored against."""
        p = np.asarray(p, dtype=float)
        capacity_rate = float(p[PARAMETER_ORDER.index("condenser_water_capacity_rate")])
        setpoint = float(p[PARAMETER_ORDER.index("condenser_water_inlet_rating_k")])
        rise = float(p[PARAMETER_ORDER.index("rating_rise_k")])
        mdot = capacity_rate / water_specific_heat(setpoint + rise / 2.0)
        cp_mean = water_specific_heat((t_cw_in_k + t_cw_out_k) / 2.0)
        return mdot * cp_mean * (t_cw_out_k - t_cw_in_k)

    def fouling_tracker(self) -> CondenserFoulingTracker:
        """A fresh recursive tracker with the pack's declared tuning."""
        return CondenserFoulingTracker(self)

    # -- internals ---------------------------------------------------------

    def _chw_rise_k(self, q_ev_w: float, t_chw_out_k: float) -> float:
        """The chilled-water temperature rise the measured capacity implies."""
        p = self._parameters
        capacity_rate = float(p["chilled_water_capacity_rate"].value)
        setpoint = float(p["chilled_water_setpoint_k"].value)
        rise = float(p["rating_rise_k"].value)
        mdot = capacity_rate / water_specific_heat(setpoint + rise / 2.0)
        # cp at the mean water temperature depends on the rise itself.
        mean = t_chw_out_k + rise / 2.0
        for _ in range(4):
            mean = t_chw_out_k + q_ev_w / (2.0 * mdot * water_specific_heat(mean))
        return 2.0 * (mean - t_chw_out_k)

    def _evaporating_temperature(self, u, p: np.ndarray) -> float:
        """T_ev from the clean-evaporator balance (the stated assumption).

        The entering water temperature is the leaving water plus the rise
        the measured capacity implies; cp is evaluated at the mean water
        temperature, which depends on that rise — a short fixed point.
        """
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        q_ev = float(u[0])
        t_chw_out = float(u[2])
        capacity_rate = float(p[PARAMETER_ORDER.index("chilled_water_capacity_rate")])
        setpoint = float(p[PARAMETER_ORDER.index("chilled_water_setpoint_k")])
        rise = float(p[PARAMETER_ORDER.index("rating_rise_k")])
        mdot = capacity_rate / water_specific_heat(setpoint + rise / 2.0)
        t_mean = t_chw_out + rise / 2.0
        for _ in range(4):
            t_mean = t_chw_out + q_ev / (2.0 * mdot * water_specific_heat(t_mean))
        ua_ev = float(p[8])
        return t_mean - q_ev / ua_ev

    def _load_fraction(self, q_ev_w: float, p: np.ndarray) -> float:
        return float(min(max(q_ev_w / float(p[0]), 0.0), 1.0))

    def _efficiency(self, u, p: np.ndarray) -> float:
        """The PINNED efficiency at this load fraction (never refit)."""
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        phi = self._load_fraction(float(u[0]), p)
        return float(p[10]) * (1.0 - float(p[11]) * (1.0 - phi))

    def _model_condensing(self, u, rho: float, p: np.ndarray) -> float:
        """T_cd_model = T_cw_mean + Q_cd (1/UA_cd_rating + rho)."""
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        q_cd = float(u[0]) + float(u[1])
        ua_cd = float(p[9])
        return (float(u[3]) + float(u[4])) / 2.0 + q_cd * (1.0 / ua_cd + rho)

    def _implied_condensing(self, u, p: np.ndarray) -> float | None:
        """What condensing temperature the measured COP implies (K).

        None when there is no duty to invert: at zero load the COP is
        0/0 and the pack abstains from an inversion instead of guessing.
        """
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        q_ev = float(u[0])
        w = float(u[1])
        if w <= 0.0 or q_ev <= 0.0:
            return None
        t_ev = self._evaporating_temperature(u, p)
        eta = self._efficiency(u, p)
        return t_ev * (1.0 + eta / (q_ev / w))

    def _innovation_std(self, u, rho: float, p: np.ndarray) -> float:
        """One-sigma innovation noise, propagated from the declared sensor
        uncertainties by central differences over the five inputs."""
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        base = self._innovation(u, rho, p)
        if base is None:
            return 0.0
        sigmas = (
            float(self._parameters["sensor_flow_relative_std"].value) * float(u[0]),
            float(self._parameters["sensor_power_relative_std"].value) * float(u[1]),
            float(self._parameters["sensor_probe_std_k"].value),
            float(self._parameters["sensor_probe_std_k"].value),
            float(self._parameters["sensor_probe_std_k"].value),
        )
        variance = 0.0
        for index, sigma in enumerate(sigmas):
            up = np.array(u, dtype=float)
            um = np.array(u, dtype=float)
            up[index] += sigma
            um[index] -= sigma
            ep = self._innovation(up, rho, p)
            em = self._innovation(um, rho, p)
            if ep is None or em is None:
                continue
            variance += ((ep - em) / 2.0) ** 2
        return math.sqrt(variance)

    def _innovation(self, u, rho: float, p: np.ndarray) -> float | None:
        """e = T_cd_implied - T_cd_model (K) — linear in rho."""
        t_cd_implied = self._implied_condensing(u, p)
        if t_cd_implied is None:
            return None
        return t_cd_implied - self._model_condensing(u, rho, p)


class CondenserFoulingTracker:
    """The recursive condenser-fouling tracker (REQ-CHL-02).

    A scalar Kalman filter on the area-normalised fouling resistance
    rho (K/W): the innovation is linear in rho with sensitivity H = Q_cd,
    so the update is exact rather than linearised. Process noise is the
    declared drift std (a random walk per second); measurement noise is
    the sensor-propagated innovation std. This is the estimator D-08
    requires after a static fit measured 41 % lag on the natural-rate
    90-day run.
    """

    def __init__(self, pack: ChillerEstimatorPack) -> None:
        self._pack = pack
        self._p = pack.parameter_vector()
        prior_std = float(pack.parameters()["fouling_prior_std"].value)
        self._rho = 0.0
        self._variance = prior_std**2
        self._drift_std = float(pack.parameters()["fouling_drift_std"].value)
        self._min_load_fraction = float(pack.parameters()["min_tracker_load_fraction"].value)
        self.rho_series: list[float] = [self._rho]

    @property
    def rho(self) -> float:
        """The current area-normalised fouling resistance estimate (K/W)."""
        return self._rho

    @property
    def std(self) -> float:
        """The current estimate's standard deviation (K/W)."""
        return math.sqrt(max(self._variance, 0.0))

    @property
    def condenser_fouling_factor(self) -> float:
        """The estimate as a fouling factor (m2*K/W), via the stated design area."""
        return self._rho * CONDENSER_AREA_M2

    def holds(self, u) -> bool:
        """True below the declared minimum load fraction — the inversion is
        noise dominated there and the tracker holds instead of guessing."""
        u = np.asarray(u, dtype=float)
        return float(u[0]) < self._min_load_fraction * float(self._p[0])

    def update(self, u, dt: float) -> None:
        """One recursive update from one measurement frame."""
        if not dt > 0.0:
            raise ValueError(f"dt must be positive, got {dt}")
        u = np.asarray(u, dtype=float)
        if not np.isfinite(u).all():
            raise ValueError(f"inputs must be finite, got {u}")
        innovation = self._pack._innovation(u, self._rho, self._p)
        if innovation is None or self.holds(u):
            return  # no duty to invert: hold, never guess (AGENTS.md rule 6)
        h = float(u[0]) + float(u[1])  # dT_cd/drho = Q_cd, exact
        r = self._pack._innovation_std(u, self._rho, self._p) ** 2
        self._variance += (self._drift_std**2) * dt
        gain = self._variance * h / (h * h * self._variance + r) if r > 0.0 else 1.0 / h
        # Negative fouling resistance is unphysical: clip at the clean value.
        self._rho = max(0.0, self._rho + gain * innovation)
        self._variance = (1.0 - gain * h) * self._variance
        self.rho_series.append(self._rho)

    def model_cop(self, u) -> float:
        """The model COP with the tracked health state active (1)."""
        u = np.asarray(u, dtype=float)
        if float(u[0]) <= 0.0 or float(u[1]) <= 0.0:
            return 0.0
        t_ev = self._pack._evaporating_temperature(u, self._p)
        eta = self._pack._efficiency(u, self._p)
        t_cd = self._pack._model_condensing(u, self._rho, self._p)
        return eta * t_ev / (t_cd - t_ev)

    def carnot_cop(self, u) -> float:
        """The Carnot COP between the estimated saturation temperatures (1)."""
        u = np.asarray(u, dtype=float)
        t_ev = self._pack._evaporating_temperature(u, self._p)
        t_cd = self._pack._model_condensing(u, self._rho, self._p)
        return t_ev / (t_cd - t_ev)

    def efficiency_used(self, u) -> float:
        """The pinned second-law efficiency at this load fraction (1)."""
        return self._pack._efficiency(u, self._p)
