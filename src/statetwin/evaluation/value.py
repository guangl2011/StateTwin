"""Three-case product value comparison (I04-10, REQ-EVL-06).

Spec section 5.5, REQ-EVL-06: product value compares three cases —

- **fixed conservative limit** — today's baseline: the product assumes the
  hidden state sits at a fixed conservative value and acts on what that
  assumption leaves as room;
- **StateTwin margin** — the product acts on the I04-7 margin: the room
  between the limit and the unfavourable end of the 90% range (REQ-MAR-01).
  An abstaining estimate falls back to the conservative case, never to an
  old or invented value (REQ-ADP-01 semantics);
- **perfect knowledge** — the product knows the true state and uses every
  metre of real room.

Each case is scored on the same run's truth/estimate pairs: how much room
it reports on average, and how often it acted while the truth was already
past the limit — a violation. The comparison reports violation counts per
case and the delta against the conservative baseline, so the TEST_PLAN
section 4 guardrail ("limit violations compared with a fixed conservative
limit: no increase") is visible as data. Judging it against a target is
`report.py`'s job, from `acceptance/metrics.yaml` only (REQ-EVL-03).

Pure functions over the recorded pairs, like `runs.py`: no files, no
randomness, no targets. The pairs are in the limit's unit — the caller
passes the one variable the limit applies to.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from statetwin.contracts import Limit
from statetwin.evaluation.runs import SamplePair

_CASES = ("conservative", "statetwin", "perfect")


@dataclass(frozen=True)
class CaseValue:
    """What one case would have given the product over one run.

    `mean_usable` is the average room the case reported (never negative:
    a case past its own limit stops the product, it does not un-act).
    `violations` counts the samples where the case acted — room above
    zero — while the truth was already past the limit.
    """

    case: str
    mean_usable: float
    violations: int


@dataclass(frozen=True)
class ValueComparison:
    """The three-case comparison for one variable and one limit.

    `extra_vs_conservative` is how much more room the StateTwin case found
    than the fixed conservative limit; `perfect_potential` is how much more
    perfect knowledge would find. `value_share` is the StateTwin case's
    fraction of that potential — `None` when perfect knowledge adds nothing
    and a share would be a division by zero. `violation_delta` is
    statetwin minus conservative: the number the "no increase" guardrail
    reads.
    """

    variable: str
    limit_name: str
    samples: int
    abstained: int
    conservative: CaseValue
    statetwin: CaseValue
    perfect: CaseValue
    extra_vs_conservative: float
    perfect_potential: float
    value_share: float | None
    violation_delta: int


def three_case_value(
    pairs: Sequence[SamplePair],
    *,
    variable: str,
    limit: Limit,
    conservative_state: float,
) -> ValueComparison:
    """Compare the three cases over one run's pairs for `variable`.

    `limit` is the equipment limit the product cares about (one limit:
    the caller picks the binding one — the margin engine reports the
    strictest, REQ-MAR-02). `conservative_state` is the fixed state value
    the conservative case assumes, in the limit's unit; the caller states
    it, nothing here invents a physical parameter (AGENTS.md rule 5).
    Pairs for other variables are ignored; no pairs for `variable` at all
    is a caller error, not an empty comparison.
    """
    own = [pair for pair in pairs if pair.variable == variable]
    if not own:
        raise ValueError(
            f"no samples for variable '{variable}': nothing to compare "
            f"(pairs cover: {sorted({pair.variable for pair in pairs})})"
        )

    usable: dict[str, list[float]] = {case: [] for case in _CASES}
    violations = dict.fromkeys(_CASES, 0)
    abstained = 0

    # The conservative case's room is fixed: one assumption, every sample.
    conservative_room = _usable_room(limit, conservative_state)

    for pair in own:
        perfect = _usable_room(limit, pair.truth)
        usable["perfect"].append(perfect)
        if perfect > 0 and _past_limit(pair.truth, limit):
            violations["perfect"] += 1

        # Fixed conservative limit: acts whenever its assumption leaves room.
        usable["conservative"].append(conservative_room)
        if conservative_room > 0 and _past_limit(pair.truth, limit):
            violations["conservative"] += 1

        # StateTwin margin: the unfavourable end of the 90% range; when the
        # estimate abstains, the product falls back to the conservative case.
        estimate = pair.estimate
        if estimate is None or estimate.interval_90 is None:
            abstained += 1
            state = conservative_state
        else:
            state = _unfavourable_end(estimate.interval_90.lower, estimate.interval_90.upper, limit)
        statetwin = _usable_room(limit, state)
        usable["statetwin"].append(statetwin)
        if statetwin > 0 and _past_limit(pair.truth, limit):
            violations["statetwin"] += 1

    cases = {
        case: CaseValue(
            case=case,
            mean_usable=sum(values) / len(values),
            violations=violations[case],
        )
        for case, values in usable.items()
    }
    extra = cases["statetwin"].mean_usable - cases["conservative"].mean_usable
    potential = cases["perfect"].mean_usable - cases["conservative"].mean_usable
    conservative = cases["conservative"]
    statetwin = cases["statetwin"]
    perfect = cases["perfect"]
    return ValueComparison(
        variable=variable,
        limit_name=limit.name,
        samples=len(own),
        abstained=abstained,
        conservative=conservative,
        statetwin=statetwin,
        perfect=perfect,
        extra_vs_conservative=extra,
        perfect_potential=potential,
        value_share=(extra / potential if potential > 0 else None),
        violation_delta=statetwin.violations - conservative.violations,
    )


def _unfavourable_end(lower: float, upper: float, limit: Limit) -> float:
    """The interval end nearest the limit (REQ-MAR-01)."""
    return upper if limit.direction == "upper" else lower


def _usable_room(limit: Limit, believed_state: float) -> float:
    """Room the case would act into, from what it believes the state is.

    The same quantity the margin engine reports as headroom for an
    estimate (REQ-MAR-01), clamped at zero: past its own limit a case
    stops the product, it does not create negative room.
    """
    if limit.direction == "upper":
        return max(limit.value - believed_state, 0.0)
    if limit.direction == "lower":
        return max(believed_state - limit.value, 0.0)
    raise ValueError(
        f"limit '{limit.name}' has direction '{limit.direction}'; expected 'upper' or 'lower'"
    )


def _past_limit(truth: float, limit: Limit) -> bool:
    """Whether the true state is already past the limit."""
    if limit.direction == "upper":
        return truth > limit.value
    if limit.direction == "lower":
        return truth < limit.value
    raise ValueError(
        f"limit '{limit.name}' has direction '{limit.direction}'; expected 'upper' or 'lower'"
    )
