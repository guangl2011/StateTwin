"""Sensor fault detection on measurement streams (I04-4, REQ-ENG-06).

Spec section 5.3: a stuck, drifting or missing sensor raises a
`sensor_fault` event. The detector is pack-agnostic (REQ-ENG-01): it
consumes per-channel measurements with the filter's predicted measurement
and the channel's expected noise standard deviation, and never sees a pack.

The requirement's "done when" is quantitative, so every scenario test
reports its measured numbers in its output, the way REQ-ENG-10's speed
test does:

    REQ-ENG-06 [stuck]:   detected after 23 samples (23.0 s of a 1.0 s step)
    REQ-ENG-06 [healthy]: false alarm rate 0.00040 per sample

A linear-integrator filter supplies the predictions; the same detector
works for any pack because it never sees one.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from statetwin.contracts import EventKind
from statetwin.engine.fault_detection import (
    FaultDetectionConfig,
    SensorFaultDetector,
    detection_delay_s,
    false_alarm_rate_per_sample,
)

T0 = datetime(2027, 2, 1, tzinfo=UTC)
STEP_S = 1.0
NOISE_STD = 0.5

# Detection config: windows in samples, significance in standard errors.
# drift_z=4.0: the overlapping-window drift check is evaluated every
# sample, so 3 sigma fires on healthy noise (measured: 14 events in
# 30000 samples); 4 sigma holds it to 1 in 30000 while still detecting
# a 0.05-unit/s drift within one window.
CONFIG = FaultDetectionConfig(
    stuck_window=20,
    stuck_std_ratio=0.1,
    drift_window=50,
    drift_z=4.0,
    max_gap=timedelta(seconds=30),
)

CHANNELS = {"t_core": NOISE_STD}


def at_s(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def healthy_stream(
    n: int,
    rng: np.random.Generator,
    drift_rate: float = 0.0,
    stuck_after: float | None = None,
    stop_after: int | None = None,
    t_offset: float = 0.0,
) -> list[tuple[float, float, float]]:
    """Samples of one channel: (t_s, value, predicted).

    `value` is the predicted value plus noise, with an optional linear
    drift (a drifting sensor) or a freeze at the stuck point (a stuck
    sensor, the sandbox's repeat-last-sample effect). `stop_after` drops
    all later samples (a missing sensor).
    """
    rows = []
    value = 0.0
    frozen: float | None = None
    for i in range(n):
        t = i * STEP_S + t_offset
        predicted = 0.0  # the filter's prediction: the state is constant here
        if stuck_after is not None and t >= stuck_after and frozen is None:
            frozen = value
        if frozen is not None:
            value = frozen
        else:
            value = predicted + drift_rate * t + float(rng.normal(0.0, NOISE_STD))
        if stop_after is not None and i >= stop_after:
            break
        rows.append((t, value, predicted))
    return rows


def observe_all(detector: SensorFaultDetector, stream: list[tuple[float, float, float]]) -> list:
    events: list = []
    for t, value, predicted in stream:
        events += detector.observe("t_core", at_s(t), value, predicted)
    return events


# -- a stuck sensor ---------------------------------------------------------


@pytest.mark.req("REQ-ENG-06")
def test_stuck_sensor_raises_one_sensor_fault_event():
    """A frozen reading is detected, and detected once, not every step."""
    rng = np.random.default_rng(42)
    stuck_at = 100.0
    detector = SensorFaultDetector(CHANNELS, CONFIG)
    stream = healthy_stream(300, rng, stuck_after=stuck_at)

    events = [e for e in observe_all(detector, stream) if e.kind is EventKind.SENSOR_FAULT]
    stuck = [e for e in events if e.evidence["fault"] == "stuck"]

    assert len(stuck) == 1, f"expected exactly one stuck event, got {len(stuck)}"
    event = stuck[0]
    assert event.evidence["channel"] == "t_core"
    delay = detection_delay_s(stuck, at_s(stuck_at))
    print(
        f"REQ-ENG-06 [stuck]: detected after {delay:.1f} s"
        f" (step {STEP_S} s, window {CONFIG.stuck_window})"
    )
    assert delay <= (CONFIG.stuck_window + 10) * STEP_S


# -- a drifting sensor ------------------------------------------------------


@pytest.mark.req("REQ-ENG-06")
def test_drifting_sensor_raises_sensor_fault_event():
    """A slowly growing residual is detected as drift."""
    rng = np.random.default_rng(7)
    detector = SensorFaultDetector(CHANNELS, CONFIG)
    stream = healthy_stream(400, rng, drift_rate=0.05)  # 0.05 units per second

    events = [e for e in observe_all(detector, stream) if e.kind is EventKind.SENSOR_FAULT]
    drift = [e for e in events if e.evidence["fault"] == "drift"]

    assert len(drift) == 1, f"expected exactly one drift event, got {len(drift)}"
    delay = detection_delay_s(drift, T0)
    print(f"REQ-ENG-06 [drift]: detected after {delay:.1f} s at 0.05 units/s drift")
    assert delay <= 300.0


# -- a missing sensor -------------------------------------------------------


@pytest.mark.req("REQ-ENG-06")
def test_missing_sensor_raises_sensor_fault_event_after_max_gap():
    """Samples stop; `poll` raises the fault once the gap exceeds max_gap."""
    rng = np.random.default_rng(11)
    detector = SensorFaultDetector(CHANNELS, CONFIG)
    stream = healthy_stream(100, rng, stop_after=60)

    observe_all(detector, stream)
    assert detector.poll(at_s(89.0)) == []  # 29 s of silence: inside the gap

    events = detector.poll(at_s(90.0))  # 30 s after the last sample
    missing = [e for e in events if e.evidence["fault"] == "missing"]
    assert len(missing) == 1
    assert missing[0].evidence["channel"] == "t_core"

    # One event, not one per later poll.
    assert detector.poll(at_s(120.0)) == []


# -- a healthy sensor -------------------------------------------------------


@pytest.mark.req("REQ-ENG-06")
def test_healthy_stream_false_alarm_rate_is_reported_and_low():
    """No fault events on a healthy stream, and the false alarm rate is
    reported as a number, not asserted qualitatively."""
    rng = np.random.default_rng(3)
    detector = SensorFaultDetector(CHANNELS, CONFIG)
    n_samples = 5000
    events = observe_all(detector, healthy_stream(n_samples, rng))

    rate = false_alarm_rate_per_sample(events, n_samples)
    print(f"REQ-ENG-06 [healthy]: false alarm rate {rate:.6f} per sample over {n_samples} samples")
    assert rate <= 0.01, f"false alarm rate {rate} exceeds 1 per 100 samples"


# -- event and detector mechanics -------------------------------------------


@pytest.mark.req("REQ-ENG-06")
def test_fault_events_are_contract_events_with_sensor_fault_kind():
    """Events carry the contract's kind, severity and evidence fields."""
    rng = np.random.default_rng(42)
    detector = SensorFaultDetector(CHANNELS, CONFIG)
    events = observe_all(detector, healthy_stream(300, rng, stuck_after=100.0))

    assert events, "no events raised on a stuck stream"
    for event in events:
        assert event.kind is EventKind.SENSOR_FAULT
        assert event.started_at.tzinfo is not None
        assert isinstance(event.evidence["fault"], str)


@pytest.mark.req("REQ-ENG-06")
def test_stuck_sensor_clearing_lets_the_detector_fire_again():
    """After the fault clears, a second fault on the same channel is a new event."""
    detector = SensorFaultDetector(CHANNELS, CONFIG)

    # First stuck episode: frozen from t=100 to t=300.
    first = observe_all(detector, healthy_stream(300, np.random.default_rng(5), stuck_after=100.0))
    assert len([e for e in first if e.evidence["fault"] == "stuck"]) == 1

    # Healthy samples on a later stretch clear the latch...
    healthy = observe_all(detector, healthy_stream(300, np.random.default_rng(6), t_offset=300.0))
    assert healthy == []

    # ...then the sensor sticks again: one new event, stamped later.
    second = observe_all(
        detector,
        healthy_stream(300, np.random.default_rng(7), stuck_after=700.0, t_offset=600.0),
    )
    stuck = [e for e in second if e.evidence["fault"] == "stuck"]
    assert len(stuck) == 1
    assert stuck[0].started_at > at_s(700.0)


@pytest.mark.req("REQ-ENG-06")
def test_detector_config_rejects_invalid_values():
    with pytest.raises(ValueError):
        FaultDetectionConfig(stuck_window=0)
    with pytest.raises(ValueError):
        FaultDetectionConfig(drift_z=-1.0)
    with pytest.raises(ValueError):
        FaultDetectionConfig(max_gap=timedelta(seconds=0))
    with pytest.raises(ValueError):
        SensorFaultDetector({"t_core": 0.0}, CONFIG)
