"""Load-step and ramp capability for the generator pack (I05-3, REQ-GEN-02).

The published capability states answer two questions the margin engine asks:
how big a load step can this machine still accept, and how fast can the load
ramp, before a limit is hit. REQ-GEN-02: speed AND temperature limits are
respected together — the solver replays `pack.step` and checks every limit at
every substep end plus the steady state, and `limited_by` names the
constraint that set the ceiling.

Surge limits are turbine-only and have no object here (decision D-01: the
machine is a reciprocating engine), so no surge constraint exists in this
module — deliberately, not by omission.

The replay assumes the governor follows the load: the fuel command moves to
the Willans steady-state requirement of the load, capped at the maximum fuel
rate (nameplate `max_fuel_power_W`, else the pack domain's fuel ceiling).
The pack does not model the governor itself — the model card states this
assumption and its consequence: transient speed dips driven by governor and
alternator response are outside the model, and the speed limit binds here
through the fuel cap (a derated engine cannot pull the load).

Feasibility is monotone in the load change — a bigger change only ever
lowers the speed margin on an increase (or raises the exhaust temperature),
and does the mirror image on a decrease — so bisection cannot miss the
feasible interval, the same argument as the battery pack's power solver.
"""

from __future__ import annotations

from enum import StrEnum

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from statetwin.contracts import Asset
from statetwin.twinpacks.gen.model import GeneratorEstimatorPack

# Replay substep in seconds. The fastest pack time constant is tau_tc = 3 s,
# so RK4 at 1 s is comfortably stable.
_SUBSTEP_S = 1.0
_MAX_BISECTION_ITER = 100
_CHANGE_TOL_W = 1.0


class LoadDirection(StrEnum):
    """Which way the load moves."""

    UP = "up"
    DOWN = "down"


class RampConstraints(BaseModel):
    """The equipment limits a capability must respect (REQ-GEN-02).

    Every field is optional; `None` means "not enforced". Speed limits are
    ratios of rated speed (the ISO 8528-5 figures are ratios); the exhaust
    limit is kelvin; the fuel cap is watts.
    """

    model_config = ConfigDict(extra="forbid")

    min_shaft_speed_ratio: float | None = Field(default=None, gt=0.0)
    max_shaft_speed_ratio: float | None = Field(default=None, gt=0.0)
    max_exhaust_temperature_k: float | None = Field(default=None, gt=0.0)
    max_fuel_power_w: float | None = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def _no_contradictions(self) -> RampConstraints:
        if (
            self.min_shaft_speed_ratio is not None
            and self.max_shaft_speed_ratio is not None
            and self.min_shaft_speed_ratio >= self.max_shaft_speed_ratio
        ):
            raise ValueError("min_shaft_speed_ratio must be below max_shaft_speed_ratio")
        return self


class RampCapability(BaseModel):
    """What the machine can accept over the stated duration, from this state.

    For `load_step_capability` the answer is the load step in `step_w`; for
    `ramp_capability` the same change spread evenly over the window, quoted
    as `rate_w_per_s`. `limited_by` names the binding limit — a speed ratio,
    the exhaust temperature, or the maximum fuel rate — or None when no
    declared limit bound before the domain edge.
    """

    duration_s: float
    step_w: float = Field(ge=0.0)
    rate_w_per_s: float = Field(ge=0.0)
    limited_by: str | None = None


def constraints_from_pack(pack: GeneratorEstimatorPack, asset: Asset) -> RampConstraints:
    """Collect the pack's declared limits into solver constraints.

    Speed ratios and the exhaust temperature come from `limits()`; the fuel
    cap is the nameplate `max_fuel_power_W` when the asset carries one (a
    derated engine), else the pack domain's fuel ceiling.
    """
    by_name = {lim.name: lim for lim in pack.limits(asset)}
    return RampConstraints(
        min_shaft_speed_ratio=by_name["min_shaft_speed_ratio"].value,
        max_shaft_speed_ratio=by_name["max_shaft_speed_ratio"].value,
        max_exhaust_temperature_k=by_name["max_exhaust_temperature"].value,
        max_fuel_power_w=float(
            asset.nameplate.get("max_fuel_power_W", pack.domain().input_ranges["fuel_power"].upper)
        ),
    )


def _margins(
    x: np.ndarray,
    omega_rated: float,
    constraints: RampConstraints,
) -> list[tuple[float, str]]:
    """Every constraint margin at one state, most tightly binding last."""
    out: list[tuple[float, str]] = []
    ratio = x[0] / omega_rated
    if constraints.min_shaft_speed_ratio is not None:
        out.append((float(ratio - constraints.min_shaft_speed_ratio), "min_shaft_speed_ratio"))
    if constraints.max_shaft_speed_ratio is not None:
        out.append((float(constraints.max_shaft_speed_ratio - ratio), "max_shaft_speed_ratio"))
    if constraints.max_exhaust_temperature_k is not None:
        out.append(
            (
                float(constraints.max_exhaust_temperature_k - x[2]),
                "max_exhaust_temperature",
            )
        )
    return out


def _replay_worst_margin(
    pack: GeneratorEstimatorPack,
    x: np.ndarray,
    u: np.ndarray,
    p: np.ndarray,
    constraints: RampConstraints,
    change_w: float,
    duration_s: float,
    direction: LoadDirection,
    ramp: bool,
) -> tuple[float, str]:
    """The tightest margin over the whole replay, with its limit name.

    The replay moves the load from its current value toward the final value
    (in one step, or as a linear ramp when `ramp`), with the governor fuel
    following the load, and checks every declared limit at the initial state,
    at every substep end and at the steady state the final load implies.
    Margins mix ratio and kelvin scales; only which constraint binds near
    zero matters, never their ordering away from it.
    """
    omega_rated = float(p[4])
    base_load = float(u[1])
    final_load = base_load + change_w if direction is LoadDirection.UP else base_load - change_w
    steps = max(1, int(duration_s / _SUBSTEP_S))

    margins = _margins(x, omega_rated, constraints)
    if constraints.max_fuel_power_w is not None:
        # The fuel cap in load terms: the largest load the engine can pull at
        # its maximum fuel rate, normalised by rated power. This — not the
        # speed band — is what stops an under-fuelled machine.
        max_pull_w = float(p[2] * (constraints.max_fuel_power_w - p[1]))
        margins.append(((max_pull_w - final_load) / float(p[3]), "max_fuel_power"))
    if not margins:
        return float("inf"), ""

    xx = x.copy()
    for k in range(steps):
        load_t = base_load + (final_load - base_load) * ((k + 1) / steps if ramp else 1.0)
        fuel = _governor_fuel(load_t, p, constraints)
        if xx[0] <= 0:
            # The machine stalled: the deepest dip violation the model can
            # express, and the replay cannot continue through zero speed.
            return -1.0, "min_shaft_speed_ratio"
        xx = pack.step(xx, np.array([fuel, load_t, u[2]]), p, _SUBSTEP_S)
        margins.extend(_margins(xx, omega_rated, constraints))

    # The thermal steady state the final load implies, beyond the window:
    # first-order exhaust dynamics approach it monotonically, so the replay
    # never overshoots it and the steady margin is the honest end check.
    steady = pack.steady_state(
        np.array([_governor_fuel(final_load, p, constraints), final_load, u[2]]), p
    )
    if constraints.max_exhaust_temperature_k is not None:
        margins.append(
            (
                constraints.max_exhaust_temperature_k - steady["exhaust_temperature"],
                "max_exhaust_temperature",
            )
        )

    margin, name = min(margins, key=lambda m: m[0])
    return margin, name


def _governor_fuel(load_w: float, p: np.ndarray, constraints: RampConstraints) -> float:
    """Steady-state fuel for the load under the Willans line, capped."""
    demanded = p[1] + load_w / p[2]
    cap = constraints.max_fuel_power_w
    return float(min(demanded, cap)) if cap is not None else float(demanded)


def _capability(
    pack: GeneratorEstimatorPack,
    x: np.ndarray,
    u: np.ndarray,
    p: np.ndarray,
    asset: Asset,
    duration_s: float,
    direction: LoadDirection,
    *,
    ramp: bool,
) -> RampCapability:
    """The largest load change (step or ramp) the limits allow over the window."""
    if duration_s <= 0:
        raise ValueError(f"duration_s must be positive, got {duration_s}")
    constraints = constraints_from_pack(pack, asset)
    base_load = float(u[1])
    limit = pack.domain().input_ranges["load_power"].upper
    max_change = limit - base_load if direction is LoadDirection.UP else base_load
    rate = max_change / duration_s if max_change > 0 else 0.0
    if max_change <= 0:
        return RampCapability(duration_s=duration_s, step_w=0.0, rate_w_per_s=0.0)

    def feasibility(change: float) -> tuple[float, str]:
        return _replay_worst_margin(pack, x, u, p, constraints, change, duration_s, direction, ramp)

    margin, name = feasibility(0.0)
    if margin < 0:
        # A limit already crossed at rest reports zero with the binding
        # limit named — an honest "none", never a guessed number.
        return RampCapability(duration_s=duration_s, step_w=0.0, rate_w_per_s=0.0, limited_by=name)

    margin, name = feasibility(max_change)
    if margin >= 0:
        return RampCapability(
            duration_s=duration_s, step_w=max_change, rate_w_per_s=rate, limited_by=None
        )

    # Bisection: lo feasible, hi infeasible, feasibility monotone in change.
    lo, hi = 0.0, max_change
    for _ in range(_MAX_BISECTION_ITER):
        mid = 0.5 * (lo + hi)
        if hi - lo < _CHANGE_TOL_W:
            break
        mid_margin, _ = feasibility(mid)
        if mid_margin >= 0:
            lo = mid
        else:
            hi = mid
    margin, name = feasibility(lo)
    return RampCapability(
        duration_s=duration_s, step_w=lo, rate_w_per_s=lo / duration_s, limited_by=name
    )


def load_step_capability(
    pack: GeneratorEstimatorPack,
    x,
    u,
    p,
    asset: Asset,
    duration_s: float,
    direction: LoadDirection,
) -> RampCapability:
    """The largest load step the limits allow over the stated duration."""
    return _capability(pack, x, u, p, asset, duration_s, direction, ramp=False)


def ramp_capability(
    pack: GeneratorEstimatorPack,
    x,
    u,
    p,
    asset: Asset,
    duration_s: float,
    direction: LoadDirection,
) -> RampCapability:
    """The fastest even load ramp the limits allow over the stated duration."""
    return _capability(pack, x, u, p, asset, duration_s, direction, ramp=True)
