"""The two-source bus system over a full run (I05-1, REQ-SBX-08).

A physics test in the sense of `docs/TEST_PLAN.md` section 2: it checks
the conservation law of a system with two sources on one electrical bus
— the shape of the `thermopulse-dynamic` reference system — against the
run's own recorded truth, not against the bus's internal arithmetic.

The system is built by the I02-6 YAML loader from existing plants only
(REQ-SBX-06). Two heated-mass plants stand in for the generator and the
battery (the generator plant itself is I05-2, gated by D-01): each is
heated externally, representing its conversion loss as heat. The bus
node carries the electrical accounting, and a third heated mass is the
load bank, dissipating the delivered power. The connections feed the
bus's `p_delivered` to the load bank's `heating_power` — the one place
the electrical power becomes heat.

The conservation statements, per step:

    bus:      p_generator + p_battery = p_delivered + p_surplus
    load bank: q_in = p_delivered = c*dT/dt + h_a*(T - T_ambient)

with the two sources' own thermal ledgers checked the same way (the
I02-5 power-balance check applies, as the task card says).
"""

from __future__ import annotations

import pytest
import yaml

from statetwin.sandbox.power_balance import (
    DEFAULT_TOLERANCE,
    PowerBalanceMonitor,
)
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.topology import load_topology_data

# The generator and the battery are heated-mass plants here; the
# generator plant itself is I05-2 (D-01). The bus does not care what
# stands behind its supply ports.
TWO_SOURCE_YAML = """\
id: two-source-bus
plants:
  generator:
    plant: heated_mass
    params:
      c_thermal: 600.0
      h_a: 40.0
      ambient_k: 293.15
      initial_temperature_k: 293.15
  battery:
    plant: heated_mass
    params:
      c_thermal: 900.0
      h_a: 30.0
      ambient_k: 293.15
      initial_temperature_k: 293.15
  load_bank:
    plant: heated_mass
    params:
      c_thermal: 1200.0
      h_a: 60.0
      ambient_k: 293.15
      initial_temperature_k: 293.15
  bus:
    plant: electrical_bus
connections:
  - from: bus.p_delivered
    to: load_bank.heating_power
"""

GENERATOR_C = 600.0
GENERATOR_H_A = 40.0
BATTERY_C = 900.0
BATTERY_H_A = 30.0
LOAD_C = 1200.0
LOAD_H_A = 60.0
AMBIENT = 293.15


def _bus_inputs(t_s: float) -> dict[str, float]:
    """Pulsed demand, a stepwise generator, and the battery swinging."""
    demand = 1500.0 if (t_s % 20.0) < 12.0 else 0.0
    return {
        "bus.p_load": demand,
        "bus.p_generator": 700.0 if t_s < 60.0 else 300.0,
        "bus.p_battery": 300.0 if demand > 0.0 else -200.0,
        # Conversion loss as heat in each source's mass.
        "generator.heating_power": 80.0 if t_s < 60.0 else 40.0,
        "battery.heating_power": 30.0 if demand > 0.0 else 5.0,
    }


def _two_source_spec():
    return load_topology_data(yaml.safe_load(TWO_SOURCE_YAML), source="test")


@pytest.mark.req("REQ-SBX-08")
def test_two_source_system_power_balance_closes_at_every_step():
    spec = _two_source_spec()
    config = RunConfig(step_s=0.5, duration_s=120.0, seed=11)
    result = FixedStepRunner(spec.build_system(), config, inputs=_bus_inputs).run()

    # Recompute the whole system's ledger from the recorded truth alone:
    # the bus's energy counters against the port powers, and each mass's
    # thermal ledger against the power it was actually fed.
    worst = 0.0
    for i in range(len(result.times) - 1):
        dt = result.times[i + 1] - result.times[i]
        inputs = _bus_inputs(result.times[i])
        p_gen = inputs["bus.p_generator"]
        p_batt = inputs["bus.p_battery"]
        p_load = inputs["bus.p_load"]
        p_delivered_feed = result.outputs[i]["bus.p_delivered"]

        bus_state = {
            key.split(".", 1)[1]: value
            for key, value in result.states[i].items()
            if key.startswith("bus.")
        }
        bus_next = {
            key.split(".", 1)[1]: value
            for key, value in result.states[i + 1].items()
            if key.startswith("bus.")
        }
        # The bus's energy counters must advance by exactly power * dt.
        for counter, power in (
            ("energy_in_j", p_gen + p_batt),
            ("energy_delivered_j", min(p_load, max(p_gen + p_batt, 0.0))),
            ("energy_surplus_j", max(0.0, p_gen + p_batt - p_load)),
            ("energy_unmet_j", max(0.0, p_load - p_gen - p_batt)),
        ):
            before = bus_state[counter]
            after = bus_next[counter]
            residual = (after - before) - power * dt
            scale = max(abs(power * dt), abs(after - before), 1.0)
            worst = max(worst, abs(residual) / scale)

        for alias, c, h_a, q in (
            ("generator", GENERATOR_C, GENERATOR_H_A, inputs["generator.heating_power"]),
            ("battery", BATTERY_C, BATTERY_H_A, inputs["battery.heating_power"]),
            # The load bank is fed by the connection: the bus's previous
            # output, exactly as ConnectedSystem.step feeds it.
            ("load_bank", LOAD_C, LOAD_H_A, p_delivered_feed),
        ):
            before = result.states[i][f"{alias}.core_temperature"]
            after = result.states[i + 1][f"{alias}.core_temperature"]
            stored = c * (after - before) / dt
            lost = h_a * (before - AMBIENT)
            residual = q - stored - lost
            scale = max(abs(q), abs(stored), abs(lost), 1.0)
            worst = max(worst, abs(residual) / scale)
    assert worst <= DEFAULT_TOLERANCE, f"worst relative imbalance {worst:.3e}"


@pytest.mark.req("REQ-SBX-08")
def test_monitored_two_source_run_passes_unchanged():
    # The I02-5 power-balance monitor, extended for the bus node, wraps
    # the two-source system and the run completes without a violation.
    spec = _two_source_spec()
    monitor = PowerBalanceMonitor.from_topology(spec)
    config = RunConfig(step_s=0.5, duration_s=120.0, seed=11)
    FixedStepRunner(monitor, config, inputs=_bus_inputs).run()  # must not raise


@pytest.mark.req("REQ-SBX-06")
def test_two_source_system_builds_from_yaml_with_no_code():
    # The bus is wired through the existing I02-6 YAML builder: no
    # topology code, only names and connections.
    spec = _two_source_spec()
    assert spec.build_system().plant_aliases == ("generator", "battery", "load_bank", "bus")
