"""Physics tests for the chiller estimator pack (I08-4).

The estimator runs against the merged I08-3 chiller plant
(`statetwin.sandbox.plants.chiller`) the way the D-08 analysis did: the
pack's own equations (independently written — AGENTS.md rule 4) consume
only what a sensor or the scenario publishes, and the pack is judged by
the owner-approved D-08 gates read live from acceptance/metrics.yaml.

Every scoring run here uses dt = 10 s: the plant's 60 s default sits on
an Euler stability edge (D-08), and per-step COP oscillates there.

Measured anchors from this file's own runs (evidence level E1, AGENTS.md
rule 11 — never real-world accuracy): with the tracker's declared process
noise, the condenser fouling resistance is recovered within ~0.5 %
(near-asymptote), ~2 % (mid-life, accelerated), and ~0.5 % (natural rate,
90 days, nominal sensor noise); the conditioned COP residual stays below
1 % RMSE on clean and fouled runs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pytest

from statetwin.sandbox.plants.chiller import ChillerPlant
from statetwin.twinpacks.chiller import (
    DEGRADED_FLOW_RELATIVE_STD,
    DEGRADED_PROBE_STD_K,
    ChillerEstimatorPack,
)

DT = 10.0
AHRI_BLOCK_STEPS = 2160  # one 6 h hold per AHRI part-load point at dt = 10 s

# The AHRI 551/591 rating schedule the plant cites: four load fractions,
# condenser entering water 29.4 / 23.8 / 18.3 / 18.3 degC, flows constant.
AHRI_POINTS: tuple[tuple[float, float], ...] = (
    (1.0, 302.55),
    (0.75, 297.15),
    (0.5, 291.45),
    (0.25, 291.45),
)

# Nominal sensor noise for the scored runs: the pack's declared nominal
# sensor uncertainties (flow and power relative, water probes in K).
NOMINAL_NOISE = (0.01, 0.005, 0.25, 0.25, 0.25)


@pytest.fixture(name="pack")
def _pack() -> ChillerEstimatorPack:
    return ChillerEstimatorPack()


@dataclass
class RunFrames:
    """What one scored run recorded: measurements, truth, energy accounts."""

    u: list[tuple[float, float, float, float, float]] = field(default_factory=list)
    cop_truth: list[float] = field(default_factory=list)
    rho_truth: list[float] = field(default_factory=list)  # area-normalised, K/W
    q_ev: list[float] = field(default_factory=list)
    w: list[float] = field(default_factory=list)
    q_cw_water_side: list[float] = field(default_factory=list)


def _run(
    pack: ChillerEstimatorPack,
    *,
    scenario: str,
    days: float,
    growth_scale: float = 1.0,
    noise: tuple[float, float, float, float, float] | None = None,
    seed: int = 0,
    dt: float = DT,
) -> RunFrames:
    """Drive the merged plant and record what the pack's sensors would see.

    Scenario "ahri" cycles the four AHRI part-load points, 6 h each;
    scenario "steady" holds full load at the 29.4 degC rating temperature.
    """
    plant = ChillerPlant()
    plant.reset(np.random.default_rng(0))
    frames = RunFrames()
    rng = np.random.default_rng(seed)
    steps = int(days * 86400.0 / dt)
    for i in range(steps):
        if scenario == "ahri":
            load_fraction, cw_in_k = AHRI_POINTS[int((i * dt) // (AHRI_BLOCK_STEPS * dt)) % 4]
        else:
            load_fraction, cw_in_k = 1.0, 302.55
        plant.step(
            {
                "cooling_load": load_fraction * plant.rated_capacity_w,
                "condenser_water_inlet_temperature": cw_in_k,
                "fouling_growth_scale": growth_scale,
            },
            dt,
        )
        truth = plant.state()
        u = (
            truth["cooling_capacity"],
            truth["compressor_power"],
            truth["chilled_water_outlet_temperature"],
            cw_in_k,
            truth["condenser_water_outlet_temperature"],
        )
        if noise is not None:
            sigma_flow, sigma_power, *probe_sigmas = noise
            u = (
                u[0] * (1.0 + sigma_flow * rng.standard_normal()),
                u[1] * (1.0 + sigma_power * rng.standard_normal()),
                u[2] + probe_sigmas[0] * rng.standard_normal(),
                u[3] + probe_sigmas[1] * rng.standard_normal(),
                u[4] + probe_sigmas[2] * rng.standard_normal(),
            )
        frames.u.append(u)
        frames.cop_truth.append(truth["cop"])
        frames.rho_truth.append(truth["fouling_factor_condenser"] / _condenser_area(plant))
        frames.q_ev.append(truth["cooling_capacity"])
        frames.w.append(truth["compressor_power"])
        frames.q_cw_water_side.append(
            pack.condenser_water_heat(u[3], u[4], pack.parameter_vector())
        )
    return frames


def _condenser_area(plant: ChillerPlant) -> float:
    """The stated design area both sides derive (rated rejection / 15 kW/m2)."""
    return plant.rated_condenser_load_w / 15_000.0


def _block_rmse(relative_errors: list[float], block: int = 360) -> float:
    """RMSE over hour-block means (dt = 10 s): noise averages, bias stays."""
    means = [
        sum(relative_errors[i : i + block]) / len(relative_errors[i : i + block])
        for i in range(0, len(relative_errors), block)
    ]
    return math.sqrt(sum(m * m for m in means) / len(means))


def _steady_ahri_u(pack: ChillerEstimatorPack) -> list[tuple[float, float, float, float, float]]:
    """One measurement per AHRI point, after a 3 h hold to steady state."""
    plant = ChillerPlant()
    plant.reset(np.random.default_rng(0))
    frames: list[tuple[float, float, float, float, float]] = []
    for load_fraction, cw_in_k in AHRI_POINTS:
        for _ in range(1080):
            plant.step(
                {
                    "cooling_load": load_fraction * plant.rated_capacity_w,
                    "condenser_water_inlet_temperature": cw_in_k,
                },
                DT,
            )
        truth = plant.state()
        frames.append(
            (
                truth["cooling_capacity"],
                truth["compressor_power"],
                truth["chilled_water_outlet_temperature"],
                cw_in_k,
                truth["condenser_water_outlet_temperature"],
            )
        )
    return frames


# ---------------------------------------------------------------------------
# REQ-CHL-01: the cooling energy balance closes, and sensor errors widen
# the stated COP range.
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-CHL-01", "REQ-PCK-05")
def test_energy_balance_closes_over_the_standard_test_cycle(pack: ChillerEstimatorPack) -> None:
    """The pack's published accounts satisfy Q_cd = Q_ev + W exactly, and
    the condenser water-side account closes against it over the AHRI cycle."""
    frames = _run(pack, scenario="ahri", days=1.0, noise=NOMINAL_NOISE, seed=1)
    p = pack.parameter_vector()
    energy_rejection = 0.0
    energy_water_side = 0.0
    for u, q_ev_truth, w_truth, q_cw in zip(
        frames.u, frames.q_ev, frames.w, frames.q_cw_water_side, strict=False
    ):
        published = pack.outputs([0.0], list(u), p)
        q_cd = published["heat_rejection"]
        assert (
            abs(q_cd - (published["cooling_capacity"] + published["compressor_power"]))
            <= 1e-6 * q_cd
        ), "the pack's own ledger must close exactly"
        del q_ev_truth, w_truth
        energy_rejection += q_cd * DT
        energy_water_side += q_cw * DT
    closure = abs(energy_rejection - energy_water_side) / energy_rejection
    gate = pack.targets().energy_balance_closure_max
    assert closure <= gate, f"closure {closure:.3e} exceeds the D-08 gate {gate}"


@pytest.mark.req("REQ-CHL-01")
def test_degraded_sensors_widen_the_cop_interval_at_every_ahri_point(
    pack: ChillerEstimatorPack,
) -> None:
    """With the declared sensor uncertainties inflated to the D-08 degraded
    scale (+2 % flow, +0.5 K probes), the 90 % COP interval widens at every
    scored operating point — never narrows."""
    gate = pack.targets().cop_interval_widening_min
    for u in _steady_ahri_u(pack):
        _, nominal = pack.cop_interval(list(u), degraded=False)
        _, degraded = pack.cop_interval(list(u), degraded=True)
        assert degraded > nominal, "degraded sensors must widen, not merely equal, the interval"
        assert degraded / nominal >= gate


@pytest.mark.req("REQ-CHL-01")
def test_degraded_cop_interval_half_width_reaches_the_declared_floor(
    pack: ChillerEstimatorPack,
) -> None:
    """The degraded 90 % COP interval must be at least 1 % relative
    half-width — the smallest range that still covers the propagated
    sensor sensitivity (D-08 measured anchor: 0.42 % point-COP shift)."""
    gate = pack.targets().cop_interval_degraded_half_width_min
    for u in _steady_ahri_u(pack):
        _, degraded = pack.cop_interval(list(u), degraded=True)
        assert degraded >= gate, f"half-width {degraded:.4f} below the D-08 floor {gate}"
    # and the widening actually comes from the declared flow and probe terms
    assert DEGRADED_FLOW_RELATIVE_STD > 0.01 or DEGRADED_PROBE_STD_K > 0.25


# ---------------------------------------------------------------------------
# REQ-CHL-02: the residual separates changed operating conditions from
# lower performance.
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-CHL-02")
def test_conditioned_cop_residual_stays_in_the_clean_machine_bound(
    pack: ChillerEstimatorPack,
) -> None:
    """On a clean AHRI-schedule run with nominal sensor noise, the pack's
    COP residual against truth (efficiency curve pinned, health state
    active) stays inside the D-08 bound."""
    frames = _run(pack, scenario="ahri", days=2.0, noise=NOMINAL_NOISE, seed=2)
    tracker = pack.fouling_tracker()
    residuals: list[float] = []
    for u, cop_truth in zip(frames.u, frames.cop_truth, strict=False):
        tracker.update(list(u), DT)
        if cop_truth > 0.0:
            residuals.append(abs(tracker.model_cop(list(u)) - cop_truth) / cop_truth)
    rmse = _block_rmse(residuals)
    gate = pack.targets().conditioned_residual_cop_relative_rmse_max
    assert rmse <= gate, f"clean conditioned residual {rmse:.4f} exceeds the D-08 gate {gate}"


@pytest.mark.req("REQ-CHL-02")
def test_conditioned_cop_residual_on_a_fouled_run(pack: ChillerEstimatorPack) -> None:
    """With condenser fouling driven to its asymptote (accelerated), the
    pinned curve does NOT swallow the degradation: the residual stays
    inside the bound while the health state carries the fouling."""
    frames = _run(pack, scenario="steady", days=6.0, growth_scale=60.0, noise=NOMINAL_NOISE, seed=3)
    tracker = pack.fouling_tracker()
    residuals: list[float] = []
    for u, cop_truth in zip(frames.u, frames.cop_truth, strict=False):
        tracker.update(list(u), DT)
        if cop_truth > 0.0:
            residuals.append(abs(tracker.model_cop(list(u)) - cop_truth) / cop_truth)
    rmse = _block_rmse(residuals)
    gate = pack.targets().conditioned_residual_cop_relative_rmse_max
    assert rmse <= gate, f"fouled conditioned residual {rmse:.4f} exceeds the D-08 gate {gate}"


@pytest.mark.req("REQ-CHL-02")
def test_fouling_tracker_recovers_truth_near_the_asymptote(pack: ChillerEstimatorPack) -> None:
    """The recursive tracker's converged estimate tracks truth within the
    D-08 bound on near-asymptote scenarios — accelerated (60x, 6 days) and
    mid-life (10x, 4 days)."""
    gate = pack.targets().condenser_fouling_factor_relative_error_max
    for label, days, growth in (("near-asymptote", 6.0, 60.0), ("mid-life", 4.0, 10.0)):
        frames = _run(pack, scenario="steady", days=days, growth_scale=growth)
        tracker = pack.fouling_tracker()
        for u in frames.u:
            tracker.update(list(u), DT)
        errors = [
            abs(rho - truth) / truth
            for rho, truth in zip(
                tracker.rho_series[-AHRI_BLOCK_STEPS:],
                frames.rho_truth[-AHRI_BLOCK_STEPS:],
                strict=False,
            )
            if truth > 1e-9
        ]
        assert errors, f"{label}: the tracker never updated"
        worst = max(errors)
        assert worst <= gate, f"{label}: fouling error {worst:.3f} exceeds the D-08 gate {gate}"


@pytest.mark.req("REQ-CHL-02")
def test_fouling_tracker_tracks_the_natural_rate_over_90_days(
    pack: ChillerEstimatorPack,
) -> None:
    """The static-fit failure mode (a single fitted R_f lagged 41 % on the
    natural-rate 90-day run) must not recur: the recursive tracker follows
    the natural drift with nominal sensor noise."""
    frames = _run(pack, scenario="steady", days=90.0, noise=NOMINAL_NOISE, seed=4)
    tracker = pack.fouling_tracker()
    for u in frames.u:
        tracker.update(list(u), DT)
    errors = [
        abs(rho - truth) / truth
        for rho, truth in zip(
            tracker.rho_series[-AHRI_BLOCK_STEPS:],
            frames.rho_truth[-AHRI_BLOCK_STEPS:],
            strict=False,
        )
        if truth > 1e-9
    ]
    gate = pack.targets().condenser_fouling_factor_relative_error_max
    assert max(errors) <= gate, (
        f"natural-rate fouling error {max(errors):.3f} exceeds the gate {gate}"
    )


@pytest.mark.req("REQ-CHL-02")
def test_the_tracker_holds_below_its_declared_load_floor(pack: ChillerEstimatorPack) -> None:
    """Below the declared minimum load fraction the inversion is noise
    dominated; the tracker holds its estimate instead of guessing."""
    tracker = pack.fouling_tracker()
    u_full = [566_600.0, 100_000.0, 279.85, 302.55, 308.15]
    tracker.update(u_full, DT)
    rho = tracker.rho
    tiny = [0.05 * 566_600.0, 30_000.0, 279.85, 302.55, 307.0]
    tracker.update(tiny, DT)
    assert tracker.rho == rho, "the tracker must hold below its declared load floor"


@pytest.mark.req("REQ-CHL-02")
def test_the_efficiency_curve_is_pinned_not_refit(pack: ChillerEstimatorPack) -> None:
    """The design decision behind REQ-CHL-02 (D-08): a free curve hides
    fouling. The pack calibrates eta_full and sigma once from the published
    rating data and never refits them; the tracker owns the only free
    health state."""
    parameters = pack.parameters()
    for name in ("eta_full", "part_load_efficiency_loss"):
        assert parameters[name].source, f"{name} must carry its calibration provenance"
        assert (
            "pinned" in parameters[name].source.lower()
            or "never refit" in parameters[name].source.lower()
        )
    # Two packs built at different times carry identical pinned values.
    other = ChillerEstimatorPack()
    assert pack.parameter_vector()[11] == other.parameter_vector()[11]
    assert pack.parameter_vector()[10] == other.parameter_vector()[10]


@pytest.mark.req("REQ-CHL-01")
def test_the_model_cop_respects_the_second_law(pack: ChillerEstimatorPack) -> None:
    """The pinned second-law efficiency is at most 1, so the model COP
    never exceeds the Carnot COP between the estimated saturation
    temperatures."""
    frames = _run(pack, scenario="ahri", days=0.5)
    tracker = pack.fouling_tracker()
    for u in frames.u:
        tracker.update(list(u), DT)
        cop_model = tracker.model_cop(list(u))
        cop_carnot = tracker.carnot_cop(list(u))
        assert 0.0 <= cop_model <= cop_carnot + 1e-9
        assert tracker.efficiency_used(list(u)) <= 1.0 + 1e-12
