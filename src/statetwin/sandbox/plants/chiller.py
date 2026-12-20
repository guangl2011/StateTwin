"""The chiller plant: a water-cooled vapour-compression chiller with
fouling (I08-3).

Device (the model card this module proposes, for owner review): a
Carrier AquaForce 30XW-V160, a variable-speed water-cooled screw
chiller on HFC-134a from an AHRI 550/590 and 551/591 certified series,
and the sibling models of the same catalog table as independent
check points. Every catalog number below was read from the catalog
PDF this session; see `tests/physics/test_chiller_plant.py` for the
full citation record.

Model shape (SANDBOX.md section 4: "Chiller — vapour-compression
cycle model with fouling"; the estimator's energy-balance and
reference-curve model is written separately for the pack, AGENTS.md
rule 4 — no model code is shared, only nameplate data):

- water side: the evaporator and condenser circuits each carry one
  lumped water mass, integrated in explicit Euler — the states whose
  dynamics a run actually resolves;
- refrigerant side: quasi-steady each step (an assumption: refrigerant
  thermal time constants are far below the water-side ones resolved
  here). The capacity control absorbs exactly the loop's heat pickup,
  up to the rated capacity, so the supply temperature is held until
  load exceeds the machine; the UA balances then fix the evaporating
  and condensing temperatures:

      T_ev = T_chw_mean - Q_ev / UA_ev_eff
      T_cd = T_cw_mean + Q_cd / UA_cd_eff
      Q_cd = Q_ev + W
      W    = Q_ev * (T_cd - T_ev) / (eta * T_ev)

  the compressor work being the Carnot relation between the two
  saturation temperatures times a second-law efficiency eta;
- fouling: each exchanger's fouling factor Rf (m2*K/W) is a truth
  state that grows asymptotically toward its service value,
  dRf/dt = growth_scale * (Rf_inf - Rf) / tau — the classical
  asymptotic fouling curve (the Rf(t) = Rf_inf * (1 - exp(-t/tau))
  form of Kern & Seaton 1959, cited from training data, not
  re-verified this session). Fouling enters the exchanger balance as
  a series resistance, 1/UA_eff = 1/UA_rating + Rf / A — the same
  heat-flux scaling AHRI 551/591 section 4.6.1 uses to convert a
  fouling factor allowance into temperature adjustments
  (dT_ILMTD = Rfoul * Q / Aw, equation 4).

Cited public data (REQ-SBX-10)
------------------------------

Carrier 30XW-V catalog, "Preliminary performance data"
(www.carrier.com/commercial/en/my/media/30XWV_tcm177-84441.pdf,
read 2026-12-20), model 30XW-V160: capacity 566.6 kW, full-load
COP@AHRI 5.67 kW/kW, IPLV@AHRI 9.61 kW/kW; siblings 30XW-V180/195/
200/235: 640.7 / 714.9 / 824.0 / 905.0 kW at 5.62 / 5.82 / 5.51 /
5.53 kW/kW and IPLV 9.76 / 9.83 / 9.66 / 9.61. The catalog's
rating-conditions note: evaporator leaving water 6.7 degC constant,
condenser entering water 29.4 / 23.8 / 18.3 / 18.3 degC at 100 / 75 /
50 / 25 % load, water flows held at full-load values (the AHRI I-P
schedule these published numbers were rated against).

ANSI/AHRI Standard 551/591-2026 (SI), read this session
(ahrinet.org/sites/default/files/AHRI%20551%20591-2026%20SI.pdf):

- section 5.4 and Table 6: part-load ratings at 100 / 75 / 50 / 25 %
  load, flows constant at full-load values; equation 22:
  IPLV.SI = 0.01*A + 0.42*B + 0.45*C + 0.12*D;
- Table 6: standard-rating fouling factor allowances — evaporator
  0.018 m2*K/kW, water-cooled condenser 0.044 m2*K/kW (the I-P
  editions print 0.000018 and 0.000044 m2*K/W; ARI 550/590-2003,
  public copy read this session);
- section 7, equation 38: water specific heat as a polynomial in the
  water temperature, cp0 = 4.2160 kJ/(kg*K), cp1 = -3.1103e-3,
  cp2 = 9.4433e-5, cp3 = -1.3901e-6, cp4 = 1.0770e-8,
  cp5 = -3.2220e-11 (kJ/(kg*K) per power of T in degC; a curve fit
  from NIST REFPROP v10.0, valid 0-100 degC). This module evaluates
  exactly these coefficients and no other water property;
- Table 5: application fouling range 0.000-0.180 m2*K/kW.

TEMA fouled-service value: treated cooling-tower water fouling
resistance 0.000176 m2*K/W (0.001 h*ft2*F/Btu), read this session
from public reproductions of the TEMA fouling-resistance table;
consistent with AHRI Table 5's ceiling.

The first law the cycle enforces every step, q_cd = q_ev + w, is the
identity of the published worked R-134a cycle in UBC OER Engineering
Thermodynamics section 5.5 (read this session): 247.6 - 130.1 =
117.5 kJ/kg.

Calibration and the one fitted number
-------------------------------------

The UA values and the full-load second-law efficiency
(eta_full = COP_rated * (T_cd,r - T_ev,r) / T_ev,r = 0.602) are
derived from the published full-load point through the stated design
approaches, so reproducing that point is calibration, not a check.
The fitted number is `part_load_efficiency_loss` (sigma): the machine
has no public part-load efficiency curve, so the assumption that its
second-law efficiency falls off linearly with load fraction is fitted
to the published IPLV, sigma = 0.06052. The test suite states which
checks remain independent after that (sibling full-load COPs and
IPLVs, an independent steady-state solve, closure, the second-law
bound, and the fouling response).

Stated assumptions (not published — marked per AGENTS.md rule 5)
----------------------------------------------------------------

- design approaches at rating: 3.0 K from mean evaporator water to
  saturated refrigerant, 4.0 K from condensing refrigerant to mean
  condenser water (no public source prints this machine's approach
  temperatures; the UA values inherit these);
- heat-exchanger areas via stated design heat fluxes: 9 kW/m2
  evaporator, 15 kW/m2 condenser (giving the fouling factors their
  leverage; the areas themselves are not published);
- water masses: 60 s residence time at rated flow per circuit;
- fouling asymptotes: condenser 0.000132 m2*K/W (the TEMA
  cooling-tower service value net of the AHRI allowance already in
  the rating), evaporator 0.0 (a closed chilled-water loop stays
  clean — an assumption; the growth scale input can force it);
  fouling time constant 90 days (no cited rate);
- the part-load efficiency shape: linear in load fraction, one
  parameter, fitted to the published IPLV as above;
- the quasi-steady refrigerant side (above), and no safety trips:
  above rated load the supply temperature rises without bound, and
  scenarios are expected to stay inside the tested range (the water
  property domain is 0-100 degC; leaving it raises).

Inputs (per step, SI units): `cooling_load` (W, >= 0 — the heat the
chilled-water loop picks up between supply and return),
`condenser_water_inlet_temperature` (K, default the rating value),
`fouling_growth_scale` (>= 0, default 1; 0 freezes fouling, values
above 1 accelerate it — the fault seam for "reduced cooling",
REQ-SBX-05, read every step so `FaultSchedule` patches take effect
immediately).

Faultable parameters (REQ-SBX-05): `fouling_growth_scale` (above).
The fouling factors themselves are truth states reported through
`state()` (REQ-SBX-03), as are the refrigerant temperatures.

Units are SI throughout (W, K, kg/s, s, m2*K/W).
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register

# AHRI 551/591-2026 (SI) equation 38: water specific heat against
# temperature in degC, kJ/(kg*K), a curve fit from NIST REFPROP v10.0,
# valid 0-100 degC. Coefficients listed in the module docstring.
_CP0 = 4.2160
_CP1 = -3.1103e-3
_CP2 = 9.4433e-5
_CP3 = -1.3901e-6
_CP4 = 1.0770e-8
_CP5 = -3.2220e-11

# Rating fouling factor allowance (m2*K/W), AHRI 551/591-2026 (SI)
# Table 6 (the I-P editions print the same value in m2*K/W); the
# evaporator's 0.000018 m2*K/W allowance likewise rides inside the
# published rating. The plant models fouling *beyond* the rating
# allowances, so these enter only through the asymptote below.
_RF_ALLOWANCE_CONDENSER = 0.000044

# TEMA treated cooling-tower water, fouled service (m2*K/W).
_RF_TEMA_TOWER = 0.000176

# Water property domain of the cited polynomial, in K.
_WATER_MIN_K = 273.15
_WATER_MAX_K = 373.15


def _water_cp(T_k: float) -> float:
    """Water specific heat, J/(kg*K), AHRI equation 38 (T in K)."""
    t_c = T_k - 273.15
    return (
        _CP0 + _CP1 * t_c + _CP2 * t_c**2 + _CP3 * t_c**3 + _CP4 * t_c**4 + _CP5 * t_c**5
    ) * 1000.0


@register
class ChillerPlant:
    """A water-cooled vapour-compression chiller whose water-side
    fouling factor grows towards its cited service value."""

    name: ClassVar[str] = "chiller"

    def __init__(
        self,
        *,
        rated_capacity_w: float = 566_600.0,
        rated_cop: float = 5.67,
        chilled_water_setpoint_k: float = 279.85,
        rating_rise_k: float = 5.6,
        condenser_water_inlet_rating_k: float = 302.55,
        evaporator_approach_k: float = 3.0,
        condenser_approach_k: float = 4.0,
        part_load_efficiency_loss: float = 0.06052,
        chilled_water_flow_kgps: float | None = None,
        condenser_water_flow_kgps: float | None = None,
        ua_evaporator_w_per_k: float | None = None,
        ua_condenser_w_per_k: float | None = None,
        evaporator_area_m2: float | None = None,
        condenser_area_m2: float | None = None,
        fouling_asymptote_evaporator: float = 0.0,
        fouling_asymptote_condenser: float = _RF_TEMA_TOWER - _RF_ALLOWANCE_CONDENSER,
        fouling_time_constant_s: float = 90.0 * 24.0 * 3600.0,
        initial_fouling_factor_evaporator: float = 0.0,
        initial_fouling_factor_condenser: float = 0.0,
        evaporator_water_mass_kg: float | None = None,
        condenser_water_mass_kg: float | None = None,
    ) -> None:
        """
        Defaults are the cited 30XW-V160 (module docstring). The None
        flows, conductances, areas and masses derive from the rated
        point and the stated assumptions: the AHRI rating rise, the
        design approaches, the design heat fluxes, and 60 s water
        residence times.
        """
        positive = {
            "rated_capacity_w": rated_capacity_w,
            "rated_cop": rated_cop,
            "rating_rise_k": rating_rise_k,
            "evaporator_approach_k": evaporator_approach_k,
            "condenser_approach_k": condenser_approach_k,
            "fouling_time_constant_s": fouling_time_constant_s,
        }
        bad = [k for k, v in positive.items() if not (v > 0.0) or not math.isfinite(v)]
        if bad:
            raise ValueError(f"parameters must be positive finite, bad: {bad}")
        for label, area in (
            ("evaporator_area_m2", evaporator_area_m2),
            ("condenser_area_m2", condenser_area_m2),
        ):
            if area is not None and (not (area > 0.0) or not math.isfinite(area)):
                raise ValueError(f"{label} must be positive finite, got {area}")
        for label, flow in (
            ("chilled_water_flow_kgps", chilled_water_flow_kgps),
            ("condenser_water_flow_kgps", condenser_water_flow_kgps),
        ):
            if flow is not None and (not (flow > 0.0) or not math.isfinite(flow)):
                raise ValueError(f"{label} must be positive finite, got {flow}")
        for label, mass in (
            ("evaporator_water_mass_kg", evaporator_water_mass_kg),
            ("condenser_water_mass_kg", condenser_water_mass_kg),
        ):
            if mass is not None and (not (mass > 0.0) or not math.isfinite(mass)):
                raise ValueError(f"{label} must be positive finite, got {mass}")
        for label, rf in (
            ("fouling_asymptote_evaporator", fouling_asymptote_evaporator),
            ("fouling_asymptote_condenser", fouling_asymptote_condenser),
            ("initial_fouling_factor_evaporator", initial_fouling_factor_evaporator),
            ("initial_fouling_factor_condenser", initial_fouling_factor_condenser),
        ):
            if not (rf >= 0.0) or not math.isfinite(rf):
                raise ValueError(f"{label} must be non-negative finite, got {rf}")
        if not (0.0 <= part_load_efficiency_loss < 1.0):
            raise ValueError(
                f"part_load_efficiency_loss must be in [0, 1), got {part_load_efficiency_loss}"
            )
        for label, t in (
            ("chilled_water_setpoint_k", chilled_water_setpoint_k),
            ("condenser_water_inlet_rating_k", condenser_water_inlet_rating_k),
        ):
            if not (_WATER_MIN_K < t < _WATER_MAX_K) or not math.isfinite(t):
                raise ValueError(
                    f"{label} must be inside the cited water property domain "
                    f"({_WATER_MIN_K:.2f}-{_WATER_MAX_K:.2f} K), got {t}"
                )

        self._rated_capacity = float(rated_capacity_w)
        self._rated_cop = float(rated_cop)
        self._setpoint_k = float(chilled_water_setpoint_k)
        self._rise_k = float(rating_rise_k)
        self._cw_in_rating_k = float(condenser_water_inlet_rating_k)
        self._sigma = float(part_load_efficiency_loss)

        # Rated quantities from the published point: rejection load by
        # the first law, water flows by the AHRI rated rise across each
        # circuit (cp at the mean water temperature, per section 5.1.3).
        self._rated_rejection = self._rated_capacity * (1.0 + 1.0 / self._rated_cop)
        cp_chw = _water_cp(self._setpoint_k + self._rise_k / 2.0)
        cp_cw = _water_cp(self._cw_in_rating_k + self._rise_k / 2.0)
        self._mdot_chw = (
            float(chilled_water_flow_kgps)
            if chilled_water_flow_kgps is not None
            else self._rated_capacity / (cp_chw * self._rise_k)
        )
        self._mdot_cw = (
            float(condenser_water_flow_kgps)
            if condenser_water_flow_kgps is not None
            else self._rated_rejection / (cp_cw * self._rise_k)
        )

        # Conductances and areas from the stated design approaches and
        # heat fluxes (assumptions — see the module docstring).
        self._ua_evap = (
            float(ua_evaporator_w_per_k)
            if ua_evaporator_w_per_k is not None
            else self._rated_capacity / float(evaporator_approach_k)
        )
        self._ua_cond = (
            float(ua_condenser_w_per_k)
            if ua_condenser_w_per_k is not None
            else self._rated_rejection / float(condenser_approach_k)
        )
        self._area_evap = (
            float(evaporator_area_m2)
            if evaporator_area_m2 is not None
            else self._rated_capacity / 9_000.0
        )
        self._area_cond = (
            float(condenser_area_m2)
            if condenser_area_m2 is not None
            else self._rated_rejection / 15_000.0
        )

        # Full-load second-law efficiency implied by the published COP
        # at the stated approaches; a COP above Carnot is impossible.
        tev_r = self._setpoint_k + self._rise_k / 2.0 - float(evaporator_approach_k)
        tcd_r = self._cw_in_rating_k + self._rise_k / 2.0 + float(condenser_approach_k)
        self._eta_full = self._rated_cop * (tcd_r - tev_r) / tev_r
        if not (0.0 < self._eta_full <= 1.0):
            raise ValueError(
                f"rated_cop {rated_cop} needs a second-law efficiency of "
                f"{self._eta_full:.3f} at the stated approaches; the value "
                "must be in (0, 1]"
            )

        # Water masses: 60 s residence at rated flow (assumption).
        self._mass_chw = (
            float(evaporator_water_mass_kg)
            if evaporator_water_mass_kg is not None
            else self._mdot_chw * 60.0
        )
        self._mass_cw = (
            float(condenser_water_mass_kg)
            if condenser_water_mass_kg is not None
            else self._mdot_cw * 60.0
        )

        self._rf_inf_evap = float(fouling_asymptote_evaporator)
        self._rf_inf_cond = float(fouling_asymptote_condenser)
        self._tau_fouling_s = float(fouling_time_constant_s)
        self._rf_initial_evap = float(initial_fouling_factor_evaporator)
        self._rf_initial_cond = float(initial_fouling_factor_condenser)

        self._rf_evap = self._rf_initial_evap
        self._rf_cond = self._rf_initial_cond
        self._chw_out_k = self._setpoint_k
        self._cw_out_k = self._cw_in_rating_k + self._rated_rejection / (self._mdot_cw * cp_cw)
        self._tev_k = tev_r
        self._tcd_k = tcd_r
        self._qe_w = self._rated_capacity
        self._w_w = self._rated_capacity / self._rated_cop
        self._qcd_w = self._rated_rejection
        self._cop = self._rated_cop

    # Rated quantities the checks read directly (nameplate, shared with
    # the pack per AGENTS.md rule 4).
    @property
    def rated_capacity_w(self) -> float:
        return self._rated_capacity

    @property
    def rated_condenser_load_w(self) -> float:
        return self._rated_rejection

    @property
    def chilled_water_flow_kgps(self) -> float:
        return self._mdot_chw

    @property
    def condenser_water_flow_kgps(self) -> float:
        return self._mdot_cw

    @property
    def full_load_second_law_efficiency(self) -> float:
        return self._eta_full

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # The generator is accepted (and unused for now) so that I02-7's
        # random parameter variation can draw here without an interface
        # change; the plant itself draws nothing yet.
        del rng
        self._rf_evap = self._rf_initial_evap
        self._rf_cond = self._rf_initial_cond
        cp_cw = _water_cp(self._cw_in_rating_k + self._rise_k / 2.0)
        self._chw_out_k = self._setpoint_k
        self._cw_out_k = self._cw_in_rating_k + self._rated_rejection / (self._mdot_cw * cp_cw)
        # Refrigerant states consistent with the rated start (the rating
        # fouling allowances are already inside the published COP).
        self._tev_k = self._setpoint_k + self._rise_k / 2.0 - self._rated_capacity / (self._ua_evap)
        self._tcd_k = (
            self._cw_in_rating_k
            + self._rated_rejection / (2.0 * self._mdot_cw * cp_cw)
            + self._rated_rejection / self._ua_cond
        )
        self._qe_w = self._rated_capacity
        self._w_w = self._rated_capacity / self._rated_cop
        self._qcd_w = self._rated_rejection
        self._cop = self._rated_cop
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        load_w = float(inputs.get("cooling_load", 0.0))
        if not (load_w >= 0.0) or not math.isfinite(load_w):
            raise ValueError(f"cooling_load must be a non-negative finite number, got {load_w}")
        cw_in_k = float(inputs.get("condenser_water_inlet_temperature", self._cw_in_rating_k))
        if not math.isfinite(cw_in_k):
            raise ValueError(f"condenser_water_inlet_temperature must be finite, got {cw_in_k}")
        growth_scale = float(inputs.get("fouling_growth_scale", 1.0))
        if not (growth_scale >= 0.0) or not math.isfinite(growth_scale):
            raise ValueError(
                f"fouling_growth_scale must be a non-negative finite number, got {growth_scale}"
            )

        for label, t in (
            ("chilled_water_outlet_temperature", self._chw_out_k),
            ("condenser_water_outlet_temperature", self._cw_out_k),
            ("condenser_water_inlet_temperature", cw_in_k),
        ):
            if not (_WATER_MIN_K < t < _WATER_MAX_K):
                raise ValueError(
                    f"{label} {t:.2f} K is outside the cited water property "
                    f"domain ({_WATER_MIN_K:.2f}-{_WATER_MAX_K:.2f} K)"
                )

        # Entering chilled-water temperature from the loop's heat
        # pickup; cp at the mean water temperature (AHRI section 5.1.3),
        # which depends on the answer, so a short fixed point.
        t_in_k = self._chw_out_k + load_w / (self._mdot_chw * _water_cp(self._chw_out_k))
        for _ in range(4):
            cp_mean = _water_cp((t_in_k + self._chw_out_k) / 2.0)
            t_in_k = self._chw_out_k + load_w / (self._mdot_chw * cp_mean)

        # Capacity control: absorb the loop's heat pickup to hold the
        # supply setpoint, capped at the rated capacity. The excess
        # leaves the supply temperature floating (no trip is modelled).
        cp_mean_chw = _water_cp((t_in_k + self._setpoint_k) / 2.0)
        qe_demand = self._mdot_chw * cp_mean_chw * (t_in_k - self._setpoint_k)
        qe_w = min(max(qe_demand, 0.0), self._rated_capacity)

        # Evaporating temperature from the evaporator UA balance with
        # the fouling resistance in series (AHRI section 4.6.1's flux
        # form: the resistance Rf/A carries the heat flux scaling).
        t_mean_chw = (t_in_k + self._chw_out_k) / 2.0
        tev_k = t_mean_chw - qe_w / self._ua_evap_eff(self._rf_evap, self._area_evap)

        # Second-law efficiency at this load fraction (the fitted
        # part-load shape), then the condensing temperature by fixed
        # point: T_cd = T_cw_mean + Q_cd(T_cd)/UA_cd_eff, with
        # Q_cd = Q_ev + W and W = Q_ev (T_cd - T_ev)/(eta T_ev).
        if qe_w > 0.0:
            phi = qe_w / self._rated_capacity
            eta = self._eta_full * (1.0 - self._sigma * (1.0 - phi))
            t_cw_mean_k = (cw_in_k + self._cw_out_k) / 2.0
            ua_cond_eff = self._ua_cond_eff(self._rf_cond, self._area_cond)
            tcd_k = max(t_cw_mean_k, tev_k) + 1.0
            for _ in range(100):
                cop = eta * tev_k / (tcd_k - tev_k)
                qcd_w = qe_w * (1.0 + 1.0 / cop)
                tcd_new = t_cw_mean_k + qcd_w / ua_cond_eff
                if abs(tcd_new - tcd_k) < 1e-10:
                    tcd_k = tcd_new
                    break
                tcd_k = tcd_new
            cop = eta * tev_k / (tcd_k - tev_k)
            w_w = qe_w / cop
            qcd_w = qe_w + w_w
        else:
            tcd_k = (cw_in_k + self._cw_out_k) / 2.0
            w_w = 0.0
            qcd_w = 0.0
            cop = 0.0

        # Water masses in explicit Euler; the same qcd that the truth
        # reports drives the condenser balance, so the first law holds
        # exactly by construction at every step.
        cp_chw = _water_cp(t_mean_chw)
        self._chw_out_k += dt * (load_w - qe_w) / (self._mass_chw * cp_chw)
        cp_cw = _water_cp((cw_in_k + self._cw_out_k) / 2.0)
        self._cw_out_k += (
            dt
            * (qcd_w - self._mdot_cw * cp_cw * (self._cw_out_k - cw_in_k))
            / (self._mass_cw * cp_cw)
        )

        # Fouling grows towards its service asymptote (asymptotic
        # fouling curve; rate constant an assumption — docstring).
        self._rf_evap += (
            dt * growth_scale * (self._rf_inf_evap - self._rf_evap) / (self._tau_fouling_s)
        )
        self._rf_cond += (
            dt * growth_scale * (self._rf_inf_cond - self._rf_cond) / (self._tau_fouling_s)
        )

        self._tev_k = tev_k
        self._tcd_k = tcd_k
        self._qe_w = qe_w
        self._w_w = w_w
        self._qcd_w = qcd_w
        self._cop = cop

    def _ua_evap_eff(self, rf: float, area_m2: float) -> float:
        """Effective evaporator conductance with fouling in series."""
        return 1.0 / (1.0 / self._ua_evap + rf / area_m2)

    def _ua_cond_eff(self, rf: float, area_m2: float) -> float:
        """Effective condenser conductance with fouling in series."""
        return 1.0 / (1.0 / self._ua_cond + rf / area_m2)

    def state(self) -> dict[str, float]:
        return {
            "chilled_water_outlet_temperature": self._chw_out_k,
            "condenser_water_outlet_temperature": self._cw_out_k,
            "evaporating_temperature": self._tev_k,
            "condensing_temperature": self._tcd_k,
            "cooling_capacity": self._qe_w,
            "compressor_power": self._w_w,
            "heat_rejection": self._qcd_w,
            "cop": self._cop,
            "fouling_factor_evaporator": self._rf_evap,
            "fouling_factor_condenser": self._rf_cond,
        }

    def outputs(self) -> dict[str, float]:
        # What a sensor could observe: the water probes, the flow-meter
        # heat computation (AHRI section 5.1.3, Q_ev = m cp (Tin-Tout))
        # and the power meter. The refrigerant temperatures and the
        # fouling factors stay truth-only.
        return {
            "chilled_water_outlet_temperature": self._chw_out_k,
            "condenser_water_outlet_temperature": self._cw_out_k,
            "cooling_capacity": self._qe_w,
            "compressor_power": self._w_w,
        }
