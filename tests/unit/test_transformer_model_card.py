"""Model card for the transformer estimator pack (I07-2, REQ-PCK-06).

The card is a typed object built from the pack's own code — never a
hand-written document that can drift, mirroring the battery and generator
packs' cards. These tests pin every card section to the module that owns it.

The card also carries the acceptance/metrics.yaml transformer target
(`hot_spot_temperature_rmse_k <= 3.0`): the holdout wiring (I07-8) reads it
from here, so the stated target and the scored target are the same number —
the same pattern as the generator card's REQ-GEN-01 tolerance.

Evidence level E1: validated in simulation against a cited worked example
only (AGENTS.md rule 11).
"""

from __future__ import annotations

import pytest

from statetwin.twinpacks.transformer import TransformerEstimatorPack, model_card


@pytest.fixture
def pack() -> TransformerEstimatorPack:
    return TransformerEstimatorPack()


@pytest.fixture
def card(pack: TransformerEstimatorPack):
    return model_card(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_loads_and_matches_pack_identity(card, pack):
    """The card names the pack it documents, with the current evidence level."""
    assert card.pack_name == pack.info.name == "transformer-estimator"
    assert card.pack_version == pack.info.version
    assert card.device_type == pack.info.device_type == "transformer"
    assert card.evidence_level == pack.info.evidence_level == "E1"


@pytest.mark.req("REQ-PCK-06")
def test_card_describes_intended_use_and_model_form(card):
    """Intended use and model form, stated in plain text."""
    assert "estimat" in card.intended_use.lower()
    assert "transformer" in card.intended_use.lower()
    assert "read-only" in card.intended_use.lower()
    # The spec 5.1 transformer equations, in their IEEE C57.91 form.
    assert "c57.91" in card.model_form.lower()
    assert "hot_spot" in card.model_form.lower()


@pytest.mark.req("REQ-PCK-06")
def test_card_parameters_are_the_pack_parameters_verbatim(card, pack):
    """Every parameter entry matches the pack's sourced table exactly."""
    pack_parameters = pack.parameters()
    assert set(card.parameters) == set(pack_parameters)
    for name, sourced in pack_parameters.items():
        entry = card.parameters[name]
        assert entry.value == sourced.value, name
        assert entry.unit == sourced.unit, name
        assert entry.uncertainty == sourced.uncertainty, name
        assert entry.source == sourced.source, name


@pytest.mark.req("REQ-PCK-06")
def test_card_tracks_the_operating_domain(card, pack):
    """The card's domain is the pack's declared tested range."""
    assert card.operating_domain == pack.domain()


@pytest.mark.req("REQ-PCK-06")
def test_card_contradicting_the_pack_fails_validation(card, pack):
    """A card that disagrees with the pack must raise, not ship."""
    drifted = card.model_copy(
        update={"hot_spot_temperature_target_k": card.hot_spot_temperature_target_k + 1.0}
    )
    with pytest.raises(ValueError, match="model card contradicts the pack"):
        drifted.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_the_card_lists_known_limitations_and_disclaims_real_world_accuracy(card):
    """Weaknesses and the E1 evidence ceiling are stated, not buried."""
    assert len(card.known_limitations) >= 2
    assert any("real" in claim.lower() for claim in card.does_not_claim)


@pytest.mark.req("REQ-TRF-01")
def test_the_card_carries_the_hot_spot_target_from_metrics_yaml(card):
    """The card states the acceptance target, read from the metrics file."""
    assert card.hot_spot_temperature_target_k == 3.0
    assert "C57.91" in card.data_sources_and_licences


@pytest.mark.req("REQ-TRF-02")
def test_the_card_records_the_sensorless_variant(card):
    """The card states what changes when the top-oil sensor is absent."""
    assert "top-oil" in card.sensorless_note.lower()
    assert "wider" in card.sensorless_note.lower()


@pytest.mark.req("REQ-TRF-03")
def test_the_card_states_the_overload_limit_interpretation(card):
    """The card names the three limits the capability solver enforces."""
    assert "hot-spot" in card.overload_limits_note.lower()
    assert "top-oil" in card.overload_limits_note.lower()
    assert "current" in card.overload_limits_note.lower()
