"""Model card checks for the power-module estimator pack (I07-4).

REQ-PCK-06: the card is built from the pack's own code, validates against
it, and carries the acceptance targets exactly as
acceptance/metrics.yaml states them (read live, never hard-coded).
REQ-PWM-03: the card states that the pack is for supervision and not for
fast device protection.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack, model_card

METRICS = Path(__file__).parents[2] / "acceptance" / "metrics.yaml"


@pytest.fixture(name="card")
def _card():
    pack = PowerModuleEstimatorPack()
    return model_card(pack), pack


def _power_module_targets() -> dict:
    return load_acceptance_targets(METRICS).targets_for_pack("power_module")


@pytest.mark.req("REQ-PCK-06")
def test_the_card_validates_against_its_pack(card) -> None:
    """No contradiction between the card and the live pack."""
    built, pack = card
    built.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_the_card_carries_the_d05_targets_from_the_metrics_file(card) -> None:
    """Every D-05 bound the card states equals the metrics file's value."""
    built, _pack = card
    targets = _power_module_targets()
    assert built.junction_temperature_max_c == targets["junction_temperature_max_c"].max
    assert built.zth_curve_relative_error_max == targets["zth_curve_relative_error"].max
    assert built.steady_state_rthjc_min_k_per_w == targets["steady_state_rthjc_k_per_w"].min
    assert built.steady_state_rthjc_max_k_per_w == targets["steady_state_rthjc_k_per_w"].max
    assert built.thermal_cycle_count_mismatch_max == targets["thermal_cycle_count_mismatch"].max


@pytest.mark.req("REQ-PCK-06")
def test_the_card_states_the_e1_evidence_ceiling(card) -> None:
    """Simulation-only evidence, never described as real-world accuracy."""
    built, _pack = card
    assert built.evidence_level == "E1"
    assert any("real" in claim.lower() for claim in built.does_not_claim)


@pytest.mark.req("REQ-PWM-03")
def test_the_card_states_supervision_only(card) -> None:
    """The pack is for supervision, not fast device protection (REQ-PWM-03)."""
    built, _pack = card
    supervision_note = built.protection_note.lower()
    assert "supervision" in supervision_note
    assert "protection" in supervision_note
    assert "not" in supervision_note
    assert any("protection" in claim.lower() for claim in built.does_not_claim)


@pytest.mark.req("REQ-PWM-02")
def test_the_card_names_the_rainflow_reference(card) -> None:
    """The cycle-counting method and its published reference are stated."""
    built, _pack = card
    assert "E1049" in built.rainflow_reference
    assert "5.4.4" in built.rainflow_reference


@pytest.mark.req("REQ-PCK-02")
def test_the_card_states_the_datasheet_revision(card) -> None:
    """The revision the parameter table cites, and the D-05 v2.00 note."""
    built, _pack = card
    assert "1.10" in built.datasheet_citation
    assert "v2.00" in built.datasheet_citation
