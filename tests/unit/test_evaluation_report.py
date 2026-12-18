"""Report assembly, provenance and the evidence-level gate (I04-9).

REQ-EVL-04: every report records code version, pack version, scenario set,
seeds and dependency versions.
REQ-EVL-03: pass/fail comes only from `acceptance/metrics.yaml` — this file
tests that a metric with no target is reported unmeasured, never judged.
REQ-EVL-05: an evidence level can only be raised by a report of the matching
data type plus an owner decision.
REQ-EVL-01: the report is written as JSON and Markdown.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from statetwin.contracts import Estimate, Interval, PackInfo
from statetwin.evaluation.aggregate import MetricStats, aggregate_runs
from statetwin.evaluation.evidence import EvidenceDecision, request_evidence_raise
from statetwin.evaluation.metrics import parse_acceptance_targets
from statetwin.evaluation.report import (
    build_report,
    evaluate_metrics,
    render_markdown,
    write_reports,
)
from statetwin.evaluation.runs import RunObservations, SamplePair, score_run

_T = datetime(2026, 1, 1, tzinfo=UTC)

_PACK = PackInfo(
    name="heated-mass", version="0.1.0", device_type="heated_mass", evidence_level="E1"
)


def make_estimate(value: float, lower: float, upper: float) -> Estimate:
    return Estimate(
        asset_id="a1",
        variable="surface_temperature",
        value=value,
        unit="K",
        interval_90=Interval(lower=lower, upper=upper),
        validity="in_domain",
        reason="",
        timestamp=_T,
        expires_at=_T + timedelta(seconds=60),
        model_version="0.1.0",
        evidence_level="E1",
        data_window={"start": _T, "end": _T},
    )


def _aggregate(rmse: float = 1.0) -> object:
    """One-run aggregate whose published samples all carry error exactly `rmse`.

    The point estimate sits at 300 K with a 2 K interval; the truth sits
    `rmse` above it, so every per-run rmse is exactly the given value.
    """
    pairs: list[SamplePair] = [
        SamplePair(
            variable="surface_temperature",
            truth=300.0 + rmse,
            estimate=make_estimate(300.0, 299.0, 301.0),
        )
        for _ in range(10)
    ]
    return aggregate_runs(
        [
            score_run(
                RunObservations(
                    pairs=pairs,
                    steps=10,
                    out_of_domain_steps=0,
                    out_of_domain_flagged=0,
                    n_estimates=10,
                    n_traceable=10,
                )
            )
        ]
    )


class _AggregateStub:
    """Minimal aggregate stand-in: named metric stats plus run-level stats."""

    def __init__(self, variables, run=None):
        self.variables = variables
        self.run = run or {}
        self.n_runs = 1


def _report(**overrides):
    kwargs = dict(
        pack=_PACK,
        scenario_names=["rest.yaml"],
        seeds=[7],
        metrics_path="acceptance/metrics.yaml",
        metrics_status="provisional",
        aggregate=_aggregate(),
        variable_units={"surface_temperature": "K"},
    )
    kwargs.update(overrides)
    return build_report(**kwargs)


# --- Provenance (REQ-EVL-04) ------------------------------------------------


@pytest.mark.req("REQ-EVL-04")
def test_report_records_code_and_pack_version_scenarios_seeds_and_dependencies():
    report = _report(scenario_names=["rest.yaml", "pulse.yaml"], seeds=[7, 8])
    provenance = report["provenance"]
    assert provenance["code_version"]  # the installed statetwin version
    assert provenance["pack"] == {
        "name": "heated-mass",
        "version": "0.1.0",
        "device_type": "heated_mass",
        "evidence_level": "E1",
    }
    assert provenance["scenario_set"] == ["rest.yaml", "pulse.yaml"]
    assert provenance["seeds"] == [7, 8]
    dependencies = provenance["dependency_versions"]
    assert dependencies["statetwin"] == provenance["code_version"]
    assert dependencies["numpy"]
    assert dependencies["pydantic"]


@pytest.mark.req("REQ-EVL-04")
def test_report_records_the_data_type_behind_its_claims():
    report = _report()
    # Sandbox scenario sets are the E1 data type: results are in simulation.
    assert report["provenance"]["data_type"] == "sandbox"
    assert report["provenance"]["claim"] == "In simulation"


# --- Targets come only from metrics.yaml (REQ-EVL-03) ------------------------


@pytest.mark.req("REQ-EVL-03")
def test_metric_with_no_target_is_unmeasured_never_judged():
    targets = parse_acceptance_targets({"version": 1, "common": {}, "packs": {"heated-mass": {}}})
    results = evaluate_metrics(
        _aggregate(), targets, pack_name="heated-mass", variable_units={"surface_temperature": "K"}
    )
    by_name = {result.name: result for result in results}
    # An rmse value exists, but the yaml sets no target for it: unmeasured.
    assert by_name["surface_temperature_rmse_k"].status == "unmeasured"


@pytest.mark.req("REQ-EVL-03")
def test_metric_within_target_passes_and_outside_fails():
    targets = parse_acceptance_targets(
        {
            "version": 1,
            "common": {},
            "packs": {"heated-mass": {"surface_temperature_rmse_k": {"max": 2.0}}},
        }
    )
    passing = evaluate_metrics(
        _aggregate(rmse=1.0),
        targets,
        pack_name="heated-mass",
        variable_units={"surface_temperature": "K"},
    )
    failing = evaluate_metrics(
        _aggregate(rmse=5.0),
        targets,
        pack_name="heated-mass",
        variable_units={"surface_temperature": "K"},
    )
    by_name = {result.name: result for result in passing}
    assert by_name["surface_temperature_rmse_k"].status == "pass"
    by_name = {result.name: result for result in failing}
    assert by_name["surface_temperature_rmse_k"].status == "fail"
    assert by_name["surface_temperature_rmse_k"].median == pytest.approx(5.0)
    assert by_name["surface_temperature_rmse_k"].target_max == 2.0


@pytest.mark.req("REQ-EVL-03")
def test_target_bound_keys_come_from_the_yaml_not_the_code():
    targets = parse_acceptance_targets(
        {
            "version": 1,
            "common": {},
            "packs": {"heated-mass": {"surface_temperature_rmse_k": {"min": 0.5, "max": 2.0}}},
        }
    )
    below = evaluate_metrics(
        _aggregate(rmse=0.1),
        targets,
        pack_name="heated-mass",
        variable_units={"surface_temperature": "K"},
    )
    by_name = {result.name: result for result in below}
    assert by_name["surface_temperature_rmse_k"].status == "fail"  # under the min bound


@pytest.mark.req("REQ-EVL-03")
def test_metric_passes_only_when_the_worst_tail_also_meets_the_target():
    # Median fine, worst-10% tail over the target: the gate sees the tail.
    targets = parse_acceptance_targets(
        {
            "version": 1,
            "common": {},
            "packs": {"heated-mass": {"surface_temperature_rmse_k": {"max": 2.0}}},
        }
    )
    mixed = _AggregateStub({"surface_temperature": {"rmse": MetricStats(1.0, 3.0)}})
    results = evaluate_metrics(
        mixed, targets, pack_name="heated-mass", variable_units={"surface_temperature": "K"}
    )
    by_name = {result.name: result for result in results}
    assert by_name["surface_temperature_rmse_k"].status == "fail"
    assert "worst 10%" in by_name["surface_temperature_rmse_k"].reason


@pytest.mark.req("REQ-EVL-03")
def test_yaml_target_without_a_computed_value_is_unmeasured():
    targets = parse_acceptance_targets(
        {
            "version": 1,
            "common": {"extra_limit_violations_vs_fixed": {"max": 0}},
            "packs": {"heated-mass": {}},
        }
    )
    results = evaluate_metrics(
        _aggregate(), targets, pack_name="heated-mass", variable_units={"surface_temperature": "K"}
    )
    by_name = {result.name: result for result in results}
    assert by_name["extra_limit_violations_vs_fixed"].status == "unmeasured"


# --- The evidence-level gate (REQ-EVL-05) ------------------------------------


@pytest.mark.req("REQ-EVL-05")
def test_evidence_raise_needs_a_report_of_the_matching_data_type():
    # The pack sits at E1 and this report is sandbox data — the E1 data
    # type. Raising to E2 needs public-experiment data, so this report
    # cannot support the raise even with an owner decision.
    report = _report()
    decision = request_evidence_raise(report, to_level="E2", owner_decision="D-2027-01-01")
    assert decision.allowed is False
    assert "data type" in decision.reason


@pytest.mark.req("REQ-EVL-05")
def test_matching_report_with_owner_decision_allows_the_raise():
    report = _report(data_type="public_experiments")
    decision = request_evidence_raise(report, to_level="E2", owner_decision="gate note 2027-01")
    assert isinstance(decision, EvidenceDecision)
    assert decision.allowed is True


@pytest.mark.req("REQ-EVL-05")
def test_evidence_raise_needs_an_owner_decision():
    report = _report()
    denied = request_evidence_raise(report, to_level="E1", owner_decision=None)
    assert denied.allowed is False
    assert "owner decision" in denied.reason


@pytest.mark.req("REQ-EVL-05")
def test_evidence_raise_refuses_a_level_that_is_not_a_raise():
    report = _report()
    # E1 is the pack's current level: not a raise, and a report cannot lower it.
    denied = request_evidence_raise(report, to_level="E1", owner_decision="gate note")
    assert denied.allowed is False
    assert "raise" in denied.reason


# --- JSON and Markdown writers (REQ-EVL-01) ----------------------------------


@pytest.mark.req("REQ-EVL-01")
def test_write_reports_writes_json_and_markdown(tmp_path):
    targets = parse_acceptance_targets(
        {
            "version": 1,
            "status": "provisional",
            "common": {"false_abstention": {"max": 0.05}},
            "packs": {"heated-mass": {"surface_temperature_rmse_k": {"max": 2.0}}},
        }
    )
    report = _report(aggregate=_aggregate(rmse=1.0), targets=targets)
    json_path, markdown_path = write_reports(report, tmp_path)
    assert json_path.is_file() and markdown_path.is_file()
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["provenance"]["pack"]["name"] == "heated-mass"
    names = [metric["name"] for metric in loaded["metrics"]]
    assert "surface_temperature_rmse_k" in names
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "heated-mass" in markdown
    assert "surface_temperature_rmse_k" in markdown
    assert render_markdown(report) == markdown


@pytest.mark.req("REQ-EVL-01")
def test_write_reports_uses_fixed_file_names(tmp_path):
    report = _report()
    json_path, markdown_path = write_reports(report, tmp_path)
    assert json_path.name == "evaluation_report.json"
    assert markdown_path.name == "evaluation_report.md"
