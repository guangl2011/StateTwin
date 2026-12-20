"""The G3 evidence assembler (I07-8).

Gate G3 (docs/TEST_PLAN.md section 5) is decided by the owner from the
I07 packs' holdout report, their model cards and their known weaknesses —
the same package shape the G1 assembler produces for the battery and
generator packs. The assembler turns the holdout command's output plus the
packs' live model cards into one gate document — `docs/g3/G3_EVIDENCE.md`
— with the pass/fail verdicts quoted from the metrics file and the known
weaknesses stated beside them. It decides nothing: the owner decides G3;
the package only assembles the evidence.

These tests run the assembler over a synthetic holdout dict (the real
command's shape, from `run_holdout`) and the real packs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from statetwin.evaluation.g3_evidence import (
    assemble_g3_evidence,
    build_g3_evidence_markdown,
)
from statetwin.evaluation.holdout import SCHEMA_VERSION
from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack
from statetwin.twinpacks.powermodule.model_card import model_card as power_module_card
from statetwin.twinpacks.transformer import TransformerEstimatorPack
from statetwin.twinpacks.transformer.model_card import model_card as transformer_card


def _holdout_pack_entry(status: str, metric_overrides: dict[str, str] | None = None) -> dict:
    """A minimal pack entry in the holdout output's shape."""
    metrics = [
        {
            "name": "interval_90_coverage",
            "scope": "common",
            "median": 0.9,
            "worst_tail": 0.8,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "false_abstention",
            "scope": "common",
            "median": 0.0,
            "worst_tail": 0.0,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "traceable_outputs",
            "scope": "common",
            "median": 1.0,
            "worst_tail": 1.0,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "holdout_runs_per_pack",
            "scope": "common",
            "median": 100.0,
            "worst_tail": 100.0,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "out_of_range_flagged",
            "scope": "common",
            "median": None,
            "worst_tail": None,
            "status": "unmeasured",
            "reason": "the scenario set produced no value for this target",
        },
        {
            "name": "extra_limit_violations_vs_fixed",
            "scope": "common",
            "median": None,
            "worst_tail": None,
            "status": "unmeasured",
            "reason": "the scenario set produced no value for this target",
        },
        {
            "name": "hot_spot_temperature_rmse_k",
            "scope": "pack",
            "median": 1.2,
            "worst_tail": 2.4,
            "status": "pass",
            "reason": "",
        },
    ]
    for metric in metrics:
        if metric_overrides and metric["name"] in metric_overrides:
            metric["status"] = metric_overrides[metric["name"]]
    return {
        "pack": {
            "name": "the pack",
            "version": "0.1.0",
            "device_type": "transformer",
            "evidence_level": "E1",
        },
        "code_version": "test-code-version",
        "n_runs": 100,
        "status": status,
        "metrics": metrics,
        "aggregate": {},
    }


def _holdout_output(status: str = "pass", **pack_kwargs) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "metrics_file": "acceptance/metrics.yaml",
        "metrics_status": "provisional",
        "packs": {
            "transformer": _holdout_pack_entry(status, **pack_kwargs),
            "power_module": _holdout_pack_entry(status, **pack_kwargs),
        },
    }


def _cards() -> dict:
    return {
        "transformer": transformer_card(TransformerEstimatorPack()),
        "power_module": power_module_card(PowerModuleEstimatorPack()),
    }


@pytest.mark.req("REQ-EVL-01")
def test_assembles_evidence_for_both_i07_packs(tmp_path: Path):
    """The package covers both I07 packs, quotes the holdout verdicts and
    cites the metrics file it judged them by."""
    output = _holdout_output()
    holdout_path = tmp_path / "holdout.json"
    holdout_path.write_text(json.dumps(output), encoding="utf-8")
    out_dir = tmp_path / "g3"

    path = assemble_g3_evidence(holdout_path, out_dir=out_dir)

    assert path == out_dir / "G3_EVIDENCE.md"
    text = path.read_text(encoding="utf-8")
    assert "transformer" in text and "power_module" in text
    assert "acceptance/metrics.yaml" in text
    # The gate verdict rows carry the holdout's own status words.
    assert "pass" in text


@pytest.mark.req("REQ-EVL-02")
def test_the_package_carries_the_model_cards_and_weaknesses(tmp_path: Path):
    """Both I07 packs' model cards and their known weaknesses appear, built
    live from the packs so the evidence cannot drift from the code."""
    text = build_g3_evidence_markdown(_holdout_output(), cards=_cards())

    # The transformer card's assumption-labelled time constants and the
    # power-module card's supervision-only limitation are in the package,
    # titled.
    assert "assumptions, not cited data" in text
    assert "supervision" in text.lower()
    # The E1 ceiling is stated for both devices.
    assert text.count("E1") >= 2


@pytest.mark.req("REQ-EVL-02")
def test_misses_are_reported_as_misses(tmp_path: Path):
    """A failed metric is reported as a miss with its numbers, never tuned
    away or hidden (BUILD_INSTRUCTIONS section 6, rule 1)."""
    output = _holdout_output(
        status="fail",
        metric_overrides={"hot_spot_temperature_rmse_k": "fail"},
    )
    text = build_g3_evidence_markdown(output, cards=_cards())
    assert "fail" in text.lower()
    # The failing metric's own name and value appear for the gate review.
    assert "hot_spot_temperature_rmse_k" in text
    assert "1.2" in text


@pytest.mark.req("REQ-EVL-02")
def test_unmeasured_targets_stay_visible(tmp_path: Path):
    """The D-05 datasheet rows (Zth curve, RthJC band, rainflow example,
    cycle-count mismatch) have no holdout measurement: they show as
    unmeasured for the gate review, not dropped (REQ-EVL-03)."""
    output = _holdout_output()
    output["packs"]["power_module"] = {
        **_holdout_pack_entry("pass"),
        "metrics": [
            *(_holdout_pack_entry("pass")["metrics"]),
            *(
                {
                    "name": name,
                    "scope": "pack",
                    "median": None,
                    "worst_tail": None,
                    "status": "unmeasured",
                    "reason": "the scenario set produced no value for this target",
                }
                for name in (
                    "junction_temperature_max_c",
                    "zth_curve_relative_error",
                    "steady_state_rthjc_k_per_w",
                    "rainflow_reference_example_exact_match",
                    "thermal_cycle_count_mismatch",
                )
            ),
        ],
    }
    text = build_g3_evidence_markdown(output, cards=_cards())
    for name in (
        "zth_curve_relative_error",
        "steady_state_rthjc_k_per_w",
        "rainflow_reference_example_exact_match",
        "thermal_cycle_count_mismatch",
    ):
        assert name in text
    assert "unmeasured" in text


@pytest.mark.req("REQ-EVL-02")
def test_the_least_certain_flags_are_stated(tmp_path: Path):
    """The D-05 engineering-choice tolerances are named as LEAST CERTAIN in
    the package, with the G1 relaxation as the precedent for settling them
    at scoring — the flag carries over honestly from acceptance/metrics.yaml
    (the G1 package carried the BESS relaxation the same way)."""
    text = build_g3_evidence_markdown(_holdout_output(), cards=_cards())
    assert "LEAST CERTAIN" in text
    assert "zth_curve_relative_error" in text
    assert "steady_state_rthjc_k_per_w" in text
    # The precedent is named.
    assert "G1" in text


@pytest.mark.req("REQ-EVL-04")
def test_the_package_records_provenance(tmp_path: Path):
    """Code version, pack versions, run counts and the metrics-file status
    are recorded (REQ-EVL-04); the seed is not (SANDBOX.md section 7)."""
    output = _holdout_output()
    output["packs"]["transformer"]["pack"]["version"] = "9.9.9"
    text = build_g3_evidence_markdown(output, cards=_cards())
    assert "9.9.9" in text
    assert "100" in text  # n_runs per pack
    assert "provisional" in text
    # The seed never appears — not as a value, not as an assignment. The
    # holdout output carries none (pinned by the holdout tests) and the
    # assembler adds none; the prose may say so, in words.
    assert "HOLDOUT_SEED" not in text
    assert "seed=" not in text.lower()
    assert "seed:" not in text.lower()


@pytest.mark.req("REQ-EVL-02")
def test_a_pack_without_a_card_is_reported_incomplete():
    """A missing model card makes the package visibly incomplete, never
    quietly absent (the G1 assembler's own rule)."""
    output = _holdout_output()
    text = build_g3_evidence_markdown(
        output,
        cards={"transformer": transformer_card(TransformerEstimatorPack())},
    )
    assert "incomplete" in text.lower()
