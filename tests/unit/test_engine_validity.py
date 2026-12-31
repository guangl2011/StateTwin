"""Estimate validity: in domain, extrapolated, abstain (I04-3, REQ-ENG-03/04).

Spec section 5.3: the engine checks residuals and the tested range before it
publishes, and abstains instead of guessing. The gate is pack-agnostic — it
consumes the pack's declared `OperatingDomain` and uncertainty ceilings, never
a device-specific name. An abstain is a first-class result: `guarded_step`
returns no distribution at all rather than numbers wearing an abstain label.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.contracts import Interval, Validity
from statetwin.engine.ukf import FilterDiverged, UnscentedKalmanFilter, pack_callables
from statetwin.engine.validity import ValidityPolicy, classify, guarded_step
from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

# The estimator pack's documented state order: x = [soc, V1, Tc, Ts].
X0 = np.array([0.5, 0.0, 298.15, 298.15])
U = np.array([10.0, 298.15])  # 10 A discharge, ambient 298.15 K


def bess_pack() -> BatteryEstimatorPack:
    return BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))


def bess_filter(pack: BatteryEstimatorPack) -> UnscentedKalmanFilter:
    """A UKF on the bess pack with the noise levels of the I04-1 tests.

    assumption: no sourced sensor specification exists yet; these are the
    same order-of-magnitude noise levels used throughout test_engine_ukf.
    """
    p = pack.parameter_vector()
    predict_fn, measure_fn = pack_callables(pack, p, sensor_channels=(0, 1))
    return UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=X0.copy(),
        initial_cov=np.diag([0.01, 0.01, 4.0, 0.25]),
        process_noise=np.diag([1e-6, 1e-3, 1e-3, 1e-2]),
        measurement_noise=np.diag([0.02**2, 0.5**2]),
        predict=predict_fn,
        measure=measure_fn,
    )


# -- REQ-ENG-03: one test per abstain reason -------------------------------


@pytest.mark.req("REQ-ENG-03")
def test_abstains_when_inputs_are_missing_longer_than_the_pack_allows():
    """Reason 1: no fresh inputs means nothing to estimate from."""
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
        max_input_age_s=10.0,
    )
    verdict = classify(policy, inputs={"current": 10.0}, input_age_s=25.0)
    assert verdict.validity is Validity.ABSTAIN
    assert "10" in verdict.reason and "25" in verdict.reason
    # No input at all is the same failure, stated as such.
    verdict = classify(policy, inputs={"current": 10.0}, input_age_s=None)
    assert verdict.validity is Validity.ABSTAIN
    assert "missing" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
def test_abstains_when_state_uncertainty_exceeds_the_pack_limit():
    """Reason 2: a range wider than the pack's limit cannot support a decision."""
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
        max_state_std={"soc": 0.05},
    )
    verdict = classify(policy, inputs={"current": 10.0}, state_std={"soc": 0.09})
    assert verdict.validity is Validity.ABSTAIN
    assert "soc" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
def test_abstains_when_the_filter_diverges():
    """Reason 3: a diverged filter publishes nothing, not a stale guess."""
    diverged = UnscentedKalmanFilter(
        names=["x"],
        initial_mean=[0.0],
        initial_cov=[[1.0]],
        process_noise=[[1e-6]],
        measurement_noise=[[1.0]],
        predict=lambda x, u, dt: x,
        measure=lambda x, u: np.array([np.nan]),  # the engine's own divergence signal
    )
    with pytest.raises(FilterDiverged):
        diverged.step(np.zeros(1), dt=1.0, measurement=np.array([0.0]))

    fresh = UnscentedKalmanFilter(
        names=["x"],
        initial_mean=[0.0],
        initial_cov=[[1.0]],
        process_noise=[[1e-6]],
        measurement_noise=[[1.0]],
        predict=lambda x, u, dt: x,
        measure=lambda x, u: np.array([np.nan]),
    )
    distribution, verdict = guarded_step(
        fresh,
        u=np.zeros(1),
        dt=1.0,
        measurement=np.array([0.0]),
        policy=ValidityPolicy(input_ranges={"current": Interval(lower=-50.0, upper=100.0)}),
        inputs={"current": 10.0},
    )
    # First-class abstain: no distribution to silently read a number from.
    assert distribution is None
    assert verdict.validity is Validity.ABSTAIN
    assert "diverg" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
def test_a_filter_bug_is_not_relabelled_as_an_abstain():
    """Only divergence becomes an abstain; anything else must surface."""
    buggy = UnscentedKalmanFilter(
        names=["x"],
        initial_mean=[0.0],
        initial_cov=[[1.0]],
        process_noise=[[1e-6]],
        measurement_noise=[[1.0]],
        predict=lambda x, u, dt: x,
        measure=lambda x, u: (_ for _ in ()).throw(ValueError("wiring bug")),
    )
    with pytest.raises(ValueError, match="wiring bug"):
        guarded_step(
            buggy,
            u=np.zeros(1),
            dt=1.0,
            measurement=np.array([0.0]),
            policy=ValidityPolicy(input_ranges={"current": Interval(lower=-50.0, upper=100.0)}),
            inputs={"current": 10.0},
        )


# -- REQ-ENG-04: out-of-range inputs are never in_domain -------------------


@pytest.mark.req("REQ-ENG-04")
def test_input_outside_the_tested_range_is_extrapolated_not_in_domain():
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
    )
    verdict = classify(policy, inputs={"current": 150.0}, state_std={"soc": 0.01})
    assert verdict.validity is Validity.EXTRAPOLATED
    assert "current" in verdict.reason and "150" in verdict.reason
    assert verdict.validity is not Validity.IN_DOMAIN


@pytest.mark.req("REQ-ENG-04")
def test_input_beyond_the_hard_limit_abstains():
    """A physically impossible input is a reason to abstain, not to extrapolate."""
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
        hard_input_limits={"current": Interval(lower=-60.0, upper=60.0)},
    )
    verdict = classify(policy, inputs={"current": 150.0})
    assert verdict.validity is Validity.ABSTAIN


@pytest.mark.req("REQ-ENG-04")
def test_an_input_the_tested_domain_does_not_name_cannot_be_in_domain():
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
    )
    verdict = classify(policy, inputs={"current": 10.0, "vibration": 4.2})
    assert verdict.validity is not Validity.IN_DOMAIN


@pytest.mark.req("REQ-ENG-04")
def test_in_range_inputs_publish_in_domain():
    policy = ValidityPolicy(
        input_ranges={"current": Interval(lower=-50.0, upper=100.0)},
        max_state_std={"soc": 0.05},
    )
    verdict = classify(policy, inputs={"current": 10.0}, state_std={"soc": 0.01})
    assert verdict.validity is Validity.IN_DOMAIN
    assert verdict.reason == ""


# -- end to end: the bess pack through the gate ----------------------------


@pytest.mark.req("REQ-ENG-04")
def test_bess_pack_publishes_in_domain_through_the_gate():
    """The pack's own OperatingDomain feeds the gate; a healthy step publishes."""
    pack = bess_pack()
    domain = pack.domain()
    # No uncertainty ceiling here: after one update in the flat-OCV mid-range
    # the SOC spread is legitimately wide, and the initiative's expected
    # difficulty says a wide range is the correct answer, not a defect.
    policy = ValidityPolicy(input_ranges=dict(domain.input_ranges))
    distribution, verdict = guarded_step(
        bess_filter(pack),
        u=U,
        dt=1.0,
        measurement=np.array([3.25, 298.4]),
        policy=policy,
        inputs={"current": float(U[0]), "ambient_temperature": float(U[1])},
    )
    assert verdict.validity is Validity.IN_DOMAIN
    assert distribution is not None
    assert distribution.names == list(pack.observable_states())


@pytest.mark.req("REQ-ENG-04")
def test_bess_pack_flags_an_overcurrent_run_as_extrapolated():
    pack = bess_pack()
    policy = ValidityPolicy(input_ranges=dict(pack.domain().input_ranges))
    verdict = classify(
        policy,
        inputs={"current": 150.0, "ambient_temperature": 298.15},
        state_std=dict(zip(["soc", "V1", "Tc", "Ts"], [0.01, 0.01, 0.5, 0.1], strict=True)),
    )
    assert verdict.validity is Validity.EXTRAPOLATED
    assert "current" in verdict.reason


# -- bad data must never look healthy ---------------------------------------


def _two_input_policy(**overrides) -> ValidityPolicy:
    return ValidityPolicy(
        input_ranges={
            "current": Interval(lower=-50.0, upper=100.0),
            "ambient_temperature": Interval(lower=233.15, upper=323.15),
        },
        **overrides,
    )


@pytest.mark.req("REQ-ENG-03")
@pytest.mark.parametrize("inputs", [{}, {"current": 10.0}])
def test_a_declared_input_that_is_absent_abstains(inputs):
    verdict = classify(_two_input_policy(), inputs=inputs)
    assert verdict.validity is Validity.ABSTAIN
    assert "ambient_temperature" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_input_abstains(bad):
    verdict = classify(_two_input_policy(), inputs={"current": bad, "ambient_temperature": 298.0})
    assert verdict.validity is Validity.ABSTAIN
    assert "current" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
def test_a_non_finite_uncertainty_abstains_even_without_a_ceiling():
    verdict = classify(
        _two_input_policy(),
        inputs={"current": 1.0, "ambient_temperature": 298.0},
        state_std={"soc": float("nan")},
    )
    assert verdict.validity is Validity.ABSTAIN
    assert "soc" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
@pytest.mark.parametrize("age", [-60.0, float("nan")])
def test_an_impossible_input_age_abstains(age):
    verdict = classify(
        _two_input_policy(),
        inputs={"current": 1.0, "ambient_temperature": 298.0},
        input_age_s=age,
    )
    assert verdict.validity is Validity.ABSTAIN
    assert "age" in verdict.reason


@pytest.mark.req("REQ-ENG-03")
def test_a_nan_reading_abstains_and_leaves_the_filter_untouched():
    filt = bess_filter(bess_pack())
    before = filt.mean.copy()
    distribution, verdict = guarded_step(
        filt,
        u=np.array([10.0, 298.15]),
        dt=1.0,
        measurement=np.array([float("nan"), 298.15]),
        policy=_two_input_policy(),
        inputs={"current": 10.0, "ambient_temperature": 298.15},
    )
    assert distribution is None
    assert verdict.validity is Validity.ABSTAIN
    np.testing.assert_array_equal(filt.mean, before)
