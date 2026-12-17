"""Tests for the I01-5 measurement sources (REQ-SRC-01, REQ-ARC-03)."""

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from statetwin.contracts import MeasurementFrame
from statetwin.sources import MeasurementSource, RecordedFileSource

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)


def measurement_line(**overrides):
    """One JSONL record of a valid measurement; override any field."""
    fields = {
        "asset_id": "bess-01",
        "variable": "surface_temperature",
        "value": 298.0,
        "unit": "K",
        "measured_at": T0,
        "received_at": T0 + timedelta(seconds=1),
        "quality": "good",
    }
    fields.update(overrides)
    return json.dumps(fields, default=str)


def write_recorded_file(tmp_path, lines):
    path = tmp_path / "recorded.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def frames_of(path):
    return list(RecordedFileSource(path).frames())


@pytest.mark.req("REQ-SRC-01", "REQ-ARC-03")
def test_recorded_file_yields_valid_frames_in_time_order(tmp_path):
    path = write_recorded_file(
        tmp_path,
        [
            measurement_line(measured_at=T0),
            measurement_line(
                measured_at=T0 + timedelta(seconds=1), variable="voltage", value=3.6, unit="V"
            ),
            measurement_line(measured_at=T0 + timedelta(seconds=2), quality="suspect"),
        ],
    )
    frames = frames_of(path)

    assert len(frames) == 3
    assert all(isinstance(frame, MeasurementFrame) for frame in frames)
    times = [frame.measurements[0].measured_at for frame in frames]
    assert times == sorted(times)
    assert frames[1].measurements[0].variable == "voltage"
    assert frames[2].measurements[0].quality == "suspect"


@pytest.mark.req("REQ-SRC-01")
def test_measurements_sharing_a_timestamp_form_one_frame(tmp_path):
    path = write_recorded_file(
        tmp_path,
        [
            measurement_line(variable="surface_temperature"),
            measurement_line(variable="voltage", value=3.6, unit="V"),
            measurement_line(measured_at=T0 + timedelta(seconds=1)),
        ],
    )
    frames = frames_of(path)

    assert len(frames) == 2
    assert len(frames[0].measurements) == 2
    assert {m.variable for m in frames[0].measurements} == {"surface_temperature", "voltage"}
    assert all(m.asset_id == "bess-01" for m in frames[0].measurements)


@pytest.mark.req("REQ-ARC-03")
def test_recorded_file_source_satisfies_the_measurement_source_protocol(tmp_path):
    path = write_recorded_file(tmp_path, [measurement_line()])

    assert isinstance(RecordedFileSource(path), MeasurementSource)


@pytest.mark.req("REQ-SRC-01")
def test_empty_file_yields_no_frames(tmp_path):
    path = write_recorded_file(tmp_path, [])

    assert frames_of(path) == []


@pytest.mark.req("REQ-SRC-01")
def test_blank_lines_are_skipped(tmp_path):
    path = write_recorded_file(
        tmp_path,
        [measurement_line(), "", measurement_line(measured_at=T0 + timedelta(seconds=1))],
    )

    assert len(frames_of(path)) == 2


@pytest.mark.req("REQ-SRC-01")
def test_out_of_order_records_are_rejected(tmp_path):
    path = write_recorded_file(
        tmp_path,
        [
            measurement_line(measured_at=T0 + timedelta(seconds=1)),
            measurement_line(measured_at=T0),
        ],
    )

    with pytest.raises(ValueError, match="time order"):
        frames_of(path)


@pytest.mark.req("REQ-SRC-01")
def test_malformed_timestamp_is_rejected_with_the_record_number(tmp_path):
    path = write_recorded_file(tmp_path, [measurement_line(measured_at="not-a-timestamp")])

    with pytest.raises(ValueError, match="record 1"):
        frames_of(path)


@pytest.mark.req("REQ-SRC-01")
def test_naive_timestamp_is_rejected(tmp_path):
    path = write_recorded_file(
        tmp_path, [measurement_line(measured_at=datetime(2026, 12, 17, 12, 0, 0))]
    )

    with pytest.raises((ValidationError, ValueError)):
        frames_of(path)


@pytest.mark.req("REQ-SRC-01")
def test_non_utc_offsets_are_normalised_to_utc(tmp_path):
    path = write_recorded_file(
        tmp_path, [measurement_line(measured_at=T0.astimezone(timezone(timedelta(hours=2))))]
    )

    measured_at = frames_of(path)[0].measurements[0].measured_at
    assert measured_at.utcoffset() == timedelta(0)
    assert measured_at == T0


@pytest.mark.req("REQ-SRC-01")
def test_malformed_json_is_rejected_with_the_record_number(tmp_path):
    path = tmp_path / "recorded.jsonl"
    path.write_text('{"asset_id": "bess-01"\n', encoding="utf-8")

    with pytest.raises(ValueError, match="record 1"):
        frames_of(path)


@pytest.mark.req("REQ-SRC-01")
def test_line_number_names_the_offending_record(tmp_path):
    path = write_recorded_file(
        tmp_path,
        [
            measurement_line(),
            measurement_line(measured_at=T0 + timedelta(seconds=1)),
            measurement_line(value="not-a-number"),
        ],
    )

    with pytest.raises(ValueError, match="record 3"):
        frames_of(path)


def test_source_reports_the_file_it_read(tmp_path):
    path = write_recorded_file(tmp_path, [measurement_line()])

    assert RecordedFileSource(path).path == path
