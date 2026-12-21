"""The pack contract suite applied to the chiller estimator pack (I08-4).

Same pytest layer as `test_power_module_pack.py`, for the 30XW-V160
chiller pack. The case is built here so the shared `pack_suite.py`
surface stays untouched; the pack runs the whole reusable suite from
I01-4.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from pack_suite import PackCase, run_all

from statetwin.contracts import Asset, Measurement, MeasurementFrame, Quality
from statetwin.twinpacks.chiller import ChillerEstimatorPack

T0 = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "chiller" / "pack.yaml"

# A full-load AHRI rating point: the measured flow-meter heat computation,
# the power meter reading and the three water probes.
X0 = np.array([0.0])
U0 = np.array([566_600.0, 99_939.0, 279.85, 302.55, 308.15])


def _chiller_frame() -> MeasurementFrame:
    """One frame with the chilled-water probe measurement the pack starts from."""
    return MeasurementFrame(
        asset_id="ch-01",
        measurements=[
            Measurement(
                asset_id="ch-01",
                variable="chilled_water_outlet_temperature",
                value=279.85,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


def _chiller_asset() -> Asset:
    return Asset(
        asset_id="ch-01",
        device_type="chiller",
        nameplate={},
        twinpack="chiller-estimator@0.1.0",
        bindings={"cooling_capacity": "flow_meter", "compressor_power": "power_meter"},
    )


def _chiller_case() -> PackCase:
    pack = ChillerEstimatorPack()
    return PackCase(
        pack=pack,
        x=X0.copy(),
        u=U0.copy(),
        p=pack.parameter_vector(),
        first_frame=_chiller_frame(),
        asset=_chiller_asset(),
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_chiller_pack_passes_the_full_contract_suite() -> None:
    run_all(_chiller_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_chiller_pack_needs_no_core_change() -> None:
    """The pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = ChillerEstimatorPack()
    nxt = pack.step(X0.copy(), U0.copy(), pack.parameter_vector(), 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
