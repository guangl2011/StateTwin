"""The evidence-level gate (I04-9, REQ-EVL-05).

Spec section 6: an evidence level can only be raised by a report of the
matching data type plus an owner decision. This module is that check. It
decides nothing on its own and changes nothing: it returns the decision and
its reason, and the gate process applies it. The ceiling for anything the
agent factory builds alone (E2, AGENTS.md rule 11) is a process rule that
lives in review, not a second check here — one rule, one place.

The data-type names are the report's vocabulary for the spec's five data
kinds; the claims are the spec section 6 "allowed claim" wording.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from statetwin.contracts import EvidenceLevel

# Evidence level -> the data type a report must carry to support it.
LEVEL_DATA_TYPES: Mapping[str, str] = {
    EvidenceLevel.E1.value: "sandbox",
    EvidenceLevel.E2.value: "public_experiments",
    EvidenceLevel.E3.value: "site_operating_data",
    EvidenceLevel.E4.value: "laboratory_bench",
    EvidenceLevel.E5.value: "product_field_use",
}

# Spec section 6: the claim each level allows. A report states the claim its
# data type supports, so nothing can silently describe simulation as accuracy.
LEVEL_CLAIMS: Mapping[str, str] = {
    EvidenceLevel.E1.value: "In simulation",
    EvidenceLevel.E2.value: "On public data",
    EvidenceLevel.E3.value: "Error on quantities that were measured",
    EvidenceLevel.E4.value: "Accuracy for that model within the tested range",
    EvidenceLevel.E5.value: "Performance at that site",
}


@dataclass(frozen=True)
class EvidenceDecision:
    """The gate's answer for one requested evidence-level raise."""

    level: str
    allowed: bool
    reason: str


def claim_for_data_type(data_type: str) -> str:
    """The allowed claim for a report's data type, or a refuse-to-claim note."""
    for level, matching in LEVEL_DATA_TYPES.items():
        if matching == data_type:
            return LEVEL_CLAIMS[level]
    return "no claim above the data type's own evidence level"


def request_evidence_raise(
    report: Mapping[str, object], *, to_level: str, owner_decision: str | None
) -> EvidenceDecision:
    """Decide whether `report` supports raising a pack's evidence level.

    A raise needs all of: a known level, an owner decision, a level strictly
    above the pack's current one, and a report whose data type is the one
    that level's claims are built on. Any miss is a denial with the reason.
    """
    if to_level not in LEVEL_DATA_TYPES:
        return EvidenceDecision(
            level=to_level, allowed=False, reason=f"'{to_level}' is not a known evidence level"
        )
    if not owner_decision or not owner_decision.strip():
        return EvidenceDecision(
            level=to_level,
            allowed=False,
            reason="raising an evidence level needs an owner decision; none was given",
        )

    provenance = report.get("provenance", {})
    pack = provenance.get("pack", {}) if isinstance(provenance, Mapping) else {}
    current = str(pack.get("evidence_level", ""))
    order = [level.value for level in EvidenceLevel]
    if current not in order or to_level not in order:
        return EvidenceDecision(
            level=to_level,
            allowed=False,
            reason=f"pack evidence level '{current or 'missing'}' is not a known level",
        )
    if order.index(to_level) <= order.index(current):
        return EvidenceDecision(
            level=to_level,
            allowed=False,
            reason=(
                f"'{to_level}' is not a raise above the pack's current level '{current}'; "
                "a report cannot keep or lower an evidence level"
            ),
        )

    data_type = str(provenance.get("data_type", ""))
    needed = LEVEL_DATA_TYPES[to_level]
    if data_type != needed:
        return EvidenceDecision(
            level=to_level,
            allowed=False,
            reason=(
                f"the report's data type is '{data_type or 'missing'}', but {to_level} "
                f"claims rest on '{needed}' data; only a report of the matching "
                "data type can support the raise"
            ),
        )
    return EvidenceDecision(
        level=to_level,
        allowed=True,
        reason=(
            f"the report is {needed} data and an owner decision was given; the raise "
            f"to {to_level} ('{LEVEL_CLAIMS[to_level]}') can proceed"
        ),
    )
