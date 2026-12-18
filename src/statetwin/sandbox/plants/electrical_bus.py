"""The electrical bus plant: an ideal power node with full accounting (I05-1).

The bus is the sandbox's power node for systems that connect a
generator, a battery and a load on one electrical bus — the shape of
the `thermopulse-dynamic` reference system (`docs/SANDBOX.md` section
5). It is a pure accounting node: it stores no energy and loses none,
so the power-balance monitor can hold it to an exact identity
(REQ-SBX-08). It is sandbox plant code, written independently of any
estimator model (AGENTS.md rule 4).

Ports (SI units, W; discharge positive):

- `p_generator`: power the generator feeds onto the bus, >= 0.
- `p_battery`: power the battery exchanges with the bus — positive
  discharging, negative charging.
- `p_load`: the demand the bus must serve, >= 0.

Outputs (W):

- `p_delivered`: the power the load actually receives.
- `p_unmet`: the shortfall the sources could not cover — a report,
  not a power flow; nothing carries it, so it is not part of the
  conservation identity.
- `p_surplus`: power the sources offered that no load took.

Conservation identity, exact at every step:

    p_generator + p_battery = p_delivered + p_surplus

with `p_delivered + p_unmet = p_load`. The identity constrains the
dispatch: a charging battery may not draw more than the generation
covers (net supply below zero is a `ValueError` naming the ports —
an infeasible dispatch is a scenario error, never a silent clamp).

Truth (`state`): cumulative energy counters on each path —
`energy_in_j`, `energy_delivered_j`, `energy_unmet_j`,
`energy_surplus_j` — so the recorder's truth file carries what the
bus did, and the power-balance monitor can check the counters
against the port powers step by step.
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register


@register
class ElectricalBusPlant:
    """An ideal electrical bus: supply in, load served, remainder reported."""

    name: ClassVar[str] = "electrical_bus"

    SUPPLY_PORTS: ClassVar[tuple[str, ...]] = ("p_generator", "p_battery")
    DEMAND_PORT: ClassVar[str] = "p_load"

    def __init__(self) -> None:
        self._counters = dict.fromkeys(
            ("energy_in_j", "energy_delivered_j", "energy_unmet_j", "energy_surplus_j"), 0.0
        )
        self._last: dict[str, float] = dict.fromkeys(("p_delivered", "p_unmet", "p_surplus"), 0.0)

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # The bus draws nothing: accepted for the Plant interface so the
        # runner's single-generator rule (REQ-SBX-01) needs no exceptions.
        del rng
        for key in self._counters:
            self._counters[key] = 0.0
        for key in self._last:
            self._last[key] = 0.0
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        p_generator = self._port(inputs, "p_generator", negative_ok=False)
        p_battery = self._port(inputs, "p_battery", negative_ok=True)
        p_load = self._port(inputs, "p_load", negative_ok=False)

        supply = p_generator + p_battery
        if supply < 0.0:
            raise ValueError(
                f"infeasible dispatch: charging ({p_battery:+.6g} W on p_battery) "
                f"exceeds generation ({p_generator:.6g} W on p_generator); the bus "
                "conserves power exactly and cannot serve a net negative supply"
            )
        delivered = min(p_load, supply)
        unmet = p_load - delivered
        surplus = supply - delivered

        self._counters["energy_in_j"] += supply * dt
        self._counters["energy_delivered_j"] += delivered * dt
        self._counters["energy_unmet_j"] += unmet * dt
        self._counters["energy_surplus_j"] += surplus * dt
        self._last = {"p_delivered": delivered, "p_unmet": unmet, "p_surplus": surplus}

    def state(self) -> dict[str, float]:
        return dict(self._counters)

    def outputs(self) -> dict[str, float]:
        return dict(self._last)

    def _port(self, inputs: dict[str, float], name: str, *, negative_ok: bool) -> float:
        """Read one port, defaulting to 0.0, rejecting bad values by name."""
        raw = inputs.get(name, 0.0)
        try:
            value = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError(f"port '{name}' must be a number, got {raw!r}") from None
        if not math.isfinite(value):
            raise ValueError(f"port '{name}' must be finite, got {value!r}")
        if value < 0.0 and not negative_ok:
            raise ValueError(f"port '{name}' must be non-negative (W, into the bus), got {value}")
        return value
