"""Physics checks for the battery estimator pack (I03-2).

The estimator is the spec 5.1 equivalent circuit with two thermal nodes.
Discharge current is positive.

These tests compare the pack against something independent of the pack's own
integration (TEST_PLAN section 2):

1. The analytical constant-current solution. For constant current I and
   ambient temperature, every state has a closed form:

      SOC(t) = SOC0 - I*t / (3600 * Q_As)
      V1(t)  = I*R1 + (V1_0 - I*R1) * exp(-t / (R1*C1))

   The V1 ODE does not depend on temperature, so its closed form holds on
   its own. The two thermal nodes form a linear system dT/dt = M T + b with

      M = [[-1/(Cc*Rcs),              1/(Cc*Rcs)                  ],
           [ 1/(Cs*Rcs),             -(1/(Cs*Rcs) + 1/(Cs*Rsa))  ]]

      b = [q/Cc, Tamb/(Cs*Rsa)],   q = I^2*R0 + V1^2/R1

   With V1 started at its steady state I*R1, q is constant, and the exact
   solution of the 2x2 linear system (Sylvester's exponential formula) is

      T(t) = T_ss + exp(M t) (T_0 - T_ss),   T_ss = -M^-1 b

      exp(M t) = exp(tau*t/2) [ cosh(d*t) I2
                                + sinh(d*t)/d (M - tau/2 I2) ]

      tau = a + d,   d = sqrt(((a-d)/2)^2 + b12*b21)

   (Starting V1 away from steady state would make q(t) time-varying through
   the V1^2/R1 term; the closed form above then misses a small transient,
   which the separate V1-transient test covers on the electrical side.)

   Stated tolerances for a 600 s run at dt = 1 s (RK4 inside `step`,
   polarisation time constant 10 s): SOC 1e-9, V1 1e-7 V,
   temperatures 1e-6 K, terminal voltage 1e-6 V.

2. REQ-PCK-05 energy balance. Over the pack's standard cycle (1800 s
   discharge at 50 A, then 1800 s charge at -50 A, both closing the SOC
   loop), two conservation identities must hold within 1% of the energy
   throughput:

      electrical:  E_chem = E_terminal + E_polarisation_cap + E_joule
                   with E_chem = integral OCV(SOC,Tc)*I dt and
                   E_polarisation_cap = delta(0.5*C1*V1^2)

      thermal:     E_joule = delta(Cc*Tc + Cs*Ts) + E_out
                   with E_out = integral (Ts - Tamb)/Rsa dt

3. Invalid inputs: a pack with negative resistance, impossible capacitance
   or non-physical thermal parameters must refuse to build.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack

# Default parameter vector order (documented on the pack):
# [capacity_as, r0, r1, c1, c_core, c_surface, rcs, rsa, ocv_mid, k_soc, k_t]
DT = 1.0
T_REF = 298.15


def _analytic_states(
    pack: BatteryEstimatorPack,
    t: np.ndarray,
    current: float,
    t_amb: float,
    x0: np.ndarray,
) -> np.ndarray:
    """Closed-form states at each t (s) for constant current, V1 in steady state."""
    p = pack.parameter_vector()
    q_as, r0, r1, c1, c_core, c_surface, rcs, rsa = p[:8]
    soc0, v1_0, tc0, ts0 = x0

    soc = soc0 - current * t / (3600.0 * q_as)
    # V1 held at its steady state I*R1 keeps the heat input q constant, which
    # is what the closed-form thermal solution below requires.
    v1 = np.full_like(t, current * r1)
    q = current**2 * r0 + v1**2 / r1

    a = -1.0 / (c_core * rcs)
    b12 = 1.0 / (c_core * rcs)
    b21 = 1.0 / (c_surface * rcs)
    d = -(1.0 / (c_surface * rcs) + 1.0 / (c_surface * rsa))
    matrix = np.array([[a, b12], [b21, d]])

    steady = np.linalg.solve(
        -matrix, np.vstack([q / c_core, np.full_like(q, t_amb / (c_surface * rsa))])
    )
    # exp(M t) applied to (T_0 - T_ss) via Sylvester's formula for a 2x2 matrix,
    # vectorised over the time axis.
    trace = a + d
    disc = math.sqrt(((a - d) / 2.0) ** 2 + b12 * b21)
    t0 = np.array([tc0, ts0])
    deviation = t0[:, None] - steady
    envelope = np.exp(trace * t / 2.0)
    exp_mt = envelope * (
        np.cosh(disc * t) * deviation
        + (np.sinh(disc * t) / disc) * (matrix @ deviation - trace / 2.0 * deviation)
    )
    temps = steady + exp_mt
    return np.vstack([soc, v1, temps[0], temps[1]])


@pytest.mark.req("REQ-PCK-05")
@pytest.mark.parametrize("current", [25.0, -25.0], ids=["discharge", "charge"])
def test_constant_current_matches_the_analytical_solution(current: float) -> None:
    """The pack reproduces the closed-form constant-current solution."""
    pack = BatteryEstimatorPack()
    t_amb = 298.15
    p = pack.parameter_vector()
    x0 = np.array([0.5, current * p[2], T_REF, T_REF])

    horizon = 600
    times = np.arange(0, horizon + 1) * DT
    expected = _analytic_states(pack, times, current, t_amb, x0)

    x = x0.copy()
    actual = [x]
    for _ in range(horizon):
        x = pack.step(x, np.array([current, t_amb]), pack.parameter_vector(), DT)
        actual.append(x)
    actual = np.array(actual).T  # shape (4, horizon+1)

    soc_err = np.abs(actual[0] - expected[0]).max()
    v1_err = np.abs(actual[1] - expected[1]).max()
    t_err = np.abs(actual[2:] - expected[2:]).max()

    assert soc_err < 1e-9, f"SOC deviates from the closed form by {soc_err}"
    assert v1_err < 1e-7, f"V1 deviates from the closed form by {v1_err} V"
    assert t_err < 1e-6, f"temperatures deviate from the closed form by {t_err} K"

    # Terminal voltage follows too: V = OCV(SOC, Tc) - V1 - I*R0.
    ocv = p[8] + p[9] * (expected[0] - 0.5) + p[10] * (expected[2] - T_REF)
    v_expected = ocv - expected[1] - current * p[1]
    v_actual = np.array(
        [
            pack.measure(actual[:, k], np.array([current, t_amb]), p)[0]
            for k in range(actual.shape[1])
        ]
    )
    v_err = np.abs(v_actual - v_expected).max()
    assert v_err < 1e-6, f"terminal voltage deviates from the closed form by {v_err} V"


@pytest.mark.req("REQ-PCK-05")
@pytest.mark.parametrize("current", [25.0, -25.0], ids=["discharge", "charge"])
def test_the_polarisation_transient_matches_its_closed_form(current: float) -> None:
    """The V1 ODE is temperature-independent, so its closed form stands alone.

    Started away from steady state (V1_0 = 0), V1(t) = I*R1 + (V1_0 - I*R1)
    *exp(-t/(R1*C1)); the pack must reproduce it through the RK4 step.
    """
    pack = BatteryEstimatorPack()
    p = pack.parameter_vector()
    r1, c1 = p[2], p[3]
    x = np.array([0.5, 0.0, T_REF, T_REF])

    horizon = 60
    dt = DT
    for k in range(horizon + 1):
        expected = current * r1 * (1.0 - math.exp(-k * dt / (r1 * c1)))
        assert abs(x[1] - expected) < 1e-7, (
            f"t={k * dt}s: V1 off the closed form by {abs(x[1] - expected)} V"
        )
        if k < horizon:
            x = pack.step(x, np.array([current, T_REF]), p, dt)


@pytest.mark.req("REQ-PCK-05")
def test_standard_cycle_energy_balance_closes() -> None:
    """REQ-PCK-05: charge/discharge energy accounting closes within 1%."""
    pack = BatteryEstimatorPack()
    p = pack.parameter_vector()
    q_as, r0, r1, c1, c_core, c_surface, rcs, rsa, ocv_mid, k_soc, k_t, t_ref = p
    t_amb = 298.15
    dt = DT

    def run_phase(x: np.ndarray, current: float, steps: int) -> tuple[np.ndarray, dict]:
        soc_t, v1_t, tc_t, ts_t = [x[0]], [x[1]], [x[2]], [x[3]]
        for _ in range(steps):
            x = pack.step(x, np.array([current, t_amb]), p, dt)
            soc_t.append(x[0])
            v1_t.append(x[1])
            tc_t.append(x[2])
            ts_t.append(x[3])
        trajectory = {
            "soc": np.array(soc_t),
            "v1": np.array(v1_t),
            "tc": np.array(tc_t),
            "ts": np.array(ts_t),
        }
        return x, trajectory

    def energy_terms(trajectory: dict, current: float) -> dict:
        ocv = ocv_mid + k_soc * (trajectory["soc"] - 0.5) + k_t * (trajectory["tc"] - t_ref)
        v = ocv - trajectory["v1"] - current * r0
        e_chem = float(np.trapezoid(ocv * current, dx=dt))
        e_terminal = float(np.trapezoid(v * current, dx=dt))
        e_joule = float(np.trapezoid(current**2 * r0 + trajectory["v1"] ** 2 / r1, dx=dt))
        e_cap = 0.5 * c1 * (trajectory["v1"][-1] ** 2 - trajectory["v1"][0] ** 2)
        e_storage = c_core * (trajectory["tc"][-1] - trajectory["tc"][0]) + c_surface * (
            trajectory["ts"][-1] - trajectory["ts"][0]
        )
        e_out = float(np.trapezoid((trajectory["ts"] - t_amb) / rsa, dx=dt))
        return {
            "e_chem": e_chem,
            "e_terminal": e_terminal,
            "e_joule": e_joule,
            "e_cap": e_cap,
            "e_storage": e_storage,
            "e_out": e_out,
        }

    x = np.array([0.5, 0.0, T_REF, T_REF])
    x, discharge = run_phase(x, 50.0, 1800)
    _, charge = run_phase(x, -50.0, 1800)

    for phase, trajectory in (("discharge", discharge), ("charge", charge)):
        terms = energy_terms(trajectory, 50.0 if phase == "discharge" else -50.0)
        throughput = abs(terms["e_chem"]) + abs(terms["e_terminal"]) + abs(terms["e_joule"])
        electrical_residual = (
            terms["e_chem"] - terms["e_terminal"] - terms["e_cap"] - terms["e_joule"]
        )
        assert abs(electrical_residual) <= 0.01 * throughput, (
            f"{phase}: electrical balance residual {electrical_residual} J "
            f"exceeds 1% of {throughput} J"
        )
        thermal_residual = terms["e_joule"] - terms["e_storage"] - terms["e_out"]
        thermal_scale = terms["e_joule"] + abs(terms["e_storage"]) + abs(terms["e_out"])
        assert abs(thermal_residual) <= 0.01 * thermal_scale, (
            f"{phase}: thermal balance residual {thermal_residual} J "
            f"exceeds 1% of {thermal_scale} J"
        )


def test_a_pack_refuses_negative_resistance() -> None:
    with pytest.raises(ValidationError, match="greater than 0"):
        BatteryEstimatorPack(BatteryConfig(r0=-0.001))


def test_a_pack_refuses_impossible_capacitance() -> None:
    with pytest.raises(ValidationError, match="greater than 0"):
        BatteryEstimatorPack(BatteryConfig(c1=0.0))


@pytest.mark.parametrize(
    "field",
    ["c_core", "c_surface", "rcs", "rsa", "capacity_as"],
)
def test_a_pack_refuses_non_physical_thermal_parameters(field: str) -> None:
    bad = {**BatteryConfig().model_dump(), field: 0.0 if field == "capacity_as" else -1.0}
    with pytest.raises(ValidationError):
        BatteryEstimatorPack(BatteryConfig(**bad))
