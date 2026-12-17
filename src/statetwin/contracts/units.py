"""SI unit checking for contract fields (base set; I01-2 owns the full registry)."""

from typing import Annotated

from pydantic import AfterValidator

# Base SI units from product design spec section 4, plus "1" for dimensionless
# ratios (state of charge, efficiency, margins expressed as ratios, 0-1).
BASE_SI_UNITS = frozenset({"K", "W", "A", "V", "J", "s", "1"})


def _check_si_unit(unit: str) -> str:
    if unit not in BASE_SI_UNITS:
        raise ValueError(f"unit '{unit}' is not a base SI unit; allowed: {sorted(BASE_SI_UNITS)}")
    return unit


SiUnit = Annotated[str, AfterValidator(_check_si_unit)]
