"""Available charge and discharge power for the battery pack (I03-5).

REQ-BES-01: the available power for a stated duration respects the
voltage, current, state-of-charge and core temperature limits together.
REQ-BES-02: it is computed from the unfavourable end of each range —

* the power number is quoted on the end-of-window terminal voltage
  (a discharge sags through the window, a charge rises), and
* when the state estimate carries a standard deviation, the constraint
  margins use the SOC-low / core-hot end of the distribution.

The largest feasible current is found by bisection. Every constraint
here is monotone in the current magnitude — a larger discharge lowers
the terminal voltage, drains SOC faster and heats harder, and a larger
charge does the mirror image — so for each direction the feasible set
is an interval starting at zero and bisection cannot miss it. The
solver never extrapolates beyond the pack's own model: it replays
`pack.step` over the window and checks the margins at every substep
end, so a transient (the polarisation swing in the first seconds) is
checked, not assumed away.

The current search is capped by the pack's declared operating domain
(`domain()`): a supervision limit beyond the tested range is refused
rather than silently clipped (AGENTS.md rule 3 — never weaken a check).
A limit already crossed at rest reports zero power with the binding
limit named — an honest "none", never a guessed number (rule 6).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from statetwin.contracts import Asset
from statetwin.twinpacks.bess.model import BatteryEstimatorPack, _open_circuit_voltage

# Feasibility tolerance: a margin within this of zero counts as feasible,
# so a limit exactly touched is not rejected by float noise.
_MARGIN_TOL = 1e-9
# Bisection stops when the bracket is narrower than this (amperes).
_CURRENT_TOL_A = 1e-3
_MAX_BISECTION_ITER = 60
# Integration substep cap for replaying pack.step. The polarisation time
# constant is R1*C1 = 10 s, so 2 s keeps RK4 comfortably stable; callers
# with only slow constraints (SOC) may pass a coarser value.
_DEFAULT_MAX_SUBSTEP_S = 2.0


class PowerConstraints(BaseModel):
    """The equipment limits available power must respect (REQ-BES-01).

    Every field is optional; `None` means "not enforced", which is how
    the per-limit checks isolate one limit at a time. SI units: volts,
    amperes, kelvin; SOC is a fraction in [0, 1].
    """

    model_config = ConfigDict(extra="forbid")

    min_cell_voltage: float | None = Field(default=None, gt=0.0)
    max_cell_voltage: float | None = Field(default=None, gt=0.0)
    max_core_temperature_k: float | None = Field(default=None, gt=0.0)
    max_discharge_current_a: float | None = Field(default=None, gt=0.0)
    max_charge_current_a: float | None = Field(default=None, gt=0.0)
    min_soc: float | None = Field(default=None, ge=0.0, le=1.0)
    max_soc: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _no_contradictions(self) -> PowerConstraints:
        if (
            self.min_cell_voltage is not None
            and self.max_cell_voltage is not None
            and self.min_cell_voltage >= self.max_cell_voltage
        ):
            raise ValueError("min_cell_voltage must be below max_cell_voltage")
        if self.min_soc is not None and self.max_soc is not None and self.min_soc >= self.max_soc:
            raise ValueError("min_soc must be below max_soc")
        return self


class AvailablePower(BaseModel):
    """What the pack can do over the stated duration, from the current state.

    `discharge_w` and `charge_w` are magnitudes (both >= 0); the charge
    current itself would be negative. `*_limited_by` names the constraint
    that set the ceiling, or None when no constraint was declared.
    """

    duration_s: float
    discharge_w: float
    charge_w: float
    discharge_current_a: float
    charge_current_a: float
    discharge_limited_by: str | None
    charge_limited_by: str | None


def constraints_from_pack(pack: BatteryEstimatorPack, asset: Asset) -> PowerConstraints:
    """Collect the pack's declared limits into solver constraints.

    Voltage and core temperature come from `limits()`; the current bounds
    are the pack's tested operating domain (`domain()`); SOC is bounded by
    the definition of state of charge, not by a nameplate source.
    """
    by_name = {lim.name: lim for lim in pack.limits(asset)}
    current = pack.domain().input_ranges["current"]
    return PowerConstraints(
        min_cell_voltage=by_name["min_cell_voltage"].value,
        max_cell_voltage=by_name["max_cell_voltage"].value,
        max_core_temperature_k=by_name["max_core_temperature"].value,
        max_discharge_current_a=current.upper,
        max_charge_current_a=-current.lower,
        min_soc=0.0,
        max_soc=1.0,
    )


def _terminal_voltage(soc: float, v1: float, t_core: float, current: float, p: np.ndarray) -> float:
    return _open_circuit_voltage(soc, t_core, p) - v1 - current * p[1]


def _worst_discharge_margin(
    x: np.ndarray, current: float, p: np.ndarray, c: PowerConstraints, std_soc: float, std_t: float
) -> tuple[float, str]:
    """The tightest discharge margin at one state, with its limit name.

    Unfavourable end of the state distribution: SOC shifted low, core
    temperature shifted high (REQ-BES-02).
    """
    soc, v1, t_core, _ = x
    soc_eff = soc - std_soc
    t_eff = t_core + std_t
    v = _terminal_voltage(soc_eff, v1, t_eff, current, p)
    margins = [
        (v - c.min_cell_voltage, "min_cell_voltage")
        if c.min_cell_voltage is not None
        else (math.inf, ""),
    ]
    if c.max_core_temperature_k is not None:
        margins.append((c.max_core_temperature_k - t_eff, "max_core_temperature"))
    if c.min_soc is not None:
        margins.append((soc_eff - c.min_soc, "min_soc"))
    return min(margins, key=lambda m: m[0])


def _worst_charge_margin(
    x: np.ndarray, current: float, p: np.ndarray, c: PowerConstraints, std_soc: float, std_t: float
) -> tuple[float, str]:
    """The tightest charge margin at one state (current is negative)."""
    soc, v1, t_core, _ = x
    soc_eff = soc + std_soc  # charging into a high-SOC cell is the risk
    t_eff = t_core + std_t
    v = _terminal_voltage(soc_eff, v1, t_eff, current, p)
    margins = [
        (c.max_cell_voltage - v, "max_cell_voltage")
        if c.max_cell_voltage is not None
        else (math.inf, ""),
    ]
    if c.max_core_temperature_k is not None:
        margins.append((c.max_core_temperature_k - t_eff, "max_core_temperature"))
    if c.max_soc is not None:
        margins.append((c.max_soc - soc_eff, "max_soc"))
    return min(margins, key=lambda m: m[0])


def _solve_direction(
    pack: BatteryEstimatorPack,
    x0: np.ndarray,
    t_amb: float,
    p: np.ndarray,
    c: PowerConstraints,
    duration_s: float,
    std_soc: float,
    std_t: float,
    ceiling_a: float,
    max_substep_s: float,
    discharge: bool,
) -> tuple[float, str | None, np.ndarray]:
    """Largest current magnitude in [0, ceiling] whose whole window stays
    inside the margins, plus the binding limit name (None if unbounded)
    and the state at the end of the feasible window."""
    margin = _worst_discharge_margin if discharge else _worst_charge_margin
    n_substeps = max(1, math.ceil(duration_s / max_substep_s))
    dt = duration_s / n_substeps

    def window(magnitude: float) -> list[np.ndarray]:
        current = magnitude if discharge else -magnitude
        u = np.array([current, t_amb])
        states, x = [], x0
        for _ in range(n_substeps):
            x = pack.step(x, u, p, dt)
            states.append(x)
        return states

    def feasible(states: list[np.ndarray], current: float) -> bool:
        # A nan margin means the integration itself diverged (a substep
        # coarser than the polarisation time constant can do this): that is
        # infeasibility, never a free pass — nan fails no check. inf is not
        # divergence: it is the "no constraint declared" margin.
        return all(
            not math.isnan(worst := margin(x, current, p, c, std_soc, std_t)[0])
            and worst >= -_MARGIN_TOL
            for x in states
        )

    def binding(states: list[np.ndarray], current: float) -> str | None:
        # The limit with the smallest margin anywhere in the window is the
        # one that bound the answer.
        worst, name = math.inf, ""
        for x in states:
            step_worst, step_name = margin(x, current, p, c, std_soc, std_t)
            if step_worst < worst:
                worst, name = step_worst, step_name
        return name or None

    if not feasible(window(0.0), 0.0):
        # A limit is already crossed at rest: zero power, honestly named.
        states = window(0.0)
        return 0.0, binding(states, 0.0), states[-1]

    if feasible(window(ceiling_a), ceiling_a if discharge else -ceiling_a):
        states = window(ceiling_a)
        return ceiling_a, binding(states, ceiling_a if discharge else -ceiling_a), states[-1]

    lo, hi = 0.0, ceiling_a
    for _ in range(_MAX_BISECTION_ITER):
        mid = 0.5 * (lo + hi)
        if feasible(window(mid), mid if discharge else -mid):
            lo = mid
        else:
            hi = mid
        if hi - lo < _CURRENT_TOL_A:
            break
    states = window(lo)
    return lo, binding(states, lo if discharge else -lo), states[-1]


def available_power(
    pack: BatteryEstimatorPack,
    x: Sequence[float],
    u: Sequence[float],
    p: Sequence[float],
    constraints: PowerConstraints,
    duration_s: float,
    std: Sequence[float] | None = None,
    max_substep_s: float = _DEFAULT_MAX_SUBSTEP_S,
) -> AvailablePower:
    """Available discharge and charge power over `duration_s`.

    `x` is the state estimate [soc, V1, T_core, T_surface], `u` the input
    [current, ambient temperature] (its current is the pre-pulse value; the
    window is integrated at each candidate pulse current), `p` the pack's
    parameter vector. `std` is the optional state standard deviation in the
    same order as `x`; margins use its SOC and core-temperature components
    on the unfavourable side (REQ-BES-02).
    """
    if duration_s <= 0:
        raise ValueError(f"duration must be positive, got {duration_s}")
    x_arr = np.asarray(x, dtype=float)
    u_arr = np.asarray(u, dtype=float)
    p_arr = np.asarray(p, dtype=float)
    if x_arr.shape != (4,):
        raise ValueError(f"x must be [soc, V1, T_core, T_surface], got shape {x_arr.shape}")
    if u_arr.shape != (2,):
        raise ValueError(f"u must be [current, ambient_temperature], got shape {u_arr.shape}")

    if std is None:
        std_soc = std_t = 0.0
    else:
        std_arr = np.asarray(std, dtype=float)
        if std_arr.shape != (4,):
            raise ValueError(f"std must match x (4 entries), got shape {std_arr.shape}")
        if (std_arr < 0).any():
            raise ValueError(f"std must be non-negative, got {std_arr}")
        std_soc, std_t = float(std_arr[0]), float(std_arr[2])

    # A supervision limit beyond the tested operating domain is refused,
    # not clipped: the pack must not imply it was validated there.
    domain_current = pack.domain().input_ranges["current"]
    if (
        constraints.max_discharge_current_a is not None
        and constraints.max_discharge_current_a > domain_current.upper
    ):
        raise ValueError(
            f"max_discharge_current_a ({constraints.max_discharge_current_a}) lies outside "
            f"the pack's operating domain ({domain_current.upper} A discharge)"
        )
    if (
        constraints.max_charge_current_a is not None
        and constraints.max_charge_current_a > -domain_current.lower
    ):
        raise ValueError(
            f"max_charge_current_a ({constraints.max_charge_current_a}) lies outside "
            f"the pack's operating domain ({-domain_current.lower} A charge)"
        )

    t_amb = float(u_arr[1])
    discharge_a, discharge_by, end_dis = _solve_direction(
        pack,
        x_arr,
        t_amb,
        p_arr,
        constraints,
        duration_s,
        std_soc,
        std_t,
        ceiling_a=constraints.max_discharge_current_a or domain_current.upper,
        max_substep_s=max_substep_s,
        discharge=True,
    )
    charge_a, charge_by, end_chg = _solve_direction(
        pack,
        x_arr,
        t_amb,
        p_arr,
        constraints,
        duration_s,
        std_soc,
        std_t,
        ceiling_a=constraints.max_charge_current_a or -domain_current.lower,
        max_substep_s=max_substep_s,
        discharge=False,
    )

    # REQ-BES-02: the power is quoted on the end-of-window terminal voltage
    # — the unfavourable end of the trajectory, where a discharge sags and
    # a charge peaks. The uncertainty shift acts on the constraint margins
    # (which cap the current), not on the watts read-back: the reported
    # power describes the feasible operating point of the mean estimate.
    v_dis_end = _terminal_voltage(end_dis[0], end_dis[1], end_dis[2], discharge_a, p_arr)
    v_chg_end = _terminal_voltage(end_chg[0], end_chg[1], end_chg[2], -charge_a, p_arr)

    return AvailablePower(
        duration_s=duration_s,
        discharge_w=discharge_a * v_dis_end,
        charge_w=charge_a * v_chg_end,
        discharge_current_a=discharge_a,
        charge_current_a=charge_a,
        discharge_limited_by=discharge_by,
        charge_limited_by=charge_by,
    )
