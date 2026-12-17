"""Shared Pydantic v2 data types (product design spec section 4).

SI units only; timestamps are timezone-aware UTC. Every output object carries
a model version, an evidence level and the data window it was computed from.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, model_validator

from statetwin.contracts.units import SiUnit


def _to_utc(value: datetime) -> datetime:
    """Reject naive timestamps and normalise aware ones to UTC (REQ-CON-04)."""
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


# Timestamps are timezone-aware and normalised to UTC.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class _Contract(BaseModel):
    """Base model: extra fields are a contract typo, not silently accepted data."""

    model_config = ConfigDict(extra="forbid")


class Validity(StrEnum):
    IN_DOMAIN = "in_domain"
    EXTRAPOLATED = "extrapolated"
    ABSTAIN = "abstain"


class EvidenceLevel(StrEnum):
    E1 = "E1"  # sandbox
    E2 = "E2"  # public experiments
    E3 = "E3"  # operating data from a real site
    E4 = "E4"  # laboratory bench
    E5 = "E5"  # product field use


class Quality(StrEnum):
    GOOD = "good"
    SUSPECT = "suspect"
    MISSING = "missing"


class Interval(_Contract):
    """A closed numeric interval; lower must not exceed upper."""

    lower: float
    upper: float

    @model_validator(mode="after")
    def _ordered(self) -> Interval:
        if self.lower > self.upper:
            raise ValueError(f"interval lower ({self.lower}) must not exceed upper ({self.upper})")
        return self

    def contains(self, value: float) -> bool:
        return self.lower <= value <= self.upper


class DataWindow(_Contract):
    """The time span of data an output was computed from."""

    start: UtcDatetime
    end: UtcDatetime

    @model_validator(mode="after")
    def _ordered(self) -> DataWindow:
        if self.start > self.end:
            raise ValueError("data window start must not be after end")
        return self


class Asset(_Contract):
    asset_id: str
    device_type: str
    nameplate: Mapping[str, Any]
    twinpack: str  # name@version
    bindings: Mapping[str, str]  # measurement name -> source tag


class Measurement(_Contract):
    asset_id: str
    variable: str
    value: float
    unit: SiUnit
    measured_at: UtcDatetime
    received_at: UtcDatetime
    quality: Quality


class MeasurementFrame(_Contract):
    """Measurements for one asset at one processing step."""

    asset_id: str
    measurements: Sequence[Measurement]


class Estimate(_Contract):
    asset_id: str
    variable: str
    value: float | None = None
    unit: SiUnit
    interval_90: Interval | None = None
    validity: Validity
    reason: str = ""
    timestamp: UtcDatetime
    expires_at: UtcDatetime
    model_version: str
    evidence_level: EvidenceLevel
    data_window: DataWindow

    @model_validator(mode="after")
    def _consistent(self) -> Estimate:
        if self.validity is Validity.ABSTAIN:
            if self.value is not None or self.interval_90 is not None:
                raise ValueError("an abstaining estimate has no value or range")
            if not self.reason:
                raise ValueError("an abstaining estimate always has a reason")
        else:
            if self.value is None or self.interval_90 is None:
                raise ValueError("a non-abstaining estimate has a value and a range")
            if not self.interval_90.contains(self.value):
                raise ValueError(
                    f"value {self.value} is outside interval_90 "
                    f"[{self.interval_90.lower}, {self.interval_90.upper}]"
                )
        if self.expires_at <= self.timestamp:
            raise ValueError("expires_at must be later than timestamp")
        return self


class Forecast(_Contract):
    asset_id: str
    variable: str
    unit: SiUnit
    times: Sequence[UtcDatetime]
    values: Sequence[float]
    lower_90: Sequence[float]
    upper_90: Sequence[float]
    assumed_load: str
    validity: Validity
    model_version: str
    evidence_level: EvidenceLevel
    data_window: DataWindow

    @model_validator(mode="after")
    def _series_lengths(self) -> Forecast:
        lengths = {len(self.times), len(self.values), len(self.lower_90), len(self.upper_90)}
        if len(lengths) > 1:
            raise ValueError("times, values, lower_90 and upper_90 must have the same length")
        return self


class Margin(_Contract):
    asset_id: str
    limit_name: str
    limit_value: float
    limit_source: str
    headroom: float
    time_to_limit_p10: float | None = None  # seconds; None = not reached
    time_to_limit_p50: float | None = None
    status: str
    assumed_load: str
    model_version: str
    evidence_level: EvidenceLevel
    data_window: DataWindow


class EventKind(StrEnum):
    LIMIT_WARNING = "limit_warning"
    SENSOR_FAULT = "sensor_fault"
    DRIFT = "drift"
    ABSTAIN = "abstain"


class Event(_Contract):
    asset_id: str
    kind: EventKind
    severity: str
    started_at: UtcDatetime
    evidence: Mapping[str, Any]


class Limit(_Contract):
    """One equipment limit, with its source and the unfavourable direction."""

    name: str
    value: float
    unit: SiUnit
    source: str
    direction: str  # "upper" or "lower"


class OperatingDomain(_Contract):
    """The tested operating range of a pack, per input variable."""

    input_ranges: Mapping[str, Interval]


class PackInfo(_Contract):
    """Identity and evidence level of a TwinPack (pack.yaml)."""

    name: str
    version: str
    device_type: str
    evidence_level: EvidenceLevel


class StateDistribution(_Contract):
    """A state estimate as mean and standard deviation per named state."""

    names: Sequence[str]
    mean: Sequence[float]
    std: Sequence[float]

    @model_validator(mode="after")
    def _consistent(self) -> StateDistribution:
        if not (len(self.names) == len(self.mean) == len(self.std)):
            raise ValueError("names, mean and std must have the same length")
        if any(s < 0 for s in self.std):
            raise ValueError("std must be non-negative")
        return self
