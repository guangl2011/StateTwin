"""Parameter table checks for the chiller estimator pack (I08-4, REQ-PCK-02).

Every parameter must carry a source; the cited catalog numbers must agree
with the I08-3 simulator's cited values (the two implementations share
nameplate numbers, never model code), and the D-08 acceptance bounds must
come from acceptance/metrics.yaml — never hard-coded.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.sandbox.plants.chiller import ChillerPlant
from statetwin.twinpacks.chiller import ChillerEstimatorPack
from statetwin.twinpacks.chiller.parameters import (
    calibrate_part_load_efficiency_loss,
    steady_state_cop,
)

METRICS = Path(__file__).parents[2] / "acceptance" / "metrics.yaml"

# Carrier 30XW-V catalog, preliminary performance data (the plant's cited
# citation record): model 30XW-V160 at the AHRI rating conditions.
IPLV_PUBLISHED = 9.61
PHI_WEIGHTS = ((1.0, 0.01), (0.75, 0.42), (0.5, 0.45), (0.25, 0.12))
CW_IN_AT = {1.0: 302.55, 0.75: 297.15, 0.5: 291.45, 0.25: 291.45}


@pytest.fixture(name="pack")
def _pack() -> ChillerEstimatorPack:
    return ChillerEstimatorPack()


@pytest.mark.req("REQ-PCK-02")
def test_every_parameter_carries_a_source(pack: ChillerEstimatorPack) -> None:
    """No blank, whitespace or placeholder-only sources (REQ-PCK-02)."""
    for name, parameter in pack.parameters().items():
        assert parameter.source.strip(), f"{name}: source is blank"
        assert parameter.uncertainty >= 0.0, f"{name}: uncertainty must be non-negative"


@pytest.mark.req("REQ-PCK-02")
def test_the_nameplate_numbers_agree_with_the_plant(pack: ChillerEstimatorPack) -> None:
    """The two implementations share the cited catalog numbers and the
    values derived from them through the stated design approaches — never
    model code. The part-load efficiency loss is deliberately NOT compared:
    each side fits it independently to the published IPLV."""
    plant = ChillerPlant()
    parameters = pack.parameters()
    checks: dict[str, float] = {
        "rated_capacity_w": plant.rated_capacity_w,
        "rated_cop": 5.67,
        "chilled_water_setpoint_k": 279.85,
        "condenser_water_inlet_rating_k": 302.55,
        "rating_rise_k": 5.6,
        "ua_evaporator": plant.rated_capacity_w / 3.0,
        "ua_condenser": plant.rated_condenser_load_w / 4.0,
        "eta_full": plant.full_load_second_law_efficiency,
        "chilled_water_capacity_rate": plant.rated_capacity_w / 5.6,
        "condenser_water_capacity_rate": plant.rated_condenser_load_w / 5.6,
    }
    for name, expected in checks.items():
        assert parameters[name].value == pytest.approx(expected, rel=1e-12), (
            f"{name} disagrees with the plant's cited nameplate numbers"
        )


@pytest.mark.req("REQ-PCK-02")
def test_the_pinned_sigma_reproduces_the_published_iplv(pack: ChillerEstimatorPack) -> None:
    """The one fitted number: the declared part-load efficiency loss is the
    value the pack's own calibration fit returns, and the fit reproduces
    the published IPLV through the AHRI 551/591 part-load weights."""
    sigma = pack.parameters()["part_load_efficiency_loss"].value
    assert sigma == pytest.approx(calibrate_part_load_efficiency_loss(), rel=1e-9)
    p = pack.parameters()
    iplv = sum(
        weight * steady_state_cop(load_fraction, CW_IN_AT[load_fraction], p)
        for load_fraction, weight in PHI_WEIGHTS
    )
    assert iplv == pytest.approx(IPLV_PUBLISHED, rel=1e-4)


@pytest.mark.req("REQ-PCK-04")
def test_the_d08_bounds_come_from_the_metrics_file(pack: ChillerEstimatorPack) -> None:
    """The pack's targets are read live from acceptance/metrics.yaml; the
    two readers cannot drift."""
    live = load_acceptance_targets(METRICS)
    chiller = live.packs["chiller"]
    targets = pack.targets()
    assert targets.energy_balance_closure_max == chiller["energy_balance_closure_ratio"].max
    assert targets.cop_interval_widening_min == chiller["cop_interval_widening_on_sensor_error"].min
    assert (
        targets.cop_interval_degraded_half_width_min
        == chiller["cop_interval_degraded_half_width_ratio"].min
    )
    assert (
        targets.conditioned_residual_cop_relative_rmse_max
        == chiller["conditioned_residual_cop_relative_rmse"].max
    )
    assert (
        targets.condenser_fouling_factor_relative_error_max
        == chiller["condenser_fouling_factor_relative_error"].max
    )


@pytest.mark.req("REQ-PCK-04")
def test_the_targets_loader_fails_loudly_without_the_metrics_section(tmp_path: Path) -> None:
    """A missing or malformed packs.chiller section is an error, not a
    stale number (the closed-bound policy the shared loader uses)."""
    import yaml  # noqa: PLC0415

    raw = yaml.safe_load(METRICS.read_text(encoding="utf-8"))
    del raw["packs"]["chiller"]
    broken = tmp_path / "metrics.yaml"
    broken.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="packs.chiller"):
        ChillerEstimatorPack(targets_path=broken)
