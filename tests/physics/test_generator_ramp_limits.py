"""Ramp and load-step capability of the generator pack against its limits.

REQ-GEN-02: ramp capability must respect speed AND temperature limits
together. Surge limits are turbine-only and do not apply (initiative I05
note, decision D-01: reciprocating engine) — the tests also pin that absence.

Capability replay assumes the governor follows the load: the fuel command
moves to the Willans steady-state requirement of the load, capped at the
engine's maximum fuel rate. That is what an isochronous genset governor does
within seconds, and it is the assumption the pack documents in its model
card. Two constraints then bind on real states:

- speed: when the demanded fuel exceeds the maximum fuel rate (for example a
  derated engine), the engine cannot pull the load and the speed band
  collapses — the capability stops there, reported as limited_by
  "max_fuel_power";
- temperature: when the steady-state exhaust temperature at the demanded
  fuel exceeds the exhaust limit, the capability stops there.

Whichever binds is named in `limited_by`; both are checked together on every
bisection candidate.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.contracts import Asset
from statetwin.twinpacks.gen import (
    GeneratorEstimatorPack,
    LoadDirection,
    constraints_from_pack,
    load_step_capability,
    ramp_capability,
)

T_AMB = 298.15
OMEGA_RATED = 1500.0 * 2.0 * np.pi / 60.0
RATED_W = 1.0e6
# 75 % load fuel rate (datasheet EM0777-01) against a 700 kW load: the small
# Willans fit residual keeps the replay quasi-steady without masking effects.
FUEL_75_W = 183.0 * 0.850 * 42.780e6 / 3600.0
LOAD_0_W = 700000.0
DURATION_S = 600.0


def _asset(**nameplate: object) -> Asset:
    plate = {"rated_power_W": RATED_W, "rated_speed_rpm": 1500.0, **nameplate}
    return Asset(
        asset_id="gen-01",
        device_type="generator",
        nameplate=plate,
        twinpack="generator-estimator@0.1.0",
        bindings={},
    )


def _state() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pack = GeneratorEstimatorPack()
    x = np.array([OMEGA_RATED, 2.0, 650.0, 645.0])
    u = np.array([FUEL_75_W, LOAD_0_W, T_AMB])
    return x, u, pack.parameter_vector()


def _governor_fuel(pack: GeneratorEstimatorPack, load_w: float, p: np.ndarray) -> float:
    """The replay's fuel assumption: steady-state fuel for the load, capped.

    Mirrors the capability module's assumption so the tests replay the same
    trajectory the capability reports (and the test below the suite pins the
    cap to the constraints).
    """
    p0, e_willans = p[1], p[2]
    max_fuel = constraints_from_pack(pack, _asset()).max_fuel_power_w
    return float(min(max_fuel, max(0.0, p0 + load_w / e_willans)))


@pytest.mark.req("REQ-GEN-02")
def test_up_step_capability_respects_both_limits_together() -> None:
    """The reported step, replayed, holds the speed band and the temperature limit."""
    pack = GeneratorEstimatorPack()
    asset = _asset()
    x, u, p = _state()
    cap = load_step_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.UP)

    assert cap.step_w >= 0.0
    constraints = constraints_from_pack(pack, asset)
    new_load = u[1] + cap.step_w
    xx = x.copy()
    uu = np.array([_governor_fuel(pack, new_load, p), new_load, T_AMB])
    for _ in range(int(DURATION_S)):
        xx = pack.step(xx, uu, p, 1.0)
        ratio = xx[0] / OMEGA_RATED
        assert ratio >= constraints.min_shaft_speed_ratio, (
            f"speed ratio {ratio:.3f} dipped below {constraints.min_shaft_speed_ratio}"
        )
        assert ratio <= constraints.max_shaft_speed_ratio, (
            f"speed ratio {ratio:.3f} rose above {constraints.max_shaft_speed_ratio}"
        )
        assert xx[2] <= constraints.max_exhaust_temperature_k, (
            f"exhaust temperature {xx[2]:.1f} K exceeded the limit in the replay"
        )
    # And the eventual steady state at the demanded fuel stays inside too.
    steady = pack.steady_state(uu, p)
    assert steady["exhaust_temperature"] <= constraints.max_exhaust_temperature_k


@pytest.mark.req("REQ-GEN-02")
def test_the_temperature_limit_binds_when_the_nameplate_is_tight() -> None:
    """A tight exhaust limit — not speed — sets the step, and relaxing it helps."""
    pack = GeneratorEstimatorPack()
    x, u, p = _state()
    tight = load_step_capability(
        pack, x, u, p, _asset(max_exhaust_temperature_K=700.0), DURATION_S, LoadDirection.UP
    )
    loose = load_step_capability(pack, x, u, p, _asset(), DURATION_S, LoadDirection.UP)

    assert tight.limited_by == "max_exhaust_temperature"
    assert tight.step_w < loose.step_w


@pytest.mark.req("REQ-GEN-02")
def test_the_speed_limit_binds_when_the_engine_is_derated() -> None:
    """A derated engine cannot pull the load: the fuel cap stops the step."""
    pack = GeneratorEstimatorPack()
    x, u, p = _state()
    # Derate the fuel cap so the demanded fuel for a big step exceeds it.
    asset = _asset(max_fuel_power_W=2.0e6)
    cap = load_step_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.UP)

    p0, e_willans = p[1], p[2]
    max_pull_w = e_willans * (2.0e6 - p0)
    assert cap.step_w <= max(max_pull_w - u[1], 0.0) + 1.0e-6
    if cap.step_w < 300000.0:  # below the domain edge: the fuel cap bound
        assert cap.limited_by == "max_fuel_power"
    # Whatever the outcome, the replay at the reported step holds the band.
    constraints = constraints_from_pack(pack, asset)
    xx = x.copy()
    new_load = u[1] + cap.step_w
    uu = np.array([_governor_fuel(pack, new_load, p), new_load, T_AMB])
    for _ in range(int(DURATION_S)):
        xx = pack.step(xx, uu, p, 1.0)
        assert xx[0] / OMEGA_RATED >= constraints.min_shaft_speed_ratio


@pytest.mark.req("REQ-GEN-02")
def test_down_step_capability_covers_a_full_load_rejection() -> None:
    """Dropping the whole load stays inside the overspeed band in the replay."""
    pack = GeneratorEstimatorPack()
    asset = _asset()
    x, u, p = _state()
    cap = load_step_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.DOWN)

    assert cap.step_w >= u[1] - 1.0e-6, "the model must cover a full load rejection"
    constraints = constraints_from_pack(pack, asset)
    xx = x.copy()
    uu = np.array([_governor_fuel(pack, 0.0, p), 0.0, T_AMB])
    for _ in range(int(DURATION_S)):
        xx = pack.step(xx, uu, p, 1.0)
        assert xx[0] / OMEGA_RATED <= constraints.max_shaft_speed_ratio, (
            f"speed ratio {xx[0] / OMEGA_RATED:.3f} exceeded the overspeed band"
        )


@pytest.mark.req("REQ-GEN-02")
def test_ramp_up_capability_cannot_outrun_the_step_capability() -> None:
    """A continuous ramp over the window reaches no further than the step."""
    pack = GeneratorEstimatorPack()
    asset = _asset()
    x, u, p = _state()
    step_cap = load_step_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.UP)
    ramp_cap = ramp_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.UP)

    assert ramp_cap.rate_w_per_s >= 0.0
    assert ramp_cap.rate_w_per_s * DURATION_S <= step_cap.step_w + 1.0e-6
    # The ramp obeys the same limit set: replay it and check both limits.
    constraints = constraints_from_pack(pack, asset)
    xx = x.copy()
    dt = 1.0
    for step in range(int(DURATION_S / dt)):
        load_t = u[1] + ramp_cap.rate_w_per_s * (step + 1) * dt
        uu = np.array([_governor_fuel(pack, load_t, p), load_t, T_AMB])
        xx = pack.step(xx, uu, p, dt)
        assert xx[0] / OMEGA_RATED >= constraints.min_shaft_speed_ratio
        assert xx[0] / OMEGA_RATED <= constraints.max_shaft_speed_ratio
    assert xx[2] <= constraints.max_exhaust_temperature_k


@pytest.mark.req("REQ-GEN-02")
def test_a_machine_already_at_the_exhaust_limit_abstains_to_zero() -> None:
    """A limit already crossed reports zero capability with the binding limit named."""
    pack = GeneratorEstimatorPack()
    asset = _asset()
    x, u, p = _state()
    x[2] = 800.0  # exhaust gas already above the 777.75 K limit
    cap = load_step_capability(pack, x, u, p, asset, DURATION_S, LoadDirection.UP)
    assert cap.step_w == 0.0
    assert cap.limited_by == "max_exhaust_temperature"


@pytest.mark.req("REQ-GEN-03")
def test_no_compressor_map_exists_for_a_reciprocating_engine() -> None:
    """The compressor-map clause is turbine-only: no surge margin anywhere."""
    pack = GeneratorEstimatorPack()
    outputs = pack.outputs(
        np.array([OMEGA_RATED, 2.0, 650.0, 645.0]),
        np.array([FUEL_75_W, LOAD_0_W, T_AMB]),
        pack.parameter_vector(),
    )
    assert "surge_margin" not in outputs
    assert not any("compressor" in name or "surge" in name for name in pack.curve_provenance())


@pytest.mark.req("REQ-GEN-03")
def test_every_characteristic_curve_states_its_source_and_scaling() -> None:
    """Every curve the pack ships names its source and flags scaled or generic data."""
    pack = GeneratorEstimatorPack()
    curves = pack.curve_provenance()
    assert set(curves) == {
        "willans_fuel_map",
        "exhaust_temperature_curve",
        "boost_pressure_curve",
    }
    for name, entry in curves.items():
        assert entry.source.strip(), f"{name}: a curve without a source is not shippable"
        assert isinstance(entry.scaled, bool)
    # Only measured-at-source data may claim scaled=False; this pack has none.
    assert all(entry.scaled for entry in curves.values()), (
        "every curve here is calibrated, scaled or generic and must be labelled so"
    )
