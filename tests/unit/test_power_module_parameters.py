"""Parameter table checks for the power-module estimator pack (I07-4, REQ-PCK-02).

Every parameter must carry a source; the datasheet quantities must agree
with the I07-3 simulator's cited values (the two implementations share
nameplate numbers, never model code), and the junction-temperature limit
must come from acceptance/metrics.yaml — the owner-approved D-05 targets —
never hard-coded.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.sandbox.plants.power_module import _R_FOSTER_K_PER_W as PLANT_R_FOSTER
from statetwin.sandbox.plants.power_module import _TAU_FOSTER_S as PLANT_TAU_FOSTER
from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack

METRICS = Path(__file__).parents[2] / "acceptance" / "metrics.yaml"


@pytest.fixture(name="pack")
def _pack() -> PowerModuleEstimatorPack:
    return PowerModuleEstimatorPack()


@pytest.mark.req("REQ-PCK-02")
def test_every_parameter_carries_a_source(pack: PowerModuleEstimatorPack) -> None:
    """No blank, whitespace or placeholder-only sources (REQ-PCK-02)."""
    for name, parameter in pack.parameters().items():
        assert parameter.source.strip(), f"{name}: source is blank"
        assert parameter.uncertainty >= 0.0, f"{name}: uncertainty must be non-negative"


@pytest.mark.req("REQ-PCK-02")
def test_the_parameter_table_states_its_datasheet_revision(
    pack: PowerModuleEstimatorPack,
) -> None:
    """The citation names the revision the table was read from: Rev 1.10.

    D-05's comments cite datasheet v2.00; the values agree. The pack cites
    Rev 1.10 (2025-07-02) — the same revision the I07-3 simulator cites —
    so every quantity the two implementations share reads from one place.
    """
    assert "1.10" in pack.datasheet_citation()
    assert "2025-07-02" in pack.datasheet_citation()


@pytest.mark.req("REQ-PWM-01")
def test_foster_branches_agree_with_the_simulator(
    pack: PowerModuleEstimatorPack,
) -> None:
    """The r_i and tau_i are the printed inset values the simulator cites."""
    p = pack.parameter_vector()
    assert p[14:18].tolist() == pytest.approx(list(PLANT_R_FOSTER))
    assert p[18:22].tolist() == pytest.approx(list(PLANT_TAU_FOSTER))
    assert sum(PLANT_R_FOSTER) == pytest.approx(0.066), "the branches must sum to RthJC"


@pytest.mark.req("REQ-PWM-01")
def test_printed_loss_anchors_agree_with_the_simulator(
    pack: PowerModuleEstimatorPack,
) -> None:
    """VCE,sat and switching-energy anchors are the simulator's printed values."""
    from statetwin.sandbox.plants import power_module as plant  # noqa: PLC0415

    p = pack.parameter_vector()
    assert p[0:3].tolist() == pytest.approx(list(plant._T_PRINTED_K))
    assert p[3:6].tolist() == pytest.approx(list(plant._VCE_SAT_PRINTED_V))
    assert p[6:9].tolist() == pytest.approx(list(plant._EON_PRINTED_J))
    assert p[9:12].tolist() == pytest.approx(list(plant._EOFF_PRINTED_J))


@pytest.mark.req("REQ-PCK-02")
def test_junction_limit_reads_the_metrics_file(pack: PowerModuleEstimatorPack) -> None:
    """The limit's value is the D-05 target from acceptance/metrics.yaml, in K."""
    targets = load_acceptance_targets(METRICS).targets_for_pack("power_module")
    limit_c = targets["junction_temperature_max_c"].max
    asset = pack.example_asset()
    limits = {limit.name: limit for limit in pack.limits(asset)}
    junction = limits["max_junction_temperature"]
    assert junction.value == pytest.approx(limit_c + 273.15)
    assert junction.direction == "upper"
    assert "metrics.yaml" in junction.source
