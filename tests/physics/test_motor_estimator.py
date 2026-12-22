"""Physics checks of the motor estimator pack (I08-2, REQ-MTR-01, REQ-PCK-05).

The fidelity protocol is the owner-approved D-07 curve-fit protocol,
pinned here: the pack's two-node model, driven by the same printed Table 1
losses, is scored against the merged seven-node plant's observable winding
temperature (the conductor-length-weighted coil-sides/end-windings
average) over 90 minutes of heating from cold at the worked example's
operating point (48.8 Hz, 26.7 N*m) and 90 minutes of cooling with the
load off and the fan running, at 1 s steps and the published heat-run
ambient (295.65 K). The bounds are read live from
acceptance/metrics.yaml through the shared loader (REQ-EVL-03) — the
pack never hard-codes them.

Everything here is simulation against simulation (E1): the plant's own
transients have no published check (the thesis validated its 107-node
model, not this seven-node one), so these numbers never speak about a
real MBT112M.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.sandbox.plants.motor import MotorPlant
from statetwin.twinpacks.motor import MotorEstimatorPack, network_loss_w

ROOT = Path(__file__).resolve().parents[2]

# The D-07 protocol, as pinned (see module docstring).
FREQUENCY_HZ = 48.8
TORQUE_NM = 26.7
AMBIENT_K = 295.65
DT_S = 1.0
N_HEAT = 90 * 60
N_COOL = 90 * 60

# The thesis's Table 4(a) worked example (p. 95), printed degC, and the
# conductor-length weights (Appendix A: core length 105 mm, overhang
# 155 mm, half a turn 260 mm). The observable is the length-weighted
# average the resistance method reads.
_THESIS_COIL_SIDES_C = 94.2
_THESIS_END_WINDINGS_C = 101.4
_L_CORE_M = 0.105
_L_OV_M = 0.155
_L_AV_M = 0.260

U_HEAT = np.array([TORQUE_NM, FREQUENCY_HZ, AMBIENT_K])
U_COOL = np.array([0.0, FREQUENCY_HZ, AMBIENT_K])


def _live_motor_targets() -> dict[str, object]:
    targets = load_acceptance_targets(ROOT / "acceptance" / "metrics.yaml")
    return {t.name: t for t in targets.targets_for_pack("motor").values()}


def _protocol_series(pack: MotorEstimatorPack, plant: MotorPlant) -> tuple[np.ndarray, np.ndarray]:
    """Winding temperatures (K) from the pack and from the plant, per step."""
    u = U_HEAT
    pack_theta = np.array(pack.initial_state(_frame_at(AMBIENT_K)).mean, dtype=float)
    estimated = []
    truth = []
    for phase_steps, u_phase in ((N_HEAT, U_HEAT), (N_COOL, U_COOL)):
        u = u_phase
        for _ in range(phase_steps):
            pack_theta = pack.step(pack_theta, u, pack.parameter_vector(), DT_S)
            plant.step(
                {
                    "shaft_torque": float(u[0]),
                    "supply_frequency": float(u[1]),
                    "ambient_temperature": float(u[2]),
                },
                DT_S,
            )
            estimated.append(float(pack_theta[0]))
            truth.append(float(plant.outputs()["winding_temperature"]))
    return np.array(estimated), np.array(truth)


def _frame_at(temperature_k: float):
    from datetime import UTC, datetime, timedelta

    from statetwin.contracts import Measurement, MeasurementFrame, Quality

    t0 = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
    return MeasurementFrame(
        asset_id="motor-01",
        measurements=[
            Measurement(
                asset_id="motor-01",
                variable="winding_temperature",
                value=temperature_k,
                unit="K",
                measured_at=t0,
                received_at=t0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


@pytest.mark.req("REQ-MTR-01")
def test_two_node_fit_reproduces_the_plant_within_the_d07_gates() -> None:
    """REQ-MTR-01 as a fidelity gate (D-07): pack vs plant over the cycle."""
    pack = MotorEstimatorPack()
    plant = MotorPlant(initial_temperature_k=AMBIENT_K)
    estimated, truth = _protocol_series(pack, plant)

    error = estimated - truth
    targets = _live_motor_targets()
    rmse = float(np.sqrt(np.mean(error**2)))
    worst = float(np.max(np.abs(error)))

    assert rmse <= targets["two_node_curve_fit_rmse_k"].max, (
        f"curve-fit RMSE {rmse:.3f} K exceeds the D-07 gate"
    )
    assert worst <= targets["two_node_curve_fit_max_error_k"].max, (
        f"curve-fit worst sample {worst:.3f} K exceeds the D-07 gate"
    )


@pytest.mark.req("REQ-MTR-01")
def test_pack_steady_state_matches_the_thesis_worked_example() -> None:
    """The pack's equilibrium winding temperature within the plant's own
    published-check bound of the thesis's Table 4(a) winding average."""
    pack = MotorEstimatorPack()
    p = pack.parameter_vector()
    c_w, c_f, r_wf, r_fa = (float(v) for v in p)

    power = network_loss_w(TORQUE_NM, FREQUENCY_HZ)
    # Two-node equilibrium: all loss flows winding -> frame -> ambient.
    winding_ss_k = AMBIENT_K + power * (r_wf + r_fa)

    thesis_average_k = (
        _L_CORE_M * _THESIS_COIL_SIDES_C + _L_OV_M * _THESIS_END_WINDINGS_C
    ) / _L_AV_M + 273.15
    bound = _live_motor_targets()["steady_state_winding_temperature_error_k"].max
    assert abs(winding_ss_k - thesis_average_k) <= bound, (
        f"pack equilibrium {winding_ss_k - 273.15:.2f} degC is not within "
        f"{bound} K of the thesis worked example {thesis_average_k - 273.15:.2f} degC"
    )


@pytest.mark.req("REQ-PCK-05")
def test_energy_ledger_closes_over_the_standard_cycle() -> None:
    """REQ-PCK-05: the pack's ledger over its standard test cycle — the
    three accounts (in, stored, out) come from three different formulas."""
    pack = MotorEstimatorPack()
    p = pack.parameter_vector()

    theta = np.array(pack.initial_state(_frame_at(AMBIENT_K)).mean, dtype=float)
    energy_in_j = 0.0
    energy_stored_j = 0.0
    energy_out_j = 0.0
    for phase_steps, u_phase in ((N_HEAT, U_HEAT), (N_COOL, U_COOL)):
        for _ in range(phase_steps):
            theta_next = pack.step(theta, u_phase, p, DT_S)
            power = network_loss_w(float(u_phase[0]), float(u_phase[1]))
            stored, out = pack.energy_ledger(theta, theta_next, u_phase, p, DT_S)
            energy_in_j += power * DT_S
            energy_stored_j += stored
            energy_out_j += out
            theta = theta_next

    closure = abs(energy_in_j - energy_stored_j - energy_out_j) / energy_in_j
    assert closure <= _live_motor_targets()["energy_balance_closure_ratio"].max


@pytest.mark.req("REQ-PCK-05")
def test_stored_energy_endpoints_close_the_ledger() -> None:
    """The same closure with stored energy taken from endpoint temperatures."""
    pack = MotorEstimatorPack()
    p = pack.parameter_vector()
    c_w, c_f = float(p[0]), float(p[1])

    theta = np.array(pack.initial_state(_frame_at(AMBIENT_K)).mean, dtype=float)
    energy_in_j = 0.0
    energy_out_j = 0.0
    for phase_steps, u_phase in ((N_HEAT, U_HEAT), (N_COOL, U_COOL)):
        for _ in range(phase_steps):
            theta_next = pack.step(theta, u_phase, p, DT_S)
            power = network_loss_w(float(u_phase[0]), float(u_phase[1]))
            _, out = pack.energy_ledger(theta, theta_next, u_phase, p, DT_S)
            energy_in_j += power * DT_S
            energy_out_j += out
            theta = theta_next

    stored_total = c_w * (theta[0] - AMBIENT_K) + c_f * (theta[1] - AMBIENT_K)
    closure = abs(energy_in_j - stored_total - energy_out_j) / energy_in_j
    assert closure <= _live_motor_targets()["energy_balance_closure_ratio"].max


@pytest.mark.req("REQ-PCK-04")
def test_step_rejects_points_outside_the_measured_envelope() -> None:
    """Requests outside Table 1's measured envelope are errors, not
    extrapolations — the same envelope the plant validates."""
    pack = MotorEstimatorPack()
    p = pack.parameter_vector()
    theta = np.array([300.0, 300.0])
    for u_bad in (
        np.array([27.0, 48.8, 295.65]),  # beyond the measured torque
        np.array([26.7, 10.0, 295.65]),  # below the measured band
        np.array([26.7, 80.0, 295.65]),  # the unloaded high-speed corner
        np.array([float("nan"), 48.8, 295.65]),
    ):
        with pytest.raises(ValueError):
            pack.step(theta, u_bad, p, 1.0)


@pytest.mark.req("REQ-MTR-01")
def test_hotter_load_gives_a_hotter_equilibrium() -> None:
    """Direction of effects: more torque, more loss, warmer equilibrium."""
    warm = network_loss_w(26.7, 48.8)
    cool = network_loss_w(0.0, 48.8)
    assert warm > cool


@pytest.mark.req("REQ-MTR-01")
def test_cooling_phase_does_not_heat() -> None:
    """Direction of effects: with the load off the winding falls or holds."""
    pack = MotorEstimatorPack()
    p = pack.parameter_vector()
    theta = np.array([380.0, 340.0])
    previous = float(theta[0])
    for _ in range(600):
        theta = pack.step(theta, U_COOL, p, 1.0)
        assert float(theta[0]) <= previous + 1e-9
        previous = float(theta[0])
