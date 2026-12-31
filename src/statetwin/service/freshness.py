"""Stall behaviour at the service boundary (I06-5, REQ-SVC-04).

Spec section 5.6: if a data source stops, affected outputs become
`abstain` or expire, and the service stays up and reports the fault.

`StallGuard` is a `TwinStore` wrapper that gives any store those
properties. Three rules, in the repo's honest-result vocabulary:

- Held outputs are never served as if they were current. An estimate
  past `expires_at`, or whose data window is older than the allowed
  age, is re-published as an abstain — no value, a stated reason. A
  stale forecast becomes an abstaining empty series; a stale margin is
  not served at all (REQ-MAR-04: no sound basis, no margin — an old
  headroom must not be reused, REQ-ADP-01).
- A source that errors instead of answering is down, not empty: every
  read still returns (no data), and the fault is recorded for the
  events read. Error *messages* never travel — they can carry
  credentials (REQ-SRC-03); only the exception type is reported.
- The events read reports the fault for as long as it is active: one
  `data_source_stall` event per stalled asset, `data_source_error`
  events for recorded read failures. When fresh data arrives, both
  disappear — nothing is cached to clear later.

Timing facts, so the layers stay in their lanes: ordering late and
out-of-order measurements within the allowed delay is the engine's
measurement-time queue (REQ-ENG-05). This module handles only the
service-visible consequence — data whose window has fallen too far
behind now is stale, whatever the arrival pattern was.

The guard is deterministic given its clock and thread-safe: the service
serves one thread per request (`TwinHTTPServer`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Event,
    EventKind,
    Forecast,
    Margin,
    PackInfo,
    Validity,
)
from statetwin.service.app import TwinStore

__all__ = ["StallGuard"]


def _stale(window: DataWindow, *, now: datetime, max_data_age_s: float) -> bool:
    """True when the window's data has fallen further behind now than allowed."""
    return (now - window.end).total_seconds() > max_data_age_s


def _as_window(end: datetime) -> DataWindow:
    """A degenerate window whose end is `end`, for staleness checks on bare ends."""
    return DataWindow(start=end, end=end)


def _honest_estimate(estimate: Estimate, *, now: datetime, max_data_age_s: float) -> Estimate:
    """Serve the estimate only while it is current; otherwise abstain."""
    if estimate.validity is Validity.ABSTAIN:
        return estimate
    if now >= estimate.expires_at:
        return estimate.model_copy(
            update={
                "value": None,
                "interval_90": None,
                "validity": Validity.ABSTAIN,
                "reason": f"the estimate expired at {estimate.expires_at.isoformat()}; "
                "the data source may have stopped",
            }
        )
    if _stale(estimate.data_window, now=now, max_data_age_s=max_data_age_s):
        return estimate.model_copy(
            update={
                "value": None,
                "interval_90": None,
                "validity": Validity.ABSTAIN,
                "reason": f"the newest data ended at {estimate.data_window.end.isoformat()}, "
                f"older than the allowed {max_data_age_s:g} s",
            }
        )
    return estimate


def _honest_forecast(forecast: Forecast, *, now: datetime, max_data_age_s: float) -> Forecast:
    """A stale forecast is an abstaining empty series, never an old trajectory."""
    if forecast.validity is Validity.ABSTAIN or not _stale(
        forecast.data_window, now=now, max_data_age_s=max_data_age_s
    ):
        return forecast
    return forecast.model_copy(
        update={
            "times": [],
            "values": [],
            "lower_90": [],
            "upper_90": [],
            "validity": Validity.ABSTAIN,
        }
    )


class StallGuard:
    """A TwinStore that degrades honestly when its source stops.

    Wrap the store the service would otherwise read directly:
    `serve(StallGuard(store, max_data_age_s=30))`. Reads never raise
    because the source did — staleness and source errors are converted
    into the contract's honest shapes, and `/v1/events` (through
    `events()`) reports the fault while it is active.
    """

    def __init__(
        self,
        inner: TwinStore,
        *,
        max_data_age_s: float,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if max_data_age_s <= 0:
            raise ValueError(f"max_data_age_s must be positive, got {max_data_age_s}")
        self._inner = inner
        self._max_age = float(max_data_age_s)
        self._clock = clock or (lambda: datetime.now(UTC))
        # (asset_id, read) -> (error type, first seen); reported until the
        # same read succeeds again. Lock-guarded: one thread per request.
        self._errors: dict[tuple[str, str], tuple[str, datetime]] = {}
        self._lock = Lock()

    def _now(self) -> datetime:
        return self._clock()

    def _record(self, asset_id: str, read: str, error: Exception) -> None:
        with self._lock:
            self._errors.setdefault((asset_id, read), (type(error).__name__, self._now()))

    def _clear(self, asset_id: str, read: str) -> None:
        with self._lock:
            self._errors.pop((asset_id, read), None)

    # -- reads that pass through or degrade ---------------------------------

    def assets(self) -> list[Asset]:
        try:
            result = self._inner.assets()
        except Exception as error:
            self._record("", "assets", error)
            return []
        self._clear("", "assets")
        return result

    def models(self) -> list[PackInfo]:
        try:
            result = self._inner.models()
        except Exception as error:
            self._record("", "models", error)
            return []
        self._clear("", "models")
        return result

    def estimates(self, asset_id: str) -> list[Estimate]:
        try:
            rows = self._inner.estimates(asset_id)
        except Exception as error:
            self._record(asset_id, "estimates", error)
            return []
        self._clear(asset_id, "estimates")
        now = self._now()
        return [_honest_estimate(row, now=now, max_data_age_s=self._max_age) for row in rows]

    def forecasts(self, asset_id: str) -> list[Forecast]:
        try:
            rows = self._inner.forecasts(asset_id)
        except Exception as error:
            self._record(asset_id, "forecasts", error)
            return []
        self._clear(asset_id, "forecasts")
        now = self._now()
        return [_honest_forecast(row, now=now, max_data_age_s=self._max_age) for row in rows]

    def margins(self, asset_id: str) -> list[Margin]:
        try:
            rows = self._inner.margins(asset_id)
        except Exception as error:
            self._record(asset_id, "margins", error)
            return []
        self._clear(asset_id, "margins")
        now = self._now()
        # A margin carries no validity of its own; the honest degradation is
        # to stop serving it — an old headroom must never look current. It also
        # does not name its estimate, so a margin is withheld when any estimate
        # from the same model and data window abstains or has expired.
        unsound = {
            (estimate.model_version, estimate.data_window.end)
            for estimate in self.estimates(asset_id)
            if estimate.validity is Validity.ABSTAIN
        }
        return [
            row
            for row in rows
            if not _stale(row.data_window, now=now, max_data_age_s=self._max_age)
            and (row.model_version, row.data_window.end) not in unsound
        ]

    def events(self) -> list[Event]:
        try:
            own = self._inner.events()
        except Exception as error:
            self._record("", "events", error)
            own = []
        else:
            self._clear("", "events")
        return [*own, *self._fault_events()]

    # -- fault reporting -----------------------------------------------------

    def _fault_events(self) -> list[Event]:
        """The faults active right now: staleness per asset, then read errors."""
        now = self._now()
        faults: list[Event] = []
        for asset in self.assets():
            stall = self._stall(asset.asset_id, now)
            if stall is not None:
                started_at, last_data_at = stall
                faults.append(
                    Event(
                        asset_id=asset.asset_id,
                        kind=EventKind.ABSTAIN,
                        severity="warning",
                        started_at=started_at,
                        evidence={
                            "cause": "data_source_stall",
                            "last_data_at": last_data_at.isoformat(),
                            "max_data_age_s": self._max_age,
                        },
                    )
                )
        with self._lock:
            recorded = sorted(self._errors.items())
        for (asset_id, read), (error_type, seen_at) in recorded:
            faults.append(
                Event(
                    asset_id=asset_id,
                    kind=EventKind.SENSOR_FAULT,
                    severity="error",
                    started_at=seen_at,
                    evidence={
                        "cause": "data_source_error",
                        "read": read,
                        "error": error_type,
                    },
                )
            )
        return faults

    def _stall(self, asset_id: str, now: datetime) -> tuple[datetime, datetime] | None:
        """When the asset's freshest stale data went stale, and what it ended at."""
        ends = [
            row.data_window.end
            for rows in (
                self.estimates(asset_id),
                self.forecasts(asset_id),
                self.margins(asset_id),
            )
            for row in rows
        ]
        stale = [
            end for end in ends if _stale(_as_window(end), now=now, max_data_age_s=self._max_age)
        ]
        if not stale:
            return None
        # The freshest stale window: when it crossed the age bound is when
        # this stall episode began.
        last_data_at = max(stale)
        return last_data_at + timedelta(seconds=self._max_age), last_data_at
