"""UptimeTwin adapter over the read-only service (I08-5).

Built against the owner-approved D-06 interface pattern (the HubOS
adapter, I07-6): six read-only methods over the six existing GET routes,
the existing typed contracts as shapes, bearer authentication matching
the I06-2 service posture, and no adapter-side state that could serve an
old answer. The adapter consumes the REST surface, not the service's
Python modules, so a UptimeTwin integration imports no server code.

The owner's residuals decision (option A, task todo_5blujy2N): the
aggregate `residual_std` inside the fault/drift event evidence satisfies
UptimeTwin's residual need. The adapter forwards that evidence as-is —
it never recomputes a residual, an interval, or an evidence level.

REQ-ADP-01: every call is a fresh service read, and when the twin has
no sound answer — an estimate that abstains or has expired, or margins
the service withheld — `condition` reports the product's fixed
conservative posture with the source naming the fallback. "Never reuse
an old value" is structural, not discipline: there is no cache to leak
from.

REQ-ADP-02: every UptimeTwin-specific value below — the conservative
posture name, the fallback wording — lives in this package and nowhere
else. The platform carries no UptimeTwin-specific code.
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
    EventKind,
    Forecast,
    Margin,
    PackInfo,
    Validity,
)

__all__ = [
    "AUTH_TOKEN_ENV",
    "CONSERVATIVE_HEALTH_NAME",
    "UptimeTwinAdapter",
    "UptimeTwinAdapterError",
    "ConditionReport",
]

# The service reads the same variable (I06-2). Adapters may not import the
# service package (architecture rule), so the name is restated here; a
# rename on the service side must be mirrored, and this comment is the link.
AUTH_TOKEN_ENV = "STATETWIN_AUTH_TOKEN"

# UptimeTwin product policy (REQ-ADP-02): when StateTwin has no sound
# answer, UptimeTwin must not guess a condition — it treats the asset as
# of unknown condition and keeps whatever conservative posture its own
# product rules apply to that verdict. The name states the posture; no
# physical number is invented here.
CONSERVATIVE_HEALTH_NAME = "condition_unknown_assume_degraded"

_FALLBACK_SOURCE = "UptimeTwin conservative fallback, not a twin result"

# The event kinds that carry the residual and sensor-health signal
# (owner decision A). Other kinds are not UptimeTwin's health signal.
_HEALTH_EVENT_KINDS = (EventKind.SENSOR_FAULT, EventKind.DRIFT)


@dataclass(frozen=True)
class ConditionReport:
    """What UptimeTwin shows for one asset (the D-06 pattern, section 5).

    `status` is `live` — `state` holds the twin's estimate as served,
    with its calibrated interval and evidence level — or `fallback`: the
    twin had no sound answer, `state` is None, and the posture is the
    product's fixed conservative one. `sensor_health` is the newest
    fault/drift verdict for the asset (`sensor_fault`, `drift`, or `ok`);
    `residual_std` is that event's aggregate residual_std evidence,
    forwarded untouched. `health_source` always states where the verdict
    came from; on a fallback it names the fallback and the reason.
    """

    asset_id: str
    status: str  # "live" or "fallback"
    health_name: str
    health_source: str
    sensor_health: str  # "sensor_fault", "drift", "ok", or "unknown"
    residual_std: float | None
    reason: str
    state: Estimate | None = None


class UptimeTwinAdapterError(RuntimeError):
    """A service read failed.

    The message carries the shape of the failure, never the token or raw
    transport text: error paths surface exception types, not messages
    (D-06 section 4, the StallGuard rule that messages can carry secrets).
    """

    def __init__(self, detail: str, *, status: int | None = None) -> None:
        super().__init__(detail)
        self.status = status


class UptimeTwinAdapter:
    """The D-06 surface: six reads plus the condition view with fallback.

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

    # -- the condition view (REQ-ADP-01) ---------------------------------------

    def condition(self, asset_id: str, *, now: datetime) -> ConditionReport:
        """The condition UptimeTwin shows, with the product's fallback applied.

        Reads the asset's estimates, margins and the event feed fresh,
        then decides: any estimate that abstains or has expired at `now`,
        or margins the service withheld (empty, per REQ-MAR-04), yields
        the fixed conservative posture with `health_source` naming the
        fallback. Otherwise the served estimate passes through unchanged
        — value, calibrated interval and evidence level exactly as the
        pack served them — and the newest fault/drift event for the
        asset supplies the sensor-health verdict and its residual_std
        evidence, forwarded as-is.
        """
        estimates = self.estimates(asset_id)
        margins = self.margins(asset_id)

        for estimate in estimates:
            if estimate.validity is Validity.ABSTAIN:
                # The abstain reason is UptimeTwin's explanation; pass it
                # through rather than hiding it behind a generic message.
                return self._fallback(asset_id, estimate.reason or "the estimate abstains")
            if now >= estimate.expires_at:
                return self._fallback(
                    asset_id, f"the estimate expired at {estimate.expires_at.isoformat()}"
                )
        if not estimates:
            return self._fallback(asset_id, "the twin published no estimate for this asset")
        if not margins:
            return self._fallback(asset_id, "the twin served no margin for this asset")

        return self._live(asset_id, estimates[0])

    def _fallback(self, asset_id: str, reason: str) -> ConditionReport:
        return ConditionReport(
            asset_id=asset_id,
            status="fallback",
            health_name=CONSERVATIVE_HEALTH_NAME,
            health_source=f"{_FALLBACK_SOURCE}: {reason}",
            sensor_health="unknown",
            residual_std=None,
            reason=reason,
        )

    def _live(self, asset_id: str, state: Estimate) -> ConditionReport:
        event = self._newest_health_event(asset_id)
        if event is None:
            return ConditionReport(
                asset_id=asset_id,
                status="live",
                health_name="ok",
                health_source="no fault or drift event served for this asset",
                sensor_health="ok",
                residual_std=None,
                reason="",
                state=state,
            )
        return ConditionReport(
            asset_id=asset_id,
            status="live",
            health_name=event.kind.value,
            health_source=f"the twin's {event.kind.value} event at {event.started_at.isoformat()}",
            sensor_health=event.kind.value,
            residual_std=_event_residual_std(event),
            reason="",
            state=state,
        )

    def _newest_health_event(self, asset_id: str) -> Event | None:
        """The newest fault/drift event for this asset, as the service served it.

        The events route is a plain feed; picking the newest for the
        asset is selection, not recomputation — the evidence itself is
        forwarded untouched.
        """
        health_events = [
            event
            for event in self.events()
            if event.asset_id == asset_id and event.kind in _HEALTH_EVENT_KINDS
        ]
        if not health_events:
            return None
        return max(health_events, key=lambda event: event.started_at)

    # -- transport -------------------------------------------------------------

    def _collect(self, path: str, model: type[BaseModel]) -> list[BaseModel]:
        payload = self._read(path)
        if not isinstance(payload, list):
            raise UptimeTwinAdapterError(
                f"the service answered {type(payload).__name__}, expected a list"
            )
        try:
            return [model.model_validate(item) for item in payload]
        except ValidationError as error:
            raise UptimeTwinAdapterError(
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
            raise UptimeTwinAdapterError(
                f"the service rejected the read with HTTP {error.code}", status=error.code
            ) from error
        except (urllib.error.URLError, TimeoutError) as error:
            # The service is down or unreachable — an error type, not text.
            raise UptimeTwinAdapterError(
                f"the service could not be reached ({type(error).__name__})"
            ) from error
        except json.JSONDecodeError as error:
            raise UptimeTwinAdapterError("the service response was not valid JSON") from error


def _event_residual_std(event: Event) -> float | None:
    """The event's aggregate residual_std evidence, as served.

    Forwarded, never recomputed (owner decision A): if the event carries
    no residual_std, the report says so rather than deriving one.
    """
    residual = event.evidence.get("residual_std")
    return residual if isinstance(residual, (int, float)) else None


def _asset_path(asset_id: str, read: str) -> str:
    # Asset ids come from the service's own data, but they travel in a URL:
    # quote them so an odd id stays one path segment.
    quoted = urllib.parse.quote(asset_id, safe="")
    return f"/v1/assets/{quoted}/{read}"
