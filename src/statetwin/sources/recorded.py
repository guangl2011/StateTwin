"""Recorded-file source: a JSON Lines recording of measurements (REQ-SRC-01)."""

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from statetwin.contracts import Measurement, MeasurementFrame


class RecordedFileSource:
    """Reads a recording of one measurement per JSON Lines record.

    Records that share a `measured_at` timestamp are grouped into one frame.
    The file must already be in time order: a file that is not is rejected
    instead of reordered, because reordering would hide a broken recording
    pipeline (and AGENTS.md forbids inventing data).
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def frames(self) -> Iterator[MeasurementFrame]:
        pending: list[Measurement] = []
        previous: datetime | None = None
        record = 0
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record += 1
                measurement = self._parse(line, record)
                if previous is not None and measurement.measured_at < previous:
                    raise ValueError(
                        f"{self.path}: record {record} is out of time order; "
                        f"measured_at {measurement.measured_at} precedes {previous}"
                    )
                if previous is not None and measurement.measured_at > previous:
                    yield MeasurementFrame(asset_id=pending[0].asset_id, measurements=pending)
                    pending = []
                previous = measurement.measured_at
                pending.append(measurement)
        if pending:
            yield MeasurementFrame(asset_id=pending[0].asset_id, measurements=pending)

    def _parse(self, line: str, record: int) -> Measurement:
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{self.path}: record {record} is not valid JSON: {exc}") from exc
        try:
            return Measurement.model_validate(payload)
        except ValidationError as exc:
            raise ValueError(
                f"{self.path}: record {record} is not a valid measurement: {exc}"
            ) from exc
