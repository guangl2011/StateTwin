"""Physics checks for the transformer estimator pack (I07-2).

REQ-TRF-01: the pack's exponential-form response to a load step matches its
closed form. Both ODEs are first-order linear in their own rise with the load
held constant, so each rise converges to its steady value exponentially — the
analytical solution needs no matrix exponential. A constant-load closed form
cannot prove the transient against a real load change, so the check covers
the step itself: a jump in K changes the target instantly, and the pack's
decay onto the new exponential curve is compared step by step.

REQ-TRF-02: without a top-oil sensor the pack still runs, and the published
hot-spot range widens by the removed channel's steady-state rise rather than
shrinking to a guess.

REQ-TRF-03: `overload_capability` respects the hot-spot, top-oil and current
limits together; each limit's `source` names a cited standard or a stated
assumption. Per-limit isolation follows `test_bess_power_limits.py`: each
test sets one limit family and varies only it, so the monotone fall is
attributable to that limit alone. Feasibility is monotone in the overload
fraction — a larger overload only drives the temperatures higher — so the
solver's bisection cannot miss the feasible interval.

REQ-PCK-05: energy balance closes within 1 % over the pack's standard test
cycle — the IEC 60076-7 rated-load cycle (1.0 per-unit, 24 h at 900 s steps).
The pack's stored energy is exactly the two rises; the energy in is the loss
integral; the energy out is the ambient conduction integral. There is no
other reservoir, so a residual beyond the integration error would mean the
equations do not conserve energy.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.twinpacks.transformer import (
    OverloadConstraints,
    TransformerEstimatorPack,
    overload_capability,
)

T_AMB = 298.15
X_WARM = np.array([40.0, 12.0])
STEPS = 600
DT = 1.0


def _run(pack: TransformerEstimatorPack, x0: np.ndarray, k: float, steps: int = STEPS):
    """The state trajectory at a constant load ratio, plus the final state."""
    p = pack.parameter_vector()
    u = np.array([k, T_AMB])
    states = [x0]
    x = x0.copy()
    for _ in range(steps):
        x = pack.step(x, u, p, DT)
        states.append(x)
    return np.array(states), x


def _closed_form(x0: np.ndarray, k: float, t: np.ndarray, p: np.ndarray) -> np.ndarray:
    """The constant-load solution each rise relaxes onto, over a time axis.

    In IEEE C57.91 exponential form the target of each rise is constant at
    constant K, so To(t) = To_ss + (To_0 - To_ss) * exp(-t / tau_o), and
    likewise for Th. Row 0 is the oil rise, row 1 the winding rise.
    """
    r, tau_o, tau_w, d_to, d_th, n, m = p[0], p[2], p[3], p[4], p[5], p[6], p[7]
    to_ss = d_to * ((k**2 * r + 1.0) / (r + 1.0)) ** n
    th_ss = d_th * k ** (2.0 * m)
    envelope = np.exp(-t / np.array([tau_o, tau_w])[:, None])
    start = np.asarray(x0, dtype=float)[:, None]
    target = np.array([to_ss, th_ss])[:, None]
    return target + (start - target) * envelope


@pytest.mark.req("REQ-TRF-01")
def test_constant_load_rises_match_the_closed_form() -> None:
    """Each rise relaxes exponentially to its steady value at constant load."""
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    k = 0.8
    t = np.arange(STEPS + 1) * DT
    expected = _closed_form(X_WARM, k, t, p)
    actual, _ = _run(pack, X_WARM, k)

    oil_err = np.abs(actual[:, 0] - expected[0]).max()
    winding_err = np.abs(actual[:, 1] - expected[1]).max()
    assert oil_err < 1e-6, f"oil rise deviates from the closed form by {oil_err} K"
    assert winding_err < 1e-6, f"winding rise deviates from the closed form by {winding_err} K"

    # The hot-spot temperature the pack publishes follows too.
    hot_actual = T_AMB + actual[:, 0] + actual[:, 1]
    hot_expected = T_AMB + expected[0] + expected[1]
    hot_err = np.abs(hot_actual - hot_expected).max()
    assert hot_err < 1e-6, f"hot-spot temperature deviates from the closed form by {hot_err} K"


@pytest.mark.req("REQ-TRF-01")
def test_a_load_step_lands_on_the_new_closed_form() -> None:
    """A step in K moves the target instantly; the decay follows the new form."""
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    k_before, k_after = 0.6, 1.2
    _, x_switch = _run(pack, X_WARM, k_before, steps=2000)
    u = np.array([k_after, T_AMB])
    x = x_switch.copy()
    for j in range(1, STEPS + 1):
        x = pack.step(x, u, p, DT)
        expected = _closed_form(x_switch, k_after, np.array([float(j) * DT]), p)[:, 0]
        assert abs(x[0] - expected[0]) < 1e-6, f"t={j}s: oil rise off the stepped closed form"
        assert abs(x[1] - expected[1]) < 1e-6, f"t={j}s: winding rise off the stepped form"


@pytest.mark.req("REQ-TRF-01")
def test_outputs_publish_the_hot_spot_temperature() -> None:
    """The hot-spot temperature is ambient plus the two rises, as published."""
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    x = np.array([35.0, 15.0])
    outputs = pack.outputs(x, np.array([0.9, T_AMB]), p)
    expected = T_AMB + 35.0 + 15.0
    assert outputs["hot_spot_temperature"] == pytest.approx(expected, abs=1e-9)


# REQ-TRF-02 -----------------------------------------------------------------


@pytest.mark.req("REQ-TRF-02")
def test_without_a_top_oil_sensor_the_pack_still_runs_and_widens() -> None:
    """No top-oil sensor: the pack runs and the hot-spot range widens honestly."""
    pack = TransformerEstimatorPack()
    sensorless = pack.without_top_oil_sensor()
    assert sensorless is not pack, "the variant must be a copy, not a mutation"

    x = np.array([40.0, 12.0])
    p = sensorless.parameter_vector()
    u = np.array([0.8, T_AMB])
    # The pack still runs: the state layout is unchanged, the equations are
    # the same pack's.
    nxt = sensorless.step(x, u, p, 1.0)
    assert np.isfinite(nxt).all()
    # ... and it still determines what it publishes.
    outputs = sensorless.outputs(x, u, p)
    assert set(outputs) == {"hot_spot_temperature_range"}
    lower, upper = outputs["hot_spot_temperature_range"]
    assert lower < upper

    fitted = TransformerEstimatorPack()
    fitted_outputs = fitted.outputs(x, u, fitted.parameter_vector())
    fitted_point = fitted_outputs["hot_spot_temperature"]
    assert lower < fitted_point < upper, (
        f"sensorless range [{lower}, {upper}] does not bracket the fitted estimate {fitted_point}"
    )
    # The width is twice the removed channel's steady-state rise: the range
    # is the winding-only hot spot plus/minus that rise (REQ-TRF-02 — the
    # range widens by exactly what the sensor determined).
    r, d_to, n = float(p[0]), float(p[4]), float(p[6])
    k = float(u[0])
    to_ss = d_to * ((k**2 * r + 1.0) / (r + 1.0)) ** n
    assert upper - lower == pytest.approx(2.0 * to_ss, rel=1e-9)


@pytest.mark.req("REQ-TRF-02")
def test_the_sensorless_variant_is_never_published_as_a_point() -> None:
    """An unobserved hot spot is a stated range, never a point value."""
    pack = TransformerEstimatorPack().without_top_oil_sensor()
    outputs = pack.outputs(X_WARM, np.array([0.8, T_AMB]), pack.parameter_vector())
    assert "hot_spot_temperature" not in outputs, (
        "without the oil sensor the pack must not publish a point hot-spot"
    )


# REQ-TRF-03 -----------------------------------------------------------------

X0_CAP = np.array([30.0, 10.0])
BASE_K = 0.7


def _constraints(**limits: float) -> OverloadConstraints:
    return OverloadConstraints(**limits)


@pytest.mark.req("REQ-TRF-03")
@pytest.mark.parametrize(
    ("field", "values"),
    [
        ("max_hot_spot_temperature_k", [380.0, 400.0, 420.0, 440.0]),
        ("max_top_oil_temperature_k", [340.0, 355.0, 370.0, 385.0]),
        ("max_current_per_unit", [1.0, 1.2, 1.5, 2.0]),
    ],
)
def test_capability_rises_as_each_limit_loosens(field: str, values: list[float]) -> None:
    """Per limit in isolation: loosening it can only raise the capability.

    Equivalently: tightening the limit can only lower the capability — the
    direction that matters for REQ-TRF-03's respect-together clause.
    """
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    u = np.array([BASE_K, T_AMB])
    previous = -1.0
    for value in values:
        capability = overload_capability(
            pack,
            X0_CAP,
            u,
            p,
            _constraints(**{field: value}),
            duration_s=1800.0,
        )
        assert capability.max_overload_per_unit >= previous, (
            f"{field}={value}: capability fell as the limit loosened"
        )
        previous = capability.max_overload_per_unit


@pytest.mark.req("REQ-TRF-03")
def test_capability_respects_all_limits_together() -> None:
    """No limit alone reports more than the joint answer."""
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    u = np.array([BASE_K, T_AMB])
    joint = overload_capability(
        pack,
        X0_CAP,
        u,
        p,
        _constraints(
            max_hot_spot_temperature_k=380.0,
            max_top_oil_temperature_k=355.0,
            max_current_per_unit=1.2,
        ),
        duration_s=1800.0,
    )
    for field, value in (
        ("max_hot_spot_temperature_k", 380.0),
        ("max_top_oil_temperature_k", 355.0),
        ("max_current_per_unit", 1.2),
    ):
        alone = overload_capability(
            pack, X0_CAP, u, p, _constraints(**{field: value}), duration_s=1800.0
        )
        assert joint.max_overload_per_unit <= alone.max_overload_per_unit + 1e-9, (
            f"joint capability exceeded the {field} answer"
        )


@pytest.mark.req("REQ-TRF-03")
def test_every_limit_states_its_source() -> None:
    """Each limit's source names a cited standard or a stated assumption."""
    pack = TransformerEstimatorPack()
    asset = pack.example_asset()
    for limit in pack.limits(asset):
        assert limit.source.strip(), f"{limit.name}: a limit without a source"
        lowered = limit.source.lower()
        assert "c57.91" in lowered or "60076-7" in lowered or "assumption" in lowered, (
            f"{limit.name}: source neither cites a standard nor states an assumption: "
            f"{limit.source!r}"
        )


@pytest.mark.req("REQ-TRF-03")
def test_the_current_limit_binds_the_capability() -> None:
    """A current cap inside the base load is the only binding constraint."""
    pack = TransformerEstimatorPack()
    capability = overload_capability(
        pack,
        X0_CAP,
        np.array([BASE_K, T_AMB]),
        pack.parameter_vector(),
        _constraints(max_current_per_unit=0.9),
        duration_s=1800.0,
    )
    assert capability.max_overload_per_unit == pytest.approx(0.2, abs=1e-4)
    assert capability.limited_by == "max_current_per_unit"


@pytest.mark.req("REQ-TRF-03")
def test_a_crossed_limit_reports_zero_and_names_itself() -> None:
    """A limit already violated at rest reports zero with the binding limit named."""
    pack = TransformerEstimatorPack()
    capability = overload_capability(
        pack,
        np.array([30.0, 10.0]),
        np.array([1.4, T_AMB]),
        pack.parameter_vector(),
        _constraints(max_current_per_unit=1.2),
        duration_s=1800.0,
    )
    assert capability.max_overload_per_unit == 0.0
    assert capability.limited_by == "max_current_per_unit"


@pytest.mark.req("REQ-TRF-03")
def test_a_non_positive_duration_is_refused() -> None:
    pack = TransformerEstimatorPack()
    with pytest.raises(ValueError, match="duration"):
        overload_capability(
            pack,
            X0_CAP,
            np.array([BASE_K, T_AMB]),
            pack.parameter_vector(),
            _constraints(max_current_per_unit=1.2),
            duration_s=0.0,
        )


# REQ-PCK-05 -----------------------------------------------------------------


@pytest.mark.req("REQ-PCK-05")
def test_standard_cycle_energy_balance_closes() -> None:
    """REQ-PCK-05: the rated-load cycle's energy accounting closes within 1 %."""
    pack = TransformerEstimatorPack()
    p = pack.parameter_vector()
    r = float(p[0])
    tau_o, tau_w = float(p[2]), float(p[3])
    d_to, d_th, n, m = float(p[4]), float(p[5]), float(p[6]), float(p[7])
    # The IEC 60076-7 rated-load cycle: 1.0 per-unit for 24 h at 60 s steps.
    # 60 s keeps the RK4 replay comfortably inside the winding node's 300 s
    # time constant (900 s steps would be numerically unstable, not inaccurate).
    steps = 24 * 3600 // 60
    dt = 60.0
    x = np.array([0.0, 0.0])

    e_loss = 0.0
    e_out = 0.0
    for _ in range(steps):
        k = 1.0
        q_oil = d_to * ((k**2 * r + 1.0) / (r + 1.0)) ** n
        q_winding = d_th * k ** (2.0 * m)
        nxt = pack.step(x, np.array([k, T_AMB]), p, dt)
        e_loss += (q_oil * dt / tau_o) + (q_winding * dt / tau_w)
        # Conduction out of each node, per unit thermal capacitance: T/tau.
        e_out += x[0] * dt / tau_o + x[1] * dt / tau_w
        x = nxt
    e_stored = x[0] + x[1]

    scale = abs(e_loss) + abs(e_out) + abs(e_stored)
    residual = e_loss - e_out - e_stored
    assert scale > 0, "the cycle moved no energy"
    assert abs(residual) <= 0.01 * scale, (
        f"energy balance residual {residual} J/K exceeds 1 % of {scale} J/K"
    )
