"""Independent analytical checks of the heated-mass plant.

First-order Euler discretisation of dT/dt = (q - hA*(T - T_amb)) / C has the
exact continuous solution

    T(t) = T_inf + (T0 - T_inf) * exp(-t / tau),   tau = C / hA,
    T_inf = T_amb + q / hA.

With a fixed step dt the discretisation error is O(dt / (2*tau)); with
dt = 0.05 s and tau = 16 s that is about 0.16 % of the driving difference,
which sets every tolerance below.
"""

from __future__ import annotations

import math

import pytest

from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

# Plant constants: the example pack's stated assumptions.
C_THERMAL = 800.0  # J/K
H_A = 50.0  # W/K
AMBIENT = 293.15  # K
POWER = 500.0  # W
TAU = C_THERMAL / H_A  # 16 s
T_INF = AMBIENT + POWER / H_A  # 303.15 K


def _analytical(t: float, t0: float = AMBIENT) -> float:
    return T_INF + (t0 - T_INF) * math.exp(-t / TAU)


@pytest.mark.req("REQ-SBX-10")
def test_steady_state_matches_the_analytical_equilibrium():
    # Euler's steady state is exact: dT = 0 gives T = T_amb + q/hA.
    plant = HeatedMassPlant()
    runner = FixedStepRunner(
        plant,
        RunConfig(step_s=0.05, duration_s=2000.0, seed=0),
        inputs=lambda t: {"heating_power": POWER},
    )
    result = runner.run()
    final = result.states[-1]["core_temperature"]
    assert abs(final - T_INF) < 1e-6


@pytest.mark.req("REQ-SBX-10")
def test_full_response_matches_the_exponential_solution():
    plant = HeatedMassPlant()
    runner = FixedStepRunner(
        plant,
        RunConfig(step_s=0.05, duration_s=80.0, seed=0),  # 5 time constants
        inputs=lambda t: {"heating_power": POWER},
    )
    result = runner.run()
    for t, state in zip(result.times[1:], result.states[1:], strict=True):
        simulated = state["core_temperature"]
        exact = _analytical(t)
        # Tolerance = 5x the worst expected Euler error (dt/(2*tau) ~ 0.16 %
        # of the 10 K driving difference, ~16 mK), rounded up generously.
        assert abs(simulated - exact) < 0.1, f"t={t}: {simulated} vs {exact}"


@pytest.mark.req("REQ-SBX-10")
def test_time_constant_matches_c_over_h_a():
    # After one time constant, the remaining difference is 1/e of the initial
    # one (within the Euler discretisation budget set at the module top).
    plant = HeatedMassPlant()
    runner = FixedStepRunner(
        plant,
        RunConfig(step_s=0.05, duration_s=TAU, seed=0),
        inputs=lambda t: {"heating_power": POWER},
    )
    result = runner.run()
    remaining = (result.states[-1]["core_temperature"] - T_INF) / (AMBIENT - T_INF)
    assert remaining == pytest.approx(math.exp(-1.0), abs=0.005)
