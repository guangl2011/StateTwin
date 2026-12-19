"""Sourced parameter table for the transformer estimator pack (I07-2, REQ-PCK-02).

Every parameter the estimator uses is declared here with its value, unit,
uncertainty and source. A blank or omitted source fails validation at pack
load time — the same policy as the battery and generator packs. This pack
repeats that small class instead of importing it: device packs stay
independent implementations, sharing nothing but the TwinPack interface.

Real public data used (retrieved from the cited document):

- IEEE Std C57.91-2011, "IEEE Guide for Loading Mineral-Oil-Immersed
  Transformers and Step-Voltage Regulators", section 7 and Table 4:
  the exponential thermal model — top-oil rise equation exponent n = 0.8
  (ONAN cooling) and winding hot-spot rise exponent m = 0.8 (ONAN) come
  from the guide. Only the exponents and the model form are taken from
  the standard; the rises and time constants below are IEC 60076-7
  nameplate values or stated assumptions.

- IEC 60076-7:2005, "Power transformers — Part 7: Loading guide for
  mineral-oil-immersed power transformers", section 4 and Table 3:
  reference thermal ratings for ONAN cooling — rated top-oil rise over
  ambient 55 K, rated winding hot-spot rise over top-oil 23 K, hot-spot
  limit 110 degC for a 65 K average-winding-rise design, and the top-oil
  limit 105 degC the guide's ageing discussion bounds.

- IEEE Std C57.91-2011 Table 4 also bounds the standard time constants:
  the guide's worked example uses a top-oil time constant of 90-3000 minutes
  depending on size; the 120-minute (7200 s) value below is a stated
  assumption for a 2.5 MVA distribution transformer, not a cited figure.

Values labelled "assumption" are placeholders with a stated reasoning; the
uncertainty band of every entry is an assumption, not a measurement. Each
stated uncertainty is one standard deviation in the parameter's own unit
(REQ-PCK-02).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

if TYPE_CHECKING:
    from statetwin.twinpacks.transformer.model import TransformerConfig

IEEE_C5791_SOURCE = (
    "IEEE Std C57.91-2011 section 7 and Table 4: exponential thermal model "
    "for ONAN cooling — top-oil exponent n = 0.8, winding hot-spot exponent "
    "m = 0.8"
)
IEC_600767_SOURCE = (
    "IEC 60076-7:2005 Table 3 reference thermal ratings for ONAN cooling: "
    "rated top-oil rise 55 K, rated winding hot-spot rise over top-oil 23 K, "
    "hot-spot limit 110 degC, top-oil limit 105 degC"
)


class SourcedParameter(Parameter):
    """A pack parameter whose uncertainty and source are mandatory and checked.

    The base `Parameter` already refuses an empty `source`; this subclass
    additionally refuses a whitespace-only citation and requires the
    uncertainty to be stated explicitly (silence is not a stated uncertainty;
    REQ-PCK-02).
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


PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "r": SourcedParameter(
        value=5.0,
        unit="1",
        uncertainty=0.5,
        source=(
            "assumption: ratio of load loss at rated current to no-load loss "
            "for a medium-sized oil-immersed distribution transformer, order "
            "of 5 (stray and copper losses dominate the core loss by roughly "
            "this factor); no public datasheet identified for the reference "
            "design. Replace with the manufacturer's loss report; the "
            "uncertainty band is assumed"
        ),
    ),
    "t_ambient_ref": SourcedParameter(
        value=298.15,
        unit="K",
        uncertainty=0.0,
        source="IEC 60076-7:2005 reference ambient of 25 degC, converted; taken as exact",
    ),
    "tau_o": SourcedParameter(
        value=7200.0,
        unit="s",
        uncertainty=3600.0,
        source=(
            "assumption: top-oil time constant of 120 min for a ~2.5 MVA "
            "ONAN distribution transformer; IEEE C57.91-2011 Table 4 bounds "
            "the class at 90-3000 min but states no value for this size. "
            "Replace with the manufacturer's thermal data sheet; the "
            "uncertainty band is assumed"
        ),
    ),
    "tau_w": SourcedParameter(
        value=300.0,
        unit="s",
        uncertainty=150.0,
        source=(
            "assumption: winding hot-spot time constant, order of 5 min per "
            "IEC 60076-7:2005 section 4.2's guidance for the winding node; "
            "the standard's worked example uses this order. The uncertainty "
            "band is assumed"
        ),
    ),
    "d_to_rated": SourcedParameter(
        value=55.0,
        unit="K",
        uncertainty=5.0,
        source=(
            "IEC 60076-7:2005 Table 3: rated top-oil rise over ambient, "
            "55 K for ONAN cooling; the band is assumed"
        ),
    ),
    "d_th_rated": SourcedParameter(
        value=23.0,
        unit="K",
        uncertainty=3.0,
        source=(
            "IEC 60076-7:2005 Table 3: rated winding hot-spot rise over "
            "top-oil, 23 K for a 65 K average-winding-rise design; the band "
            "is assumed"
        ),
    ),
    "n": SourcedParameter(
        value=0.8,
        unit="1",
        uncertainty=0.0,
        source=(IEEE_C5791_SOURCE + "; taken as exact for ONAN cooling"),
    ),
    "m": SourcedParameter(
        value=0.8,
        unit="1",
        uncertainty=0.0,
        source=(IEEE_C5791_SOURCE + "; taken as exact for ONAN cooling"),
    ),
    "k_rated_current": SourcedParameter(
        value=1.0,
        unit="1",
        uncertainty=0.0,
        source=(
            "definition: the per-unit current limit equals the rated current "
            "by nameplate; taken as exact"
        ),
    ),
}

# Parameter name -> TransformerConfig field holding the value.
_VALUE_FIELDS = {
    "t_ambient_ref": "t_ambient_ref",
}


def load_sourced_parameters(config: TransformerConfig) -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, valued from `config`.

    Provenance and uncertainty describe the defaults; a custom config changes
    the value, not where it came from. A table entry without a source raises
    here — pack construction calls this, so the failure is at load time.
    """
    return {
        name: SourcedParameter(
            value=float(getattr(config, _VALUE_FIELDS.get(name, name))),
            unit=entry.unit,
            uncertainty=entry.uncertainty,
            source=entry.source,
        )
        for name, entry in PARAMETER_TABLE.items()
    }
