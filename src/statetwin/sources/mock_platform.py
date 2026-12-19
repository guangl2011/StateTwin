"""In-memory mock of the park platform (REQ-SRC-02).

Stands in for the real platform's database so the connector, the service and
later behaviour tests (I06-5) run without a platform, an address or a
credential. It is deliberately hostile to misuse:

- the only mutation it offers is `store_virtual_point`, and that refuses any
  point whose variable lacks the `virtual_` prefix — so a raw reading, a
  truth value from the sandbox or a control value cannot enter;
- `ingest` exists to prove the negative in tests: it always raises, whatever
  the caller tries to feed it.
"""

from datetime import UTC, datetime

from statetwin.contracts import Measurement
from statetwin.sources.park import VIRTUAL_PREFIX, WriteNotAllowedError

_END_OF_TIME = datetime.max.replace(tzinfo=UTC)


class MockParkPlatform:
    """Reads come from a fixed list; writes only through virtual points."""

    def __init__(self, measurements: list[Measurement] | None = None) -> None:
        self._measurements = list(measurements or [])
        self._now = _END_OF_TIME

    def history(
        self,
        asset_id: str,
        start: datetime | None = None,
        stop: datetime | None = None,
    ) -> list[Measurement]:
        """Measured points for the asset in [start, stop), in time order."""
        points = [
            m
            for m in self._measurements
            if m.asset_id == asset_id
            and (start is None or m.measured_at >= start)
            and (stop is None or m.measured_at < stop)
        ]
        return sorted(points, key=lambda m: m.measured_at)

    def latest(self, asset_id: str) -> list[Measurement]:
        """The most recent point per variable at the mock's current clock."""
        visible = [
            m for m in self._measurements if m.asset_id == asset_id and m.measured_at <= self._now
        ]
        by_variable: dict[str, Measurement] = {}
        for m in sorted(visible, key=lambda m: m.measured_at):
            by_variable[m.variable] = m
        return list(by_variable.values())

    def advance(self, now: datetime) -> None:
        """Move the mock's clock, so `latest` sees history up to `now` only."""
        self._now = now

    def store_virtual_point(self, point: Measurement) -> Measurement:
        """The one accepted write: a measurement point named `virtual_*`."""
        if not point.variable.startswith(VIRTUAL_PREFIX):
            raise WriteNotAllowedError(
                f"only virtual points ({VIRTUAL_PREFIX}*) may be stored; got {point.variable!r}"
            )
        self._measurements.append(point)
        return point

    def ingest(self, *points: Measurement) -> None:
        """Always refused: the mock accepts no raw measurement writes."""
        raise WriteNotAllowedError(
            "the mock platform rejects every write except virtual measurement points"
        )
