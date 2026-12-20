"""Power-module estimator pack — datasheet Foster network with an electro-thermal
loss loop (I07-4).

Spec 5.1 (power module column): the estimator's equations are

    Losses            P_loss = duty * VCE,sat(Tj, I) * I
                        + f_sw * (Eon(Tj, I, VCC) + Eoff(Tj, I, VCC))
    Each branch       tau_i * dT_i/dt = Rth_i * P_loss - T_i
    Junction          T_junction = T_case + sum(T_i)

State x = [T1, T2, T3, T4], the four branch rises over the case (K) — the
datasheet's own four-branch Foster fit (section 5, page 8 figure inset);
inputs u = [I, duty, f_sw, VCC, T_case] (A, 0-1, Hz, V, K); parameters p
in order (see parameters.py PARAMETER_ORDER):

    [t_printed_low/mid/high, vce_sat_low/mid/high, e_on_low/mid/high,
     e_off_low/mid/high, i_rated, v_dc_test, r_foster_1..4, tau_foster_1..4]

The loss curves are piecewise-linear in junction temperature over the
datasheet's three printed temperatures (constant outside them), linear in
collector current to the printed 450 A point and in DC-link voltage to
the printed 600 V test voltage — the same nameplate anchors the I07-3
simulator cites, in a separately written implementation (AGENTS.md rule
4: only nameplate data is shared, never model code). Each branch is
integrated exactly per step with the loss frozen over the step, and the
loss is evaluated at the junction temperature the previous step left —
the spec's electro-thermal loop. The datasheet's Foster form drives every
branch with the *total* loss power: it is a curve fit, not a heat-splitting
network, and the REQ-PCK-05 ledger is stated per branch accordingly.

Measurements (spec): case or heatsink temperature, current, DC voltage,
switching frequency. Published states: `junction_temperature_max` — the
junction temperature the D-05 limit applies to — plus the measured case
temperature. `thermal_cycle_count` by cycle size is published through
`rainflow.RainflowCounter` over the estimated junction series (the UKF
pushes sigma points through `step`, so no counting state can live in the
step path; supervision feeds the counter with each published value).

This pack is for supervision only, never for fast device protection
(REQ-PWM-03; the model card states it and acceptance/metrics.yaml records
that the D-05 gates are estimate-accuracy gates, not protection settings).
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
from statetwin.twinpacks.powermodule.parameters import (
    DATASHEET_CITATION,
    PARAMETER_ORDER,
    load_sourced_parameters,
)
from statetwin.twinpacks.powermodule.targets import PowerModuleTargets, load_pack_targets

# Evidence level E1: validated only in simulation against the cited
# datasheet values and the published rainflow example (AGENTS.md rule 11).
_INFO = PackInfo(
    name="power-module-estimator", version="0.1.0", device_type="power_module", evidence_level="E1"
)

# x = [T1, T2, T3, T4] (branch rises over case); u = [I, duty, f_sw, VCC, T_case].
_OBSERVABLE: tuple[str, ...] = ("case_temperature", "junction_temperature_max")

# Datasheet Table 3 maximum rated values — the input envelopes, as the
# simulator validates them (independently written; same printed numbers).
_PEAK_CURRENT_A = 900.0
_DC_MAX_V = 1200.0

# Initial junction spread over the case, in K: a stated assumption covering
# roughly the rated-point rise (RthJC 0.066 K/W at ~800 W of loss ~ 53 K),
# not a measurement.
_INITIAL_JUNCTION_STD_K = 30.0


class FosterLadder:
    """The pack's own four-branch Foster ladder, integrated exactly.

    Each branch solves `tau_i dT_i/dt = Rth_i P - T_i` for the loss power
    P held over the step; the exponential update is the exact solution,
    so the ladder reproduces the datasheet Zth curve (REQ-PWM-01).
    """

    def __init__(self, r_k_per_w: np.ndarray, tau_s: np.ndarray) -> None:
        r = np.asarray(r_k_per_w, dtype=float)
        tau = np.asarray(tau_s, dtype=float)
        if r.shape != tau.shape or r.ndim != 1 or r.size == 0:
            raise ValueError(
                f"Foster ladder needs one tau per resistance, got {r.size} resistances "
                f"and {tau.size} taus"
            )
        if not (np.isfinite(r) & (r > 0.0)).all() or not (np.isfinite(tau) & (tau > 0.0)).all():
            raise ValueError("Foster resistances and time constants must be positive and finite")
        self._r = r
        self._tau = tau
        self._rises = np.zeros_like(r)

    def step(self, power_w: float, dt: float) -> None:
        """Advance every branch under a loss power held for `dt` seconds."""
        if not dt > 0.0:
            raise ValueError(f"dt must be positive, got {dt}")
        if not np.isfinite(power_w):
            raise ValueError(f"power must be finite, got {power_w}")
        target = self._r * power_w
        self._rises = target + (self._rises - target) * np.exp(-dt / self._tau)

    def rise_k(self) -> float:
        """The junction-over-case temperature rise (K)."""
        return float(np.sum(self._rises))


def vce_sat_v(t_junction_k: float, collector_current_a: float, p: np.ndarray) -> float:
    """Collector-emitter saturation voltage (V) at the printed points.

    Piecewise-linear in junction temperature over the three printed
    temperatures (constant outside them), linear in current from zero to
    the printed 450 A point (the current shape is the stated assumption
    the parameter table records).
    """
    current_scale = collector_current_a / p[12]
    return float(np.interp(t_junction_k, p[0:3], p[3:6])) * current_scale


def switching_energies_j(
    t_junction_k: float, collector_current_a: float, dc_link_v: float, p: np.ndarray
) -> tuple[float, float]:
    """Turn-on and turn-off energy per pulse (J) at the printed points.

    Piecewise-linear in junction temperature over the printed three;
    linear in current and DC-link voltage down to zero from the printed
    450 A / 600 V operating point (stated assumptions).
    """
    scale = (collector_current_a / p[12]) * (dc_link_v / p[13])
    e_on = float(np.interp(t_junction_k, p[0:3], p[6:9])) * scale
    e_off = float(np.interp(t_junction_k, p[0:3], p[9:12])) * scale
    return e_on, e_off


def loss_power_w(t_junction_k: float, u: np.ndarray, p: np.ndarray) -> float:
    """The spec's loss equation at the given junction temperature (W).

    Conduction plus switching, from the datasheet curve anchors in `p`;
    `u = [I, duty, f_sw, VCC, T_case]`.
    """
    u = np.asarray(u, dtype=float)
    current_a = float(u[0])
    duty = float(u[1])
    f_sw_hz = float(u[2])
    dc_v = float(u[3])
    e_on, e_off = switching_energies_j(t_junction_k, current_a, dc_v, p)
    conduction = duty * vce_sat_v(t_junction_k, current_a, p) * current_a
    return conduction + f_sw_hz * (e_on + e_off)


class PowerModuleEstimatorPack:
    """Power-module estimator: Foster junction model with an electro-thermal loop."""

    info: PackInfo = _INFO

    def __init__(self) -> None:
        # REQ-PCK-02: the sourced table is validated here, at pack load
        # time, so an entry without a source can never reach the engine.
        self._parameters = load_sourced_parameters()
        # The D-05 targets, read from acceptance/metrics.yaml at build
        # time — never hard-coded (see targets.py).
        self._targets = load_pack_targets()

    def targets(self) -> PowerModuleTargets:
        """The D-05 acceptance targets the pack was built against."""
        return self._targets

    def datasheet_citation(self) -> str:
        """The datasheet citation the parameter table was read from."""
        return DATASHEET_CITATION

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        parameters = self._parameters
        return np.array([float(parameters[name].value) for name in PARAMETER_ORDER])

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from what the first frame actually determines.

        The case temperature is measured; the branch rises are not, so
        the junction starts at the case temperature with a wide, stated
        spread the filter converges from. Claiming a warm initial rise
        would be a guess (AGENTS.md rule 6).
        """
        case = [m.value for m in first.measurements if m.variable == "case_temperature"]
        if not case:
            raise ValueError("power-module-estimator pack needs a case_temperature measurement")
        return StateDistribution(
            names=["junction_temperature_max"],
            mean=[float(case[0])],
            std=[_INITIAL_JUNCTION_STD_K],
        )

    def step(self, x, u, p, dt: float):
        """One exact per-branch step with the loss frozen over it."""
        if not dt > 0.0:
            raise ValueError(f"dt must be positive, got {dt}")
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        self._validate_inputs(u)

        t_case = float(u[4])
        t_junction = t_case + float(np.sum(x))
        power = loss_power_w(t_junction, u, p)
        target = p[14:18] * power
        return target + (x - target) * np.exp(-dt / p[18:22])

    def measure(self, x, u, p):
        """Sensor values in observable_states order.

        The case temperature is the direct sensor; the junction
        temperature is the deterministic state map the filter tracks —
        the pack never guesses it (AGENTS.md rule 6).
        """
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        t_case = float(u[4])
        return np.array([t_case, t_case + float(np.sum(x))])

    def outputs(self, x, u, p) -> Mapping[str, float]:
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        t_case = float(u[4])
        return {
            "case_temperature": t_case,
            "junction_temperature_max": t_case + float(np.sum(x)),
        }

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: supervision limits, not setpoints.
        # The junction limit is the owner-approved D-05 target read from
        # acceptance/metrics.yaml at construction; nameplate overrides.
        nameplate = asset.nameplate or {}
        junction_limit_k = self._targets.junction_temperature_max_c + 273.15
        return [
            Limit(
                name="max_junction_temperature",
                value=float(nameplate.get("max_junction_temperature_K", junction_limit_k)),
                unit="K",
                source=(
                    "acceptance/metrics.yaml packs.power_module."
                    "junction_temperature_max_c (D-05, owner-approved): Tvj,op "
                    "= 150 degC per the FF450R12ME4_B11 datasheet rating "
                    "summary, converted; nameplate overrides"
                ),
                direction="upper",
            ),
            Limit(
                name="max_collector_current",
                value=float(nameplate.get("max_collector_current_A", 450.0)),
                unit="A",
                source=(
                    "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), Table 3: "
                    "ICDC = 450 A at TC = 100 degC, continuous; nameplate overrides"
                ),
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                # The tested range: continuous current to the ICDC rating,
                # the switching test voltage, and switching frequencies to
                # the tested 5 kHz. The Table 3 envelopes (ICRM 900 A,
                # VCES 1200 V) bound `step`'s inputs but are not tested here.
                "collector_current": Interval(lower=0.0, upper=450.0),
                "duty_cycle": Interval(lower=0.0, upper=1.0),
                "switching_frequency": Interval(lower=0.0, upper=5000.0),
                "dc_link_voltage": Interval(lower=0.0, upper=600.0),
                "case_temperature": Interval(lower=293.15, upper=423.15),
            }
        )

    def parameters(self) -> Mapping[str, Parameter]:
        """The sourced parameter map, loaded and validated at construction."""
        return dict(self._parameters)

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE

    def example_asset(self) -> Asset:
        """A minimal Asset wired to this pack, for tests and tooling."""
        return Asset(
            asset_id="pm-01",
            device_type="power_module",
            nameplate={},
            twinpack=f"{self.info.name}@{self.info.version}",
            bindings={"case_temperature": "bench", "collector_current": "bench"},
        )

    @staticmethod
    def _validate_inputs(u: np.ndarray) -> None:
        current_a = float(u[0])
        if not np.isfinite(u).all():
            raise ValueError(f"inputs must be finite, got {u}")
        if not 0.0 <= current_a <= _PEAK_CURRENT_A:
            raise ValueError(
                f"collector current must be within the ICRM envelope "
                f"(0..{_PEAK_CURRENT_A} A), got {current_a}"
            )
        duty = float(u[1])
        if not 0.0 <= duty <= 1.0:
            raise ValueError(f"duty cycle must be within 0..1, got {duty}")
        f_sw_hz = float(u[2])
        if f_sw_hz < 0.0:
            raise ValueError(f"switching frequency must be non-negative, got {f_sw_hz}")
        dc_v = float(u[3])
        if not 0.0 <= dc_v <= _DC_MAX_V:
            raise ValueError(
                f"DC-link voltage must be within the VCES envelope (0..{_DC_MAX_V} V), got {dc_v}"
            )
