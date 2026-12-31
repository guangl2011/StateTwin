"""Authentication, configuration and logging for the service (I06-2).

REQ-SVC-02: the service needs authentication unless it is bound to the
local machine. Two behaviours prove it: a token-less bind to a
non-loopback address is refused before the server ever listens, and
every request without a correct bearer token is refused with 401.

REQ-SRC-03: credentials come from the environment and never appear in
the repository, logs or error messages. The config test pins the
environment as the only source; the redaction tests drive requests with
the token in the header *and* in the URL (an unwise client still must
not leak it) and assert the token is absent from every log line and
every response body.
"""

from __future__ import annotations

import threading
from http.client import HTTPConnection
from importlib import import_module

import pytest

from statetwin.service import ServiceConfig, TwinHTTPServer

# Reuse I06-1's store fake rather than duplicating it.
FakeStore = import_module("test_service").FakeStore

TOKEN = "test-token-e0af31"  # a test value, never a real credential
ENV_VAR = "STATETWIN_AUTH_TOKEN"


@pytest.fixture()
def token_server():
    """The service with auth on, listening on loopback with a random port."""
    http_server = TwinHTTPServer(("127.0.0.1", 0), FakeStore(), auth_token=TOKEN)
    thread = threading.Thread(target=http_server.serve_forever, daemon=True)
    thread.start()
    yield http_server
    http_server.shutdown()
    http_server.server_close()
    thread.join(timeout=5)


def get(server: TwinHTTPServer, path: str, headers: dict[str, str]) -> tuple[int, bytes]:
    conn = HTTPConnection(server.server_address[0], server.server_address[1])
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


@pytest.mark.req("REQ-SVC-02")
def test_loopback_binds_do_not_need_a_token():
    config = ServiceConfig.from_env(environ={}, host="127.0.0.1", port=8080)
    assert config.auth_token is None
    server = TwinHTTPServer((config.host, config.port), FakeStore(), auth_token=config.auth_token)
    server.server_close()


@pytest.mark.req("REQ-SVC-02")
@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", ""])
def test_non_loopback_binds_without_a_token_are_refused(host):
    with pytest.raises(ValueError, match="auth"):
        TwinHTTPServer((host, 0), FakeStore(), auth_token=None)


@pytest.mark.req("REQ-SVC-02")
def test_a_request_without_credentials_is_unauthorised(token_server):
    status, body = get(token_server, "/v1/assets", headers={})
    assert status == 401
    assert b"assets" not in body  # no data leaves without credentials


@pytest.mark.req("REQ-SVC-02")
@pytest.mark.parametrize(
    ("scheme", "value"),
    [("Basic", TOKEN), ("Bearer", "not-the-token"), ("bearer", "not-the-token")],
)
def test_wrong_credentials_are_unauthorised(token_server, scheme: str, value: str):
    status, _ = get(token_server, "/v1/assets", headers={"Authorization": f"{scheme} {value}"})
    assert status == 401


@pytest.mark.req("REQ-SVC-02")
def test_the_bearer_token_grants_access(token_server):
    status, body = get(token_server, "/v1/assets", headers={"Authorization": f"Bearer {TOKEN}"})
    assert status == 200
    assert b"bess-01" in body


@pytest.mark.req("REQ-SVC-02")
def test_the_scheme_is_case_insensitive(token_server):
    # RFC 7235: the auth scheme is case-insensitive.
    status, _ = get(token_server, "/v1/assets", headers={"Authorization": f"bearer {TOKEN}"})
    assert status == 200


@pytest.mark.req("REQ-SRC-03")
def test_credentials_come_from_the_environment(monkeypatch):
    monkeypatch.setenv(ENV_VAR, TOKEN)
    config = ServiceConfig.from_env(environ=None, host="0.0.0.0", port=8080)
    assert config.auth_token == TOKEN


@pytest.mark.req("REQ-SRC-03")
def test_a_missing_environment_variable_leaves_auth_off_for_loopback(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    config = ServiceConfig.from_env(environ=None, host="127.0.0.1", port=8080)
    assert config.auth_token is None


@pytest.mark.req("REQ-SRC-03")
def test_no_token_in_any_log_line(token_server, capsys):
    # The header carries it normally; the URL carries it only if a client
    # is unwise. Neither may reach the log.
    get(token_server, "/v1/assets", headers={"Authorization": f"Bearer {TOKEN}"})
    get(token_server, f"/v1/assets?token={TOKEN}", headers={})
    get(token_server, "/v1/nothing", headers={"Authorization": f"Bearer {TOKEN}"})
    get(token_server, "/v1/assets", headers={"Authorization": f"Bearer {TOKEN}"})
    captured = capsys.readouterr()
    assert TOKEN not in captured.out
    assert TOKEN not in captured.err


@pytest.mark.req("REQ-SRC-03")
def test_no_token_in_any_response_body(token_server):
    for path, headers in [
        ("/v1/assets", {}),
        ("/v1/assets", {"Authorization": f"Bearer {TOKEN}"}),
        ("/v1/nothing", {"Authorization": f"Bearer {TOKEN}"}),
    ]:
        _, body = get(token_server, path, headers=headers)
        assert TOKEN.encode() not in body


@pytest.mark.req("REQ-SVC-02")
def test_a_non_ascii_token_is_unauthorised_not_a_crash(token_server):
    # Header bytes arrive decoded as latin-1; comparing them as str raises.
    status, _ = get(token_server, "/v1/assets", headers={"Authorization": "Bearer t\u00f6ken"})
    assert status == 401


@pytest.mark.req("REQ-SVC-01")
def test_an_encoded_asset_id_reaches_the_store_decoded():
    from statetwin.service.app import _match

    # The adapters quote ids so an odd one stays a single path segment.
    matched = _match("/v1/assets/unit%201%2FA/estimates")
    assert matched is not None
    assert matched[1] == "unit 1/A"
