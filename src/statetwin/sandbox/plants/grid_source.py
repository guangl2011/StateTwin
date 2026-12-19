"""The grid source plant: an ideal primary supply (I07-5).

The `powerhubx-flex` reference system's primary source
(`docs/SANDBOX.md` section 5). Like the electrical bus (I05-1), it is a
pure accounting node: it delivers exactly the power asked of it, stores
nothing and loses nothing, so the power-balance identity holds exactly
across it. It is sandbox plant code, written independently of any
estimator model (AGENTS.md rule 4). It models no grid dynamics —
frequency events, outages and limits are scenario and fault territory,
not this plant's.

Ports (SI units, W):

- `p_load`: the power requested of the grid, >= 0.

Outputs (W):

- `p_delivered`: the power the grid delivers — exactly the request; an
  ideal source never curtails. If a scenario asks for more than the
  grid should serve, the shortfall surfaces downstream (the bus's
  `p_unmet`), not as a silent clamp here.
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register


@register
class GridSourcePlant:
    """An ideal grid connection: whatever the system requests, delivered."""

    name: ClassVar[str] = "grid_source"

    def __init__(self) -> None:
        self._last = {"p_delivered": 0.0}

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # The generator is accepted (and unused) so the runner's single-
        # generator rule (REQ-SBX-01) needs no exceptions.
        del rng
        self._last = {"p_delivered": 0.0}
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        raw = inputs.get("p_load", 0.0)
        try:
            p_load = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError(f"port 'p_load' must be a number, got {raw!r}") from None
        if not math.isfinite(p_load) or p_load < 0.0:
            raise ValueError(f"port 'p_load' must be a non-negative finite number, got {p_load}")
        self._last = {"p_delivered": p_load}

    def state(self) -> dict[str, float]:
        # An ideal source stores nothing: the delivered power is the state.
        return dict(self._last)

    def outputs(self) -> dict[str, float]:
        return dict(self._last)
