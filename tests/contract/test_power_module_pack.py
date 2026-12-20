"""The pack contract suite applied to the power-module estimator pack (I07-4).

Same pytest layer as `test_transformer_pack.py`, for the FF450R12ME4
junction-temperature pack. The case is built here so the shared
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
from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack

T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "powermodule" / "pack.yaml"

# A warm operating point: moderate loss at the datasheet's test voltage,
# case temperature measured by the pack's sensor.
X0 = np.array([0.5, 0.5, 0.5, 0.5])
U0 = np.array([300.0, 0.8, 5000.0, 600.0, 350.15])


def _power_module_frame() -> MeasurementFrame:
    """One frame with the case-temperature measurement the pack starts from."""
    return MeasurementFrame(
        asset_id="pm-01",
        measurements=[
            Measurement(
                asset_id="pm-01",
                variable="case_temperature",
                value=350.15,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


def _power_module_asset() -> Asset:
    return Asset(
        asset_id="pm-01",
        device_type="power_module",
        nameplate={},
        twinpack="power-module-estimator@0.1.0",
        bindings={"case_temperature": "bench", "collector_current": "bench"},
    )


def _power_module_case() -> PackCase:
    pack = PowerModuleEstimatorPack()
    return PackCase(
        pack=pack,
        x=X0.copy(),
        u=U0.copy(),
        p=pack.parameter_vector(),
        first_frame=_power_module_frame(),
        asset=_power_module_asset(),
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_power_module_pack_passes_the_full_contract_suite() -> None:
    run_all(_power_module_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_power_module_pack_needs_no_core_change() -> None:
    """The pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = PowerModuleEstimatorPack()
    nxt = pack.step(X0.copy(), U0.copy(), pack.parameter_vector(), 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
