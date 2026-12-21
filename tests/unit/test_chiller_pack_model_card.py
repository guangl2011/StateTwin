"""Model card checks for the chiller estimator pack (I08-4, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code; the
card must carry the standard no-real-world-accuracy clause, the plant's
labeled assumptions its tested range rests on, and the D-08 pinning
decision — and must not contradict the live pack.
"""

from __future__ import annotations

import pytest

from statetwin.twinpacks.chiller import ChillerEstimatorPack, model_card


@pytest.fixture(name="pack")
def _pack() -> ChillerEstimatorPack:
    return ChillerEstimatorPack()


@pytest.fixture(name="card")
def _card(pack: ChillerEstimatorPack):
    return model_card(pack)


@pytest.mark.req("REQ-PCK-06")
def test_the_card_agrees_with_the_live_pack(pack: ChillerEstimatorPack, card) -> None:
    card.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_a_stale_card_is_an_error(pack: ChillerEstimatorPack, card) -> None:
    """A card that disagrees with the pack raises instead of drifting."""
    stale = card.model_copy(update={"pack_version": "0.0.1"})
    with pytest.raises(ValueError, match="contradicts the pack"):
        stale.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_the_card_carries_the_no_real_world_accuracy_clause(card) -> None:
    joined = " ".join(card.does_not_claim).lower()
    assert "real-world accuracy" in joined or "real world accuracy" in joined
    assert "simulation" in joined
    assert card.evidence_level.value == "E1"


@pytest.mark.req("REQ-PCK-06")
def test_the_card_carries_the_plants_labeled_assumptions(card) -> None:
    """The tested range rests on the plant's labeled assumptions; the card
    must state them as assumptions (AGENTS.md rule 5), with the D-08
    pinning decision."""
    text = (card.simulator_assumptions + " " + card.model_form).lower()
    for assumption in (
        "3.0",  # evaporator design approach (K)
        "4.0",  # condenser design approach (K)
        "9 kw/m2",  # evaporator design heat flux
        "15 kw/m2",  # condenser design heat flux
        "60 s",  # water residence times
        "90 days",  # fouling time constant
        "0.000176",  # TEMA fouled-service asymptote, m2*K/W
    ):
        assert assumption in text, (
            f"the card must carry the plant's labeled assumption: {assumption}"
        )
    assert "pinned" in card.efficiency_curve_note.lower()


@pytest.mark.req("REQ-PCK-06")
def test_the_card_states_the_known_limitations(card) -> None:
    titles = " ".join(limitation.title.lower() for limitation in card.known_limitations)
    assert "clean evaporator" in titles
    assert (
        "extrapolat" in " ".join(limitation.title.lower() for limitation in card.known_limitations)
        or "extrapolated" in " ".join(card.does_not_claim).lower()
    )
