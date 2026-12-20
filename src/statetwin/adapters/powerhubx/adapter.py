"""PowerHubX HubOS adapter over the read-only service (I07-6).

Built against the owner-approved D-06 interface: six read-only methods
over the six existing GET routes, the existing typed contracts as shapes,
bearer authentication matching the I06-2 service posture, and no
adapter-side state that could serve an old answer. The adapter consumes
the REST surface, not the service's Python modules, so a HubOS
integration imports no server code (and the architecture rule that
adapters may not import `service` is kept trivially).

REQ-ADP-01: every call is a fresh service read, and when the twin has no
sound answer — an estimate that abstains or has expired, or margins the
service withheld — `planning_margin` reports the product's fixed
conservative limit with `limit_source` naming the fallback. "Never reuse
an old value" is structural, not discipline: there is no cache to leak
from.

REQ-ADP-02: every PowerHubX-specific value below — the conservative-limit
name and value, the fallback wording — lives in this package and nowhere
else. The platform carries no PowerHubX-specific code.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, ValidationError

from statetwin.contracts import (
    Asset,
    Estimate,
    Event,
    EvidenceLevel,
    Forecast,
    Margin,
    PackInfo,
    Validity,
)

__all__ = [
    "AUTH_TOKEN_ENV",
    "CONSERVATIVE_LIMIT_NAME",
    "CONSERVATIVE_LIMIT_PER_UNIT",
    "HubOSAdapter",
    "HubOSAdapterError",
    "PlanningMargin",
    "may_relax_limit",
]

# The service reads the same variable (I06-2). Adapters may not import the
# service package (architecture rule), so the name is restated here; a
# rename on the service side must be mirrored, and this comment is the link.
AUTH_TOKEN_ENV = "STATETWIN_AUTH_TOKEN"

# PowerHubX product policy (REQ-ADP-02): when StateTwin has no sound
# answer, HubOS plans on the device's rated capability and nothing more —
# 1.0 per unit of rating, zero headroom. Stated per unit of rating, so no
# physical number is invented here; the posture (plan on nameplate when
# the twin cannot speak) is the product's own fallback policy.
CONSERVATIVE_LIMIT_NAME = "rated_capability"
CONSERVATIVE_LIMIT_PER_UNIT = 1.0

_FALLBACK_SOURCE = "PowerHubX conservative fallback, not a twin result"


def may_relax_limit(evidence_level: EvidenceLevel) -> bool:
    """The evidence discipline HubOS must display (REQ-MAR-05).

    Below E4 a margin may not relax a limit on real equipment. The flag is
    derived only from the evidence level the service served — the adapter
    forwards the pack's evidence, never recomputes it from data.
    """
    order = list(EvidenceLevel)
    return order.index(evidence_level) >= order.index(EvidenceLevel.E4)


@dataclass(frozen=True)
class PlanningMargin:
    """What HubOS plans on for one asset (D-06 section 5).

    `status` is `live` — `margin` holds the twin's strictest margin as
    served — or `fallback`: the twin had no sound answer, and the plan is
    the product's fixed conservative limit. `limit_source` always states
    where the limit came from; on a fallback it names the fallback and the
    reason. `may_relax_limit` follows the served evidence level (REQ-MAR-05).
    """

    asset_id: str
    status: str  # "live" or "fallback"
    limit_name: str
    limit_value: float
    limit_source: str
    headroom: float | None
    may_relax_limit: bool
    reason: str
    margin: Margin | None = None


class HubOSAdapterError(RuntimeError):
    """A service read failed.

    The message carries the shape of the failure, never the token or raw
    transport text: error paths surface exception types, not messages
    (D-06 section 4, the StallGuard rule that messages can carry secrets).
    """

    def __init__(self, detail: str, *, status: int | None = None) -> None:
        super().__init__(detail)
        self.status = status


class HubOSAdapter:
    """The D-06 surface: six reads plus the planning view with fallback.

    Stateless between calls: each method performs its own HTTP GET and
    parses the response into the existing contracts. `token=None` reads
    `STATETWIN_AUTH_TOKEN` from the environment, matching the I06-2
    service posture — if the service runs without a token (loopback-only
    binding), the adapter runs without one too.
    """

    def __init__(self, base_url: str, *, token: str | None = None, timeout_s: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token if token is not None else (os.environ.get(AUTH_TOKEN_ENV) or None)
        self._timeout_s = timeout_s

    # -- the six D-06 reads ---------------------------------------------------

    def list_assets(self) -> list[Asset]:
        return self._collect("/v1/assets", Asset)

    def estimates(self, asset_id: str) -> list[Estimate]:
        return self._collect(_asset_path(asset_id, "estimates"), Estimate)

    def forecasts(self, asset_id: str) -> list[Forecast]:
        return self._collect(_asset_path(asset_id, "forecasts"), Forecast)

    def margins(self, asset_id: str) -> list[Margin]:
        return self._collect(_asset_path(asset_id, "margins"), Margin)

    def events(self) -> list[Event]:
        return self._collect("/v1/events", Event)

    def models(self) -> list[PackInfo]:
        return self._collect("/v1/models", PackInfo)

    # -- the planning view (REQ-ADP-01) ----------------------------------------

    def planning_margin(self, asset_id: str, *, now: datetime) -> PlanningMargin:
        """The margin HubOS plans on, with the product's fallback applied.

        Reads the asset's margins and estimates fresh, then decides: any
        estimate that abstains or has expired at `now`, or margins the
        service withheld (empty, per REQ-MAR-04), yields the fixed
        conservative limit with `limit_source` naming the fallback.
        Otherwise the strictest margin as served passes through — the
        service pre-selects the strictest (REQ-MAR-02) and the adapter
        does not re-rank it.
        """
        margins = self.margins(asset_id)
        estimates = self.estimates(asset_id)

        for estimate in estimates:
            if estimate.validity is Validity.ABSTAIN:
                # The abstain reason is HubOS's explanation; pass it through
                # rather than hiding it behind a generic message.
                return self._fallback(asset_id, estimate.reason or "the estimate abstains")
            if now >= estimate.expires_at:
                return self._fallback(
                    asset_id, f"the estimate expired at {estimate.expires_at.isoformat()}"
                )
        if not estimates:
            return self._fallback(asset_id, "the twin published no estimate for this asset")
        if not margins:
            return self._fallback(asset_id, "the twin served no margin for this asset")
        return _live(asset_id, margins[0])

    def _fallback(self, asset_id: str, reason: str) -> PlanningMargin:
        return PlanningMargin(
            asset_id=asset_id,
            status="fallback",
            limit_name=CONSERVATIVE_LIMIT_NAME,
            limit_value=CONSERVATIVE_LIMIT_PER_UNIT,
            limit_source=f"{_FALLBACK_SOURCE}: {reason}",
            headroom=0.0,
            may_relax_limit=False,
            reason=reason,
        )

    # -- transport -------------------------------------------------------------

    def _collect(self, path: str, model: type[BaseModel]) -> list[BaseModel]:
        payload = self._read(path)
        if not isinstance(payload, list):
            raise HubOSAdapterError(
                f"the service answered {type(payload).__name__}, expected a list"
            )
        try:
            return [model.model_validate(item) for item in payload]
        except ValidationError as error:
            raise HubOSAdapterError(
                f"the service response did not match the {model.__name__} contract"
            ) from error

    def _read(self, path: str) -> object:
        request = urllib.request.Request(f"{self._base_url}{path}")
        if self._token is not None:
            # The token travels in the header only; nothing here logs it.
            request.add_header("Authorization", f"Bearer {self._token}")
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise HubOSAdapterError(
                f"the service rejected the read with HTTP {error.code}", status=error.code
            ) from error
        except (urllib.error.URLError, TimeoutError) as error:
            # The service is down or unreachable — an error type, not text.
            raise HubOSAdapterError(
                f"the service could not be reached ({type(error).__name__})"
            ) from error
        except json.JSONDecodeError as error:
            raise HubOSAdapterError("the service response was not valid JSON") from error


def _asset_path(asset_id: str, read: str) -> str:
    # Asset ids come from the service's own data, but they travel in a URL:
    # quote them so an odd id stays one path segment.
    quoted = urllib.parse.quote(asset_id, safe="")
    return f"/v1/assets/{quoted}/{read}"


def _live(asset_id: str, margin: Margin) -> PlanningMargin:
    return PlanningMargin(
        asset_id=asset_id,
        status="live",
        limit_name=margin.limit_name,
        limit_value=margin.limit_value,
        limit_source=margin.limit_source,
        headroom=margin.headroom,
        may_relax_limit=may_relax_limit(margin.evidence_level),
        reason="",
        margin=margin,
    )
