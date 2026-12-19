"""The power-module plant: one IGBT switch of the Infineon FF450R12ME4
EconoDUAL(TM)3 half-bridge module, simulated (I07-3).

Model shape (SANDBOX.md section 4: "Power module — high-order
electro-thermal network"; the estimator's low-order network is written
separately for the pack, AGENTS.md rule 4 — no model code is shared,
only the datasheet's nameplate numbers):

- losses, computed at the present junction temperature: conduction
  (`duty * VCE,sat(Tj, I) * I`) plus switching
  (`f_sw * (Eon(Tj, I, VCC) + Eoff(Tj, I, VCC))`);
- the junction-to-case path: the datasheet's own four-branch Foster
  network, integrated exactly per step (tau_i dT_i/dt = r_i P - T_i);
- the case: quasi-static on the printed case-to-heatsink resistance.

Cited public data (REQ-SBX-10)
------------------------------

Infineon FF450R12ME4 EconoDUAL(TM)3 module datasheet, Revision 1.10,
2025-07-02 (www.infineon.com). Part "IGBT, Inverter":

- section 2 "IGBT, Inverter", Table 4 "Characteristic values", Typ.
  column, at IC = 450 A, VGE = 15 V, Tvj = 25 / 125 / 150 degC:
  VCE,sat = 1.75 / 2.00 / 2.05 V; at VCC = 600 V, Lsigma = 35 nH,
  RG(on) = 1.3 Ohm: Eon = 15 / 26 / 28.5 mJ, Eoff = 38 / 55.5 /
  61.5 mJ; RthJC per IGBT = 0.066 K/W; RthCH per IGBT (lambda_grease
  = 1 W/(m·K)) = 0.0300 K/W;
- section 3 "Maximum rated values", Table 3: VCES = 1200 V,
  ICDC = 450 A (TC = 100 degC), ICRM = 900 A, Tvj op = -40..150 degC;
- section 5 "Characteristics diagrams", page 8, figure "Transient
  thermal impedance, IGBT, Inverter, Zth = f(t)" (log-log,
  0.001-10 s), inset table printed on the figure: i = 1..4,
  r_i = 0.00396 / 0.02178 / 0.02112 / 0.01914 K/W, tau_i = 0.01 /
  0.02 / 0.05 / 0.1 s. The four resistances sum to 0.06600 K/W, the
  printed RthJC; the drawn curve is this printed fit.

The physical check against these values lives in
`tests/physics/test_power_module_plant.py`.

Stated assumptions (not printed in the datasheet — marked per
AGENTS.md rule 5)
---------------------------------------------------

- VCE,sat scales linearly with collector current from zero to the
  printed 450 A point, and the switching energies scale linearly with
  both current (to the printed 450 A point) and DC-link voltage (to
  the printed 600 V test voltage). The datasheet draws the E = f(IC)
  and forward-characteristic curves, but its printed *numbers* anchor
  only the rated point, so the curves' shapes are fits, not reads;
- VCE,sat and the switching energies interpolate piecewise-linearly
  over the three printed junction temperatures and hold constant
  outside them (the datasheet prints nothing beyond 25-150 degC);
- the case node is quasi-static: the printed data carries no case
  capacitance, so the case-to-heatsink resistance acts on the total
  loss directly and the junction rise adds on top;
- the heatsink temperature is a boundary condition given to the plant
  as an input; the plant does not model a heatsink mass.

Inputs (per step, SI units): `collector_current` (A, 0..900, the
ICRM envelope of Table 3), `duty_cycle` (0..1, default 1),
`switching_frequency` (Hz, default 0), `dc_link_voltage` (V, default
600, the datasheet's switching-test voltage; up to VCES = 1200),
`heatsink_temperature` (K, default the constructor's value).

Faultable parameters (REQ-SBX-05): `rth_scale` scales every Foster
resistance (solder and bond-wire ageing raise Zth), and
`r_case_heatsink` is the cooling path (a fouled interface or slowed
fan). Both are read every step, so `FaultSchedule` patches take effect
immediately; `rth_scale` is also a constructor argument so
`PlantVariation` can draw it (REQ-SBX-03).

Units are SI throughout (V, A, W, K, s, Hz).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register

# Infineon FF450R12ME4 datasheet, Rev 1.10 (2025-07-02), part
# "IGBT, Inverter". Table 4 characteristic values (typ., 25/125/150 degC):
_T_PRINTED_K = (298.15, 398.15, 423.15)
_VCE_SAT_PRINTED_V = (1.75, 2.00, 2.05)
_EON_PRINTED_J = (0.015, 0.026, 0.0285)
_EOFF_PRINTED_J = (0.038, 0.0555, 0.0615)
# Table 4 thermal resistances:
_RTH_CH_PRINTED_K_PER_W = 0.0300
# Table 3 maximum rated values:
_RATED_CURRENT_A = 450.0
_PEAK_CURRENT_A = 900.0
_DC_TEST_V = 600.0
_DC_MAX_V = 1200.0

# Section 5, page 8, figure "Transient thermal impedance, IGBT,
# Inverter, Zth = f(t)": the inset table printed on the figure.
_R_FOSTER_K_PER_W = (0.00396, 0.02178, 0.02112, 0.01914)
_TAU_FOSTER_S = (0.01, 0.02, 0.05, 0.1)


def vce_sat_v(t_junction_k: float, collector_current_a: float = _RATED_CURRENT_A) -> float:
    """Collector-emitter saturation voltage (V) at the printed points.

    Piecewise-linear in junction temperature over the datasheet's
    three printed temperatures (constant outside them) and linear in
    current from zero to the printed 450 A point — the current shape
    is a stated assumption, not a curve read.
    """
    at_rated = float(np.interp(t_junction_k, _T_PRINTED_K, _VCE_SAT_PRINTED_V))
    return at_rated * collector_current_a / _RATED_CURRENT_A


def switching_energies_j(
    t_junction_k: float, collector_current_a: float, dc_link_v: float
) -> tuple[float, float]:
    """Turn-on and turn-off energy per pulse (J) at the printed points.

    Piecewise-linear in junction temperature over the printed three;
    linear in current and DC-link voltage down to zero from the
    printed 450 A / 600 V operating point (stated assumptions).
    """
    current_scale = collector_current_a / _RATED_CURRENT_A
    voltage_scale = dc_link_v / _DC_TEST_V
    scale = current_scale * voltage_scale
    e_on = float(np.interp(t_junction_k, _T_PRINTED_K, _EON_PRINTED_J)) * scale
    e_off = float(np.interp(t_junction_k, _T_PRINTED_K, _EOFF_PRINTED_J)) * scale
    return e_on, e_off


class FosterNetwork:
    """The datasheet's four-branch Foster network, integrated exactly.

    Each branch solves `tau_i dT_i/dt = r_i P - T_i` for the loss
    power P held constant over the step; the exponential update is the
    exact solution, so a resolved step sequence reproduces the printed
    Zth curve (REQ-SBX-10). The network carries junction-to-case only;
    the case sits below it.
    """

    def __init__(self, r_k_per_w: Sequence[float], tau_s: Sequence[float]) -> None:
        if len(r_k_per_w) != len(tau_s):
            raise ValueError(
                f"Foster network needs one tau per resistance, "
                f"got {len(r_k_per_w)} resistances and {len(tau_s)} taus"
            )
        if not all(math.isfinite(r) and r > 0.0 for r in r_k_per_w):
            raise ValueError(f"Foster resistances must be positive numbers, got {r_k_per_w}")
        if not all(math.isfinite(tau) and tau > 0.0 for tau in tau_s):
            raise ValueError(f"Foster time constants must be positive numbers, got {tau_s}")
        self._r = tuple(float(r) for r in r_k_per_w)
        self._tau = tuple(float(tau) for tau in tau_s)
        self._rises = [0.0] * len(self._r)

    def reset(self) -> None:
        """Zero every branch rise (junction at case temperature)."""
        self._rises = [0.0] * len(self._r)

    def step(self, power_w: float, dt: float) -> None:
        """Advance every branch under a loss power held for `dt` seconds."""
        if not (dt > 0.0):
            raise ValueError(f"dt must be positive, got {dt}")
        if not math.isfinite(power_w):
            raise ValueError(f"power must be finite, got {power_w}")
        self._rises = [
            r * power_w + (t_rise - r * power_w) * math.exp(-dt / tau)
            for r, tau, t_rise in zip(self._r, self._tau, self._rises, strict=True)
        ]

    def rise_k(self) -> float:
        """The junction-over-case temperature rise (K)."""
        return sum(self._rises)

    def branch_rises_k(self) -> tuple[float, ...]:
        """Each branch's rise over case (K), in the constructor's order."""
        return tuple(self._rises)


@register
class PowerModulePlant:
    """One IGBT switch of the FF450R12ME4, electro-thermal, as a Plant."""

    name: ClassVar[str] = "power_module"

    def __init__(
        self,
        *,
        rth_scale: float = 1.0,
        r_case_heatsink: float = _RTH_CH_PRINTED_K_PER_W,
        heatsink_temperature_k: float = 298.15,
    ) -> None:
        if not (math.isfinite(rth_scale) and rth_scale > 0.0):
            raise ValueError(f"rth_scale must be a positive number, got {rth_scale}")
        if not (math.isfinite(r_case_heatsink) and r_case_heatsink >= 0.0):
            raise ValueError(
                f"r_case_heatsink must be a non-negative number, got {r_case_heatsink}"
            )
        if not math.isfinite(heatsink_temperature_k):
            raise ValueError("heatsink_temperature_k must be finite")
        self._rth_scale = float(rth_scale)
        self._r_case_heatsink = float(r_case_heatsink)
        self._default_heatsink_k = float(heatsink_temperature_k)
        self._network = FosterNetwork(_R_FOSTER_K_PER_W, _TAU_FOSTER_S)
        self._last: dict[str, float] = {}
        self._heatsink_k = self._default_heatsink_k

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        """Zero the thermal state; the plant draws nothing itself.

        The generator is accepted so that I02-7's random parameter
        variation can draw the constructor arguments (rth_scale,
        r_case_heatsink) and rebuild the plant, without an interface
        change here.
        """
        del rng
        self._network.reset()
        self._heatsink_k = self._default_heatsink_k
        self._last = {}
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        """Advance one fixed step: losses at the present junction, then heat."""
        if not (dt > 0.0):
            raise ValueError(f"dt must be positive, got {dt}")

        current_a = float(inputs.get("collector_current", 0.0))
        if not (math.isfinite(current_a) and 0.0 <= current_a <= _PEAK_CURRENT_A):
            raise ValueError(
                f"collector current must be within the ICRM envelope "
                f"(0..{_PEAK_CURRENT_A} A), got {current_a}"
            )
        duty = float(inputs.get("duty_cycle", 1.0))
        if not (math.isfinite(duty) and 0.0 <= duty <= 1.0):
            raise ValueError(f"duty cycle must be within 0..1, got {duty}")
        f_sw_hz = float(inputs.get("switching_frequency", 0.0))
        if not (math.isfinite(f_sw_hz) and f_sw_hz >= 0.0):
            raise ValueError(f"switching frequency must be non-negative, got {f_sw_hz}")
        dc_v = float(inputs.get("dc_link_voltage", _DC_TEST_V))
        if not (math.isfinite(dc_v) and 0.0 <= dc_v <= _DC_MAX_V):
            raise ValueError(
                f"DC-link voltage must be within the VCES envelope (0..{_DC_MAX_V} V), got {dc_v}"
            )
        self._heatsink_k = float(inputs.get("heatsink_temperature", self._default_heatsink_k))
        if not math.isfinite(self._heatsink_k):
            raise ValueError("heatsink temperature must be finite")

        # Losses are evaluated at the junction temperature the previous
        # step left (the initial one on the first step) — the electro-
        # thermal loop of the spec's loss row.
        case_k = self._case_temperature_k()
        junction_k = case_k + self._rth_scale * self._network.rise_k()

        e_on_j, e_off_j = switching_energies_j(junction_k, current_a, dc_v)
        conduction_w = duty * vce_sat_v(junction_k, current_a) * current_a
        switching_w = f_sw_hz * (e_on_j + e_off_j)
        total_w = conduction_w + switching_w

        self._network.step(total_w, dt)
        self._last = {
            "collector_current": current_a,
            "duty_cycle": duty,
            "switching_frequency": f_sw_hz,
            "dc_link_voltage": dc_v,
            "conduction_loss": conduction_w,
            "switching_loss": switching_w,
            "total_loss": total_w,
        }

    def _case_temperature_k(self) -> float:
        """Quasi-static case: the printed RthCH acts on the total loss."""
        return self._heatsink_k + self._r_case_heatsink * self._last.get("total_loss", 0.0)

    def state(self) -> dict[str, float]:
        """Full internal state as truth: temperatures, losses, parameters."""
        case_k = self._case_temperature_k()
        junction_k = case_k + self._rth_scale * self._network.rise_k()
        return {
            "junction_temperature": junction_k,
            "case_temperature": case_k,
            "heatsink_temperature": self._heatsink_k,
            **{
                f"branch_rise_{i + 1}": self._rth_scale * rise
                for i, rise in enumerate(self._network.branch_rises_k())
            },
            **self._last,
            "rth_scale": self._rth_scale,
            "r_case_heatsink": self._r_case_heatsink,
        }

    def outputs(self) -> dict[str, float]:
        """What a sensor could observe: case temperature and the
        electrical quantities the spec's measurement list names
        (case or heatsink temperature, current, DC voltage, switching
        frequency). The junction temperature is truth, never here.
        """
        return {
            "case_temperature": self._case_temperature_k(),
            "collector_current": self._last.get("collector_current", 0.0),
            "dc_link_voltage": self._last.get("dc_link_voltage", 0.0),
            "switching_frequency": self._last.get("switching_frequency", 0.0),
        }
