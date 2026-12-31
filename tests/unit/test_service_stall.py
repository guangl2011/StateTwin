"""Service behaviour when data stops, arrives late or returns (I06-5).

REQ-SVC-04: if a data source stops, affected outputs become `abstain` or
expire, the service stays up and reports the fault. The tests drive a
`StallGuard` — a TwinStore wrapper the service can sit behind — through
the three phases: fresh data passes through untouched; data that stopped
(the guard's clock runs past expiry or past the allowed data age) is
never served as if it were current; and when the source returns, the
outputs and the fault report come back. A store that raises instead of
answering is treated the same way: reads answer, and the fault appears
on the events read.

HTTP round-trips prove the "stays up" half: every endpoint answers 200
with honest payloads while the source is down.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection

import pytest

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    EventKind,
    EvidenceLevel,
    Forecast,
    Interval,
    Margin,
    PackInfo,
    Validity,
)
from statetwin.service import StallGuard, TwinStore
from statetwin.service.app import TwinHTTPServer

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)
MAX_AGE_S = 30.0

ASSET = Asset(
    asset_id="bess-01",
    device_type="battery",
    nameplate={},
    twinpack="bess@0.1.0",
    bindings={},
)

PACK_INFO = PackInfo(
    name="bess",
    version="0.1.0",
    device_type="battery",
    evidence_level=EvidenceLevel.E1,
)


def an_estimate(**overrides: object) -> Estimate:
    """A fresh in-domain estimate; overrides retime or reshape it."""
    fields: dict[str, object] = {
        "asset_id": "bess-01",
        "variable": "cell_core_temperature_max",
        "value": 298.0,
        "unit": "K",
        "interval_90": Interval(lower=296.0, upper=300.0),
        "validity": Validity.IN_DOMAIN,
        "timestamp": T0,
        "expires_at": T0 + timedelta(seconds=3600),
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    fields.update(overrides)
    return Estimate(**fields)  # type: ignore[arg-type]


def a_forecast(**overrides: object) -> Forecast:
    fields: dict[str, object] = {
        "asset_id": "bess-01",
        "variable": "cell_core_temperature_max",
        "unit": "K",
        "times": [T0, T0 + timedelta(seconds=60)],
        "values": [298.0, 299.0],
        "lower_90": [296.0, 296.5],
        "upper_90": [300.0, 301.5],
        "assumed_load": "constant:0kW",
        "validity": Validity.IN_DOMAIN,
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    fields.update(overrides)
    return Forecast(**fields)  # type: ignore[arg-type]


def a_margin(**overrides: object) -> Margin:
    fields: dict[str, object] = {
        "asset_id": "bess-01",
        "limit_name": "max_core_temperature",
        "limit_value": 331.15,
        "limit_source": "assumption: generic LFP core limit",
        "headroom": 31.15,
        "status": "ok",
        "assumed_load": "constant:0kW",
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    fields.update(overrides)
    return Margin(**fields)  # type: ignore[arg-type]


class FakeStore:
    """A TwinStore whose outputs all share one data window."""

    def __init__(self, *, raise_on_read: bool = False) -> None:
        self.raise_on_read = raise_on_read
        self.estimates_ = [an_estimate()]
        self.forecasts_ = [a_forecast()]
        self.margins_ = [a_margin()]

    def assets(self) -> list[Asset]:
        if self.raise_on_read:
            raise RuntimeError("source down")
        return [ASSET]

    def estimates(self, asset_id: str) -> list[Estimate]:
        if self.raise_on_read:
            raise RuntimeError("source down")
        return self.estimates_ if asset_id == "bess-01" else []

    def forecasts(self, asset_id: str) -> list[Forecast]:
        if self.raise_on_read:
            raise RuntimeError("source down")
        return self.forecasts_ if asset_id == "bess-01" else []

    def margins(self, asset_id: str) -> list[Margin]:
        if self.raise_on_read:
            raise RuntimeError("source down")
        return self.margins_ if asset_id == "bess-01" else []

    def events(self) -> list:  # noqa: ANN201 - the base store is untyped here
        if self.raise_on_read:
            raise RuntimeError("source down")
        return []

    def models(self) -> list[PackInfo]:
        if self.raise_on_read:
            raise RuntimeError("source down")
        return [PACK_INFO]


class Clock:
    """A mutable clock the tests advance by hand."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def clock() -> Clock:
    return Clock(T0 + timedelta(seconds=10))


@pytest.fixture()
def store(clock: Clock) -> FakeStore:
    return FakeStore()


@pytest.fixture()
def guard(clock: Clock, store: FakeStore) -> StallGuard:
    return StallGuard(store, max_data_age_s=MAX_AGE_S, clock=clock)


def test_the_guard_fits_the_service_seam(guard: StallGuard):
    # The service reads whatever fits the TwinStore shape; the guard must too.
    assert isinstance(guard, TwinStore)


@pytest.mark.req("REQ-SVC-04")
def test_fresh_data_passes_through_untouched(guard: StallGuard, store: FakeStore):
    assert guard.estimates("bess-01") == store.estimates("bess-01")
    assert guard.forecasts("bess-01") == store.forecasts("bess-01")
    assert guard.margins("bess-01") == store.margins("bess-01")
    assert guard.models() == store.models()
    assert guard.assets() == store.assets()
    # No fault to report while everything is fresh.
    assert guard.events() == []


@pytest.mark.req("REQ-SVC-04")
def test_an_expired_estimate_becomes_abstain(clock: Clock, guard: StallGuard):
    clock.now = T0 + timedelta(seconds=45)  # past expires_at (30 s grace on age)

    served = guard.estimates("bess-01")
    assert len(served) == 1
    expired = served[0]
    assert expired.validity is Validity.ABSTAIN
    assert expired.value is None
    assert expired.interval_90 is None
    assert expired.reason, "an abstaining estimate always says why"
    assert expired.asset_id == "bess-01"
    assert expired.variable == "cell_core_temperature_max"


@pytest.mark.req("REQ-SVC-04")
def test_data_older_than_the_allowed_age_becomes_abstain(clock: Clock, guard: StallGuard):
    # The estimate itself has not expired, but its data window is stale.
    clock.now = T0 + timedelta(seconds=MAX_AGE_S + 5)

    served = guard.estimates("bess-01")
    assert served[0].validity is Validity.ABSTAIN
    assert served[0].value is None
    assert str(MAX_AGE_S) in served[0].reason or "30" in served[0].reason


@pytest.mark.req("REQ-SVC-04")
def test_a_stale_forecast_becomes_an_abstaining_empty_series(clock: Clock, guard: StallGuard):
    clock.now = T0 + timedelta(seconds=MAX_AGE_S + 5)

    served = guard.forecasts("bess-01")
    assert len(served) == 1
    stale = served[0]
    assert stale.validity is Validity.ABSTAIN
    assert stale.times == []
    assert stale.values == []
    assert stale.lower_90 == []
    assert stale.upper_90 == []


@pytest.mark.req("REQ-SVC-04")
def test_a_stale_margin_is_not_served(clock: Clock, guard: StallGuard):
    # No sound basis, no margin: an old headroom is never passed off as
    # current (REQ-MAR-04, REQ-ADP-01). Empty list, not a stale number.
    clock.now = T0 + timedelta(seconds=MAX_AGE_S + 5)
    assert guard.margins("bess-01") == []


@pytest.mark.req("REQ-SVC-04")
def test_a_stopped_source_is_reported_on_the_events_read(clock: Clock, guard: StallGuard):
    clock.now = T0 + timedelta(seconds=MAX_AGE_S + 5)

    faults = [event for event in guard.events() if event.asset_id == "bess-01"]
    assert faults, "a stalled source must be reported"
    fault = faults[0]
    assert fault.kind is EventKind.ABSTAIN
    assert fault.evidence["cause"] == "data_source_stall"
    assert fault.evidence["last_data_at"].startswith("2026-12-17T12:00:00")
    # The fault began when the data went past the allowed age.
    assert fault.started_at == T0 + timedelta(seconds=MAX_AGE_S)


@pytest.mark.req("REQ-SVC-04")
def test_late_data_within_the_allowed_age_is_still_served(clock: Clock, guard: StallGuard):
    # Late but within the allowed age: served as it is; the measurement-time
    # ordering itself is the engine's job (REQ-ENG-05), not the service's.
    clock.now = T0 + timedelta(seconds=MAX_AGE_S - 1)
    assert guard.estimates("bess-01")[0].validity is Validity.IN_DOMAIN
    assert guard.forecasts("bess-01")[0].values == [298.0, 299.0]
    assert guard.margins("bess-01")[0].headroom == 31.15
    assert guard.events() == []


@pytest.mark.req("REQ-SVC-04")
def test_when_the_source_returns_the_fault_clears(
    clock: Clock, guard: StallGuard, store: FakeStore
):
    clock.now = T0 + timedelta(seconds=MAX_AGE_S + 5)
    assert guard.events(), "the stall is reported while the source is down"

    # The source returns: a fresh output lands in the store.
    fresh_end = T0 + timedelta(minutes=10)
    store.estimates_ = [
        an_estimate(
            timestamp=fresh_end,
            expires_at=fresh_end + timedelta(seconds=3600),
            data_window=DataWindow(start=fresh_end - timedelta(seconds=60), end=fresh_end),
        )
    ]
    store.forecasts_ = [
        a_forecast(
            times=[fresh_end, fresh_end + timedelta(seconds=60)],
            values=[298.5, 299.5],
            lower_90=[296.5, 297.0],
            upper_90=[300.5, 302.0],
            data_window=DataWindow(start=fresh_end - timedelta(seconds=60), end=fresh_end),
        )
    ]
    store.margins_ = [
        a_margin(data_window=DataWindow(start=fresh_end - timedelta(seconds=60), end=fresh_end))
    ]
    clock.now = fresh_end + timedelta(seconds=10)

    assert guard.estimates("bess-01")[0].validity is Validity.IN_DOMAIN
    assert guard.forecasts("bess-01")[0].values == [298.5, 299.5]
    assert guard.margins("bess-01")[0].headroom == 31.15
    assert guard.events() == []


@pytest.mark.req("REQ-SVC-04")
def test_a_raising_store_still_answers_and_reports(clock: Clock):
    # The source does not merely go silent — it errors. Every read must
    # still answer (with no data) and the fault must be reported.
    clock.now = T0 + timedelta(seconds=10)
    guard = StallGuard(FakeStore(raise_on_read=True), max_data_age_s=MAX_AGE_S, clock=clock)

    assert guard.assets() == []
    assert guard.estimates("bess-01") == []
    assert guard.forecasts("bess-01") == []
    assert guard.margins("bess-01") == []
    assert guard.models() == []

    faults = guard.events()
    assert faults, "an erroring source must be reported"
    assert all(event.evidence["cause"] == "data_source_error" for event in faults)
    assert all(event.evidence["error"] == "RuntimeError" for event in faults)
    # The error message never travels: it could carry credentials (REQ-SRC-03).
    assert all("source down" not in str(event.evidence) for event in faults)


@pytest.mark.req("REQ-SVC-04")
def test_the_service_stays_up_behind_a_stalled_source(clock: Clock, store: FakeStore):
    # Full HTTP round trip: with the source stalled, every endpoint still
    # answers 200 with an honest payload, and /v1/events reports the fault.
    clock = Clock(T0 + timedelta(seconds=MAX_AGE_S + 5))
    guard = StallGuard(store, max_data_age_s=MAX_AGE_S, clock=clock)
    http_server = TwinHTTPServer(("127.0.0.1", 0), guard)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    try:
        conn = HTTPConnection(http_server.server_address[0], http_server.server_address[1])
        try:
            for path in [
                "/v1/assets",
                "/v1/assets/bess-01/estimates",
                "/v1/assets/bess-01/forecasts",
                "/v1/assets/bess-01/margins",
                "/v1/events",
                "/v1/models",
            ]:
                conn.request("GET", path)
                response = conn.getresponse()
                assert response.status == 200, path
                body = json.loads(response.read())
                assert body is not None

            conn.request("GET", "/v1/assets/bess-01/estimates")
            estimates = json.loads(conn.getresponse().read())
            assert estimates[0]["validity"] == "abstain"
            assert estimates[0]["value"] is None

            conn.request("GET", "/v1/assets/bess-01/margins")
            assert json.loads(conn.getresponse().read()) == []

            conn.request("GET", "/v1/events")
            events = json.loads(conn.getresponse().read())
            assert any(event["evidence"].get("cause") == "data_source_stall" for event in events)
        finally:
            conn.close()
    finally:
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=5)


@pytest.mark.req("REQ-SVC-04", "REQ-MAR-04")
def test_no_margin_is_served_once_its_estimate_has_expired():
    """The data can be young enough while the estimate itself has expired."""
    store = FakeStore()
    store.estimates_ = [an_estimate(expires_at=T0 + timedelta(seconds=5))]
    guard = StallGuard(store, max_data_age_s=MAX_AGE_S, clock=lambda: T0 + timedelta(seconds=10))
    assert guard.estimates("bess-01")[0].validity is Validity.ABSTAIN
    assert guard.margins("bess-01") == []
