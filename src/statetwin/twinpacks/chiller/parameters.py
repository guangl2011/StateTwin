"""Sourced parameter table for the chiller estimator pack (I08-4, REQ-PCK-02).

Every parameter the estimator uses is declared here with its value, unit,
uncertainty and source. The table repeats the power-module pack's small
`SourcedParameter` class instead of importing it: device packs stay
independent implementations, sharing nothing but the TwinPack interface
(AGENTS.md rule 4). A blank or omitted source fails validation at pack
load time.

Reference device — the merged I08-3 simulator's machine
-------------------------------------------------------

Carrier AquaForce 30XW-V160, a variable-speed water-cooled screw chiller
on HFC-134a (full-load COP@AHRI 5.67 kW/kW, IPLV@AHRI 9.61 kW/kW;
Carrier 30XW-V catalog, preliminary performance data, read 2026-12-20,
cited by section in the plant's module docstring and its test suite —
cited, not redistributed). The two implementations share these nameplate
numbers and the values derived from them through the stated design
approaches; no model code is shared (AGENTS.md rule 4).

The D-08 pinning decision (acceptance/metrics.yaml packs.chiller)
---------------------------------------------------------------

The efficiency curve is calibrated ONCE from the published rating data —
`eta_full` from the full-load point, `part_load_efficiency_loss` fitted to
the published IPLV through the AHRI 551/591 part-load weights — and then
PINNED: the pack never refits eta/sigma per scenario, because a free
curve hides fouling (D-08: with the curve left free, a fit can drive the
fouling estimate to zero and make "changed conditions" swallow "lower
performance" — exactly what REQ-CHL-02 forbids). The tracker
(`model.CondenserFoulingTracker`) owns the only free health state.

Units are the registry's compositions of K, W, J, s and 1 (REQ-CON-03).
The condenser fouling state is therefore carried AREA-NORMALISED
(K/W — the fouling factor in m2*K/W divided by the stated design area):
the relative-error gate is unchanged, because both the plant and this
pack derive the same area from the same stated design heat flux.
"""

from __future__ import annotations

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

# Carrier 30XW-V catalog, preliminary performance data, model 30XW-V160
# (the plant's citation record, tests/physics/test_chiller_plant.py).
RATED_CAPACITY_W = 566_600.0
RATED_COP = 5.67
RATED_IPLV = 9.61
CHW_SETPOINT_K = 279.85  # 6.7 degC leaving chilled water, the rating note
CW_IN_RATING_K = 302.55  # 29.4 degC entering condenser water at 100 % load
RATING_RISE_K = 5.6  # the AHRI rating rise both circuits are rated against
EVAPORATOR_APPROACH_K = 3.0  # stated assumption (plant docstring)
CONDENSER_APPROACH_K = 4.0  # stated assumption (plant docstring)

# AHRI 551/591-2026 (SI) equation 22 part-load weights for IPLV.SI, and
# each weight's condenser entering water temperature (Table 6 schedule).
_IPLV_WEIGHTS: tuple[tuple[float, float], ...] = (
    (1.0, 0.01),
    (0.75, 0.42),
    (0.5, 0.45),
    (0.25, 0.12),
)
_CW_IN_AT_LOAD: dict[float, float] = {1.0: 302.55, 0.75: 297.15, 0.5: 291.45, 0.25: 291.45}

# The AHRI 551/591 design heat fluxes the stated areas derive from
# (stated assumptions — the plant docstring labels them; the fouling
# state's area normalisation uses the condenser's).
_CONDENSER_DESIGN_HEAT_FLUX_W_PER_M2 = 15_000.0

_CATALOG = (
    "Carrier 30XW-V catalog, preliminary performance data (read 2026-12-20), "
    "model 30XW-V160 — cited, not redistributed; the same citation the I08-3 "
    "simulator carries"
)
_PIN = "Calibrated once at the rating point; PINNED — never refit per scenario (D-08)"


class SourcedParameter(Parameter):
    """A pack parameter whose uncertainty and source are mandatory and checked.

    The base `Parameter` already refuses an empty `source`; this subclass
    additionally refuses a whitespace-only citation and requires the
    uncertainty to be stated explicitly (silence is not a stated
    uncertainty; REQ-PCK-02).
    """

    uncertainty: float = Field(ge=0.0)

    # Default blank so an omitted source reaches the provenance validator
    # and fails with the REQ-PCK-02 message instead of "field required".
    source: str = ""

    @field_validator("source")
    @classmethod
    def _cited(cls, source: str) -> SourcedParameter:
        if not source.strip():
            raise ValueError("source must be a citation or provenance note (REQ-PCK-02)")
        return source


def _entry(value: float, unit: str, uncertainty: float, citation: str) -> SourcedParameter:
    return SourcedParameter(value=value, unit=unit, uncertainty=uncertainty, source=citation)


def water_specific_heat(t_k: float) -> float:
    """Water specific heat, J/(kg*K), AHRI equation 38 (T in K).

    Lives here (not model.py) because the one-time calibration in this
    module needs it and model.py already imports this module.
    """
    t_c = t_k - 273.15
    return (
        _CP_COEFFS[0]
        + _CP_COEFFS[1] * t_c
        + _CP_COEFFS[2] * t_c**2
        + _CP_COEFFS[3] * t_c**3
        + _CP_COEFFS[4] * t_c**4
        + _CP_COEFFS[5] * t_c**5
    ) * 1000.0


# AHRI 551/591-2026 (SI) equation 38: water specific heat against
# temperature in degC, kJ/(kg*K), a curve fit from NIST REFPROP v10.0,
# valid 0-100 degC — this pack's own evaluation of the cited standard.
_CP_COEFFS = (4.2160, -3.1103e-3, 9.4433e-5, -1.3901e-6, 1.0770e-8, -3.2220e-11)


def steady_state_cop(
    load_fraction: float, condenser_inlet_k: float, p: dict[str, Parameter]
) -> float:
    """The pack's steady-state COP at one AHRI rating point (K).

    The pack's own quasi-steady cycle model at the rating schedule's
    constant rated flows: the water temperature rises scale with load
    and rejection (the mass flow is the rated value), the evaporating
    temperature follows the clean-evaporator conductance balance, and
    the condensing temperature follows the condenser balance — approach
    PLUS the half water rise from inlet to the mean — with the machine's
    rejection load. Used by the one-time sigma calibration; the runtime
    estimator uses the measured water temperatures instead of this
    schedule model.
    """
    q_ev = load_fraction * p["rated_capacity_w"].value
    ua_ev = p["ua_evaporator"].value
    ua_cd = p["ua_condenser"].value
    rise = p["rating_rise_k"].value
    setpoint = p["chilled_water_setpoint_k"].value
    # Rated mass flows (the AHRI schedule holds flows at full-load
    # values): the capacity rate divided by cp at the rating mean.
    mdot_chw = p["chilled_water_capacity_rate"].value / water_specific_heat(setpoint + rise / 2.0)
    mdot_cw = p["condenser_water_capacity_rate"].value / water_specific_heat(
        p["condenser_water_inlet_rating_k"].value + rise / 2.0
    )
    # Chilled water: leaving temperature held at the setpoint; the rise
    # and the cp at the mean water temperature settle together.
    t_chw_mean = setpoint + (rise / 2.0) * load_fraction
    for _ in range(8):
        t_chw_mean = setpoint + q_ev / (2.0 * mdot_chw * water_specific_heat(t_chw_mean))
    t_ev = t_chw_mean - q_ev / ua_ev
    eta = part_load_second_law_efficiency(load_fraction, p)
    # Condenser: fixed point — the rejection load depends on the COP,
    # which depends on the condensing temperature the balance gives.
    t_cd = condenser_inlet_k + rise
    for _ in range(200):
        cop = eta * t_ev / (t_cd - t_ev)
        q_cd = q_ev * (1.0 + 1.0 / cop)
        t_cw_mean = condenser_inlet_k
        for _ in range(8):
            rise_cw = q_cd / (mdot_cw * water_specific_heat(t_cw_mean))
            t_cw_mean = condenser_inlet_k + rise_cw / 2.0
        t_cd_new = t_cw_mean + q_cd / ua_cd
        if abs(t_cd_new - t_cd) < 1e-12:
            return cop
        t_cd = t_cd_new
    return eta * t_ev / (t_cd - t_ev)


def part_load_second_law_efficiency(load_fraction: float, p: dict[str, Parameter]) -> float:
    """The PINNED part-load efficiency curve: linear in load fraction."""
    eta_full = p["eta_full"].value
    sigma = p["part_load_efficiency_loss"].value
    return eta_full * (1.0 - sigma * (1.0 - load_fraction))


def calibrate_part_load_efficiency_loss() -> float:
    """The one fitted number (D-08): fit sigma to the published IPLV.

    Bisection on the pack's own rating-point model so the AHRI 551/591
    part-load weighting (equation 22) reproduces the catalog's IPLV. The
    fit is deterministic and runs once, here at import of the table —
    the declared value is pinned afterwards.
    """
    table = _derived_core()
    lo, hi = 0.0, 0.5
    for _ in range(80):
        mid = (lo + hi) / 2.0
        table["part_load_efficiency_loss"] = _entry(mid, "1", 0.0, "calibration")
        iplv = sum(
            weight * steady_state_cop(load_fraction, _CW_IN_AT_LOAD[load_fraction], table)
            for load_fraction, weight in _IPLV_WEIGHTS
        )
        if iplv > RATED_IPLV:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _derived_core() -> dict[str, Parameter]:
    """The cited nameplate numbers and the values derived from them."""
    rated_rejection_w = RATED_CAPACITY_W * (1.0 + 1.0 / RATED_COP)
    t_ev_rated = CHW_SETPOINT_K + RATING_RISE_K / 2.0 - EVAPORATOR_APPROACH_K
    t_cd_rated = CW_IN_RATING_K + RATING_RISE_K / 2.0 + CONDENSER_APPROACH_K
    eta_full = RATED_COP * (t_cd_rated - t_ev_rated) / t_ev_rated
    return {
        "rated_capacity_w": _entry(RATED_CAPACITY_W, "W", 0.0, f"{_CATALOG}. Taken as exact"),
        "rated_cop": _entry(RATED_COP, "1", 0.0, f"{_CATALOG}: full-load COP@AHRI. Taken as exact"),
        "rated_iplv": _entry(RATED_IPLV, "1", 0.0, f"{_CATALOG}: IPLV@AHRI. Taken as exact"),
        "chilled_water_setpoint_k": _entry(
            CHW_SETPOINT_K,
            "K",
            0.0,
            f"{_CATALOG} rating note: 6.7 degC leaving chilled water, converted. Taken as exact",
        ),
        "condenser_water_inlet_rating_k": _entry(
            CW_IN_RATING_K,
            "K",
            0.0,
            f"{_CATALOG} rating note: 29.4 degC entering condenser water at 100 % load, "
            "converted. Taken as exact",
        ),
        "rating_rise_k": _entry(
            RATING_RISE_K,
            "K",
            0.0,
            "the AHRI 551/591 rating rise both circuits are rated against — the same "
            "value the I08-3 simulator cites. Taken as exact",
        ),
        "evaporator_approach_k": _entry(
            EVAPORATOR_APPROACH_K,
            "K",
            0.1,
            "stated assumption — no public source prints this machine's approach "
            "temperatures (the plant docstring labels the same assumption)",
        ),
        "condenser_approach_k": _entry(
            CONDENSER_APPROACH_K,
            "K",
            0.1,
            "stated assumption — no public source prints this machine's approach "
            "temperatures (the plant docstring labels the same assumption)",
        ),
        "ua_evaporator": _entry(
            RATED_CAPACITY_W / EVAPORATOR_APPROACH_K,
            "W/K",
            RATED_CAPACITY_W / EVAPORATOR_APPROACH_K / 30.0,
            "derived from the published full-load point through the stated 3.0 K "
            "evaporator approach — calibration, not an independent quantity",
        ),
        "ua_condenser": _entry(
            rated_rejection_w / CONDENSER_APPROACH_K,
            "W/K",
            rated_rejection_w / CONDENSER_APPROACH_K / 30.0,
            "derived from the published full-load point through the stated 4.0 K "
            "condenser approach — calibration, not an independent quantity",
        ),
        "eta_full": _entry(
            eta_full,
            "1",
            0.01,
            "derived from the published full-load COP at the stated approaches "
            "(the Carnot relation); " + _PIN.lower(),
        ),
        "chilled_water_capacity_rate": _entry(
            RATED_CAPACITY_W / RATING_RISE_K,
            "W/K",
            RATED_CAPACITY_W / RATING_RISE_K / 50.0,
            "derived from the rating point: rated capacity / AHRI rating rise "
            "(the rated flow the catalog schedule holds constant)",
        ),
        "condenser_water_capacity_rate": _entry(
            rated_rejection_w / RATING_RISE_K,
            "W/K",
            rated_rejection_w / RATING_RISE_K / 50.0,
            "derived from the rating point: rated rejection load / AHRI rating rise",
        ),
    }


# Parameter-vector order for `parameter_vector()` — the docstring of
# `model.py` states it next to the equations.
PARAMETER_ORDER: tuple[str, ...] = (
    "rated_capacity_w",
    "rated_cop",
    "rated_iplv",
    "chilled_water_setpoint_k",
    "condenser_water_inlet_rating_k",
    "rating_rise_k",
    "evaporator_approach_k",
    "condenser_approach_k",
    "ua_evaporator",
    "ua_condenser",
    "eta_full",
    "part_load_efficiency_loss",
    "chilled_water_capacity_rate",
    "condenser_water_capacity_rate",
    "sensor_flow_relative_std",
    "sensor_probe_std_k",
    "sensor_power_relative_std",
    "min_tracker_load_fraction",
    "fouling_drift_std",
    "fouling_prior_std",
)

# The fitted number, computed once by the deterministic calibration above.
_SIGMA = calibrate_part_load_efficiency_loss()

PARAMETER_TABLE: dict[str, SourcedParameter] = {
    **_derived_core(),
    "part_load_efficiency_loss": _entry(
        _SIGMA,
        "1",
        0.005,
        "the machine has no public part-load efficiency curve — fitted once at "
        "calibration to the published IPLV (9.61 kW/kW) through the AHRI 551/591 "
        "part-load weights, equation 22, using this pack's own rating-point model; " + _PIN,
    ),
    "sensor_flow_relative_std": _entry(
        0.01,
        "1",
        0.0,
        "stated assumption — nominal flow-meter class (one standard deviation, "
        "relative); the D-08 degraded scale inflates this to 0.02",
    ),
    "sensor_probe_std_k": _entry(
        0.25,
        "K",
        0.0,
        "stated assumption — nominal water-probe class (one standard deviation); "
        "the D-08 degraded scale inflates this to 0.5 K",
    ),
    "sensor_power_relative_std": _entry(
        0.005,
        "1",
        0.0,
        "stated assumption — nominal power-meter class (one standard deviation, relative)",
    ),
    "min_tracker_load_fraction": _entry(
        0.1,
        "1",
        0.0,
        "stated assumption — below 10 % of rated load the COP inversion is "
        "noise dominated; the tracker holds instead of updating (engineering "
        "choice, not a cited limit)",
    ),
    "fouling_drift_std": _entry(
        1e-10,
        "K/W/s",
        0.0,
        "stated assumption — the tracker's process-noise scale (one standard "
        "deviation per root second): sized to follow fouling drift an order of "
        "magnitude faster than the natural TEMA-service rate while averaging "
        "probe noise; a tracker tuning, not a plant parameter",
    ),
    "fouling_prior_std": _entry(
        3.0e-6,
        "K/W",
        0.0,
        "stated assumption — the clean-machine prior's spread: covers the TEMA "
        "fouled-service resistance net of the AHRI allowance, area-normalised "
        "by the stated 15 kW/m2 condenser design heat flux",
    ),
}


def load_sourced_parameters() -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, order-stable.

    A table entry without a source raises at validation — pack
    construction calls this, so the failure is at load time.
    """
    return {
        name: _entry(e.value, e.unit, e.uncertainty, e.source)
        for name, e in PARAMETER_TABLE.items()
    }


# The stated condenser design area (m2) the fouling state's area
# normalisation uses — kept out of the table because m2 is not an allowed
# unit composition (REQ-CON-03); the state is carried in K/W instead.
CONDENSER_AREA_M2 = (
    RATED_CAPACITY_W * (1.0 + 1.0 / RATED_COP) / _CONDENSER_DESIGN_HEAT_FLUX_W_PER_M2
)
