"""Read-only HTTP service over the twin's results (I06-1, REQ-SVC-01).

The service answers the spec 5.6 questions — what assets exist, what does
the twin estimate and forecast for each, how far is each from its limits,
what happened, which models produced it — and nothing else. Read-only is
a property of the route table, not a discipline: every route is declared
with the GET method it accepts, the handler dispatches on that table, and
any other method on a known path is refused with 405 before any handler
runs. `tests/unit/test_service.py` lists the table and asserts every
route is a read.

The store is a structural seam (`TwinStore`): I06-1 ships the service and
its routes; the wiring to the engine's persisted state lands with the
later I06 tasks, which provide stores of this shape.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Protocol, runtime_checkable
from urllib.parse import unquote

from statetwin.contracts import Asset, Estimate, Event, Forecast, Margin, PackInfo
from statetwin.service.config import ServiceConfig, from_env


def _is_loopback(host: str) -> bool:
    """True for the local machine: `localhost` and the loopback addresses.
    An empty host means every interface (INADDR_ANY), never local-only."""
    return host in {"localhost", "::1"} or host.startswith("127.")


@runtime_checkable
class TwinStore(Protocol):
    """What the service reads. Read-only by shape: there is nothing to call."""

    def assets(self) -> list[Asset]: ...

    def estimates(self, asset_id: str) -> list[Estimate]: ...

    def forecasts(self, asset_id: str) -> list[Forecast]: ...

    def margins(self, asset_id: str) -> list[Margin]: ...

    def events(self) -> list[Event]: ...

    def models(self) -> list[PackInfo]: ...


@dataclass(frozen=True)
class Route:
    """One endpoint: the method it accepts, its path, and the store read.

    `method` is data, not convention: the REQ-SVC-01 test reads it, so a
    route that stopped being a read would fail the suite before it ran.
    """

    method: str
    path: str
    name: str
    reader: Callable[[TwinStore, str], object]


def _read_assets(store: TwinStore, _asset_id: str) -> object:
    return store.assets()


def _read_estimates(store: TwinStore, asset_id: str) -> object:
    return store.estimates(asset_id)


def _read_forecasts(store: TwinStore, asset_id: str) -> object:
    return store.forecasts(asset_id)


def _read_margins(store: TwinStore, asset_id: str) -> object:
    return store.margins(asset_id)


def _read_events(store: TwinStore, _asset_id: str) -> object:
    return store.events()


def _read_models(store: TwinStore, _asset_id: str) -> object:
    return store.models()


# The single source of truth for what the service exposes. Spec 5.6:
# estimates, forecasts, margins, events and model information — reads only.
ROUTES: tuple[Route, ...] = (
    Route("GET", "/v1/assets", "assets", _read_assets),
    Route("GET", "/v1/assets/{asset_id}/estimates", "estimates", _read_estimates),
    Route("GET", "/v1/assets/{asset_id}/forecasts", "forecasts", _read_forecasts),
    Route("GET", "/v1/assets/{asset_id}/margins", "margins", _read_margins),
    Route("GET", "/v1/events", "events", _read_events),
    Route("GET", "/v1/models", "models", _read_models),
)


def list_routes() -> tuple[Route, ...]:
    """Every route the service exposes, for tests and documentation."""
    return ROUTES


def _match(path: str) -> tuple[Route, str] | None:
    """Match a request path against the table; return the route and asset id."""
    parts = path.strip("/").split("/")
    for route in ROUTES:
        route_parts = route.path.strip("/").split("/")
        if len(parts) != len(route_parts):
            continue
        asset_id = ""
        for part, route_part in zip(parts, route_parts, strict=True):
            if route_part.startswith("{") and route_part.endswith("}"):
                asset_id = unquote(part)  # split first: an id may contain an encoded '/'
            elif part != route_part:
                break
        else:
            return route, asset_id
    return None


def _redact(message: str, secret: str | None) -> str:
    """Erase a credential from a log line (REQ-SRC-03). A client may put
    the token in the URL or an echo of a header; the log must not keep it."""
    if secret:
        message = message.replace(secret, "[redacted]")
    return message


class TwinHTTPServer(ThreadingHTTPServer):
    """The HTTP server; one store per instance, one thread per request.

    REQ-SVC-02: with an `auth_token`, every request must carry
    `Authorization: Bearer <token>`; without one, the server refuses to
    start on a non-loopback address, so auth can only be off where the
    request never leaves the machine.
    """

    allow_reuse_address = True

    def __init__(
        self, address: tuple[str, int], store: TwinStore, auth_token: str | None = None
    ) -> None:
        if auth_token is None and not _is_loopback(address[0]):
            raise ValueError(
                "refusing to serve without authentication on a non-loopback address; "
                "set STATETWIN_AUTH_TOKEN"
            )
        super().__init__(address, TwinRequestHandler)
        self.store = store
        self.auth_token = auth_token


class TwinRequestHandler(BaseHTTPRequestHandler):
    """Answers GET from the route table; refuses every other method."""

    server: TwinHTTPServer

    def _respond(self, status: int, payload: dict[str, object] | list[object]) -> None:
        body = json.dumps(payload, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if status == 405:
            self.send_header("Allow", "GET")
        self.end_headers()
        self.wfile.write(body)

    def _redacted(self, message: str) -> str:
        return _redact(message, self.server.auth_token)

    def _authorized(self) -> bool:
        """Bearer-token check; auth is off only for loopback servers."""
        if self.server.auth_token is None:
            return True
        header = self.headers.get("Authorization", "")
        scheme, _, value = header.partition(" ")
        # Scheme is case-insensitive (RFC 7235); the token compares in
        # constant time so response timing cannot leak it.
        # Bytes, because compare_digest raises on non-ASCII str.
        return scheme.lower() == "bearer" and compare_digest(
            value.strip().encode("utf-8"), self.server.auth_token.encode("utf-8")
        )

    def do_GET(self) -> None:
        if not self._authorized():
            # The reason stays generic on purpose: naming which of the
            # token, scheme or value failed helps an attacker tune probes.
            self._respond(401, {"error": "unauthorized"})
            return
        matched = _match(self.path.split("?", 1)[0])
        if matched is None:
            self._respond(404, {"error": "not found"})
            return
        route, asset_id = matched
        try:
            result = route.reader(self.server.store, asset_id)
        except Exception:
            # Never leak store internals into a response; the log keeps it.
            self.log_error("handler failed for %s", self.path)
            self._respond(500, {"error": "internal error"})
            return
        self._respond(200, result)

    def _method_not_allowed(self) -> None:
        self._respond(405, {"error": "method not allowed"})

    do_POST = _method_not_allowed
    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # BaseHTTPRequestHandler writes to stderr; keep that default shape
        # but let the server name lead, so logs group by service.
        print(self._redacted(f"statetwin-service: {format % args}"))

    def log_error(self, format: str, *args: object) -> None:  # noqa: A002
        print(self._redacted(f"statetwin-service: {format % args}"), file=sys.stderr)


def _json_default(value: object) -> object:
    """Serialise contract objects and datetimes to JSON-shaped values."""
    if isinstance(value, Asset | Estimate | Event | Forecast | Margin | PackInfo):
        return value.model_dump(mode="json")
    if hasattr(value, "isoformat"):
        return value.isoformat().replace("+00:00", "Z")
    raise TypeError(f"not JSON serialisable: {type(value).__name__}")


def serve(
    store: TwinStore,
    host: str = "127.0.0.1",
    port: int = 8080,
    config: ServiceConfig | None = None,
) -> None:
    """Run the service in the foreground until the process is stopped.

    With no `config`, the process environment is read (REQ-SRC-03);
    the auth token, if any, then guards every request (REQ-SVC-02).
    """
    if config is None:
        config = from_env(host=host, port=port)
    address = (config.host, config.port)
    with TwinHTTPServer(address, store, auth_token=config.auth_token) as http_server:
        http_server.serve_forever()
