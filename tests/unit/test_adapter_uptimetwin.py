"""UptimeTwin adapter (I08-5).

Spec section 5.6, REQ-ADP-01/02, built against the owner-approved D-06
interface pattern (the HubOS adapter, PR #58) over the six existing GET
routes. The owner's decision on the residuals question (option A): the
aggregate `residual_std` inside the fault/drift event evidence satisfies
UptimeTwin's residual need — no new service capability.

What UptimeTwin consumes and where it comes from:
- states: `GET /v1/assets/{id}/estimates` (Estimate: value, interval_90,
  validity, evidence_level) — forwarded as served, calibrated intervals
  included, never recomputed;
- residuals: the `residual_std` evidence on SENSOR_FAULT and DRIFT
  events from `GET /v1/events` — forwarded as-is, never recomputed;
- sensor health: the same fault/drift events.

REQ-ADP-01: when an estimate abstains or expires, or the service
withheld the margins, the adapter reports the product's fixed
conservative posture with the source naming the fallback — and never
reuses an old value, which is structural: every call is a fresh service
read and the adapter holds no state between calls.

REQ-ADP-02: the UptimeTwin-specific values (the conservative health
verdict name, the fallback wording) live in
`statetwin.adapters.uptimetwin` and nowhere else.

Testing seam (the HubOS adapter's choice, kept for the same reasons):
the tests run the adapter against a real `TwinHTTPServer` on loopback,
so the adapter is exercised exactly as UptimeTwin uses it — HTTP GET,
bearer token, JSON contracts — without importing service internals.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from statetwin.adapters.uptimetwin import (
    CONSERVATIVE_HEALTH_NAME,
    UptimeTwinAdapter,
    UptimeTwinAdapterError,
)
from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Event,
    EventKind,
    EvidenceLevel,
    Forecast,
    Interval,
    Margin,
    PackInfo,
    Validity,
)
from statetwin.service.app import TwinHTTPServer

T0 = datetime(2026, 12, 22, 9, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)
TOKEN = "test-token-for-uptimetwin"
BASE_URL = "http://127.0.0.1"

ASSET = Asset(
    asset_id="motor-01",
    device_type="motor",
    nameplate={},
    twinpack="motor@0.1.0",
    bindings={},
)

# The state UptimeTwin watches: the winding temperature estimate with its
# calibrated interval (the G3 noise-injected holdout coverage band), as
# the pack served it.
ESTIMATE = Estimate(
    asset_id="motor-01",
    variable="winding_temperature",
    value=352.4,
    unit="K",
    interval_90=Interval(lower=350.9, upper=354.1),
    validity=Validity.IN_DOMAIN,
    timestamp=T0,
    expires_at=T0 + timedelta(seconds=30),
    model_version="motor@0.1.0",
    evidence_level=EvidenceLevel.E4,
    data_window=WINDOW,
)

ABSTAIN = Estimate(
    asset_id="motor-01",
    variable="winding_temperature",
    value=None,
    unit="K",
    interval_90=None,
    validity=Validity.ABSTAIN,
    reason="inputs missing too long",
    timestamp=T0,
    expires_at=T0 + timedelta(seconds=30),
    model_version="motor@0.1.0",
    evidence_level=EvidenceLevel.E4,
    data_window=WINDOW,
)

FORECAST = Forecast(
    asset_id="motor-01",
    variable="winding_temperature",
    unit="K",
    times=[T0, T0 + timedelta(seconds=60)],
    values=[352.4, 353.0],
    lower_90=[350.9, 351.2],
    upper_90=[354.1, 354.9],
    assumed_load="constant:0.8pu",
    validity=Validity.IN_DOMAIN,
    model_version="motor@0.1.0",
    evidence_level=EvidenceLevel.E4,
    data_window=WINDOW,
)

MARGIN = Margin(
    asset_id="motor-01",
    limit_name="max_winding_temperature_k",
    limit_value=393.0,
    limit_source="pack limit",
    headroom=40.0,
    time_to_limit_p10=None,
    time_to_limit_p50=None,
    status="ok",
    assumed_load="constant:0.8pu",
    model_version="motor@0.1.0",
    evidence_level=EvidenceLevel.E4,
    data_window=WINDOW,
)

# The residual signal UptimeTwin consumes: the aggregate residual_std the
# engine attached to the event evidence — forwarded as-is (owner decision
# A), never recomputed.
SENSOR_FAULT = Event(
    asset_id="motor-01",
    kind=EventKind.SENSOR_FAULT,
    severity="warning",
    started_at=T0 - timedelta(seconds=10),
    evidence={"channel": "winding_temperature", "residual_std": 0.37},
)

DRIFT = Event(
    asset_id="motor-01",
    kind=EventKind.DRIFT,
    severity="warning",
    started_at=T0 - timedelta(seconds=5),
    evidence={"channel": "winding_temperature", "residual_std": 1.82},
)

OTHER_ASSET_FAULT = Event(
    asset_id="chiller-01",
    kind=EventKind.SENSOR_FAULT,
    severity="warning",
    started_at=T0 - timedelta(seconds=1),
    evidence={"channel": "supply_water", "residual_std": 9.99},
)

PACK_INFO = PackInfo(
    name="motor",
    version="0.1.0",
    device_type="motor",
    evidence_level=EvidenceLevel.E4,
)


class MutableStore:
    """A TwinStore whose answers the tests change between calls, counting reads."""

    def __init__(self) -> None:
        self.reads: list[str] = []
        self.assets_rows = [ASSET]
        self.estimates_rows = [ESTIMATE]
        self.forecasts_rows = [FORECAST]
        self.margins_rows = [MARGIN]
        self.events_rows = [SENSOR_FAULT, DRIFT, OTHER_ASSET_FAULT]
        self.models_rows = [PACK_INFO]

    def _serve(self, name: str, rows: list) -> list:
        self.reads.append(name)
        return list(rows)

    def assets(self) -> list[Asset]:
        return self._serve("assets", self.assets_rows)

    def estimates(self, asset_id: str) -> list[Estimate]:
        return self._serve(f"estimates:{asset_id}", self.estimates_rows)

    def forecasts(self, asset_id: str) -> list[Forecast]:
        return self._serve(f"forecasts:{asset_id}", self.forecasts_rows)

    def margins(self, asset_id: str) -> list[Margin]:
        return self._serve(f"margins:{asset_id}", self.margins_rows)

    def events(self) -> list[Event]:
        return self._serve("events", self.events_rows)

    def models(self) -> list[PackInfo]:
        return self._serve("models", self.models_rows)


@pytest.fixture()
def store():
    return MutableStore()


@pytest.fixture()
def server(store):
    http_server = TwinHTTPServer(("127.0.0.1", 0), store)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    yield http_server
    http_server.shutdown()
    http_server.server_close()
    thread.join(timeout=5)


@pytest.fixture()
def adapter(server) -> UptimeTwinAdapter:
    return UptimeTwinAdapter(base_url=f"{BASE_URL}:{server.server_address[1]}")


class TestTheSixReads:
    @pytest.mark.parametrize(
        ("call", "expected"),
        [
            (lambda a: a.list_assets(), [ASSET]),
            (lambda a: a.estimates("motor-01"), [ESTIMATE]),
            (lambda a: a.forecasts("motor-01"), [FORECAST]),
            (lambda a: a.margins("motor-01"), [MARGIN]),
            (lambda a: a.events(), [SENSOR_FAULT, DRIFT, OTHER_ASSET_FAULT]),
            (lambda a: a.models(), [PACK_INFO]),
        ],
    )
    def test_each_read_returns_the_typed_contract_the_service_served(self, adapter, call, expected):
        assert call(adapter) == expected


class TestStatesAreForwarded:
    @pytest.mark.req("REQ-ADP-01")
    def test_the_state_is_the_served_estimate_unchanged(self, adapter):
        # Calibrated intervals and evidence levels travel exactly as the
        # pack served them — the adapter never recomputes either.
        report = adapter.condition("motor-01", now=T0)

        assert report.status == "live"
        assert report.state == ESTIMATE
        assert report.state.interval_90 == Interval(lower=350.9, upper=354.1)
        assert report.state.evidence_level is EvidenceLevel.E4


class TestResidualsAreForwarded:
    @pytest.mark.req("REQ-ADP-01")
    def test_residual_std_is_forwarded_from_the_newest_fault_or_drift_event(self, adapter):
        # Owner decision A: the aggregate residual_std in the event
        # evidence is the residual signal. The newest event for the asset
        # is the drift at T0-5s; its 1.82 passes through untouched.
        report = adapter.condition("motor-01", now=T0)

        assert report.residual_std == 1.82

    @pytest.mark.req("REQ-ADP-01")
    def test_residual_std_is_none_when_no_fault_or_drift_event_is_served(self, server, adapter):
        server.store.events_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert report.residual_std is None

    @pytest.mark.req("REQ-ADP-01")
    def test_events_for_other_assets_do_not_count(self, server, adapter):
        server.store.events_rows = [OTHER_ASSET_FAULT]
        report = adapter.condition("motor-01", now=T0)

        assert report.sensor_health == "ok"
        assert report.residual_std is None


class TestSensorHealth:
    @pytest.mark.req("REQ-ADP-01")
    def test_a_sensor_fault_event_reports_fault(self, server, adapter):
        server.store.events_rows = [SENSOR_FAULT]
        report = adapter.condition("motor-01", now=T0)

        assert report.sensor_health == "sensor_fault"

    @pytest.mark.req("REQ-ADP-01")
    def test_a_drift_event_reports_drift(self, adapter):
        report = adapter.condition("motor-01", now=T0)

        assert report.sensor_health == "drift"

    @pytest.mark.req("REQ-ADP-01")
    def test_no_fault_or_drift_event_reports_ok(self, server, adapter):
        server.store.events_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert report.sensor_health == "ok"
        assert "no fault or drift event" in report.health_source


class TestConservativeFallback:
    @pytest.mark.req("REQ-ADP-01")
    def test_an_abstaining_estimate_falls_back_and_carries_its_reason(self, server, adapter):
        server.store.estimates_rows = [ABSTAIN]
        report = adapter.condition("motor-01", now=T0)

        assert report.status == "fallback"
        assert report.state is None
        assert report.reason == "inputs missing too long"

    @pytest.mark.req("REQ-ADP-01")
    def test_an_expired_estimate_falls_back(self, adapter):
        # Expiry is respected, not extended: the adapter judges the served
        # `expires_at` against the caller's `now`, whatever the service did.
        report = adapter.condition("motor-01", now=T0 + timedelta(seconds=31))

        assert report.status == "fallback"
        assert "expired" in report.reason

    @pytest.mark.req("REQ-ADP-01")
    def test_no_estimate_at_all_falls_back(self, server, adapter):
        server.store.estimates_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert report.status == "fallback"

    @pytest.mark.req("REQ-ADP-01")
    def test_withheld_margins_fall_back_to_the_conservative_posture(self, server, adapter):
        server.store.margins_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert report.status == "fallback"
        assert report.health_name == CONSERVATIVE_HEALTH_NAME

    @pytest.mark.req("REQ-ADP-01")
    def test_the_fallback_posture_is_always_the_fixed_conservative_one(self, server, adapter):
        server.store.estimates_rows = [ABSTAIN]
        report = adapter.condition("motor-01", now=T0)

        assert report.health_name == CONSERVATIVE_HEALTH_NAME
        assert report.sensor_health == "unknown"
        assert report.residual_std is None

    @pytest.mark.req("REQ-ADP-01")
    def test_every_call_is_a_fresh_read(self, server, adapter):
        first = adapter.condition("motor-01", now=T0)
        server.store.estimates_rows = [ABSTAIN]
        second = adapter.condition("motor-01", now=T0)

        assert first.status == "live"
        assert second.status == "fallback"

    @pytest.mark.req("REQ-ADP-01")
    def test_a_fallback_does_not_rescue_the_next_live_answer(self, server, adapter):
        server.store.estimates_rows = [ABSTAIN]
        assert adapter.condition("motor-01", now=T0).status == "fallback"

        server.store.estimates_rows = [ESTIMATE]
        assert adapter.condition("motor-01", now=T0).status == "live"

    @pytest.mark.req("REQ-ADP-01")
    def test_a_live_answer_does_not_rescue_the_next_missing_one(self, server, adapter):
        assert adapter.condition("motor-01", now=T0).status == "live"

        server.store.estimates_rows = []
        assert adapter.condition("motor-01", now=T0).status == "fallback"


class TestProductPolicyLivesHere:
    @pytest.mark.req("REQ-ADP-02")
    def test_the_conservative_posture_is_defined_in_this_adapter(self, server, adapter):
        # The fallback verdict UptimeTwin receives is the adapter's own
        # module constant — UptimeTwin naming lives only under
        # adapters/uptimetwin.
        assert CONSERVATIVE_HEALTH_NAME
        server.store.margins_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert report.health_name == CONSERVATIVE_HEALTH_NAME

    @pytest.mark.req("REQ-ADP-02")
    def test_the_adapter_lives_in_the_product_adapter_package(self):
        import statetwin.adapters.uptimetwin as module

        assert "adapters" in module.__file__.split("statetwin")[-1]
        assert "uptimetwin" in module.__file__

    @pytest.mark.req("REQ-ADP-02")
    def test_the_fallback_names_the_product(self, server, adapter):
        server.store.margins_rows = []
        report = adapter.condition("motor-01", now=T0)

        assert "UptimeTwin" in report.health_source


class TestAuthentication:
    @pytest.fixture()
    def token_server(self, store):
        http_server = TwinHTTPServer(("127.0.0.1", 0), store, auth_token=TOKEN)
        thread = threading.Thread(target=http_server.serve_forever, daemon=True)
        thread.start()
        yield http_server
        http_server.shutdown()
        http_server.server_close()
        thread.join(timeout=5)

    @pytest.mark.req("REQ-ADP-01")
    def test_the_token_comes_from_the_environment_like_the_service(self, token_server, monkeypatch):
        # I06-2 posture: the adapter reads STATETWIN_AUTH_TOKEN when no
        # explicit token is given, matching the service it talks to.
        monkeypatch.setenv("STATETWIN_AUTH_TOKEN", TOKEN)
        adapter = UptimeTwinAdapter(base_url=f"{BASE_URL}:{token_server.server_address[1]}")

        assert adapter.list_assets() == [ASSET]

    def test_a_missing_or_wrong_token_is_an_error_without_the_token_in_it(
        self, token_server, monkeypatch
    ):
        monkeypatch.delenv("STATETWIN_AUTH_TOKEN", raising=False)
        adapter = UptimeTwinAdapter(base_url=f"{BASE_URL}:{token_server.server_address[1]}")

        with pytest.raises(UptimeTwinAdapterError) as exc_info:
            adapter.list_assets()

        assert TOKEN not in str(exc_info.value)

    def test_an_explicit_token_overrides_the_environment(self, token_server, monkeypatch):
        monkeypatch.setenv("STATETWIN_AUTH_TOKEN", "the-wrong-token")
        adapter = UptimeTwinAdapter(
            base_url=f"{BASE_URL}:{token_server.server_address[1]}", token=TOKEN
        )

        assert adapter.list_assets() == [ASSET]
