"""Input quality: late and out-of-order measurements (I04-2, REQ-ENG-05).

The queue releases measurements in measurement-time order and drops —
counting — anything that arrives beyond the allowed delay. The filter
driver advances only to the watermark `now - max_delay`, so a measurement
within the delay window is always applied at its own measurement time:
a late-but-allowed delivery gives exactly the posterior an on-time
delivery would have given. A linear integrator serves as the model; the
same queue works for any pack because it never sees one.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from statetwin.engine.input_quality import (
    Disposition,
    InputQualityCounts,
    MeasurementTimeFilter,
    MeasurementTimeQueue,
    TimedMeasurement,
)
from statetwin.engine.ukf import UnscentedKalmanFilter

MAX_DELAY = timedelta(seconds=60)
T0 = datetime(2027, 2, 1, tzinfo=UTC)


def integrator_filter() -> UnscentedKalmanFilter:
    """A one-state integrator, x' = x + u*dt, measured directly."""
    return UnscentedKalmanFilter(
        names=["x"],
        initial_mean=[0.0],
        initial_cov=[[1.0]],
        process_noise=[[1e-9]],
        measurement_noise=[[1e-9]],
        predict=lambda x, u, dt: x + u * dt,
        measure=lambda x, u: x,
    )


def timed(
    measured_at: float,
    value: float,
    received_at: float | None = None,
    u: float = 0.0,
) -> TimedMeasurement:
    """One measurement `measured_at` seconds after T0, by default on time."""
    return TimedMeasurement(
        measured_at=T0 + timedelta(seconds=measured_at),
        received_at=T0 + timedelta(seconds=received_at if received_at is not None else measured_at),
        u=np.array([u]),
        y=np.array([value]),
    )


def run_in_order(measurements: list[TimedMeasurement], u: float = 0.0) -> np.ndarray:
    """The reference posterior: the same measurements applied in time order.

    Mirrors the driver's semantics: each measurement's `u` advances the
    model up to its own measurement time, and the final `u` (default 0)
    advances to the end.
    """
    ukf = integrator_filter()
    previous = T0
    for m in sorted(measurements, key=lambda m: m.measured_at):
        dt = (m.measured_at - previous).total_seconds()
        if dt > 0:
            ukf.predict(np.array([m.u[0]]), dt)
        ukf.update(m.u, m.y)
        previous = m.measured_at
    return ukf.mean


# -- the queue ------------------------------------------------------------


@pytest.mark.req("REQ-ENG-05")
def test_queue_releases_only_measurements_the_delay_window_has_closed():
    queue = MeasurementTimeQueue(max_delay=MAX_DELAY)
    queue.submit(timed(50, 5.0))
    # Watermark at now=100 s is 40 s: the measurement at 50 s is not due yet.
    assert queue.due(T0 + timedelta(seconds=100)) == []
    due = queue.due(T0 + timedelta(seconds=110))
    assert [m.y[0] for m in due] == [5.0]


@pytest.mark.req("REQ-ENG-05")
def test_queue_releases_out_of_order_arrivals_in_measurement_time():
    queue = MeasurementTimeQueue(max_delay=MAX_DELAY)
    queue.submit(timed(30, 3.0))
    queue.submit(timed(10, 1.0))
    queue.submit(timed(20, 2.0))
    due = queue.due(T0 + timedelta(seconds=90))
    assert [m.y[0] for m in due] == [1.0, 2.0, 3.0]


@pytest.mark.req("REQ-ENG-05")
def test_measurement_beyond_the_allowed_delay_is_dropped_and_counted():
    queue = MeasurementTimeQueue(max_delay=MAX_DELAY)
    # 61 s from measurement to receipt: one second beyond the allowance.
    assert queue.submit(timed(10, 1.0, received_at=71.0)) is Disposition.DROPPED_LATE
    assert queue.due(T0 + timedelta(seconds=90)) == []
    assert queue.counts == InputQualityCounts(submitted=1, accepted=0, dropped_late=1)


@pytest.mark.req("REQ-ENG-05")
def test_measurement_older_than_the_watermark_can_no_longer_be_applied():
    """A backlogged measurement whose time has passed is dropped, not applied late."""
    queue = MeasurementTimeQueue(max_delay=MAX_DELAY)
    queue.due(T0 + timedelta(seconds=200))  # the watermark moves to 140 s
    assert queue.submit(timed(0, 1.0)) is Disposition.DROPPED_LATE
    assert queue.counts == InputQualityCounts(submitted=1, accepted=0, dropped_late=1)


@pytest.mark.req("REQ-ENG-05")
def test_queue_rejects_naive_timestamps_and_non_positive_delay():
    queue = MeasurementTimeQueue(max_delay=MAX_DELAY)
    naive = timed(10, 1.0)
    object.__setattr__(naive, "measured_at", naive.measured_at.replace(tzinfo=None))
    with pytest.raises(ValueError, match="timezone-aware"):
        queue.submit(naive)
    with pytest.raises(ValueError, match="max_delay"):
        MeasurementTimeQueue(max_delay=timedelta(0))


# -- the filter driver ------------------------------------------------------


@pytest.mark.req("REQ-ENG-05")
def test_late_but_allowed_measurement_equals_on_time_delivery():
    """Within the delay window, arrival time must not change the estimate."""
    on_time = MeasurementTimeFilter(integrator_filter(), max_delay=MAX_DELAY, start=T0)
    late = MeasurementTimeFilter(integrator_filter(), max_delay=MAX_DELAY, start=T0)
    for f in (on_time, late):
        f.submit(timed(10, 1.0, u=1.0))
    # The same second measurement: delivered on time, and 44 s late — still
    # inside the 60 s allowance. Both are processed at now = 90 s, when the
    # watermark (30 s) has closed over both measurement times.
    on_time.submit(timed(20, 2.0, received_at=20.0, u=1.0))
    late.submit(timed(20, 2.0, received_at=64.0, u=1.0))
    on_time.process(T0 + timedelta(seconds=90), u=np.array([0.0]))
    late.process(T0 + timedelta(seconds=90), u=np.array([0.0]))
    np.testing.assert_allclose(late.filter.mean, on_time.filter.mean)
    np.testing.assert_allclose(late.filter.covariance, on_time.filter.covariance)


@pytest.mark.req("REQ-ENG-05")
def test_out_of_order_stream_is_applied_in_measurement_time():
    """The posterior equals the one an in-order feed would have produced."""
    measurements = [timed(30, 3.0, u=1.0), timed(10, 1.0, u=1.0), timed(20, 2.0, u=1.0)]
    f = MeasurementTimeFilter(integrator_filter(), max_delay=MAX_DELAY, start=T0)
    for m in measurements:
        f.submit(m)
    f.process(T0 + timedelta(seconds=90), u=np.array([0.0]))
    np.testing.assert_allclose(f.filter.mean, run_in_order(measurements))


@pytest.mark.req("REQ-ENG-05")
def test_measurement_beyond_the_delay_never_reaches_the_filter():
    measurements = [timed(10, 1.0, u=1.0), timed(20, 2.0, u=1.0)]
    f = MeasurementTimeFilter(integrator_filter(), max_delay=MAX_DELAY, start=T0)
    f.submit(measurements[0])
    f.submit(timed(20, 2.0, received_at=81.0, u=1.0))  # 61 s late: dropped
    f.process(T0 + timedelta(seconds=90), u=np.array([0.0]))
    np.testing.assert_allclose(f.filter.mean, run_in_order(measurements[:1]))
    assert f.counts == InputQualityCounts(submitted=2, accepted=1, dropped_late=1)


@pytest.mark.req("REQ-ENG-05")
def test_the_filter_holds_the_watermark_between_processes():
    """After processing, the state corresponds to now - max_delay."""
    f = MeasurementTimeFilter(integrator_filter(), max_delay=MAX_DELAY, start=T0)
    f.submit(timed(10, 1.0, u=1.0))
    f.process(T0 + timedelta(seconds=90), u=np.array([0.0]))
    # The trailing predict ran to the 30 s watermark with u = 0.
    np.testing.assert_allclose(f.filter.mean, run_in_order([timed(10, 1.0, u=1.0)]))
    assert f.filter_time == T0 + timedelta(seconds=30)
