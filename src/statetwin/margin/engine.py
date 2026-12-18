"""Margin engine (I04-7): headroom from estimates plus forecast.

Spec section 5.4. The margin engine answers the third StateTwin question —
how far is the equipment from a safe limit — from one estimate and the
pack's limits, optionally with the I04-5 forecast for an assumed load.

Three rules shape everything here:

- The unfavourable end of the 90% range is what a margin is computed from
  (REQ-MAR-01). A product acting on the margin must be protected against
  the state being worse than the point estimate, not against it being
  better.
- When several limits apply, all are reported, strictest first, each with
  its source (REQ-MAR-02) — the strictest one is what a product should
  act on, and the source is what a human checks.
- An estimate with no sound basis produces no margin at all: status
  `unavailable`, empty headroom (REQ-MAR-04). Abstain over guess.

Time to limit (REQ-MAR-03) is read off the forecast: the median crossing
of the limit by the forecast mean, and the p10 crossing by the unfavourable
90% bound (mean + 1.645 std towards an upper limit, mean - 1.645 std
towards a lower one) — 10% of paths reach the limit earlier than that.
Crossings are linearly interpolated between forecast steps. When the limit
is not hit within the forecast horizon, the time is `None`: not reached,
not "never" — the forecast simply does not see that far.

Below evidence level E4 nothing here may relax a limit on real equipment
(REQ-MAR-05, TEST_PLAN section 1); the flag is stated, not implied.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from statetwin.contracts import (
    Estimate,
    EvidenceLevel,
    Limit,
    Margin,
    StateDistribution,
    Validity,
)

# One-sided 90% normal quantile: the unfavourable 90% bound of a Gaussian
# range is mean +/- this many standard deviations.
_Z90 = 1.6448536269514722


class ForecastStepView(Protocol):
    """What the margin engine reads from one forecast step.

    A structural view, not an import: the import table (spec section 3.1)
    forbids `margin` from importing `engine`, so the engine's
    `ForecastStep` (I04-5) satisfies this by shape — `time_s` in seconds
    from forecast start, `distribution` a `StateDistribution` over named
    states.
    """

    time_s: float
    distribution: StateDistribution


class ForecastView(Protocol):
    """Structural view of the whole horizon (`engine.forecast.Forecast`)."""

    steps: Sequence[ForecastStepView]


# Evidence levels in increasing strength; E4 (laboratory bench) is the
# first level at which a margin may inform relaxing a limit (REQ-MAR-05).
_EVIDENCE_ORDER: tuple[EvidenceLevel, ...] = (
    EvidenceLevel.E1,
    EvidenceLevel.E2,
    EvidenceLevel.E3,
    EvidenceLevel.E4,
    EvidenceLevel.E5,
)


@dataclass(frozen=True)
class MarginReport:
    """The margin assessment for one asset at one moment.

    `margins` holds one entry per applicable limit, strictest first;
    `strictest` is the first of them (`None` when unavailable). `status`
    is `available` or `unavailable`; an unavailable report carries the
    reason and no margins (REQ-MAR-04).
    """

    asset_id: str
    status: str
    margins: tuple[Margin, ...]
    assumed_load: str
    may_relax_limit: bool
    reason: str = ""

    @property
    def strictest(self) -> Margin | None:
        return self.margins[0] if self.margins else None


def _headroom(interval_lower: float, interval_upper: float, limit: Limit) -> float:
    """Distance from the unfavourable end of the range to the limit (REQ-MAR-01)."""
    if limit.direction == "upper":
        return limit.value - interval_upper
    if limit.direction == "lower":
        return interval_lower - limit.value
    raise ValueError(
        f"limit '{limit.name}' has direction '{limit.direction}'; expected 'upper' or 'lower'"
    )


def _crossing_time(
    times: Sequence[float],
    values: Sequence[float],
    limit_value: float,
    towards: str,
) -> float | None:
    """First time the series crosses the limit, linearly interpolated.

    `towards` is "upper" (series rising into the limit) or "lower"
    (falling into it). Returns None when the limit is not hit within the
    series — "not reached", not "never" (REQ-MAR-03).
    """
    crossed = (lambda v: v >= limit_value) if towards == "upper" else (lambda v: v <= limit_value)
    for k, value in enumerate(values):
        if crossed(value):
            if k == 0:
                return times[0]
            v0, v1 = values[k - 1], value
            if v1 == v0:
                return times[k]
            fraction = (limit_value - v0) / (v1 - v0)
            return times[k - 1] + fraction * (times[k] - times[k - 1])
    return None


def _time_to_limit(
    forecast: ForecastView | None, variable: str, limit: Limit
) -> tuple[float | None, float | None]:
    """(p50, p10) time to hit the limit on the forecast, None when not reached.

    A provided forecast must name the estimated variable in every step —
    a horizon that changes state names halfway is malformed, and reading
    margins from the steps that happen to match would invent coverage.
    """
    if forecast is None or not forecast.steps:
        return None, None
    times: list[float] = []
    means: list[float] = []
    bounds: list[float] = []
    for step in forecast.steps:
        names = list(step.distribution.names)
        if variable not in names:
            raise ValueError(
                f"the forecast does not cover the estimated variable '{variable}' "
                f"(a step forecasts {names}); it cannot give a time to limit for it"
            )
        i = names.index(variable)
        mean = step.distribution.mean[i]
        std = step.distribution.std[i]
        times.append(step.time_s)
        means.append(mean)
        # Unfavourable 90% bound: above the mean for an upper limit,
        # below it for a lower one.
        bound = mean + _Z90 * std if limit.direction == "upper" else mean - _Z90 * std
        bounds.append(bound)
    p50 = _crossing_time(times, means, limit.value, limit.direction)
    p10 = _crossing_time(times, bounds, limit.value, limit.direction)
    return p50, p10


def assess_margin(
    *,
    estimate: Estimate,
    limits: Sequence[Limit],
    now: datetime,
    assumed_load: str,
    forecast: ForecastView | None = None,
) -> MarginReport:
    """Assess the distance to each limit, from an estimate and its forecast.

    `estimate` is the published estimate for one variable (I04 engine
    output); `limits` are the pack's limits for that variable's unit;
    `now` decides expiry; `assumed_load` names the load the forecast
    assumed and is stated on every time-to-limit (REQ-MAR-03); `forecast`
    is the I04-5 forecast of the estimated variable under that load,
    accepted structurally (the margin module does not import the engine).

    A limit whose unit differs from the estimate's is rejected, never
    silently compared (AGENTS.md rule 7).
    """
    if estimate.validity is Validity.ABSTAIN:
        # REQ-MAR-04: no sound basis, no margin. The reason travels up.
        return MarginReport(
            asset_id=estimate.asset_id,
            status="unavailable",
            margins=(),
            assumed_load=assumed_load,
            may_relax_limit=False,
            reason=estimate.reason or "the estimate abstains",
        )
    if now >= estimate.expires_at:
        return MarginReport(
            asset_id=estimate.asset_id,
            status="unavailable",
            margins=(),
            assumed_load=assumed_load,
            may_relax_limit=False,
            reason=f"the estimate expired at {estimate.expires_at.isoformat()}",
        )
    if not limits:
        return MarginReport(
            asset_id=estimate.asset_id,
            status="unavailable",
            margins=(),
            assumed_load=assumed_load,
            may_relax_limit=False,
            reason="the pack declares no limits for this variable",
        )

    interval = estimate.interval_90
    if interval is None:  # defensive: non-abstaining estimates carry one
        raise ValueError("a non-abstaining estimate must carry interval_90")

    mismatched = [limit.name for limit in limits if limit.unit != estimate.unit]
    if mismatched:
        raise ValueError(
            f"limit(s) {mismatched} are in a different unit than the estimate "
            f"('{estimate.variable}', {estimate.unit}); refusing to compare across units"
        )

    margins: list[Margin] = []
    for limit in limits:
        headroom = _headroom(interval.lower, interval.upper, limit)
        p50, p10 = _time_to_limit(forecast, estimate.variable, limit)
        margins.append(
            Margin(
                asset_id=estimate.asset_id,
                limit_name=limit.name,
                limit_value=limit.value,
                limit_source=limit.source,
                headroom=headroom,
                time_to_limit_p10=p10,
                time_to_limit_p50=p50,
                status="breached" if headroom <= 0 else "ok",
                assumed_load=assumed_load,
                model_version=estimate.model_version,
                evidence_level=estimate.evidence_level,
                data_window=estimate.data_window,
            )
        )
    # Strictest first: the smallest headroom is the binding one (REQ-MAR-02).
    margins.sort(key=lambda m: m.headroom)

    may_relax = _EVIDENCE_ORDER.index(estimate.evidence_level) >= _EVIDENCE_ORDER.index(
        EvidenceLevel.E4
    )
    return MarginReport(
        asset_id=estimate.asset_id,
        status="available",
        margins=tuple(margins),
        assumed_load=assumed_load,
        may_relax_limit=may_relax,
    )
