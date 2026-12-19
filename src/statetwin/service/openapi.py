"""OpenAPI description of the read-only service (I06-3, REQ-SVC-03).

The service is described by an OpenAPI file generated from the code:
`build_openapi()` reads the route table (`app.ROUTES`) and the contract
models the handlers actually return, and nothing else may claim an
endpoint the table does not expose. The file is checked in at the repo
root as `openapi.json`; CI's test suite keeps it fresh the same way the
I01-3 contract-schema check does — a route or contract field changed
without regenerating the file fails `tests/unit/test_service_openapi.py`
inside the existing `ci` workflow.

Regenerate after changing routes or contracts:

    python -m statetwin.service.openapi
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic.json_schema import models_json_schema

from statetwin.contracts import Asset, Estimate, Event, Forecast, Margin, PackInfo
from statetwin.service.app import Route, list_routes

ROOT = Path(__file__).resolve().parents[3]
OPENAPI_NAME = "openapi.json"
SERVICE_VERSION = "0.1.0"

# The models the handlers return, one per route name. A route whose name
# is missing here has no described response — the route-table test fails
# rather than letting it ship undocumented.
ENDPOINTS: dict[str, tuple[str, str, type]] = {
    "assets": (
        "List assets",
        "The assets the twin knows: identity, device type, nameplate data "
        "and the TwinPack binding that models them.",
        Asset,
    ),
    "estimates": (
        "List estimates for an asset",
        "The current state estimate for each variable of the asset: value, "
        "90% interval, validity and expiry time. When a data source stops, "
        "an expired or stale estimate is re-published as `abstain` — no "
        "value, a stated reason — never an old number served as current.",
        Estimate,
    ),
    "forecasts": (
        "List forecasts for an asset",
        "Forecast trajectories per variable under a stated assumed load, "
        "with 90% bounds. If the asset's newest data is older than the "
        "allowed age, the forecast comes back as an abstaining empty "
        "series, not an old trajectory.",
        Forecast,
    ),
    "margins": (
        "List margins for an asset",
        "Headroom to the nearest limit per variable, at the unfavourable "
        "end of the 90% range. When the estimate behind a margin abstains "
        "or expires, the margin does not appear in the response at all — "
        "an old headroom must never look current.",
        Margin,
    ),
    "events": (
        "List events",
        "Contract events across assets. While a data source is stalled, "
        "the list also reports the fault — one abstain event per affected "
        "asset and error events for failed reads; when fresh data returns, "
        "the reports disappear. Fault details name only exception types, "
        "never messages, which can carry credentials.",
        Event,
    ),
    "models": (
        "List models",
        "The TwinPacks behind the results: model identity and version and "
        "evidence level, so every number traces to the model that "
        "produced it.",
        PackInfo,
    ),
}

RESPONSE_MODELS: tuple[type, ...] = tuple(model for *_, model in ENDPOINTS.values())

_UNAUTHORIZED = (
    "Unauthorized. The request carried no credential, a malformed one, or a "
    "wrong token; which of the three failed is not disclosed."
)
_METHOD_NOT_ALLOWED = (
    "Method not allowed. The service is read-only: only GET is accepted on a "
    "known path, and the response names it in `Allow`."
)
_INTERNAL_ERROR = "Internal error. Store internals are never echoed into a response."


def _path_parameters(path: str) -> list[dict]:
    """One parameter entry per `{placeholder}` in a route path."""
    return [
        {
            "name": part[1:-1],
            "in": "path",
            "required": True,
            "schema": {"type": "string"},
            "description": "The asset identifier used by the source system.",
        }
        for part in path.split("/")
        if part.startswith("{") and part.endswith("}")
    ]


def _operation(route: Route) -> dict:
    _summary, description, model = ENDPOINTS[route.name]
    return {
        "summary": _summary,
        "description": description,
        "parameters": _path_parameters(route.path),
        "responses": {
            "200": {
                "description": "The current contents of the store for this read.",
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "array",
                            "items": {"$ref": f"#/components/schemas/{model.__name__}"},
                        }
                    }
                },
            },
            "401": {"description": _UNAUTHORIZED},
            "405": {"description": _METHOD_NOT_ALLOWED},
            "500": {"description": _INTERNAL_ERROR},
        },
    }


def build_openapi() -> dict:
    """Build the OpenAPI document from the route table and contracts."""
    _, refs = models_json_schema(
        [(model, "validation") for model in RESPONSE_MODELS],
        ref_template="#/components/schemas/{model}",
    )
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "StateTwin service",
            "version": SERVICE_VERSION,
            "description": (
                "Read-only HTTP service over the twin's results (spec 5.6): what "
                "assets exist, what the twin estimates and forecasts for each, how "
                "far each is from its limits, what happened, and which models "
                "produced it. There are no write operations. When authentication is "
                "configured (a token in the STATETWIN_AUTH_TOKEN environment "
                "variable), every request needs `Authorization: Bearer <token>`; a "
                "server bound to the local machine may run without it."
            ),
        },
        "paths": {route.path: {"get": _operation(route)} for route in list_routes()},
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": (
                        "The token is set server-side in the STATETWIN_AUTH_TOKEN "
                        "environment variable and is never stored in the repository."
                    ),
                }
            },
            # Copy: refs is shared output; the document owns its schemas.
            "schemas": {name: refs["$defs"][name] for name in sorted(refs["$defs"])},
        },
        "security": [{"bearerAuth": []}],
    }


def _serialise(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def check(root: Path = ROOT) -> list[str]:
    """Return `[OPENAPI_NAME]` when the checked-in file is missing or stale."""
    path = root / OPENAPI_NAME
    if not path.is_file():
        return [OPENAPI_NAME]
    fresh = _serialise(build_openapi())
    return [] if path.read_text(encoding="utf-8") == fresh else [OPENAPI_NAME]


def export(root: Path = ROOT) -> bool:
    """(Re)write the file; True when the bytes on disk changed."""
    path = root / OPENAPI_NAME
    fresh = _serialise(build_openapi())
    if path.is_file() and path.read_text(encoding="utf-8") == fresh:
        return False
    path.write_text(fresh, encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if the file is stale")
    args = parser.parse_args(argv)
    if args.check:
        drift = check()
        if drift:
            print(f"outdated  {drift[0]}  (run: python -m statetwin.service.openapi)")
            return 1
        print(f"fresh     {OPENAPI_NAME}")
        return 0
    if export():
        print(f"wrote     {ROOT / OPENAPI_NAME}")
    else:
        print(f"unchanged {ROOT / OPENAPI_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
