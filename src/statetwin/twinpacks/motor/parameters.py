"""Sourced parameter table for the motor estimator pack (I08-2, REQ-PCK-02).

Every parameter the estimator's two-node network uses is declared here with
its value, unit, uncertainty and source. This pack repeats the sibling
packs' small `SourcedParameter` class instead of importing it: device packs
stay independent implementations, sharing nothing but the TwinPack
interface (AGENTS.md rule 4). A blank or omitted source fails validation at
pack load time.

The four network constants are NOT printed numbers: they are fitted
against the merged seven-node motor plant (PR #60, 191ede5) under the
owner-approved D-07 curve-fit protocol, so their source is the protocol
itself plus the measured fit quality. The loss data the model is driven
with is printed data — the thesis's measured Table 1 loss decomposition —
retyped in `model.py` with its citation; it is source data, not a fitted
parameter, and the model card lists it under data sources.

The uncertainty of every entry is an assumption (the fit's parameter
covariance is not part of the D-07 record): one standard deviation set to
10 % of the value, in the parameter's own unit (REQ-PCK-02).
"""

from __future__ import annotations

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

FIT_PROTOCOL_CITATION = (
    "D-07 curve-fit protocol, owner-approved 2026-12-21 and pinned in "
    "tests/physics/test_motor_estimator.py: 90 min heating from cold at the "
    "worked example's point (48.8 Hz, 26.7 N*m), 90 min cooling with the "
    "load off and the fan running, 1 s steps, 295.65 K ambient, four free "
    "parameters (Cw, Cf, Rwf, Rfa) scored on the plant's observable "
    "winding temperature, multi-start Nelder-Mead (seed 70)"
)

# Parameter-vector order for `parameter_vector()` — stated next to the
# equations in `model.py`'s module docstring.
PARAMETER_ORDER: tuple[str, ...] = (
    "c_winding",
    "c_frame",
    "r_winding_frame",
    "r_frame_ambient",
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


def _fitted(name: str, value: float, unit: str, role: str) -> SourcedParameter:
    return SourcedParameter(
        value=value,
        unit=unit,
        uncertainty=0.10 * value,
        source=(
            f"{role}: {name}, fitted against the merged seven-node motor "
            f"plant (PR #60, 191ede5) under the {FIT_PROTOCOL_CITATION}. "
            "Measured fit: 0.78 K RMSE and 1.56 K worst sample against the "
            "plant's observable winding temperature (the D-07 basis fit "
            "reached 2.04 K / 5.55 K); the D-07 gates of 3.0 K / 8.0 K live "
            "in acceptance/metrics.yaml packs.motor. The 10 % uncertainty "
            "band is an assumption — the fit's parameter covariance is not "
            "part of the D-07 record"
        ),
    )


PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "c_winding": _fitted("c_winding", 3560.13, "J/K", "winding node heat capacity"),
    "c_frame": _fitted("c_frame", 9197.88, "J/K", "frame node heat capacity"),
    "r_winding_frame": _fitted("r_winding_frame", 0.047708, "K/W", "winding-to-frame resistance"),
    "r_frame_ambient": _fitted("r_frame_ambient", 0.0575546, "K/W", "frame-to-ambient resistance"),
}


def load_sourced_parameters() -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, order-stable.

    A table entry without a source raises at validation — pack
    construction calls this, so the failure is at load time.
    """
    return {
        name: SourcedParameter(
            value=entry.value,
            unit=entry.unit,
            uncertainty=entry.uncertainty,
            source=entry.source,
        )
        for name, entry in PARAMETER_TABLE.items()
    }
