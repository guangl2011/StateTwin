"""PowerHubX HubOS adapter (I07-6): the product's names and policies live here (REQ-ADP-02)."""

from statetwin.adapters.powerhubx.adapter import (
    AUTH_TOKEN_ENV,
    CONSERVATIVE_LIMIT_NAME,
    CONSERVATIVE_LIMIT_PER_UNIT,
    HubOSAdapter,
    HubOSAdapterError,
    PlanningMargin,
    may_relax_limit,
)

__all__ = [
    "AUTH_TOKEN_ENV",
    "CONSERVATIVE_LIMIT_NAME",
    "CONSERVATIVE_LIMIT_PER_UNIT",
    "HubOSAdapter",
    "HubOSAdapterError",
    "PlanningMargin",
    "may_relax_limit",
]
