"""ThermoPulse adapter (I05-5).

Spec section 5.6: REQ-ADP-01 — the adapter falls back to the product's
fixed conservative limit when an estimate abstains or expires, and never
reuses an old value. REQ-ADP-02 — product-specific names and policies live
only in this adapter.

ThermoPulse's interface document (decision D-06) does not exist yet, so the
adapter is built against a proposed interface: the product asks for one
variable's capability and receives either the live estimate or an
explicitly-marked fallback, never a stale or silent value.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from statetwin.adapters.thermopulse import FallbackPolicy, ThermoPulseAdapter
from statetwin.contracts import (
    DataWindow,
    Estimate,
    EvidenceLevel,
    Interval,
    Validity,
)

T0 = datetime(2026, 12, 18, 9, 0, 0, tzinfo=UTC)
WINDOW = DataWindow(start=T0 - timedelta(seconds=60), end=T0)

# Test assumption, pending the ThermoPulse interface document (D-06): the
# product's fixed conservative discharge capability is 50 kW. The adapter
# takes this from the caller; no physical parameter is invented here.
POLICY = FallbackPolicy(
    product="ThermoPulse",
    variable="available_discharge_power",
    unit="W",
    conservative_limit=50_000.0,
    unfavourable_direction="lower",
)


def power_estimate(**overrides) -> Estimate:
    """A valid in-domain discharge-power estimate; override for a test."""
    kwargs = {
        "asset_id": "bess-01",
        "variable": "available_discharge_power",
        "value": 62_000.0,
        "unit": "W",
        "interval_90": Interval(lower=55_000.0, upper=70_000.0),
        "validity": Validity.IN_DOMAIN,
        "timestamp": T0,
        "expires_at": T0 + timedelta(seconds=30),
        "model_version": "bess-pack@0.1.0",
        "evidence_level": EvidenceLevel.E1,
        "data_window": WINDOW,
    }
    kwargs.update(overrides)
    return Estimate(**kwargs)


def adapter() -> ThermoPulseAdapter:
    return ThermoPulseAdapter(policy=POLICY)


class TestLiveCapability:
    @pytest.mark.req("REQ-ADP-01")
    def test_a_current_estimate_is_published_live_with_its_range(self):
        report = adapter().capability(power_estimate(), now=T0)

        assert report.status == "live"
        assert report.value == 62_000.0
        assert report.interval_90 == Interval(lower=55_000.0, upper=70_000.0)
        assert report.fallback_value is None

    @pytest.mark.req("REQ-ADP-01")
    def test_the_report_exposes_the_unfavourable_end_of_the_range(self):
        # For a capability the risk is the value being lower than estimated,
        # so the unfavourable end is the interval's lower bound.
        report = adapter().capability(power_estimate(), now=T0)

        assert report.unfavourable_value == 55_000.0

    @pytest.mark.req("REQ-ADP-02")
    def test_the_report_carries_the_estimate_provenance(self):
        report = adapter().capability(power_estimate(), now=T0)

        assert report.asset_id == "bess-01"
        assert report.model_version == "bess-pack@0.1.0"
        assert report.evidence_level is EvidenceLevel.E1
        assert report.data_window == WINDOW
        assert report.validity is Validity.IN_DOMAIN


class TestFallback:
    @pytest.mark.req("REQ-ADP-01")
    def test_no_estimate_falls_back_with_an_explicit_reason(self):
        report = adapter().capability(None, now=T0)

        assert report.status == "fallback"
        assert report.value is None
        assert report.fallback_value == 50_000.0
        assert "no estimate" in report.reason

    @pytest.mark.req("REQ-ADP-01")
    def test_an_abstaining_estimate_falls_back_and_carries_its_reason(self):
        abstain = power_estimate(
            value=None,
            interval_90=None,
            validity=Validity.ABSTAIN,
            reason="inputs missing too long",
        )
        report = adapter().capability(abstain, now=T0)

        assert report.status == "fallback"
        assert report.value is None
        assert report.fallback_value == 50_000.0
        assert report.reason == "inputs missing too long"

    @pytest.mark.req("REQ-ADP-01")
    def test_an_expired_estimate_falls_back(self):
        # The contract requires expires_at > timestamp (REQ-CON-01), so an
        # expired estimate is one whose whole window lies in the past.
        expired = power_estimate(
            timestamp=T0 - timedelta(seconds=30),
            expires_at=T0 - timedelta(seconds=1),
        )
        report = adapter().capability(expired, now=T0)

        assert report.status == "fallback"
        assert report.value is None
        assert report.fallback_value == 50_000.0
        assert "expired" in report.reason

    @pytest.mark.req("REQ-ADP-01")
    def test_the_fallback_is_always_the_fixed_conservative_limit(self):
        # The fallback limit is the policy's value, never something computed
        # from the failed estimate.
        abstain = power_estimate(
            value=None,
            interval_90=None,
            validity=Validity.ABSTAIN,
            reason="diverged filter",
        )
        report = adapter().capability(abstain, now=T0)

        assert report.fallback_value == POLICY.conservative_limit


class TestNeverReusesAValue:
    @pytest.mark.req("REQ-ADP-01")
    def test_a_live_call_does_not_rescue_the_next_missing_one(self):
        a = adapter()
        live = a.capability(power_estimate(), now=T0)
        assert live.status == "live"

        missing = a.capability(None, now=T0 + timedelta(seconds=60))
        assert missing.status == "fallback"
        assert missing.value is None

    @pytest.mark.req("REQ-ADP-01")
    def test_an_abstain_does_not_rescue_the_next_missing_one(self):
        a = adapter()
        abstain = power_estimate(
            value=None,
            interval_90=None,
            validity=Validity.ABSTAIN,
            reason="inputs missing too long",
        )
        first = a.capability(abstain, now=T0)
        second = a.capability(None, now=T0 + timedelta(seconds=60))

        assert first.status == "fallback"
        assert second.status == "fallback"
        assert second.value is None

    @pytest.mark.req("REQ-ADP-01")
    def test_a_fallback_does_not_block_the_next_live_estimate(self):
        a = adapter()
        fallback = a.capability(None, now=T0)
        live = a.capability(
            power_estimate(
                timestamp=T0 + timedelta(seconds=60),
                expires_at=T0 + timedelta(seconds=90),
            ),
            now=T0 + timedelta(seconds=60),
        )

        assert fallback.status == "fallback"
        assert live.status == "live"
        assert live.value == 62_000.0


class TestRefusesMismatchedData:
    @pytest.mark.req("REQ-ADP-01")
    def test_an_estimate_in_a_different_unit_is_refused_not_silently_used(self):
        # SI units are never silently converted (REQ-CON-03); the adapter
        # refuses rather than comparing kilowatts against watts.
        wrong_unit = power_estimate(unit="V")
        with pytest.raises(ValueError, match="unit"):
            adapter().capability(wrong_unit, now=T0)

    @pytest.mark.req("REQ-ADP-02")
    def test_an_estimate_for_a_different_variable_is_refused(self):
        # ThermoPulse's variable names are the adapter's policy; an estimate
        # of some other variable must not be read as this one.
        other_variable = power_estimate(variable="soc")
        with pytest.raises(ValueError, match="variable"):
            adapter().capability(other_variable, now=T0)


class TestProductPolicyLivesHere:
    @pytest.mark.req("REQ-ADP-02")
    def test_the_policy_carries_the_product_specific_names(self):
        assert POLICY.product == "ThermoPulse"
        assert POLICY.variable == "available_discharge_power"
        assert POLICY.unit == "W"

    @pytest.mark.req("REQ-ADP-02")
    def test_the_policy_is_configurable_per_product(self):
        # Another product's adapter is the same mechanism with its own names
        # and limit; nothing product-specific is shared through this module.
        hub_policy = FallbackPolicy(
            product="PowerHubX",
            variable="transformer_hot_spot_temperature",
            unit="K",
            conservative_limit=363.15,
            unfavourable_direction="upper",
        )
        hub_adapter = ThermoPulseAdapter(policy=hub_policy)
        report = hub_adapter.capability(None, now=T0)

        assert report.status == "fallback"
        assert report.fallback_value == 363.15
