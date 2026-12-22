"""Unit checks of the motor pack's model card (I08-2, REQ-PCK-06)."""

from __future__ import annotations

import pytest

from statetwin.twinpacks.motor import MotorEstimatorPack, model_card


def test_card_validates_against_the_live_pack() -> None:
    pack = MotorEstimatorPack()
    card = model_card(pack)
    card.validate_against(pack)  # raises if the card contradicts the pack


def test_card_carries_the_e1_transient_fidelity_gap() -> None:
    """The seven-node plant's transients have no published check — the
    card must state that the pack's dynamics inherit it."""
    card = model_card(MotorEstimatorPack())
    limitations = " ".join(f"{lim.title} {lim.detail}" for lim in card.known_limitations)
    assert "seven-node" in limitations
    assert "no published check" in limitations
    assert "107-node" in limitations


def test_card_carries_the_plants_labeled_assumptions() -> None:
    """The plant's stated assumptions surface in the card (I08-2 brief)."""
    card = model_card(MotorEstimatorPack())
    limitations = " ".join(f"{lim.title} {lim.detail}" for lim in card.known_limitations)
    for assumption in (
        "slot widths",
        "air-conductivity slope",
        "windage",
        "fin count",
        "bearing masses",
    ):
        assert assumption in limitations, f"the card must carry the {assumption} assumption"


@pytest.mark.req("REQ-PCK-06")
def test_card_disclaims_real_world_accuracy_and_commands() -> None:
    card = model_card(MotorEstimatorPack())
    joined = " ".join(card.does_not_claim)
    assert "real-world accuracy" in joined
    assert "E1" in joined
    assert "No commands to equipment" in joined


def test_card_records_that_estimator_and_plant_share_no_model_code() -> None:
    card = model_card(MotorEstimatorPack())
    assert "separately written" in card.model_form or "independently written" in card.model_form
