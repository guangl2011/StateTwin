"""Across-run aggregation: median and worst 10% of runs (I04-9, REQ-EVL-02).

docs/TEST_PLAN.md section 4: report the median and the worst 10% of runs,
never pooled time steps. This module takes one score per run (from
`runs.score_run`) and collapses the run sequence into per-metric statistics.
The worst 10% tail is direction-aware: for error and abstention the
unfavourable tail is the high end, for coverage and traceability the low end.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from statetwin.evaluation.runs import RunScore

# For each metric, which end of the run distribution is the bad one.
# Errors, widths and abstention hurt when high; coverage and traceability
# hurt when low. A metric not listed here is treated as high-is-worse.
_WORSE_IS_LOW = frozenset({"coverage", "out_of_range_flagged_rate", "traceable_rate"})

RUN_LEVEL_METRICS = (
    "abstention_rate",
    "coverage",
    "mean_width",
    "out_of_range_flagged_rate",
    "traceable_rate",
)

VARIABLE_METRICS = (
    "rmse",
    "mean_error",
    "coverage",
    "mean_width",
    "abstention_rate",
    "failure_rate",
)


@dataclass(frozen=True)
class MetricStats:
    """A metric's median over runs and its worst-10% tail."""

    median: float
    worst_tail: float


@dataclass(frozen=True)
class AggregateScore:
    """Across-run statistics for a scenario set.

    `variables` maps each estimated variable to its metric statistics;
    `run` holds the run-level rates. A metric absent for a run (for example
    coverage when the run abstained throughout) simply does not contribute
    to that metric's series.
    """

    n_runs: int
    variables: dict[str, dict[str, MetricStats]]
    run: dict[str, MetricStats]


def aggregate_runs(scores: Sequence[RunScore]) -> AggregateScore:
    """Collapse per-run scores into median and worst-tail statistics."""
    if not scores:
        raise ValueError("no runs to aggregate; a report needs at least one scored run")
    n = len(scores)
    tail_count = max(1, math.ceil(0.1 * n))

    variables: dict[str, dict[str, MetricStats]] = {}
    for name in _ordered_variable_names(scores):
        stats = _variable_stats(scores, name, tail_count)
        if stats:
            variables[name] = stats

    run_stats = {
        metric: _series_stats(_run_series(scores, metric), tail_count, metric)
        for metric in RUN_LEVEL_METRICS
    }
    run = {metric: value for metric, value in run_stats.items() if value is not None}
    return AggregateScore(n_runs=n, variables=variables, run=run)


def _ordered_variable_names(scores: Sequence[RunScore]) -> list[str]:
    names: list[str] = []
    for score in scores:
        for name in score.variables:
            if name not in names:
                names.append(name)
    return names


def _variable_stats(
    scores: Sequence[RunScore], name: str, tail_count: int
) -> dict[str, MetricStats]:
    stats: dict[str, MetricStats] = {}
    for metric in VARIABLE_METRICS:
        series = []
        for score in scores:
            variable = score.variables.get(name)
            if variable is not None:
                value = getattr(variable, metric)
                if value is not None:
                    series.append(value)
        result = _series_stats(series, tail_count, metric)
        if result is not None:
            stats[metric] = result
    return stats


def _run_series(scores: Sequence[RunScore], metric: str) -> list[float]:
    series = []
    for score in scores:
        value = getattr(score, metric)
        if value is not None:
            series.append(value)
    return series


def _series_stats(series: Sequence[float], tail_count: int, metric: str) -> MetricStats | None:
    if not series:
        return None
    # For |mean_error| the unfavourable direction is the magnitude.
    values = [abs(value) for value in series] if metric == "mean_error" else list(series)
    median = statistics.median(values)
    reverse = metric not in _WORSE_IS_LOW
    worst = sorted(values, reverse=reverse)[:tail_count]
    return MetricStats(median=median, worst_tail=sum(worst) / len(worst))
