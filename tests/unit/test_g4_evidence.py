"""The G4 evidence package (I08-6, REQ-EVL-01, 02, 03, 04, REQ-REL-02).

The final package's tests: the assembler renders all six packs' cards
with their evidence levels and known weaknesses, carries the honesty
conventions through (misses stay misses, LEAST CERTAIN stays visible,
no seed appears), records provenance, and states the release candidate's
requirement coverage. These tests run the assembler over the real packs.
"""

from __future__ import annotations

import pytest

from statetwin.evaluation.g4_evidence import (
    assemble_g4_evidence,
    build_g4_evidence_markdown,
)

pytest.importorskip("statetwin.twinpacks.motor", reason="the I08 packs must be installed")


def _cards():
    from statetwin.twinpacks.bess import BatteryEstimatorPack
    from statetwin.twinpacks.bess.model_card import model_card as bess_card
    from statetwin.twinpacks.chiller import ChillerEstimatorPack
    from statetwin.twinpacks.chiller.model_card import model_card as chiller_card
    from statetwin.twinpacks.gen import GeneratorEstimatorPack
    from statetwin.twinpacks.gen.model_card import model_card as gen_card
    from statetwin.twinpacks.motor import MotorEstimatorPack
    from statetwin.twinpacks.motor.model_card import model_card as motor_card
    from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack
    from statetwin.twinpacks.powermodule.model_card import model_card as power_module_card
    from statetwin.twinpacks.transformer import TransformerEstimatorPack
    from statetwin.twinpacks.transformer.model_card import model_card as transformer_card

    return {
        "bess": bess_card(BatteryEstimatorPack()),
        "engine": gen_card(GeneratorEstimatorPack()),
        "transformer": transformer_card(TransformerEstimatorPack()),
        "power_module": power_module_card(PowerModuleEstimatorPack()),
        "motor": motor_card(MotorEstimatorPack()),
        "chiller": chiller_card(ChillerEstimatorPack()),
    }


# --- REQ-EVL-02: the package covers every pack and carries the cards ------


@pytest.mark.req("REQ-EVL-02")
def test_the_package_covers_all_six_packs():
    """Every wired pack's card section is in the package, in gate order."""
    text = build_g4_evidence_markdown(cards=_cards())
    for key in ("bess", "engine", "transformer", "power_module", "motor", "chiller"):
        assert f"pack key: `{key}`" in text
    # Gate order: G1 packs before G3 packs before the I08 packs.
    assert text.index("pack key: `bess`") < text.index("pack key: `engine`")
    assert text.index("pack key: `engine`") < text.index("pack key: `transformer`")
    assert text.index("pack key: `transformer`") < text.index("pack key: `motor`")


@pytest.mark.req("REQ-EVL-02")
def test_the_package_carries_the_model_cards_and_weaknesses():
    """Every live card's evidence level and every known weakness appear."""
    cards = _cards()
    text = build_g4_evidence_markdown(cards=cards)
    for card in cards.values():
        assert card.evidence_level.value in text
        for limitation in card.known_limitations:
            assert limitation.title in text
    # The generation-specific card fields are stated, not dropped.
    assert "Thesis citation" in text  # the motor card's
    assert "Simulator assumptions" in text  # the chiller card's
    assert "Efficiency-curve pinning" in text  # the chiller card's


@pytest.mark.req("REQ-EVL-02")
def test_the_e1_disclaimer_is_stated():
    """Every result is labeled E1 simulation-only, never real-world accuracy."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "E1" in text
    assert "simulation" in text
    assert "real-world accuracy" in text


# --- REQ-EVL-02: the honesty conventions carry through --------------------


@pytest.mark.req("REQ-EVL-02")
def test_misses_are_reported_as_misses():
    """The G1 package's MISS rows are quoted as what they are, in words."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "MISS" in text
    assert "reported as found" in text


@pytest.mark.req("REQ-EVL-02")
def test_the_least_certain_flags_are_stated():
    """The D-05/D-07/D-08 engineering-choice tolerances keep their flag."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "LEAST CERTAIN" in text
    assert "zth_curve_relative_error" in text
    assert "two_node_curve_fit_rmse_k" in text
    assert "condenser_fouling_factor_relative_error" in text
    # The precedent for settling such bounds at scoring is named.
    assert "BESS" in text


@pytest.mark.req("REQ-EVL-02")
def test_unmeasured_targets_are_stated_with_their_reason():
    """The two packs without holdout wiring say so, and why."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "no holdout wiring" in text
    assert "not a holdout run" in text


# --- REQ-EVL-03: the targets come from the metrics file -------------------


@pytest.mark.req("REQ-EVL-03")
def test_the_target_gates_quote_the_metrics_file():
    """The motor and chiller gates are named with their bounds and decisions."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "D-07" in text
    assert "D-08" in text
    for name in (
        "two_node_curve_fit_rmse_k",
        "steady_state_winding_temperature_error_k",
        "energy_balance_closure_ratio",
        "cop_interval_widening_on_sensor_error",
        "conditioned_residual_cop_relative_rmse",
        "condenser_fouling_factor_relative_error",
    ):
        assert name in text


@pytest.mark.req("REQ-EVL-03")
def test_the_requirement_coverage_names_the_two_gaps():
    """The traced rows are the build's only missing requirements."""
    text = build_g4_evidence_markdown(cards=_cards())
    assert "REQ-CON-07" in text
    assert "REQ-SBX-11" in text
    assert "no missing item except" in text


# --- REQ-EVL-04: provenance, without the seed -----------------------------


@pytest.mark.req("REQ-EVL-04")
def test_the_package_records_provenance():
    """Pack versions, the gate verdicts and the metrics-file status are
    recorded; the seed never appears (SANDBOX.md section 7)."""
    cards = _cards()
    text = build_g4_evidence_markdown(cards=cards)
    for card in cards.values():
        assert card.pack_version in text
    assert "100" in text  # the scored holdout sets' run count
    assert "provisional" in text
    # The seed never appears — not as a value, not as an assignment. The
    # prose may say so, in words.
    assert "HOLDOUT_SEED" not in text
    assert "seed=" not in text.lower()
    assert "seed:" not in text.lower()


# --- The assembler and the release-notes option ---------------------------


@pytest.mark.req("REQ-EVL-01")
def test_assembling_writes_the_package(tmp_path):
    """The assembler writes docs/g4/G4_EVIDENCE.md over the live packs."""
    path = assemble_g4_evidence(out_dir=tmp_path)
    assert path.name == "G4_EVIDENCE.md"
    text = path.read_text(encoding="utf-8")
    for key in ("bess", "engine", "transformer", "power_module", "motor", "chiller"):
        assert f"pack key: `{key}`" in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_can_embed_the_g4_package(tmp_path):
    """The release notes quote the checked-in G4 package when asked."""
    from statetwin.evaluation.release import assemble_release_notes

    changelog = "# Changelog\n\n## [1.0.0] - 2026-12-22\n\n### Added\n\n- The candidate.\n"
    g4 = tmp_path / "G4_EVIDENCE.md"
    g4.write_text(
        build_g4_evidence_markdown(cards=_cards()),
        encoding="utf-8",
    )
    path = assemble_release_notes(
        "1.0.0",
        changelog_text=changelog,
        out_dir=tmp_path,
        g4_evidence_path=g4,
    )
    text = path.read_text(encoding="utf-8")
    assert "Gate G4 evidence package" in text
    assert "pack key: `chiller`" in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_omit_the_g4_package_when_not_asked(tmp_path):
    """Without the option, the notes stay the I06-8 shape — additive."""
    from statetwin.evaluation.release import assemble_release_notes

    changelog = "# Changelog\n\n## [1.0.0] - 2026-12-22\n\n### Added\n\n- The candidate.\n"
    path = assemble_release_notes("1.0.0", changelog_text=changelog, out_dir=tmp_path)
    assert "Gate G4 evidence package" not in path.read_text(encoding="utf-8")
