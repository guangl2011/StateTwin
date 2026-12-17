"""Sourced-parameter validation for the battery estimator pack (I03-3).

REQ-PCK-02: every parameter records its value, unit, uncertainty and source,
and a parameter entry without a source fails validation — at pack load time,
not at review time. Invalid-input cases follow the TDD rule: each test here
failed before `twinpacks/bess/parameters.py` existed.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack
from statetwin.twinpacks.bess import parameters as bess_parameters
from statetwin.twinpacks.bess.parameters import SourcedParameter


@pytest.mark.req("REQ-PCK-02")
def test_a_parameter_entry_without_a_source_fails_validation() -> None:
    """Omitting the source raises; a parameter is never silently unsourced."""
    with pytest.raises(ValidationError, match="REQ-PCK-02"):
        SourcedParameter(value=1.0, unit="J/K", uncertainty=0.1)


@pytest.mark.req("REQ-PCK-02")
def test_a_parameter_entry_with_a_blank_source_fails_validation() -> None:
    """Whitespace-only provenance is as unsourced as none at all."""
    with pytest.raises(ValidationError, match="REQ-PCK-02"):
        SourcedParameter(value=1.0, unit="J/K", uncertainty=0.1, source="   ")


@pytest.mark.req("REQ-PCK-02")
def test_a_parameter_entry_with_negative_uncertainty_fails_validation() -> None:
    """Uncertainty is one standard deviation; a negative one is meaningless."""
    with pytest.raises(ValidationError, match="uncertainty"):
        SourcedParameter(value=1.0, unit="J/K", uncertainty=-1.0, source="I03-2 nameplate")


@pytest.mark.req("REQ-PCK-02")
def test_a_parameter_entry_must_state_its_uncertainty() -> None:
    """Uncertainty has no default: it must be stated, even when it is zero."""
    with pytest.raises(ValidationError, match="uncertainty"):
        SourcedParameter(value=1.0, unit="J/K", source="I03-2 nameplate")


@pytest.mark.req("REQ-PCK-02")
def test_every_battery_parameter_carries_value_unit_uncertainty_and_source() -> None:
    """The pack's whole parameter map satisfies REQ-PCK-02, including t_ref."""
    parameters = BatteryEstimatorPack().parameters()
    assert parameters, "a pack with no parameters cannot be checked against REQ-PCK-02"
    for name, parameter in parameters.items():
        assert isinstance(parameter, SourcedParameter), f"{name}: unsourced entry type"
        assert parameter.source.strip(), f"{name}: every parameter needs a source"
        assert parameter.uncertainty >= 0.0, f"{name}: uncertainty must be non-negative"
        assert parameter.unit, f"{name}: every parameter needs a unit"


@pytest.mark.req("REQ-PCK-02")
def test_the_pack_rejects_an_unsourced_entry_at_load_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Building the pack runs the sourced validation: a broken table entry
    without a source makes construction fail, not later use."""
    broken = {
        name: entry.model_copy(update={"source": ""}) if name == "r0" else entry
        for name, entry in bess_parameters.PARAMETER_TABLE.items()
    }
    monkeypatch.setattr(bess_parameters, "PARAMETER_TABLE", broken)
    with pytest.raises(ValidationError, match="REQ-PCK-02"):
        BatteryEstimatorPack()


@pytest.mark.req("REQ-PCK-02")
def test_the_sourced_table_covers_the_whole_parameter_vector() -> None:
    """Every parameter the pack uses is in the table — no hidden constants.

    t_ref sits in the parameter vector but was missing from the I03-2
    parameter map; a parameter the table does not describe is unsourced by
    omission.
    """
    pack = BatteryEstimatorPack()
    table_names = set(bess_parameters.PARAMETER_TABLE)
    assert table_names == set(pack.parameters()), (
        "table and pack.parameters() must describe the same parameters"
    )
    assert len(pack.parameters()) == len(pack.parameter_vector()), (
        "every slot in the parameter vector needs a sourced entry"
    )


def test_the_sourced_table_matches_the_pack_defaults() -> None:
    """Regression: table values never drift from BatteryConfig defaults."""
    config = BatteryConfig()
    for name, entry in bess_parameters.PARAMETER_TABLE.items():
        config_value = getattr(config, "capacity_as" if name == "capacity" else name)
        assert entry.value == config_value, f"{name}: table drifted from the config"
