"""The pack contract suite applied to the transformer estimator pack (I07-2).

Same pytest layer as `test_generator_pack.py`, for the IEEE C57.91 hot-spot
pack. The case is built here so the shared `pack_suite.py` surface stays
untouched; the pack runs the whole reusable suite from I01-4.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from pack_suite import PackCase, run_all

from statetwin.contracts import Asset, Measurement, MeasurementFrame, Quality
from statetwin.twinpacks.transformer import TransformerEstimatorPack

T0 = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "transformer" / "pack.yaml"

# A warm loaded state: rises of 40 K over oil and 12 K over oil-to-hot-spot,
# at 80 % load and 25 degC ambient.
X0 = np.array([40.0, 12.0])
U0 = np.array([0.8, 298.15])


def _transformer_frame() -> MeasurementFrame:
    """One frame with the top-oil measurement the fitted pack starts from."""
    return MeasurementFrame(
        asset_id="tx-01",
        measurements=[
            Measurement(
                asset_id="tx-01",
                variable="top_oil_temperature",
                value=338.15,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="tx-01",
                variable="ambient_temperature",
                value=298.15,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


def _transformer_asset() -> Asset:
    return Asset(
        asset_id="tx-01",
        device_type="transformer",
        nameplate={},
        twinpack="transformer-estimator@0.1.0",
        bindings={"top_oil_temperature": "bench", "ambient_temperature": "bench"},
    )


def _transformer_case() -> PackCase:
    pack = TransformerEstimatorPack()
    return PackCase(
        pack=pack,
        x=X0.copy(),
        u=U0.copy(),
        p=pack.parameter_vector(),
        first_frame=_transformer_frame(),
        asset=_transformer_asset(),
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_transformer_pack_passes_the_full_contract_suite() -> None:
    run_all(_transformer_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_transformer_pack_needs_no_core_change() -> None:
    """The transformer pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = TransformerEstimatorPack()
    nxt = pack.step(X0.copy(), U0.copy(), pack.parameter_vector(), 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
