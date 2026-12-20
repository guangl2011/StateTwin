"""Independent checks of the chiller plant (I08-3, REQ-SBX-10).

The plant is a water-cooled vapour-compression chiller: two water-side
thermal masses (evaporator and condenser circuits), a quasi-steady
cycle whose evaporating and condensing temperatures follow UA balances
with the fouling resistances in series, and compressor work from the
Carnot relation between those temperatures times a second-law
efficiency. The checks below compare its behaviour against independent
public references and against algebra re-derived in this file, not
against the plant's own internals.

Published references, read and verified this session
----------------------------------------------------

Carrier 30XW-V catalog, "Preliminary performance data" table
(www.carrier.com/commercial/en/my/media/30XWV_tcm177-84441.pdf,
fetched and read 2026-12-20). The 30XW-V series is a variable-speed
water-cooled screw chiller on HFC-134a, certified to AHRI 550/590 and
551/591. Model 30XW-V160: cooling capacity 566.6 kW (161 USRT),
full-load COP@AHRI 5.67 kW/kW, IPLV@AHRI 9.61 kW/kW. Sibling models in
the same table: 30XW-V180 640.7 kW / 5.62 / 9.76, 30XW-V195 714.9 kW /
5.82 / 9.83, 30XW-V200 824.0 kW / 5.51 / 9.66, 30XW-V235 905.0 kW /
5.53 / 9.61. The catalog's rating-conditions note prints the AHRI
part-load schedule it rates at: evaporator leaving water 6.7 degC
constant, condenser entering water 29.4 / 23.8 / 18.3 / 18.3 degC at
100 / 75 / 50 / 25 % load, water flows held at their full-load values.

ANSI/AHRI Standard 551/591-2026 (SI)
(www.ahrinet.org/sites/default/files/AHRI%20551%20591-2026%20SI.pdf,
fetched and read 2026-12-20):

- Section 5.4: part-load ratings at 100 / 75 / 50 / 25 % load, Table 6
  note 3: part-load water flows held at the full-load values;
- Equation 22: IPLV.SI = 0.01*A + 0.42*B + 0.45*C + 0.12*D, the COPs
  at those four loads;
- Table 6: standard rating fouling factor allowances, evaporator
  Rfoul = 0.018 m2*K/kW and water-cooled condenser Rfoul = 0.044
  m2*K/kW (the I-P editions publish the same allowances as 0.000018
  and 0.000044 m2*K/W — ARI 550/590-2003, public copy at
  www.av8rdas.com/uploads/1/0/3/2/103277290/ari_550_590_2005.pdf,
  read 2026-12-20). Table 6's current SI conditions are 7.0 degC
  leaving chilled water and 30.0 degC condenser entering water; the
  Carrier catalog prints the I-P-edition schedule (6.7 / 29.4 degC)
  its own numbers were published against, so the checks here use the
  catalog's printed conditions for the catalog's numbers;
- Section 4.6.1: the fouling factor enters the exchanger balance as an
  added resistance scaled by the heat flux, dT_ILMTD = Rfoul * Q/Aw
  (equation 4) — the same series-resistance form the plant uses;
- Section 7, equation 38: water specific heat polynomial, cp0 = 4.2160
  kJ/(kg*K), cp1 = -3.1103e-3, cp2 = 9.4433e-5, cp3 = -1.3901e-6,
  cp4 = 1.0770e-8, cp5 = -3.2220e-11, valid 0-100 degC (curve fit from
  NIST REFPROP v10.0). The plant uses exactly these coefficients;
- Section 5.3 / Table 5: application fouling range 0.000 to 0.180
  m2*K/kW.

TEMA fouled-service value: treated cooling-tower water fouling
resistance 0.000176 m2*K/W (0.001 h*ft2*F/Btu), from public
reproductions of the TEMA fouling-resistance table (read this
session); consistent with AHRI Table 5's 0.180 m2*K/kW application
ceiling.

First-law closure reference: UBC OER Engineering Thermodynamics,
section 5.5 "Refrigeration cycle: R134a"
(thermo-oer-ubc.github.io/Thermo-OER/notebooks/Chapter5/CH5-Q5.html,
read 2026-12-20): a worked R-134a vapour-compression cycle whose
condenser, evaporator and compressor duties close the first law,
q_H = q_L + w = 247.6 - 130.1 = 117.5 kJ/kg. The plant enforces the
same identity at every step; the closure test holds it to 0.5 %, the
power-balance bar of REQ-SBX-08.

Calibration vs independent checks, stated plainly
-------------------------------------------------

The plant is calibrated on the model-160 full-load point (capacity and
COP) through the stated design approaches, so reproducing that point
is calibration, not a check. The single fitted number is the part-load
second-law-efficiency loss sigma, fitted to the published IPLV (no
public part-load efficiency curve exists for this machine); the IPLV
check therefore validates the weighting bookkeeping at a tight
tolerance, not an independent prediction. The independent published
checks are the sibling models' full-load COPs and IPLVs — the same
plant physics, scaled only by the siblings' published capacities,
against numbers never used in calibration. The remaining checks are
analytical: an independent steady-state solve, first-law closure, the
second-law bound, and the fouling response against Rf * q''.

Measured deviations this calibration produces, full-load COP first
(plant minus published, in kW/kW): -0.05, +0.15, -0.16, -0.14 for the
four siblings. The published sibling COPs themselves span 5.51-5.82
(spread 0.31), so the 0.30 tolerance covers the series' own design
spread; through the plant's COP sensitivity (dCOP/dTcd = -eta*Tev/
(Tcd-Tev)^2 = -0.19 (kW/kW)/K at rating) it is a 1.6 K condensing-
temperature budget, far tighter than any plausible modelling error.
Sibling IPLV deviations: +0.15, +0.22, +0.05, 0.00 against a 0.50
tolerance — the published sibling IPLVs span 9.61-9.83 and the
full-load COP differences propagate at the same scale.

Stated assumptions of the plant (not published — marked per AGENTS.md
rule 5, each also in the plant module docstring): the design
approaches (3.0 K evaporator mean-water-to-saturated-refrigerant,
4.0 K condensing-to-mean-water at rating); the heat-exchanger areas
via stated design heat fluxes (9 kW/m2 evaporator, 15 kW/m2
condenser); the water masses (60 s residence at rated flow); the
fouling asymptotes (condenser: TEMA service value net of the AHRI
allowance; evaporator: zero, a closed chilled-water loop) and the
asymptotic growth shape with its 90-day time constant (the Rf(t) =
Rf_inf*(1-exp(-t/tau)) form is the classical fouling curve — Kern &
Seaton 1959, cited from training data, not re-verified this session);
the linear-in-load part-load efficiency shape with its one fitted
parameter; and the quasi-steady refrigerant side (refrigerant thermal
time constants are far below the water-side ones the plant resolves).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.chiller import ChillerPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

# Carrier 30XW-V160 and its siblings (see the module docstring for the
# source of every number).
CAPACITY_W = 566_600.0  # W, model 160 full-load net refrigerating capacity
FULL_LOAD_COP = 5.67  # kW/kW, model 160, AHRI conditions
PUBLISHED_IPLV = 9.61  # kW/kW, model 160
CONDENSER_LOAD_W = CAPACITY_W * (1.0 + 1.0 / FULL_LOAD_COP)  # first law

SIBLINGS = (
    # (capacity W, published full-load COP, published IPLV), same table
    (640_700.0, 5.62, 9.76),
    (714_900.0, 5.82, 9.83),
    (824_000.0, 5.51, 9.66),
    (905_000.0, 5.53, 9.61),
)

# AHRI part-load conditions the catalog prints for these numbers.
SUPPLY_C = 6.7  # degC, evaporator leaving water, all loads
EWT_SCHEDULE_C = (29.4, 23.8, 18.3, 18.3)  # degC, 100/75/50/25 % load
LOADS = (1.0, 0.75, 0.5, 0.25)
IPLV_WEIGHTS = (0.01, 0.42, 0.45, 0.12)  # AHRI 551/591 equation 22

RATING_RISE_K = 5.6  # K, AHRI I-P 10 F water rise, both circuits

# Fouling values (m2*K/W): the rating allowance the catalog numbers
# already carry, and the TEMA fouled-service value for tower water.
RF_ALLOWANCE_COND = 0.000044  # AHRI 551/591 Table 6
RF_TEMA_TOWER = 0.000176  # TEMA treated cooling-tower water

SUPPLY_K = SUPPLY_C + 273.15
FULL_LOAD_EWT_K = EWT_SCHEDULE_C[0] + 273.15

COP_TOLERANCE_SIBLING = 0.30  # kW/kW, see the module docstring budget
IPLV_TOLERANCE_SIBLING = 0.50  # kW/kW, see the module docstring budget


def _rating_plant(**overrides: object) -> ChillerPlant:
    """The cited 30XW-V160 with its published full-load numbers."""
    params: dict[str, object] = dict(
        rated_capacity_w=CAPACITY_W,
        rated_cop=FULL_LOAD_COP,
    )
    params.update(overrides)
    return ChillerPlant(**params)  # type: ignore[arg-type]


def _run_to_steady_state(
    plant: ChillerPlant,
    load_w: float,
    condenser_inlet_k: float,
    *,
    steps: int = 600,
    dt: float = 1.0,
) -> dict[str, float]:
    """Hold fixed inputs until the water masses settle, then read truth.

    Fouling growth is frozen: these are fixed-condition checks against
    stated fouling values, and the growth dynamics have their own test.
    """
    rng = np.random.default_rng(0)
    plant.reset(rng)
    inputs = {
        "cooling_load": load_w,
        "condenser_water_inlet_temperature": condenser_inlet_k,
        "fouling_growth_scale": 0.0,
    }
    for _ in range(steps):
        plant.step(inputs, dt)
    return plant.state()


def _plant_iplv(plant: ChillerPlant, capacity_w: float = CAPACITY_W) -> float:
    """IPLV.SI per AHRI equation 22 from plant steady states."""
    total = 0.0
    for load, ewt_c, weight in zip(LOADS, EWT_SCHEDULE_C, IPLV_WEIGHTS, strict=True):
        state = _run_to_steady_state(plant, load * capacity_w, ewt_c + 273.15)
        total += weight * state["cop"]
    return total


def _independent_steady_state(
    load_w: float,
    ewt_k: float,
    *,
    fouling_cond: float = 0.0,
    capacity_w: float = CAPACITY_W,
) -> dict[str, float]:
    """The steady-state cycle re-derived here, independent of the plant.

    Same cited inputs (capacity, COP, approaches, AHRI cp polynomial),
    different solution method: the condensing temperature is found by
    bisection on the energy balance instead of the plant's fixed-point
    iteration.
    """
    cop_r = FULL_LOAD_COP
    cond_load_r = capacity_w * (1.0 + 1.0 / cop_r)

    def cp(T_c: float) -> float:
        return (
            4.2160
            - 3.1103e-3 * T_c
            + 9.4433e-5 * T_c**2
            - 1.3901e-6 * T_c**3
            + 1.0770e-8 * T_c**4
            - 3.2220e-11 * T_c**5
        ) * 1000.0

    supply_c = SUPPLY_C
    mdot_chw = capacity_w / (cp(supply_c + RATING_RISE_K / 2) * RATING_RISE_K)
    mdot_cw = cond_load_r / (cp(EWT_SCHEDULE_C[0] + RATING_RISE_K / 2) * RATING_RISE_K)
    uae = capacity_w / 3.0
    uac = cond_load_r / 4.0
    tev_r = supply_c + RATING_RISE_K / 2 - 3.0 + 273.15
    tcd_r = EWT_SCHEDULE_C[0] + RATING_RISE_K / 2 + 4.0 + 273.15
    eta_full = cop_r * (tcd_r - tev_r) / tev_r

    if load_w <= 0.0:
        return {
            # Compressor off: the refrigerant equilibrates with each
            # exchanger's water — supply side at the settled supply
            # temperature, condenser side at the tower inlet.
            "evaporating_temperature": SUPPLY_K,
            "condensing_temperature": ewt_k,
            "compressor_power": 0.0,
            "cooling_capacity": 0.0,
            "heat_rejection": 0.0,
            "chilled_water_outlet_temperature": SUPPLY_K,
        }
    phi = load_w / capacity_w
    eta = eta_full * (1.0 - 0.06052 * (1.0 - phi))

    def mean_water_k(supply_k: float, heat_w: float, flow_kgps: float) -> float:
        """Settled mean water temperature, self-consistent in cp."""
        t_mean_k = supply_k + 2.0
        for _ in range(80):
            t_mean_k = supply_k + heat_w / (2.0 * flow_kgps * cp(t_mean_k - 273.15))
        return t_mean_k

    t_mean = mean_water_k(SUPPLY_K, load_w, mdot_chw)
    tev = t_mean - load_w / uae
    a_cond = cond_load_r / 15_000.0
    uac_eff = 1.0 / (1.0 / uac + fouling_cond / a_cond)

    def tcd_residual(tcd: float) -> float:
        cop = eta * tev / (tcd - tev)
        qcd = load_w * (1.0 + 1.0 / cop)
        t_cw_mean = mean_water_k(ewt_k, qcd, mdot_cw)
        return uac_eff * (tcd - t_cw_mean) - qcd

    lo, hi = ewt_k + 1.0, ewt_k + 200.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if tcd_residual(mid) < 0.0:
            lo = mid
        else:
            hi = mid
    tcd = (lo + hi) / 2.0
    cop = eta * tev / (tcd - tev)
    w = load_w / cop
    qcd = load_w + w
    return {
        "evaporating_temperature": tev,
        "condensing_temperature": tcd,
        "compressor_power": w,
        "cooling_capacity": load_w,
        "heat_rejection": qcd,
    }


@pytest.mark.req("REQ-SBX-10")
def test_nameplate_matches_cited_catalog() -> None:
    """REQ-SBX-10: the derived rated quantities sit on the catalog point."""
    plant = _rating_plant()
    assert plant.rated_capacity_w == pytest.approx(CAPACITY_W)
    assert plant.rated_condenser_load_w == pytest.approx(CONDENSER_LOAD_W, rel=1e-3)
    # AHRI rated water flows: the 5.6 K rise across each circuit.
    assert plant.chilled_water_flow_kgps == pytest.approx(
        CAPACITY_W / (4194.0 * RATING_RISE_K), rel=0.01
    )
    assert plant.condenser_water_flow_kgps == pytest.approx(
        CONDENSER_LOAD_W / (4194.0 * RATING_RISE_K), rel=0.01
    )
    # The second-law efficiency the published COP implies at the stated
    # approaches: COP_rated * (Tcd - Tev) / Tev.
    assert plant.full_load_second_law_efficiency == pytest.approx(0.6022, abs=5e-4)


@pytest.mark.req("REQ-SBX-10")
def test_full_load_lands_on_the_cited_point() -> None:
    """REQ-SBX-10: calibration point reproduced by the settled plant.

    This is the calibration, not an independent check: the UA values and
    the full-load second-law efficiency derive from this very point. The
    test pins the derivation's arithmetic end to end.
    """
    state = _run_to_steady_state(_rating_plant(), CAPACITY_W, FULL_LOAD_EWT_K)
    assert state["cop"] == pytest.approx(FULL_LOAD_COP, abs=0.02)
    assert state["cooling_capacity"] == pytest.approx(CAPACITY_W, rel=1e-3)
    assert state["compressor_power"] == pytest.approx(CAPACITY_W / FULL_LOAD_COP, rel=5e-3)
    assert state["heat_rejection"] == pytest.approx(CONDENSER_LOAD_W, rel=5e-3)
    # The setpoint is held at rated load.
    assert state["chilled_water_outlet_temperature"] == pytest.approx(SUPPLY_K, abs=0.05)


@pytest.mark.req("REQ-SBX-10")
def test_iplv_reproduces_the_published_weighting() -> None:
    """REQ-SBX-10: equation 22 over plant steady states equals 9.61.

    The part-load efficiency shape's one parameter is fitted to this
    published value (declared in the model card), so the check validates
    the AHRI bookkeeping — weights, per-point conditions, constant
    full-load flows — not an unseen prediction.
    """
    assert _plant_iplv(_rating_plant()) == pytest.approx(PUBLISHED_IPLV, abs=0.05)


@pytest.mark.req("REQ-SBX-10")
@pytest.mark.parametrize("capacity_w,cop_published", [(c, cop) for c, cop, _ in SIBLINGS])
def test_sibling_full_load_cop(capacity_w: float, cop_published: float) -> None:
    """REQ-SBX-10: sibling published COPs, not used in calibration.

    The same physics scaled only by the sibling's published capacity
    must land on its published full-load COP within the series' own
    spread (0.30 kW/kW — the budget in the module docstring).
    """
    state = _run_to_steady_state(
        _rating_plant(rated_capacity_w=capacity_w), capacity_w, FULL_LOAD_EWT_K
    )
    assert state["cop"] == pytest.approx(cop_published, abs=COP_TOLERANCE_SIBLING)


@pytest.mark.req("REQ-SBX-10")
@pytest.mark.parametrize("capacity_w,iplv_published", [(c, iplv) for c, _, iplv in SIBLINGS])
def test_sibling_iplv(capacity_w: float, iplv_published: float) -> None:
    """REQ-SBX-10: sibling published IPLVs, also not used in calibration."""
    predicted = _plant_iplv(_rating_plant(rated_capacity_w=capacity_w), capacity_w=capacity_w)
    assert predicted == pytest.approx(iplv_published, abs=IPLV_TOLERANCE_SIBLING)


@pytest.mark.req("REQ-SBX-10")
@pytest.mark.parametrize(
    "load_w,ewt_k",
    [
        # 0.99 of rating: just below the capacity cap's knife edge, so
        # the settled state is the balance's own fixed point.
        (0.99 * CAPACITY_W, FULL_LOAD_EWT_K),
        (0.5 * CAPACITY_W, EWT_SCHEDULE_C[2] + 273.15),
        (0.0, FULL_LOAD_EWT_K),
    ],
)
def test_steady_state_matches_independent_solve(load_w: float, ewt_k: float) -> None:
    """REQ-SBX-10: the settled plant equals the independently solved cycle.

    The reference in `_independent_steady_state` re-derives the UA
    values, the efficiency and the balance from the cited numbers and
    solves for the condensing temperature by bisection.
    """
    plant = _rating_plant()
    # 3000 s: the water masses settle to machine precision (60 s
    # residence), so the comparison is against the true steady state,
    # not a settling residual.
    state = _run_to_steady_state(plant, load_w, ewt_k, steps=3000)
    reference = _independent_steady_state(load_w, ewt_k)
    for key in (
        "evaporating_temperature",
        "condensing_temperature",
        "compressor_power",
        "cooling_capacity",
        "heat_rejection",
    ):
        assert state[key] == pytest.approx(reference[key], abs=1e-3, rel=1e-6), key


@pytest.mark.req("REQ-SBX-10")
def test_first_law_closes_at_every_step() -> None:
    """REQ-SBX-10: q_H = q_L + w at every step, as the cited cycle does.

    The UBC OER worked cycle verifies 247.6 - 130.1 = 117.5 kJ/kg; the
    plant must hold the same identity within REQ-SBX-08's 0.5 % bar
    through a transient, not only at steady state.
    """
    plant = _rating_plant()
    rng = np.random.default_rng(0)
    plant.reset(rng)
    schedule = (
        [(CAPACITY_W, FULL_LOAD_EWT_K)] * 200
        + [(0.25 * CAPACITY_W, EWT_SCHEDULE_C[3] + 273.15)] * 200
        + [(0.0, FULL_LOAD_EWT_K)] * 100
    )
    for load_w, ewt_k in schedule:
        plant.step(
            {
                "cooling_load": load_w,
                "condenser_water_inlet_temperature": ewt_k,
            },
            1.0,
        )
        state = plant.state()
        imbalance = abs(
            state["heat_rejection"] - state["cooling_capacity"] - state["compressor_power"]
        )
        if state["heat_rejection"] > 1.0:
            assert imbalance <= 0.005 * state["heat_rejection"]


@pytest.mark.req("REQ-SBX-10")
def test_cop_respects_the_second_law() -> None:
    """REQ-SBX-10: COP never exceeds the Carnot bound of its own states.

    A machine whose published COP equals the Carnot COP at rating, run
    with the part-load loss removed, is thermodynamically reversible:
    its COP must equal the Carnot COP computed from its own
    evaporating and condensing temperatures at every operating point.
    """
    tev_r = SUPPLY_K + RATING_RISE_K / 2.0 - 3.0
    tcd_r = FULL_LOAD_EWT_K + RATING_RISE_K / 2.0 + 4.0
    reversible = _rating_plant(rated_cop=tev_r / (tcd_r - tev_r), part_load_efficiency_loss=0.0)
    state = _run_to_steady_state(reversible, 0.75 * CAPACITY_W, FULL_LOAD_EWT_K)
    carnot = state["evaporating_temperature"] / (
        state["condensing_temperature"] - state["evaporating_temperature"]
    )
    assert state["cop"] == pytest.approx(carnot, rel=1e-6)

    # The calibrated machine sits strictly below the bound.
    state = _run_to_steady_state(_rating_plant(), 0.75 * CAPACITY_W, FULL_LOAD_EWT_K)
    carnot = state["evaporating_temperature"] / (
        state["condensing_temperature"] - state["evaporating_temperature"]
    )
    assert state["cop"] < carnot


@pytest.mark.req("REQ-SBX-10")
def test_fouling_response_matches_the_published_resistance_form() -> None:
    """REQ-SBX-10: added fouling resistance acts through the flux form.

    AHRI section 4.6.1 scales a fouling factor by the heat flux
    (equation 4, dT_ILMTD = Rfoul * Q/Aw). The plant's condensing-
    temperature rise against a clean machine must match Rf * q'' at the
    TEMA service value, and the compressor must pay for it.
    """
    design_flux_w_m2 = 15_000.0  # W/m2, the stated condenser design flux
    rf_service = RF_TEMA_TOWER - RF_ALLOWANCE_COND
    clean = _run_to_steady_state(_rating_plant(), CAPACITY_W, FULL_LOAD_EWT_K)
    fouled = _run_to_steady_state(
        _rating_plant(initial_fouling_factor_condenser=rf_service),
        CAPACITY_W,
        FULL_LOAD_EWT_K,
    )
    dtcd = fouled["condensing_temperature"] - clean["condensing_temperature"]
    assert dtcd == pytest.approx(rf_service * design_flux_w_m2, rel=0.10)
    assert fouled["compressor_power"] > clean["compressor_power"]
    assert fouled["cop"] < clean["cop"]
    # Cooling is still delivered: the load is held at rating.
    assert fouled["cooling_capacity"] == pytest.approx(CAPACITY_W, rel=1e-3)
    # Monotone in between: half the service fouling, half-ish the rise.
    half = _run_to_steady_state(
        _rating_plant(initial_fouling_factor_condenser=rf_service / 2.0),
        CAPACITY_W,
        FULL_LOAD_EWT_K,
    )
    dtcd_half = half["condensing_temperature"] - clean["condensing_temperature"]
    assert dtcd / 3.0 < dtcd_half < dtcd * 0.9


@pytest.mark.req("REQ-SBX-05")
def test_fouling_grows_asymptotically_and_is_faultable() -> None:
    """REQ-SBX-05: reduced cooling arrives as a growing fouling factor.

    With a fast time constant the condenser fouling factor approaches
    its asymptote (the TEMA service value net of the AHRI allowance)
    and the COP degrades with it; the faultable growth scale freezes
    the growth at zero.
    """
    tau_s = 3600.0
    asymptote = RF_TEMA_TOWER - RF_ALLOWANCE_COND
    plant = _rating_plant(fouling_time_constant_s=tau_s)
    rng = np.random.default_rng(0)
    plant.reset(rng)
    inputs = {
        "cooling_load": 0.75 * CAPACITY_W,
        "condenser_water_inlet_temperature": FULL_LOAD_EWT_K,
    }
    for _ in range(int(5 * tau_s)):
        plant.step(inputs, 1.0)
    state = plant.state()
    assert state["fouling_factor_condenser"] == pytest.approx(
        asymptote * (1.0 - math.exp(-5.0)), rel=0.02
    )
    assert state["fouling_factor_evaporator"] == pytest.approx(0.0, abs=1e-9)
    cop_fouled = state["cop"]

    # The growth-scale input freezes fouling: a second run with the
    # scale at zero keeps the initial (clean) value.
    frozen = _rating_plant(fouling_time_constant_s=tau_s)
    frozen.reset(rng)
    frozen_inputs = dict(inputs, fouling_growth_scale=0.0)
    for _ in range(int(5 * tau_s)):
        frozen.step(frozen_inputs, 1.0)
    assert frozen.state()["fouling_factor_condenser"] == pytest.approx(0.0, abs=1e-12)
    assert frozen.state()["cop"] > cop_fouled


@pytest.mark.req("REQ-SBX-10")
def test_zero_load_and_overload_behaviour() -> None:
    """REQ-SBX-10: degenerate loads stay finite and physical.

    At zero load the compressor draws nothing and the refrigerant
    equilibrates with the water; above rated load the plant delivers
    its rated capacity and the supply temperature rises — the plant
    models no safety trip, and the truth shows the drift.
    """
    state = _run_to_steady_state(_rating_plant(), 0.0, FULL_LOAD_EWT_K)
    assert state["compressor_power"] == pytest.approx(0.0, abs=1e-9)
    assert state["cooling_capacity"] == pytest.approx(0.0, abs=1e-9)
    assert state["cop"] == pytest.approx(0.0, abs=1e-9)
    assert math.isfinite(state["condensing_temperature"])

    plant = _rating_plant()
    rng = np.random.default_rng(0)
    plant.reset(rng)
    inputs = {
        "cooling_load": 1.2 * CAPACITY_W,
        "condenser_water_inlet_temperature": FULL_LOAD_EWT_K,
    }
    for _ in range(300):
        plant.step(inputs, 1.0)
    state = plant.state()
    assert state["cooling_capacity"] == pytest.approx(CAPACITY_W, rel=1e-6)
    assert state["chilled_water_outlet_temperature"] > SUPPLY_K + 1.0


@pytest.mark.req("REQ-SBX-01")
def test_identical_instances_are_bit_identical() -> None:
    """REQ-SBX-01: same constructor and inputs, identical trajectories."""
    trajectory_a, trajectory_b = [], []
    for trajectory, plant in (
        (trajectory_a, _rating_plant()),
        (trajectory_b, _rating_plant()),
    ):
        rng = np.random.default_rng(7)
        plant.reset(rng)
        for step in range(300):
            load = CAPACITY_W if step < 150 else 0.5 * CAPACITY_W
            ewt = FULL_LOAD_EWT_K if step < 150 else EWT_SCHEDULE_C[2] + 273.15
            plant.step(
                {
                    "cooling_load": load,
                    "condenser_water_inlet_temperature": ewt,
                },
                1.0,
            )
            trajectory.append(plant.state())
    assert trajectory_a == trajectory_b


@pytest.mark.req("REQ-SBX-06")
def test_plant_is_registered_and_fits_the_protocol() -> None:
    """REQ-SBX-06: YAML topology can build the chiller by name."""
    assert "chiller" in known_plants()
    plant = create_plant("chiller", rated_capacity_w=CAPACITY_W)
    assert isinstance(plant, ChillerPlant)
    assert isinstance(plant, Plant)
    assert plant.name == "chiller"


@pytest.mark.req("REQ-SBX-06")
def test_plant_runs_through_the_runner() -> None:
    """REQ-SBX-06: the fixed-step runner drives the chiller end to end."""
    config = RunConfig(step_s=1.0, duration_s=120.0, seed=0)

    def inputs(_t: float) -> dict[str, float]:
        return {
            "cooling_load": 0.8 * CAPACITY_W,
            "condenser_water_inlet_temperature": FULL_LOAD_EWT_K,
        }

    runner = FixedStepRunner(_rating_plant(), config, inputs=inputs)
    result = runner.run()
    final = result.states[-1]
    assert final["cooling_capacity"] == pytest.approx(0.8 * CAPACITY_W, rel=0.05)
    # REQ-SBX-02: the runner's truth record carries the refrigerant-side
    # states; the observable record never does.
    assert "condensing_temperature" in final
    assert all("condensing_temperature" not in o for o in result.outputs)


@pytest.mark.req("REQ-SBX-10")
def test_rejects_invalid_parameters() -> None:
    """REQ-SBX-10: bad physics is a constructor error, not silent data."""
    with pytest.raises(ValueError):
        _rating_plant(rated_capacity_w=-1.0)
    with pytest.raises(ValueError):
        _rating_plant(part_load_efficiency_loss=1.0)
    # A COP that would need a second-law efficiency above 1 is impossible.
    with pytest.raises(ValueError):
        _rating_plant(rated_cop=50.0)
    with pytest.raises(ValueError):
        _rating_plant(initial_fouling_factor_condenser=-1e-6)
    with pytest.raises(ValueError):
        _rating_plant(fouling_time_constant_s=0.0)


@pytest.mark.req("REQ-SBX-10")
def test_rejects_invalid_inputs() -> None:
    """REQ-SBX-10: bad operating inputs are step errors."""
    plant = _rating_plant()
    rng = np.random.default_rng(0)
    plant.reset(rng)
    with pytest.raises(ValueError):
        plant.step(
            {
                "cooling_load": -1.0,
                "condenser_water_inlet_temperature": FULL_LOAD_EWT_K,
            },
            1.0,
        )
    with pytest.raises(ValueError):
        plant.step(
            {
                "cooling_load": CAPACITY_W,
                "condenser_water_inlet_temperature": FULL_LOAD_EWT_K,
            },
            -1.0,
        )
