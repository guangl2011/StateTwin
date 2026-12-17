"""The controller step interface: a product controller sees measurements only (REQ-SBX-07).

The sample controller below is a stub class in tests/, per I02-8: it
records everything the interface hands it so the tests can prove the
information barrier, and returns fixed setpoints to prove they reach
the plant.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime

import pytest

from statetwin.sandbox.controller import ControllerError
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.recorder import MEASUREMENTS_FILENAME, RunRecorder
from statetwin.sandbox.runner import FixedStepRunner, RunConfig


class SampleController:
    """The I02-8 sample controller: records what it sees, returns setpoints.

    A product controller stands outside the sandbox: it knows nothing
    about plants or runners, and receives only the (time, measurements)
    pairs the step interface hands it.
    """

    def __init__(self, setpoints: Mapping[str, float] | None = None) -> None:
        self.setpoints = dict(setpoints or {})
        self.seen: list[tuple[float, Mapping[str, float]]] = []

    def step(self, t_s: float, measurements: Mapping[str, float]) -> Mapping[str, float]:
        self.seen.append((t_s, measurements))
        return dict(self.setpoints)


class MutatingController(SampleController):
    """A badly behaved controller that edits the measurements it is handed."""

    def step(self, t_s: float, measurements: Mapping[str, float]) -> Mapping[str, float]:
        super().step(t_s, measurements)
        for key in measurements:
            measurements[key] = 0.0
        return {}


def _runner(controller=None, inputs=None, plant=None) -> FixedStepRunner:
    kwargs = {"inputs": inputs} if inputs is not None else {}
    return FixedStepRunner(
        plant or HeatedMassPlant(),
        RunConfig(step_s=0.1, duration_s=1.0, seed=42),
        controller=controller,
        **kwargs,
    )


# --- REQ-SBX-07: the controller sees measurements only ----------------------


@pytest.mark.req("REQ-SBX-07")
def test_controller_sees_only_observable_outputs_never_truth():
    seen = SampleController()
    _runner(controller=seen).run()
    assert seen.seen, "the controller was never called"
    for _, measurements in seen.seen:
        # HeatedMassPlant's truth state is core_temperature; its observable
        # output is surface_temperature. Truth must not appear, even under
        # another name.
        assert set(measurements) == {"surface_temperature"}
        assert "core_temperature" not in str(measurements)


@pytest.mark.req("REQ-SBX-07")
def test_controller_sees_the_values_the_measurements_file_records(tmp_path):
    calls = SampleController()
    units = {"surface_temperature": "K"}
    started = datetime(2026, 1, 1, tzinfo=UTC)
    with RunRecorder(tmp_path, asset_id="a1", units=units, started_at=started) as recorder:
        FixedStepRunner(
            HeatedMassPlant(),
            RunConfig(step_s=0.1, duration_s=1.0, seed=42),
            sink=recorder.record,
            controller=calls,
        ).run()
    recorded = {}
    with open(tmp_path / MEASUREMENTS_FILENAME, encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            recorded.setdefault(row["variable"], []).append(row["value"])
    seen_values = [measurements["surface_temperature"] for _, measurements in calls.seen]
    # The controller is called once per step, at the step's start time; the
    # recorder also writes the sample after the final step, one more than
    # the controller saw. Every value the controller saw must be exactly
    # the value the measurement file carries for the same instant.
    assert seen_values == recorded["surface_temperature"][: len(seen_values)]
    assert len(recorded["surface_temperature"]) == len(seen_values) + 1


# --- REQ-SBX-07: setpoints reach the plant through the step interface -------


@pytest.mark.req("REQ-SBX-07")
def test_controller_setpoints_reach_the_plant():
    heated = SampleController({"heating_power": 1000.0})
    result = _runner(controller=heated).run()
    # 1000 W into an 800 J/K mass warms it well above ambient in 1 s.
    assert result.states[-1]["core_temperature"] > 293.15 + 1.0


@pytest.mark.req("REQ-SBX-07")
def test_run_with_controller_is_seed_deterministic():
    def run_once() -> str:
        seen = SampleController({"heating_power": 500.0})
        result = _runner(controller=seen).run()
        assert len(seen.seen) == 10  # once per step, not at t0
        return result.to_json()

    assert run_once() == run_once()


@pytest.mark.req("REQ-SBX-07")
def test_run_without_controller_is_unchanged():
    plain = _runner().run().to_json()
    explicit = _runner(controller=None).run().to_json()
    assert plain == explicit


@pytest.mark.req("REQ-SBX-07")
def test_controller_cannot_mutate_the_run():
    plain = _runner().run().to_json()
    result = _runner(controller=MutatingController()).run()
    assert result.to_json() == plain


# --- REQ-SBX-07: malformed setpoints are rejected ---------------------------


@pytest.mark.req("REQ-SBX-07")
def test_setpoint_colliding_with_the_profile_input_is_rejected():
    def profile(t: float) -> Mapping[str, float]:
        return {"heating_power": 0.0}

    controller = SampleController({"heating_power": 1000.0})
    with pytest.raises(ControllerError, match="heating_power"):
        _runner(controller=controller, inputs=profile).run()


@pytest.mark.req("REQ-SBX-07")
@pytest.mark.parametrize(
    "bad",
    [
        ["not", "a", "mapping"],  # not a mapping at all
        {1: 1.0},  # non-string name
        {"heating_power": "1000"},  # value is a string
        {"heating_power": None},  # value is None
        {"heating_power": True},  # value is a bool, not a number
        {"heating_power": float("nan")},  # not finite
        {"heating_power": float("inf")},  # not finite
    ],
)
def test_malformed_setpoints_are_rejected(bad):
    controller = SampleController()
    original_step = controller.step

    def returns_bad(t_s, measurements):
        original_step(t_s, measurements)
        return bad

    controller.step = returns_bad  # type: ignore[method-assign]
    with pytest.raises(ControllerError):
        _runner(controller=controller).run()


@pytest.mark.req("REQ-SBX-07")
def test_controller_returning_non_mapping_names_the_controller_step():
    class BadShape:
        def step(self, t_s, measurements):
            return 42

    with pytest.raises(ControllerError, match="mapping"):
        _runner(controller=BadShape()).run()
