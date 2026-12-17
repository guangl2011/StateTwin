"""System power balance: conservation checked at every step (REQ-SBX-08).

`docs/SANDBOX.md` REQ-SBX-08: power balance across a connected system
closes within 0.5% at every step. For the heated-mass model family the
balance is the plant's documented ODE solved for power — the heating
power fed to a plant must equal the power it stores plus the power it
loses to ambient:

    q_in = c_thermal * dT/dt + h_a * (T - T_ambient)

"Across a connected system" is checked plant by plant: connections
redistribute inputs between plants, so the conservation statement that
must hold everywhere is each plant's own ledger. A plant whose state
does not account for the power it is fed (a leak, a bug, a broken
connection) leaves a residual and is named, with the step it failed at.

The `PowerBalanceMonitor` wraps a `ConnectedSystem` as a `Plant`: the
runner runs it unchanged, the wrapped run is bit-identical to the
unwrapped one, and a violation aborts the run with a clear error. The
ledger parameters (c_thermal, h_a, ambient_k) come from the YAML
topology's `params` and the plant's constructor defaults — the same
values the plant itself was built with, never a second copy.

Later device families (a battery, a generator) extend this module with
their own ledger; the monitor's step-and-check shape does not change.
"""

from __future__ import annotations

import inspect
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import ClassVar

from statetwin.sandbox.topology import ConnectedSystem, TopologyError, TopologySpec

DEFAULT_TOLERANCE = 0.005
"""Largest acceptable relative imbalance: 0.5%, per REQ-SBX-08."""

HEATING_POWER_INPUT = "heating_power"
"""The input name the heated-mass family carries power on."""


class PowerBalanceError(ValueError):
    """A plant's energy ledger does not close within tolerance."""


@dataclass(frozen=True)
class PlantLedger:
    """The parameters of one plant's power ledger.

    SI units throughout: J/K for `c_thermal`, W/K for `h_a`, K for
    `ambient_k`. `temperature_state` names the state key the ledger
    reads the plant's temperature from.
    """

    c_thermal: float
    h_a: float
    ambient_k: float
    temperature_state: str = "core_temperature"

    def __post_init__(self) -> None:
        if not (self.c_thermal > 0.0) or not math.isfinite(self.c_thermal):
            raise ValueError(f"c_thermal must be a positive finite number, got {self.c_thermal}")
        if self.h_a < 0.0 or not math.isfinite(self.h_a):
            raise ValueError(f"h_a must be a non-negative finite number, got {self.h_a}")
        if not math.isfinite(self.ambient_k):
            raise ValueError(f"ambient_k must be finite, got {self.ambient_k}")
        if not self.temperature_state:
            raise ValueError("temperature_state must be a non-empty state key")


def power_terms(
    *,
    q_w: float,
    temperature_before_k: float,
    temperature_after_k: float,
    dt_s: float,
    ledger: PlantLedger,
) -> tuple[float, float, float, float]:
    """One plant's ledger over one step, in watts.

    Returns `(stored_w, lost_w, residual_w, scale_w)`: the power stored
    in the mass, the power lost to ambient, the residual
    `q_w - stored_w - lost_w`, and the largest ledger term's magnitude
    (the denominator the tolerance is relative to). Pure arithmetic —
    the monitor owns when this means failure.
    """
    if not (dt_s > 0.0):
        raise ValueError(f"dt_s must be positive, got {dt_s}")
    stored = ledger.c_thermal * (temperature_after_k - temperature_before_k) / dt_s
    lost = ledger.h_a * (temperature_before_k - ledger.ambient_k)
    residual = q_w - stored - lost
    scale = max(abs(q_w), abs(stored), abs(lost))
    return stored, lost, residual, scale


@dataclass
class PowerBalanceMonitor:
    """A `ConnectedSystem` that fails the run when its balance breaks.

    Satisfies the `Plant` protocol, so the fixed-step runner runs a
    monitored system exactly as it would run the bare system — the
    wrapped run is bit-identical (the monitor draws no randomness and
    touches no state), and each step's ledger check happens between the
    system's step and the next sample.
    """

    name: ClassVar[str] = "power_balance_monitor"

    system: ConnectedSystem
    ledgers: Mapping[str, PlantLedger]
    tolerance: float = DEFAULT_TOLERANCE
    _step_index: int = field(default=0, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not (0.0 < self.tolerance < 1.0) or not math.isfinite(self.tolerance):
            raise ValueError(f"tolerance must be strictly between 0 and 1, got {self.tolerance}")
        state = self.system.state()
        unchecked = [alias for alias in self.system.plant_aliases if alias not in self.ledgers]
        if unchecked:
            raise TopologyError(
                f"no power ledger for plant(s) {unchecked}: every plant of a "
                "monitored system must be checked (pass a PlantLedger or use "
                "from_topology)"
            )
        for alias, ledger in self.ledgers.items():
            key = f"{alias}.{ledger.temperature_state}"
            if key not in state:
                raise TopologyError(
                    f"plant '{alias}': power balance needs the state "
                    f"'{ledger.temperature_state}', which the plant does not "
                    f"report (state: {sorted(state)})"
                )

    @classmethod
    def from_topology(
        cls, spec: TopologySpec, *, tolerance: float = DEFAULT_TOLERANCE
    ) -> PowerBalanceMonitor:
        """Monitor the system a loaded topology builds, with its own ledgers.

        Ledger parameters are read from the topology's `params` where a
        plant sets them and from the plant's constructor defaults
        otherwise — the same values the plant was built with.
        """
        params_by_alias = {p.alias: p.params for p in spec.plants}
        ledgers = {
            alias: _derive_ledger(alias, plant, params_by_alias.get(alias, {}))
            for alias, plant in spec.built
        }
        return cls(spec.build_system(), ledgers, tolerance=tolerance)

    def reset(self, rng: object) -> dict[str, float]:
        self._step_index = 0
        return self.system.reset(rng)  # type: ignore[arg-type] - protocol duck-typing

    def step(self, inputs: dict[str, float], dt: float) -> None:
        before = self.system.state()
        feeds = self._connection_feeds(self.system.outputs())
        self.system.step(inputs, dt)
        self._step_index += 1
        self._check(before, self.system.state(), inputs, feeds, dt)

    def state(self) -> dict[str, float]:
        return self.system.state()

    def outputs(self) -> dict[str, float]:
        return self.system.outputs()

    def _connection_feeds(self, snapshot: Mapping[str, float]) -> dict[str, dict[str, float]]:
        """What each plant is fed from other plants, as `ConnectedSystem.step`
        will merge it (connection feeds override external inputs)."""
        feeds: dict[str, dict[str, float]] = {}
        for conn in self.system.connections:
            feeds.setdefault(conn.to_alias, {})[conn.to_input] = snapshot[
                f"{conn.from_alias}.{conn.from_signal}"
            ]
        return feeds

    def _check(
        self,
        before: Mapping[str, float],
        after: Mapping[str, float],
        inputs: Mapping[str, float],
        feeds: Mapping[str, Mapping[str, float]],
        dt: float,
    ) -> None:
        external: dict[str, dict[str, float]] = {}
        for key, value in inputs.items():
            alias, _, signal = key.partition(".")
            external.setdefault(alias, {})[signal] = value
        for alias, ledger in self.ledgers.items():
            merged = {**external.get(alias, {}), **feeds.get(alias, {})}
            q = float(merged.get(HEATING_POWER_INPUT, 0.0))
            key = f"{alias}.{ledger.temperature_state}"
            stored, lost, residual, scale = power_terms(
                q_w=q,
                temperature_before_k=before[key],
                temperature_after_k=after[key],
                dt_s=dt,
                ledger=ledger,
            )
            relative = abs(residual) / scale if scale > 0.0 else abs(residual)
            if not math.isfinite(relative) or relative > self.tolerance:
                raise PowerBalanceError(
                    f"power balance failed for plant '{alias}' at step "
                    f"{self._step_index}: input {q:.6g} W, stored {stored:.6g} W, "
                    f"lost {lost:.6g} W, residual {residual:.6g} W "
                    f"({relative:.3%} of the largest ledger term, tolerance "
                    f"{self.tolerance:.3%}; REQ-SBX-08)"
                )


def _derive_ledger(alias: str, plant: object, params: Mapping[str, object]) -> PlantLedger:
    """Read a heated-mass-family ledger from YAML params and defaults."""
    signature = inspect.signature(type(plant).__init__)  # type: ignore[arg-type]
    values: dict[str, float] = {}
    for name in ("c_thermal", "h_a", "ambient_k"):
        if name in params:
            try:
                values[name] = float(params[name])  # type: ignore[arg-type]
            except (TypeError, ValueError):
                raise TopologyError(
                    f"plant '{alias}': ledger parameter '{name}' must be a number, "
                    f"got {params[name]!r}"
                ) from None
        else:
            parameter = signature.parameters.get(name)
            if parameter is None or parameter.default is inspect.Parameter.empty:
                raise TopologyError(
                    f"plant '{alias}': cannot derive the power ledger — the plant "
                    f"has no '{name}' parameter or default to read"
                )
            values[name] = float(parameter.default)
    return PlantLedger(**values)
