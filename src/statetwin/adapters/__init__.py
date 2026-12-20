"""Product adapters."""

from statetwin.adapters.powerhubx import (
    CONSERVATIVE_LIMIT_NAME,
    CONSERVATIVE_LIMIT_PER_UNIT,
    HubOSAdapter,
    HubOSAdapterError,
    PlanningMargin,
    may_relax_limit,
)
from statetwin.adapters.thermopulse import Capability, FallbackPolicy, ThermoPulseAdapter

__all__ = [
    "CONSERVATIVE_LIMIT_NAME",
    "CONSERVATIVE_LIMIT_PER_UNIT",
    "Capability",
    "FallbackPolicy",
    "HubOSAdapter",
    "HubOSAdapterError",
    "PlanningMargin",
    "ThermoPulseAdapter",
    "may_relax_limit",
]
