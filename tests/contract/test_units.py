"""Contract tests for the SI unit registry (I01-2, product design spec section 4)."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from statetwin.contracts import (
    BASE_SI_UNITS,
    NON_SI_UNIT_HINTS,
    DataWindow,
    Estimate,
    EvidenceLevel,
    Forecast,
    Interval,
    Limit,
    Measurement,
    Quality,
    Validity,
    non_si_conversion_hint,
)

# Builders duplicated from test_contracts.py on purpose: tests/ is not an
# importable package under bare pytest, and sharing helpers across test
# modules would need a pyproject pythonpath change, out of scope for I01-2.
T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)


def estimate_kwargs(**overrides):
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


# --- REQ-CON-03: rejected non-SI units name their SI conversion ---------------


@pytest.mark.req("REQ-CON-03")
@pytest.mark.parametrize(
    ("unit", "conversion"),
    [
        ("kWh", "3.6e6 J"),
        ("Wh", "3600 J"),
        ("MWh", "3.6e9 J"),
        ("°C", "273.15"),
        ("degC", "273.15"),
        ("celsius", "273.15"),
        ("%", "0-1"),
        ("percent", "0-1"),
        ("kcal", "4184 J"),
        ("h", "3600 s"),
        ("min", "60 s"),
    ],
)
def test_known_non_si_units_are_rejected_with_the_si_conversion_named(unit, conversion):
    """The error message must tell the caller how to express the value in SI."""
    with pytest.raises(ValidationError, match=re.escape(conversion)):
        Measurement(**measurement_kwargs(unit=unit))
    with pytest.raises(ValidationError, match=re.escape(conversion)):
        Estimate(**estimate_kwargs(unit=unit))


@pytest.mark.req("REQ-CON-03")
def test_hint_registry_is_pure_data_and_consultable():
    """Sources and loaders can look up the conversion without triggering a validation error."""
    assert NON_SI_UNIT_HINTS["kWh"] == "1 kWh = 3.6e6 J"
    assert "273.15" in NON_SI_UNIT_HINTS["°C"]
    assert "0-1" in NON_SI_UNIT_HINTS["%"]
    assert non_si_conversion_hint("kWh") == NON_SI_UNIT_HINTS["kWh"]
    assert non_si_conversion_hint("K") is None
    assert non_si_conversion_hint("1") is None
    assert non_si_conversion_hint("quatloos") is None


@pytest.mark.req("REQ-CON-03")
def test_limit_and_forecast_reject_non_si_units():
    with pytest.raises(ValidationError, match="SI"):
        Limit(
            name="core_temperature_max",
            value=45.0,
            unit="°C",
            source="cell datasheet",
            direction="upper",
        )
    kwargs = forecast_kwargs(unit="kWh")
    with pytest.raises(ValidationError, match="3.6e6 J"):
        Forecast(**kwargs)


# --- REQ-CON-03: invalid input is rejected, never silently normalised ---------


@pytest.mark.req("REQ-CON-03")
@pytest.mark.parametrize("unit", ["", " K", "K ", " kelvin", "\tK"])
def test_empty_or_whitespace_padded_units_are_rejected(unit):
    with pytest.raises(ValidationError, match="SI"):
        Measurement(**measurement_kwargs(unit=unit))


@pytest.mark.req("REQ-CON-03")
def test_unit_symbols_are_case_sensitive():
    # SI symbols are case-sensitive: 'w' is not the watt symbol 'W'.
    with pytest.raises(ValidationError, match="SI"):
        Measurement(**measurement_kwargs(unit="w"))


@pytest.mark.req("REQ-CON-03")
def test_unknown_unit_error_lists_the_allowed_units():
    with pytest.raises(ValidationError, match="allowed"):
        Measurement(**measurement_kwargs(unit="quatloos"))


@pytest.mark.req("REQ-CON-03")
def test_non_string_unit_is_rejected():
    with pytest.raises(ValidationError):
        Measurement(**measurement_kwargs(unit=123))


@pytest.mark.req("REQ-CON-03")
def test_registry_matches_the_spec_units():
    assert BASE_SI_UNITS == {"K", "W", "A", "V", "J", "s", "1"}
