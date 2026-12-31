"""Cell-to-module scaling with spread (I03-6, REQ-BES-03).

REQ-BES-03: the first version covers one LFP cell format, scaled to module
level with a stated cell-to-cell spread. The spec fixes the cell equations
(spec 5.1) but not the aggregation, so this module states its aggregation
explicitly. Every non-nameplate number is an assumption (AGENTS.md rule 5)
and is marked as such.

Topology and aggregation (stated, not hidden)
---------------------------------------------

A module is `n_series` cells in series, each position optionally replaced
by a parallel group of `n_parallel` cells. All cells share the I03-2
equivalent circuit and two-node thermal model; discharge current positive.

*Series* (per parallel group, carrying the module current):

    V_group = sum_i V_i        (group terminal voltage)
    I_cell  = I_module

Each series position keeps its own full state [soc, V1, Tc, Ts]; the
module state is the concatenation over positions, and the module voltage
is the sum of the position voltages. With identical cells this collapses
to V_module = n_s * V_cell.

*Parallel* (cells sharing one terminal voltage inside a group): for
identical cells the group is exactly one cell with

    Q -> n_p*Q,  R0,R1,Rcs,Rsa -> /n_p,  C1,Cc,Cs -> n_p*C

so a group is represented by ONE equivalent cell state. With spread, the
group's drawn parameters are the identical-cell aggregation applied to the
group's mean drawn cell (a stated approximation: a parallel group with
unequal cells also circulates currents that this first version does not
model — recorded as a known weakness for the I03-8 model card).

*Spread*: each drawn cell parameter is `mean * (1 + z * sigma_fraction)`
with z ~ N(0, 1) drawn from the module's own seeded generator,
`np.random.default_rng(seed)` — the same single-generator entry point the
sandbox runner uses (REQ-SBX-01 pattern), so the same seed gives the same
module and a different seed gives a different one. sigma_fraction is
bounded: the docs state no numeric spread bound, so this module states one
(_MAX_SIGMA_FRACTION) and refuses anything wider.

Draw order is deterministic: series position outer, parallel index inner,
parameter order fixed (capacity, r0, r1, c1, c_core, c_surface, rcs, rsa),
so the stream depends only on the configuration, never on dict order.
"""

from __future__ import annotations

import math

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

# The docs state no numeric cell-to-cell spread bound; this module states
# one and refuses anything wider (assumption: production LFP modules show
# a few percent capacity spread; 50% sigma would be a data error, not a
# physical module).
_MAX_SIGMA_FRACTION = 0.5

# Per-cell drawn parameters, in draw order (subset of the BatteryConfig
# electrical/thermal parameters; the linear-OCV block is shared module-wide).
_DRAWN = (
    "capacity_as",
    "r0",
    "r1",
    "c1",
    "c_core",
    "c_surface",
    "rcs",
    "rsa",
)

_TOPOLOGIES = ("series-parallel",)


class ModuleSpread(BaseModel):
    """Stated cell-to-cell spread: relative sigma for every drawn parameter.

    `sigma_fraction` is the fractional standard deviation (0.02 = 2%).
    Zero is allowed and means exactly identical cells.
    """

    model_config = ConfigDict(extra="forbid")

    sigma_fraction: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _bounded(self) -> ModuleSpread:
        if not math.isfinite(self.sigma_fraction):
            raise ValueError(f"sigma_fraction must be finite, got {self.sigma_fraction}")
        if self.sigma_fraction > _MAX_SIGMA_FRACTION:
            raise ValueError(
                f"sigma_fraction must not exceed {_MAX_SIGMA_FRACTION} "
                f"(the module's stated spread bound), got {self.sigma_fraction}"
            )
        return self


class ModuleConfig(BaseModel):
    """Validated module configuration; non-physical values refuse to build."""

    model_config = ConfigDict(extra="forbid")

    cell: BatteryConfig = Field(default_factory=BatteryConfig)
    n_series: int = Field(default=1)
    n_parallel: int = Field(default=1)
    spread: ModuleSpread = Field(default_factory=ModuleSpread)
    topology: str = "series-parallel"
    seed: int = 0

    @model_validator(mode="after")
    def _physical(self) -> ModuleConfig:
        if self.n_series <= 0:
            raise ValueError(f"n_series must be positive, got {self.n_series}")
        if self.n_parallel <= 0:
            raise ValueError(f"n_parallel must be positive, got {self.n_parallel}")
        if self.topology not in _TOPOLOGIES:
            raise ValueError(
                f"unknown topology {self.topology!r}; supported: {', '.join(_TOPOLOGIES)}"
            )
        return self


def _draw_cell_parameters(
    cell: BatteryConfig, spread: ModuleSpread, rng: np.random.Generator
) -> dict[str, float]:
    """Draw one cell's parameters in fixed _DRAWN order from `rng`."""
    drawn = {}
    for name in _DRAWN:
        mean = float(getattr(cell, name))
        z = float(rng.standard_normal()) if spread.sigma_fraction > 0.0 else 0.0
        drawn[name] = mean * (1.0 + z * spread.sigma_fraction)
    return drawn


class ModuleEstimatorPack:
    """A battery module: series positions of parallel groups of LFP cells.

    Implements the TwinPack-facing surface used by the tests and the
    engine: `step`, `measure`, `outputs`, `parameter_vector`, plus the
    module-specific `cell_parameters` (the drawn per-cell parameters) and
    `initial_state`.
    """

    info = BatteryEstimatorPack().info

    def __init__(self, config: ModuleConfig) -> None:
        self._config = config
        rng = np.random.default_rng(config.seed)
        # Drawn per-cell parameters, shape (n_series, n_parallel, 8).
        self._cells = np.array(
            [
                [
                    [
                        _draw_cell_parameters(config.cell, config.spread, rng)[name]
                        for name in _DRAWN
                    ]
                    for _ in range(config.n_parallel)
                ]
                for _ in range(config.n_series)
            ]
        )
        # One equivalent cell per series position: the identical-cell
        # parallel aggregation applied to the group's mean drawn cell
        # (Q,C1,Cc,Cs -> *n_p; R0,R1,Rcs,Rsa -> /n_p).
        n_p = float(config.n_parallel)
        self._group_equivalent = self._cells.mean(axis=1) * np.array(
            [n_p, 1.0 / n_p, 1.0 / n_p, n_p, n_p, n_p, 1.0 / n_p, 1.0 / n_p]
        )
        self._group_packs = [
            BatteryEstimatorPack(self._group_config(i)) for i in range(config.n_series)
        ]

    def _group_config(self, index: int) -> BatteryConfig:
        """The equivalent-cell BatteryConfig for series position `index`."""
        values = dict(zip(_DRAWN, self._group_equivalent[index], strict=True))
        base = self._config.cell
        return BatteryConfig(
            capacity_as=values["capacity_as"],
            r0=values["r0"],
            r1=values["r1"],
            c1=values["c1"],
            c_core=values["c_core"],
            c_surface=values["c_surface"],
            rcs=values["rcs"],
            rsa=values["rsa"],
            ocv_mid=base.ocv_mid,
            d_ocv_d_soc=base.d_ocv_d_soc,
            d_ocv_d_t=base.d_ocv_d_t,
            t_ref=base.t_ref,
            ocv_curve=base.ocv_curve,
        )

    def config(self) -> ModuleConfig:
        return self._config

    def cell_parameters(self) -> np.ndarray:
        """The drawn per-cell parameters, shape (n_series, n_parallel, 8),
        in _DRAWN order."""
        return self._cells.copy()

    def parameter_vector(self) -> np.ndarray:
        """Concatenated per-group equivalent-cell parameter vectors."""
        return np.concatenate([p.parameter_vector() for p in self._group_packs])

    def initial_state(self, t_amb: float = 298.15) -> np.ndarray:
        """Every cell starts at SOC 0.5, relaxed (V1 = 0), at ambient."""
        return np.tile(np.array([0.5, 0.0, t_amb, t_amb]), self._config.n_series)

    def step(self, x, u, p, dt: float):
        """Series positions in sequence: same module current through each."""
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        out = np.empty_like(x)
        for i, pack in enumerate(self._group_packs):
            out[i * 4 : (i + 1) * 4] = pack.step(
                x[i * 4 : (i + 1) * 4], u, p[i * 12 : (i + 1) * 12], dt
            )
        return out

    def measure(self, x, u, p):
        """Module sensors: summed terminal voltage, mean surface temperature."""
        x = np.asarray(x, dtype=float)
        u = np.asarray(u, dtype=float)
        p = np.asarray(p, dtype=float)
        voltages, surfaces, socs, cores = [], [], [], []
        for i, pack in enumerate(self._group_packs):
            m = pack.measure(x[i * 4 : (i + 1) * 4], u, p[i * 12 : (i + 1) * 12])
            voltages.append(m[0])
            surfaces.append(m[1])
            socs.append(m[2])
            cores.append(m[3])
        return np.array(
            [
                float(np.sum(voltages)),
                float(np.mean(surfaces)),
                float(np.mean(socs)),
                float(np.max(cores)),
            ]
        )

    def outputs(self, x, u, p):
        m = self.measure(x, u, p)
        return {
            "terminal_voltage": float(m[0]),
            "surface_temperature": float(m[1]),
            "soc": float(m[2]),
            "cell_core_temperature_max": float(m[3]),
        }


def build_module_pack(config: ModuleConfig) -> ModuleEstimatorPack:
    """Build a module pack; invalid configurations refuse to build."""
    return ModuleEstimatorPack(config)
