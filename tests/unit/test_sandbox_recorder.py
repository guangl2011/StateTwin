"""The recorder: truth and measurements to separate files (REQ-SBX-02)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.recorder import RunRecorder
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sources import RecordedFileSource

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
UNITS = {"surface_temperature": "K"}
MEASUREMENT_FIELDS = {
    "asset_id",
    "variable",
    "value",
    "unit",
    "measured_at",
    "received_at",
    "quality",
}


def _config(**overrides) -> RunConfig:
    fields = {"step_s": 1.0, "duration_s": 5.0, "seed": 3}
    fields.update(overrides)
    return RunConfig(**fields)


def _record_run(tmp_path, plant=None, config=None, units=UNITS, **recorder_overrides):
    """Run the heated mass with a recorder attached; return result and recorder."""
    recorder = RunRecorder(
        tmp_path,
        asset_id="heated-mass-01",
        units=units,
        started_at=T0,
        **recorder_overrides,
    )
    with recorder:
        runner = FixedStepRunner(
            plant or HeatedMassPlant(),
            config or _config(),
            sink=recorder.record,
        )
        result = runner.run()
    return result, recorder


def _jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


# --- REQ-SBX-02: two files, never one ---------------------------------------


@pytest.mark.req("REQ-SBX-02")
def test_recorder_writes_truth_and_measurements_to_two_files(tmp_path):
    _, recorder = _record_run(tmp_path)

    assert recorder.truth_path != recorder.measurements_path
    assert recorder.truth_path.exists()
    assert recorder.measurements_path.exists()


@pytest.mark.req("REQ-SBX-02")
def test_truth_file_holds_states_and_measurement_file_holds_outputs(tmp_path):
    _record_run(tmp_path)

    truth_vars = {key for row in _jsonl(tmp_path / "truth.jsonl") for key in row["state"]}
    measured_vars = {row["variable"] for row in _jsonl(tmp_path / "measurements.jsonl")}
    assert truth_vars == {"core_temperature"}
    assert measured_vars == {"surface_temperature"}


# --- REQ-SBX-02: the data source cannot reach truth --------------------------


@pytest.mark.req("REQ-SBX-02")
def test_recorded_run_opened_as_data_source_exposes_no_truth(tmp_path):
    # The I01-5 acceptance: a test tries to reach truth through the data
    # source and fails. The source is pointed at the run the way a product
    # is: through the measurement file only.
    _record_run(tmp_path)

    frames = list(RecordedFileSource(tmp_path / "measurements.jsonl").frames())

    truth_keys = {"core_temperature"}
    for frame in frames:
        assert frame.asset_id == "heated-mass-01"
        for measurement in frame.measurements:
            assert measurement.variable not in truth_keys
    all_variables = {m.variable for frame in frames for m in frame.measurements}
    assert all_variables == {"surface_temperature"}


@pytest.mark.req("REQ-SBX-02")
def test_measurement_file_contains_no_truth_columns(tmp_path):
    _record_run(tmp_path)

    raw = (tmp_path / "measurements.jsonl").read_text()
    assert "core_temperature" not in raw
    for row in _jsonl(tmp_path / "measurements.jsonl"):
        # Extra keys would be a smuggled truth column: the Measurement
        # contract forbids them, so the file must carry exactly its fields.
        assert set(row) == MEASUREMENT_FIELDS


# --- REQ-SBX-01: the recorder changes nothing --------------------------------


@pytest.mark.req("REQ-SBX-01", "REQ-SBX-02")
def test_runner_output_identical_with_and_without_recorder(tmp_path):
    bare = FixedStepRunner(HeatedMassPlant(), _config()).run()

    recorded, _ = _record_run(tmp_path)

    assert recorded.to_json() == bare.to_json()


@pytest.mark.req("REQ-SBX-02")
def test_recorder_sees_every_sample_including_the_initial_one(tmp_path):
    _record_run(tmp_path)

    truth_rows = _jsonl(tmp_path / "truth.jsonl")
    measurement_rows = _jsonl(tmp_path / "measurements.jsonl")
    assert len(truth_rows) == 6  # t0 plus 5 steps
    assert len(measurement_rows) == 6
    assert truth_rows[0]["t_s"] == 0.0
    assert truth_rows[-1]["t_s"] == 5.0


# --- Timestamps and units -----------------------------------------------------


@pytest.mark.req("REQ-SBX-02")
def test_measurement_timestamps_come_from_the_run_clock(tmp_path):
    _record_run(tmp_path)

    rows = _jsonl(tmp_path / "measurements.jsonl")
    assert rows[0]["measured_at"] == T0.isoformat().replace("+00:00", "Z")
    assert rows[-1]["measured_at"] == (T0 + timedelta(seconds=5.0)).isoformat().replace(
        "+00:00", "Z"
    )


def test_recorder_rejects_a_variable_without_a_declared_unit(tmp_path):
    # A default unit would let an undeclared (possibly truth) variable slip
    # into the measurement file; every variable must be declared.
    recorder = RunRecorder(tmp_path, asset_id="a", units=UNITS, started_at=T0)
    with recorder:
        with pytest.raises(ValueError, match="unit"):
            recorder.record(0.0, {"core_temperature": 300.0}, {"voltage": 3.6})


# --- Invalid input is rejected -----------------------------------------------


def test_recorder_rejects_an_unwritable_directory(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file, not a directory")
    recorder = RunRecorder(blocker / "run", asset_id="a", units=UNITS, started_at=T0)
    with pytest.raises(OSError):
        recorder.open()


def test_recorder_cannot_reopen_mid_run(tmp_path):
    recorder = RunRecorder(tmp_path, asset_id="a", units=UNITS, started_at=T0)
    with recorder:
        with pytest.raises(RuntimeError, match="already recording"):
            recorder.open()


def test_recorder_refuses_existing_files(tmp_path):
    # Never append to or clobber a previous run's recording: a second
    # recorder on the same paths fails instead of mixing runs.
    _record_run(tmp_path)
    with pytest.raises(FileExistsError):
        RunRecorder(tmp_path, asset_id="a", units=UNITS, started_at=T0).open()


def test_recorder_rejects_recording_before_open(tmp_path):
    recorder = RunRecorder(tmp_path, asset_id="a", units=UNITS, started_at=T0)
    with pytest.raises(RuntimeError, match="not open"):
        recorder.record(0.0, {}, {})


# --- Empty runs ---------------------------------------------------------------


@pytest.mark.req("REQ-SBX-02")
def test_zero_duration_run_records_the_initial_sample_only(tmp_path):
    _record_run(tmp_path, config=_config(duration_s=0.0))

    truth_rows = _jsonl(tmp_path / "truth.jsonl")
    assert len(truth_rows) == 1
    frames = list(RecordedFileSource(tmp_path / "measurements.jsonl").frames())
    assert len(frames) == 1
    assert frames[0].measurements[0].value == 293.15


def test_recorder_with_no_samples_writes_an_empty_valid_measurement_file(tmp_path):
    recorder = RunRecorder(tmp_path, asset_id="a", units=UNITS, started_at=T0)
    with recorder:
        pass

    assert list(RecordedFileSource(tmp_path / "measurements.jsonl").frames()) == []
