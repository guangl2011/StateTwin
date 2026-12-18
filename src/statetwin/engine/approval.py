"""Online parameter updates with an approval hold (I04-8, REQ-ENG-09).

Spec section 5.3, REQ-ENG-09: an online parameter update that reduces
headroom applies automatically; one that increases it is held for human
approval. Headroom is the safety quantity the margin core computes
(REQ-MAR-01, the unfavourable end of the 90% range), so "more headroom"
is the riskier direction: it widens what the product may run the
equipment at without a human having seen the change.

The gate knows neither a pack nor a parameter name. The caller supplies a
`headroom_of` function over the parameter vector — for a real pack that
function reads the pack's `limits` and `outputs` through the margin core
— so the same code path guards every device's updates (REQ-ENG-01).

Determinism (REQ-ENG-07 for this stage): the gate draws nothing, and its
decisions are pure functions of the vectors and the headroom function.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from itertools import count

import numpy as np

HeadroomFn = Callable[[np.ndarray], float]


def _as_parameter_vector(value: np.ndarray, what: str) -> np.ndarray:
    """Validate one parameter vector: 1-D and finite."""
    vector = np.asarray(value, dtype=float)
    if vector.ndim != 1:
        raise ValueError(f"{what} must be a 1-D vector, got shape {vector.shape}")
    if not np.all(np.isfinite(vector)):
        raise ValueError(f"{what} must be finite")
    return vector


def _headroom(headroom_of: HeadroomFn, p: np.ndarray) -> float:
    """Evaluate the headroom function and refuse non-finite answers.

    A headroom that is not a number cannot guard anything; publishing a
    decision from it would be a confident wrong number (AGENTS.md rule 6).
    """
    value = float(headroom_of(p))
    if not np.isfinite(value):
        raise ValueError(f"headroom function returned a non-finite value {value!r}")
    return value


class UpdateStatus(StrEnum):
    """The lifecycle of one submitted parameter update."""

    APPLIED = "applied"  # reduces headroom: in effect from submission
    HELD = "held"  # increases headroom: no effect until a human decides
    APPROVED = "approved"  # held update the human approved: now in effect
    REJECTED = "rejected"  # held update the human declined: never applied


@dataclass(frozen=True)
class ParameterDecision:
    """The outcome of one update submission or human decision.

    `candidate` is a copy — the caller cannot reach into the gate's state
    through the decision it was handed.
    """

    update_id: str
    status: UpdateStatus
    headroom_before: float
    headroom_after: float
    candidate: np.ndarray

    def __post_init__(self) -> None:
        # Frozen dataclass: enforce the copy contract at the boundary.
        object.__setattr__(self, "candidate", np.array(self.candidate, dtype=float))


class ParameterApprovalGate:
    """Guards online parameter updates by their effect on headroom.

    Live parameters start at the vector given; every applied update
    replaces them and becomes the baseline the next submission is judged
    against. A held update is invisible to the live parameters until
    `approve` — the whole point of REQ-ENG-09 — and `reject` drops it.
    """

    def __init__(self, *, parameters: np.ndarray, headroom_of: HeadroomFn) -> None:
        self._parameters = _as_parameter_vector(parameters, "parameters")
        self._headroom_of = headroom_of
        # Validate at construction: a gate whose own parameters have no
        # finite headroom would compare against nothing.
        self._headroom_of(self._parameters)
        self._decisions: dict[str, ParameterDecision] = {}
        self._pending: list[str] = []
        self._counter = count()

    # -- public state ------------------------------------------------------

    @property
    def parameters(self) -> np.ndarray:
        """The live parameter vector (a copy; the gate owns its state)."""
        return self._parameters.copy()

    @property
    def headroom(self) -> float:
        """The headroom of the live parameters."""
        return _headroom(self._headroom_of, self._parameters)

    def pending(self) -> tuple[ParameterDecision, ...]:
        """Held updates awaiting a human decision, in submission order."""
        return tuple(self._decisions[update_id] for update_id in self._pending)

    # -- update flow -------------------------------------------------------

    def submit(self, candidate: np.ndarray) -> ParameterDecision:
        """Judge one candidate update against the live parameters.

        Reduces headroom (or leaves it unchanged): applied immediately.
        Increases it: held — the live parameters stay untouched.
        """
        candidate = _as_parameter_vector(candidate, "candidate")
        if candidate.shape != self._parameters.shape:
            raise ValueError(
                f"candidate must have shape {self._parameters.shape}, got {candidate.shape}"
            )
        update_id = f"upd-{next(self._counter):08d}"
        before = self.headroom
        after = _headroom(self._headroom_of, candidate)
        decision = ParameterDecision(
            update_id=update_id,
            status=UpdateStatus.HELD if after > before else UpdateStatus.APPLIED,
            headroom_before=before,
            headroom_after=after,
            candidate=candidate,
        )
        self._decisions[update_id] = decision
        if decision.status is UpdateStatus.HELD:
            self._pending.append(update_id)
        else:
            self._apply(decision)
        return decision

    def approve(self, update_id: str) -> ParameterDecision:
        """Apply one held update; the human owns the increased headroom."""
        decision = self._decide(update_id, UpdateStatus.APPROVED)
        self._apply(decision)
        return decision

    def reject(self, update_id: str) -> ParameterDecision:
        """Drop one held update without ever applying it."""
        return self._decide(update_id, UpdateStatus.REJECTED)

    # -- internals ---------------------------------------------------------

    def _decide(self, update_id: str, status: UpdateStatus) -> ParameterDecision:
        held = self._decisions.get(update_id)
        if held is None or held.status is not UpdateStatus.HELD:
            raise KeyError(f"no held update with id {update_id!r}")
        before = self.headroom
        after = _headroom(self._headroom_of, held.candidate)
        decision = ParameterDecision(
            update_id=update_id,
            status=status,
            headroom_before=before,
            headroom_after=after,
            candidate=held.candidate,
        )
        self._decisions[update_id] = decision
        self._pending.remove(update_id)
        return decision

    def _apply(self, decision: ParameterDecision) -> None:
        self._parameters = decision.candidate.copy()
