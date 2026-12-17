"""Equipment faults on a schedule (REQ-SBX-05, I02-4).

The four fault kinds of `docs/SANDBOX.md` — ageing, reduced cooling,
reduced efficiency and loss of one unit — applied to the heated-mass
test plant (I01-4). Each test proves the timing contract: a fault
governs exactly the steps that begin within its window
(start_s <= t < end_s, the same half-open windows as the load
profiles), so its first effect is the sample stamped
`start_s + step_s`, and the step beginning at `end_s` runs unfaulted
with the plant's parameters restored to their exact values — no
residue. The state keeps the fault's thermal history (a lump heated
while cooling was reduced does not snap back); after the window the
difference to the unfaulted run only decays, which the compose test
checks.

All timing draws come from the runner's seeded generator entry point
(`schedule.reset(runner.rng)`, the I02-3 sensor seam); the
deterministic faults here draw nothing, so runs stay
REQ-SBX-01-deterministic.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from statetwin.sandbox.faults import EquipmentFault, FaultSchedule
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

STEP_S = 1.0
DURATION_S = 30.0
WINDOW = (10.0, 20.0)
FIRST_AFFECTED_SAMPLE = WINDOW[0] + STEP_S
LAST_AFFECTED_SAMPLE = WINDOW[1]  # produced by the step beginning at 19 s


def _config(seed: int = 7, step_s: float = STEP_S) -> RunConfig:
    return RunConfig(step_s=step_s, duration_s=DURATION_S, seed=seed)


def _constant_heating(power_w: float = 1000.0):
    def inputs(t_s: float) -> dict[str, float]:
        return {"heating_power": power_w}

    return inputs


def _fault(kind: str, target: str, magnitude: float = 0.5) -> EquipmentFault:
    return EquipmentFault(
        kind=kind,  # type: ignore[arg-type]
        start_s=WINDOW[0],
        end_s=WINDOW[1],
        magnitude=magnitude,
        target=target,
    )


def _run(*faults: EquipmentFault, step_s: float = STEP_S, seed: int = 7):
    schedule = FaultSchedule(list(faults), step_s=step_s) if faults else None
    runner = FixedStepRunner(
        HeatedMassPlant(),
        _config(step_s=step_s, seed=seed),
        inputs=_constant_heating(),
        faults=schedule,
    )
    return runner.run()


def _first_divergence(baseline, faulted) -> int:
    """Index of the first sample where the two runs' states differ."""
    for i, (a, b) in enumerate(zip(baseline.states, faulted.states, strict=True)):
        if a != b:
            return i
    raise AssertionError("runs never diverged")


def _probe_param(plant: HeatedMassPlant, parameter: str) -> float:
    # White-box on purpose: the timing contract is exactly what value
    # the plant's parameter carries during a step.
    return getattr(plant, f"_{parameter}")


def _probe(fault: EquipmentFault, times: list[float], parameter: str) -> list[float]:
    """Drive one fault by hand over a fresh plant, reading its parameter."""
    plant = HeatedMassPlant()
    plant.reset(np.random.default_rng(0))
    schedule = FaultSchedule([fault], step_s=STEP_S)
    values = []
    for t in times:
        schedule.before_step(t, {}, plant)
        values.append(_probe_param(plant, parameter))
    return values


# --- REQ-SBX-05: the four kinds, each starting and stopping on time ---------


@pytest.mark.req("REQ-SBX-05")
def test_reduced_cooling_starts_and_stops_on_time():
    baseline = _run()
    fault = _fault("reduced_cooling", "h_a", 0.5)
    schedule = FaultSchedule([fault], step_s=STEP_S)
    runner = FixedStepRunner(
        HeatedMassPlant(), _config(), inputs=_constant_heating(), faults=schedule
    )
    faulted = runner.run()
    # Cooling conductance drops, so the faulted lump runs hotter: the
    # first difference is the sample the step beginning at 10 s produces.
    assert faulted.times[_first_divergence(baseline, faulted)] == FIRST_AFFECTED_SAMPLE
    # The step beginning at 19 s is the last faulted one.
    end_index = faulted.times.index(LAST_AFFECTED_SAMPLE)
    assert faulted.states[end_index] != baseline.states[end_index]
    # Deactivation is exact: the plant's own cooling conductance is
    # back, bit for bit, before the step beginning at 20 s.
    assert _probe_param(runner.plant, "h_a") == HeatedMassPlant()._h_a


@pytest.mark.req("REQ-SBX-05")
def test_reduced_efficiency_starts_and_stops_on_time():
    baseline = _run()
    faulted = _run(_fault("reduced_efficiency", "heating_power", 0.5))
    first = _first_divergence(baseline, faulted)
    assert faulted.times[first] == FIRST_AFFECTED_SAMPLE
    end_index = faulted.times.index(LAST_AFFECTED_SAMPLE)
    assert faulted.states[end_index] != baseline.states[end_index]
    assert _first_divergence(baseline, faulted) == first


@pytest.mark.req("REQ-SBX-05")
def test_loss_of_one_unit_starts_and_stops_on_time():
    baseline = _run()
    faulted = _run(_fault("loss_of_one_unit", "c_thermal", 0.5))
    first = _first_divergence(baseline, faulted)
    assert faulted.times[first] == FIRST_AFFECTED_SAMPLE
    end_index = faulted.times.index(LAST_AFFECTED_SAMPLE)
    assert faulted.states[end_index] != baseline.states[end_index]


@pytest.mark.req("REQ-SBX-05")
def test_ageing_deepens_across_the_window_and_stops_on_time():
    baseline = _run()
    faulted = _run(_fault("ageing", "h_a", 0.5))
    first = _first_divergence(baseline, faulted)
    # The ramp starts at no degradation: the first faulted step's sample
    # already carries the degradation progressed to start_s + step_s.
    assert faulted.times[first] == FIRST_AFFECTED_SAMPLE
    start_index = faulted.times.index(FIRST_AFFECTED_SAMPLE)
    gaps = [
        abs(faulted.states[i]["core_temperature"] - baseline.states[i]["core_temperature"])
        for i in range(start_index, faulted.times.index(LAST_AFFECTED_SAMPLE) + 1)
    ]
    assert gaps[0] > 0.0
    assert gaps[-1] > gaps[0]  # degradation deepens across the window
    end_index = faulted.times.index(LAST_AFFECTED_SAMPLE)
    assert faulted.states[end_index] != baseline.states[end_index]


@pytest.mark.req("REQ-SBX-05")
def test_the_ramp_is_evaluated_at_the_sample_each_step_produces():
    # h_a halves linearly across [10, 20): at the sample stamped s the
    # conductance is 50 * (1 - 0.5 * (s - 10) / 10).
    values = _probe(_fault("ageing", "h_a", 0.5), [9.0, 10.0, 14.0, 19.0, 20.0], "h_a")
    assert values[0] == 50.0  # step beginning at 9 s: before the window
    assert values[1] == pytest.approx(47.5)  # sample 11 s: one tenth in
    assert values[2] == pytest.approx(37.5)  # sample 15 s: halfway
    assert values[3] == pytest.approx(25.0)  # sample 20 s: full magnitude
    assert values[4] == 50.0  # step beginning at 20 s: window over


@pytest.mark.req("REQ-SBX-05")
def test_the_parameter_is_patched_and_restored_exactly():
    values = _probe(_fault("reduced_cooling", "h_a", 0.5), [9.0, 10.0, 19.0, 20.0], "h_a")
    assert values[0] == 50.0  # not yet active
    assert values[1] == 25.0  # active on the step beginning at 10 s
    assert values[2] == 25.0  # still active on the step beginning at 19 s
    assert values[3] == 50.0  # deactivated exactly, original float back


@pytest.mark.req("REQ-SBX-05")
def test_each_kind_actually_changes_the_physics():
    # A "fault" that never shows in the trajectory would prove nothing.
    baseline = _run()
    for kind, target in (
        ("reduced_cooling", "h_a"),
        ("reduced_efficiency", "heating_power"),
        ("loss_of_one_unit", "c_thermal"),
        ("ageing", "h_a"),
    ):
        faulted = _run(_fault(kind, target))
        assert faulted.states != baseline.states, f"{kind} changed nothing"


@pytest.mark.req("REQ-SBX-05")
def test_reduced_efficiency_matches_a_hand_scaled_profile():
    # Half the commanded power through the fault must equal commanding
    # half the power inside the window: the fault is an input
    # transformation, nothing else.
    faulted = _run(_fault("reduced_efficiency", "heating_power", 0.5))

    def half_in_window(t_s: float) -> dict[str, float]:
        power = 500.0 if WINDOW[0] <= t_s < WINDOW[1] else 1000.0
        return {"heating_power": power}

    scaled = FixedStepRunner(HeatedMassPlant(), _config(), inputs=half_in_window).run()
    assert faulted.states == scaled.states


@pytest.mark.req("REQ-SBX-05")
def test_fault_windows_are_half_open_on_fractional_steps():
    # step_s = 0.1 is not binary-exact; float fuzz in `t0 + i * step`
    # must not shift activation or deactivation by a step.
    step_s = 0.1
    baseline = _run(step_s=step_s)
    faulted = _run(_fault("reduced_cooling", "h_a", 0.5), step_s=step_s)
    diffs = [
        i for i, (a, b) in enumerate(zip(baseline.states, faulted.states, strict=True)) if a != b
    ]
    # Activation is exact: the first difference is the sample the step
    # beginning at 10 s produces, and every sample after it differs
    # (the decayed thermal history), so the divergence is contiguous.
    assert faulted.times[diffs[0]] == pytest.approx(WINDOW[0] + step_s, abs=step_s / 2)
    assert diffs == list(range(diffs[0], len(baseline.states)))


# --- Determinism: faults draw from the runner's seeded generator ------------


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-05")
def test_two_runs_with_one_seed_are_identical_with_faults():
    first = _run(_fault("reduced_cooling", "h_a", 0.3), seed=7)
    second = _run(_fault("reduced_cooling", "h_a", 0.3), seed=7)
    assert first.to_json() == second.to_json()


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-05")
def test_a_reused_schedule_leaves_no_residue_in_the_next_run():
    # The same schedule object driving a second run must behave like a
    # fresh one: patches applied in run one are restored, never carried.
    fault = _fault("reduced_cooling", "h_a", 0.3)
    schedule = FaultSchedule([fault], step_s=STEP_S)
    reused = FixedStepRunner(
        HeatedMassPlant(), _config(), inputs=_constant_heating(), faults=schedule
    )
    reused.run()
    again = reused.run()
    fresh = _run(fault)
    assert again.states == fresh.states
    assert again.outputs == fresh.outputs


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-05")
def test_the_runner_hands_the_schedule_its_own_generator():
    # The I02-3 sensor seam: schedule.reset(runner.rng), called by the
    # runner, so any timing randomness would flow from the run seed.
    seen: list[object] = []

    class SpySchedule(FaultSchedule):
        def reset(self, rng=None) -> None:  # type: ignore[override]
            seen.append(rng)
            super().reset(rng)

    schedule = SpySchedule([_fault("reduced_cooling", "h_a", 0.3)], step_s=STEP_S)
    runner = FixedStepRunner(HeatedMassPlant(), _config(), faults=schedule)
    result = runner.run()
    assert seen == [runner.rng]
    assert len(result.states) == result.config.n_steps + 1


# --- Composition of overlapping faults of different kinds -------------------


@pytest.mark.req("REQ-SBX-05")
def test_overlapping_faults_of_different_kinds_compose():
    # Two h_a faults active together: factors multiply, both measured
    # from the plant's own value — order must not matter.
    a = _fault("reduced_cooling", "h_a", 0.5)
    b = EquipmentFault(
        kind="loss_of_one_unit", start_s=12.0, end_s=15.0, magnitude=0.5, target="h_a"
    )
    both = _run(a, b)
    only_a = _run(a)
    first = _first_divergence(only_a, both)
    # Fault b first affects the sample the step beginning at 12 s makes.
    assert both.times[first] == 13.0
    # Between 13 and 15 the doubled fault bites harder than either alone.
    mid = both.times.index(14.0)
    assert both.states[mid] != only_a.states[mid]
    # After b's window the runs share the same dynamics again: their
    # difference decays step by step instead of growing or stalling.
    end_index = both.times.index(15.0)
    gaps = [
        abs(both.states[i]["core_temperature"] - only_a.states[i]["core_temperature"])
        for i in range(end_index, len(both.times))
    ]
    assert all(gaps[i + 1] < gaps[i] for i in range(len(gaps) - 1))


# --- Invalid input is rejected, never silently ignored ----------------------


@pytest.mark.req("REQ-SBX-05")
def test_fault_start_before_zero_is_rejected():
    with pytest.raises(ValueError, match="start_s"):
        EquipmentFault(
            kind="reduced_cooling", start_s=-1.0, end_s=10.0, magnitude=0.5, target="h_a"
        )


@pytest.mark.req("REQ-SBX-05")
def test_fault_end_before_start_is_rejected():
    with pytest.raises(ValueError, match="end_s"):
        EquipmentFault(
            kind="reduced_cooling", start_s=10.0, end_s=10.0, magnitude=0.5, target="h_a"
        )


@pytest.mark.req("REQ-SBX-05")
def test_unknown_fault_kind_is_rejected():
    with pytest.raises(ValueError, match="unknown fault kind"):
        EquipmentFault(
            kind="drift",
            start_s=0.0,
            end_s=1.0,
            magnitude=0.5,
            target="h_a",  # type: ignore[arg-type]
        )


@pytest.mark.req("REQ-SBX-05")
@pytest.mark.parametrize("magnitude", [0.0, -0.1, 1.0, 1.5, math.inf, math.nan])
def test_out_of_range_magnitude_is_rejected(magnitude):
    with pytest.raises(ValueError, match="magnitude"):
        EquipmentFault(
            kind="reduced_cooling", start_s=0.0, end_s=1.0, magnitude=magnitude, target="h_a"
        )


@pytest.mark.req("REQ-SBX-05")
def test_overlapping_duplicate_faults_are_rejected():
    a = _fault("reduced_cooling", "h_a", 0.3)
    duplicate = _fault("reduced_cooling", "h_a", 0.7)
    with pytest.raises(ValueError, match="overlapping duplicate"):
        FaultSchedule([a, duplicate], step_s=STEP_S)


@pytest.mark.req("REQ-SBX-05")
def test_touching_duplicates_do_not_overlap():
    # Half-open windows that share an endpoint are a schedule, not a
    # duplicate: the first fault deactivates exactly when the second starts.
    a = _fault("reduced_cooling", "h_a", 0.3)
    b = EquipmentFault(
        kind="reduced_cooling", start_s=WINDOW[1], end_s=25.0, magnitude=0.7, target="h_a"
    )
    schedule = FaultSchedule([a, b], step_s=STEP_S)
    assert len(schedule.faults) == 2


@pytest.mark.req("REQ-SBX-05")
def test_unknown_plant_parameter_is_rejected_loudly():
    schedule = FaultSchedule([_fault("reduced_cooling", "no_such_parameter")], step_s=STEP_S)
    runner = FixedStepRunner(HeatedMassPlant(), _config(), faults=schedule)
    with pytest.raises(ValueError, match="no_such_parameter"):
        runner.run()


@pytest.mark.req("REQ-SBX-05")
def test_efficiency_fault_on_a_missing_input_is_rejected_loudly():
    schedule = FaultSchedule([_fault("reduced_efficiency", "no_such_input")], step_s=STEP_S)
    runner = FixedStepRunner(HeatedMassPlant(), _config(), faults=schedule)
    with pytest.raises(ValueError, match="no_such_input"):
        runner.run()


@pytest.mark.req("REQ-SBX-05")
def test_schedule_step_s_must_be_positive_and_finite():
    with pytest.raises(ValueError, match="step_s"):
        FaultSchedule([_fault("reduced_cooling", "h_a")], step_s=0.0)
    with pytest.raises(ValueError, match="step_s"):
        FaultSchedule([_fault("reduced_cooling", "h_a")], step_s=math.nan)
