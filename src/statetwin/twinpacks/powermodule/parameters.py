"""Sourced parameter table for the power-module estimator pack (I07-4, REQ-PCK-02).

Every parameter the estimator uses is declared here with its value, unit,
uncertainty and source. This pack repeats the transformer pack's small
`SourcedParameter` class instead of importing it: device packs stay
independent implementations, sharing nothing but the TwinPack interface
(AGENTS.md rule 4). A blank or omitted source fails validation at pack
load time.

Datasheet revision — read this first
------------------------------------

The table cites the **Infineon FF450R12ME4_B11 EconoDUAL 3 datasheet,
Revision 1.10 (2025-07-02)** — the same revision the I07-3 simulator
(`src/statetwin/sandbox/plants/power_module.py`) cites, so every quantity
the two implementations share reads from one revision. The D-05 decision
comments in `acceptance/metrics.yaml` cite datasheet v2.00; the values
agree (RthJC 0.066 K/W per IGBT, Tvj,op 150 degC), and the metrics file
itself records the reconciliation.

Real public data used (retrieved from the cited document), part
"IGBT, Inverter":

- section 2, Table 4 "Characteristic values", Typ column, at IC = 450 A,
  VGE = 15 V, Tvj = 25 / 125 / 150 degC: VCE,sat = 1.75 / 2.00 / 2.05 V;
  at VCC = 600 V, Lsigma = 35 nH, RG(on) = 1.3 Ohm: Eon = 15 / 26 /
  28.5 mJ, Eoff = 38 / 55.5 / 61.5 mJ; RthJC per IGBT = 0.066 K/W;
- section 3, Table 3 "Maximum rated values": VCES = 1200 V, ICDC = 450 A
  (TC = 100 degC), ICRM = 900 A, Tvj,op = -40..150 degC;
- section 5, page 8, figure "Transient thermal impedance, IGBT,
  Inverter, Zth = f(t)": the inset table printed on the figure,
  i = 1..4: r_i = 0.00396 / 0.02178 / 0.02112 / 0.01914 K/W,
  tau_i = 0.01 / 0.02 / 0.05 / 0.1 s. The four resistances sum to the
  printed 0.06600 K/W.

Values labelled "assumption" are placeholders with stated reasoning. The
uncertainty band of every entry is an assumption — the datasheet prints
typical values without tolerance bounds — one standard deviation in the
parameter's own unit (REQ-PCK-02).
"""

from __future__ import annotations

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

DATASHEET_CITATION = (
    "Infineon FF450R12ME4_B11 EconoDUAL 3 module datasheet, Revision 1.10 "
    "(2025-07-02) — the same revision the I07-3 simulator cites; the D-05 "
    "comments cite datasheet v2.00 and the values agree. Cited by section "
    "and table, not redistributed"
)

# Parameter-vector order for `parameter_vector()` — the docstring of
# `model.py` states it next to the equations.
PARAMETER_ORDER: tuple[str, ...] = (
    "t_printed_low",
    "t_printed_mid",
    "t_printed_high",
    "vce_sat_low",
    "vce_sat_mid",
    "vce_sat_high",
    "e_on_low",
    "e_on_mid",
    "e_on_high",
    "e_off_low",
    "e_off_mid",
    "e_off_high",
    "i_rated",
    "v_dc_test",
    "r_foster_1",
    "r_foster_2",
    "r_foster_3",
    "r_foster_4",
    "tau_foster_1",
    "tau_foster_2",
    "tau_foster_3",
    "tau_foster_4",
)


class SourcedParameter(Parameter):
    """A pack parameter whose uncertainty and source are mandatory and checked.

    The base `Parameter` already refuses an empty `source`; this subclass
    additionally refuses a whitespace-only citation and requires the
    uncertainty to be stated explicitly (silence is not a stated
    uncertainty; REQ-PCK-02).
    """

    uncertainty: float = Field(ge=0.0)

    # Default blank so an omitted source reaches the provenance validator
    # and fails with the REQ-PCK-02 message instead of "field required".
    source: str = ""

    @field_validator("source")
    @classmethod
    def _cited(cls, source: str) -> str:
        if not source.strip():
            raise ValueError("source must be a citation or provenance note (REQ-PCK-02)")
        return source


def _table_entry(
    value: float,
    unit: str,
    uncertainty: float,
    citation: str,
) -> SourcedParameter:
    return SourcedParameter(value=value, unit=unit, uncertainty=uncertainty, source=citation)


def _printed_temperature(kelvin: float, label: str) -> SourcedParameter:
    return _table_entry(
        value=kelvin,
        unit="K",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), Table 4 "
            f"printed junction temperature {label}, converted to K; taken as exact"
        ),
    )


def _printed_curve(
    name: str, values: tuple[float, float, float], unit: str, condition: str
) -> dict[str, SourcedParameter]:
    """The three printed curve anchors of one loss quantity (Table 4, typ.)."""
    labels = ("low", "mid", "high")
    entries: dict[str, SourcedParameter] = {}
    for label, value in zip(labels, values, strict=True):
        band = 0.05 * value
        entries[f"{name}_{label}"] = _table_entry(
            value=value,
            unit=unit,
            uncertainty=band,
            citation=(
                "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 2 "
                f"Table 4 typ. {name} {label.replace('_', ' ')} = {value} {unit} "
                f"at {condition}. The band is an assumption — the datasheet "
                "prints typical values without tolerance bounds"
            ),
        )
    return entries


def _printed_temperature(kelvin: float, label: str) -> SourcedParameter:
    return _table_entry(
        value=kelvin,
        unit="K",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), Table 4 "
            f"printed junction temperature {label}, converted to K; taken as exact"
        ),
    )


_SWITCHING_CONDITION = "VCC = 600 V, Lsigma = 35 nH, RG(on) = 1.3 Ohm"

PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "t_printed_low": _printed_temperature(298.15, "25 degC"),
    "t_printed_mid": _printed_temperature(398.15, "125 degC"),
    "t_printed_high": _printed_temperature(423.15, "150 degC"),
    **_printed_curve("vce_sat", (1.75, 2.00, 2.05), "V", "IC = 450 A, VGE = 15 V"),
    **_printed_curve("e_on", (0.015, 0.026, 0.0285), "J", _SWITCHING_CONDITION),
    **_printed_curve("e_off", (0.038, 0.0555, 0.0615), "J", _SWITCHING_CONDITION),
    "i_rated": _table_entry(
        value=450.0,
        unit="A",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 3 "
            "Table 3: ICDC = 450 A at TC = 100 degC; also the Table 4 "
            "characteristic-test current. Taken as exact"
        ),
    ),
    "v_dc_test": _table_entry(
        value=600.0,
        unit="V",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 2 "
            "Table 4 switching-energy test voltage VCC = 600 V. Taken as exact"
        ),
    ),
    "r_foster_1": _table_entry(
        value=0.00396,
        unit="K/W",
        uncertainty=0.0002,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 1. The band is an "
            "assumption — a printed fit value without tolerance"
        ),
    ),
    "r_foster_2": _table_entry(
        value=0.02178,
        unit="K/W",
        uncertainty=0.0011,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 2. The band is an "
            "assumption — a printed fit value without tolerance"
        ),
    ),
    "r_foster_3": _table_entry(
        value=0.02112,
        unit="K/W",
        uncertainty=0.0011,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 3. The band is an "
            "assumption — a printed fit value without tolerance"
        ),
    ),
    "r_foster_4": _table_entry(
        value=0.01914,
        unit="K/W",
        uncertainty=0.0010,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 4. The band is an "
            "assumption — a printed fit value without tolerance"
        ),
    ),
    "tau_foster_1": _table_entry(
        value=0.01,
        unit="s",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 1. Taken as exact"
        ),
    ),
    "tau_foster_2": _table_entry(
        value=0.02,
        unit="s",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 2. Taken as exact"
        ),
    ),
    "tau_foster_3": _table_entry(
        value=0.05,
        unit="s",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 3. Taken as exact"
        ),
    ),
    "tau_foster_4": _table_entry(
        value=0.1,
        unit="s",
        uncertainty=0.0,
        citation=(
            "FF450R12ME4_B11 datasheet Rev 1.10 (2025-07-02), section 5 "
            "page 8 figure inset table, branch i = 4. Taken as exact"
        ),
    ),
}


def load_sourced_parameters() -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, order-stable.

    A table entry without a source raises at validation — pack
    construction calls this, so the failure is at load time.
    """
    return {
        name: _table_entry(e.value, e.unit, e.uncertainty, e.source)
        for name, e in PARAMETER_TABLE.items()
    }
