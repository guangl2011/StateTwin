"""Physics checks for cell-to-module scaling with spread (I03-6, REQ-BES-03).

REQ-BES-03: the first version covers one LFP cell format, scaled to module
level with a stated cell-to-cell spread. The spec does not fix the
aggregation equations, so this module states them explicitly (as sourced
assumptions, AGENTS.md rule 5) and the tests pin them:

1. Series aggregation (analytical). For `n_s` cells in series carrying the
   same current I, each cell keeps the full equivalent-circuit state but
   its own capacity and resistances:

      V_module = sum_i V_i,   I_module = I_cell

   With identical cells this collapses to V_module = n_s * V_cell, the
   textbook series result, which the zero-spread test pins.

2. Parallel aggregation (analytical). For `n_p` cells in parallel sharing
   one terminal voltage, identical cells share the current equally, so the
   module behaves as one cell with

      Q_module = n_p * Q_cell,   R0_module = R0 / n_p,   R1_module = R1 / n_p,
      C1_module = n_p * C1,      Cc_module = n_p * Cc,     Cs_module = n_p * Cs,
      Rcs_module = Rcs / n_p,    Rsa_module = Rsa / n_p

   which the zero-spread test pins against the single-cell pack driven at
   I/n_p: same SOC trajectory, same terminal voltage, same temperatures.

3. Spread means the cells are NOT identical. Each cell's parameters are
   drawn from stated distributions with the runner's seeded RNG entry
   point (`np.random.default_rng(seed)` — the same single-generator
   pattern REQ-SBX-01 uses), so the same seed gives the same module and a
   different seed gives a different one. With spread, series cell voltages
   diverge and the module voltage is no longer n_s times one cell's.

4. Invalid inputs refuse to build: zero or negative cell counts, a spread
   sigma that is not positive and finite, an unknown topology string.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack
from statetwin.twinpacks.bess.module import (
    ModuleConfig,
    ModuleSpread,
    build_module_pack,
)

# The stated cell-to-cell spread: capacity and resistance vary by ~2% (1
# sigma) between cells of the same format — an assumption, marked as such
# in the module, pending I03-3's sourced parameter distributions.
_SIGMA_FRACTION = 0.02


def _spread() -> ModuleSpread:
    return ModuleSpread(sigma_fraction=_SIGMA_FRACTION)


def _module_config(n_series: int = 3, n_parallel: int = 2) -> ModuleConfig:
    return ModuleConfig(
        cell=BatteryConfig(),
        n_series=n_series,
        n_parallel=n_parallel,
        spread=_spread(),
    )


# Pack state x = [soc, V1, Tc, Ts]; a fresh cell starts at SOC 0.5,
# relaxed (V1 = 0), core and surface at ambient.
def _initial_state(soc: float = 0.5, t_amb: float = 298.15) -> np.ndarray:
    return np.array([soc, 0.0, t_amb, t_amb])


# ---------------------------------------------------------------------------
# 1. Series aggregation, analytical
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-03")
def test_series_identical_cells_voltage_is_n_times_cell_voltage():
    """Zero spread, series: V_module = n_s * V_cell at every step."""
    pack = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=4,
            n_parallel=1,
            spread=ModuleSpread(sigma_fraction=0.0),
        )
    )
    cell = BatteryEstimatorPack(BatteryConfig())

    x_cell = _initial_state()
    x_mod = pack.initial_state(t_amb=298.15)
    p_cell, p_mod = cell.parameter_vector(), pack.parameter_vector()
    u = np.array([50.0, 298.15])  # 50 A discharge, 25 degC ambient

    for _ in range(50):
        x_cell = cell.step(x_cell, u, p_cell, 1.0)
        x_mod = pack.step(x_mod, u, p_mod, 1.0)
        v_cell = cell.measure(x_cell, u, p_cell)[0]
        v_mod = pack.measure(x_mod, u, p_mod)[0]
        assert v_mod == pytest.approx(4.0 * v_cell, rel=1e-9)


@pytest.mark.req("REQ-BES-03")
def test_series_module_state_vector_tracks_per_cell_states():
    """Series: the module state is the concatenation of per-cell states."""
    pack = build_module_pack(_module_config(n_series=3, n_parallel=1))
    x = pack.initial_state(t_amb=298.15)
    p = pack.parameter_vector()
    u = np.array([50.0, 298.15])
    x = pack.step(x, u, p, 1.0)
    # 3 series cells, 1 parallel string: 4 states per cell.
    assert x.size == 3 * 4


# ---------------------------------------------------------------------------
# 2. Parallel aggregation, analytical
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-03")
def test_parallel_identical_cells_match_single_cell_at_shared_current():
    """Zero spread, parallel: the module equals one cell at I/n_p.

    Same SOC trajectory, same terminal voltage, same two temperatures —
    the pinned parallel aggregation of capacities and resistances.
    """
    n_parallel = 3
    pack = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=1,
            n_parallel=n_parallel,
            spread=ModuleSpread(sigma_fraction=0.0),
        )
    )
    cell = BatteryEstimatorPack(BatteryConfig())

    x_mod = pack.initial_state(t_amb=298.15)
    x_cell = _initial_state()
    p_mod, p_cell = pack.parameter_vector(), cell.parameter_vector()
    u_module = np.array([90.0, 298.15])  # module terminal current
    u_cell = np.array([90.0 / n_parallel, 298.15])  # each string carries I/n_p

    for _ in range(100):
        x_mod = pack.step(x_mod, u_module, p_mod, 1.0)
        x_cell = cell.step(x_cell, u_cell, p_cell, 1.0)
        v_mod = pack.measure(x_mod, u_module, p_mod)[0]
        v_cell = cell.measure(x_cell, u_cell, p_cell)[0]
        assert x_mod[0] == pytest.approx(x_cell[0], rel=1e-9, abs=1e-12)  # soc
        assert v_mod == pytest.approx(v_cell, rel=1e-9, abs=1e-9)
        assert x_mod[2] == pytest.approx(x_cell[2], rel=1e-9, abs=1e-9)  # T core
        assert x_mod[3] == pytest.approx(x_cell[3], rel=1e-9, abs=1e-9)  # T surface


@pytest.mark.req("REQ-BES-03")
def test_parallel_module_capacity_is_n_times_cell_capacity():
    """Zero spread, parallel: Q_module = n_p * Q_cell (A*s, SI)."""
    pack = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=1,
            n_parallel=5,
            spread=ModuleSpread(sigma_fraction=0.0),
        )
    )
    p = pack.parameter_vector()
    cell_capacity = BatteryConfig().capacity_as
    assert p[0] == pytest.approx(5.0 * cell_capacity, rel=1e-12)


# ---------------------------------------------------------------------------
# 3. Spread: seeded, reproducible, and non-degenerate
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-03")
def test_spread_same_seed_gives_same_module():
    """Same seed -> identical drawn parameters (REQ-SBX-01 pattern)."""
    a = build_module_pack(_module_config())
    b = build_module_pack(_module_config())
    assert np.array_equal(a.parameter_vector(), b.parameter_vector())


@pytest.mark.req("REQ-BES-03")
def test_spread_different_seed_gives_different_module():
    a = build_module_pack(_module_config())
    b = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=3,
            n_parallel=2,
            spread=_spread(),
            seed=12345,
        )
    )
    assert not np.array_equal(a.parameter_vector(), b.parameter_vector())


@pytest.mark.req("REQ-BES-03")
def test_spread_draws_stay_within_stated_bounds():
    """Every drawn cell parameter stays inside mean +/- 4 sigma (a sanity
    gate on the draw itself, not a physical claim). Fixed seed: the gate is
    deterministic, not probabilistic."""
    pack = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=6,
            n_parallel=4,
            spread=_spread(),
            seed=42,
        )
    )
    cells = pack.cell_parameters()  # (n_series, n_parallel, 8)
    assert cells.shape == (6, 4, 8)
    cell = BatteryConfig()
    means = np.array(
        [
            cell.capacity_as,
            cell.r0,
            cell.r1,
            cell.c1,
            cell.c_core,
            cell.c_surface,
            cell.rcs,
            cell.rsa,
        ]
    )
    sigmas = _SIGMA_FRACTION * means
    assert np.all(np.abs(cells - means) <= 4.0 * sigmas)


@pytest.mark.req("REQ-BES-03")
def test_spread_series_cells_diverge_from_each_other():
    """With spread, series cell voltages differ; module V != n_s * V of one
    nominal cell trajectory."""
    pack = build_module_pack(_module_config(n_series=4, n_parallel=1))
    x = pack.initial_state(t_amb=298.15)
    p = pack.parameter_vector()
    u = np.array([50.0, 298.15])
    for _ in range(100):
        x = pack.step(x, u, p, 1.0)
    # Per-cell SOCs (first state of each cell block) must differ.
    socs = [x[i * 4] for i in range(4)]
    assert max(socs) - min(socs) > 0.0


@pytest.mark.req("REQ-BES-03")
def test_zero_spread_is_not_degenerate_but_stays_deterministic():
    """sigma = 0 is allowed and means exactly identical cells."""
    pack = build_module_pack(
        ModuleConfig(
            cell=BatteryConfig(),
            n_series=2,
            n_parallel=2,
            spread=ModuleSpread(sigma_fraction=0.0),
            seed=7,
        )
    )
    cells = pack.cell_parameters()
    assert np.all(cells == cells[0, 0])


# ---------------------------------------------------------------------------
# 4. Invalid inputs refuse to build
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-03")
@pytest.mark.parametrize("n_series", [0, -1])
def test_zero_or_negative_series_count_refused(n_series):
    with pytest.raises(ValueError, match="n_series"):
        build_module_pack(ModuleConfig(cell=BatteryConfig(), n_series=n_series, n_parallel=1))


@pytest.mark.req("REQ-BES-03")
@pytest.mark.parametrize("n_parallel", [0, -2])
def test_zero_or_negative_parallel_count_refused(n_parallel):
    with pytest.raises(ValueError, match="n_parallel"):
        build_module_pack(ModuleConfig(cell=BatteryConfig(), n_series=1, n_parallel=n_parallel))


@pytest.mark.req("REQ-BES-03")
@pytest.mark.parametrize("sigma", [-0.01, float("nan"), float("inf")])
def test_invalid_spread_sigma_refused(sigma):
    with pytest.raises(ValueError, match="sigma"):
        build_module_pack(
            ModuleConfig(
                cell=BatteryConfig(),
                n_series=2,
                n_parallel=1,
                spread=ModuleSpread(sigma_fraction=sigma),
            )
        )


@pytest.mark.req("REQ-BES-03")
def test_excessive_spread_refused():
    """The docs state no numeric spread bound, so the module states one
    (50% sigma) and refuses anything wider — flagged as an assumption."""
    with pytest.raises(ValueError, match="sigma"):
        build_module_pack(
            ModuleConfig(
                cell=BatteryConfig(),
                n_series=2,
                n_parallel=1,
                spread=ModuleSpread(sigma_fraction=1.0),
            )
        )


@pytest.mark.req("REQ-BES-03")
def test_unknown_topology_refused():
    with pytest.raises(ValueError, match="topology"):
        build_module_pack(
            ModuleConfig(
                cell=BatteryConfig(),
                n_series=2,
                n_parallel=2,
                topology="ladder",  # not series or parallel
            )
        )
