"""Sensor fault detection on measurement streams (I04-4, REQ-ENG-06).

Spec section 5.3: a stuck, drifting or missing sensor raises a
`sensor_fault` event. This module is that detection, and it is
pack-agnostic (REQ-ENG-01): `observe` consumes one channel's measurement
value, the filter's predicted measurement for it, and the channel's
expected noise standard deviation — never a pack or a device name.

Three faults, from the same physical causes the sandbox's sensor model
simulates (docs/SANDBOX.md section 5):

- `stuck` — the sensor repeats its last sampled value. Detected when the
  residuals of the last `stuck_window` samples are all tightly clustered
  relative to their expected noise: the recent sample standard deviation
  has collapsed below `stuck_std_ratio` of the expected sigma. Real
  noise never collapses like that; a frozen reading does.
- `drift` — the residual grows with time. Detected when a weighted
  linear slope over the last `drift_window` residuals exceeds `drift_z`
  standard errors of the slope estimate, so the threshold is stated in
  noise units, not device units. The check runs every sample, so a
  single positive window must be confirmed by the next one before the
  event fires — two consecutive positives — which holds the healthy
  false alarm rate far below one event per thousand samples while
  costing one sample of detection delay.
- `missing` — samples stop. Raised by `poll`, not `observe`: once the
  gap since a channel's last sample exceeds `max_gap`, the channel is
  declared missing. (The engine already drops measurements beyond its
  allowed delay, REQ-ENG-05; this covers a sensor that stops sending.)

A fault event is raised once per fault episode: it latches until the
channel recovers — recovery means neither the stuck check nor the drift
check is positive any more (the same tests that raised the fault must
clear it) — so a persistent fault produces one event, not one per
sample. Every event is a contract `Event` with kind `sensor_fault`,
severity `warning`, and evidence naming the channel, the fault, and the
numbers that triggered it.

Deterministic: the detector draws nothing (AGENTS.md rule 5 — the
thresholds are compared, never sampled).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from statetwin.contracts import Event, EventKind

__all__ = [
    "FaultDetectionConfig",
    "SensorFaultDetector",
    "detection_delay_s",
    "false_alarm_rate_per_sample",
]

# The number of residual samples each detector keeps per channel: enough
# for the longer window plus slack, so windows are filled from a deque
# without unbounded growth.
_HISTORY_MULTIPLIER = 4


@dataclass(frozen=True)
class FaultDetectionConfig:
    """Thresholds of the three fault checks, in noise units where possible.

    `stuck_window` and `drift_window` are sample counts; `stuck_std_ratio`
    compares the recent residual spread with the expected sigma;
    `drift_z` is the slope's significance in standard errors; `max_gap`
    is the silence after which a channel is missing.
    """

    stuck_window: int = 20
    stuck_std_ratio: float = 0.1
    drift_window: int = 50
    drift_z: float = 3.0
    max_gap: timedelta = timedelta(seconds=60)

    def __post_init__(self) -> None:
        if not isinstance(self.max_gap, timedelta) or self.max_gap <= timedelta(0):
            raise ValueError(f"max_gap must be a positive timedelta, got {self.max_gap}")
        for name in ("stuck_std_ratio", "drift_z"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError(f"{name} must be a positive finite number, got {value}")
        for name in ("stuck_window", "drift_window"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 2:
                raise ValueError(f"{name} must be an integer >= 2, got {value!r}")


@dataclass
class _ChannelState:
    """Rolling residual history and latch state for one channel."""

    noise_std: float
    residuals: deque[tuple[datetime, float]] = field(default_factory=deque)
    # The fault currently latched for this channel, if any: the evidence
    # of the event already raised. A new event waits for recovery.
    active_fault: str | None = None
    # A drift window seen positive once, awaiting the confirming window.
    pending_drift: bool = False
    last_seen: datetime | None = None
    missing_raised: bool = False


class SensorFaultDetector:
    """Detects stuck, drifting and missing sensors from residual streams.

    Fed one sample per channel per step — the measurement value, the
    filter's predicted measurement, and the channel's expected noise
    sigma — it raises contract `Event`s of kind `sensor_fault`. It holds
    no filter state and sees no pack (REQ-ENG-01); the caller supplies
    predictions from whatever filter it runs.
    """

    def __init__(
        self,
        channel_noise_std: dict[str, float],
        config: FaultDetectionConfig | None = None,
        asset_id: str = "",
    ) -> None:
        self._config = config if config is not None else FaultDetectionConfig()
        self._asset_id = asset_id
        self._channels: dict[str, _ChannelState] = {}
        for name, sigma in channel_noise_std.items():
            if not math.isfinite(sigma) or sigma <= 0.0:
                raise ValueError(
                    f"noise std for {name!r} must be a positive finite number, got {sigma}"
                )
            self._channels[name] = _ChannelState(noise_std=sigma)

    @property
    def config(self) -> FaultDetectionConfig:
        return self._config

    def observe(
        self,
        channel: str,
        at: datetime,
        value: float,
        predicted: float,
    ) -> list[Event]:
        """One sample of one channel; returns any fault events it triggers.

        `predicted` is the measurement the filter expected: the residual
        is `value - predicted`. A sample for an unknown channel is a
        programming error and raises.
        """
        state = self._channels.get(channel)
        if state is None:
            raise KeyError(f"unknown channel {channel!r}; known: {sorted(self._channels)}")
        residual = value - predicted
        state.last_seen = at

        events: list[Event] = []
        # A live sample ends a missing episode before any residual check:
        # the channel is talking again.
        if state.missing_raised:
            state.missing_raised = False
            state.active_fault = None

        state.residuals.append((at, residual))
        keep = _HISTORY_MULTIPLIER * max(self._config.stuck_window, self._config.drift_window)
        while len(state.residuals) > keep:
            state.residuals.popleft()

        if state.active_fault is None:
            fault = self._check_stuck(state) or self._check_drift(state)
            if fault == "stuck":
                # A collapsed spread under live noise is essentially
                # impossible, so stuck needs no confirming window.
                state.pending_drift = False
                state.active_fault = fault
                events.append(self._event(channel, at, fault, state))
            elif fault == "drift":
                if state.pending_drift:
                    state.pending_drift = False
                    state.active_fault = fault
                    events.append(self._event(channel, at, fault, state))
                else:
                    state.pending_drift = True
            else:
                state.pending_drift = False
        else:
            stuck_positive = self._check_stuck(state) is not None
            drift_positive = self._check_drift(state) is not None
            if not stuck_positive and not drift_positive:
                # Recovery: the checks that raised the fault no longer
                # see it. Re-arm; a real persistent fault keeps them
                # positive and stays latched.
                state.active_fault = None
                state.pending_drift = False
            elif state.active_fault == "drift" and stuck_positive:
                # A window straddling a freeze has a step-shaped slope,
                # so drift fires first; once the spread collapses the
                # evidence says stuck — correct the classification.
                state.active_fault = "stuck"
                events.append(self._event(channel, at, "stuck", state))
            elif state.active_fault == "stuck" and drift_positive and not stuck_positive:
                # Mirror case: a frozen sensor that starts moving again
                # with a trend is drifting, not recovered.
                state.active_fault = "drift"
                events.append(self._event(channel, at, "drift", state))
        return events

    def poll(self, now: datetime) -> list[Event]:
        """Raise `missing` events for channels silent past `max_gap`.

        Call it on the engine's clock — silence never triggers anything
        by itself, because `observe` only sees samples that arrive.
        """
        events: list[Event] = []
        for channel, state in sorted(self._channels.items()):
            if state.last_seen is None or state.active_fault is not None:
                continue
            if now - state.last_seen > self._config.max_gap:
                state.active_fault = "missing"
                state.missing_raised = True
                events.append(
                    Event(
                        asset_id=self._asset_id,
                        kind=EventKind.SENSOR_FAULT,
                        severity="warning",
                        started_at=now,
                        evidence={
                            "channel": channel,
                            "fault": "missing",
                            "gap_s": (now - state.last_seen).total_seconds(),
                            "max_gap_s": self._config.max_gap.total_seconds(),
                        },
                    )
                )
        return events

    def _check_stuck(self, state: _ChannelState) -> str | None:
        window = self._config.stuck_window
        if len(state.residuals) < window:
            return None
        recent = [r for _, r in list(state.residuals)[-window:]]
        spread = float(np.std(recent, ddof=1))
        if spread < self._config.stuck_std_ratio * state.noise_std:
            return "stuck"
        return None

    def _check_drift(self, state: _ChannelState) -> str | None:
        window = self._config.drift_window
        if len(state.residuals) < window:
            return None
        recent = list(state.residuals)[-window:]
        # Seconds since the first sample of the window, so the slope is
        # in units per second and the intercept drops out.
        t0 = recent[0][0]
        times = np.array([(t - t0).total_seconds() for t, _ in recent])
        values = np.array([r for _, r in recent])
        t_mean = float(times.mean())
        t_ss = float(((times - t_mean) ** 2).sum())
        if t_ss == 0.0:
            return None
        slope = float(((times - t_mean) * (values - values.mean())).sum() / t_ss)
        slope_std = state.noise_std / math.sqrt(t_ss)
        if abs(slope) > self._config.drift_z * slope_std:
            return "drift"
        return None

    def _event(self, channel: str, at: datetime, fault: str, state: _ChannelState) -> Event:
        recent = [r for _, r in list(state.residuals)][-self._config.drift_window :]
        spread = float(np.std(recent, ddof=1)) if len(recent) > 1 else 0.0
        evidence: dict[str, float | str | int] = {
            "channel": channel,
            "fault": fault,
            "window": self._config.stuck_window if fault == "stuck" else self._config.drift_window,
            "residual_std": spread,
            "noise_std": state.noise_std,
        }
        return Event(
            asset_id=self._asset_id,
            kind=EventKind.SENSOR_FAULT,
            severity="warning",
            started_at=at,
            evidence=evidence,
        )


def detection_delay_s(events: list[Event], fault_start: datetime) -> float:
    """Detection delay in seconds: first sensor_fault event minus fault start.

    The reporting half of REQ-ENG-06's "done when" — the delay is a
    number in the test output, not a qualitative claim.
    """
    fault_events = [e for e in events if e.kind is EventKind.SENSOR_FAULT]
    if not fault_events:
        raise ValueError("no sensor_fault events to measure a delay from")
    first = min(e.started_at for e in fault_events)
    delay = (first - fault_start).total_seconds()
    if delay < 0.0:
        raise ValueError(
            f"first event at {first.isoformat()} precedes fault start {fault_start.isoformat()}"
        )
    return delay


def false_alarm_rate_per_sample(events: list[Event], n_samples: int) -> float:
    """False alarm rate: sensor_fault events on a healthy stream per sample.

    The other reported number of REQ-ENG-06's "done when": on a stream
    with no fault, any event is a false alarm, and the rate — not just
    the claim "low" — goes into the test output.
    """
    if n_samples <= 0:
        raise ValueError(f"n_samples must be positive, got {n_samples}")
    false_alarms = sum(1 for e in events if e.kind is EventKind.SENSOR_FAULT)
    return false_alarms / n_samples
