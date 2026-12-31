"""Battery charge balance, checked by plain arithmetic.

These tests deliberately do not reuse the model's formula. The earlier
closed-form test copied the model's own expression, including its error, so a
charge rate 3600 times too small passed the suite.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack

AMBIENT_K = 298.15


def _soc_after(current_a: float, seconds: int, soc0: float) -> float:
    """State of charge of a 100 Ah cell after a constant current."""
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    x = np.array([soc0, 0.0, AMBIENT_K, AMBIENT_K])
    for _ in range(seconds):
        x = pack.step(x, np.array([current_a, AMBIENT_K]), pack.parameter_vector(), 1.0)
    return float(x[0])


@pytest.mark.req("REQ-PCK-05")
def test_half_an_hour_at_one_c_uses_half_the_charge():
    # 100 A for 0.5 h is 50 Ah: half of a 100 Ah cell.
    assert _soc_after(100.0, 1800, soc0=0.9) == pytest.approx(0.4, abs=1e-6)


@pytest.mark.req("REQ-PCK-05")
def test_an_hour_of_charging_at_half_c_adds_half_the_charge():
    assert _soc_after(-50.0, 3600, soc0=0.2) == pytest.approx(0.7, abs=1e-6)
