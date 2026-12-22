"""UptimeTwin adapter (I08-5): the product's names and policies live here (REQ-ADP-02)."""

from statetwin.adapters.uptimetwin.adapter import (
    AUTH_TOKEN_ENV,
    CONSERVATIVE_HEALTH_NAME,
    ConditionReport,
    UptimeTwinAdapter,
    UptimeTwinAdapterError,
)

__all__ = [
    "AUTH_TOKEN_ENV",
    "CONSERVATIVE_HEALTH_NAME",
    "ConditionReport",
    "UptimeTwinAdapter",
    "UptimeTwinAdapterError",
]
