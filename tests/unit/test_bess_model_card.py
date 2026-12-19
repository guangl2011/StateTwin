"""Model card for the battery estimator pack (I03-8, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code and
the merged I03-2/I03-3/I03-4 modules — never a hand-written document that
can drift. These tests pin every card section to the module that owns it:

- identity and evidence level: `pack.info`
- parameters (value, unit, uncertainty, source verbatim): `pack.parameters()`
  (I03-3 sourced table)
- operating domain: `pack.domain()`
- known limitations and their numbers: `observability` (I03-4) recomputed
- disclaimers: BUILD_INSTRUCTIONS section 1 and 6, AGENTS.md rule 11

A card that contradicts the pack — a parameter value, a domain bound or
an evidence level that does not match — must fail validation, not ship.
"""

from __future__ import annotations

import dataclasses

import pytest

from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack
from statetwin.twinpacks.bess import observability as obs
from statetwin.twinpacks.bess.model_card import model_card


@pytest.fixture
def pack() -> BatteryEstimatorPack:
    return BatteryEstimatorPack()


@pytest.fixture
def card(pack: BatteryEstimatorPack):
    return model_card(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_loads_and_matches_pack_identity(card, pack):
    """The card names the pack it documents, with the current evidence level."""
    assert card.pack_name == pack.info.name == "battery-estimator"
    assert card.pack_version == pack.info.version
    assert card.device_type == pack.info.device_type == "battery"
    assert card.evidence_level == pack.info.evidence_level == "E1"


@pytest.mark.req("REQ-PCK-06")
def test_card_describes_intended_use_and_model_form(card):
    """Intended use and model form, stated in plain text."""
    assert "estimat" in card.intended_use.lower()
    assert "lfp" in card.intended_use.lower()
    assert "read-only" in card.intended_use.lower()
    # Model form: equivalent circuit, two thermal nodes (spec 5.1).
    assert "equivalent circuit" in card.model_form.lower()
    assert "two thermal nodes" in card.model_form.lower()


@pytest.mark.req("REQ-PCK-06")
def test_card_parameters_are_the_pack_parameters_verbatim(card, pack):
    """Every parameter entry matches the pack's sourced table exactly.

    REQ-PCK-02 requires the source cited verbatim; the card quotes the
    I03-3 table, it does not paraphrase or summarise it.
    """
    pack_parameters = pack.parameters()
    assert set(card.parameters) == set(pack_parameters)
    for name, sourced in pack_parameters.items():
        entry = card.parameters[name]
        assert entry.value == sourced.value, name
        assert entry.unit == sourced.unit, name
        assert entry.uncertainty == sourced.uncertainty, name
        assert entry.source == sourced.source, name


@pytest.mark.req("REQ-PCK-06")
def test_card_tracks_a_custom_config_too(card, pack):
    """A card built for a modified config reports that config's values."""
    custom = BatteryEstimatorPack(BatteryConfig(r0=0.0004))
    custom_card = model_card(custom)
    assert custom_card.parameters["r0"].value == 0.0004
    assert custom_card.parameters["r0"] == custom.parameters()["r0"]
    del card, pack  # the default card is not under test here


@pytest.mark.req("REQ-PCK-06")
def test_card_domain_is_the_pack_domain(card, pack):
    """The validated operating domain is the pack's own declared domain."""
    assert card.operating_domain == pack.domain()
    assert card.operating_domain.input_ranges["current"].lower == -50.0
    assert card.operating_domain.input_ranges["current"].upper == 100.0
    assert card.operating_domain.input_ranges["ambient_temperature"].lower == 233.15
    assert card.operating_domain.input_ranges["ambient_temperature"].upper == 323.15


@pytest.mark.req("REQ-PCK-06")
def test_card_limitations_carry_the_observability_findings(card, pack):
    """The weak regions from I03-4 appear with recomputed numbers.

    The card stores the numbers; the test recomputes them from the
    observability module, so the card cannot silently drift from it.
    """
    titles = " ".join(limitation.title for limitation in card.known_limitations)
    assert "flat" in titles.lower() and "lfp" in titles.lower()
    assert "steady state" in titles.lower() or "steady-state" in titles.lower()

    # Weak region 1: on a plateau-order OCV slope, SOC falls past weak.
    plateau_index = obs.response_index(
        BatteryEstimatorPack(obs.plateau_whatif_config()),
        obs._cold_start(0.5, 50.0),
        "soc",
        current_a=50.0,
        ambient_K=298.15,
    )
    assert card.soc_plateau_index == pytest.approx(plateau_index)
    assert plateau_index < obs.WEAK_INDEX

    # Weak region 2: below the threshold current the core is not
    # separately determinable from the surface at thermal steady state.
    assert card.steady_state_threshold_a == pytest.approx(obs.separation_threshold_current(pack))
    assert 0.0 < card.steady_state_threshold_a < 50.0


@pytest.mark.req("REQ-PCK-06")
def test_card_limitations_are_typed_entries_with_evidence(card):
    """Each limitation names where its finding comes from (no invented claims)."""
    assert card.known_limitations
    for limitation in card.known_limitations:
        assert dataclasses.asdict(limitation) == {
            "title": limitation.title,
            "detail": limitation.detail,
            "evidence": limitation.evidence,
        }
        assert limitation.evidence  # every limitation cites its source


@pytest.mark.req("REQ-PCK-06")
def test_card_records_the_g1_target_relaxation(card):
    """The missed provisional targets are recorded as a known gap.

    The owner relaxed the bess targets at G1 (acceptance/metrics.yaml
    comment); the card carries the missed originals and why they were
    missed, so the relaxation is visible history, not a silent edit.
    """
    titles = " ".join(limitation.title for limitation in card.known_limitations)
    assert "relaxed" in titles.lower()
    limitation = next(k for k in card.known_limitations if "relaxed" in k.title.lower())
    # The missed originals, stated with their numbers.
    assert "0.03" in limitation.detail and "2.0 K" in limitation.detail
    assert "flat-LFP" in limitation.detail
    assert limitation.evidence


@pytest.mark.req("REQ-PCK-06")
def test_card_states_what_the_pack_does_not_claim(card):
    """No ageing estimation; not proven on real equipment; E1, never real-world accuracy."""
    claims = " ".join(card.does_not_claim).lower()
    assert "ageing" in claims
    assert "real equipment" in claims or "real-world" in claims
    assert "e1" in claims


@pytest.mark.req("REQ-PCK-06")
def test_card_records_data_sources_and_licences(card):
    """The initiative rule: licences of any data set are recorded in the card."""
    assert "no external data set" in card.data_sources_and_licences.lower()


# --- Invalid input: a card contradicting the pack must fail validation ---


@pytest.mark.req("REQ-PCK-06")
def test_valid_card_passes_validation_against_the_pack(card, pack):
    card.validate_against(pack)  # must not raise


@pytest.mark.req("REQ-PCK-06")
def test_card_contradicting_a_parameter_fails_validation(card, pack):
    doctored_r0 = card.parameters["r0"].model_copy(update={"value": 0.001})
    doctored = card.model_copy(
        deep=True,
        update={"parameters": {**card.parameters, "r0": doctored_r0}},
    )
    with pytest.raises(ValueError, match="r0"):
        doctored.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_contradicting_the_domain_fails_validation(card, pack):
    widened_current = card.operating_domain.input_ranges["current"].model_copy(
        update={"upper": 150.0}
    )
    doctored_domain = card.operating_domain.model_copy(
        deep=True,
        update={
            "input_ranges": {
                "current": widened_current,
                "ambient_temperature": card.operating_domain.input_ranges["ambient_temperature"],
            }
        },
    )
    doctored = card.model_copy(deep=True, update={"operating_domain": doctored_domain})
    with pytest.raises(ValueError, match="domain"):
        doctored.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_contradicting_the_evidence_level_fails_validation(card, pack):
    doctored = card.model_copy(deep=True, update={"evidence_level": "E3"})
    with pytest.raises(ValueError, match="evidence"):
        doctored.validate_against(pack)


@pytest.mark.req("REQ-PCK-06")
def test_card_contradicting_identity_fails_validation(card, pack):
    doctored = card.model_copy(deep=True, update={"pack_version": "9.9.9"})
    with pytest.raises(ValueError, match="version"):
        doctored.validate_against(pack)
