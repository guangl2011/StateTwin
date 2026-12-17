"""Contract tests for the I01-1 data models (product design spec section 4)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from statetwin.contracts import (
    Asset,
    DataWindow,
    Estimate,
    Event,
    EvidenceLevel,
    Forecast,
    Interval,
    Limit,
    Margin,
    Measurement,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    Quality,
    StateDistribution,
    Validity,
)

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)


def estimate_kwargs(**overrides):
    """A valid in-domain estimate; override any field for a specific test."""
    kwargs = {
        "asset_id": "bess-01",
        "variable": "cell_core_temperature_max",
        "value": 298.0,
        "unit": "K",
        "interval_90": Interval(lower=296.0, upper=300.0),
        "validity": Validity.IN_DOMAIN,
        "timestamp": T0,
        "expires_at": T0 + timedelta(seconds=30),
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    kwargs.update(overrides)
    return kwargs


def measurement_kwargs(**overrides):
    kwargs = {
        "asset_id": "bess-01",
        "variable": "surface_temperature",
        "value": 298.0,
        "unit": "K",
        "measured_at": T0,
        "received_at": T0 + timedelta(seconds=1),
        "quality": Quality.GOOD,
    }
    kwargs.update(overrides)
    return kwargs


# --- REQ-CON-01: interval order and expiry -----------------------------------


@pytest.mark.req("REQ-CON-01")
def test_estimate_accepts_value_inside_interval_and_later_expiry():
    est = Estimate(**estimate_kwargs())
    assert est.interval_90.lower <= est.value <= est.interval_90.upper


@pytest.mark.req("REQ-CON-01")
@pytest.mark.parametrize("value", [295.9, 300.1])
def test_estimate_rejects_value_outside_interval(value):
    with pytest.raises(ValidationError, match="interval_90"):
        Estimate(**estimate_kwargs(value=value))


@pytest.mark.req("REQ-CON-01")
def test_estimate_rejects_interval_with_lower_above_upper():
    with pytest.raises(ValidationError, match="lower"):
        Estimate(**estimate_kwargs(interval_90=Interval(lower=300.0, upper=296.0)))


@pytest.mark.req("REQ-CON-01")
def test_estimate_rejects_expiry_not_later_than_timestamp():
    with pytest.raises(ValidationError, match="expires_at"):
        Estimate(**estimate_kwargs(expires_at=T0))
    with pytest.raises(ValidationError, match="expires_at"):
        Estimate(**estimate_kwargs(expires_at=T0 - timedelta(seconds=1)))


# --- REQ-CON-02: abstaining estimates ----------------------------------------


@pytest.mark.req("REQ-CON-02")
def test_abstaining_estimate_has_no_value_or_range_but_a_reason():
    est = Estimate(
        **estimate_kwargs(
            validity=Validity.ABSTAIN,
            value=None,
            interval_90=None,
            reason="inputs missing too long",
        )
    )
    assert est.validity is Validity.ABSTAIN
    assert est.value is None
    assert est.interval_90 is None
    assert est.reason


@pytest.mark.req("REQ-CON-02")
def test_abstaining_estimate_rejects_value():
    with pytest.raises(ValidationError, match="abstain"):
        Estimate(**estimate_kwargs(validity=Validity.ABSTAIN, reason="diverged"))


@pytest.mark.req("REQ-CON-02")
def test_abstaining_estimate_rejects_range():
    with pytest.raises(ValidationError, match="abstain"):
        Estimate(**estimate_kwargs(validity=Validity.ABSTAIN, value=None, reason="diverged"))


@pytest.mark.req("REQ-CON-02")
def test_abstaining_estimate_requires_reason():
    with pytest.raises(ValidationError, match="reason"):
        Estimate(**estimate_kwargs(validity=Validity.ABSTAIN, value=None, interval_90=None))
    with pytest.raises(ValidationError, match="reason"):
        Estimate(
            **estimate_kwargs(validity=Validity.ABSTAIN, value=None, interval_90=None, reason="")
        )


@pytest.mark.req("REQ-CON-02")
def test_non_abstaining_estimate_requires_value_and_range():
    with pytest.raises(ValidationError, match="value"):
        Estimate(**estimate_kwargs(value=None, interval_90=None))
    with pytest.raises(ValidationError, match="value"):
        Estimate(**estimate_kwargs(value=None))


# --- REQ-CON-03: SI units only (base checks; I01-2 owns the full registry) ----


@pytest.mark.req("REQ-CON-03")
@pytest.mark.parametrize("unit", ["kWh", "°C", "%", "kcal"])
def test_estimate_rejects_non_si_units(unit):
    with pytest.raises(ValidationError, match="SI"):
        Estimate(**estimate_kwargs(unit=unit))


@pytest.mark.req("REQ-CON-03")
@pytest.mark.parametrize("unit", ["kWh", "°C", "%"])
def test_measurement_rejects_non_si_units(unit):
    with pytest.raises(ValidationError, match="SI"):
        Measurement(**measurement_kwargs(unit=unit))


@pytest.mark.req("REQ-CON-03")
@pytest.mark.parametrize("unit", ["K", "W", "A", "V", "J", "s", "1"])
def test_base_si_units_are_accepted(unit):
    assert Estimate(**estimate_kwargs(unit=unit)).unit == unit
    assert Measurement(**measurement_kwargs(unit=unit)).unit == unit


# --- REQ-CON-04: timezone-aware UTC timestamps --------------------------------


@pytest.mark.req("REQ-CON-04")
def test_estimate_rejects_naive_timestamps():
    naive = datetime(2026, 12, 17, 12, 0, 0)
    with pytest.raises(ValidationError, match="timezone"):
        Estimate(**estimate_kwargs(timestamp=naive))
    with pytest.raises(ValidationError, match="timezone"):
        Estimate(**estimate_kwargs(expires_at=naive))


@pytest.mark.req("REQ-CON-04")
def test_measurement_rejects_naive_timestamps():
    naive = datetime(2026, 12, 17, 12, 0, 0)
    with pytest.raises(ValidationError, match="timezone"):
        Measurement(**measurement_kwargs(measured_at=naive))
    with pytest.raises(ValidationError, match="timezone"):
        Measurement(**measurement_kwargs(received_at=naive))


@pytest.mark.req("REQ-CON-04")
def test_aware_timestamps_are_normalised_to_utc():
    est = Estimate(**estimate_kwargs(timestamp=T0))
    assert est.timestamp.tzinfo is UTC
    assert est.data_window.end.tzinfo is UTC


# --- REQ-CON-06: outputs carry model version, evidence level and data window ---


@pytest.mark.req("REQ-CON-06")
def test_estimate_requires_traceability_fields():
    for field in ("model_version", "evidence_level", "data_window"):
        kwargs = estimate_kwargs()
        del kwargs[field]
        with pytest.raises(ValidationError, match=field):
            Estimate(**kwargs)


def forecast_kwargs(**overrides):
    kwargs = {
        "asset_id": "bess-01",
        "variable": "soc",
        "unit": "1",
        "times": [T0 + timedelta(seconds=i) for i in range(3)],
        "values": [0.5, 0.49, 0.48],
        "lower_90": [0.48, 0.47, 0.46],
        "upper_90": [0.52, 0.51, 0.50],
        "assumed_load": "constant 100 kW discharge",
        "validity": Validity.IN_DOMAIN,
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    kwargs.update(overrides)
    return kwargs


def margin_kwargs(**overrides):
    kwargs = {
        "asset_id": "bess-01",
        "limit_name": "core_temperature_max",
        "limit_value": 318.15,
        "limit_source": "cell datasheet",
        "headroom": 20.0,
        "time_to_limit_p10": 120.0,
        "time_to_limit_p50": 180.0,
        "status": "ok",
        "assumed_load": "constant 100 kW discharge",
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    kwargs.update(overrides)
    return kwargs


@pytest.mark.req("REQ-CON-06")
def test_forecast_requires_and_carries_traceability_fields():
    for field in ("model_version", "evidence_level", "data_window"):
        kwargs = forecast_kwargs()
        del kwargs[field]
        with pytest.raises(ValidationError, match=field):
            Forecast(**kwargs)
    fc = Forecast(**forecast_kwargs())
    assert fc.model_version == "bess-pack@0.1.0"
    assert fc.evidence_level is EvidenceLevel.E1
    assert fc.data_window == WINDOW


@pytest.mark.req("REQ-CON-06")
def test_margin_requires_and_carries_traceability_fields():
    for field in ("model_version", "evidence_level", "data_window"):
        kwargs = margin_kwargs()
        del kwargs[field]
        with pytest.raises(ValidationError, match=field):
            Margin(**kwargs)
    margin = Margin(**margin_kwargs())
    assert margin.model_version == "bess-pack@0.1.0"


# --- Remaining contract objects construct with valid data ---------------------


@pytest.mark.req("REQ-CON-04")
def test_all_contract_objects_construct_with_valid_data():
    asset = Asset(
        asset_id="bess-01",
        device_type="bess",
        nameplate={"capacity": 5e6},
        twinpack="bess@1.0.0",
        bindings={"surface_temperature": "tag-4711"},
    )
    assert asset.twinpack == "bess@1.0.0"

    measurement = Measurement(**measurement_kwargs())
    frame = MeasurementFrame(asset_id="bess-01", measurements=[measurement])
    assert frame.measurements[0] == measurement

    event = Event(
        asset_id="bess-01",
        kind="sensor_fault",
        severity="warning",
        started_at=T0,
        evidence={"variable": "surface_temperature"},
    )
    assert event.kind == "sensor_fault"

    limit = Limit(
        name="core_temperature_max",
        value=318.15,
        unit="K",
        source="cell datasheet",
        direction="upper",
    )
    assert limit.direction == "upper"

    domain = OperatingDomain(
        input_ranges={"ambient_temperature": Interval(lower=233.15, upper=313.15)}
    )
    assert domain.input_ranges["ambient_temperature"].lower == 233.15

    info = PackInfo(
        name="bess", version="1.0.0", device_type="bess", evidence_level=EvidenceLevel.E1
    )
    assert info.evidence_level is EvidenceLevel.E1

    dist = StateDistribution(names=["soc", "Tc"], mean=[0.5, 298.0], std=[0.01, 0.5])
    assert dist.std == [0.01, 0.5]


@pytest.mark.req("REQ-CON-01")
def test_state_distribution_rejects_mismatched_lengths_and_negative_std():
    with pytest.raises(ValidationError):
        StateDistribution(names=["soc"], mean=[0.5, 298.0], std=[0.01, 0.5])
    with pytest.raises(ValidationError):
        StateDistribution(names=["soc"], mean=[0.5], std=[-0.01])


@pytest.mark.req("REQ-CON-01")
def test_forecast_rejects_mismatched_series_lengths():
    times = [T0, T0 + timedelta(seconds=1)]
    with pytest.raises(ValidationError, match="same length"):
        Forecast(
            asset_id="bess-01",
            variable="soc",
            unit="1",
            times=times,
            values=[0.5, 0.49, 0.48],
            lower_90=[0.48, 0.47],
            upper_90=[0.52, 0.51],
            assumed_load="constant 100 kW discharge",
            validity=Validity.IN_DOMAIN,
            model_version="bess-pack@0.1.0",
            evidence_level=EvidenceLevel.E1,
            data_window=WINDOW,
        )
