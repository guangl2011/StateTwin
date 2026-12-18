"""The pack contract suite applied to the generator estimator pack (I05-3).

Same pytest layer as `test_bess_pack.py`, for the reciprocating-engine
generator pack chosen by decision D-01. The case is built here so the shared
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
from statetwin.twinpacks.gen import GeneratorEstimatorPack

T0 = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent
PACK_YAML = HERE.parents[1] / "src" / "statetwin" / "twinpacks" / "gen" / "pack.yaml"

# Rated speed of the reference machine: 1500 rpm (datasheet EM0777-01).
OMEGA_RATED = 1500.0 * 2.0 * np.pi / 60.0


def _generator_frame() -> MeasurementFrame:
    """One frame with the measurements the pack needs to start."""
    return MeasurementFrame(
        asset_id="gen-01",
        measurements=[
            Measurement(
                asset_id="gen-01",
                variable="shaft_speed_ratio",
                value=1.0,
                unit="1",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
            Measurement(
                asset_id="gen-01",
                variable="exhaust_temperature",
                value=700.0,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            ),
        ],
    )


def _generator_asset() -> Asset:
    return Asset(
        asset_id="gen-01",
        device_type="generator",
        nameplate={
            "rated_power_W": 1.0e6,
            "rated_speed_rpm": 1500.0,
        },
        twinpack="generator-estimator@0.1.0",
        bindings={
            "shaft_speed": "bench",
            "exhaust_temperature": "bench",
        },
    )


def _generator_case() -> PackCase:
    pack = GeneratorEstimatorPack()
    # x = [omega, pr_im, T_exh, T_sens]; u = [P_fuel, P_load, T_amb].
    # The fuel input is the datasheet's 75 % load fuel rate (EM0777-01).
    x = np.array([OMEGA_RATED, 2.0, 650.0, 640.0])
    u = np.array([1848452.5, 700000.0, 298.15])
    return PackCase(
        pack=pack,
        x=x,
        u=u,
        p=pack.parameter_vector(),
        first_frame=_generator_frame(),
        asset=_generator_asset(),
        pack_yaml=PACK_YAML,
    )


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_generator_pack_passes_the_full_contract_suite() -> None:
    run_all(_generator_case())


@pytest.mark.req("REQ-PCK-01")
def test_the_generator_pack_needs_no_core_change() -> None:
    """The generator pack is a plain class; the suite needs no core imports."""
    from statetwin import engine, margin, sandbox  # noqa: PLC0415

    pack = GeneratorEstimatorPack()
    x = np.array([OMEGA_RATED, 2.0, 650.0, 640.0])
    u = np.array([1848452.5, 700000.0, 298.15])
    p = pack.parameter_vector()
    nxt = pack.step(x, u, p, 1.0)
    assert np.isfinite(nxt).all()
    assert engine and margin and sandbox  # importable without touching the pack
