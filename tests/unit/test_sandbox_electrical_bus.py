"""The electrical bus plant (I05-1): an ideal power node with full accounting.

The bus is the sandbox's power node for systems that connect a generator,
a battery and a load on one electrical bus (the `thermopulse-dynamic`
reference system, `docs/SANDBOX.md` section 5). It stores nothing and
loses nothing: every watt fed into its supply ports leaves it again as
power delivered to the load or as surplus no load took, and any
shortfall is reported as `p_unmet`. A shortfall is a report, not a
power flow — nothing carries it — so it is not part of the
conservation ledger; the identity the bus guarantees is

    p_generator + p_battery = p_delivered + p_surplus

Requirement under test: REQ-SBX-08 (power balance across a connected
system closes within 0.5% at every step) — the bus is the piece that
makes a two-source system possible, and its own accounting is exact by
design. The system-level balance checks live in `tests/physics/`.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.sandbox.plants import known_plants
from statetwin.sandbox.plants.electrical_bus import ElectricalBusPlant


def _bus() -> ElectricalBusPlant:
    bus = ElectricalBusPlant()
    bus.reset(np.random.default_rng(0))
    return bus


class TestRegistry:
    @pytest.mark.req("REQ-SBX-06")
    def test_bus_is_a_registered_plant(self):
        # Registered under its own name, so a YAML topology wires a bus
        # system with no code (REQ-SBX-06), like heated_mass.
        assert "electrical_bus" in known_plants()


class TestBusAccounting:
    """The port arithmetic: deliver the demand, report what is left over."""

    @pytest.mark.req("REQ-SBX-08")
    def test_balanced_system_delivers_exactly_the_demand(self):
        bus = _bus()
        bus.step({"p_generator": 700.0, "p_battery": 300.0, "p_load": 1000.0}, 1.0)
        out = bus.outputs()
        assert out["p_delivered"] == pytest.approx(1000.0)
        assert out["p_unmet"] == 0.0
        assert out["p_surplus"] == 0.0

    @pytest.mark.req("REQ-SBX-08")
    def test_deficit_is_reported_not_hidden(self):
        # Sources cover 500 W of a 1000 W demand: the load receives the
        # 500 W and the 500 W shortfall is reported, never papered over
        # with an old or default value (AGENTS.md rule 6, in sandbox form).
        bus = _bus()
        bus.step({"p_generator": 300.0, "p_battery": 200.0, "p_load": 1000.0}, 1.0)
        out = bus.outputs()
        assert out["p_delivered"] == pytest.approx(500.0)
        assert out["p_unmet"] == pytest.approx(500.0)
        assert out["p_surplus"] == 0.0

    @pytest.mark.req("REQ-SBX-08")
    def test_surplus_is_reported(self):
        # 700 W generated, 300 W of load, the battery port absorbing
        # 300 W: the remaining 100 W has no load for it and is reported.
        bus = _bus()
        bus.step({"p_generator": 700.0, "p_battery": -300.0, "p_load": 300.0}, 1.0)
        out = bus.outputs()
        assert out["p_delivered"] == pytest.approx(300.0)
        assert out["p_unmet"] == 0.0
        assert out["p_surplus"] == pytest.approx(100.0)

    @pytest.mark.req("REQ-SBX-08")
    def test_battery_charging_is_a_negative_supply_port(self):
        # Discharge positive: a charging battery takes power off the bus,
        # so the generator must cover the load plus the charge power.
        bus = _bus()
        bus.step({"p_generator": 1000.0, "p_battery": -300.0, "p_load": 700.0}, 1.0)
        out = bus.outputs()
        assert out["p_delivered"] == pytest.approx(700.0)
        assert out["p_surplus"] == 0.0
        assert out["p_unmet"] == 0.0

    @pytest.mark.req("REQ-SBX-08")
    def test_conservation_identity_holds_at_every_step_of_a_run(self):
        # p_generator + p_battery = p_delivered + p_surplus, exactly,
        # under a pulsed demand and a stepwise generator — the identity
        # the power-balance monitor checks plant by plant (REQ-SBX-08).
        bus = _bus()
        demand = (1000.0, 0.0, 1000.0, 400.0, 0.0)
        generation = (700.0, 700.0, 300.0, 700.0, 700.0)
        battery = (300.0, -700.0, 200.0, -300.0, -700.0)
        for p_load, p_gen, p_batt in zip(demand, generation, battery, strict=True):
            bus.step({"p_generator": p_gen, "p_battery": p_batt, "p_load": p_load}, 1.0)
            out = bus.outputs()
            supply = p_gen + p_batt
            assert supply == pytest.approx(out["p_delivered"] + out["p_surplus"])
            assert p_load == pytest.approx(out["p_delivered"] + out["p_unmet"])

    @pytest.mark.req("REQ-SBX-08")
    def test_missing_ports_default_to_zero(self):
        bus = _bus()
        bus.step({}, 1.0)
        assert bus.outputs() == {
            "p_delivered": 0.0,
            "p_unmet": 0.0,
            "p_surplus": 0.0,
        }


class TestBusState:
    """Cumulative energy counters: the truth the recorder writes."""

    @pytest.mark.req("REQ-SBX-08")
    def test_state_counts_energy_on_each_port(self):
        bus = _bus()
        bus.step({"p_generator": 700.0, "p_battery": 300.0, "p_load": 1000.0}, 10.0)
        state = bus.state()
        assert state["energy_in_j"] == pytest.approx(1000.0 * 10.0)
        assert state["energy_delivered_j"] == pytest.approx(1000.0 * 10.0)
        assert state["energy_surplus_j"] == 0.0
        assert state["energy_unmet_j"] == 0.0

    @pytest.mark.req("REQ-SBX-08")
    def test_unmet_energy_is_counted_separately(self):
        bus = _bus()
        bus.step({"p_generator": 300.0, "p_battery": 0.0, "p_load": 1000.0}, 10.0)
        state = bus.state()
        assert state["energy_in_j"] == pytest.approx(300.0 * 10.0)
        assert state["energy_delivered_j"] == pytest.approx(300.0 * 10.0)
        assert state["energy_unmet_j"] == pytest.approx(700.0 * 10.0)

    @pytest.mark.req("REQ-SBX-08")
    def test_reset_zeroes_the_counters(self):
        bus = _bus()
        bus.step({"p_generator": 700.0, "p_load": 500.0}, 10.0)
        bus.reset(np.random.default_rng(1))
        assert set(bus.state()) == {
            "energy_in_j",
            "energy_delivered_j",
            "energy_unmet_j",
            "energy_surplus_j",
        }
        assert all(value == 0.0 for value in bus.state().values())


class TestBusValidation:
    """Bad inputs are rejected at construction of the step, never clamped."""

    @pytest.mark.req("REQ-SBX-08")
    def test_negative_demand_is_rejected(self):
        bus = _bus()
        with pytest.raises(ValueError, match="p_load"):
            bus.step({"p_load": -1.0}, 1.0)

    @pytest.mark.req("REQ-SBX-08")
    def test_negative_generator_power_is_rejected(self):
        bus = _bus()
        with pytest.raises(ValueError, match="p_generator"):
            bus.step({"p_generator": -1.0}, 1.0)

    @pytest.mark.req("REQ-SBX-08")
    def test_non_finite_power_is_rejected(self):
        bus = _bus()
        with pytest.raises(ValueError, match="p_battery"):
            bus.step({"p_battery": float("nan")}, 1.0)

    @pytest.mark.req("REQ-SBX-08")
    def test_non_positive_dt_is_rejected(self):
        bus = _bus()
        with pytest.raises(ValueError, match="dt"):
            bus.step({}, 0.0)
