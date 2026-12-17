"""SI unit registry for contract fields (product design spec section 4).

Units are checked when a contract object is created (REQ-CON-03): non-SI input
is rejected, never silently converted. For common non-SI units the error names
the SI conversion, so the caller can fix the value at the source.
"""

from typing import Annotated

from pydantic import AfterValidator

# Allowed units from product design spec section 4, plus "1" for dimensionless
# ratios (state of charge, efficiency, margins expressed as ratios, 0-1).
BASE_SI_UNITS = frozenset({"K", "W", "A", "V", "J", "s", "1"})

# Conversions for the non-SI units that turn up most in measured and reported
# data. Values are exact definitions (SI brochure: kWh = 3.6 MJ; thermochemical
# calorie = 4.184 J; 0 °C = 273.15 K), not approximations. The validator embeds
# the hint in its error; sources and loaders can consult it without raising.
NON_SI_UNIT_HINTS: dict[str, str] = {
    "kWh": "1 kWh = 3.6e6 J",
    "MWh": "1 MWh = 3.6e9 J",
    "GWh": "1 GWh = 3.6e12 J",
    "Wh": "1 Wh = 3600 J",
    "kW": "1 kW = 1000 W",
    "MW": "1 MW = 1e6 W",
    "kJ": "1 kJ = 1000 J",
    "kcal": "1 kcal = 4184 J",
    "cal": "1 cal = 4.184 J",
    "°C": "T(K) = T(°C) + 273.15",
    "degC": "T(K) = T(degC) + 273.15",
    "celsius": "T(K) = T(celsius) + 273.15",
    "°F": "T(K) = (T(°F) - 32) / 1.8 + 273.15",
    "degF": "T(K) = (T(degF) - 32) / 1.8 + 273.15",
    "%": "divide by 100 to give a 0-1 ratio",
    "percent": "divide by 100 to give a 0-1 ratio",
    "h": "1 h = 3600 s",
    "min": "1 min = 60 s",
}


def non_si_conversion_hint(unit: str) -> str | None:
    """The registered SI conversion for a known non-SI unit, else None."""
    return NON_SI_UNIT_HINTS.get(unit)


def _check_si_unit(unit: str) -> str:
    if unit in BASE_SI_UNITS:
        return unit
    hint = non_si_conversion_hint(unit)
    conversion = f"; to use this value, {hint}" if hint else ""
    raise ValueError(
        f"unit '{unit}' is not an allowed SI unit{conversion}; "
        f"allowed: {sorted(BASE_SI_UNITS)}. Rejecting, not converting (REQ-CON-03)"
    )


SiUnit = Annotated[str, AfterValidator(_check_si_unit)]
