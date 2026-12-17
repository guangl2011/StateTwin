"""Power balance across a connected system over a full run (REQ-SBX-08).

A physics test in the sense of `docs/TEST_PLAN.md` section 2: it checks
a conservation law, against the run's own recorded truth and the load
profile, not against the monitor's internal arithmetic. The balance for
the heated-mass model is the plant's documented ODE solved for power:

    q_in = c_thermal * dT/dt  +  h_a * (T - T_ambient)
           (stored)               (lost to ambient)

The two-plant system comes from the I02-6 YAML loader; the input
schedule is an I02-5 profile shape.
"""

from __future__ import annotations

import pytest
import yaml

from statetwin.sandbox.loads.profiles import PulseLoad
from statetwin.sandbox.power_balance import (
    DEFAULT_TOLERANCE,
    PowerBalanceMonitor,
)
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.topology import load_topology_data

TWO_PLANT_YAML = """\
id: two-masses
plants:
  heater:
    plant: heated_mass
    params:
      c_thermal: 400.0
      initial_temperature_k: 400.0
  cooler:
    plant: heated_mass
    params:
      c_thermal: 900.0
      h_a: 30.0
      ambient_k: 300.0
      initial_temperature_k: 300.0
"""

HEATER_C = 400.0
HEATER_H_A = 50.0
HEATER_AMBIENT = 293.15


def _pulsed_heater(t_s: float) -> dict[str, float]:
    """The heater carries a pulsed GPU-style load; the cooler idles."""
    return {"heater.heating_power": PulseLoad(peak_w=1500.0, period_s=20.0, pulse_s=12.0)(t_s)}


@pytest.mark.req("REQ-SBX-08")
def test_power_balance_closes_at_every_step_of_a_run():
    spec = load_topology_data(yaml.safe_load(TWO_PLANT_YAML), source="test")
    config = RunConfig(step_s=0.5, duration_s=120.0, seed=11)
    result = FixedStepRunner(spec.build_system(), config, inputs=_pulsed_heater).run()

    # Recompute every plant's ledger from the recorded truth alone. The
    # recorder samples state before step i at times[i] and after it at
    # times[i + 1]; the profile is evaluated at times[i] exactly as the
    # runner does.
    worst = 0.0
    for i in range(len(result.times) - 1):
        dt = result.times[i + 1] - result.times[i]
        inputs = _pulsed_heater(result.times[i])
        for alias, c, h_a, ambient in (
            ("heater", HEATER_C, HEATER_H_A, HEATER_AMBIENT),
            ("cooler", 900.0, 30.0, 300.0),
        ):
            before = result.states[i][f"{alias}.core_temperature"]
            after = result.states[i + 1][f"{alias}.core_temperature"]
            q = inputs.get(f"{alias}.heating_power", 0.0)
            stored = c * (after - before) / dt
            lost = h_a * (before - ambient)
            residual = q - stored - lost
            scale = max(abs(q), abs(stored), abs(lost))
            relative = abs(residual) / scale if scale > 0 else abs(residual)
            worst = max(worst, relative)
    assert worst <= DEFAULT_TOLERANCE, f"worst relative imbalance {worst:.3e}"


@pytest.mark.req("REQ-SBX-08")
def test_monitored_run_of_the_same_scenario_passes_unchanged():
    spec = load_topology_data(yaml.safe_load(TWO_PLANT_YAML), source="test")
    monitor = PowerBalanceMonitor.from_topology(spec)
    config = RunConfig(step_s=0.5, duration_s=120.0, seed=11)
    FixedStepRunner(monitor, config, inputs=_pulsed_heater).run()  # must not raise
