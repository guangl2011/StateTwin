"""Park platform API and connector (REQ-SRC-02).

The connector exchanges data with the park platform only through the
`ParkPlatformApi` interface — a thin, mockable stand-in for the real
platform's REST API (the live transport arrives with I06-7, after decision
D-03). It is read-only towards equipment: the one write it exposes stores a
*virtual* measurement point — a StateTwin estimate published back to the
platform's database under a `virtual_` variable name — never a raw reading,
and never anything towards the equipment itself.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Protocol, runtime_checkable

from statetwin.contracts import Measurement, MeasurementFrame, Quality, SiUnit

# Virtual points published to the platform are namespaced so that the
# platform's own (measured) variables can never be overwritten.
VIRTUAL_PREFIX = "virtual_"


class WriteNotAllowedError(PermissionError):
    """The platform refused a write that is not a virtual measurement point."""


@runtime_checkable
class ParkPlatformApi(Protocol):
    """The surface of the park platform the connector is allowed to touch.

    Deliberately narrower than the platform itself: history and live
    readings in, virtual points out. Any transport (the I06-7 live client,
    the I06-4 mock) implements this, so the connector cannot grow a path
    that bypasses the interface.
    """

    def history(
        self,
        asset_id: str,
        start: datetime | None = None,
        stop: datetime | None = None,
    ) -> list[Measurement]:
        """Measured points for the asset in [start, stop), in time order."""
        ...

    def latest(self, asset_id: str) -> list[Measurement]:
        """The most recent point per variable, or [] when there is none."""
        ...

    def store_virtual_point(self, point: Measurement) -> Measurement:
        """Store a virtual measurement point; reject everything else."""
        ...


class ParkPlatformConnector:
    """Reads the platform as a MeasurementSource; publishes virtual points.

    Same `MeasurementSource` contract as the sandbox and recorded-file
    sources (REQ-SRC-01), so the engine cannot tell what it is reading.
    """

    def __init__(self, api: ParkPlatformApi, asset_id: str) -> None:
        self.api = api
        self.asset_id = asset_id

    def frames(
        self,
        start: datetime | None = None,
        stop: datetime | None = None,
    ) -> Iterator[MeasurementFrame]:
        """Group the platform's history into frames per measurement time.

        History that arrives out of time order is refused, not reordered:
        reordering would hide a broken platform export (as in the recorded
        source, AGENTS.md forbids inventing data).
        """
        pending: list[Measurement] = []
        previous: datetime | None = None
        for point in self.api.history(self.asset_id, start=start, stop=stop):
            if previous is not None and point.measured_at < previous:
                raise ValueError(
                    f"park platform history for {self.asset_id} is out of time order; "
                    f"{point.measured_at} precedes {previous}"
                )
            if previous is not None and point.measured_at > previous:
                yield MeasurementFrame(asset_id=self.asset_id, measurements=pending)
                pending = []
            previous = point.measured_at
            pending.append(point)
        if pending:
            yield MeasurementFrame(asset_id=self.asset_id, measurements=pending)

    def latest(self) -> MeasurementFrame | None:
        """Live readings: the newest point per variable, or None."""
        points = self.api.latest(self.asset_id)
        return MeasurementFrame(asset_id=self.asset_id, measurements=points) if points else None

    def publish_virtual_point(
        self,
        variable: str,
        value: float,
        unit: SiUnit,
        measured_at: datetime,
    ) -> Measurement:
        """Store an estimate on the platform as a `virtual_*` point.

        This is the connector's only write, and it targets the platform's
        database — never the equipment (REQ-SRC-02, REQ-ARC-04).
        """
        if not variable.startswith(VIRTUAL_PREFIX):
            raise ValueError(
                f"only virtual points ({VIRTUAL_PREFIX}*) may be stored; got {variable!r}"
            )
        point = Measurement(
            asset_id=self.asset_id,
            variable=variable,
            value=value,
            unit=unit,
            measured_at=measured_at,
            received_at=datetime.now(UTC),
            quality=Quality.GOOD,
        )
        return self.api.store_virtual_point(point)
