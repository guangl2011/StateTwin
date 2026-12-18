"""Margin engine (I04-7).

Spec section 5.4: headroom from estimates plus forecast. The margin engine
takes the pack's limits and one estimate (optionally with the forecast for
an assumed load) and answers the third StateTwin question: how far is the
equipment from a safe limit? Every answer uses the unfavourable end of the
90% range — a product acting on a margin must be protected against the
value being worse than the point estimate, not against it being better.

The forecast comes from `statetwin.engine.forecast` (I04-5); the tests build
forecast steps directly where the margin arithmetic is under test and run
the real forecaster once to prove the two stages fit together.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from statetwin.contracts import (
    DataWindow,
    Estimate,
    EvidenceLevel,
    Interval,
    Limit,
    StateDistribution,
    Validity,
)
from statetwin.engine.forecast import Forecast as EngineForecast
from statetwin.engine.forecast import ForecastStep
from statetwin.margin.engine import assess_margin

T0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)


def estimate_kwargs(**overrides):
    """A valid in-domain core-temperature estimate; override for a test."""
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


def core_limit(value: float = 331.15, source: str = "assumption: generic LFP core limit"):
    return Limit(
        name="max_core_temperature", value=value, unit="K", source=source, direction="upper"
    )


def forecast_step(time_s: float, mean: float, std: float) -> ForecastStep:
    """One forecast step of a single state, in the estimate's unit."""
    return ForecastStep(
        time_s=time_s,
        inputs={"load": 0.0},
        distribution=StateDistribution(names=["cell_core_temperature_max"], mean=[mean], std=[std]),
    )


# --- REQ-MAR-01: headroom uses the unfavourable end ---------------------------


@pytest.mark.req("REQ-MAR-01")
def test_headroom_against_upper_limit_uses_interval_upper_end():
    # Limit 310 K, range [296, 300] K: the worst case is 300 K, so the
    # headroom is 10 K, not the 12 K the point estimate would suggest.
    report = assess_margin(
        estimate=Estimate(**estimate_kwargs()),
        limits=[core_limit(310.0)],
        now=T0,
        assumed_load="1C discharge",
    )
    assert report.margins[0].headroom == pytest.approx(10.0)


@pytest.mark.req("REQ-MAR-01")
def test_headroom_against_lower_limit_uses_interval_lower_end():
    # A lower limit is dangerous from below: the worst case is the range's
    # lower end. Voltage range [2.9, 3.1] V against a 2.8 V floor -> 0.1 V.
    est = Estimate(
        **estimate_kwargs(
            variable="terminal_voltage",
            value=3.0,
            unit="V",
            interval_90=Interval(lower=2.9, upper=3.1),
        )
    )
    floor = Limit(
        name="min_cell_voltage", value=2.8, unit="V", source="nameplate", direction="lower"
    )
    report = assess_margin(estimate=est, limits=[floor], now=T0, assumed_load="1C discharge")
    assert report.margins[0].headroom == pytest.approx(0.1)


# --- REQ-MAR-02: the strictest limit is reported, with its source -------------


@pytest.mark.req("REQ-MAR-02")
def test_strictest_of_several_limits_is_reported_first_with_its_source():
    tighter = core_limit(305.0, source="nameplate: pack thermal design")
    looser = core_limit(310.0, source="assumption: generic LFP core limit")
    report = assess_margin(
        estimate=Estimate(**estimate_kwargs()),
        limits=[looser, tighter],
        now=T0,
        assumed_load="1C discharge",
    )
    assert report.margins[0].limit_name == "max_core_temperature"
    assert report.margins[0].limit_value == 305.0
    assert report.margins[0].limit_source == "nameplate: pack thermal design"
    assert report.margins[0].headroom == pytest.approx(5.0)
    assert report.margins[1].headroom == pytest.approx(10.0)
    assert report.strictest is report.margins[0]


# --- REQ-MAR-03: time to limit, its assumed load, and "not reached" -----------


@pytest.mark.req("REQ-MAR-03")
def test_time_to_limit_uses_the_forecast_and_states_the_assumed_load():
    # Mean rises 1 K per 10 s step, std 1 K: the mean crosses 305 K at 70 s,
    # the unfavourable 90% bound (mean + 1.645 std) crosses at ~53.55 s.
    steps = tuple(forecast_step(10.0 * k, 298.0 + k, 1.0) for k in range(1, 11))
    fc = EngineForecast(steps=steps)
    report = assess_margin(
        estimate=Estimate(**estimate_kwargs()),
        limits=[core_limit(305.0)],
        now=T0,
        assumed_load="1C discharge",
        forecast=fc,
    )
    margin = report.margins[0]
    assert margin.assumed_load == "1C discharge"
    assert margin.time_to_limit_p50 == pytest.approx(70.0)
    assert margin.time_to_limit_p10 < margin.time_to_limit_p50
    assert margin.time_to_limit_p10 == pytest.approx(10.0 * (305.0 - 298.0 - 1.6448536269514722))


@pytest.mark.req("REQ-MAR-03")
def test_limit_not_hit_within_the_forecast_reports_not_reached():
    # A flat, tight forecast never reaches 400 K inside the horizon.
    steps = tuple(forecast_step(10.0 * k, 298.0, 0.5) for k in range(1, 11))
    fc = EngineForecast(steps=steps)
    report = assess_margin(
        estimate=Estimate(**estimate_kwargs()),
        limits=[core_limit(400.0)],
        now=T0,
        assumed_load="1C discharge",
        forecast=fc,
    )
    margin = report.margins[0]
    assert margin.time_to_limit_p10 is None  # None = not reached
    assert margin.time_to_limit_p50 is None


@pytest.mark.req("REQ-MAR-03")
def test_time_to_limit_against_a_lower_limit_crosses_downward():
    # Voltage sagging by 0.05 V per step against a 2.8 V floor.
    est = Estimate(
        **estimate_kwargs(
            variable="terminal_voltage",
            value=3.0,
            unit="V",
            interval_90=Interval(lower=2.9, upper=3.1),
        )
    )
    steps = tuple(
        ForecastStep(
            time_s=10.0 * k,
            inputs={"load": 0.0},
            distribution=StateDistribution(
                names=["terminal_voltage"], mean=[3.0 - 0.05 * k], std=[0.01]
            ),
        )
        for k in range(1, 11)
    )
    floor = Limit(
        name="min_cell_voltage", value=2.8, unit="V", source="nameplate", direction="lower"
    )
    report = assess_margin(
        estimate=est,
        limits=[floor],
        now=T0,
        assumed_load="1C discharge",
        forecast=EngineForecast(steps=steps),
    )
    # Mean reaches 2.8 V at step 4 (40 s); the unfavourable lower bound
    # (mean - 1.645 std) gets there earlier.
    assert report.margins[0].time_to_limit_p50 == pytest.approx(40.0)
    assert report.margins[0].time_to_limit_p10 < 40.0


# --- REQ-MAR-04: abstained or expired estimate -> unavailable, empty ----------


@pytest.mark.req("REQ-MAR-04")
def test_abstaining_estimate_gives_unavailable_status_and_no_headroom():
    est = Estimate(
        **estimate_kwargs(
            value=None,
            interval_90=None,
            validity=Validity.ABSTAIN,
            reason="inputs are missing for longer than the pack allows",
        )
    )
    report = assess_margin(estimate=est, limits=[core_limit()], now=T0, assumed_load="1C discharge")
    assert report.status == "unavailable"
    assert report.margins == ()  # headroom is empty
    assert "missing" in report.reason


@pytest.mark.req("REQ-MAR-04")
def test_expired_estimate_gives_unavailable_status_and_no_headroom():
    est = Estimate(**estimate_kwargs())
    report = assess_margin(
        estimate=est,
        limits=[core_limit()],
        now=est.expires_at + timedelta(seconds=1),
        assumed_load="1C discharge",
    )
    assert report.status == "unavailable"
    assert report.margins == ()
    assert "expired" in report.reason


# --- REQ-MAR-05: below E4 a margin may never relax a limit --------------------


@pytest.mark.req("REQ-MAR-05")
def test_margin_below_e4_is_flagged_not_relaxable():
    report = assess_margin(
        estimate=Estimate(**estimate_kwargs()),  # E1, sandbox evidence
        limits=[core_limit()],
        now=T0,
        assumed_load="1C discharge",
    )
    assert report.may_relax_limit is False


@pytest.mark.req("REQ-MAR-05")
def test_margin_at_e4_may_relax_a_limit():
    est = Estimate(**estimate_kwargs(evidence_level=EvidenceLevel.E4))
    report = assess_margin(estimate=est, limits=[core_limit()], now=T0, assumed_load="1C discharge")
    assert report.may_relax_limit is True


# --- input validation ---------------------------------------------------------


def test_limit_in_another_unit_is_rejected_not_compared():
    kelvin_limit = Limit(
        name="max_core_temperature", value=331.15, unit="K", source="x", direction="upper"
    )
    volt_estimate = Estimate(
        **estimate_kwargs(
            variable="terminal_voltage",
            value=3.0,
            unit="V",
            interval_90=Interval(lower=2.9, upper=3.1),
        )
    )
    with pytest.raises(ValueError, match="unit"):
        assess_margin(
            estimate=volt_estimate, limits=[kelvin_limit], now=T0, assumed_load="1C discharge"
        )


def test_forecast_without_the_estimated_state_is_rejected():
    steps = (
        ForecastStep(
            time_s=10.0,
            inputs={"load": 0.0},
            distribution=StateDistribution(names=["something_else"], mean=[1.0], std=[0.1]),
        ),
    )
    with pytest.raises(ValueError, match="cell_core_temperature_max"):
        assess_margin(
            estimate=Estimate(**estimate_kwargs()),
            limits=[core_limit()],
            now=T0,
            assumed_load="1C discharge",
            forecast=EngineForecast(steps=steps),
        )


# --- integration with the I04-5 forecaster ------------------------------------


@pytest.mark.req("REQ-MAR-03")
def test_margin_over_a_real_forecast_from_the_engine():
    """Run the actual forecaster (I04-5) and take the margin on its output.

    Heated mass drifting towards an upper temperature limit under constant
    heating: the margin must shrink as the forecast approaches the limit and
    the time-to-limit must fall inside the horizon.
    """
    from statetwin.engine.forecast import forecast as run_forecast

    c_thermal, h_a, t_ambient = 800.0, 50.0, 293.15

    def predict(x: np.ndarray, u: np.ndarray, dt: float) -> np.ndarray:
        temperature, power = x[0], u[0]
        return np.array([temperature + (power - h_a * (temperature - t_ambient)) / c_thermal * dt])

    fc = run_forecast(
        names=["cell_core_temperature_max"],
        mean=[300.0],
        cov=[[4.0]],
        predict=predict,
        load=lambda t: {"power": 5000.0},
        input_names=["power"],
        horizon_s=600.0,
        step_s=10.0,
        process_noise=[[0.01]],
    )
    est = Estimate(**estimate_kwargs(value=300.0, interval_90=Interval(lower=296.0, upper=304.0)))
    report = assess_margin(
        estimate=est,
        limits=[core_limit(331.15)],
        now=T0,
        assumed_load="5 kW constant",
        forecast=fc,
    )
    margin = report.margins[0]
    assert margin.assumed_load == "5 kW constant"
    assert margin.headroom == pytest.approx(331.15 - 304.0)  # unfavourable end now
    assert margin.time_to_limit_p50 is not None
    assert 0.0 < margin.time_to_limit_p50 < 600.0  # reached within the horizon
    assert margin.time_to_limit_p10 <= margin.time_to_limit_p50
