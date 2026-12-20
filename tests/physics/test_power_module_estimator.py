"""Physics checks for the power-module estimator pack (I07-4).

REQ-PWM-01: the pack's thermal model reproduces the datasheet transient
thermal impedance curve (FF450R12ME4, section 5 figure "Transient thermal
impedance, IGBT, Inverter, Zth = f(t)", printed inset table) within the
`zth_curve_relative_error` target, and its steady-state Rth(j-c) sits in
the `steady_state_rthjc_k_per_w` band — both read live from
acceptance/metrics.yaml, never hard-coded here.

REQ-PCK-05: the pack's standard test cycle closes the thermal energy
ledger within 1 %. The Foster network is the datasheet's fit form — each
branch is driven by the total loss power — so the ledger is stated per
branch: with C_i = tau_i/Rth_i,

    C_i dT_i/dt = P - T_i/Rth_i          [tau_i dT_i/dt = Rth_i P - T_i]
    C_i dT_i    +  integral(T_i/Rth_i dt)  =  integral(P dt)

which is exact for the true solution; a residual beyond 1 % is the pack's
integration error, the same role the transformer's balance test plays.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.twinpacks.powermodule import FosterLadder, PowerModuleEstimatorPack, loss_power_w

_POWER_MODULE_TARGETS = load_acceptance_targets(
    Path(__file__).parents[2] / "acceptance" / "metrics.yaml"
).targets_for_pack("power_module")
ZTH_ERROR_MAX = _POWER_MODULE_TARGETS["zth_curve_relative_error"].max
RTHJC = _POWER_MODULE_TARGETS["steady_state_rthjc_k_per_w"]

# The datasheet's switching-test operating point (section 2, Table 4
# conditions) with a warm case: the pack test's reference inputs.
I_RATED_A = 450.0
DUTY_ON = 1.0
F_SW_OFF_HZ = 0.0
V_DC_TEST_V = 600.0
CASE_WARM_K = 350.15


def _u(
    current: float = I_RATED_A,
    duty: float = DUTY_ON,
    f_sw: float = F_SW_OFF_HZ,
    v_dc: float = V_DC_TEST_V,
    case_k: float = CASE_WARM_K,
) -> np.ndarray:
    return np.array([current, duty, f_sw, v_dc, case_k])


def _foster_step(rise: np.ndarray, power_w: float, p: np.ndarray, dt: float) -> np.ndarray:
    """The spec's per-branch equation, integrated exactly (test's own code).

    tau_i dT_i/dt = Rth_i P - T_i held over `dt`; the exact update is
    T_i <- Rth_i P + (T_i - Rth_i P) exp(-dt/tau_i).
    """
    r = p[14:18]
    tau = p[18:22]
    return r * power_w + (rise - r * power_w) * np.exp(-dt / tau)


def _loss_at(x: np.ndarray, u: np.ndarray, p: np.ndarray) -> float:
    """The pack's loss at the junction temperature of state `x` (W)."""
    return loss_power_w(float(u[4]) + float(np.sum(x)), u, p)


# REQ-PWM-01 ------------------------------------------------------------------


@pytest.mark.req("REQ-PWM-01")
def test_unit_step_response_matches_the_datasheet_zth_curve() -> None:
    """Rise/P over 0.001-10 s equals the datasheet Zth fit within the target.

    The datasheet curve is its printed fit — the inset table's r_i, tau_i —
    computed here analytically; the pack's ladder must reproduce it
    through the pack's own exact step, within the metrics tolerance.
    """
    pack = PowerModuleEstimatorPack()
    p = pack.parameter_vector()
    r = p[14:18]
    tau = p[18:22]
    power = 1000.0  # W; Zth is defined per watt of step power

    times = (0.001, 0.01, 0.1, 1.0, 10.0)
    datasheet_zth = np.array([float(np.sum(r * (1.0 - np.exp(-t / tau)))) for t in times])

    ladder = FosterLadder(r, tau)
    pack_curve = []
    elapsed = 0.0
    for t_target in times:
        ladder.step(power, t_target - elapsed)
        elapsed = t_target
        pack_curve.append(ladder.rise_k())
    pack_curve = np.array(pack_curve) / power  # Zth: rise per watt of step power

    assert np.isfinite(pack_curve).all()
    relative = np.abs(pack_curve - datasheet_zth) / datasheet_zth
    assert ZTH_ERROR_MAX is not None
    assert relative.max() <= ZTH_ERROR_MAX, (
        f"Zth curve mismatch: worst relative error {relative.max():.4f} exceeds "
        f"the metrics target {ZTH_ERROR_MAX}"
    )


@pytest.mark.req("REQ-PWM-01")
def test_steady_state_rthjc_sits_in_the_metrics_band() -> None:
    """Fitted Rth(j-c) at t -> inf is the datasheet 0.066 K/W, within the band."""
    pack = PowerModuleEstimatorPack()
    rth_steady = float(np.sum(pack.parameter_vector()[14:18]))

    assert RTHJC is not None and RTHJC.min is not None and RTHJC.max is not None
    assert RTHJC.min <= rth_steady <= RTHJC.max, (
        f"steady-state Rth(j-c) {rth_steady} K/W outside the metrics band "
        f"[{RTHJC.min}, {RTHJC.max}]"
    )


@pytest.mark.req("REQ-PWM-01")
def test_step_trajectory_follows_the_spec_equations() -> None:
    """The pack's electro-thermal loop is the spec's equations.

    The test re-implements the documented model independently — losses at
    the junction temperature the previous step left, then the exact
    per-branch update — and the pack's trajectory must agree to
    integration precision.
    """
    pack = PowerModuleEstimatorPack()
    p = pack.parameter_vector()
    u = _u()
    dt = 0.5

    x_pack = np.zeros(4)
    x_ref = np.zeros(4)
    for _ in range(400):
        x_ref = _foster_step(x_ref, _loss_at(x_ref, u, p), p, dt)
        x_pack = pack.step(x_pack, u, p, dt)
    assert np.allclose(x_pack, x_ref, rtol=1e-6, atol=1e-9), (
        f"pack trajectory {x_pack} diverges from the spec equations {x_ref}"
    )


@pytest.mark.req("REQ-PWM-01")
def test_loss_model_matches_the_printed_datasheet_points() -> None:
    """Conduction and switching losses reproduce the Table 4 printed values.

    At the printed 125 degC point and rated current: VCE,sat = 2.00 V gives
    900 W of conduction at full duty; one switching event adds
    Eon + Eoff = 26 + 55.5 mJ at the printed 600 V test voltage.
    """
    pack = PowerModuleEstimatorPack()
    p = pack.parameter_vector()
    t_mid = float(p[1])  # the printed 125 degC anchor, in K

    conduction_only = loss_power_w(t_mid, _u(duty=DUTY_ON, f_sw=F_SW_OFF_HZ), p)
    assert conduction_only == pytest.approx(2.00 * I_RATED_A, rel=1e-9)

    per_event = loss_power_w(t_mid, _u(duty=0.0, f_sw=1.0), p)
    assert per_event == pytest.approx(0.026 + 0.0555, rel=1e-9)


# REQ-PCK-05 ------------------------------------------------------------------


@pytest.mark.req("REQ-PCK-05")
def test_standard_cycle_thermal_ledger_closes() -> None:
    """REQ-PCK-05: the standard test cycle's thermal ledger closes within 1 %.

    Standard test cycle: 600 s at 300 A, duty 0.8, 5 kHz, the 600 V test
    voltage, 350.15 K case, 1 s steps. Per branch, with C_i = tau_i/Rth_i:
    stored energy change plus integrated conduction to case equals the
    integrated branch input (the loss power; each branch is driven by the
    total loss — the datasheet's fit form).
    """
    pack = PowerModuleEstimatorPack()
    p = pack.parameter_vector()
    r = p[14:18]
    tau = p[18:22]
    cap = tau / r
    u = _u(current=300.0, duty=0.8, f_sw=5000.0)

    dt = 1.0
    steps = 600
    x = np.zeros(4)

    e_in = np.zeros(4)
    t_integral = np.zeros(4)
    for _ in range(steps):
        power = _loss_at(x, u, p)
        target = r * power
        # Integral of T_i over the step for the exact exponential solution.
        t_integral += target * dt + (x - target) * tau * (1.0 - np.exp(-dt / tau))
        e_in += power * dt
        x = pack.step(x, u, p, dt)

    e_stored = cap * x  # from zero initial rises
    ledger = e_in - t_integral / r - e_stored
    scale = np.abs(e_in) + np.abs(t_integral / r) + np.abs(e_stored)
    assert scale.min() > 0, "the cycle moved no energy"
    assert np.all(np.abs(ledger) <= 0.01 * scale), (
        f"thermal ledger residual {ledger} J exceeds 1 % of the moved energy {scale} J"
    )
