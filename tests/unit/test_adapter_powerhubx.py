"""HubOS adapter (I07-6).

Spec section 5.6, REQ-ADP-01/02, built against the owner-approved D-06
interface: six read-only methods over the six existing GET routes, typed
contracts as shapes, bearer authentication matching the I06-2 service
posture, no adapter-side caching, and a named conservative fallback.

REQ-ADP-01: when an estimate abstains or expires, or the service withheld
the margins, the adapter reports the product's fixed conservative limit
with `limit_source` naming the fallback — and never reuses an old value,
which is structural: every call is a fresh service read and the adapter
holds no state between calls.

REQ-ADP-02: the PowerHubX-specific values (the conservative-limit name
and value, the fallback wording) live in `statetwin.adapters.powerhubx`
and nowhere else.

Testing seam (D-06 LEAST CERTAIN row 7 left this to the builder): the
tests run the adapter against a real `TwinHTTPServer` on loopback, so the
adapter is exercised exactly as HubOS uses it — HTTP GET, bearer token,
JSON contracts — without importing service internals.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from statetwin.adapters.powerhubx import (
    CONSERVATIVE_LIMIT_NAME,
    CONSERVATIVE_LIMIT_PER_UNIT,
    HubOSAdapter,
    HubOSAdapterError,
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

T0 = datetime(2026, 12, 18, 9, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)
TOKEN = "test-token-for-hubos"
BASE_URL = "http://127.0.0.1"

ASSET = Asset(
    asset_id="tx-01",
    device_type="transformer",
    nameplate={},
    twinpack="transformer@0.1.0",
    bindings={},
)

ESTIMATE = Estimate(
    asset_id="tx-01",
    variable="hot_spot_temperature",
    value=330.0,
    unit="K",
    interval_90=Interval(lower=328.0, upper=333.0),
    validity=Validity.IN_DOMAIN,
    timestamp=T0,
    expires_at=T0 + timedelta(seconds=30),
    model_version="transformer@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

ABSTAIN = Estimate(
    asset_id="tx-01",
    variable="hot_spot_temperature",
    value=None,
    unit="K",
    interval_90=None,
    validity=Validity.ABSTAIN,
    reason="inputs missing too long",
    timestamp=T0,
    expires_at=T0 + timedelta(seconds=30),
    model_version="transformer@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

FORECAST = Forecast(
    asset_id="tx-01",
    variable="hot_spot_temperature",
    unit="K",
    times=[T0, T0 + timedelta(seconds=60)],
    values=[330.0, 331.0],
    lower_90=[328.0, 328.5],
    upper_90=[333.0, 334.5],
    assumed_load="constant:1.0pu",
    validity=Validity.IN_DOMAIN,
    model_version="transformer@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

MARGIN = Margin(
    asset_id="tx-01",
    limit_name="max_hot_spot_temperature_k",
    limit_value=363.0,
    limit_source="pack limit",
    headroom=30.0,
    time_to_limit_p10=None,
    time_to_limit_p50=None,
    status="ok",
    assumed_load="constant:1.0pu",
    model_version="transformer@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

EVENT = Event(
    asset_id="tx-01",
    kind=EventKind.LIMIT_WARNING,
    severity="warning",
    started_at=T0,
    evidence={},
)

PACK_INFO = PackInfo(
    name="transformer",
    version="0.1.0",
    device_type="transformer",
    evidence_level=EvidenceLevel.E1,
)


class MutableStore:
    """A TwinStore whose answers the tests change between calls, counting reads."""

    def __init__(self) -> None:
        self.reads: list[str] = []
        self.assets_rows = [ASSET]
        self.estimates_rows = [ESTIMATE]
        self.forecasts_rows = [FORECAST]
        self.margins_rows = [MARGIN]
        self.events_rows = [EVENT]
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
def adapter(server) -> HubOSAdapter:
    return HubOSAdapter(base_url=f"{BASE_URL}:{server.server_address[1]}")


class TestTheSixReads:
    @pytest.mark.parametrize(
        ("call", "expected"),
        [
            (lambda a: a.list_assets(), [ASSET]),
            (lambda a: a.estimates("tx-01"), [ESTIMATE]),
            (lambda a: a.forecasts("tx-01"), [FORECAST]),
            (lambda a: a.margins("tx-01"), [MARGIN]),
            (lambda a: a.events(), [EVENT]),
            (lambda a: a.models(), [PACK_INFO]),
        ],
    )
    def test_each_read_returns_the_typed_contract_the_service_served(self, adapter, call, expected):
        assert call(adapter) == expected


class TestLivePlanningMargin:
    @pytest.mark.req("REQ-ADP-01")
    def test_a_current_answer_reports_the_served_margin_unchanged(self, adapter):
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "live"
        assert report.limit_name == "max_hot_spot_temperature_k"
        assert report.limit_value == 363.0
        assert report.limit_source == "pack limit"
        assert report.headroom == 30.0
        assert report.margin == MARGIN

    @pytest.mark.req("REQ-MAR-05")
    def test_below_e4_the_margin_may_not_relax_a_limit(self, adapter):
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.may_relax_limit is False

    @pytest.mark.req("REQ-MAR-05")
    def test_at_e4_the_flag_follows_the_served_evidence_level(self, server, adapter):
        # The flag is forwarded from the evidence level the service served,
        # not recomputed: raising the served level raises the flag.
        server.store.margins_rows = [MARGIN.model_copy(update={"evidence_level": EvidenceLevel.E4})]
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.may_relax_limit is True


class TestConservativeFallback:
    @pytest.mark.req("REQ-ADP-01")
    def test_withheld_margins_fall_back_to_the_conservative_limit(self, server, adapter):
        # StallGuard withholds a stale margin by not serving it (REQ-MAR-04);
        # HubOS must plan on the product's fixed conservative limit, not on
        # an old value.
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "fallback"
        assert report.limit_name == CONSERVATIVE_LIMIT_NAME
        assert report.limit_value == CONSERVATIVE_LIMIT_PER_UNIT
        assert report.headroom == 0.0
        assert report.margin is None
        assert report.may_relax_limit is False

    @pytest.mark.req("REQ-ADP-01")
    def test_the_fallback_limit_source_names_the_fallback(self, server, adapter):
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert "fallback" in report.limit_source

    @pytest.mark.req("REQ-ADP-01")
    def test_an_abstaining_estimate_falls_back_and_carries_its_reason(self, server, adapter):
        server.store.estimates_rows = [ABSTAIN]
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "fallback"
        assert report.limit_value == CONSERVATIVE_LIMIT_PER_UNIT
        assert report.reason == "inputs missing too long"
        assert "fallback" in report.limit_source

    @pytest.mark.req("REQ-ADP-01")
    def test_an_expired_estimate_falls_back(self, server, adapter):
        # Expiry is respected, not extended: the adapter judges the served
        # `expires_at` against the caller's `now`, whatever the service did.
        report = adapter.planning_margin("tx-01", now=T0 + timedelta(seconds=31))

        assert report.status == "fallback"
        assert "expired" in report.reason

    @pytest.mark.req("REQ-ADP-01")
    def test_no_estimate_at_all_falls_back(self, server, adapter):
        server.store.estimates_rows = []
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "fallback"
        assert report.limit_value == CONSERVATIVE_LIMIT_PER_UNIT
        assert "no estimate" in report.reason

    @pytest.mark.req("REQ-ADP-01")
    def test_the_fallback_is_always_the_fixed_conservative_limit(self, server, adapter):
        # The fallback limit is the adapter's own constant, never something
        # computed from the failed state.
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.limit_value == CONSERVATIVE_LIMIT_PER_UNIT
        assert report.limit_name == CONSERVATIVE_LIMIT_NAME


class TestNeverReusesAValue:
    @pytest.mark.req("REQ-ADP-01")
    def test_every_call_is_a_fresh_read(self, server, adapter):
        # No adapter-side cache: each planning_margin performs its own
        # service reads, so the answer tracks the service, not history.
        first = adapter.planning_margin("tx-01", now=T0)
        reads_after_first = len(server.store.reads)
        assert reads_after_first > 0

        second = adapter.planning_margin("tx-01", now=T0)

        assert second == first
        assert len(server.store.reads) > reads_after_first

    @pytest.mark.req("REQ-ADP-01")
    def test_a_fallback_does_not_rescue_the_next_live_answer(self, server, adapter):
        server.store.margins_rows = []
        assert adapter.planning_margin("tx-01", now=T0).status == "fallback"

        server.store.margins_rows = [MARGIN]
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "live"
        assert report.margin == MARGIN

    @pytest.mark.req("REQ-ADP-01")
    def test_a_live_answer_does_not_rescue_the_next_missing_one(self, server, adapter):
        assert adapter.planning_margin("tx-01", now=T0).status == "live"

        server.store.margins_rows = []
        server.store.estimates_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.status == "fallback"
        assert report.margin is None


class TestProductPolicyLivesHere:
    @pytest.mark.req("REQ-ADP-02")
    def test_the_conservative_limit_is_defined_in_this_adapter(self, server, adapter):
        # The fallback values HubOS receives are the adapter's own module
        # constants — PowerHubX naming lives only under adapters/powerhubx.
        assert CONSERVATIVE_LIMIT_NAME
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert report.limit_name == CONSERVATIVE_LIMIT_NAME
        assert report.limit_value == CONSERVATIVE_LIMIT_PER_UNIT

    @pytest.mark.req("REQ-ADP-02")
    def test_the_adapter_lives_in_the_product_adapter_package(self):
        import statetwin.adapters.powerhubx as module

        assert "adapters" in module.__file__.split("statetwin")[-1]
        assert "powerhubx" in module.__file__

    @pytest.mark.req("REQ-ADP-02")
    def test_the_fallback_names_the_product(self, server, adapter):
        server.store.margins_rows = []
        report = adapter.planning_margin("tx-01", now=T0)

        assert "PowerHubX" in report.limit_source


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
        adapter = HubOSAdapter(base_url=f"{BASE_URL}:{token_server.server_address[1]}")

        assert adapter.list_assets() == [ASSET]

    def test_a_missing_or_wrong_token_is_an_error_without_the_token_in_it(
        self, token_server, monkeypatch
    ):
        monkeypatch.delenv("STATETWIN_AUTH_TOKEN", raising=False)
        adapter = HubOSAdapter(base_url=f"{BASE_URL}:{token_server.server_address[1]}")

        with pytest.raises(HubOSAdapterError) as exc_info:
            adapter.list_assets()

        assert TOKEN not in str(exc_info.value)

    def test_an_explicit_token_overrides_the_environment(self, token_server, monkeypatch):
        monkeypatch.setenv("STATETWIN_AUTH_TOKEN", "the-wrong-token")
        adapter = HubOSAdapter(base_url=f"{BASE_URL}:{token_server.server_address[1]}", token=TOKEN)

        assert adapter.list_assets() == [ASSET]
