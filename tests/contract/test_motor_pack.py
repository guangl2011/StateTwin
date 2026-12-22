"""The pack contract suite applied to the motor estimator pack (I08-2).

Same pytest layer as `test_power_module_pack.py`, for the MBT112M
two-node winding-temperature pack. The case is built here so the shared
`pack_suite.py` surface stays untouched; the pack runs the whole reusable
suite from I01-4.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from pack_suite import PackCase, run_all

from statetwin.contracts import Asset, Measurement, MeasurementFrame, Quality
from statetwin.twinpacks.motor import MotorEstimatorPack

T0 = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "motor" / "pack.yaml"

# A warm operating point: the worked example's load (48.8 Hz, 26.7 N*m)
# with both nodes partway up a heat run.
X0 = np.array([350.0, 320.0])
U0 = np.array([26.7, 48.8, 295.65])


def _motor_frame() -> MeasurementFrame:
    """One frame with the two sensor channels the pack starts from."""
    return MeasurementFrame(
        asset_id="motor-01",
        measurements=[
            Measurement(
                asset_id="motor-01",
                variable="winding_temperature",
                value=350.0,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="motor-01",
                variable="frame_temperature",
                value=320.0,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


def _motor_asset() -> Asset:
    return Asset(
        asset_id="motor-01",
        device_type="motor",
        nameplate={},
        twinpack="motor-estimator@0.1.0",
        bindings={
            "winding_temperature": "bench",
            "frame_temperature": "bench",
            "shaft_torque": "bench",
            "supply_frequency": "bench",
        },
    )


def _motor_case() -> PackCase:
    pack = MotorEstimatorPack()
    return PackCase(
        pack=pack,
        x=X0.copy(),
        u=U0.copy(),
        p=pack.parameter_vector(),
        first_frame=_motor_frame(),
        asset=_motor_asset(),
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_motor_pack_passes_the_full_contract_suite() -> None:
    run_all(_motor_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_motor_pack_needs_no_core_change() -> None:
    """The pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = MotorEstimatorPack()
    nxt = pack.step(X0.copy(), U0.copy(), pack.parameter_vector(), 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
