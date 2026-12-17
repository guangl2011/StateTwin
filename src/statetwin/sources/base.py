"""The MeasurementSource interface shared by every data connector (REQ-SRC-01, REQ-ARC-03)."""

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from statetwin.contracts import MeasurementFrame


@runtime_checkable
class MeasurementSource(Protocol):
    """A read-only feed of measurements.

    Every connector (sandbox, recorded files, live systems) exposes the same
    interface, so the engine never knows which source it reads from. Sources
    only observe equipment: nothing here sends a command or setpoint.
    """

    def frames(self) -> Iterator[MeasurementFrame]:
        """Yield MeasurementFrames in non-decreasing measurement time."""
        ...
