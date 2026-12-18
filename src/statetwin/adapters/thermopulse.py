"""ThermoPulse adapter with fallback (I05-5).

Spec section 5.6, REQ-ADP-01: when an estimate abstains or expires, the
adapter falls back to the product's fixed conservative limit and never
reuses an old value. REQ-ADP-02: product-specific names and policies live
only in this adapter — the mechanism below carries no ThermoPulse name of
its own; every product-specific value sits in the `FallbackPolicy`.

The adapter is a stateless translator between one engine `Estimate` and
what the ThermoPulse controller consumes. It holds no state between calls,
which is how "never reuses an old value" is guaranteed structurally rather
than by discipline: there is no cache to leak from.

ThermoPulse's interface document (decision D-06) does not exist yet, so
this is built against a proposed interface: `capability()` answers one
question — what can this asset do right now — with either the live
estimate or an explicitly-marked fallback, and the conservative limit is
supplied by the caller, never invented here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from statetwin.contracts import DataWindow, Estimate, EvidenceLevel, Interval, Validity

__all__ = ["Capability", "FallbackPolicy", "ThermoPulseAdapter"]


@dataclass(frozen=True)
class FallbackPolicy:
    """One product's names and fallback behaviour (REQ-ADP-02).

    `conservative_limit` is the fixed value the product falls back to when
    StateTwin has no sound answer. It is the product's own number, stated
    in its interface document — the adapter never computes or adjusts it.
    `unfavourable_direction` says which end of a 90% range the product must
    act on: "lower" for a capability (power available), "upper" for a
    stress (temperature).
    """

    product: str
    variable: str
    unit: str
    conservative_limit: float
    unfavourable_direction: str

    def __post_init__(self) -> None:
        if self.unfavourable_direction not in ("lower", "upper"):
            raise ValueError(
                f"unfavourable_direction must be 'lower' or 'upper', "
                f"got '{self.unfavourable_direction}'"
            )

    def unfavourable_end(self, interval: Interval) -> float:
        """The end of the range the product must act on (spec section 5.3)."""
        if self.unfavourable_direction == "lower":
            return interval.lower
        return interval.upper


@dataclass(frozen=True)
class Capability:
    """What the product sees for one variable at one moment.

    Exactly one of `value` (live) or `fallback_value` is set — a consumer
    can never mistake a fallback for an estimate. `reason` always states
    why the report looks the way it does; a fallback names its trigger
    (no estimate, abstain reason, expiry).
    """

    product: str
    asset_id: str
    variable: str
    unit: str
    status: str  # "live" or "fallback"
    reason: str
    value: float | None = None
    unfavourable_value: float | None = None
    interval_90: Interval | None = None
    fallback_value: float | None = None
    validity: Validity | None = None
    model_version: str | None = None
    evidence_level: EvidenceLevel | None = None
    data_window: DataWindow | None = None


class ThermoPulseAdapter:
    """Serves one variable's capability to ThermoPulse, with fallback.

    Read-only towards equipment and stateless between calls: each
    `capability()` call judges only the estimate it is handed.
    """

    def __init__(self, policy: FallbackPolicy) -> None:
        self.policy = policy

    def capability(self, estimate: Estimate | None, *, now: datetime) -> Capability:
        """Translate one estimate into the product's capability view.

        `estimate` is the engine's current published estimate for the
        policy's variable, or None when the engine published nothing. `now`
        decides expiry, as in the margin engine. A fallback report carries
        the policy's fixed conservative limit and the reason; no previous
        value is ever returned (REQ-ADP-01).
        """
        policy = self.policy
        if estimate is None:
            return self._fallback(
                asset_id="",
                reason=f"no estimate published for '{policy.variable}'",
            )
        self._check_matches(estimate)

        if estimate.validity is Validity.ABSTAIN:
            # The abstain reason is the product's explanation; pass it through
            # rather than hiding it behind a generic message.
            return self._fallback(asset_id=estimate.asset_id, reason=estimate.reason)
        if now >= estimate.expires_at:
            return self._fallback(
                asset_id=estimate.asset_id,
                reason=f"the estimate expired at {estimate.expires_at.isoformat()}",
            )

        interval = estimate.interval_90
        if interval is None:  # defensive: non-abstaining estimates carry one
            raise ValueError("a non-abstaining estimate must carry interval_90")
        return Capability(
            product=policy.product,
            asset_id=estimate.asset_id,
            variable=policy.variable,
            unit=policy.unit,
            status="live",
            reason=f"estimate {estimate.model_version} valid until "
            f"{estimate.expires_at.isoformat()}",
            value=estimate.value,
            unfavourable_value=policy.unfavourable_end(interval),
            interval_90=interval,
            validity=estimate.validity,
            model_version=estimate.model_version,
            evidence_level=estimate.evidence_level,
            data_window=estimate.data_window,
        )

    def _check_matches(self, estimate: Estimate) -> None:
        """Refuse data the policy does not describe, never reinterpret it.

        SI units are not silently converted (REQ-CON-03), and another
        variable's estimate is not read as this one (REQ-ADP-02: the
        product's variable names live here, so mismatch is a wiring error).
        """
        policy = self.policy
        if estimate.unit != policy.unit:
            raise ValueError(
                f"estimate for '{estimate.variable}' is in '{estimate.unit}' but the "
                f"{policy.product} policy expects '{policy.unit}'; refusing to mix units"
            )
        if estimate.variable != policy.variable:
            raise ValueError(
                f"estimate is for variable '{estimate.variable}' but the "
                f"{policy.product} policy serves '{policy.variable}'"
            )

    def _fallback(self, *, asset_id: str, reason: str) -> Capability:
        policy = self.policy
        return Capability(
            product=policy.product,
            asset_id=asset_id,
            variable=policy.variable,
            unit=policy.unit,
            status="fallback",
            reason=reason,
            fallback_value=policy.conservative_limit,
        )
