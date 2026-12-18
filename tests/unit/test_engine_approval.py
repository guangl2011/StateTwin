"""The parameter-update approval gate (I04-8, REQ-ENG-09).

The gate knows only a headroom function over a parameter vector — never a
pack — so the same code path guards every device's online parameter
updates (REQ-ENG-01, the engine stays pack-agnostic). A real headroom
number comes from the margin core (REQ-MAR-01, the unfavourable end of
the 90% range); here a plain callable stands in for it.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.engine.approval import ParameterApprovalGate, UpdateStatus


def headroom_of_capacity(p: np.ndarray) -> float:
    """Headroom from a one-parameter vector: usable energy headroom in J.

    A larger capacity raises the usable-energy headroom (the riskier
    direction, REQ-ENG-09); this sign convention is the one the tests
    pin. `p[0]` is capacity in A·s.
    """
    return float(p[0]) * 3.2  # nominal cell voltage, arbitrary but fixed


def two_param_headroom(p: np.ndarray) -> float:
    """Headroom that rises with p[0] and falls with p[1]."""
    return float(p[0]) - float(p[1])


@pytest.fixture
def gate() -> ParameterApprovalGate:
    gate = ParameterApprovalGate(
        parameters=np.array([360000.0]),
        headroom_of=headroom_of_capacity,
    )
    return gate


@pytest.mark.req("REQ-ENG-09")
def test_update_that_reduces_headroom_applies_immediately(gate: ParameterApprovalGate) -> None:
    """A smaller capacity lowers headroom: the safe direction, so the
    update is in effect as soon as it is submitted."""
    decision = gate.submit(np.array([300000.0]))
    assert decision.status is UpdateStatus.APPLIED
    assert np.array_equal(gate.parameters, np.array([300000.0]))
    assert gate.headroom == pytest.approx(300000.0 * 3.2)


@pytest.mark.req("REQ-ENG-09")
def test_update_that_increases_headroom_has_no_effect_until_approved(
    gate: ParameterApprovalGate,
) -> None:
    """The core REQ-ENG-09 behaviour: a submitted update that would raise
    headroom leaves the live parameters — and so the headroom — unchanged
    until a human approves it."""
    before = gate.headroom
    decision = gate.submit(np.array([400000.0]))
    assert decision.status is UpdateStatus.HELD
    assert np.array_equal(gate.parameters, np.array([360000.0]))
    assert gate.headroom == pytest.approx(before)


@pytest.mark.req("REQ-ENG-09")
def test_approved_hold_applies_after_approval(gate: ParameterApprovalGate) -> None:
    """Once the human approves the held update, it takes effect."""
    decision = gate.submit(np.array([400000.0]))
    approved = gate.approve(decision.update_id)
    assert approved.status is UpdateStatus.APPROVED
    assert np.array_equal(gate.parameters, np.array([400000.0]))
    assert gate.headroom == pytest.approx(400000.0 * 3.2)


@pytest.mark.req("REQ-ENG-09")
def test_rejected_hold_never_applies(gate: ParameterApprovalGate) -> None:
    """A declined update is dropped: the live parameters stay where they
    were, and the hold leaves the pending list."""
    decision = gate.submit(np.array([400000.0]))
    rejected = gate.reject(decision.update_id)
    assert rejected.status is UpdateStatus.REJECTED
    assert np.array_equal(gate.parameters, np.array([360000.0]))
    assert gate.pending() == ()


@pytest.mark.req("REQ-ENG-09")
def test_unchanged_headroom_applies_without_approval(gate: ParameterApprovalGate) -> None:
    """An update that leaves headroom exactly where it was does not
    increase it, so it is not held."""
    decision = gate.submit(np.array([360000.0]))
    assert decision.status is UpdateStatus.APPLIED


@pytest.mark.req("REQ-ENG-09")
def test_awaiting_approval_lists_pending_holds(gate: ParameterApprovalGate) -> None:
    """Held updates are visible for review until decided; applied ones
    never enter the pending list."""
    first = gate.submit(np.array([380000.0]))
    second = gate.submit(np.array([420000.0]))
    assert [d.update_id for d in gate.pending()] == [first.update_id, second.update_id]
    gate.reject(first.update_id)
    assert [d.update_id for d in gate.pending()] == [second.update_id]


@pytest.mark.req("REQ-ENG-09")
def test_auto_applied_update_becomes_the_comparison_baseline(
    gate: ParameterApprovalGate,
) -> None:
    """Headroom is compared against the live parameters, so a safe update
    first and a risky one second is judged against the reduced headroom —
    the risky one is still held."""
    gate.submit(np.array([300000.0]))
    decision = gate.submit(np.array([350000.0]))
    assert decision.status is UpdateStatus.HELD
    assert np.array_equal(gate.parameters, np.array([300000.0]))


@pytest.mark.req("REQ-ENG-09")
def test_headroom_function_sees_the_candidate_not_the_pack() -> None:
    """The gate passes the candidate vector to the caller-supplied
    headroom function; it never touches a pack or a parameter name."""
    seen: list[np.ndarray] = []

    def record(p: np.ndarray) -> float:
        seen.append(np.asarray(p, dtype=float))
        return two_param_headroom(p)

    gate = ParameterApprovalGate(
        parameters=np.array([100.0, 10.0]),
        headroom_of=record,
    )
    gate.submit(np.array([110.0, 15.0]))  # headroom 95 -> 95: applies
    gate.submit(np.array([120.0, 10.0]))  # headroom 95 -> 110: held
    # The gate evaluates the live parameters for the "before" value too;
    # both candidates must appear, in submission order.
    assert [p.tolist() for p in seen if p.tolist() != [100.0, 10.0]] == [
        [110.0, 15.0],
        [120.0, 10.0],
    ]


@pytest.mark.req("REQ-ENG-09")
def test_unknown_update_id_is_rejected_with_keyerror(gate: ParameterApprovalGate) -> None:
    with pytest.raises(KeyError):
        gate.approve("no-such-update")
    with pytest.raises(KeyError):
        gate.reject("no-such-update")


@pytest.mark.req("REQ-ENG-09")
def test_approved_update_cannot_be_decided_twice(gate: ParameterApprovalGate) -> None:
    decision = gate.submit(np.array([400000.0]))
    gate.approve(decision.update_id)
    with pytest.raises(KeyError):
        gate.approve(decision.update_id)


@pytest.mark.req("REQ-ENG-09")
def test_non_finite_candidate_is_refused(gate: ParameterApprovalGate) -> None:
    with pytest.raises(ValueError, match="finite"):
        gate.submit(np.array([np.nan]))
    with pytest.raises(ValueError, match="finite"):
        gate.submit(np.array([np.inf]))


@pytest.mark.req("REQ-ENG-09")
def test_candidate_shape_must_match_live_parameters(gate: ParameterApprovalGate) -> None:
    with pytest.raises(ValueError, match="shape"):
        gate.submit(np.array([1.0, 2.0]))


def non_finite_headroom_for_new(p: np.ndarray) -> float:
    """A well-behaved headroom for the live parameters, NaN for others —
    a stand-in for a margin function that breaks on some inputs."""
    return 1.0 if float(p[0]) == 1.0 else float("nan")


@pytest.mark.req("REQ-ENG-09")
def test_non_finite_headroom_is_refused_not_published() -> None:
    """A headroom function that answers NaN raises instead of letting the
    gate compare against a number that is not one."""
    gate = ParameterApprovalGate(
        parameters=np.array([1.0]), headroom_of=non_finite_headroom_for_new
    )
    with pytest.raises(ValueError, match="finite"):
        gate.submit(np.array([2.0]))
