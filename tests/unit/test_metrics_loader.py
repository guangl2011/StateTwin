"""Tests for the acceptance-target loader (I01-6, REQ-EVL-03)."""

from pathlib import Path

import pytest

from statetwin.evaluation import (
    InvalidMetricsError,
    UnknownPackError,
    load_acceptance_targets,
    parse_acceptance_targets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
METRICS_PATH = REPO_ROOT / "acceptance" / "metrics.yaml"


def write_metrics(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "metrics.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.req("REQ-EVL-03")
def test_loads_the_real_metrics_file():
    targets = load_acceptance_targets(METRICS_PATH)

    assert targets.version == 1
    bess = targets.targets_for_pack("bess")
    assert bess["cell_core_temperature_rmse_k"].max == 3.0
    assert bess["soc_rmse"].max == 0.15
    # The bess pack overrides the common coverage band (relaxed at G1,
    # owner-approved 2026-12-18).
    assert bess["interval_90_coverage"].min == 0.60
    assert bess["interval_90_coverage"].max == 0.95
    engine = targets.targets_for_pack("engine")
    assert engine["steady_state_voltage_deviation_ratio"].max == 0.025
    assert engine["load_step_frequency_recovery_time_s"].max == 5.0
    # Decision D-08 (I08-4), owner-approved as-is 2026-12-20.
    chiller = targets.targets_for_pack("chiller")
    assert chiller["energy_balance_closure_ratio"].max == 0.01
    assert chiller["cop_interval_widening_on_sensor_error"].min == 1.0
    assert chiller["cop_interval_degraded_half_width_ratio"].min == 0.01
    assert chiller["conditioned_residual_cop_relative_rmse"].max == 0.02
    assert chiller["condenser_fouling_factor_relative_error"].max == 0.10
    # Decision D-07 (I08-2), owner-approved as-is 2026-12-21.
    motor = targets.targets_for_pack("motor")
    assert motor["two_node_curve_fit_rmse_k"].max == 3.0
    assert motor["two_node_curve_fit_max_error_k"].max == 8.0
    assert motor["steady_state_winding_temperature_error_k"].max == 5.0
    assert motor["energy_balance_closure_ratio"].max == 0.01
    # The motor pack overrides the common coverage band from the start
    # (bess precedent, D-07).
    assert motor["interval_90_coverage"].min == 0.60
    assert motor["interval_90_coverage"].max == 0.95
    assert targets.common["interval_90_coverage"].min == 0.85
    assert targets.common["interval_90_coverage"].max == 0.95


@pytest.mark.req("REQ-EVL-03")
def test_unknown_top_level_key_raises(tmp_path):
    path = write_metrics(
        tmp_path,
        "version: 1\nstatus: provisional\nmystery: 1\npacks:\n  bess:\n    soc_rmse: {max: 0.03}\n",
    )
    with pytest.raises(InvalidMetricsError, match="mystery"):
        load_acceptance_targets(path)


@pytest.mark.req("REQ-EVL-03")
def test_unknown_key_in_a_metric_bound_raises(tmp_path):
    path = write_metrics(
        tmp_path,
        "version: 1\npacks:\n  bess:\n    soc_rmse: {max: 0.03, unit: ratio}\n",
    )
    with pytest.raises(InvalidMetricsError, match="unit"):
        load_acceptance_targets(path)


@pytest.mark.req("REQ-EVL-03")
def test_request_for_a_pack_without_targets_raises(tmp_path):
    path = write_metrics(
        tmp_path,
        "version: 1\npacks:\n  bess:\n    soc_rmse: {max: 0.03}\n",
    )
    targets = load_acceptance_targets(path)
    with pytest.raises(UnknownPackError, match="chiller"):
        targets.targets_for_pack("chiller")


@pytest.mark.req("REQ-EVL-03")
def test_request_for_a_pack_absent_from_the_real_file_raises():
    targets = load_acceptance_targets(METRICS_PATH)
    with pytest.raises(UnknownPackError, match="furnace"):
        targets.targets_for_pack("furnace")


@pytest.mark.req("REQ-EVL-03")
def test_malformed_metric_value_raises(tmp_path):
    path = write_metrics(
        tmp_path,
        'version: 1\npacks:\n  bess:\n    soc_rmse: {max: "three"}\n',
    )
    with pytest.raises(InvalidMetricsError, match="soc_rmse"):
        load_acceptance_targets(path)


@pytest.mark.req("REQ-EVL-03")
def test_metric_bound_without_min_or_max_raises(tmp_path):
    path = write_metrics(tmp_path, "version: 1\npacks:\n  bess:\n    soc_rmse: {}\n")
    with pytest.raises(InvalidMetricsError, match="soc_rmse"):
        load_acceptance_targets(path)


@pytest.mark.req("REQ-EVL-03")
def test_missing_metrics_file_raises(tmp_path):
    with pytest.raises(InvalidMetricsError, match="metrics.yaml"):
        load_acceptance_targets(tmp_path / "metrics.yaml")


@pytest.mark.req("REQ-EVL-03")
def test_parse_accepts_no_targets_written_in_code():
    # A target file without the packs this loader has never heard of must still
    # load: metric and pack names come from the file, never from code.
    targets = parse_acceptance_targets(
        {"version": 2, "packs": {"chiller": {"cop_rmse": {"max": 0.1}}}}
    )
    assert targets.targets_for_pack("chiller")["cop_rmse"].max == 0.1
