"""REQ-PWM-02: the pack's rainflow counting matches the published example.

The published example is the worked rainflow case in ASTM E1049-85
(Standard Practices for Cycle Counting in Fatigue Analysis, reapproved
2017), section 5.4.4: the nine-point history

    -2, 1, -3, 5, -1, 3, -4, 4, -2

counts one full cycle of range 4 and half cycles of ranges 3, 4, 8, 9,
8 and 6 — by range: 3 -> 0.5, 4 -> 1.5, 6 -> 0.5, 8 -> 1.0, 9 -> 0.5,
four cycles in all. The check is exact: counting is deterministic, so
any deviation is an implementation defect (acceptance/metrics.yaml,
`rainflow_reference_example_exact_match` and
`thermal_cycle_count_mismatch`).
"""

from __future__ import annotations

import pytest

from statetwin.twinpacks.powermodule import RainflowCounter, rainflow_cycles

ASTM_EXAMPLE = [-2.0, 1.0, -3.0, 5.0, -1.0, 3.0, -4.0, 4.0, -2.0]

# The published count, by range: (range, count). Retrieved from the
# standard's worked example (section 5.4.4); every source consulted
# agrees on these numbers.
ASTM_COUNTS = {3.0: 0.5, 4.0: 1.5, 6.0: 0.5, 8.0: 1.0, 9.0: 0.5}


def _counts_by_range(cycles: list[tuple[float, float]]) -> dict[float, float]:
    tally: dict[float, float] = {}
    for rng, count in cycles:
        tally[rng] = tally.get(rng, 0.0) + count
    return tally


@pytest.mark.req("REQ-PWM-02")
def test_rainflow_matches_the_astm_example_exactly() -> None:
    """The ASTM E1049-85 section 5.4.4 worked example, reproduced exactly."""
    tally = _counts_by_range(rainflow_cycles(ASTM_EXAMPLE))
    assert tally == ASTM_COUNTS


@pytest.mark.req("REQ-PWM-02")
def test_rainflow_total_cycle_count_matches_the_example() -> None:
    """Four cycles in all: 0.5 + 1.5 + 0.5 + 1.0 + 0.5."""
    total = sum(count for _, count in rainflow_cycles(ASTM_EXAMPLE))
    assert total == pytest.approx(4.0)


@pytest.mark.req("REQ-PWM-02")
def test_turning_point_reduction_drops_non_reversals() -> None:
    """A series with flats and collinear runs reduces to the same reversals."""
    padded = [-2.0, -2.0, -1.0, 0.0, 1.0, 0.5, 0.0, -3.0, -2.0, 5.0, -1.0, 3.0, -4.0, 4.0, -2.0]
    tally = _counts_by_range(rainflow_cycles(padded))
    # The padded series reduces to the ASTM history (the 0.5 and 0.0
    # between 1 and -3 are collinear; the repeated -2 is a flat), so the
    # count is the published one.
    assert tally == ASTM_COUNTS


@pytest.mark.req("REQ-PWM-02")
def test_the_incremental_counter_agrees_with_the_batch_count() -> None:
    """Feeding the series point by point gives the published count too."""
    counter = RainflowCounter()
    for value in ASTM_EXAMPLE:
        counter.update(value)
    assert counter.counts_by_range() == ASTM_COUNTS
    assert counter.total() == pytest.approx(4.0)


@pytest.mark.req("REQ-PWM-02")
def test_a_constant_series_counts_no_cycles() -> None:
    counter = RainflowCounter()
    for value in (350.0, 350.0, 350.0):
        counter.update(value)
    assert rainflow_cycles([350.0, 350.0, 350.0]) == []
    assert counter.total() == 0.0


@pytest.mark.req("REQ-PWM-02")
def test_a_single_ramp_counts_one_half_cycle() -> None:
    cycles = rainflow_cycles([300.0, 320.0])
    assert len(cycles) == 1
    rng, count = cycles[0]
    assert rng == pytest.approx(20.0)
    assert count == pytest.approx(0.5)


@pytest.mark.req("REQ-PWM-02")
def test_counter_counts_by_exact_range_in_kelvin() -> None:
    """A square-ish junction series counts the ranges it actually swung.

    Trace of 350, 380, 355, 385, 350 under the ASTM 5.4.4.1 rules: the
    355->385 swing (30 >= 25) closes the 380->355 range as one full
    cycle; the final 350 closes the opening 350->385 swing as a half
    (it contains the start), and the residue adds the second 35 half.
    """
    counter = RainflowCounter()
    for value in (350.0, 380.0, 355.0, 385.0, 350.0):
        counter.update(value)
    assert counter.counts_by_range() == {25.0: pytest.approx(1.0), 35.0: pytest.approx(1.0)}
    assert counter.total() == pytest.approx(2.0)
