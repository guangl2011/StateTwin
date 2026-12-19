"""Read-only service OpenAPI description (I06-3).

REQ-SVC-03: the service is described by an OpenAPI file generated from
the code and checked in CI. The tests pin the checked-in `openapi.json`
to the code that produces the responses: the regeneration of
`build_openapi()` must equal the file, the documented paths must be
exactly the service's route table, and the description must carry the
behaviour the running service actually has — bearer authentication,
401 on a bad credential, 405 on a write method, and the honest
freshness rules of REQ-SVC-04 in the endpoint descriptions.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from statetwin.service import list_routes
from statetwin.service.openapi import OPENAPI_NAME, build_openapi, check

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.req("REQ-SVC-03")
def test_checked_in_openapi_matches_regeneration():
    """The CI freshness check: a route or contract changed without
    regenerating the file fails here, like the I01-3 schema check."""
    assert check(ROOT) == []


@pytest.mark.req("REQ-SVC-03")
def test_the_spec_documents_exactly_the_service_routes():
    """Generated from the code: every route appears, and nothing else does."""
    documented = {path for path, item in build_openapi()["paths"].items() if "get" in item}
    routes = {route.path for route in list_routes()}
    assert documented == routes
    assert len(routes) == 6  # spec 5.6 planned endpoint list


@pytest.mark.req("REQ-SVC-03")
def test_every_operation_documents_405_and_401():
    for path, item in build_openapi()["paths"].items():
        responses = item["get"]["responses"]
        assert "405" in responses, f"{path} does not document the 405 write refusal"
        assert "401" in responses, f"{path} does not document the 401 auth refusal"


@pytest.mark.req("REQ-SVC-03")
def test_the_security_scheme_is_bearer_and_required():
    doc = build_openapi()
    scheme = doc["components"]["securitySchemes"]["bearerAuth"]
    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"
    assert doc["security"] == [{"bearerAuth": []}]


@pytest.mark.req("REQ-SVC-03")
def test_response_schemas_reference_defined_components():
    """Every response `$ref` resolves inside the document, so consumers
    can validate against the file alone."""
    doc = build_openapi()
    schemas = doc["components"]["schemas"]
    text = str(doc)
    for name in ("Asset", "Estimate", "Forecast", "Margin", "Event", "PackInfo"):
        assert f"#/components/schemas/{name}" in text, f"{name} is never referenced"
        assert name in schemas, f"{name} is referenced but not defined"


def test_the_descriptions_state_the_freshness_behaviour():
    """REQ-SVC-04 lives in the descriptions: what a reader of the file
    needs to know about abstain, expiry and stall reporting."""
    paths = build_openapi()["paths"]
    for path in (
        "/v1/assets/{asset_id}/estimates",
        "/v1/assets/{asset_id}/forecasts",
        "/v1/assets/{asset_id}/margins",
    ):
        assert "abstain" in paths[path]["get"]["description"], f"{path} omits abstain"
    assert "stall" in paths["/v1/events"]["get"]["description"]


def test_the_check_detects_drift(tmp_path):
    tampered = build_openapi()
    tampered["paths"].pop(next(iter(tampered["paths"])))
    # `check` compares the file on disk against a fresh build; to prove it
    # would notice a difference, stage a root with a stale file.
    (tmp_path / OPENAPI_NAME).write_text(json.dumps(tampered), encoding="utf-8")
    assert check(tmp_path) == [OPENAPI_NAME]
