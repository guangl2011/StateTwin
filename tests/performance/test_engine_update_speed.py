"""Performance: one battery update in under 50 ms at p95 (REQ-ENG-10, I04-6).

The requirement is stated on the CI machine; this sandbox is CI-class (the
I03-7 REQ-SBX-09 performance test was measured on one and states the same
premise). The test drives one battery estimator through full filter steps —
predict and update, the whole per-asset update cycle the service would run —
and asserts the 95th percentile of the per-step wall time, printing the
measured number in its output so a run reports its own figure:

    REQ-ENG-10: one battery update took 0.31 ms at p95 (budget 50 ms)
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from statetwin.engine.ukf import UnscentedKalmanFilter, pack_callables
from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

X0 = np.array([0.5, 0.0, 298.15, 298.15])
U = np.array([10.0, 298.15])  # 10 A discharge, ambient 298.15 K
DT = 1.0

WARMUP_STEPS = 50
TIMED_STEPS = 300

# REQ-ENG-10: one update of one battery asset under 50 ms at p95.
BUDGET_S = 0.050

# assumption: no sourced sensor specification exists yet; the same
# one-sigma orders of magnitude as the I04-1 engine tests.
VOLTAGE_STD = 0.02  # V
TEMPERATURE_STD = 0.5  # K


@pytest.mark.req("REQ-ENG-10")
def test_one_battery_update_takes_under_50_ms_at_p95(
    capsys: pytest.CaptureFixture,
) -> None:
    """The p95 of one battery filter step stays far under the 50 ms budget."""
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    predict, measure = pack_callables(pack, pack.parameter_vector(), sensor_channels=[0, 1])
    f = UnscentedKalmanFilter(
        names=["soc", "V1", "Tc", "Ts"],
        initial_mean=X0.copy(),
        initial_cov=0.01 * np.eye(4),
        process_noise=np.diag([1e-6**2, 1e-3**2, 1e-3**2, 1e-2**2]),
        measurement_noise=np.diag([VOLTAGE_STD**2, TEMPERATURE_STD**2]),
        predict=predict,
        measure=measure,
    )
    rng = np.random.default_rng(0)
    p = pack.parameter_vector()

    def one_measurement() -> np.ndarray:
        y = pack.measure(X0, U, p)[:2]
        return y + np.array([VOLTAGE_STD, TEMPERATURE_STD]) * rng.standard_normal(2)

    for _ in range(WARMUP_STEPS):
        f.step(U, DT, one_measurement())

    durations_s = np.empty(TIMED_STEPS)
    for i in range(TIMED_STEPS):
        y = one_measurement()
        start = time.perf_counter()
        f.step(U, DT, y)
        durations_s[i] = time.perf_counter() - start

    p95_s = float(np.percentile(durations_s, 95))
    print(
        f"\nREQ-ENG-10: one battery update took {p95_s * 1e3:.2f} ms at p95 "
        f"(budget {BUDGET_S * 1e3:.0f} ms)"
    )
    assert p95_s < BUDGET_S, (
        f"one battery update took {p95_s * 1e3:.2f} ms at p95; "
        f"REQ-ENG-10 allows under {BUDGET_S * 1e3:.0f} ms"
    )
