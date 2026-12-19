"""Read-only REST service (I06-1).

REQ-SVC-01: the service offers only read operations on estimates,
forecasts, margins, events and model information. The route-table test
lists every route the service exposes and asserts each one is a read;
the behavioural tests then prove the complement — every route answers
GET and refuses every write method with 405 — so the table cannot drift
from what the running service actually does.

The store is faked: I06-1 builds the service and its read routes, not
the wiring to the engine, which lands with the later I06 tasks.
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
    Event,
    EventKind,
    EvidenceLevel,
    Forecast,
    Interval,
    Margin,
    PackInfo,
    Validity,
)
from statetwin.service import Route, TwinStore, list_routes
from statetwin.service.app import TwinHTTPServer

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)

ASSET = Asset(
    asset_id="bess-01",
    device_type="battery",
    nameplate={},
    twinpack="bess@0.1.0",
    bindings={},
)

ESTIMATE = Estimate(
    asset_id="bess-01",
    variable="cell_core_temperature_max",
    value=298.0,
    unit="K",
    interval_90=Interval(lower=296.0, upper=300.0),
    validity=Validity.IN_DOMAIN,
    timestamp=T0,
    expires_at=T0 + timedelta(seconds=30),
    model_version="bess-pack@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

FORECAST = Forecast(
    asset_id="bess-01",
    variable="cell_core_temperature_max",
    unit="K",
    times=[T0, T0 + timedelta(seconds=60)],
    values=[298.0, 299.0],
    lower_90=[296.0, 296.5],
    upper_90=[300.0, 301.5],
    assumed_load="constant:0kW",
    validity=Validity.IN_DOMAIN,
    model_version="bess-pack@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

MARGIN = Margin(
    asset_id="bess-01",
    limit_name="max_core_temperature",
    limit_value=331.15,
    limit_source="assumption: generic LFP core limit",
    headroom=31.15,
    status="ok",
    assumed_load="constant:0kW",
    model_version="bess-pack@0.1.0",
    evidence_level=EvidenceLevel.E1,
    data_window=WINDOW,
)

EVENT = Event(
    asset_id="bess-01",
    kind=EventKind.SENSOR_FAULT,
    severity="warning",
    started_at=T0,
    evidence={"channel": "surface_temperature_1"},
)

PACK_INFO = PackInfo(
    name="bess",
    version="0.1.0",
    device_type="battery",
    evidence_level=EvidenceLevel.E1,
)


class FakeStore:
    """A TwinStore with fixed results; unknown assets have no data."""

    def assets(self) -> list[Asset]:
        return [ASSET]

    def estimates(self, asset_id: str) -> list[Estimate]:
        return [ESTIMATE] if asset_id == "bess-01" else []

    def forecasts(self, asset_id: str) -> list[Forecast]:
        return [FORECAST] if asset_id == "bess-01" else []

    def margins(self, asset_id: str) -> list[Margin]:
        return [MARGIN] if asset_id == "bess-01" else []

    def events(self) -> list[Event]:
        return [EVENT]

    def models(self) -> list[PackInfo]:
        return [PACK_INFO]


def test_the_fake_store_fits_the_service_seam():
    # The service reads whatever fits the TwinStore shape; the fake must too.
    assert isinstance(FakeStore(), TwinStore)


@pytest.mark.req("REQ-SVC-01")
def test_every_route_is_a_read_operation():
    routes = list_routes()
    assert routes, "the service must expose the spec 5.6 endpoints"
    assert all(route.method == "GET" for route in routes)


@pytest.mark.req("REQ-SVC-01")
def test_the_spec_56_endpoints_exist():
    paths = {route.path for route in list_routes()}
    assert paths == {
        "/v1/assets",
        "/v1/assets/{asset_id}/estimates",
        "/v1/assets/{asset_id}/forecasts",
        "/v1/assets/{asset_id}/margins",
        "/v1/events",
        "/v1/models",
    }


@pytest.fixture()
def server():
    http_server = TwinHTTPServer(("127.0.0.1", 0), FakeStore())
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    yield http_server
    http_server.shutdown()
    http_server.server_close()
    thread.join(timeout=5)


def request(
    server: TwinHTTPServer, method: str, path: str, body: bytes | None = None
) -> tuple[int, bytes, HTTPConnection.response_headers]:  # type: ignore[name-defined]
    conn = HTTPConnection(server.server_address[0], server.server_address[1])
    try:
        conn.request(method, path, body=body)
        response = conn.getresponse()
        return response.status, response.read(), response.headers
    finally:
        conn.close()


@pytest.mark.req("REQ-SVC-01")
@pytest.mark.parametrize("route", list_routes(), ids=lambda route: route.name)
def test_each_route_answers_get_and_refuses_post(server, route: Route):
    path = route.path.replace("{asset_id}", "bess-01")
    status, body, headers = request(server, "GET", path)
    assert status == 200
    assert headers["Content-Type"] == "application/json"
    assert json.loads(body)  # every route returns a JSON document

    status, _, headers = request(server, "POST", path, body=b"{}")
    assert status == 405
    assert headers["Allow"] == "GET"


@pytest.mark.req("REQ-SVC-01")
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_write_methods_are_refused_on_known_paths(server, method: str):
    status, body, headers = request(server, method, "/v1/assets", body=b"{}")
    assert status == 405
    assert headers["Allow"] == "GET"
    assert json.loads(body) == {"error": "method not allowed"}


def test_assets_lists_the_stored_assets(server):
    _, body, _ = request(server, "GET", "/v1/assets")
    assert json.loads(body) == [
        {
            "asset_id": "bess-01",
            "device_type": "battery",
            "nameplate": {},
            "twinpack": "bess@0.1.0",
            "bindings": {},
        }
    ]


def test_estimates_serialise_timestamps_as_utc_iso(server):
    _, body, _ = request(server, "GET", "/v1/assets/bess-01/estimates")
    data = json.loads(body)
    assert data[0]["value"] == 298.0
    assert data[0]["timestamp"].startswith("2026-12-17T12:00:00")
    assert data[0]["timestamp"].endswith("Z")


def test_forecasts_and_margins_carry_their_series(server):
    _, body, _ = request(server, "GET", "/v1/assets/bess-01/forecasts")
    assert json.loads(body)[0]["values"] == [298.0, 299.0]

    _, body, _ = request(server, "GET", "/v1/assets/bess-01/margins")
    assert json.loads(body)[0]["headroom"] == 31.15


def test_events_and_models_are_global_reads(server):
    _, body, _ = request(server, "GET", "/v1/events")
    assert json.loads(body)[0]["kind"] == "sensor_fault"

    _, body, _ = request(server, "GET", "/v1/models")
    assert json.loads(body)[0] == {
        "name": "bess",
        "version": "0.1.0",
        "device_type": "battery",
        "evidence_level": "E1",
    }


def test_unknown_asset_returns_an_empty_list(server):
    status, body, _ = request(server, "GET", "/v1/assets/no-such/estimates")
    assert status == 200
    assert json.loads(body) == []


def test_unknown_path_returns_404_json(server):
    for path in ["/v1/nothing", "/v1/assets/bess-01/no-such", "/v1"]:
        status, body, _ = request(server, "GET", path)
        assert status == 404
        assert json.loads(body) == {"error": "not found"}
