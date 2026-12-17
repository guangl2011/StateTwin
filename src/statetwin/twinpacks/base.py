"""The TwinPack interface every device pack implements (spec section 5.1).

A pack owns everything specific to one device type: its identity, its
parameters with sources, its tested operating range, and the equations. The
engine, margin and sandbox cores know only this interface — a new device type
is a new pack package, never a core edit (REQ-PCK-01).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Protocol, runtime_checkable

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

from statetwin.contracts import (
    BASE_SI_UNITS,
    Asset,
    Limit,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    StateDistribution,
)


def _check_parameter_unit(unit: str) -> str:
    """Accept a base SI unit or a derived one built from them (e.g. J/K).

    The contracts registry owns the base set; this only composes it, so a
    non-SI unit such as kWh or degC is still rejected with the registry's
    policy (REQ-CON-03).
    """
    parts = unit.replace("*", "/").split("/")
    if not unit or not all(part in BASE_SI_UNITS for part in parts):
        raise ValueError(
            f"unit '{unit}' is not an SI unit composed of {sorted(BASE_SI_UNITS)}; "
            "rejecting, not converting (REQ-CON-03)"
        )
    return unit


class Parameter(BaseModel):
    """One model parameter with its value, unit, uncertainty and source.

    The source is a citation or a stated assumption — never blank
    (REQ-PCK-02, AGENTS.md rule 5). `uncertainty` is one standard deviation
    in the parameter's own unit.
    """

    model_config = ConfigDict(extra="forbid")

    value: float
    unit: Annotated[str, AfterValidator(_check_parameter_unit)]
    uncertainty: float = 0.0
    source: str

    @model_validator(mode="after")
    def _sourced(self) -> Parameter:
        if not self.source:
            raise ValueError("every parameter needs a source (REQ-PCK-02)")
        return self


@runtime_checkable
class TwinPack(Protocol):
    """The interface between the cores and one device pack.

    Arrays follow the pack's own conventions: `x` is the state, `u` the
    inputs, `p` the parameters, `dt` the step in seconds. `measure` returns
    one value per state in `observable_states`, in the same order.
    """

    info: PackInfo

    def initial_state(self, first: MeasurementFrame) -> StateDistribution: ...

    def step(self, x, u, p, dt: float): ...

    def measure(self, x, u, p): ...

    def outputs(self, x, u, p) -> Mapping[str, float]: ...

    def limits(self, asset: Asset) -> Sequence[Limit]: ...

    def domain(self) -> OperatingDomain: ...

    def parameters(self) -> Mapping[str, Parameter]: ...

    def observable_states(self) -> Sequence[str]: ...
