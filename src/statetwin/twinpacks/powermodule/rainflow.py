"""Rainflow cycle counting per ASTM E1049-85 section 5.4.4 (I07-4, REQ-PWM-02).

The estimator publishes `thermal_cycle_count` by cycle size; this module is
the counting method, implemented to the standard's own rules and proved
against its worked example (the nine-point history -2, 1, -3, 5, -1, 3,
-4, 4, -2, which counts 3 -> 0.5, 4 -> 1.5, 6 -> 0.5, 8 -> 1.0, 9 -> 0.5,
four cycles in all). Counting is deterministic, so the pack's result must
match the published example exactly.

The batch function is the reference; `RainflowCounter` feeds points as
they arrive and recounts the same history, so the two always agree.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence


def turning_points(series: Sequence[float]) -> list[float]:
    """Reduce a history to its peaks and valleys (the standard's reversals).

    Consecutive equal values collapse to one point, and any point that
    continues the previous direction is dropped; the first and last
    points of the reduced history are always kept — the standard treats
    them as reversals.
    """
    if not series:
        return []
    deduped: list[float] = []
    for value in series:
        value = float(value)
        if not deduped or value != deduped[-1]:
            deduped.append(value)
    if len(deduped) <= 2:
        return deduped
    reduced = [deduped[0]]
    for prev, cur, nxt in zip(deduped, deduped[1:], deduped[2:], strict=False):
        if (cur - prev) * (nxt - cur) < 0.0:
            reduced.append(cur)
    reduced.append(deduped[-1])
    return reduced


def rainflow_cycles(series: Sequence[float]) -> list[tuple[float, float]]:
    """Count (range, count) cycles in one history, ASTM E1049-85 5.4.4.1.

    Each result is one `(range, count)` pair: 1.0 for a closed (full)
    cycle, 0.5 for an open (half) one. The rules, with X the newest
    range and Y the one before it:

    - X < Y: X stays open — read the next point;
    - X >= Y and Y contains the starting point S: count Y as a half
      cycle, discard S, and move S to Y's second point;
    - X >= Y otherwise: count Y as a full cycle and discard its two
      points;
    - out of data: every remaining range counts as a half cycle.
    """
    stack: list[float] = []
    cycles: list[tuple[float, float]] = []
    for point in turning_points(series):
        stack.append(point)
        while len(stack) >= 3:
            x_range = abs(stack[-1] - stack[-2])
            y_range = abs(stack[-2] - stack[-3])
            if x_range < y_range:
                break
            if len(stack) == 3:
                # Y involves the starting point: half cycle, S moves on.
                cycles.append((y_range, 0.5))
                stack.pop(0)
            else:
                cycles.append((y_range, 1.0))
                del stack[-3:-1]
    cycles.extend((abs(b - a), 0.5) for a, b in zip(stack, stack[1:], strict=False))
    return cycles


def cycles_by_range(cycles: Iterable[tuple[float, float]]) -> dict[float, float]:
    """Tally cycles by their exact range (the published example's table)."""
    tally: dict[float, float] = {}
    for rng, count in cycles:
        tally[rng] = tally.get(rng, 0.0) + count
    return tally


class RainflowCounter:
    """A cycle counter fed one junction-temperature point at a time.

    Supervision feeds each estimated junction temperature as it is
    published; `counts_by_range()` recounts the turning points seen so
    far, so the incremental count always equals the batch count over the
    same history. The recount is linear in the history's turning points
    per call — fine for supervision windows, and it keeps one counting
    implementation instead of two that could drift.
    """

    def __init__(self) -> None:
        self._turnings: list[float] = []

    def update(self, value: float) -> None:
        """Feed one point; a non-reversal replaces the provisional last."""
        value = float(value)
        if not self._turnings:
            self._turnings.append(value)
            return
        if value == self._turnings[-1]:
            return  # a flat changes no range
        if len(self._turnings) == 1:
            self._turnings.append(value)
            return
        prev, last = self._turnings[-2], self._turnings[-1]
        if (last - prev) * (value - last) < 0.0:
            self._turnings.append(value)
        else:
            self._turnings[-1] = value

    def counts_by_range(self) -> dict[float, float]:
        """Cycles by exact range over the history fed so far."""
        return cycles_by_range(rainflow_cycles(self._turnings))

    def total(self) -> float:
        """The total cycle count over the history fed so far."""
        return sum(count for _, count in rainflow_cycles(self._turnings))
