"""Estimate validity: in domain, extrapolated, abstain (I04-3, REQ-ENG-03/04).

Spec section 5.3: before the engine publishes, it checks the tested range and
the state of the filter. This module is that check, and it is pack-agnostic —
it consumes the pack's declared `OperatingDomain` (from `pack.domain()`) and
uncertainty ceilings passed in by the caller, never a device-specific name
(REQ-PCK-01). It decides among the contract's three `Validity` values:

- `in_domain` — every input is inside its tested range and nothing else fails.
- `extrapolated` — an input is outside its tested range. The estimate may
  still be published, but labelled: the model has no evidence there.
- `abstain` — the engine refuses to publish: inputs missing too long,
  uncertainty beyond the pack's limit, a diverged filter, or a physically
  impossible input.

An abstain is a first-class result. `guarded_step` returns no distribution at
all on abstain — there is no number that could be silently read as an
estimate (AGENTS.md: an honest "I don't know" beats a confident wrong number).

Deterministic and pure: `classify` draws nothing and mutates nothing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

import numpy as np

from statetwin.contracts import Interval, StateDistribution, Validity
from statetwin.engine.ukf import FilterDiverged, UnscentedKalmanFilter

__all__ = ["ValidityPolicy", "ValidityVerdict", "classify", "guarded_step"]


# How far ahead of the engine's clock a timestamp may be before the input age is
# treated as impossible. An assumption: ordinary clock jitter between machines.
_CLOCK_TOLERANCE_S = 1.0


def _frozen(mapping: Mapping[str, Interval] | Mapping[str, float]) -> Mapping:
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class ValidityPolicy:
    """What one pack allows the engine to publish.

    `input_ranges` is the pack's tested operating domain (REQ-PCK-04), keyed
    by input name. `hard_input_limits` optionally bounds each input beyond
    the tested range: outside a hard limit the input is not merely untested
    but physically wrong, and the gate abstains instead of extrapolating.
    `max_input_age_s` is how long the pack tolerates missing inputs, and
    `max_state_std` caps each state's standard deviation at the pack's limit.
    """

    input_ranges: Mapping[str, Interval]
    hard_input_limits: Mapping[str, Interval] = field(default_factory=dict)
    max_input_age_s: float | None = None
    max_state_std: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.input_ranges:
            # Without a declared domain nothing can ever be in_domain; refuse
            # to build a gate that could only lie.
            raise ValueError("a validity policy needs at least one tested input range")
        if self.max_input_age_s is not None and self.max_input_age_s <= 0:
            raise ValueError(f"max_input_age_s must be positive, got {self.max_input_age_s}")
        for name, ceiling in self.max_state_std.items():
            if not ceiling > 0:
                raise ValueError(
                    f"the uncertainty ceiling for '{name}' must be positive, got {ceiling}"
                )
        object.__setattr__(self, "input_ranges", _frozen(self.input_ranges))
        object.__setattr__(self, "hard_input_limits", _frozen(self.hard_input_limits))
        object.__setattr__(self, "max_state_std", _frozen(self.max_state_std))


@dataclass(frozen=True)
class ValidityVerdict:
    """One publish-or-withhold decision, with the reason stated for a human."""

    validity: Validity
    reason: str = ""


def classify(
    policy: ValidityPolicy,
    *,
    inputs: Mapping[str, float],
    input_age_s: float | None = None,
    state_std: Mapping[str, float] | None = None,
) -> ValidityVerdict:
    """Decide the validity of one estimate from the inputs and the filter spread.

    `inputs` maps the current input values by name; `input_age_s` is the age
    of the freshest input (None when there is none); `state_std` maps the
    filter's posterior standard deviations by state name. Checks run from the
    strongest refusal to the weakest: abstain reasons first, then the
    extrapolated flag, then a clean `in_domain`.
    """
    if input_age_s is not None and not input_age_s >= -_CLOCK_TOLERANCE_S:
        return ValidityVerdict(
            Validity.ABSTAIN, f"the input age is not possible ({input_age_s:g} s); check the clocks"
        )

    # REQ-ENG-03, reason 1: inputs missing longer than the pack allows.
    if policy.max_input_age_s is not None and (
        input_age_s is None or input_age_s > policy.max_input_age_s
    ):
        age = "no fresh input at all" if input_age_s is None else f"{input_age_s:g} s"
        return ValidityVerdict(
            Validity.ABSTAIN,
            f"inputs are missing ({age}), longer than the pack allows "
            f"({policy.max_input_age_s:g} s)",
        )

    # An input the pack declares but nobody supplied is missing, however
    # healthy the others look.
    absent = [name for name in policy.input_ranges if name not in inputs]
    if absent:
        return ValidityVerdict(
            Validity.ABSTAIN, f"required inputs are missing: {', '.join(sorted(absent))}"
        )

    for name, value in inputs.items():
        if not math.isfinite(value):
            return ValidityVerdict(Validity.ABSTAIN, f"input '{name}' is not a finite number")
        # An input the tested domain does not even name cannot be judged
        # in_domain; treating it as known would invent coverage.
        if name not in policy.input_ranges:
            return ValidityVerdict(
                Validity.ABSTAIN, f"input '{name}' is not covered by the tested domain"
            )
        # Outside a hard limit the input is physically wrong, not merely
        # untested: extrapolating from it would be guessing.
        if name in policy.hard_input_limits:
            bound = policy.hard_input_limits[name]
            if not bound.contains(float(value)):
                return ValidityVerdict(
                    Validity.ABSTAIN,
                    f"input '{name}' value {value:g} is outside the physical "
                    f"limits [{bound.lower:g}, {bound.upper:g}]",
                )

    # REQ-ENG-03, reason 2: state uncertainty beyond the pack's limit.
    state_std = state_std or {}
    for name, std in state_std.items():
        if not math.isfinite(std):
            return ValidityVerdict(
                Validity.ABSTAIN, f"the uncertainty of state '{name}' is not a finite number"
            )
    for name, ceiling in policy.max_state_std.items():
        if name not in state_std:
            return ValidityVerdict(
                Validity.ABSTAIN, f"the uncertainty of state '{name}' is unknown"
            )
        if state_std[name] > ceiling:
            return ValidityVerdict(
                Validity.ABSTAIN,
                f"state '{name}' uncertainty {state_std[name]:g} exceeds the "
                f"pack limit {ceiling:g}",
            )

    # REQ-ENG-04: outside the tested range is never in_domain. The estimate
    # may still be published, labelled extrapolated.
    for name, value in inputs.items():
        tested = policy.input_ranges[name]
        if not tested.contains(float(value)):
            return ValidityVerdict(
                Validity.EXTRAPOLATED,
                f"input '{name}' value {value:g} is outside the tested range "
                f"[{tested.lower:g}, {tested.upper:g}]",
            )

    return ValidityVerdict(Validity.IN_DOMAIN)


def guarded_step(
    filt: UnscentedKalmanFilter,
    *,
    u: np.ndarray,
    dt: float,
    measurement: np.ndarray,
    policy: ValidityPolicy,
    inputs: Mapping[str, float],
    input_age_s: float | None = None,
) -> tuple[StateDistribution | None, ValidityVerdict]:
    """One filter step, with the publish decision made by `policy`.

    Returns the posterior distribution and the verdict, or `(None, abstain)`
    when the filter diverged (REQ-ENG-03, reason 3). A diverged filter has a
    partially updated, unrepresentable state — rebuild it rather than reuse
    the instance. Any other error (a wiring bug, a dimension mismatch) is
    re-raised: only divergence is converted into an abstain, because an
    abstain that hid a bug would be a confident wrong silence.
    """
    # Checked before the step: a bad reading must not enter the filter, and the
    # filter stays usable when good readings return.
    if not np.all(np.isfinite(u)):
        return None, ValidityVerdict(Validity.ABSTAIN, "an input is not a finite number")
    if not np.all(np.isfinite(measurement)):
        return None, ValidityVerdict(Validity.ABSTAIN, "a sensor reading is not a finite number")
    try:
        filt.step(u, dt, measurement)
    except FilterDiverged as error:
        return None, ValidityVerdict(Validity.ABSTAIN, f"the filter diverged: {error}")

    distribution = filt.distribution()
    verdict = classify(
        policy,
        inputs=inputs,
        input_age_s=input_age_s,
        state_std=dict(zip(distribution.names, distribution.std, strict=True)),
    )
    if verdict.validity is Validity.ABSTAIN:
        # First-class abstain: no distribution to silently read a number from.
        return None, verdict
    return distribution, verdict
