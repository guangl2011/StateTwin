"""Per-run and across-run scoring (I04-9, REQ-EVL-02).

Scoring rules from docs/TEST_PLAN.md section 4: score each run separately,
then report the median and the worst 10% of runs — never pooled time steps.
Abstained periods are excluded from error but always reported beside it.
Range width is reported with coverage.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from statetwin.contracts import Estimate, Interval, Validity
from statetwin.evaluation.aggregate import aggregate_runs
from statetwin.evaluation.runs import RunObservations, SamplePair, score_run

_T = datetime(2026, 1, 1, tzinfo=UTC)


def make_estimate(
    value: float,
    lower: float,
    upper: float,
    validity: Validity = Validity.IN_DOMAIN,
) -> Estimate:
    return Estimate(
        asset_id="a1",
        variable="surface_temperature",
        value=value,
        unit="K",
        interval_90=Interval(lower=lower, upper=upper),
        validity=validity,
        reason="",
        timestamp=_T,
        expires_at=_T + timedelta(seconds=60),
        model_version="0.1.0",
        evidence_level="E1",
        data_window={"start": _T, "end": _T},
    )


def make_pair(truth: float, estimate: Estimate | None) -> SamplePair:
    return SamplePair(variable="surface_temperature", truth=truth, estimate=estimate)


def observations(pairs: list[SamplePair], steps: int | None = None) -> RunObservations:
    return RunObservations(
        pairs=pairs,
        steps=len(pairs) if steps is None else steps,
        out_of_domain_steps=0,
        out_of_domain_flagged=0,
        n_estimates=sum(1 for pair in pairs if pair.estimate is not None),
        n_traceable=sum(1 for pair in pairs if pair.estimate is not None),
    )


# --- One run ---------------------------------------------------------------


@pytest.mark.req("REQ-EVL-02")
def test_rmse_excludes_abstained_samples_but_reports_them():
    pairs = [
        make_pair(300.0, make_estimate(301.0, 299.0, 303.0)),
        make_pair(300.0, make_estimate(299.0, 297.0, 301.0)),
        make_pair(300.0, None),  # abstained: no estimate at all
    ]
    score = score_run(observations(pairs))
    variable = score.variables["surface_temperature"]
    # Errors on published samples only: 1 and -1.
    assert variable.rmse == pytest.approx(1.0)
    assert variable.published == 2
    assert variable.abstained == 1
    assert variable.abstention_rate == pytest.approx(1 / 3)
    # Run-level abstention rate counts every sample, abstained included.
    assert score.abstention_rate == pytest.approx(1 / 3)


@pytest.mark.req("REQ-EVL-02")
def test_coverage_counts_truth_within_the_interval_and_reports_failures():
    pairs = [
        make_pair(300.0, make_estimate(300.5, 299.5, 301.5)),  # truth inside
        make_pair(305.0, make_estimate(300.5, 299.5, 301.5)),  # truth outside: a failure
        make_pair(300.0, make_estimate(300.0, 300.0, 300.0)),  # edge counts as inside
    ]
    score = score_run(observations(pairs))
    variable = score.variables["surface_temperature"]
    assert variable.coverage == pytest.approx(2 / 3)
    assert variable.failures == 1
    assert variable.failure_rate == pytest.approx(1 / 3)


@pytest.mark.req("REQ-EVL-02")
def test_width_is_the_mean_interval_width_of_published_estimates():
    pairs = [
        make_pair(300.0, make_estimate(300.0, 299.0, 301.0)),  # width 2
        make_pair(300.0, make_estimate(300.0, 300.0, 300.0)),  # width 0
        make_pair(300.0, None),
    ]
    score = score_run(observations(pairs))
    variable = score.variables["surface_temperature"]
    assert variable.mean_width == pytest.approx(1.0)


@pytest.mark.req("REQ-EVL-02")
def test_mean_error_is_the_signed_bias_of_published_estimates():
    pairs = [
        make_pair(300.0, make_estimate(301.0, 300.0, 302.0)),
        make_pair(300.0, make_estimate(299.0, 298.0, 300.0)),
    ]
    score = score_run(observations(pairs))
    assert score.variables["surface_temperature"].mean_error == pytest.approx(0.0)


@pytest.mark.req("REQ-EVL-02")
def test_all_abstained_run_reports_no_error_but_an_abstention_rate():
    pairs = [make_pair(300.0, None), make_pair(301.0, None)]
    score = score_run(observations(pairs))
    variable = score.variables["surface_temperature"]
    assert variable.rmse is None
    assert variable.coverage is None
    assert variable.mean_width is None
    assert variable.abstention_rate == pytest.approx(1.0)


@pytest.mark.req("REQ-EVL-02")
def test_out_of_domain_inputs_must_be_flagged_to_count_as_caught():
    # Two steps ran with an input outside its tested range; the policy
    # flagged one of them (extrapolated or abstain), missed the other.
    score = score_run(
        RunObservations(
            pairs=[make_pair(300.0, make_estimate(300.0, 299.0, 301.0))],
            steps=10,
            out_of_domain_steps=2,
            out_of_domain_flagged=1,
            n_estimates=1,
            n_traceable=1,
        )
    )
    # One of the two out-of-domain steps was not flagged: the caught rate
    # is 0.5, so the report can show the miss instead of hiding it.
    assert score.out_of_range_flagged_rate == pytest.approx(0.5)


@pytest.mark.req("REQ-EVL-02")
def test_traceability_rate_counts_estimates_carrying_version_and_window():
    pairs = [make_pair(300.0, make_estimate(300.0, 299.0, 301.0)), make_pair(300.0, None)]
    score = score_run(
        RunObservations(
            pairs=pairs,
            steps=2,
            out_of_domain_steps=0,
            out_of_domain_flagged=0,
            n_estimates=1,
            n_traceable=1,
        )
    )
    assert score.traceable_rate == pytest.approx(1.0)


@pytest.mark.req("REQ-EVL-02")
def test_score_run_never_mutates_its_input():
    pairs = [make_pair(300.0, make_estimate(300.0, 299.0, 301.0))]
    run = observations(pairs)
    score_run(run)
    assert run.pairs == pairs
    assert run.steps == 1


# --- Across runs ------------------------------------------------------------


def _run_score(rmse: float):
    """A one-variable run score with rmse exactly `rmse`, for aggregation tests."""
    pairs = [make_pair(rmse, make_estimate(0.0, -1.0, 1.0))]
    return score_run(
        RunObservations(
            pairs=pairs,
            steps=1,
            out_of_domain_steps=0,
            out_of_domain_flagged=0,
            n_estimates=1,
            n_traceable=1,
        )
    )


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_reports_median_run_not_pooled_steps():
    # Two runs of very different lengths: run A has 10 samples, run B has
    # 1000. Pooling time steps would let B dominate; the median of the two
    # run scores must not.
    pairs_a = [make_pair(0.0, make_estimate(1.0, 0.0, 2.0)) for _ in range(10)]
    pairs_b = [make_pair(0.0, make_estimate(3.0, 2.0, 4.0)) for _ in range(1000)]
    scores = [score_run(observations(p)) for p in (pairs_a, pairs_b)]
    aggregate = aggregate_runs(scores)
    rmse = aggregate.variables["surface_temperature"]["rmse"]
    assert rmse.median == pytest.approx((1.0 + 3.0) / 2)
    assert aggregate.n_runs == 2


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_worst_tail_is_the_worst_ten_percent_of_runs():
    # Ten runs with rmse 1..10: the worst 10% is the single worst run (10).
    scores = [_run_score(float(k)) for k in range(1, 11)]
    aggregate = aggregate_runs(scores)
    rmse = aggregate.variables["surface_temperature"]["rmse"]
    assert rmse.median == pytest.approx(5.5)
    assert rmse.worst_tail == pytest.approx(10.0)


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_worst_tail_is_at_least_as_bad_as_the_median_for_high_is_worse():
    scores = [_run_score(float(k)) for k in range(1, 11)]
    aggregate = aggregate_runs(scores)
    rmse = aggregate.variables["surface_temperature"]["rmse"]
    assert rmse.worst_tail >= rmse.median


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_worst_tail_for_coverage_takes_the_low_end():
    # Coverage: the unfavourable tail is the lowest coverage, not the
    # highest. Nine runs cover 9 of 10 samples; one run covers nothing.
    scores = []
    for k in range(10):
        pairs = [
            make_pair(
                300.0 if (k > 0 and i < 9) else 320.0,
                make_estimate(300.0, 299.0, 301.0),
            )
            for i in range(10)
        ]
        scores.append(score_run(observations(pairs)))
    aggregate = aggregate_runs(scores)
    coverage = aggregate.variables["surface_temperature"]["coverage"]
    assert coverage.median == pytest.approx(0.9)
    assert coverage.worst_tail == pytest.approx(0.0)


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_of_a_single_run_uses_that_run_for_both():
    aggregate = aggregate_runs([_run_score(2.0)])
    rmse = aggregate.variables["surface_temperature"]["rmse"]
    assert rmse.median == pytest.approx(rmse.worst_tail)


@pytest.mark.req("REQ-EVL-02")
def test_aggregate_of_no_runs_is_an_error():
    with pytest.raises(ValueError, match="no runs"):
        aggregate_runs([])
