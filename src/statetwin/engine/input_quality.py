"""Input quality: late and out-of-order measurements (I04-2, REQ-ENG-05).

Spec section 5.3: "Check quality and time" runs before the filter sees a
measurement. Late and out-of-order deliveries are handled by measurement
time: everything within the allowed delay is applied in measurement-time
order — exactly the estimate an on-time feed would have produced — and
anything beyond the delay is dropped and counted, never applied late and
never passed off as an estimate of the present.

The queue and driver are pack-agnostic (REQ-ENG-01): they move
`(measured_at, received_at, u, y)` tuples and never see a pack.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

import numpy as np

from statetwin.engine.ukf import UnscentedKalmanFilter


class Disposition(StrEnum):
    """What a queue did with one submitted measurement."""

    ACCEPTED = "accepted"
    DROPPED_LATE = "dropped_late"


@dataclass(frozen=True)
class InputQualityCounts:
    """How many measurements were submitted, used, and dropped as too late."""

    submitted: int = 0
    accepted: int = 0
    dropped_late: int = 0


@dataclass
class TimedMeasurement:
    """One measurement with its two clocks and the filter's in/outputs.

    `measured_at` is when the value was true of the equipment; `received_at`
    is when it reached us. `u` is the input the measurement responded to and
    `y` the measurement vector, both in SI units as the filter expects.
    """

    measured_at: datetime
    received_at: datetime
    u: np.ndarray
    y: np.ndarray


def _aware(moment: datetime, what: str) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")
    return moment


@dataclass
class MeasurementTimeQueue:
    """Buffers measurements and releases them in measurement-time order.

    The watermark is `now - max_delay`: a measurement is due when its
    measurement time has passed the watermark, because after that no later
    out-of-order arrival can still precede it. A submission beyond the
    allowed delay (measured-to-received, or older than the watermark after
    a backlog) is dropped and counted — applying it late would publish a
    past state as a present one.
    """

    max_delay: timedelta
    _heap: list[tuple[datetime, int, TimedMeasurement]] = field(default_factory=list, init=False)
    _counter: int = field(default=0, init=False, repr=False)  # heap tie-break, arrival order
    _watermark: datetime | None = field(default=None, init=False, repr=False)
    _submitted: int = field(default=0, init=False, repr=False)
    _accepted: int = field(default=0, init=False, repr=False)
    _dropped: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        if self.max_delay <= timedelta(0):
            raise ValueError(f"max_delay must be positive, got {self.max_delay}")

    @property
    def counts(self) -> InputQualityCounts:
        return InputQualityCounts(
            submitted=self._submitted, accepted=self._accepted, dropped_late=self._dropped
        )

    def submit(self, measurement: TimedMeasurement) -> Disposition:
        """Accept one measurement into the buffer, or drop it as too late."""
        _aware(measurement.measured_at, "measured_at")
        _aware(measurement.received_at, "received_at")
        self._submitted += 1
        if measurement.received_at - measurement.measured_at > self.max_delay or (
            self._watermark is not None and measurement.measured_at < self._watermark
        ):
            self._dropped += 1
            return Disposition.DROPPED_LATE
        self._accepted += 1
        self._counter += 1
        heapq.heappush(self._heap, (measurement.measured_at, self._counter, measurement))
        return Disposition.ACCEPTED

    def due(self, now: datetime) -> list[TimedMeasurement]:
        """Pop every measurement the watermark has closed, in time order."""
        _aware(now, "now")
        watermark = now - self.max_delay
        if self._watermark is None or watermark > self._watermark:
            self._watermark = watermark
        due: list[TimedMeasurement] = []
        while self._heap and self._heap[0][0] <= self._watermark:
            due.append(heapq.heappop(self._heap)[2])
        return due


class MeasurementTimeFilter:
    """Drives a filter on measurement time instead of arrival time.

    Each `process(now, u)` advances the wrapped filter to the watermark
    `now - max_delay`: every buffered measurement at or before it is
    predicted-and-updated at its own measurement time (using its own `u`),
    then one trailing predict with `u` brings the state to the watermark.
    The filter's state therefore always corresponds to a single instant,
    whatever the arrival pattern was.
    """

    def __init__(
        self, filter_: UnscentedKalmanFilter, *, max_delay: timedelta, start: datetime
    ) -> None:
        """`start` is the instant the wrapped filter's initial state describes."""
        _aware(start, "start")
        self.filter = filter_
        self.queue = MeasurementTimeQueue(max_delay=max_delay)
        self._filter_time: datetime = start

    @property
    def counts(self) -> InputQualityCounts:
        return self.queue.counts

    @property
    def filter_time(self) -> datetime | None:
        """The instant the filter state corresponds to (None before the first process)."""
        return self._filter_time

    def submit(self, measurement: TimedMeasurement) -> Disposition:
        return self.queue.submit(measurement)

    def process(self, now: datetime, u: np.ndarray) -> None:
        """Apply everything the watermark has closed, up to `now - max_delay`."""
        _aware(now, "now")
        watermark = now - self.queue.max_delay
        if self._filter_time is not None and watermark < self._filter_time:
            raise ValueError(
                f"now {now} is behind the filter time {self._filter_time}; "
                "processing time must not go backwards"
            )
        for measurement in self.queue.due(now):
            self._advance_to(measurement.measured_at, measurement.u)
            self.filter.update(measurement.u, measurement.y)
        self._advance_to(watermark, np.asarray(u, dtype=float))
        self._filter_time = watermark

    def _advance_to(self, moment: datetime, u: np.ndarray) -> None:
        if self._filter_time is None:
            self._filter_time = moment
            return
        dt = (moment - self._filter_time).total_seconds()
        if dt > 0:
            self.filter.predict(u, dt)
        self._filter_time = moment
