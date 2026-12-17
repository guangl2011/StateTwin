"""The recorder: truth and measurements to separate files (REQ-SBX-02).

One recording run, two files that must never become one:

- ``truth.jsonl`` — the plant's full internal state, sampled at t0 and
  after every step. Only ``evaluation`` ever reads it (SANDBOX.md
  section 1).
- ``measurements.jsonl`` — the plant's observable outputs, written as
  ``Measurement`` contract records (one JSON object per line) that the
  I01-5 ``RecordedFileSource`` reads. A variable gets into the file only
  if its unit was declared to the recorder, so an undeclared truth
  quantity cannot slip through as a "measurement".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType

from statetwin.contracts import Quality

TRUTH_FILENAME = "truth.jsonl"
MEASUREMENTS_FILENAME = "measurements.jsonl"


class RunRecorder:
    """Writes one run's truth and measurements to two separate files.

    Use as a context manager (or call `open`/`close`), and hand `record`
    to the runner as its `sink`. Files are created on `open` and an
    existing recording is never touched: a second run on the same paths
    fails instead of mixing two runs' data.
    """

    def __init__(
        self,
        directory: Path,
        *,
        asset_id: str,
        units: dict[str, str],
        started_at: datetime,
        received_at: datetime | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.truth_path = self.directory / TRUTH_FILENAME
        self.measurements_path = self.directory / MEASUREMENTS_FILENAME
        self._asset_id = asset_id
        self._units = dict(units)
        self._started_at = started_at
        self._received_at = received_at or started_at
        self._truth_file = None
        self._measurements_file = None

    # -- life cycle ---------------------------------------------------------

    def open(self) -> RunRecorder:
        """Create the directory and both files; refuse to touch existing ones."""
        if self._truth_file is not None:
            raise RuntimeError("recorder is already recording")
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            self._truth_file = self.truth_path.open("x", encoding="utf-8")
            self._measurements_file = self.measurements_path.open("x", encoding="utf-8")
        except OSError:
            self._release()
            raise
        return self

    def close(self) -> None:
        self._release()

    def _release(self) -> None:
        for handle in (self._truth_file, self._measurements_file):
            if handle is not None:
                handle.close()
        self._truth_file = None
        self._measurements_file = None

    def __enter__(self) -> RunRecorder:
        return self.open()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # -- recording ------------------------------------------------------------

    def record(self, t_s: float, state: dict[str, float], outputs: dict[str, float]) -> None:
        """Write one sample: the truth row and the measurement rows."""
        if self._truth_file is None or self._measurements_file is None:
            raise RuntimeError("recorder is not open; use it as a context manager")
        self._truth_file.write(
            json.dumps({"t_s": t_s, "state": dict(state)}, sort_keys=True) + "\n"
        )
        # timedelta, not epoch arithmetic: exact at every step, and the
        # double->epoch->double round trip cannot perturb the stamp.
        measured_at = self._started_at + timedelta(seconds=t_s)
        for variable in sorted(outputs):
            unit = self._units.get(variable)
            if unit is None:
                raise ValueError(
                    f"output {variable!r} has no declared unit; "
                    "declare it in RunRecorder's units mapping"
                )
            payload = {
                "asset_id": self._asset_id,
                "variable": variable,
                "value": outputs[variable],
                "unit": unit,
                "measured_at": _iso(measured_at),
                "received_at": _iso(self._received_at),
                "quality": Quality.GOOD.value,
            }
            self._measurements_file.write(json.dumps(payload, sort_keys=True) + "\n")


def _iso(stamp: datetime) -> str:
    """Canonical UTC ISO-8601 with a Z suffix, as contracts emit."""
    return stamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
