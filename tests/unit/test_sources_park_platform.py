"""Tests for the I06-4 park platform connector and mock platform (REQ-SRC-02)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from statetwin.contracts import Measurement, MeasurementFrame, Quality
from statetwin.sources import (
    MockParkPlatform,
    ParkPlatformApi,
    ParkPlatformConnector,
    WriteNotAllowedError,
)

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
VIRTUAL_PREFIX = "virtual_"


def measurement(
    asset_id: str = "bess-01",
    variable: str = "surface_temperature",
    value: float = 298.0,
    unit: str = "K",
    measured_at: datetime = T0,
) -> Measurement:
    return Measurement(
        asset_id=asset_id,
        variable=variable,
        value=value,
        unit=unit,
        measured_at=measured_at,
        received_at=measured_at + timedelta(seconds=1),
        quality=Quality.GOOD,
    )


def seeded_platform() -> MockParkPlatform:
    """One asset, three variables, three timestamps."""
    return MockParkPlatform(
        [
            measurement(variable="surface_temperature", value=298.0, measured_at=T0),
            measurement(variable="voltage", value=3.6, unit="V", measured_at=T0),
            measurement(
                variable="surface_temperature", value=299.0, measured_at=T0 + timedelta(seconds=1)
            ),
            measurement(
                variable="current", value=-12.5, unit="A", measured_at=T0 + timedelta(seconds=1)
            ),
            measurement(
                variable="surface_temperature", value=300.0, measured_at=T0 + timedelta(seconds=2)
            ),
        ]
    )


def connector_of(platform: MockParkPlatform) -> ParkPlatformConnector:
    return ParkPlatformConnector(api=platform, asset_id="bess-01")


# --- REQ-SRC-01 parity: history through the API yields MeasurementFrames -------


@pytest.mark.req("REQ-SRC-02", "REQ-SRC-01")
def test_history_yields_frames_grouped_by_timestamp():
    frames = list(connector_of(seeded_platform()).frames())

    assert all(isinstance(frame, MeasurementFrame) for frame in frames)
    assert [len(frame.measurements) for frame in frames] == [2, 2, 1]
    times = [frame.measurements[0].measured_at for frame in frames]
    assert times == sorted(times)
    assert {m.variable for m in frames[0].measurements} == {"surface_temperature", "voltage"}


@pytest.mark.req("REQ-SRC-02")
def test_history_respects_the_requested_window():
    platform = seeded_platform()
    start = T0 + timedelta(seconds=1)
    stop = T0 + timedelta(seconds=2)  # half-open: excludes the point at `stop`

    frames = list(connector_of(platform).frames(start=start, stop=stop))

    times = [m.measured_at for frame in frames for m in frame.measurements]
    assert times and all(start <= t < stop for t in times)


@pytest.mark.req("REQ-SRC-02", "REQ-SRC-01")
def test_frames_reject_out_of_order_history_instead_of_reordering():
    """A source that returns history out of order is a broken platform: refuse it."""

    class OutOfOrderApi:
        def history(self, asset_id, start=None, stop=None):
            return [
                measurement(measured_at=T0 + timedelta(seconds=1)),
                measurement(measured_at=T0),
            ]

        def latest(self, asset_id):
            return []

        def store_virtual_point(self, point):
            raise WriteNotAllowedError("no writes in this stub")

    with pytest.raises(ValueError, match="out of time order"):
        list(ParkPlatformConnector(api=OutOfOrderApi(), asset_id="bess-01").frames())


# --- Live readings ------------------------------------------------------------


@pytest.mark.req("REQ-SRC-02")
def test_latest_returns_the_most_recent_reading_per_variable():
    frame = connector_of(seeded_platform()).latest()

    assert frame is not None
    readings = {m.variable: m.value for m in frame.measurements}
    assert readings == {"surface_temperature": 300.0, "voltage": 3.6, "current": -12.5}


@pytest.mark.req("REQ-SRC-02")
def test_latest_moves_forward_as_the_platform_clock_advances():
    platform = seeded_platform()
    connector = connector_of(platform)

    platform.advance(T0)
    frame = connector.latest()
    assert frame is not None
    assert {m.variable: m.value for m in frame.measurements} == {
        "surface_temperature": 298.0,
        "voltage": 3.6,
    }

    platform.advance(T0 + timedelta(seconds=2))
    frame = connector.latest()
    assert frame is not None
    assert {m.variable: m.value for m in frame.measurements}["current"] == -12.5


@pytest.mark.req("REQ-SRC-02")
def test_latest_is_none_when_the_platform_has_no_readings():
    assert connector_of(MockParkPlatform()).latest() is None


# --- Virtual points: the only write the platform accepts ----------------------


@pytest.mark.req("REQ-SRC-02")
def test_publish_virtual_point_stores_it_on_the_platform():
    platform = seeded_platform()
    connector = connector_of(platform)

    point = connector.publish_virtual_point(
        variable="virtual_core_temperature",
        value=302.5,
        unit="K",
        measured_at=T0 + timedelta(seconds=3),
    )

    assert point.variable == "virtual_core_temperature"
    # The platform serves the virtual point back like any other measurement,
    # through history and live readings alike.
    history = [m for frame in connector.frames() for m in frame.measurements]
    assert point in history
    latest = connector.latest()
    assert latest is not None
    assert {m.variable: m.value for m in latest.measurements}["virtual_core_temperature"] == 302.5


@pytest.mark.req("REQ-SRC-02")
def test_publish_rejects_a_variable_without_the_virtual_prefix():
    platform = seeded_platform()
    connector = connector_of(platform)

    with pytest.raises(ValueError, match="virtual_"):
        connector.publish_virtual_point(
            variable="surface_temperature", value=301.0, unit="K", measured_at=T0
        )
    # Nothing was stored: history is unchanged.
    assert len(list(platform.history("bess-01"))) == 5


@pytest.mark.req("REQ-SRC-02")
def test_mock_rejects_raw_measurement_writes():
    platform = seeded_platform()

    with pytest.raises(WriteNotAllowedError):
        platform.ingest(measurement(variable="surface_temperature", value=301.0))


@pytest.mark.req("REQ-SRC-02")
def test_mock_rejects_a_virtual_store_without_the_virtual_prefix():
    platform = seeded_platform()

    with pytest.raises(WriteNotAllowedError):
        platform.store_virtual_point(measurement(variable="surface_temperature", value=301.0))


@pytest.mark.req("REQ-SRC-02")
def test_virtual_points_with_a_naive_timestamp_are_rejected():
    platform = MockParkPlatform()
    connector = connector_of(platform)

    with pytest.raises(ValidationError, match="timezone"):
        connector.publish_virtual_point(
            variable="virtual_core_temperature",
            value=302.5,
            unit="K",
            measured_at=datetime(2026, 12, 17, 12, 0, 0),  # naive
        )


# --- The connector speaks only through the platform API -----------------------


@pytest.mark.req("REQ-SRC-02")
def test_connector_and_mock_satisfy_the_platform_api_protocol():
    platform: ParkPlatformApi = seeded_platform()
    connector = ParkPlatformConnector(api=platform, asset_id="bess-01")

    assert isinstance(platform, ParkPlatformApi)
    assert connector.asset_id == "bess-01"
