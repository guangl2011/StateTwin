"""A physical floor applies only to the states a pack declares it for.

The holdout used to clamp every state of every pack to zero, in the evaluation
only. That silently altered the battery (its polarisation voltage is negative
while charging) and scored code that never ships.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.engine import pack_callables
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.transformer import TransformerEstimatorPack

AMBIENT_K = 298.15


@pytest.mark.req("REQ-ENG-01")
def test_battery_polarisation_stays_negative_while_charging():
    pack = BatteryEstimatorPack()
    predict, _ = pack_callables(pack, pack.parameter_vector())
    x = np.array([0.5, -0.05, AMBIENT_K, AMBIENT_K])
    u = np.array([-40.0, AMBIENT_K])
    after = predict(x, u, 1.0)
    assert after[1] < 0.0
    np.testing.assert_array_equal(after, pack.step(x, u, pack.parameter_vector(), 1.0))


@pytest.mark.req("REQ-ENG-01")
def test_a_filter_probe_just_below_a_declared_floor_is_evaluated_at_the_floor():
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    predict, _ = pack_callables(pack, p)
    u = np.array([0.0, AMBIENT_K])
    np.testing.assert_array_equal(
        predict(np.array([10.0, -2.0]), u, 1.0), pack.step(np.array([10.0, 0.0]), u, p, 1.0)
    )


@pytest.mark.req("REQ-ENG-01")
def test_a_grossly_negative_rise_still_reaches_the_pack_guard():
    pack = TransformerEstimatorPack()
    predict, _ = pack_callables(pack, pack.parameter_vector())
    with pytest.raises(ValueError, match="non-negative"):
        predict(np.array([10.0, -50.0]), np.array([0.5, AMBIENT_K]), 1.0)
