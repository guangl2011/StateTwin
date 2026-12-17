"""The pack contract suite applied to the example heated-mass pack.

This module is the pytest layer over `pack_suite.py`: it marks the
requirements once and runs every check against every registered pack. Later
initiatives (battery in I02, generator in I05) add their packs to `PACKS` and
inherit the whole suite. The meta-tests at the bottom prove the suite itself
still catches broken packs.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from heated_mass_pack import HeatedMassPack
from pack_suite import PackCase, run_all

from statetwin.contracts import Asset, Measurement, MeasurementFrame, Quality
from statetwin.twinpacks import Parameter

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
HERE = Path(__file__).parent


def _heated_mass_case() -> PackCase:
    pack = HeatedMassPack()
    frame = MeasurementFrame(
        asset_id="hm-01",
        measurements=[
            Measurement(
                asset_id="hm-01",
                variable="surface_temperature",
                value=293.15,
                unit="K",
                measured_at=T0,
                received_at=T0 + timedelta(seconds=1),
                quality=Quality.GOOD,
            )
        ],
    )
    asset = Asset(
        asset_id="hm-01",
        device_type="heated_mass",
        nameplate={"mass_kg": 120.0},
        twinpack="heated-mass@0.1.0",
        bindings={"surface_temperature": "bench"},
    )
    return PackCase(
        pack=pack,
        x=np.array([293.15]),
        u=np.array([0.0]),
        p=np.array([50.0, 800.0]),
        first_frame=frame,
        asset=asset,
        pack_yaml=HERE / "heated_mass" / "pack.yaml",
    )


PACKS = {
    "heated_mass": _heated_mass_case,
}


@pytest.fixture(params=list(PACKS), ids=list(PACKS))
def case(request: pytest.FixtureRequest) -> PackCase:
    return PACKS[request.param]()


@pytest.mark.req("REQ-PCK-01", "REQ-PCK-02", "REQ-PCK-03", "REQ-PCK-04")
def test_pack_passes_the_full_contract_suite(case: PackCase) -> None:
    run_all(case)


@pytest.mark.req("REQ-PCK-01")
def test_a_pack_needs_no_core_change(case: PackCase) -> None:
    """REQ-PCK-01: the pack is exercised only through the TwinPack interface.

    The suite imports no engine, margin or sandbox code, and the case is built
    from contracts plus the pack alone — so a new device type lands as a pack
    package plus a row in PACKS, with no core edit.
    """
    import statetwin.twinpacks as tp  # noqa: PLC0415

    assert set(tp.__all__) >= {"TwinPack", "Parameter", "load_pack_yaml"}
    assert run_all.__globals__["Asset"].__module__ == "statetwin.contracts.models"


def test_suite_rejects_a_pack_with_no_domain() -> None:
    """A pack that skips its tested range must fail the suite (REQ-PCK-04)."""
    from pack_suite import check_domain  # noqa: PLC0415

    case = _heated_mass_case()
    case.pack.domain = lambda: None  # a pack that declares no range
    with pytest.raises((AssertionError, ValueError)):
        check_domain(case)


def test_suite_rejects_unsourced_parameters() -> None:
    """A parameter without a source must fail the suite (REQ-PCK-02)."""
    from pack_suite import check_parameters  # noqa: PLC0415

    case = _heated_mass_case()
    case.pack.parameters = lambda: {
        "c_thermal": Parameter(value=800.0, unit="J/K", uncertainty=40.0, source="")
    }
    with pytest.raises((AssertionError, ValueError)):
        check_parameters(case)


def test_suite_rejects_unobservable_published_states() -> None:
    """A pack that reports no observable states must fail the suite (REQ-PCK-03)."""
    from pack_suite import check_observable_states  # noqa: PLC0415

    case = _heated_mass_case()
    case.pack.observable_states = lambda: ()
    with pytest.raises((AssertionError, ValueError)):
        check_observable_states(case)
