"""Three-case product value comparison (I04-10, REQ-EVL-06).

Spec section 5.5, REQ-EVL-06: product value compares three cases —
fixed conservative limit, StateTwin margin, and perfect knowledge of the
true state. Each case is what a product would have believed the hidden
state to be, and therefore how much room it would have used.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from statetwin.contracts import Estimate, Interval, Limit, Validity
from statetwin.evaluation.runs import SamplePair
from statetwin.evaluation.value import three_case_value
from statetwin.margin.engine import assess_margin

_T = datetime(2026, 1, 1, tzinfo=UTC)

_LIMIT = Limit(
    name="core_temperature_max",
    value=320.0,
    unit="K",
    source="datasheet",
    direction="upper",
)


def make_estimate(
    value: float,
    lower: float,
    upper: float,
    variable: str = "core_temperature",
) -> Estimate:
    return Estimate(
        asset_id="a1",
        variable=variable,
        value=value,
        unit="K",
        interval_90=Interval(lower=lower, upper=upper),
        validity=Validity.IN_DOMAIN,
        reason="",
        timestamp=_T,
        expires_at=_T + timedelta(seconds=60),
        model_version="0.1.0",
        evidence_level="E1",
        data_window={"start": _T, "end": _T},
    )


def make_abstain(variable: str = "core_temperature") -> Estimate:
    return Estimate(
        asset_id="a1",
        variable=variable,
        value=None,
        unit="K",
        interval_90=None,
        validity=Validity.ABSTAIN,
        reason="inputs missing too long",
        timestamp=_T,
        expires_at=_T + timedelta(seconds=60),
        model_version="0.1.0",
        evidence_level="E1",
        data_window={"start": _T, "end": _T},
    )


def pair(truth: float, estimate: Estimate | None, variable: str = "core_temperature"):
    return SamplePair(variable=variable, truth=truth, estimate=estimate)


def compare(pairs, limit=_LIMIT, conservative_state=318.0):
    return three_case_value(
        pairs,
        variable="core_temperature",
        limit=limit,
        conservative_state=conservative_state,
    )


# --- The three cases and what each one believed -----------------------------


@pytest.mark.req("REQ-EVL-06")
def test_cases_rank_conservative_below_statetwin_below_perfect():
    # Limit 320 K: the conservative assumption (318 K) leaves 2 K of room,
    # the estimate's unfavourable end (316 K) leaves 4 K, the truth (315 K) 5 K.
    result = compare([pair(315.0, make_estimate(315.0, 314.0, 316.0))])
    assert result.samples == 1
    assert result.conservative.mean_usable == pytest.approx(2.0)
    assert result.statetwin.mean_usable == pytest.approx(4.0)
    assert result.perfect.mean_usable == pytest.approx(5.0)
    assert result.extra_vs_conservative == pytest.approx(2.0)
    assert result.perfect_potential == pytest.approx(3.0)
    assert result.value_share == pytest.approx(2.0 / 3.0)


@pytest.mark.req("REQ-EVL-06")
def test_statetwin_falls_back_to_the_conservative_case_when_the_estimate_abstains():
    # REQ-ADP-01 semantics: an abstaining estimate falls back to the fixed
    # conservative limit, never to an old or invented value.
    result = compare(
        [
            pair(315.0, make_estimate(315.0, 314.0, 316.0)),
            pair(315.0, make_abstain()),
        ]
    )
    assert result.abstained == 1
    assert result.statetwin.mean_usable == pytest.approx((4.0 + 2.0) / 2)
    assert result.conservative.mean_usable == pytest.approx(2.0)
    assert result.extra_vs_conservative == pytest.approx(1.0)
    assert result.perfect_potential == pytest.approx(3.0)


@pytest.mark.req("REQ-EVL-06")
def test_statetwin_room_matches_the_margin_engine_headroom():
    # The StateTwin case must act on exactly what the I04-7 margin engine
    # would report (REQ-MAR-01: the unfavourable end of the range).
    estimate = make_estimate(315.0, 314.0, 316.0)
    report = assess_margin(estimate=estimate, limits=[_LIMIT], now=_T, assumed_load="comparison")
    result = compare([pair(315.0, estimate)])
    assert report.strictest is not None
    assert result.statetwin.mean_usable == pytest.approx(report.strictest.headroom)


# --- Violations: acted while the truth was already past the limit -----------


@pytest.mark.req("REQ-EVL-06")
def test_violations_counted_only_when_a_case_acts_past_the_true_limit():
    # Sample 1: truth 321 K is past the 320 K limit. The conservative case
    # (room 2) and the StateTwin case (interval upper 316, room 4) both act
    # and both violate; perfect knowledge sees room 0 and does not.
    # Sample 2: truth 315 K, nobody violates.
    result = compare(
        [
            pair(321.0, make_estimate(316.0, 314.0, 316.0)),
            pair(315.0, make_estimate(315.0, 314.0, 316.0)),
        ]
    )
    assert result.conservative.violations == 1
    assert result.statetwin.violations == 1
    assert result.perfect.violations == 0
    assert result.violation_delta == 0


@pytest.mark.req("REQ-EVL-06")
def test_violation_delta_flags_extra_violations_versus_conservative():
    # TEST_PLAN section 4 guardrail ("no increase") surfaced as data: here
    # the StateTwin case acts on a bad interval while the conservative
    # assumption (322 K, past the limit) stops the product.
    result = compare(
        [pair(321.0, make_estimate(316.0, 314.0, 316.0))],
        conservative_state=322.0,
    )
    assert result.conservative.violations == 0
    assert result.statetwin.violations == 1
    assert result.violation_delta == 1


@pytest.mark.req("REQ-EVL-06")
def test_a_breached_margin_stops_the_product_and_counts_no_violation():
    # The interval's unfavourable end is past the limit: the margin engine
    # reports breached, the product stops, and the truth being past the
    # limit costs the StateTwin case nothing.
    result = compare([pair(321.0, make_estimate(321.0, 319.0, 322.0))])
    assert result.statetwin.mean_usable == pytest.approx(0.0)
    assert result.statetwin.violations == 0


# --- Direction, share edge case, input checks -------------------------------


@pytest.mark.req("REQ-EVL-06")
def test_lower_limit_mirrors_the_direction():
    limit = Limit(name="soc_min", value=280.0, unit="K", source="datasheet", direction="lower")
    result = three_case_value(
        [
            pair(285.0, make_estimate(285.0, 284.0, 286.0)),
            pair(279.0, make_estimate(284.0, 284.0, 286.0)),
        ],
        variable="core_temperature",
        limit=limit,
        conservative_state=282.0,
    )
    assert result.conservative.mean_usable == pytest.approx(2.0)
    assert result.statetwin.mean_usable == pytest.approx(4.0)
    assert result.perfect.mean_usable == pytest.approx(2.5)
    # Second sample: the truth was below the lower limit. Both the
    # conservative case (fixed room 2) and the StateTwin case (room 4 from
    # the interval's unfavourable end) acted and violated; perfect
    # knowledge saw no room and did not.
    assert result.statetwin.violations == 1
    assert result.conservative.violations == 1
    assert result.perfect.violations == 0
    assert result.violation_delta == 0


@pytest.mark.req("REQ-EVL-06")
def test_value_share_is_none_when_perfect_knowledge_adds_nothing():
    # The conservative assumption equals the truth at every sample, so
    # perfect knowledge cannot beat it; the share is meaningless (None),
    # the extra room the StateTwin case found is still reported.
    result = compare([pair(318.0, make_estimate(316.0, 314.0, 316.0))])
    assert result.perfect_potential == pytest.approx(0.0)
    assert result.value_share is None
    assert result.extra_vs_conservative == pytest.approx(2.0)


@pytest.mark.req("REQ-EVL-06")
def test_unknown_or_empty_variable_is_rejected():
    pairs = [pair(315.0, make_estimate(315.0, 314.0, 316.0), variable="other")]
    with pytest.raises(ValueError, match="core_temperature"):
        compare(pairs)
