"""Unit checks of the motor pack's sourced parameter table and targets (I08-2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from statetwin.evaluation.metrics import load_acceptance_targets
from statetwin.twinpacks.motor import MotorEstimatorPack, load_sourced_parameters
from statetwin.twinpacks.motor.parameters import FIT_PROTOCOL_CITATION, PARAMETER_ORDER
from statetwin.twinpacks.motor.targets import load_pack_targets

ROOT = Path(__file__).resolve().parents[2]


def test_every_parameter_is_sourced() -> None:
    for name, parameter in load_sourced_parameters().items():
        assert parameter.source.strip(), f"{name}: every parameter needs a source"
        assert parameter.uncertainty >= 0.0, f"{name}: uncertainty must be stated"


@pytest.mark.req("REQ-PCK-02")
def test_fitted_parameters_name_the_protocol() -> None:
    """The four fitted constants carry the D-07 protocol as provenance."""
    protocol = FIT_PROTOCOL_CITATION
    for name in ("c_winding", "c_frame", "r_winding_frame", "r_frame_ambient"):
        assert name in PARAMETER_ORDER
        source = load_sourced_parameters()[name].source
        assert "fitted" in source.lower(), f"{name}: a fitted constant must say so"
        assert "D-07" in source and "D-07" in protocol


def test_parameter_vector_follows_the_documented_order() -> None:
    pack = MotorEstimatorPack()
    vector = pack.parameter_vector()
    assert vector.shape == (len(PARAMETER_ORDER),)
    parameters = pack.parameters()
    assert [p.value for p in (parameters[n] for n in PARAMETER_ORDER)] == [float(v) for v in vector]


@pytest.mark.req("REQ-EVL-03")
def test_pack_targets_match_the_shared_loader() -> None:
    """The pack's parsed D-07 bounds and the shared loader's cannot drift."""
    pack_targets = load_pack_targets()
    live = load_acceptance_targets(ROOT / "acceptance" / "metrics.yaml")
    section = {t.name: t for t in live.targets_for_pack("motor").values()}

    assert pack_targets.curve_fit_rmse_max == section["two_node_curve_fit_rmse_k"].max
    assert pack_targets.curve_fit_max_error_max == section["two_node_curve_fit_max_error_k"].max
    assert (
        pack_targets.steady_state_winding_temperature_error_max_k
        == section["steady_state_winding_temperature_error_k"].max
    )
    assert (
        pack_targets.energy_balance_closure_ratio_max == section["energy_balance_closure_ratio"].max
    )


def test_pack_reads_the_same_targets_at_construction() -> None:
    assert MotorEstimatorPack().targets() == load_pack_targets()
