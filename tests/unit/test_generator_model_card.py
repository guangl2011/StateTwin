"""Model card for the generator estimator pack (I05-3, REQ-PCK-06).

The card is a typed object built from the pack's own code — never a
hand-written document that can drift. These tests pin every card section to
the module that owns it, mirroring `test_bess_model_card.py`.

The card also carries the REQ-GEN-01 steady-state tolerance: the physics
tests read it from the card, so the stated tolerance and the tested tolerance
are the same number.
"""

from __future__ import annotations

import pytest

from statetwin.twinpacks.gen import GeneratorEstimatorPack, model_card


@pytest.fixture
def pack() -> GeneratorEstimatorPack:
    return GeneratorEstimatorPack()


@pytest.fixture
def card(pack: GeneratorEstimatorPack):
    return model_card(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_loads_and_matches_pack_identity(card, pack):
    """The card names the pack it documents, with the current evidence level."""
    assert card.pack_name == pack.info.name == "generator-estimator"
    assert card.pack_version == pack.info.version
    assert card.device_type == pack.info.device_type == "generator"
    assert card.evidence_level == pack.info.evidence_level == "E1"


@pytest.mark.req("REQ-PCK-06")
def test_card_describes_intended_use_and_model_form(card):
    """Intended use and model form, stated in plain text."""
    assert "estimat" in card.intended_use.lower()
    assert "reciprocating" in card.intended_use.lower()
    assert "read-only" in card.intended_use.lower()
    # The spec 5.1 main equation for the reciprocating engine.
    assert "j*w*dw/dt = p_engine - p_load" in card.model_form.lower()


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
        update={"steady_state_tolerance_w": card.steady_state_tolerance_w + 1.0}
    )
    with pytest.raises(ValueError, match="model card contradicts the pack"):
        drifted.validate_against(pack)


@pytest.mark.req("REQ-GEN-01")
def test_the_card_states_the_steady_state_tolerance_against_the_cited_points(card, pack):
    """REQ-GEN-01: the tolerance lives in the card, tied to the cited datasheet."""
    assert card.steady_state_tolerance_w == 0.025 * pack.parameter_vector()[3]
    assert "EM0777-01" in card.data_sources_and_licences
    assert "ISO 8528-5" in card.data_sources_and_licences


@pytest.mark.req("REQ-GEN-03")
def test_the_card_states_the_reciprocating_provenance_interpretation(card):
    """The card records that REQ-GEN-03 is applied as provenance intent."""
    assert "compressor map" in card.reciprocating_provenance_note.lower()
    assert "REQ-GEN-03" in card.reciprocating_provenance_note


@pytest.mark.req("REQ-PCK-06")
def test_the_card_lists_known_limitations_and_disclaims_real_world_accuracy(card):
    """Weaknesses and the E1 evidence ceiling are stated, not buried."""
    assert len(card.known_limitations) >= 3
    assert any("governor" in k.title.lower() for k in card.known_limitations)
    assert any("real" in claim.lower() for claim in card.does_not_claim)


@pytest.mark.req("REQ-PCK-06")
def test_card_records_how_the_engine_targets_score(card):
    """The ISO 8528-5 rows score unmeasured, and the card says why.

    The owner-applied engine targets are plant-class limits (D-01); the
    pack has no governor or AVR model, so the holdout reports them
    unmeasured. The card states that reading so the gate review gets it
    from the pack, not from archaeology.
    """
    titles = " ".join(k.title.lower() for k in card.known_limitations)
    assert "iso 8528-5" in titles
    limitation = next(k for k in card.known_limitations if "iso 8528-5" in k.title.lower())
    assert "unmeasured" in limitation.detail
    # The stale pre-targets framing is gone: the owner has applied targets.
    assert not any("yet (d-05)" in k.title.lower() for k in card.known_limitations)
