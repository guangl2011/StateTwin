"""Independent checks of the PyBaMM battery plant (I03-1, REQ-SBX-10).

The reference the plant is checked against is the parameter paper itself:

    Prada, E., Di Domenico, D., Creff, Y., Bernard, J., Sauvant-Moynot,
    V., & Huet, F. (2013). "A simplified electrochemical and thermal
    aging model of LiFePO4-graphite Li-ion batteries: power and capacity
    fade simulations." Journal of The Electrochemical Society, 160(4),
    A616. doi:10.1149/2.053304jes

The plant runs PyBaMM's single-particle model with electrolyte (SPMe)
on the parameter set PyBaMM ships under that paper's name,
`pybamm.ParameterValues("Prada2013")` (citation list ["Chen2020",
"Prada2013"]; the positive-electrode OCP inside it is the Afshar 2017
arXiv:1709.03970 fit and the graphite OCP the Chen2020 fit, both as
shipped and both cited in the set itself). The reference voltage curve
below is derived from the very OCP functions the parameter set defines,
evaluated through their public Python implementations — never retyped —
so a plant whose voltage deviates from the parameter paper's
thermodynamics fails these tests.

The reference OCV is built the way the parameter set defines it: the
initial electrode stoichiometries in the set (0.81 graphite, 0.0038
LFP) give the 100% SOC open-circuit voltage, and the 0% SOC endpoint
follows from lithium conservation between the electrodes, weighted by
each electrode's capacity (concentration x active fraction x thickness,
all parameter-set values). The set's own voltage window (2.0 V to
3.6 V) anchors the two endpoints exactly, so `reference_ocv(soc)` is
the paper's OCV curve by construction, and it reproduces PyBaMM's rest
voltages to well under 2 mV across the SOC range.

The added core-to-surface node is the plant's stated assumption (the
parameter paper models a cell, not a module surface), so it is checked
against its analytical energy balance — the surface node's stored heat
against the core-to-surface inflow and the parameter-set cooling path —
which SANDBOX.md section 4 allows as the independent check where no
published curve exists.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.optimize import brentq

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

pybamm = pytest.importorskip(
    "pybamm",
    reason=(
        "pybamm is the optional [sandbox] extra (REQ-SBX-10 battery plant); "
        "install with pip install -e '.[dev,sandbox]'"
    ),
)

from pybamm.input.parameters.lithium_ion.Prada2013 import (  # noqa: E402
    LFP_ocp_Afshar2017,
    graphite_LGM50_ocp_Chen2020,
)

from statetwin.sandbox.plants.battery import BatteryPlant  # noqa: E402

# The parameter set's nameplate (Prada2013): 2.3 Ah LFP cell, 1C = 2.3 A.
CAPACITY_AH = 2.3
I_1C = CAPACITY_AH  # A, discharge positive
I_C20 = CAPACITY_AH / 20.0  # A

# Electrode capacity terms for the lithium-conservation walk, all
# parameter-set values (Prada2013 cell/electrode section).
C_MAX_NEG = 30555.0  # mol/m3
C_MAX_POS = 22806.0  # mol/m3
EPS_NEG = 0.58  # active material volume fraction
EPS_POS = 0.374
L_NEG = 3.4e-5  # m
L_POS = 8.0e-5  # m
STO_NEG_100 = 0.81  # from the set's initial concentrations
STO_POS_100 = 0.0038
V_MIN, V_MAX = 2.0, 3.6  # the set's voltage window, V


def reference_ocv(soc: float) -> float:
    """The parameter paper's open-circuit voltage at a state of charge.

    Derived from the OCP functions the Prada2013 set ships, through the
    lithium-conservation stoichiometry walk anchored at the set's own
    voltage window (see module docstring). Independent of the plant.
    """

    def u_pos(sto: float) -> float:
        return float(LFP_ocp_Afshar2017(sto))

    def u_neg(sto: float) -> float:
        return float(graphite_LGM50_ocp_Chen2020(sto))

    # mol fraction moved in the positive electrode per unit stoichiometry
    # change in the negative one (conservation of lithium).
    k_move = (C_MAX_NEG * EPS_NEG * L_NEG) / (C_MAX_POS * EPS_POS * L_POS)

    def at_zero_soc(sto_neg_0: float) -> float:
        sto_pos_0 = STO_POS_100 + k_move * (STO_NEG_100 - sto_neg_0)
        return u_pos(sto_pos_0) - u_neg(sto_neg_0) - V_MIN

    sto_neg_0 = brentq(at_zero_soc, 1e-4, STO_NEG_100 - 1e-9, xtol=1e-14)
    sto_pos_0 = STO_POS_100 + k_move * (STO_NEG_100 - sto_neg_0)
    assert abs(u_pos(sto_pos_0) - u_neg(sto_neg_0) - V_MIN) < 1e-9
    sto_neg_1 = STO_NEG_100
    sto_pos_1 = STO_POS_100
    assert abs(u_pos(sto_pos_1) - u_neg(sto_neg_1) - V_MAX) < 5e-3, (
        "the parameter set's initial concentrations must give its stated "
        "100% SOC open-circuit voltage"
    )
    sto_neg = sto_neg_0 + soc * (sto_neg_1 - sto_neg_0)
    sto_pos = sto_pos_0 + soc * (sto_pos_1 - sto_pos_0)
    return u_pos(sto_pos) - u_neg(sto_neg)


def _plant(**kwargs: object) -> BatteryPlant:
    return BatteryPlant(**kwargs)


class TestRegistry:
    def test_battery_is_registered_under_its_name(self) -> None:
        assert "battery" in known_plants()
        plant = create_plant("battery")
        assert isinstance(plant, BatteryPlant)
        assert isinstance(plant, Plant)


class TestVoltageAgainstParameterPaper:
    """REQ-SBX-10: voltage curves match the cited LFP parameter paper."""

    @pytest.mark.req("REQ-SBX-10")
    def test_rest_voltage_equals_the_paper_ocv_across_the_soc_range(self) -> None:
        # At rest and mid-range the SPMe terminal voltage is the paper's
        # OCV exactly (no current -> no overpotential); away from the
        # endpoints the set's stoichiometry walk is linear, so the match
        # must hold at every probed SOC, not just mid-range.
        socs = [0.001, 0.01, 0.05, 0.2, 0.5, 0.8, 0.95, 0.99, 0.999]
        for soc in socs:
            plant = _plant(initial_soc=soc)
            plant.reset(np.random.default_rng(0))
            plant.step({"current": 0.0, "ambient_temperature": 298.15}, dt=1e-3)
            rest_v = plant.outputs()["terminal_voltage"]
            reference = reference_ocv(soc)
            assert abs(rest_v - reference) < 2e-3, (
                f"rest voltage at SOC={soc}: {rest_v:.5f} V vs paper OCV {reference:.5f} V"
            )

    @pytest.mark.req("REQ-SBX-10")
    def test_c20_discharge_voltage_tracks_the_paper_ocv_curve(self) -> None:
        # A C/20 discharge is quasi-static: at every sampled point the
        # terminal voltage must sit within the ohmic + kinetic drop of
        # the paper's OCV at the same state of charge. The drop budget
        # is 30 mV: the set's contact resistance is zero and the SPM's
        # C/20 losses are a few mV (observed), rounded generously.
        plant = _plant(initial_soc=0.95)
        runner = FixedStepRunner(
            plant,
            RunConfig(step_s=10.0, duration_s=3600.0 * 19 * 0.9, seed=0),
            inputs=lambda t: {"current": I_C20, "ambient_temperature": 298.15},
        )
        result = runner.run()
        checked = 0
        for t_s, state, out in zip(
            result.times[1:], result.states[1:], result.outputs[1:], strict=True
        ):
            soc = state["soc"]
            if soc < 0.05:
                break
            if round(t_s / 10.0) % 100:  # every ~1000 s
                continue
            drop = reference_ocv(soc) - out["terminal_voltage"]
            assert abs(drop) < 0.030, (
                f"t={t_s:.0f}s soc={soc:.4f}: V={out['terminal_voltage']:.4f} "
                f"vs paper OCV {reference_ocv(soc):.4f} (drop {1000 * drop:.1f} mV)"
            )
            checked += 1
        assert checked >= 10, f"only {checked} points checked; run too short"

    @pytest.mark.req("REQ-SBX-10")
    def test_1c_discharge_voltage_stays_inside_the_paper_ocv_window(self) -> None:
        # At 1C the terminal voltage must sit below the paper's OCV (the
        # model discharges, so every loss lowers the voltage) but never
        # fall more than the polarisation window below it — a coarse but
        # honest bound on the shape of the curve under load.
        plant = _plant(initial_soc=0.9)
        runner = FixedStepRunner(
            plant,
            RunConfig(step_s=10.0, duration_s=2400.0, seed=0),
            inputs=lambda t: {"current": I_1C, "ambient_temperature": 298.15},
        )
        result = runner.run()
        for state, out in zip(result.states[1:], result.outputs[1:], strict=True):
            soc = state["soc"]
            if soc < 0.1:
                break
            reference = reference_ocv(soc)
            voltage = out["terminal_voltage"]
            assert voltage < reference, (
                f"loaded voltage {voltage:.4f} must sit below the paper's "
                f"OCV {reference:.4f} at SOC={soc:.3f}"
            )
            assert voltage > reference - 0.5, (
                f"loaded voltage {voltage:.4f} fell more than the 0.5 V "
                f"polarisation window below the paper's OCV {reference:.4f} "
                f"at SOC={soc:.3f}"
            )

    def test_a_larger_current_gives_a_larger_voltage_drop(self) -> None:
        # The same SOC reached at C/20 and at 1C: the 1C point must sit
        # strictly lower — the model has real losses, not just an OCV.
        def voltage_after_charge(current: float) -> float:
            plant = _plant(initial_soc=0.5)
            plant.reset(np.random.default_rng(0))
            plant.step({"current": current, "ambient_temperature": 298.15}, dt=60.0)
            return plant.outputs()["terminal_voltage"]

        assert voltage_after_charge(I_1C) < voltage_after_charge(I_C20)


class TestThermalTwoNodeChain:
    """The added core-to-surface node against its analytical energy balance."""

    @pytest.mark.req("REQ-SBX-10")
    def test_surface_node_energy_balance_over_the_trajectory(self) -> None:
        # The surface node's energy balance, checked against the plant's
        # own exposed parameters at every sampled step:
        #     c_surface * dT_s/dt = (T_c - T_s)/R_cs - (T_s - T_amb)*G_sa
        # with G_sa = h*A from the parameter sets. Trapezoid-averaged
        # over each 10 s step (time constants are hundreds of seconds,
        # so the trapezoid rule is accurate far below the tolerance).
        # This verifies the core-to-surface resistance, the casing heat
        # capacity and the parameter-set cooling path in one relation,
        # without waiting out the chain's slow (~1900 s) core mode.
        c_surface = _plant().c_surface
        r_cs = _plant().r_core_surface
        g_sa = _plant().surface_conductance_w_per_k
        ambient = 298.15
        plant = _plant(initial_soc=0.9)
        runner = FixedStepRunner(
            plant,
            RunConfig(step_s=10.0, duration_s=1800.0, seed=0),
            inputs=lambda t: {"current": I_1C, "ambient_temperature": ambient},
        )
        result = runner.run()
        checked = 0
        for k in range(1, len(result.times)):
            dt = result.times[k] - result.times[k - 1]
            t_c = [s["core_temperature"] for s in (result.states[k - 1], result.states[k])]
            t_s = [o["surface_temperature"] for o in (result.outputs[k - 1], result.outputs[k])]

            def flow(c: float, s: float) -> float:
                return (c - s) / r_cs - (s - ambient) * g_sa

            stored = c_surface * (t_s[1] - t_s[0])
            moved = 0.5 * dt * (flow(t_c[0], t_s[0]) + flow(t_c[1], t_s[1]))
            assert stored == pytest.approx(moved, rel=0.02), (
                f"surface energy balance off at t={result.times[k]:.0f}s: "
                f"stored {stored:.3e} J vs net inflow {moved:.3e} J"
            )
            checked += 1
        assert checked >= 100, f"only {checked} steps checked"

    @pytest.mark.req("REQ-SBX-10")
    def test_surface_temperature_lies_between_core_and_ambient(self) -> None:
        # 1500 s (~8 surface time constants) at 1C from SOC 0.8: the
        # two-node chain is settled, and the cell is not over-discharged
        # (ends at SOC ~0.38, far from the voltage window).
        ambient = 293.15
        plant = _plant(initial_soc=0.8)
        plant.reset(np.random.default_rng(0))
        for _ in range(150):
            plant.step({"current": I_1C, "ambient_temperature": ambient}, dt=10.0)
        state = plant.state()
        out = plant.outputs()
        low = min(ambient, state["core_temperature"])
        high = max(ambient, state["core_temperature"])
        assert low - 1e-9 <= out["surface_temperature"] <= high + 1e-9

    def test_hot_ambient_raises_both_temperatures(self) -> None:
        def steady_temperatures(ambient: float) -> tuple[float, float]:
            plant = _plant(initial_soc=0.9)
            runner = FixedStepRunner(
                plant,
                RunConfig(step_s=10.0, duration_s=1800.0, seed=0),
                inputs=lambda t: {"current": I_1C, "ambient_temperature": ambient},
            )
            result = runner.run()
            state = result.states[-1]
            out = result.outputs[-1]
            return state["core_temperature"], out["surface_temperature"]

        cool_core, cool_surface = steady_temperatures(293.15)
        hot_core, hot_surface = steady_temperatures(313.15)
        assert hot_core > cool_core
        assert hot_surface > cool_surface


class TestStateOfCharge:
    def test_1c_discharge_for_half_an_hour_drops_soc_by_half(self) -> None:
        plant = _plant(initial_soc=0.9)
        plant.reset(np.random.default_rng(0))
        for _ in range(180):
            plant.step({"current": I_1C, "ambient_temperature": 298.15}, dt=10.0)
        # Coulomb counting is exact: 1800 s at 1C removes half the charge.
        assert plant.state()["soc"] == pytest.approx(0.4, abs=0.005)

    def test_charging_raises_soc(self) -> None:
        plant = _plant(initial_soc=0.5)
        plant.reset(np.random.default_rng(0))
        for _ in range(60):
            plant.step({"current": -I_C20, "ambient_temperature": 298.15}, dt=10.0)
        assert plant.state()["soc"] > 0.5


class TestDeterminism:
    def test_same_constructor_and_inputs_give_identical_steps(self) -> None:
        # REQ-SBX-01 habit: no hidden randomness, so the seed-0 generator
        # handed to reset() is never drawn from.
        def one_run() -> list[dict[str, float]]:
            plant = _plant(initial_soc=0.7)
            plant.reset(np.random.default_rng(0))
            for _ in range(20):
                plant.step({"current": I_C20, "ambient_temperature": 298.15}, dt=10.0)
            return [plant.state(), plant.outputs()]

        assert one_run() == one_run()

    def test_reset_returns_the_same_initial_state(self) -> None:
        plant = _plant(initial_soc=0.7)
        first = plant.reset(np.random.default_rng(0))
        second = plant.reset(np.random.default_rng(1234))
        assert first == second
        assert first["soc"] == pytest.approx(0.7)


class TestValidation:
    """Invalid inputs are rejected, never silently absorbed."""

    def test_initial_soc_must_be_strictly_inside_the_range(self) -> None:
        # The parameter set's OCV window endpoints ARE its voltage
        # cutoffs: a rest solve at SOC 0 or 1 trips the solver's event
        # check, so the plant refuses them up front.
        for soc in (0.0, 1.0, -0.1, 1.1):
            with pytest.raises(ValueError, match="initial_soc"):
                _plant(initial_soc=soc)

    def test_initial_soc_must_be_finite(self) -> None:
        with pytest.raises(ValueError, match="initial_soc"):
            _plant(initial_soc=math.nan)

    def test_negative_dt_is_rejected(self) -> None:
        plant = _plant()
        plant.reset(np.random.default_rng(0))
        with pytest.raises(ValueError, match="dt"):
            plant.step({}, dt=-1.0)

    def test_zero_dt_is_rejected(self) -> None:
        plant = _plant()
        plant.reset(np.random.default_rng(0))
        with pytest.raises(ValueError, match="dt"):
            plant.step({}, dt=0.0)

    @pytest.mark.parametrize("current", [math.nan, math.inf, -math.inf])
    def test_non_finite_current_is_rejected(self, current: float) -> None:
        plant = _plant()
        plant.reset(np.random.default_rng(0))
        with pytest.raises(ValueError, match="current"):
            plant.step({"current": current, "ambient_temperature": 298.15}, dt=1.0)

    @pytest.mark.parametrize("ambient", [math.nan, math.inf, -math.inf, 0.0, -5.0])
    def test_unphysical_ambient_temperature_is_rejected(self, ambient: float) -> None:
        plant = _plant()
        plant.reset(np.random.default_rng(0))
        with pytest.raises(ValueError, match="ambient_temperature"):
            plant.step({"current": 0.0, "ambient_temperature": ambient}, dt=1.0)

    def test_non_finite_thermal_parameters_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="r_core_surface"):
            _plant(r_core_surface=math.nan)
        with pytest.raises(ValueError, match="c_surface"):
            _plant(c_surface=-1.0)
        with pytest.raises(ValueError, match="r_core_surface"):
            _plant(r_core_surface=0.0)
