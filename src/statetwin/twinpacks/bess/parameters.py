"""Sourced parameter table for the battery estimator pack (I03-3, spec 5.1).

Every parameter the estimator uses is declared here with its value, unit,
uncertainty and source (REQ-PCK-02). A parameter entry without a source
fails validation — a blank or omitted source raises when the entry is
built, and building the pack reloads the table, so an unsourced entry is
rejected at load time, not at review time.

The values are the I03-2 estimator pack's existing defaults, unchanged
(BUILD_INSTRUCTIONS 6.3: nothing invented here). Sources say which kind
they are: "I03-2 nameplate" for data the estimator shares with the
simulator, "I03-2 estimator assumption" for placeholders the I03-2 code
stated as assumptions. Each stated uncertainty is one standard deviation
in the parameter's own unit; where the band is itself an assumption, the
source says so. No uncertainty here is a measurement.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

if TYPE_CHECKING:
    from collections.abc import Mapping

    from statetwin.twinpacks.bess.model import BatteryConfig


class SourcedParameter(Parameter):
    """A pack parameter whose uncertainty and source are mandatory and checked.

    The base `Parameter` already refuses an empty `source`; this subclass
    additionally refuses a whitespace-only citation, requires the
    uncertainty to be stated (no default: silence is not a stated
    uncertainty) and rejects a negative one, because the stated form is one
    standard deviation (REQ-PCK-02).
    """

    uncertainty: float = Field(ge=0.0)

    # Default blank so an omitted source reaches the provenance validator and
    # fails with the REQ-PCK-02 message instead of a bare "field required".
    source: str = ""

    @field_validator("source")
    @classmethod
    def _cited(cls, source: str) -> str:
        if not source.strip():
            raise ValueError("source must be a citation or provenance note (REQ-PCK-02)")
        return source


# The pack's parameters, valued at the I03-2 defaults (see module docstring).
PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "capacity": SourcedParameter(
        value=360000.0,
        unit="A*s/1",
        uncertainty=0.0,
        source=(
            "I03-2 nameplate: 100 Ah nominal LFP prismatic cell, shared with the "
            "I03-1 simulator; nameplate values are taken as exact"
        ),
    ),
    "r0": SourcedParameter(
        value=0.00025,
        unit="V/A",
        uncertainty=0.0001,
        source=(
            "I03-2 estimator assumption: ~0.25 mOhm at 1C for a 100 Ah LFP cell; "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "r1": SourcedParameter(
        value=0.00125,
        unit="V/A",
        uncertainty=0.0005,
        source=(
            "I03-2 estimator assumption: ~1.25 mOhm charge-transfer resistance; "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "c1": SourcedParameter(
        value=8000.0,
        unit="A*s/V",
        uncertainty=4000.0,
        source=(
            "I03-2 estimator assumption: polarisation time constant R1*C1 ~ 10 s; "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "c_core": SourcedParameter(
        value=2000.0,
        unit="J/K",
        uncertainty=1000.0,
        source=(
            "I03-2 estimator assumption: ~2 kg active mass at ~1000 J/(kg*K); "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "c_surface": SourcedParameter(
        value=400.0,
        unit="J/K",
        uncertainty=200.0,
        source=(
            "I03-2 estimator assumption: can and casing, ~0.4 kg equivalent; "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "rcs": SourcedParameter(
        value=0.5,
        unit="K/W",
        uncertainty=0.25,
        source=(
            "I03-2 estimator assumption: core-to-surface conductance ~2 W/K "
            "reciprocal; the uncertainty band is assumed, not measured"
        ),
    ),
    "rsa": SourcedParameter(
        value=2.0,
        unit="K/W",
        uncertainty=1.0,
        source=(
            "I03-2 estimator assumption: free convection from the can, ~0.5 W/K "
            "reciprocal; the uncertainty band is assumed, not measured"
        ),
    ),
    "ocv_mid": SourcedParameter(
        value=3.3,
        unit="V",
        uncertainty=0.1,
        source=(
            "I03-2 estimator assumption: 3.3 V at SOC 0.5, 25 degC, on the LFP "
            "plateau; the uncertainty band is assumed, not measured"
        ),
    ),
    "d_ocv_d_soc": SourcedParameter(
        value=0.6,
        unit="V",
        uncertainty=0.1,
        source=(
            "I03-2 estimator assumption: ~0.6 V total swing across SOC at 25 degC; "
            "the uncertainty band is assumed, not measured"
        ),
    ),
    "d_ocv_d_t": SourcedParameter(
        value=-0.0003,
        unit="V/K",
        uncertainty=0.0001,
        source=(
            "I03-2 estimator assumption: -0.3 mV/K, order of the LFP temperature "
            "coefficient; the uncertainty band is assumed, not measured"
        ),
    ),
    "t_ref": SourcedParameter(
        value=298.15,
        unit="K",
        uncertainty=0.0,
        source=(
            "I03-2 estimator convention: 25 degC reference for the OCV "
            "linearisation; a modelling choice, not a measurement"
        ),
    ),
}

# Parameter name -> BatteryConfig field holding the value.
_VALUE_FIELD = {"capacity": "capacity_as"}


def load_sourced_parameters(
    config: BatteryConfig, table: Mapping[str, SourcedParameter] | None = None
) -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, valued from `config`.

    Provenance and uncertainty describe the I03-2 defaults; a custom config
    changes the value, not where it came from. A table entry without a
    source raises here — pack construction calls this, so the failure is at
    load time (REQ-PCK-02). `table` is for a cell with sources of its own.
    """
    return {
        name: SourcedParameter(
            value=getattr(config, _VALUE_FIELD.get(name, name)),
            unit=entry.unit,
            uncertainty=entry.uncertainty,
            source=entry.source,
        )
        for name, entry in (PARAMETER_TABLE if table is None else table).items()
    }
