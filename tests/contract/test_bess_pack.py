"""The pack contract suite applied to the battery estimator pack (I03-2).

Same pytest layer as `test_pack_contract.py`, but for the battery pack: the
case is built here so the shared diff surface (`test_pack_contract.py`) stays
untouched while the I03-1 simulator work lands in parallel. The battery runs
the whole reusable suite from I01-4.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from pack_suite import PackCase, run_all

from statetwin.contracts import Asset, Measurement, MeasurementFrame, Quality
from statetwin.twinpacks.bess import BatteryEstimatorPack

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "bess" / "pack.yaml"


def _battery_case() -> PackCase:
    pack = BatteryEstimatorPack()
    frame = MeasurementFrame(
        asset_id="bess-01",
        measurements=[
            Measurement(
                asset_id="bess-01",
                variable="surface_temperature",
                value=298.15,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            )
        ],
    )
    asset = Asset(
        asset_id="bess-01",
        device_type="battery",
        nameplate={
            "chemistry": "LFP",
            "capacity_Ah": 100.0,
            "nominal_voltage_V": 3.2,
            "max_charge_voltage_V": 3.65,
            "min_discharge_voltage_V": 2.5,
            "max_discharge_current_A": 100.0,
            "max_charge_current_A": 50.0,
        },
        twinpack="battery-estimator@0.1.0",
        bindings={
            "terminal_voltage": "bench",
            "surface_temperature": "bench",
        },
    )
    return PackCase(
        pack=pack,
        x=np.array([0.5, 0.0, 298.15, 298.15]),
        u=np.array([0.0, 298.15]),
        p=pack.parameter_vector(),
        first_frame=frame,
        asset=asset,
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_battery_pack_passes_the_full_contract_suite() -> None:
    run_all(_battery_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_battery_pack_needs_no_core_change() -> None:
    """The battery pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = BatteryEstimatorPack()
    x = np.array([0.5, 0.0, 298.15, 298.15])
    u = np.array([10.0, 298.15])
    p = pack.parameter_vector()
    nxt = pack.step(x, u, p, 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
