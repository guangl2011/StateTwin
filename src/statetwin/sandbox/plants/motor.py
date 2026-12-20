"""The motor plant: an ABB MBT112M TEFC squirrel-cage induction motor,
simulated (I08-1).

Device (proposed; see the pull request and the I08-2 pack's model card)
-----------------------------------------------------------------------

The ABB MBT112M: a 4 kW, 4-pole, 380 V, 50 Hz, star-connected TEFC
squirrel-cage induction motor (nameplate 4 kW, 9 A, 1435 rpm). It is
one of the two machines a published thermal study instrumented and
measured in detail, which makes its hidden thermal state checkable
against printed numbers - the property REQ-SBX-10 asks a plant to
prove before an estimator is scored against it.

Model shape (SANDBOX.md section 4: "Motor - multi-node thermal
network"; the estimator's two-node model is written separately for the
pack, AGENTS.md rule 4 - no model code is shared, only nameplate
data):

- seven thermal nodes with capacitance - frame, stator yoke, stator
  teeth, embedded winding (coil sides), end windings, rotor and
  bearings - joined by eleven thermal resistances and opened to
  ambient through the frame: the "simple thermal model" of the cited
  thesis (its figure 86), integrated explicitly per step
  (C_i dT_i/dt = P_i - sum_j (T_i - T_j) / R_ij);
- losses, interpolated at the present operating point from the
  measured decomposition of the thesis's Table 1 and injected at the
  node where each component is generated (the stator copper split
  between coil sides and end windings by conductor length, the
  friction and windage leaving with the fan);
- the resistances are speed- and temperature-dependent: the frame
  coefficient follows the measured speed law, the air gap follows the
  Becker-Kaye Taylor-number correlation evaluated at the mean air-gap
  temperature - the electro-thermal loop.

Cited public data (REQ-SBX-10)
------------------------------

G. Kylander, "Thermal modelling of small cage induction motors", PhD
thesis, Chalmers University of Technology, Goteborg, 1995,
ISBN 91-7197-061-4
(publications.lib.chalmers.se/records/fulltext/1335/1335.pdf).
Every number below is printed in that thesis; the sections, tables and
pages are quoted at each constant. The thesis's own accuracy statement
for these models is "in the order of 4 degC" (section 7.3).

- Section 2.1 and Appendix A (tables A.1-A.2), the MBT112M's printed
  geometry and winding data: stator outer diameter 187.2 mm, stator
  inner diameter 115 mm, core length 105 mm, air gap 0.35 mm, rotor
  inner diameter 38 mm, 36 stator slots, 28 rotor slots, stator slot
  area 96 mm^2, insulated slot area 71 mm^2, copper area per slot
  38.4 mm^2, slot liner about 0.4 mm, average length of half a turn
  260 mm, overhangs 155 mm, average frame thickness against the core
  3.9 mm (6 mm at the ends), frame length 175 mm, bearing average
  diameter 46 mm, frame area including fins and end shields 0.37 m^2,
  drive/fan end-shield interior areas 0.04 / 0.034 m^2, rotor fin
  height and length 15 / 13 mm, end-ring height and length 17 / 9.5 mm;
- Table 1 (p. 34): the measured loss decomposition of this motor at
  fifteen operating points (10.6..89.2 Hz, 0..26.7 Nm): total losses,
  friction and windage, stator winding, yoke iron, teeth iron, rotor
  winding and residual stray losses, measured at thermal equilibrium
  at the end of heat runs. The stray column is the printed residual
  Ptot - Pf - PCus - Py - Pt - PCur and is negative at one row
  (10.6 Hz, 17.7 Nm: -6 W); the printed value is kept, and the
  interpolation conserves the printed sum at every point;
- Table 4(a) (p. 95): the simple model's steady state at 48.8 Hz,
  26.7 Nm - frame 61.6, yoke 64.3, teeth 72.6, coil sides 94.2, end
  windings 101.4, rotor 119.0, bearings 72.2 degC. The physical check
  against these printed values lives in
  `tests/physics/test_motor_plant.py`, together with an independent
  steady-state solve of the same published network;
- Section 6.4 (p. 92-95) + figure 86: the node structure and the
  resistance recipe this module implements - Rth2 half of equation
  (66) (the 4 kW frame is cast on the core; its contact resistance is
  negligible, section 5.5.3); Rth3 half the sum of equations (66) and
  (68); Rth4 from equation (61) with l = lFe, the identified
  equivalent air film da = 0.17 mm and lambda_a = 0.03 W/(m*K)
  (section 5.3.1); Rth5 from equation (52) with l = lav/12; Rth6,
  Rth7, Rth8 the Y-Delta transform of the internal-air node (figure
  87) built from equations (75), (65) and (48); Rth9 from equations
  (44) and (46) plus half the teeth resistance; Rth10 the rotor yoke
  (41) plus an equal contact allowance plus half the shaft path (50)
  plus Rth11; Rth11 a quarter of equation (78);
- Figure 58 (p. 73): the measured frame heat transfer coefficient of
  this motor, fit alpha = 9.6 + 0.86 * omega^0.8 W/(m^2*K) - the
  printed speed shape Rth1 follows;
- Section 5.7 (p. 83): the adopted bearing resistance R0 = 0.88 K/W
  at rated speed, and equation (78) with k1 = 0.45 K/W, k2 = 1 1/m,
  k3 = 1 s/m (valid 46..77.5 mm and omega*db <= 14.5 m/s);
- Section 5.1.2 (p. 50-52): the air gap - modified Taylor number
  (42) with Fg = 1, critical value 1740, Nu = 2 below it and equation
  (43) above, alpha from equation (44), resistance from equation (46);
- Appendix B (table B.1), material data: copper 385 J/(kg*K), 8900
  kg/m^3, 395 W/(m*K); aluminium cage 900, 2705, 234; Al-Si frame
  960, 2650, 150; steel shaft 460, 7800, 51; impregnation polyester
  1700, 1350, 0.2; SURA DK-70 core 460, 7800, 38; air lambda
  0.0243 W/(m*K) and nu = 130.92e-7 m^2/s at 0 degC;
- Section 7.1 (p. 98): thermal capacities as the sum of m*c over the
  node's materials; end windings share the coil sides' cross-section.

Stated assumptions (not printed in the thesis - marked per AGENTS.md
rule 5; each is listed in the test file's docstring with its check)
--------------------------------------------------------------------

- stator slot widths 8 mm (slot bottom) and 6 mm (bore), chosen so
  the printed liner thickness maps the printed 96 mm^2 slot onto the
  printed 71 mm^2 insulated area within 4 percent;
- slot material conductivity lambda_s = 3.2 * 0.2 W/(m*K), the
  in-line curve of figure 39 at the machine's 54 percent metal share;
- the rotor end-ring fin count (8) and the end-winding diameters
  (125 / 170 mm) in the internal-air areas of equations (48), (65),
  (75);
- the teeth resistance integrates equation (67) numerically over the
  assumed slot profile instead of the closed form (68), whose tooth
  geometry is not printed;
- air conductivity is evaluated at the mean air-gap temperature with
  a +0.29 percent/K slope (dry-air tables). The thesis's printed
  coefficient (69.4e-6 1/K, table B.1) is inconsistent with its own
  instruction to evaluate at working temperature and would leave the
  rotor node about 10 K above the published worked example;
- friction and windage leave the network at the fan: no node receives
  Pf, and the frame's balance carries the remaining losses - the
  frame-to-ambient identification of the companion Liverpool thesis
  (D. Roberts, 1986, section 2.2.2) excludes the external fan's
  windage the same way. Injecting Pf at the bearings misses the
  published bearing temperature by 5.7 K;
- rotor speed equals synchronous speed at the supply frequency (the
  heat runs' slips are below 2 percent);
- the frame's fins and the bearing steel masses are not printed: the
  frame capacitance uses the printed barrel, and each bearing is
  taken as 0.37 kg (a 46 mm-bore deep-groove ball bearing). These
  shift transients only; the checked steady state does not see them;
- the transients have no published check for this model (the thesis's
  transient validation is its 107-node model, section 7.3). The
  checked property is the steady state (REQ-SBX-10); the dynamic
  behaviour is evidence level E1.

Inputs (per step, SI units): `shaft_torque` (N*m, 0..26.7, the
measured envelope of Table 1), `supply_frequency` (Hz, 10.6..89.2,
the measured band; the operating corner above 69.9 Hz and 17.7 N*m
was never measured and is rejected), `ambient_temperature` (K,
default 293.15).

Faultable parameters (REQ-SBX-05): `rth_scale` scales all eleven
resistances (winding and internal ageing), `rth1_scale` scales the
frame-to-ambient path alone (a fouled frame or slowed fan). Both are
read every step, so `FaultSchedule` patches take effect immediately,
and both are constructor arguments so `PlantVariation` can draw them
(REQ-SBX-03); the drawn values reach the truth file through `state()`.

Units are SI throughout (V, A, W, N*m, K, s, Hz, rad/s).
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register

# --- printed geometry and winding data (Appendix A, tables A.1-A.2) ---
_R_OUT_M = 0.1872 / 2  # stator outer radius
_R_BORE_M = 0.115 / 2  # stator inner radius
_L_FE_M = 0.105  # stator core length
_AIR_GAP_M = 0.00035  # the mechanical gap; the 0.45 mm value is magnetic
_R_SHAFT_M = 0.038 / 2  # the rotor bore rides the shaft
_Q_STATOR_SLOTS = 36
_Q_ROTOR_SLOTS = 28
_A_SLOT_M2 = 96e-6  # the lamination slot
_A_INSULATED_M2 = 71e-6  # the slot-material body inside the liner
_A_CU_M2 = 38.4e-6  # copper in one slot
_SLOT_LINER_M = 0.0004  # "about 0.4 mm"
_L_AV_M = 0.260  # half a turn: one core traverse plus one overhang
_L_OV_M = 0.155
_FRAME_THICKNESS_CORE_M = 0.0039
_FRAME_LENGTH_M = 0.175
_A_FRAME_M2 = 0.37  # including fins and end shields
_A_DE_INT_M2 = 0.04  # drive end shield, interior
_A_FE_INT_M2 = 0.034  # fan end shield, interior
_ROTOR_FIN_LENGTH_M = 0.013
_ROTOR_FIN_HEIGHT_M = 0.015
_RING_HEIGHT_M = 0.017
_RING_LENGTH_M = 0.0095
_BEARING_DIAMETER_M = 0.046
_ROTOR_SLOT_AREA_M2 = 68.5e-6
_R_DELTA_M = _R_BORE_M - _AIR_GAP_M / 2.0  # mean air-gap radius

# --- printed material data (Appendix B, table B.1) ---
_CU_SPECIFIC_J_PER_KG_K = 385.0
_CU_DENSITY_KG_PER_M3 = 8900.0
_CU_CONDUCTIVITY_W_PER_M_K = 395.0

_AL_SPECIFIC_J_PER_KG_K = 900.0
_AL_DENSITY_KG_PER_M3 = 2705.0
_ALSI_SPECIFIC_J_PER_KG_K = 960.0
_ALSI_DENSITY_KG_PER_M3 = 2650.0
_STEEL_SPECIFIC_J_PER_KG_K = 460.0
_STEEL_DENSITY_KG_PER_M3 = 7800.0
_STEEL_CONDUCTIVITY_W_PER_M_K = 51.0
_IMP_SPECIFIC_J_PER_KG_K = 1700.0
_IMP_DENSITY_KG_PER_M3 = 1350.0
_IMP_CONDUCTIVITY_W_PER_M_K = 0.2
_CORE_SPECIFIC_J_PER_KG_K = 460.0
_CORE_DENSITY_KG_PER_M3 = 7800.0
_CORE_CONDUCTIVITY_W_PER_M_K = 38.0
_AIR_CONDUCTIVITY_0C_W_PER_M_K = 0.0243
_AIR_VISCOSITY_0C_M2_PER_S = 130.92e-7

# --- section 6.4's recipe constants, as printed ---
_EQ61_AIR_FILM_M = 0.00017  # da, identified, section 5.3.1
_EQ61_AIR_CONDUCTIVITY_W_PER_M_K = 0.03  # lambda_a
_EQ39_SLOT_CONDUCTIVITY_RATIO = 3.2  # figure 39 at 54 % metal, in-line
_EQ78_K1_K_PER_W = 0.45
_EQ78_K2_PER_M = 1.0
_EQ78_K3_S_PER_M = 1.0
_FIG58_C1_W_PER_M2K = 9.6  # the printed frame-speed fit for this motor
_FIG58_C2_W_S08_PER_M2K = 0.86

# --- stated assumptions (see module docstring) ---
_SLOT_WIDTH_BOTTOM_M = 0.008
_SLOT_WIDTH_BORE_M = 0.006
_ROTOR_FIN_COUNT = 8
_END_WINDING_INNER_D_M = 0.125
_END_WINDING_OUTER_D_M = 0.170
_AIR_CONDUCTIVITY_SLOPE_PER_K = 0.0029
_AIR_VISCOSITY_SLOPE_PER_K = 0.005  # weak; only shifts the laminar/turbulent edge
_BEARING_MASS_KG = 0.37  # one 46 mm-bore deep-groove bearing

# --- the measured operating envelope (Table 1's rows) ---
_TORQUE_MIN_NM = 0.0
_TORQUE_MAX_NM = 26.7
_FREQUENCY_MIN_HZ = 10.6
_FREQUENCY_MAX_HZ = 89.2
# Above 69.9 Hz only the 17.7 N*m level was measured; the loaded
# high-speed corner (89.2 Hz at 26.7 N*m) has no published data.
_TORQUE_LEVEL2_MAX_FREQUENCY_HZ = 69.9
_POLE_PAIRS = 2  # a 4-pole machine
# Explicit Euler stays far inside the network's fastest mode (about
# 10 s, the teeth node) below this step.
_MAX_STEP_S = 5.0

# The loss interpolation grid: Table 1's rows grouped into torque
# levels (the rows' measured 17.6..17.9 and 26.6..26.7 N*m are levelled
# at their nominal 17.7 and 26.7). Column order: p_tot, friction and
# windage, stator copper, yoke iron, teeth iron, rotor copper, stray.
_COMPONENTS = (
    "p_tot",
    "p_friction_windage",
    "p_cus",
    "p_yoke",
    "p_teeth",
    "p_cur",
    "p_str",
)
_TORQUE_LEVELS_NM = (0.0, 17.7, 26.7)
_LEVEL_FREQUENCIES_HZ = (
    (11.1, 30.3, 50.4, 69.5, 88.4),
    (10.6, 29.6, 49.8, 69.2, 89.2),
    (29.5, 48.8, 69.9),
)
# Table 1 (p. 34), rows in each level's frequency order.
_LEVEL_LOSSES_W = (
    (
        (113.0, 4.0, 90.0, 7.0, 3.0, 0.0, 9.0),
        (169.0, 14.0, 91.0, 31.0, 16.0, 0.0, 17.0),
        (138.0, 31.0, 32.0, 31.0, 16.0, 0.0, 28.0),
        (338.0, 48.0, 85.0, 84.0, 44.0, 0.0, 77.0),
        (367.0, 92.0, 55.0, 92.0, 49.0, 0.0, 79.0),
    ),
    (
        (318.0, 4.0, 208.0, 9.0, 5.0, 98.0, -6.0),
        (351.0, 14.0, 204.0, 28.0, 16.0, 80.0, 9.0),
        (445.0, 31.0, 209.0, 53.0, 39.0, 84.0, 29.0),
        (528.0, 48.0, 207.0, 83.0, 63.0, 81.0, 46.0),
        (641.0, 92.0, 207.0, 94.0, 97.0, 106.0, 45.0),
    ),
    (
        (722.0, 14.0, 413.0, 25.0, 20.0, 243.0, 7.0),
        (768.0, 31.0, 392.0, 52.0, 43.0, 218.0, 32.0),
        (861.0, 48.0, 387.0, 84.0, 80.0, 213.0, 49.0),
    ),
)


def _slot_bottom_radius_m() -> float:
    """Radius at the slot bottom, from the printed slot area and the
    assumed slot widths (a trapezoid: area = (b1 + b2) / 2 * depth)."""
    depth = 2.0 * _A_SLOT_M2 / (_SLOT_WIDTH_BOTTOM_M + _SLOT_WIDTH_BORE_M)
    return _R_BORE_M + depth


def _teeth_resistance_k_per_w() -> float:
    """The stator teeth's radial resistance, equation (67) integrated
    over the assumed slot profile (the closed form (68) needs tooth
    geometry that is not printed)."""
    r_bottom = _slot_bottom_radius_m()
    radii = np.linspace(_R_BORE_M, r_bottom, 2001)
    slot_w = _SLOT_WIDTH_BORE_M + (_SLOT_WIDTH_BOTTOM_M - _SLOT_WIDTH_BORE_M) * (
        radii - _R_BORE_M
    ) / (r_bottom - _R_BORE_M)
    tooth_w = 2.0 * math.pi * radii / _Q_STATOR_SLOTS - slot_w
    integrand = 1.0 / (_CORE_CONDUCTIVITY_W_PER_M_K * _Q_STATOR_SLOTS * _L_FE_M * tooth_w)
    return float(np.trapezoid(integrand, radii))


def _rotor_slot_bottom_radius_m() -> float:
    """Radius at the rotor slot bottom, from the printed rotor slot
    area and the assumption that a bar's width is half its pitch."""
    pitch = 2.0 * math.pi * (_R_BORE_M - _AIR_GAP_M) / _Q_ROTOR_SLOTS
    depth = _ROTOR_SLOT_AREA_M2 / (pitch / 2.0)
    return _R_BORE_M - _AIR_GAP_M - depth


_R0_TEETH_K_PER_W = _teeth_resistance_k_per_w()

# Thermal capacities (J/K): the sum of m*c over the node's materials
# (the thesis's equation (87), from the printed geometry and material
# data). Static - they do not depend on the operating point.
_CAPACITANCE_FRAME_J_PER_K = (
    math.pi
    * (_R_OUT_M + _FRAME_THICKNESS_CORE_M)
    * 2.0
    * _FRAME_THICKNESS_CORE_M
    * _FRAME_LENGTH_M
    * _ALSI_DENSITY_KG_PER_M3
    * _ALSI_SPECIFIC_J_PER_KG_K
)
_CAPACITANCE_YOKE_J_PER_K = (
    math.pi
    * (_R_OUT_M**2 - _slot_bottom_radius_m() ** 2)
    * _L_FE_M
    * _CORE_DENSITY_KG_PER_M3
    * _CORE_SPECIFIC_J_PER_KG_K
)
_A_TEETH_M2 = math.pi * (_slot_bottom_radius_m() ** 2 - _R_BORE_M**2) - _Q_STATOR_SLOTS * _A_SLOT_M2
_CAPACITANCE_TEETH_J_PER_K = (
    _A_TEETH_M2 * _L_FE_M * _CORE_DENSITY_KG_PER_M3 * _CORE_SPECIFIC_J_PER_KG_K
)
_V_CU_SLOTS_M3 = _Q_STATOR_SLOTS * _A_CU_M2 * _L_FE_M
_V_IMP_SLOTS_M3 = _Q_STATOR_SLOTS * (_A_INSULATED_M2 - _A_CU_M2) * _L_FE_M
_OVERHANG_LENGTH_RATIO = _L_OV_M / _L_FE_M
_CAPACITANCE_COIL_J_PER_K = (
    _V_CU_SLOTS_M3 * _CU_DENSITY_KG_PER_M3 * _CU_SPECIFIC_J_PER_KG_K
    + _V_IMP_SLOTS_M3 * _IMP_DENSITY_KG_PER_M3 * _IMP_SPECIFIC_J_PER_KG_K
)
# The end windings share the coil sides' cross-section (section 7.1),
# so their volumes scale with the conductor length in the overhangs.
_CAPACITANCE_END_J_PER_K = (
    _V_CU_SLOTS_M3 * _OVERHANG_LENGTH_RATIO * _CU_DENSITY_KG_PER_M3 * _CU_SPECIFIC_J_PER_KG_K
    + _V_IMP_SLOTS_M3 * _OVERHANG_LENGTH_RATIO * _IMP_DENSITY_KG_PER_M3 * _IMP_SPECIFIC_J_PER_KG_K
)
_V_RINGS_M3 = (
    2.0
    * (2.0 * math.pi * (_R_BORE_M - _AIR_GAP_M - _RING_HEIGHT_M / 2))
    * (_RING_HEIGHT_M * _RING_LENGTH_M)
)
_CAPACITANCE_ROTOR_J_PER_K = (
    _Q_ROTOR_SLOTS * _ROTOR_SLOT_AREA_M2 * _L_FE_M * _AL_DENSITY_KG_PER_M3 * _AL_SPECIFIC_J_PER_KG_K
    + _V_RINGS_M3 * _AL_DENSITY_KG_PER_M3 * _AL_SPECIFIC_J_PER_KG_K
    + math.pi
    * (_rotor_slot_bottom_radius_m() ** 2 - _R_SHAFT_M**2)
    * _L_FE_M
    * _CORE_DENSITY_KG_PER_M3
    * _CORE_SPECIFIC_J_PER_KG_K
)
_CAPACITANCE_BEARINGS_J_PER_K = 2.0 * _BEARING_MASS_KG * _STEEL_SPECIFIC_J_PER_KG_K

# The node list fixes the state order everywhere below.
_NODES = (
    "frame_temperature",
    "yoke_temperature",
    "teeth_temperature",
    "coil_sides_temperature",
    "end_windings_temperature",
    "rotor_temperature",
    "bearings_temperature",
)
_EDGES = (  # (node a, node b, resistance name), per figure 86
    ("frame_temperature", "yoke_temperature", "rth2"),
    ("yoke_temperature", "teeth_temperature", "rth3"),
    ("teeth_temperature", "coil_sides_temperature", "rth4"),
    ("coil_sides_temperature", "end_windings_temperature", "rth5"),
    ("end_windings_temperature", "frame_temperature", "rth6"),
    ("frame_temperature", "rotor_temperature", "rth7"),
    ("end_windings_temperature", "rotor_temperature", "rth8"),
    ("teeth_temperature", "rotor_temperature", "rth9"),
    ("rotor_temperature", "bearings_temperature", "rth10"),
    ("bearings_temperature", "frame_temperature", "rth11"),
)


# The worked example's measured supply frequency (Table 1, p. 34):
_FREQUENCY_EXAMPLE_HZ = 48.8


def frame_heat_transfer_coefficient(omega_rad_s: float) -> float:
    """The frame-to-ambient coefficient (W/(m^2*K)) at rotor speed omega.

    The printed figure-58 fit's shape, equation (80) with its c1 =
    9.6 W/(m^2*K) (natural convection and radiation), calibrated so the
    rated-speed value reproduces the resistance equation (79)
    identifies from the published frame temperature (61.6 degC over the
    assumed 22.5 degC ambient at the worked example's losses). The
    calibration lands within 15 percent of the printed fit at every
    speed - see the test file.
    """
    # Equation (79): Rth1 = theta_f / P_frame, with the frame carrying
    # every loss except the fan's windage (see module docstring).
    frame_losses_w = 768.0 - 31.0  # the worked example's Ptot - Pf
    frame_rise_k = 61.6 - 22.5
    rth1_identified = frame_rise_k / frame_losses_w
    c2_calibrated = (1.0 / rth1_identified / _A_FRAME_M2 - _FIG58_C1_W_PER_M2K) / (
        2.0 * math.pi * _FREQUENCY_EXAMPLE_HZ / _POLE_PAIRS
    ) ** 0.8
    return _FIG58_C1_W_PER_M2K + c2_calibrated * omega_rad_s**0.8


def bearing_resistance(omega_rad_s: float) -> float:
    """The bearings-to-frame resistance (K/W), a quarter of equation
    (78) - one node models both bearings (section 6.4)."""
    ball_speed_m_s = omega_rad_s * _BEARING_DIAMETER_M
    if ball_speed_m_s > 14.5:
        # Equation (78)'s stated validity window; unreachable inside
        # the measured frequency envelope (max 12.9 m/s).
        raise ValueError(
            f"bearing resistance is published for omega*db <= 14.5 m/s, "
            f"got {ball_speed_m_s:.2f} m/s"
        )
    return (
        0.25
        * _EQ78_K1_K_PER_W
        * (0.12 - _EQ78_K2_PER_M * _BEARING_DIAMETER_M)
        * (33.0 - _EQ78_K3_S_PER_M * ball_speed_m_s)
    )


def _losses_at_level(level: int, frequency_hz: float) -> tuple[float, ...]:
    """Interpolate one torque level's components across its measured
    frequencies (each level holds its end values at the envelope edges)."""
    knots = _LEVEL_FREQUENCIES_HZ[level]
    rows = _LEVEL_LOSSES_W[level]
    return tuple(
        float(np.interp(frequency_hz, knots, [row[i] for row in rows]))
        for i in range(len(_COMPONENTS))
    )


def loss_decomposition(shaft_torque_nm: float, frequency_hz: float) -> dict[str, float]:
    """The measured loss decomposition (W) at an operating point.

    A piecewise-linear interpolation of the thesis's Table 1: the
    printed decomposition at each of the fifteen measured rows
    (10.6..89.2 Hz, 0..26.7 N*m), linear between them in frequency and
    torque level. At a measured row the printed values come back
    exactly; between rows the components still sum to the interpolated
    total, because the stray column is the printed residual. Requests
    outside the measured envelope are errors, not extrapolations.
    """
    if not (math.isfinite(shaft_torque_nm) and _TORQUE_MIN_NM <= shaft_torque_nm <= _TORQUE_MAX_NM):
        raise ValueError(
            f"shaft torque must be within the measured envelope "
            f"({_TORQUE_MIN_NM}..{_TORQUE_MAX_NM} N*m), got {shaft_torque_nm}"
        )
    if not (math.isfinite(frequency_hz) and _FREQUENCY_MIN_HZ <= frequency_hz <= _FREQUENCY_MAX_HZ):
        raise ValueError(
            f"supply frequency must be within the measured band "
            f"({_FREQUENCY_MIN_HZ}..{_FREQUENCY_MAX_HZ} Hz), got {frequency_hz}"
        )
    if frequency_hz > _TORQUE_LEVEL2_MAX_FREQUENCY_HZ and shaft_torque_nm > _TORQUE_LEVELS_NM[1]:
        raise ValueError(
            f"operating point ({frequency_hz} Hz, {shaft_torque_nm} N*m) lies "
            "outside the measured envelope: above 69.9 Hz only 17.7 N*m "
            "was measured"
        )

    at_level = [_losses_at_level(i, frequency_hz) for i in range(len(_TORQUE_LEVELS_NM))]
    upper = min(
        int(np.searchsorted(_TORQUE_LEVELS_NM, shaft_torque_nm, side="right")),
        len(_TORQUE_LEVELS_NM) - 1,
    )
    lower = max(upper - 1, 0)
    if _TORQUE_LEVELS_NM[upper] == _TORQUE_LEVELS_NM[lower]:
        values = at_level[upper]
    else:
        share = (shaft_torque_nm - _TORQUE_LEVELS_NM[lower]) / (
            _TORQUE_LEVELS_NM[upper] - _TORQUE_LEVELS_NM[lower]
        )
        values = tuple(
            low + (high - low) * share
            for low, high in zip(at_level[lower], at_level[upper], strict=True)
        )
    return dict(zip(_COMPONENTS, values, strict=True))


def _network_resistances_k_per_w(
    omega_rad_s: float, air_gap_temperature_k: float
) -> dict[str, float]:
    """The eleven resistances of figure 86, per the section 6.4 recipe.

    `omega_rad_s` is the rotor (synchronous) speed; the air-dependent
    paths evaluate air properties at the mean air-gap temperature.
    """
    ur = omega_rad_s * _R_DELTA_M

    # Rth1: frame to ambient, on the measured speed shape.
    rth1 = 1.0 / (frame_heat_transfer_coefficient(omega_rad_s) * _A_FRAME_M2)

    # Rth2: half the yoke's radial conduction, equation (66); the frame
    # is cast on the core, so the contact resistance is neglected
    # (section 5.5.3).
    eq66 = math.log(_R_OUT_M / _slot_bottom_radius_m()) / (
        2.0 * math.pi * _CORE_CONDUCTIVITY_W_PER_M_K * _L_FE_M
    )
    rth2 = 0.5 * eq66

    # Rth3: half the sum of equation (66) and the teeth resistance (67).
    rth3 = 0.5 * (eq66 + _R0_TEETH_K_PER_W)

    # Rth4: coil sides to teeth, equations (53)-(61) with the
    # identified equivalent air film (da = 0.17 mm, lambda_a = 0.03).
    d_layer = _SLOT_LINER_M + _EQ61_AIR_FILM_M
    lam_s = _EQ39_SLOT_CONDUCTIVITY_RATIO * _IMP_CONDUCTIVITY_W_PER_M_K
    b_width = (_SLOT_WIDTH_BOTTOM_M + _SLOT_WIDTH_BORE_M) / 2.0 - 2.0 * d_layer
    h_height = 2.0 * _A_SLOT_M2 / (_SLOT_WIDTH_BOTTOM_M + _SLOT_WIDTH_BORE_M) - 2.0 * d_layer
    rx0 = b_width / (h_height * lam_s)
    ry0 = h_height / (b_width * lam_s)
    rix = _SLOT_LINER_M / (h_height * _IMP_CONDUCTIVITY_W_PER_M_K) + _EQ61_AIR_FILM_M / (
        h_height * _EQ61_AIR_CONDUCTIVITY_W_PER_M_K
    )
    riy = _SLOT_LINER_M / (b_width * _IMP_CONDUCTIVITY_W_PER_M_K) + _EQ61_AIR_FILM_M / (
        b_width * _EQ61_AIR_CONDUCTIVITY_W_PER_M_K
    )
    rx = 0.5 * (rix + rx0 / 6.0)
    ry = 0.5 * (riy + ry0 / 6.0)
    rth4 = rx * ry / (_Q_STATOR_SLOTS * _L_FE_M * (rx + ry)) * (1.0 - rx0 * ry0 / (720.0 * rx * ry))

    # Rth5: coil sides to end windings, equation (52) with l = lav/12.
    rth5 = (_L_AV_M / 12.0) / (_Q_STATOR_SLOTS * _A_CU_M2 * _CU_CONDUCTIVITY_W_PER_M_K)

    # Rth6, Rth7, Rth8: the internal-air node of figure 87 eliminated
    # by the Y-Delta transform, from equations (75), (65) and (48).
    a_r1 = _A_DE_INT_M2 + _A_FE_INT_M2 + math.pi * 2 * _R_OUT_M * _FRAME_LENGTH_M
    a_r2 = math.pi * _L_OV_M * (_END_WINDING_INNER_D_M + _END_WINDING_OUTER_D_M) / 2.0
    # Equation (49): the fin areas plus the end-disc surface they sit on.
    a_r3 = (
        2.0 * _ROTOR_FIN_LENGTH_M * _ROTOR_FIN_HEIGHT_M * _ROTOR_FIN_COUNT + math.pi * _R_DELTA_M**2
    )
    r1_y = 1.0 / ((15.0 + 6.75 * ur**0.65) * a_r1)
    r2_y = 1.0 / ((6.5 + 5.25 * ur**0.6) * a_r2)
    r3_y = 1.0 / (16.5 * ur**0.65 * a_r3)
    rth6 = r1_y + r2_y + r1_y * r2_y / r3_y
    rth7 = r1_y + r3_y + r1_y * r3_y / r2_y
    rth8 = r2_y + r3_y + r2_y * r3_y / r1_y

    # Rth9: the air gap, equations (42)-(46), evaluated at the mean
    # air-gap temperature.
    nu = _AIR_VISCOSITY_0C_M2_PER_S * (
        1.0 + _AIR_VISCOSITY_SLOPE_PER_K * (air_gap_temperature_k - 273.15)
    )
    lam_f = _AIR_CONDUCTIVITY_0C_W_PER_M_K * (
        1.0 + _AIR_CONDUCTIVITY_SLOPE_PER_K * (air_gap_temperature_k - 273.15)
    )
    ta_m = omega_rad_s**2 * _R_DELTA_M * _AIR_GAP_M**3 / nu**2
    if ta_m < 1740.0:
        nusselt = 2.0
    else:
        nusselt = 0.409 * ta_m**0.241 - 137.0 * ta_m**-0.75
    alpha_gap = nusselt * lam_f / (2.0 * _AIR_GAP_M)
    rth9 = 1.0 / (2.0 * math.pi * _R_DELTA_M * _L_FE_M * alpha_gap) + 0.5 * _R0_TEETH_K_PER_W

    # Rth10: rotor yoke (41) + equal contact allowance + half the shaft
    # path (50) + Rth11; Rth11: a quarter of equation (78).
    eq41 = math.log(_rotor_slot_bottom_radius_m() / _R_SHAFT_M) / (
        2.0 * math.pi * _CORE_CONDUCTIVITY_W_PER_M_K * _L_FE_M
    )
    eq50_half = (
        0.5 * (_FRAME_LENGTH_M / 2.0) / (math.pi * _R_SHAFT_M**2 * _STEEL_CONDUCTIVITY_W_PER_M_K)
    )
    rth11 = bearing_resistance(omega_rad_s)
    rth10 = 2.0 * eq41 + eq50_half + rth11

    return {
        "rth1": rth1,
        "rth2": rth2,
        "rth3": rth3,
        "rth4": rth4,
        "rth5": rth5,
        "rth6": rth6,
        "rth7": rth7,
        "rth8": rth8,
        "rth9": rth9,
        "rth10": rth10,
        "rth11": rth11,
    }


@register
class MotorPlant:
    """An ABB MBT112M 4 kW TEFC induction motor, electro-thermal, as a Plant."""

    name: ClassVar[str] = "motor"

    def __init__(
        self,
        *,
        rth_scale: float = 1.0,
        rth1_scale: float = 1.0,
        initial_temperature_k: float = 293.15,
    ) -> None:
        if not (math.isfinite(rth_scale) and rth_scale > 0.0):
            raise ValueError(f"rth_scale must be a positive number, got {rth_scale}")
        if not (math.isfinite(rth1_scale) and rth1_scale > 0.0):
            raise ValueError(f"rth1_scale must be a positive number, got {rth1_scale}")
        if not math.isfinite(initial_temperature_k):
            raise ValueError("initial_temperature_k must be finite")
        self._rth_scale = float(rth_scale)
        self._rth1_scale = float(rth1_scale)
        self._initial_temperature_k = float(initial_temperature_k)
        self._temperatures = {node: self._initial_temperature_k for node in _NODES}
        self._last: dict[str, float] = {}

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        """Start cold (at the initial temperature); the plant draws nothing.

        The generator is accepted so that I02-7's random parameter
        variation can draw the constructor arguments (rth_scale,
        rth1_scale) and rebuild the plant, without an interface change
        here.
        """
        del rng
        self._temperatures = {node: self._initial_temperature_k for node in _NODES}
        self._last = {}
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        """Advance one fixed step: losses at the operating point, then heat."""
        if not (math.isfinite(dt) and 0.0 < dt <= _MAX_STEP_S):
            raise ValueError(
                f"dt must be positive and no more than {_MAX_STEP_S} s "
                f"(the explicit scheme's validity bound), got {dt}"
            )
        torque_nm = float(inputs.get("shaft_torque", 0.0))
        frequency_hz = float(inputs.get("supply_frequency", 50.0))
        ambient_k = float(inputs.get("ambient_temperature", 293.15))
        if not math.isfinite(ambient_k):
            raise ValueError("ambient temperature must be finite")

        # The losses (which validate the operating envelope themselves).
        losses = loss_decomposition(torque_nm, frequency_hz)

        # The heat balance: every loss enters at the node where it is
        # generated, except the friction and windage, which leave with
        # the fan (see module docstring).
        p_w = {
            "frame_temperature": 0.0,
            "yoke_temperature": losses["p_yoke"],
            "teeth_temperature": losses["p_teeth"],
            "coil_sides_temperature": losses["p_cus"] * _L_FE_M / _L_AV_M,
            "end_windings_temperature": losses["p_cus"] * _L_OV_M / _L_AV_M,
            "rotor_temperature": losses["p_cur"] + losses["p_str"],
            "bearings_temperature": 0.0,
        }

        # The resistances at this step's speed and air-gap temperature,
        # scaled by the (faultable) parameters.
        omega = 2.0 * math.pi * frequency_hz / _POLE_PAIRS
        air_gap_k = 0.5 * (
            self._temperatures["rotor_temperature"] + self._temperatures["teeth_temperature"]
        )
        rth = _network_resistances_k_per_w(omega, air_gap_k)
        conductance = {
            key: 1.0 / (value * self._rth_scale * (self._rth1_scale if key == "rth1" else 1.0))
            for key, value in rth.items()
        }

        # Explicit Euler, C dT/dt = P - sum_j (T_i - T_j)/R_ij; the
        # frame additionally sheds to ambient through Rth1.
        for node, power in p_w.items():
            net_flow = power
            for a, b_node, key in _EDGES:
                other = None
                if a == node:
                    other = b_node
                elif b_node == node:
                    other = a
                if other is not None:
                    net_flow -= (
                        self._temperatures[node] - self._temperatures[other]
                    ) * conductance[key]
            if node == "frame_temperature":
                net_flow -= (self._temperatures[node] - ambient_k) * conductance["rth1"]
            self._temperatures[node] += dt * net_flow / _node_capacitance(node)

        self._last = {
            "shaft_torque": torque_nm,
            "supply_frequency": frequency_hz,
            "total_loss": losses["p_tot"],
            "friction_windage_loss": losses["p_friction_windage"],
            "stator_copper_loss": losses["p_cus"],
            "yoke_iron_loss": losses["p_yoke"],
            "tooth_iron_loss": losses["p_teeth"],
            "rotor_loss": losses["p_cur"] + losses["p_str"],
        }

    def state(self) -> dict[str, float]:
        """Full internal state as truth: node temperatures, losses, parameters."""
        return {
            **self._temperatures,
            **self._last,
            "rth_scale": self._rth_scale,
            "rth1_scale": self._rth1_scale,
        }

    def outputs(self) -> dict[str, float]:
        """What a sensor could observe: the frame's and bearing's
        thermocouples and the winding's average temperature (the
        resistance method). The other node temperatures are truth,
        never here."""
        winding_average = (
            _L_FE_M * self._temperatures["coil_sides_temperature"]
            + _L_OV_M * self._temperatures["end_windings_temperature"]
        ) / _L_AV_M
        return {
            "frame_temperature": self._temperatures["frame_temperature"],
            "bearing_temperature": self._temperatures["bearings_temperature"],
            "winding_temperature": winding_average,
        }


def _node_capacitance(node: str) -> float:
    """The node's thermal capacitance (J/K), from the module constants."""
    return {
        "frame_temperature": _CAPACITANCE_FRAME_J_PER_K,
        "yoke_temperature": _CAPACITANCE_YOKE_J_PER_K,
        "teeth_temperature": _CAPACITANCE_TEETH_J_PER_K,
        "coil_sides_temperature": _CAPACITANCE_COIL_J_PER_K,
        "end_windings_temperature": _CAPACITANCE_END_J_PER_K,
        "rotor_temperature": _CAPACITANCE_ROTOR_J_PER_K,
        "bearings_temperature": _CAPACITANCE_BEARINGS_J_PER_K,
    }[node]
