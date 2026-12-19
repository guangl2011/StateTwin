"""Independent checks of the power-module plant (I07-3, REQ-SBX-10).

The plant is the electro-thermal model of one IGBT switch of the
Infineon FF450R12ME4 EconoDUAL(TM)3 half-bridge module, 1200 V / 450 A
(datasheet, Revision 1.10, 2025-07-02, www.infineon.com). Every number
the check needs is printed in that datasheet; the check reads them back
from the citation below, never from the plant's own code paths.

Cited datasheet data
--------------------

- Part "IGBT, Inverter" (section 2 "IGBT, Inverter", Table 4
  "Characteristic values", columns Typ.), all at IC = 450 A,
  VGE = 15 V, at Tvj = 25 / 125 / 150 degC:

  - collector-emitter saturation voltage VCE,sat =
    1.75 / 2.00 / 2.05 V;
  - turn-on energy per pulse Eon = 15 / 26 / 28.5 mJ and turn-off
    energy per pulse Eoff = 38 / 55.5 / 61.5 mJ, at VCC = 600 V,
    Lsigma = 35 nH, RG(on) = 1.3 Ohm, dv/dt = 3100 V/us (the Eon row);
  - thermal resistance junction to case, per IGBT:
    RthJC = 0.066 K/W; case to heat sink (lambda_grease = 1 W/(m·K)):
    RthCH = 0.0300 K/W;

- Section 3 "Maximum rated values" (Table 3): VCES = 1200 V,
  ICDC = 450 A (TC = 100 degC), ICRM = 900 A, Tvj op = -40..150 degC;

- Section 5 "Characteristics diagrams", page 8, figure "Transient
  thermal impedance, IGBT, Inverter, Zth = f(t)" (log-log plot,
  0.001-10 s), inset table printed on the figure:
  i = 1..4, r_i = 0.00396 / 0.02178 / 0.02112 / 0.01914 K/W,
  tau_i = 0.01 / 0.02 / 0.05 / 0.1 s. The four resistances sum to
  0.06600 K/W, the printed RthJC. The drawn curve is this printed
  fit: about 0.002 K/W at 0.001 s and flat at the plateau from
  about 1 s on.

The checks
----------

1. The plant's four-branch thermal network, driven at constant loss
   power, reproduces the figure's curve: the step response equals the
   closed-form sum of the printed (r_i, tau_i) at times across the
   plotted range, ends at the printed RthJC, and sits on the curve the
   figure draws at its readable ends (about 0.002 K/W at 1 ms, flat at
   the RthJC plateau from 1 s on).
2. The plant's loss functions return the printed Table 4 values at the
   printed operating points (three junction temperatures, rated
   current, datasheet test voltage).
3. The electro-thermal plant reaches the junction temperature that the
   printed values alone predict: a conduction-only equilibrium solved
   in this file by bisection on the printed VCE,sat points and
   RthJC/RthCH, with no plant code involved.

Stated assumptions of the plant (no public source prints them for this
module; marked in the plant docstring as required by AGENTS.md rule 5)

- VCE,sat and the switching energies scale linearly with collector
  current between zero and the printed 450 A point, and the switching
  energies linearly with DC-link voltage between zero and the printed
  600 V point (the datasheet draws E = f(IC) and E = f(RG) curves; its
  printed *numbers* anchor only the rated point);
- the case node is quasi-static (the case-to-heatsink resistance acts
  on the total loss; the printed data carries no case capacitance);
- the heatsink temperature is a boundary condition given to the plant.

Units are SI throughout (V, A, W, K, s, Hz).
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.power_module import (
    FosterNetwork,
    PowerModulePlant,
    switching_energies_j,
    vce_sat_v,
)

# Datasheet citation constants (see module docstring for the full
# part / section / figure reference). Kelvin = degC + 273.15.
R_FOSTER_K_PER_W = (0.00396, 0.02178, 0.02112, 0.01914)
TAU_FOSTER_S = (0.01, 0.02, 0.05, 0.1)
RTH_JC_K_PER_W = 0.0660
RTH_CH_K_PER_W = 0.0300
RATED_CURRENT_A = 450.0
PEAK_CURRENT_A = 900.0
DC_TEST_VOLTAGE_V = 600.0
DC_MAX_V = 1200.0

T_PRINTED_K = (25.0 + 273.15, 125.0 + 273.15, 150.0 + 273.15)
VCE_SAT_PRINTED_V = (1.75, 2.00, 2.05)
EON_PRINTED_J = (15.0e-3, 26.0e-3, 28.5e-3)
EOFF_PRINTED_J = (38.0e-3, 55.5e-3, 61.5e-3)


def _datasheet_zth(t_s: float) -> float:
    """The printed Foster fit of the datasheet's Zth figure, closed form."""
    return sum(
        r * (1.0 - np.exp(-t_s / tau))
        for r, tau in zip(R_FOSTER_K_PER_W, TAU_FOSTER_S, strict=True)
    )


@pytest.mark.req("REQ-SBX-10")
def test_thermal_network_matches_datasheet_zth_curve() -> None:
    """The network's step response is the datasheet figure's curve."""
    net = FosterNetwork(R_FOSTER_K_PER_W, TAU_FOSTER_S)
    net.reset()
    dt_s = 1e-4
    # Constant 1 W: the branch rises then ARE the thermal impedance in
    # K/W. dt <= tau_min / 100 keeps every branch resolved. Steps are
    # counted as round(t / dt) so every sample lands on an exact step
    # boundary regardless of float rounding of dt.
    sample_times_s = (0.001, 0.01, 0.05, 0.1, 0.5, 1.0, 10.0)
    samples: dict[float, float] = {}
    steps_done = 0
    for t_s in sample_times_s:
        for _ in range(round(t_s / dt_s) - steps_done):
            net.step(1.0, dt_s)
        steps_done = round(t_s / dt_s)
        samples[t_s] = net.rise_k()

    for t_s in sample_times_s:
        simulated = samples[t_s]
        printed = _datasheet_zth(t_s)
        assert simulated == pytest.approx(printed, rel=1e-9), f"t={t_s} s"

    # The curve ends at the printed RthJC (Table 4) ...
    assert net.rise_k() == pytest.approx(RTH_JC_K_PER_W, rel=1e-9)
    # ... and its readable ends sit on the drawn curve: about 0.002 K/W
    # at 1 ms, and flat at the plateau (within a log-axis reading of
    # the end value) from 1 s on, as the figure draws it.
    assert samples[0.001] == pytest.approx(0.002, rel=0.10)
    assert samples[1.0] == pytest.approx(RTH_JC_K_PER_W, rel=0.10)


@pytest.mark.req("REQ-SBX-10")
def test_thermal_network_ends_at_printed_rthjc_after_settling() -> None:
    """The steady-state rise per watt is the printed RthJC."""
    net = FosterNetwork(R_FOSTER_K_PER_W, TAU_FOSTER_S)
    net.reset()
    dt_s = 1e-4
    for _ in range(round(10.0 / dt_s)):
        net.step(1.0, dt_s)
    assert net.rise_k() == pytest.approx(RTH_JC_K_PER_W, rel=1e-9)


@pytest.mark.req("REQ-SBX-10")
def test_loss_functions_return_printed_datasheet_points() -> None:
    """VCE,sat and Eon/Eoff at the printed operating points (Table 4)."""
    for t_k, vce in zip(T_PRINTED_K, VCE_SAT_PRINTED_V, strict=True):
        assert vce_sat_v(t_k, RATED_CURRENT_A) == pytest.approx(vce, abs=1e-9)

    for t_k, e_on, e_off in zip(T_PRINTED_K, EON_PRINTED_J, EOFF_PRINTED_J, strict=True):
        energies = switching_energies_j(t_k, RATED_CURRENT_A, DC_TEST_VOLTAGE_V)
        assert energies[0] == pytest.approx(e_on, abs=1e-12)
        assert energies[1] == pytest.approx(e_off, abs=1e-12)


@pytest.mark.req("REQ-SBX-10")
def test_plant_switching_loss_matches_printed_energies_at_start() -> None:
    """One 1 kHz switching step at the initial printed point dissipates
    (Eon + Eoff) of the printed Table 4 values."""
    plant = PowerModulePlant()
    plant.reset(np.random.default_rng(0))
    plant.step(
        {
            "collector_current": RATED_CURRENT_A,
            "duty_cycle": 0.0,
            "switching_frequency": 1000.0,
            "dc_link_voltage": DC_TEST_VOLTAGE_V,
        },
        1e-3,
    )
    state = plant.state()
    expected = (EON_PRINTED_J[0] + EOFF_PRINTED_J[0]) * 1000.0
    assert state["switching_loss"] == pytest.approx(expected, rel=1e-9)


@pytest.mark.req("REQ-SBX-10")
def test_plant_conduction_equilibrium_matches_datasheet_arithmetic() -> None:
    """The plant's converged junction temperature equals the equilibrium
    the printed values alone predict, solved here by bisection:
    Tj - Tsink = (RthJC + RthCH) * 450 A * VCE,sat(Tj).
    """

    # Independent solve from the printed points (no plant code).
    def vce(t_k: float) -> float:
        return float(np.interp(t_k, T_PRINTED_K, VCE_SAT_PRINTED_V))

    def rise(t_k: float) -> float:
        power = (RTH_JC_K_PER_W + RTH_CH_K_PER_W) * RATED_CURRENT_A * vce(t_k)
        return t_k - 298.15 - power

    low, high = 298.15, 298.15 + 100.0
    for _ in range(100):
        mid = 0.5 * (low + high)
        if rise(mid) > 0.0:
            high = mid
        else:
            low = mid
    expected_k = 0.5 * (low + high)

    plant = PowerModulePlant()
    plant.reset(np.random.default_rng(0))
    inputs = {
        "collector_current": RATED_CURRENT_A,
        "duty_cycle": 1.0,
        "switching_frequency": 0.0,
        "dc_link_voltage": DC_TEST_VOLTAGE_V,
        "heatsink_temperature": 298.15,
    }
    dt_s = 0.01  # tau_min / 1000
    for _ in range(int(500.0 / dt_s)):  # 20x the longest branch tau
        plant.step(inputs, dt_s)
    assert plant.state()["junction_temperature"] == pytest.approx(expected_k, abs=0.1)


def test_power_module_is_registered() -> None:
    """The plant joins the registry so YAML topology can build it."""
    assert "power_module" in known_plants()
    plant = create_plant("power_module")
    assert isinstance(plant, PowerModulePlant)
    state = plant.reset(np.random.default_rng(0))
    assert state == plant.state()


def test_power_module_rejects_inputs_outside_the_datasheet_envelope() -> None:
    """Negative currents, currents beyond ICRM, voltages beyond VCES and
    duties outside [0, 1] are errors, not silent extrapolations."""
    plant = PowerModulePlant()
    plant.reset(np.random.default_rng(0))
    with pytest.raises(ValueError, match="collector current"):
        plant.step({"collector_current": -1.0}, 1e-3)
    with pytest.raises(ValueError, match="collector current"):
        plant.step({"collector_current": PEAK_CURRENT_A + 1.0}, 1e-3)
    with pytest.raises(ValueError, match="duty"):
        plant.step({"collector_current": 10.0, "duty_cycle": 1.5}, 1e-3)
    with pytest.raises(ValueError, match="DC-link"):
        plant.step({"collector_current": 10.0, "dc_link_voltage": DC_MAX_V + 1.0}, 1e-3)
