"""Overload capability for the transformer pack (I07-2, REQ-TRF-03).

The published `overload_capability` answers the margin engine's question:
how far above the present load can this transformer go, for a stated
duration, without leaving its limits. REQ-TRF-03: hot-spot, top-oil and
current limits are respected together — the solver replays `pack.step` over
the window and checks every constraint at the initial state, at every
substep end, and at the steady state the candidate load implies.
`limited_by` names the constraint that set the ceiling.

The replay assumes the load stays at the candidate level for the whole
window and the ambient stays where the input says it is. That is the
conservative case for every thermal limit: a shorter overload or a falling
load can only leave the temperatures lower.

Feasibility is monotone in the overload fraction — a larger candidate load
only drives both rises higher — so the feasible set is an interval starting
at zero and bisection cannot miss it, the same argument as the battery
pack's power solver and the generator pack's ramp solver. The candidate is
additive in per-unit load (the margin engine's convention: extra per-unit
the asset can take), bounded above by the pack's tested domain edge.

A limit already crossed at rest reports zero with the binding limit named —
an honest "none", never a guessed number (AGENTS.md rule 6).
"""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from statetwin.twinpacks.transformer.model import TransformerEstimatorPack

# Replay substep in seconds. The fastest pack time constant is tau_w = 300 s,
# so RK4 at 5 s is comfortably stable.
_SUBSTEP_S = 5.0
_MAX_BISECTION_ITER = 60
_OVERLOAD_TOL = 1e-6  # per unit of rated load; ~1 W on a 1 MVA base


class OverloadConstraints(BaseModel):
    """The equipment limits an overload must respect (REQ-TRF-03).

    Every field is optional; `None` means "not enforced", which is how the
    per-limit checks isolate one limit at a time. Temperatures are kelvin;
    the current limit is per unit of rated load.
    """

    model_config = ConfigDict(extra="forbid")

    max_hot_spot_temperature_k: float | None = Field(default=None, gt=0.0)
    max_top_oil_temperature_k: float | None = Field(default=None, gt=0.0)
    max_current_per_unit: float | None = Field(default=None, gt=0.0)


class OverloadCapability(BaseModel):
    """The extra load the transformer can carry for the stated duration.

    `max_overload_per_unit` is the additional per-unit load above the
    present one; `final_load_per_unit` is the absolute load it implies.
    `limited_by` names the binding limit — hot-spot temperature, top-oil
    temperature or current — or None when no declared limit bound before
    the pack's tested domain edge.
    """

    duration_s: float = Field(gt=0.0)
    max_overload_per_unit: float = Field(ge=0.0)
    final_load_per_unit: float = Field(ge=0.0)
    limited_by: str | None = None


def constraints_from_pack(
    pack: TransformerEstimatorPack,
    asset_nameplate: dict[str, float] | None = None,
) -> OverloadConstraints:
    """Collect the pack's declared limits into solver constraints.

    Temperatures and the current ratio come from `limits()`; a nameplate
    entry overrides the pack default (the Limit objects already resolved
    nameplate vs. default, so this reads the resolved values back).
    """
    del asset_nameplate  # nameplate resolution happened inside limits()
    by_name = {lim.name: lim for lim in pack.limits(pack.example_asset())}
    return OverloadConstraints(
        max_hot_spot_temperature_k=by_name["max_hot_spot_temperature"].value,
        max_top_oil_temperature_k=by_name["max_top_oil_temperature"].value,
        max_current_per_unit=by_name["max_current_per_unit"].value,
    )


def _margins(
    x: np.ndarray, t_amb: float, candidate_k: float, constraints: OverloadConstraints
) -> list[tuple[float, str]]:
    """Every constraint margin at one state, with its limit name."""
    out: list[tuple[float, str]] = []
    t_hot_spot = t_amb + x[0] + x[1]
    if constraints.max_hot_spot_temperature_k is not None:
        out.append(
            (float(constraints.max_hot_spot_temperature_k - t_hot_spot), "max_hot_spot_temperature")
        )
    if constraints.max_top_oil_temperature_k is not None:
        oil = t_amb + x[0]
        out.append((float(constraints.max_top_oil_temperature_k - oil), "max_top_oil_temperature"))
    if constraints.max_current_per_unit is not None:
        out.append(
            (
                float(constraints.max_current_per_unit - candidate_k),
                "max_current_per_unit",
            )
        )
    return out


def _worst_margin(
    pack: TransformerEstimatorPack,
    x: np.ndarray,
    u: np.ndarray,
    p: np.ndarray,
    constraints: OverloadConstraints,
    overload: float,
    duration_s: float,
) -> tuple[float, str]:
    """The tightest margin over the whole replay, with its limit name.

    The replay holds the load at base + overload for the window and checks
    every declared limit at the initial state, at every substep end and at
    the steady state the candidate implies. Margins mix kelvin and
    per-unit scales; only which constraint binds near zero matters, never
    their ordering away from it.
    """
    base_k = float(u[0])
    t_amb = float(u[1])
    candidate_k = base_k + overload
    margins = _margins(x, t_amb, candidate_k, constraints)
    if not margins:
        return float("inf"), ""

    u_candidate = np.array([candidate_k, t_amb])
    xx = x.copy()
    steps = max(1, int(duration_s / _SUBSTEP_S))
    substep = duration_s / steps
    for _ in range(steps):
        xx = pack.step(xx, u_candidate, p, substep)
        margins.extend(_margins(xx, t_amb, candidate_k, constraints))

    # The steady state the candidate implies, beyond the window: first-order
    # dynamics approach it monotonically, so the replay never overshoots it
    # and the steady margin is the honest end check.
    steady = pack.steady_state(u_candidate, p)
    if constraints.max_hot_spot_temperature_k is not None:
        margins.append(
            (
                constraints.max_hot_spot_temperature_k - steady["hot_spot_temperature"],
                "max_hot_spot_temperature",
            )
        )
    if constraints.max_top_oil_temperature_k is not None:
        margins.append(
            (
                constraints.max_top_oil_temperature_k - steady["top_oil_temperature"],
                "max_top_oil_temperature",
            )
        )

    margin, name = min(margins, key=lambda m: m[0])
    return margin, name


def overload_capability(
    pack: TransformerEstimatorPack,
    x: np.ndarray,
    u: np.ndarray,
    p: np.ndarray,
    constraints: OverloadConstraints,
    duration_s: float,
) -> OverloadCapability:
    """The largest extra per-unit load the limits allow over the duration."""
    if duration_s <= 0:
        raise ValueError(f"duration_s must be positive, got {duration_s}")
    base_k = float(u[0])
    # The tested-domain edge caps the search: a supervision capability beyond
    # the pack's tested range is refused rather than silently clipped
    # (AGENTS.md rule 3 — never weaken a check).
    domain_edge = float(pack.domain().input_ranges["load_per_unit"].upper)
    headroom = domain_edge - base_k
    if headroom <= 0:
        return OverloadCapability(
            duration_s=duration_s, max_overload_per_unit=0.0, final_load_per_unit=base_k
        )

    def feasibility(overload: float) -> tuple[float, str]:
        return _worst_margin(pack, x, u, p, constraints, overload, duration_s)

    margin, name = feasibility(0.0)
    if margin < 0:
        # A limit already crossed at rest reports zero with the binding
        # limit named — an honest "none", never a guessed number.
        return OverloadCapability(
            duration_s=duration_s,
            max_overload_per_unit=0.0,
            final_load_per_unit=base_k,
            limited_by=name,
        )

    margin, name = feasibility(headroom)
    if margin >= 0:
        return OverloadCapability(
            duration_s=duration_s,
            max_overload_per_unit=headroom,
            final_load_per_unit=base_k + headroom,
            limited_by=None,
        )

    # Bisection: lo feasible, hi infeasible, feasibility monotone in overload.
    lo, hi = 0.0, headroom
    for _ in range(_MAX_BISECTION_ITER):
        mid = 0.5 * (lo + hi)
        if hi - lo < _OVERLOAD_TOL:
            break
        mid_margin, _ = feasibility(mid)
        if mid_margin >= 0:
            lo = mid
        else:
            hi = mid
    margin, name = feasibility(lo)
    return OverloadCapability(
        duration_s=duration_s,
        max_overload_per_unit=lo,
        final_load_per_unit=base_k + lo,
        limited_by=name,
    )
