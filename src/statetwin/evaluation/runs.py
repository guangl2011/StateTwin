"""Per-run scoring of estimates against the simulated truth (I04-9, REQ-EVL-02).

docs/TEST_PLAN.md section 4: score each run separately, then report the
median and the worst 10% of runs. Neighbouring time steps are not
independent, so this module never pools across runs; aggregation over runs
lives in `aggregate`. Abstained samples are excluded from error statistics
but always reported beside them, and range width is reported with coverage —
a wide range that covers everything is useless, and only the report shows it.

Pure functions over the recorded pairs: nothing here reads files, draws
randomness or looks at targets (pass/fail is `report.py`'s job, from
`acceptance/metrics.yaml` only).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from statetwin.contracts import Estimate


@dataclass(frozen=True)
class SamplePair:
    """One truth sample paired with the estimate published for it.

    `estimate` is None when the engine abstained: there is no number, and
    the scorer must not pretend there was one (AGENTS.md rule 6).
    """

    variable: str
    truth: float
    estimate: Estimate | None = None


@dataclass(frozen=True)
class RunObservations:
    """Everything one run produced, paired with the run's truth.

    `steps` is the number of estimation steps the run took;
    `out_of_domain_steps` counts the steps where any input sat outside the
    pack's tested range and `out_of_domain_flagged` those of them the
    validity gate caught (extrapolated or abstain — REQ-ENG-04).
    `n_estimates` counts published estimates and `n_traceable` those among
    them that carry a model version and a data window (REQ-CON-06).
    """

    pairs: Sequence[SamplePair]
    steps: int
    out_of_domain_steps: int = 0
    out_of_domain_flagged: int = 0
    n_estimates: int = 0
    n_traceable: int = 0

    def __post_init__(self) -> None:
        if self.steps < 0:
            raise ValueError(f"steps must be non-negative, got {self.steps}")
        if not 0 <= self.out_of_domain_flagged <= self.out_of_domain_steps:
            raise ValueError(
                f"out_of_domain_flagged ({self.out_of_domain_flagged}) must not exceed "
                f"out_of_domain_steps ({self.out_of_domain_steps})"
            )
        if not 0 <= self.n_traceable <= self.n_estimates:
            raise ValueError(
                f"n_traceable ({self.n_traceable}) must not exceed n_estimates ({self.n_estimates})"
            )


@dataclass(frozen=True)
class VariableRunScore:
    """One variable's scores for one run."""

    variable: str
    samples: int
    published: int
    abstained: int
    abstention_rate: float
    rmse: float | None
    mean_error: float | None
    coverage: float | None
    mean_width: float | None
    failures: int
    failure_rate: float | None


@dataclass(frozen=True)
class RunScore:
    """One run's scores: per variable, plus run-level rates."""

    variables: dict[str, VariableRunScore] = field(default_factory=dict)
    steps: int = 0
    samples: int = 0
    abstained: int = 0
    abstention_rate: float = 0.0
    coverage: float | None = None
    mean_width: float | None = None
    failures: int = 0
    out_of_range_flagged_rate: float | None = None
    n_estimates: int = 0
    n_traceable: int = 0
    traceable_rate: float | None = None


def score_run(observations: RunObservations) -> RunScore:
    """Score one run from its truth/estimate pairs.

    Error, coverage and width use published samples only; abstention rates
    use every sample. Out-of-range flagging is judged only on the steps
    that actually ran out of the tested range.
    """
    by_variable: dict[str, list[SamplePair]] = {}
    for pair in observations.pairs:
        by_variable.setdefault(pair.variable, []).append(pair)

    variables = {name: _score_variable(name, pairs) for name, pairs in by_variable.items()}

    published_pairs = [pair for pair in observations.pairs if pair.estimate is not None]
    abstained = len(observations.pairs) - len(published_pairs)
    samples = len(observations.pairs)
    return RunScore(
        variables=variables,
        steps=observations.steps,
        samples=samples,
        abstained=abstained,
        abstention_rate=abstained / samples if samples else 0.0,
        coverage=_rate(
            1 if pair.estimate.interval_90.contains(pair.truth) else 0 for pair in published_pairs
        ),
        mean_width=_mean(
            [
                pair.estimate.interval_90.upper - pair.estimate.interval_90.lower
                for pair in published_pairs
            ]
        ),
        failures=sum(
            1 for pair in published_pairs if not pair.estimate.interval_90.contains(pair.truth)
        ),
        out_of_range_flagged_rate=(
            observations.out_of_domain_flagged / observations.out_of_domain_steps
            if observations.out_of_domain_steps
            else None
        ),
        n_estimates=observations.n_estimates,
        n_traceable=observations.n_traceable,
        traceable_rate=(
            observations.n_traceable / observations.n_estimates
            if observations.n_estimates
            else None
        ),
    )


def _score_variable(name: str, pairs: list[SamplePair]) -> VariableRunScore:
    published = [pair for pair in pairs if pair.estimate is not None]
    errors = [pair.estimate.value - pair.truth for pair in published]
    misses = [
        1
        for pair in published
        if pair.estimate.interval_90 is None or not pair.estimate.interval_90.contains(pair.truth)
    ]
    abstained = len(pairs) - len(published)
    return VariableRunScore(
        variable=name,
        samples=len(pairs),
        published=len(published),
        abstained=abstained,
        abstention_rate=abstained / len(pairs) if pairs else 0.0,
        rmse=math.sqrt(sum(error * error for error in errors) / len(errors)) if errors else None,
        mean_error=_mean(errors),
        coverage=_rate(
            1 if pair.estimate.interval_90.contains(pair.truth) else 0 for pair in published
        ),
        mean_width=_mean(
            [
                pair.estimate.interval_90.upper - pair.estimate.interval_90.lower
                for pair in published
            ]
        ),
        failures=sum(misses),
        failure_rate=(sum(misses) / len(published)) if published else None,
    )


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _rate(ones: Iterable[int]) -> float | None:
    """Mean of a 0/1 sequence; None when there is nothing to average."""
    values = list(ones)
    return sum(values) / len(values) if values else None
