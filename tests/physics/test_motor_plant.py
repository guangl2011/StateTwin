"""Independent checks of the motor plant (I08-1, REQ-SBX-10).

The plant is the electro-thermal model of the ABB MBT112M, a 4 kW,
4-pole, 380 V, 50 Hz TEFC squirrel-cage induction motor (nameplate
values from Kylander's thesis, section 2.1). Its thermal network is
the seven-node "simple thermal model" of that thesis (figure 86,
section 6.4): frame, stator yoke, stator teeth, embedded winding
(coil sides), end windings, rotor and bearings, joined by eleven
thermal resistances and opened to ambient through the frame. Every
resistance follows the thesis's own recipe for this model; every
capacitance is the sum of mass times heat capacitivity over the
node's materials (the thesis's equation (87)), from the printed
geometry (Appendix A) and material data (Appendix B).

Cited public data (all from one retrievable source)
---------------------------------------------------

G. Kylander, "Thermal modelling of small cage induction motors",
PhD thesis, Chalmers University of Technology, Goteborg, 1995,
ISBN 91-7197-061-4
(publications.lib.chalmers.se/records/fulltext/1335/1335.pdf):

- Section 2.1 and Appendix A (tables A.1-A.3): the test motors are
  an ABB MBT112M (4 kW, 9 A, 1435 rpm, 380 V, 50 Hz, star) and an
  ABB MBT180L (15 kW); geometry, winding data and equivalent-circuit
  parameters are printed for both. This plant is the MBT112M.
- Table 1 (p. 34): measured loss decomposition of the 4 kW motor at
  fifteen operating points - total losses, friction and windage,
  stator winding losses, stator yoke and teeth iron losses, rotor
  winding losses, and the residual stray losses - measured at thermal
  equilibrium at the end of heat runs.
- Table 4(a) (p. 95): the steady-state temperatures of the simple
  model for the 4 kW motor at 48.8 Hz, 26.7 Nm - frame 61.6, stator
  yoke 64.3, stator teeth 72.6, coil sides 94.2, end windings 101.4,
  rotor 119.0, bearings 72.2 degC. This is the published worked
  example the plant is checked against (REQ-SBX-10).
- Section 6.4 (p. 92-95): the simple model's node structure (figure
  86) and the recipe for each resistance: Rth1 from measurement
  (equation (79), Rth1 = theta_f / Ptot, with the frame temperature
  matched to the measured average); Rth2 half of equation (66); Rth3
  half the sum of equations (66) and (68); Rth4 from equation (61)
  with l = lFe, the identified equivalent air film da = 0.17 mm and
  lambda_a = 0.03 W/(m*K); Rth5 from equation (52) with l = lav/12;
  Rth6, Rth7, Rth8 the Y-Delta transform (figure 87) of the internal
  air paths built from equations (75), (65) and (48), halved for the
  parallel drive/fan-side paths; Rth9 from equations (44) and (46)
  plus half of the teeth resistance (68); Rth10 the rotor yoke
  (41) plus an equal contact allowance plus half the shaft path (50)
  plus Rth11; Rth11 a quarter of the bearing resistance (78).
- Figure 58 (p. 73): the measured frame heat transfer coefficient of
  the 4 kW motor, fit as alpha = 9.6 + 0.86 * omega^0.8 W/(m^2*K) -
  the printed shape (equation (80)) this plant's Rth1 follows.
- Section 5.7 (p. 83): the adopted bearing resistance R0 = 0.88 K/W
  for the 4 kW motor at rated speed (db = 46 mm), and equation (78)
  with k1 = 0.45 K/W, k2 = 1 1/m, k3 = 1 s/m.
- Section 5.5.3 (p. 78): the 4 kW machine's frame is cast directly on
  the core and the frame/yoke contact resistance is negligible.
- Section 5.1.2 (p. 50-52): the air gap - Becker and Kaye's modified
  Taylor number (42), Nu = 2 below the critical 1740, equation (43)
  above, equation (44) for alpha and equation (46) for the resistance.
- Section 7.1 (p. 98): Cth as the sum of m*c over the node's
  materials; end windings share the coil sides' cross-section.

The checks
----------

1. The plant's loss model, a piecewise-linear interpolation of the
   printed Table 1 decomposition over (frequency, torque), returns
   the printed row exactly at the measured operating point of the
   worked example, and the printed components of a second measured
   row at its torque level.
2. The plant, driven to steady state at the worked example's
   operating point, reproduces Table 4(a): every node temperature
   within 5 K of the published value. 5 K is the thesis's own stated
   accuracy for its thermal models ("in the order of 4 degC",
   section 7.3, plus the simple model's 1-2 degC discretisation
   error, section 6.4) with margin for the ambient (the thesis states
   20-25 degC per test without printing the per-test values; 22.5
   degC is assumed). An independent steady-state solve coded in this
   file - the same published resistances, assembled into a conductance
   matrix and solved directly, with no plant code - must agree with
   the plant, separating a model error from an implementation error.
3. The frame resistance follows the printed speed shape (figure 58 /
   equation (80)) within 15 percent at half speed, and its rated-speed
   value equals the value equation (79) identifies from the published
   frame temperature.
4. The bearing resistance equals a quarter of equation (78), which at
   rated speed reproduces the thesis's adopted 0.88 K/W within 3
   percent.

Stated assumptions (not printed values; marked per AGENTS.md rule 5)
--------------------------------------------------------------------

- Stator slot widths 8 mm (slot bottom) and 6 mm (bore): not printed;
  chosen so the trapezoidal slot of the printed 96 mm^2 area, lined
  with the printed 0.4 mm liner, leaves the printed 71 mm^2 insulated
  slot area as the slot-material body (73.7 mm^2, within 4 percent).
- The slot material's conductivity follows figure 39's in-line curve,
  ratio 3.2 at the machine's 54 percent metal share: lambda_s =
  3.2 * 0.2 = 0.64 W/(m*K) (a figure reading).
- The rotor end-ring fin count (8) and the end-winding diameters
  (125 and 170 mm) of the internal-air areas: not printed.
- The teeth resistance integrates equation (67) over the assumed
  trapezoidal slot profile instead of the closed form (68), whose
  tooth geometry (figure 54's x1..x4, y1..y4) is not printed.
- Air properties: the printed 0 degC values (lambda = 0.0243
  W/(m*K), nu = 130.92e-7 m^2/s), evaluated at the mean air-gap
  temperature with a +0.29 percent/K conductivity slope - dry-air
  tables' value; the thesis's printed coefficient (69.4e-6 1/K) is
  inconsistent with its own instruction to evaluate at working
  temperature and would leave the rotor node about 10 K hot.
- Friction and windage leave the network at the fan: the frame's
  heat balance carries every loss except Pf (the companion Liverpool
  thesis's treatment of the frame-to-ambient identification), and no
  node receives it. Injecting it at the bearings misses the published
  bearing temperature by 5.7 K; excluding it reproduces the worked
  example to 0.1 K.
- Rotor speed equals synchronous speed at the supply frequency (the
  tests' slips are below 2 percent); the bearing resistance's speed
  term stays inside equation (78)'s stated validity window.
- Capacitances: the frame's fins and the bearing steel masses are not
  printed; the frame barrel uses the printed thickness and length,
  and each bearing is taken as 0.37 kg of bearing steel. These shift
  transients only - the steady-state check does not see them.
- The transients themselves have no published check for this model
  (the thesis's transient validation is its 107-node model, section
  7.3); the dynamic behaviour is E1 plausible, the steady state is the
  checked property.

Units are SI throughout (V, A, W, N*m, K, s, Hz, rad/s).
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.motor import (
    MotorPlant,
    frame_heat_transfer_coefficient,
    loss_decomposition,
)

# Citation constants (see module docstring for section, table and page
# references). Kelvin = degC + 273.15.

# Table 1, the worked example's row: 48.8 Hz, 371 V, 26.7 Nm, in W.
ROW_RATED = {
    "p_tot": 768.0,
    "p_friction_windage": 31.0,
    "p_cus": 392.0,
    "p_yoke": 52.0,
    "p_teeth": 43.0,
    "p_cur": 218.0,
    "p_str": 32.0,
}
# Table 1, the 49.8 Hz row (measured at 17.9 Nm; queried at the 17.7 N
# torque level this plant interpolates over).
ROW_PART = {"p_tot": 445.0, "p_cus": 209.0, "p_yoke": 53.0}

# Table 4(a): the simple model's steady state at 48.8 Hz, 26.7 Nm, degC.
WORKED_EXAMPLE_C = {
    "frame_temperature": 61.6,
    "yoke_temperature": 64.3,
    "teeth_temperature": 72.6,
    "coil_sides_temperature": 94.2,
    "end_windings_temperature": 101.4,
    "rotor_temperature": 119.0,
    "bearings_temperature": 72.2,
}
AMBIENT_ASSUMED_C = 22.5  # thesis: 20..25 degC, per-test values not printed

FREQUENCY_HZ = 48.8
TORQUE_NM = 26.7
RATED_SPEED_RAD_S = 2.0 * math.pi * FREQUENCY_HZ / 2.0  # 4-pole synchronous

STEADY_TOLERANCE_K = 5.0


def _run_to_steady_state(plant: MotorPlant) -> dict[str, float]:
    """Drive the plant at the worked example's point for 60 000 s.

    The slowest node time constant is the rotor's, about 360 s (its
    heat leaves mostly through the air gap); 160 constants leave every
    residual far below the tolerance. The fixed point of the explicit
    Euler map is the network's steady state, so the step size does not
    bias the result - only the run time does.
    """
    plant.reset(np.random.default_rng(0))
    inputs = {
        "shaft_torque": TORQUE_NM,
        "supply_frequency": FREQUENCY_HZ,
        "ambient_temperature": AMBIENT_ASSUMED_C + 273.15,
    }
    dt_s = 2.0
    for _ in range(int(60_000.0 / dt_s)):
        plant.step(inputs, dt_s)
    return plant.state()


def _independent_steady_state_c() -> dict[str, float]:
    """Steady state solved directly from the published resistances.

    A compact reimplementation of the thesis's section 6.4 recipe (no
    plant code): each resistance from its cited equation, the seven
    nodes' heat balance assembled as a conductance matrix and solved.
    Takes the plant's marked assumptions as given (they are listed in
    the module docstring); everything else is read from the citation.
    """
    # Printed geometry (Appendix A, tables A.1-A.2), SI:
    r_out, r_bore, l_fe = 0.0936, 0.0575, 0.105
    gap = 0.00035
    r_shaft = 0.019
    q_s = 36
    a_slot, a_cu = 96e-6, 38.4e-6
    l_av, l_ov = 0.260, 0.155
    a_frame = 0.37
    d_b = 0.046
    b1, b2 = 0.008, 0.006  # marked assumption, see docstring
    n_fins, fin_b, fin_h = 8, 0.013, 0.015  # marked assumption
    d1, d2 = 0.125, 0.170  # marked assumption
    lam_imp, lam_core, lam_cu, lam_steel = 0.2, 38.0, 395.0, 51.0

    r_sb = r_bore + 2.0 * a_slot / (b1 + b2)
    r_rotor = r_bore - gap
    r_delta = 0.5 * (r_bore + r_rotor)
    omega = RATED_SPEED_RAD_S
    ur = omega * r_delta

    def teeth_r0() -> float:
        rs = np.linspace(r_bore, r_sb, 2001)
        slot_w = b2 + (b1 - b2) * (rs - r_bore) / (r_sb - r_bore)
        return float(
            np.trapezoid(1.0 / (lam_core * q_s * l_fe * (2.0 * np.pi * rs / q_s - slot_w)), rs)
        )

    r0_teeth = teeth_r0()
    nu = 130.92e-7

    # Rth1: equation (79) with the published frame temperature, on the
    # printed figure-58 / equation-(80) shape, calibrated at rated speed.
    r1_id = (WORKED_EXAMPLE_C["frame_temperature"] - AMBIENT_ASSUMED_C) / (
        ROW_RATED["p_tot"] - ROW_RATED["p_friction_windage"]
    )
    c2 = (1.0 / r1_id / a_frame - 9.6) / omega**0.8
    rth1 = 1.0 / ((9.6 + c2 * omega**0.8) * a_frame)

    # Yoke radial conduction, equation (66).
    eq66 = math.log(r_out / r_sb) / (2.0 * math.pi * lam_core * l_fe)
    rth2 = 0.5 * eq66
    rth3 = 0.5 * (eq66 + r0_teeth)

    # Coil sides to teeth, equations (53)-(61), da = 0.17 mm (identified).
    d_layer = 0.0004 + 0.00017
    lam_s = 3.2 * lam_imp  # figure 39 reading at 54 % metal
    b = (b1 + b2) / 2.0 - 2.0 * d_layer
    h = 2.0 * a_slot / (b1 + b2) - 2.0 * d_layer
    rx0, ry0 = b / (h * lam_s), h / (b * lam_s)
    rix = 0.0004 / (h * lam_imp) + 0.00017 / (h * 0.03)
    riy = 0.0004 / (b * lam_imp) + 0.00017 / (b * 0.03)
    rx, ry = 0.5 * (rix + rx0 / 6.0), 0.5 * (riy + ry0 / 6.0)
    rth4 = rx * ry / (q_s * l_fe * (rx + ry)) * (1.0 - rx0 * ry0 / (720.0 * rx * ry))

    # End windings to coil sides, equation (52) with l = lav/12.
    rth5 = (l_av / 12.0) / (q_s * a_cu * lam_cu)

    # Internal air, eliminated by the Y-Delta transform (figure 87):
    # end shields + frame (eq. 75), end windings (eq. 65), rings (eq. 48).
    a_r1 = 0.04 + 0.034 + math.pi * 2 * r_out * 0.175  # frame length, table A.1
    a_r2 = math.pi * l_ov * (d1 + d2) / 2.0
    a_r3 = 2.0 * fin_b * fin_h * n_fins + math.pi * r_delta**2
    r1_y = 1.0 / ((15.0 + 6.75 * ur**0.65) * a_r1)
    r2_y = 1.0 / ((6.5 + 5.25 * ur**0.6) * a_r2)
    r3_y = 1.0 / (16.5 * ur**0.65 * a_r3)
    rth6 = r1_y + r2_y + r1_y * r2_y / r3_y
    rth7 = r1_y + r3_y + r1_y * r3_y / r2_y
    rth8 = r2_y + r3_y + r2_y * r3_y / r1_y

    # Air gap, equations (42)-(46): laminar below Ta(m) = 1740, with the
    # air properties at the mean air-gap temperature (iterated below).
    ta_m = omega**2 * r_delta * gap**3 / nu**2

    def air_gap_resistance(t_gap_k: float) -> float:
        lam_f = 0.0243 * (1.0 + 0.0029 * (t_gap_k - 273.15))
        nusselt = 2.0 if ta_m < 1740.0 else 0.409 * ta_m**0.241 - 137.0 * ta_m**-0.75
        alpha_gap = nusselt * lam_f / (2.0 * gap)
        return 1.0 / (2.0 * math.pi * r_delta * l_fe * alpha_gap) + 0.5 * r0_teeth

    # Rotor to bearings and bearings to frame, equations (41), (50), (78).
    r_sb_rotor = r_rotor - 2.0 * 68.5e-6 / (2.0 * math.pi * r_rotor / 28)
    eq41 = math.log(r_sb_rotor / r_shaft) / (2.0 * math.pi * lam_core * l_fe)
    eq50_half = (
        0.5 * (0.175 / 2.0) / (math.pi * r_shaft**2 * lam_steel)
    )  # l = rotor centre to the bearings = half the frame length
    rth11 = 0.25 * 0.45 * (0.12 - d_b) * (33.0 - omega * d_b)
    rth10 = 2.0 * eq41 + eq50_half + rth11

    # Node heat balance: C dT/dt = P - sum_j (T_i - T_j)/R_ij, frame to
    # ambient through Rth1. Friction and windage leave at the fan.
    nodes = [
        "frame_temperature",
        "yoke_temperature",
        "teeth_temperature",
        "coil_sides_temperature",
        "end_windings_temperature",
        "rotor_temperature",
        "bearings_temperature",
    ]
    idx = {n: i for i, n in enumerate(nodes)}
    g_mat = np.zeros((7, 7))
    edges = [
        ("frame_temperature", "yoke_temperature", rth2),
        ("yoke_temperature", "teeth_temperature", rth3),
        ("teeth_temperature", "coil_sides_temperature", rth4),
        ("coil_sides_temperature", "end_windings_temperature", rth5),
        ("end_windings_temperature", "frame_temperature", rth6),
        ("frame_temperature", "rotor_temperature", rth7),
        ("end_windings_temperature", "rotor_temperature", rth8),
        ("rotor_temperature", "bearings_temperature", rth10),
        ("bearings_temperature", "frame_temperature", rth11),
    ]
    for a, b_node, r in edges:
        y = 1.0 / r
        i, j = idx[a], idx[b_node]
        g_mat[i, i] += y
        g_mat[j, j] += y
        g_mat[i, j] -= y
        g_mat[j, i] -= y
    g_mat[idx["frame_temperature"], idx["frame_temperature"]] += 1.0 / rth1
    p_vec = np.zeros(7)
    p_vec[idx["coil_sides_temperature"]] = ROW_RATED["p_cus"] * l_fe / l_av
    p_vec[idx["end_windings_temperature"]] = ROW_RATED["p_cus"] * l_ov / l_av
    p_vec[idx["yoke_temperature"]] = ROW_RATED["p_yoke"]
    p_vec[idx["teeth_temperature"]] = ROW_RATED["p_teeth"]
    p_vec[idx["rotor_temperature"]] = ROW_RATED["p_cur"] + ROW_RATED["p_str"]

    # Iterate the air-gap temperature to its own fixed point: the air
    # properties of Rth9 depend on the mean rotor/teeth temperature the
    # solve itself produces.
    t_gap_k = 273.15 + 60.0
    temps = None
    for _ in range(50):
        rth9 = air_gap_resistance(t_gap_k)
        g_full = g_mat.copy()
        y = 1.0 / rth9
        i, j = idx["teeth_temperature"], idx["rotor_temperature"]
        g_full[i, i] += y
        g_full[j, j] += y
        g_full[i, j] -= y
        g_full[j, i] -= y
        temps = np.linalg.solve(g_full, p_vec) + AMBIENT_ASSUMED_C + 273.15
        updated = 0.5 * (temps[idx["rotor_temperature"]] + temps[idx["teeth_temperature"]])
        if abs(updated - t_gap_k) < 1e-10:
            break
        t_gap_k = updated
    return {n: float(t) - 273.15 for n, t in zip(nodes, temps, strict=True)}


@pytest.mark.req("REQ-SBX-10")
def test_loss_decomposition_reproduces_printed_table_rows() -> None:
    """The loss model returns Table 1's printed decomposition at the
    measured operating points: exactly at the worked example's row
    (a knot of the interpolation) and within the torque-levelling
    rounding at the second row."""
    losses = loss_decomposition(TORQUE_NM, FREQUENCY_HZ)
    assert losses["p_tot"] == pytest.approx(ROW_RATED["p_tot"], abs=0.5)
    for key, value in ROW_RATED.items():
        assert losses[key] == pytest.approx(value, abs=0.5), key

    partial = loss_decomposition(17.7, 49.8)
    for key, value in ROW_PART.items():
        assert partial[key] == pytest.approx(value, rel=0.02), key


@pytest.mark.req("REQ-SBX-10")
def test_loss_components_sum_to_the_printed_total() -> None:
    """The decomposition is conservative: the six components add up to
    the printed total losses at the worked example's point."""
    losses = loss_decomposition(TORQUE_NM, FREQUENCY_HZ)
    components = (
        losses["p_friction_windage"]
        + losses["p_cus"]
        + losses["p_yoke"]
        + losses["p_teeth"]
        + losses["p_cur"]
        + losses["p_str"]
    )
    assert components == pytest.approx(losses["p_tot"], abs=1e-6)


@pytest.mark.req("REQ-SBX-10")
def test_steady_state_matches_the_published_worked_example() -> None:
    """At 48.8 Hz and 26.7 Nm the plant converges to Table 4(a)."""
    state = _run_to_steady_state(MotorPlant())
    for node, target_c in WORKED_EXAMPLE_C.items():
        assert state[node] - 273.15 == pytest.approx(target_c, abs=STEADY_TOLERANCE_K), node


@pytest.mark.req("REQ-SBX-10")
def test_independent_solve_agrees_with_the_plant() -> None:
    """The steady state solved directly from the published resistances
    (no plant code) matches the plant's converged state - so a miss
    against the published table would be a model difference, not an
    integration bug."""
    solved = _independent_steady_state_c()
    state = _run_to_steady_state(MotorPlant())
    for node, target_c in solved.items():
        assert state[node] - 273.15 == pytest.approx(target_c, abs=1.0), node
        assert target_c == pytest.approx(WORKED_EXAMPLE_C[node], abs=STEADY_TOLERANCE_K), node


@pytest.mark.req("REQ-SBX-10")
def test_frame_resistance_follows_the_printed_speed_shape() -> None:
    """The frame's heat transfer coefficient follows the printed
    figure-58 fit alpha = 9.6 + 0.86 * omega^0.8 (within 15 percent,
    the calibration's spread) at half speed, and its rated-speed
    resistance equals the value equation (79) identifies from the
    published frame temperature."""
    half_speed = 0.5 * RATED_SPEED_RAD_S
    printed = 9.6 + 0.86 * half_speed**0.8
    model = frame_heat_transfer_coefficient(half_speed)
    assert model == pytest.approx(printed, rel=0.15)

    rth1_id = (WORKED_EXAMPLE_C["frame_temperature"] - AMBIENT_ASSUMED_C) / (
        ROW_RATED["p_tot"] - ROW_RATED["p_friction_windage"]
    )
    plant = MotorPlant()
    plant.reset(np.random.default_rng(0))
    plant.step(
        {
            "shaft_torque": TORQUE_NM,
            "supply_frequency": FREQUENCY_HZ,
            "ambient_temperature": AMBIENT_ASSUMED_C + 273.15,
        },
        0.1,
    )
    assert 1.0 / (
        frame_heat_transfer_coefficient(RATED_SPEED_RAD_S) * 0.37  # printed frame area, table A.1
    ) == pytest.approx(rth1_id, rel=1e-6)


@pytest.mark.req("REQ-SBX-10")
def test_bearing_resistance_matches_the_printed_adopted_value() -> None:
    """A quarter of equation (78) at rated speed reproduces the
    thesis's adopted full bearing resistance of 0.88 K/W."""
    from statetwin.sandbox.plants.motor import bearing_resistance

    full_path = 4.0 * bearing_resistance(RATED_SPEED_RAD_S)
    assert full_path == pytest.approx(0.88, rel=0.03)


def test_motor_is_registered() -> None:
    """The plant joins the registry so YAML topology can build it."""
    assert "motor" in known_plants()
    plant = create_plant("motor")
    assert isinstance(plant, MotorPlant)
    state = plant.reset(np.random.default_rng(0))
    assert state == plant.state()


def test_plant_rejects_inputs_outside_the_measured_envelope() -> None:
    """Torques beyond the tested 26.7 Nm, frequencies outside the
    measured 10.6..89.2 Hz band, and the unmeasured high-speed /
    high-torque corner are errors, not silent extrapolations."""
    plant = MotorPlant()
    plant.reset(np.random.default_rng(0))
    base = {"supply_frequency": 50.0, "ambient_temperature": 293.15}
    with pytest.raises(ValueError, match="torque"):
        plant.step({**base, "shaft_torque": 30.0}, 0.1)
    with pytest.raises(ValueError, match="frequency"):
        plant.step({**base, "shaft_torque": 10.0, "supply_frequency": 95.0}, 0.1)
    with pytest.raises(ValueError, match="frequency"):
        plant.step({**base, "shaft_torque": 10.0, "supply_frequency": 5.0}, 0.1)
    with pytest.raises(ValueError, match="envelope"):
        plant.step({**base, "shaft_torque": 20.0, "supply_frequency": 80.0}, 0.1)
    with pytest.raises(ValueError, match="dt"):
        plant.step({**base, "shaft_torque": 10.0}, 10.0)


def test_plant_is_deterministic_and_responds_in_the_right_direction() -> None:
    """Same inputs, same state; more load heats the winding; a fouled
    frame path (rth1_scale) heats every node; a colder ambient cools
    them."""
    inputs = {
        "shaft_torque": 20.0,
        "supply_frequency": 50.0,
        "ambient_temperature": 293.15,
    }
    first, second = MotorPlant(), MotorPlant()
    first.reset(np.random.default_rng(0))
    second.reset(np.random.default_rng(0))
    for _ in range(600):
        first.step(inputs, 0.5)
        second.step(inputs, 0.5)
    assert first.state() == second.state()

    hot_winding = first.state()["coil_sides_temperature"]
    unloaded = MotorPlant()
    unloaded.reset(np.random.default_rng(0))
    for _ in range(600):
        unloaded.step({**inputs, "shaft_torque": 5.0}, 0.5)
    assert hot_winding > unloaded.state()["coil_sides_temperature"]

    fouled = MotorPlant(rth1_scale=1.5)
    fouled.reset(np.random.default_rng(0))
    for _ in range(600):
        fouled.step(inputs, 0.5)
    assert fouled.state()["frame_temperature"] > first.state()["frame_temperature"]
    assert fouled.state()["coil_sides_temperature"] > first.state()["coil_sides_temperature"]

    cold = MotorPlant()
    cold.reset(np.random.default_rng(0))
    for _ in range(600):
        cold.step({**inputs, "ambient_temperature": 273.15}, 0.5)
    for node in WORKED_EXAMPLE_C:
        assert cold.state()[node] < first.state()[node]


def test_truth_carries_the_variation_parameters() -> None:
    """The drawn parameters reach the truth file through state()
    (REQ-SBX-03): a varied plant reports its scales, and an identical
    plant reports 1.0."""
    varied = MotorPlant(rth_scale=1.1, rth1_scale=1.2)
    state = varied.reset(np.random.default_rng(0))
    assert state["rth_scale"] == 1.1
    assert state["rth1_scale"] == 1.2
