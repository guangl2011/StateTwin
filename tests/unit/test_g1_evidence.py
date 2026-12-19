"""The G1 evidence assembler (I05-7).

Gate G1 (docs/TEST_PLAN.md section 5) passes when the battery and generator
packs meet their targets on the holdout set and the ThermoPulse reference
system runs from load to margin. The assembler turns the holdout command's
output plus the two packs' live model cards into one gate document —
`docs/g1/G1_EVIDENCE.md` — with the pass/fail verdicts quoted from the
metrics file and the known weaknesses stated beside them. It decides
nothing: the owner decides G1; the package only assembles the evidence.

These tests run the assembler over a synthetic holdout dict (the real
command's shape, from `run_holdout`) and the real packs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from statetwin.evaluation.g1_evidence import (
    assemble_g1_evidence,
    build_g1_evidence_markdown,
)
from statetwin.evaluation.holdout import SCHEMA_VERSION
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.bess.model_card import model_card as bess_card
from statetwin.twinpacks.gen import GeneratorEstimatorPack
from statetwin.twinpacks.gen.model_card import model_card as gen_card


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
            "name": "holdout_runs_per_pack",
            "scope": "common",
            "median": 100.0,
            "worst_tail": 100.0,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "soc_rmse",
            "scope": "pack",
            "median": 0.12,
            "worst_tail": 0.14,
            "status": "pass",
            "reason": "",
        },
        {
            "name": "cell_core_temperature_rmse_k",
            "scope": "pack",
            "median": 2.4,
            "worst_tail": 2.9,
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
            "device_type": "battery",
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
            "bess": _holdout_pack_entry(status, **pack_kwargs),
            "engine": _holdout_pack_entry(status, **pack_kwargs),
        },
    }


@pytest.mark.req("REQ-EVL-01")
def test_assembles_evidence_for_both_devices(tmp_path: Path):
    """The package covers both packs, quotes the holdout verdicts and cites
    the metrics file it judged them by."""
    output = _holdout_output()
    holdout_path = tmp_path / "holdout.json"
    holdout_path.write_text(json.dumps(output), encoding="utf-8")
    out_dir = tmp_path / "g1"

    path = assemble_g1_evidence(holdout_path, out_dir=out_dir)

    assert path == out_dir / "G1_EVIDENCE.md"
    text = path.read_text(encoding="utf-8")
    assert "bess" in text and "engine" in text
    assert "acceptance/metrics.yaml" in text
    # The gate verdict rows carry the holdout's own status words.
    assert "pass" in text


@pytest.mark.req("REQ-EVL-02")
def test_the_package_carries_the_model_cards_and_weaknesses(tmp_path: Path):
    """Both packs' model cards and their known weaknesses appear, built live
    from the packs so the evidence cannot drift from the code."""
    output = _holdout_output()
    holdout_path = tmp_path / "holdout.json"
    holdout_path.write_text(json.dumps(output), encoding="utf-8")

    text = build_g1_evidence_markdown(
        output,
        cards={
            "bess": bess_card(BatteryEstimatorPack()),
            "engine": gen_card(GeneratorEstimatorPack()),
        },
    )

    # The bess card's flat-LFP weakness (the G1 memo's framing) and the
    # engine card's governor limitation are in the package, titled.
    assert "Flat part of the LFP voltage curve" in text
    assert "governor" in text.lower()
    # The E1 ceiling is stated for both devices.
    assert text.count("E1") >= 2


@pytest.mark.req("REQ-EVL-02")
def test_misses_are_reported_as_misses(tmp_path: Path):
    """A failed metric is reported as a miss with its numbers, never tuned
    away or hidden (BUILD_INSTRUCTIONS section 6, rule 1)."""
    output = _holdout_output(
        status="fail",
        metric_overrides={"soc_rmse": "fail", "interval_90_coverage": "fail"},
    )
    text = build_g1_evidence_markdown(
        output,
        cards={
            "bess": bess_card(BatteryEstimatorPack()),
            "engine": gen_card(GeneratorEstimatorPack()),
        },
    )
    assert "fail" in text.lower()
    # The failing metric's own name and value appear for the gate review.
    assert "soc_rmse" in text
    assert "0.12" in text


@pytest.mark.req("REQ-EVL-02")
def test_unmeasured_targets_stay_visible(tmp_path: Path):
    """A target the run could not measure (the ISO 8528-5 plant-class rows)
    is shown as unmeasured for the gate review, not dropped (REQ-EVL-03)."""
    output = _holdout_output()
    output["packs"]["engine"] = {
        **_holdout_pack_entry("pass"),
        "metrics": [
            *(_holdout_pack_entry("pass")["metrics"]),
            {
                "name": "steady_state_voltage_deviation_ratio",
                "scope": "pack",
                "median": None,
                "worst_tail": None,
                "status": "unmeasured",
                "reason": "the scenario set produced no value for this target",
            },
        ],
    }
    text = build_g1_evidence_markdown(
        output,
        cards={
            "bess": bess_card(BatteryEstimatorPack()),
            "engine": gen_card(GeneratorEstimatorPack()),
        },
    )
    assert "steady_state_voltage_deviation_ratio" in text
    assert "unmeasured" in text


@pytest.mark.req("REQ-EVL-04")
def test_the_package_records_provenance(tmp_path: Path):
    """Code version, pack versions, run counts and the metrics-file status
    are recorded (REQ-EVL-04); the seed is not (SANDBOX.md section 7)."""
    output = _holdout_output()
    output["packs"]["bess"]["pack"]["version"] = "9.9.9"
    text = build_g1_evidence_markdown(
        output,
        cards={
            "bess": bess_card(BatteryEstimatorPack()),
            "engine": gen_card(GeneratorEstimatorPack()),
        },
    )
    assert "9.9.9" in text
    assert "100" in text  # n_runs per pack
    assert "provisional" in text
    # The seed never appears — not as a value, not as an assignment. The
    # holdout output carries none (pinned by the holdout tests) and the
    # assembler adds none; the prose may say so, in words.
    assert "HOLDOUT_SEED" not in text
    assert "seed=" not in text.lower()
    assert "seed:" not in text.lower()
