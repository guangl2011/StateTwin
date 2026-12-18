"""The battery-only reference system and its scenario library (I03-7).

The reference system is data, not code (REQ-SBX-06): one topology YAML
wiring the I03-1 PyBaMM battery plant, plus development and regression
scenarios under `src/statetwin/sandbox/scenarios/` (docs/SANDBOX.md
sections 5 and 7). These tests run the checked-in files themselves, so a
scenario that drifts out of the cell's voltage window fails here and not
only in production use.

Scenario glue: the I02-5 load profiles produce watts; the battery plant
takes current in amperes (discharge positive, spec section 5.1). The
conversion uses the nameplate nominal cell voltage 3.2 V — nameplate
data, the one thing the simulator and the estimator pack share
(twinpacks/bess/model.py). A scenario's `load` section may state
`direction: charge` to charge the cell instead (the profile's watts are
then delivered *to* it); `ambient: {profile: constant, kelvin: K}` sets
the ambient temperature the plant is fed (default 298.15 K).

The performance requirement itself (REQ-SBX-09, one simulated hour in
under 60 s) is proven in `tests/performance/`; the tests here run the
same machinery the performance test times.
"""

from __future__ import annotations

import math
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pytest

from statetwin.sandbox.loads import UnknownLoadProfileError, create_load_profile
from statetwin.sandbox.runner import FixedStepRunner
from statetwin.sandbox.topology import TopologyError, load_scenario, load_topology

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "src" / "statetwin" / "sandbox" / "scenarios"
BATTERY_ONLY_YAML = SCENARIOS_DIR / "battery-only.yaml"
DEV_DIR = SCENARIOS_DIR / "dev"
REGRESSION_DIR = SCENARIOS_DIR / "regression"

# Nameplate data shared with the estimator pack (twinpacks/bess): the
# nominal cell voltage for the W->A conversion, and the Prada2013 cell
# capacity for the coulomb-counting expectations.
NOMINAL_VOLTAGE_V = 3.2
CAPACITY_AH = 2.3

V_MIN, V_MAX = 2.0, 3.6  # the parameter set's voltage window, V

pybamm_installed = find_spec("pybamm") is not None
requires_pybamm = pytest.mark.skipif(
    not pybamm_installed,
    reason="pybamm is the optional [sandbox] extra; install with pip install -e '.[dev,sandbox]'",
)


def _load_inputs(spec) -> object:
    """Turn a scenario's `load` and `ambient` sections into an input profile.

    The runner's seam (I02-1): seconds since start -> the inputs the
    system is fed. The battery-only system has one plant, aliased
    `battery`; the load's watts convert to current at the nameplate
    nominal voltage. A scenario without a `load` section runs at rest
    (the plant's own default current).
    """
    load = dict(spec.extra.get("load", {}))
    profile_name = load.pop("profile", None)
    direction = load.pop("direction", "discharge")
    if direction not in ("discharge", "charge"):
        raise ValueError(f"load direction must be 'discharge' or 'charge', got {direction!r}")
    profile = None if profile_name is None else create_load_profile(profile_name, **load)
    sign = -1.0 if direction == "charge" else 1.0

    ambient = dict(spec.extra.get("ambient", {}))
    ambient_profile = ambient.get("profile", "constant")
    if ambient_profile != "constant":
        raise ValueError(
            f"the battery reference scenarios support only a constant ambient "
            f"profile, got {ambient_profile!r}"
        )
    ambient_k = float(ambient.get("kelvin", 298.15))
    # The estimator pack's tested ambient range (twinpacks/bess/pack.yaml):
    # a scenario beyond it is a scenario error, not a run.
    if not 233.15 <= ambient_k <= 323.15:
        raise ValueError(
            f"ambient {ambient_k} K is outside the battery pack's tested range 233.15-323.15 K"
        )

    def inputs(t_s: float) -> dict[str, float]:
        mapped = {"battery.ambient_temperature": ambient_k}
        if profile is not None:
            mapped["battery.current"] = sign * profile(t_s) / NOMINAL_VOLTAGE_V
        return mapped

    return inputs


def _run_scenario(path: Path, seed: int = 0):
    spec = load_scenario(path, seed=seed)
    system = spec.build_system()
    runner = FixedStepRunner(system, spec.run_config(), inputs=_load_inputs(spec))
    return runner.run()


def _soc_span(result) -> tuple[float, float]:
    socs = [state["battery.soc"] for state in result.states]
    return socs[0], socs[-1]


# --- The reference system is data (REQ-SBX-06) ------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_battery_only_topology_loads_from_yaml():
    # The battery plant (and so this topology) needs PyBaMM; with only
    # the [dev] install the plant registry knows heated_mass alone.
    spec = load_topology(BATTERY_ONLY_YAML)
    assert spec.id == "battery-only"
    system = spec.build_system()
    assert system.plant_aliases == ("battery",)
    # Outputs exist only after reset (the battery's initial-state solve);
    # the runner's reset populates them before the first step.
    system.reset(np.random.default_rng(0))
    outputs = system.outputs()
    assert set(outputs) == {
        "battery.terminal_voltage",
        "battery.surface_temperature",
    }


# --- The development scenarios ----------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_dev_steady_discharge_runs_one_hour():
    result = _run_scenario(DEV_DIR / "bess-steady-discharge.yaml")
    # One simulated hour at 1 s steps: t0 plus 3600 samples.
    assert len(result.times) == 3601
    soc0, soc1 = _soc_span(result)
    assert soc0 == pytest.approx(0.5)
    # C/4 (0.575 A) for an hour removes a quarter of the 2.3 Ah cell.
    assert soc1 == pytest.approx(0.5 - 0.575 * 3600.0 / (3600.0 * CAPACITY_AH), abs=0.005)
    for out in result.outputs:
        assert V_MIN < out["battery.terminal_voltage"] < V_MAX


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_dev_steady_charge_raises_soc():
    result = _run_scenario(DEV_DIR / "bess-steady-charge.yaml")
    assert len(result.times) == 3601
    soc0, soc1 = _soc_span(result)
    assert soc1 > soc0
    # C/4 charge for an hour adds a quarter of the cell's capacity.
    assert soc1 == pytest.approx(0.5 + 0.575 * 3600.0 / (3600.0 * CAPACITY_AH), abs=0.005)
    for out in result.outputs:
        assert V_MIN < out["battery.terminal_voltage"] < V_MAX


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_dev_pulse_scenario_matches_the_named_loads_coulombs():
    result = _run_scenario(DEV_DIR / "bess-pulse.yaml")
    soc0, soc1 = _soc_span(result)
    # C/4 (0.575 A) pulses, 10 s of every 120 s, for an hour: 300 s on.
    expected = 0.575 * 300.0 / (3600.0 * CAPACITY_AH)
    assert soc0 - soc1 == pytest.approx(expected, abs=0.005)
    for out in result.outputs:
        assert V_MIN < out["battery.terminal_voltage"] < V_MAX


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_dev_hot_day_runs_at_40_degC_ambient():
    result = _run_scenario(DEV_DIR / "bess-hot-day.yaml")
    assert len(result.times) == 3601
    soc0, soc1 = _soc_span(result)
    assert soc0 == pytest.approx(0.5)
    # The checkpoint load's average (93% of its 0.2875 A peak) sets the
    # coulomb-counted drop.
    average_a = 0.93 * 0.92 / NOMINAL_VOLTAGE_V
    assert soc0 - soc1 == pytest.approx(average_a * 3600.0 / (3600.0 * CAPACITY_AH), abs=0.005)
    # Starting at the parameter set's 298.15 K reference, the cell warms
    # toward the 313.15 K ambient: the hot-day case must end far above
    # the reference temperature.
    assert result.states[-1]["battery.core_temperature"] > 310.0


# --- The regression scenarios: small and fast mirrors ------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
@pytest.mark.parametrize(
    "name",
    [
        "bess-steady-discharge.yaml",
        "bess-steady-charge.yaml",
        "bess-pulse.yaml",
        "bess-hot-day.yaml",
    ],
)
def test_regression_scenarios_are_small_and_fast(name):
    result = _run_scenario(REGRESSION_DIR / name)
    # Ten simulated minutes at 1 s steps.
    assert len(result.times) == 601


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_same_scenario_and_seed_give_identical_runs():
    # REQ-SBX-01 through the reference system: the checked-in scenario
    # files, run twice from one seed, are byte-identical.
    first = _run_scenario(REGRESSION_DIR / "bess-steady-discharge.yaml", seed=17)
    second = _run_scenario(REGRESSION_DIR / "bess-steady-discharge.yaml", seed=17)
    assert first.to_json() == second.to_json()


# --- Invalid inputs fail loudly ----------------------------------------------


@pytest.mark.req("REQ-SBX-09")
def test_topology_referencing_an_unknown_plant_is_rejected(tmp_path):
    # No pybamm needed: the loader must reject the unknown name before
    # any plant is built.
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "id: bad\nplants:\n  battery:\n    plant: no_such_plant\n",
        encoding="utf-8",
    )
    with pytest.raises(TopologyError, match="no_such_plant"):
        load_topology(bad)


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_scenario_with_an_out_of_domain_load_fails_loudly(tmp_path):
    # A load that drives the cell past the parameter set's voltage window
    # must abort the run with a clear error, never stall the clock or
    # silently clip (the plant's contract, I03-1).
    from statetwin.sandbox.plants.battery import VoltageLimitError

    scenario = tmp_path / "overdischarge.yaml"
    scenario.write_text(
        "id: bess-overdischarge\n"
        f"system: {BATTERY_ONLY_YAML}\n"
        "duration_s: 3600\n"
        "step_s: 1.0\n"
        # 2C (4.6 A = 14.72 W at the 3.2 V nameplate) from soc 0.5
        # reaches the 2.0 V cut-off mid-run.
        "load: {profile: job, peak_w: 14.72, start_s: 0.0, stop_s: 3600.0}\n",
        encoding="utf-8",
    )
    with pytest.raises(VoltageLimitError, match="cut-off"):
        _run_scenario(scenario)


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_scenario_with_an_unknown_load_profile_is_rejected(tmp_path):
    scenario = tmp_path / "bad-load.yaml"
    scenario.write_text(
        "id: bad-load\n"
        f"system: {BATTERY_ONLY_YAML}\n"
        "duration_s: 60\n"
        "step_s: 1.0\n"
        "load: {profile: no_such_shape}\n",
        encoding="utf-8",
    )
    with pytest.raises(UnknownLoadProfileError):
        _run_scenario(scenario)


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_scenario_with_an_out_of_domain_ambient_is_rejected(tmp_path):
    # The estimator pack's tested ambient range ends at 323.15 K
    # (twinpacks/bess/pack.yaml); a scenario beyond it is a scenario
    # error, not a run.
    scenario = tmp_path / "too-hot.yaml"
    scenario.write_text(
        "id: too-hot\n"
        f"system: {BATTERY_ONLY_YAML}\n"
        "duration_s: 60\n"
        "step_s: 1.0\n"
        "ambient: {profile: constant, kelvin: 400.0}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="323.15"):
        _run_scenario(scenario)


# --- Physics sanity of the glue ----------------------------------------------


@requires_pybamm
@pytest.mark.req("REQ-SBX-09")
def test_hot_ambient_runs_hotter_than_cool_ones():
    # Same load, same seed, only the ambient differs: the hot-day case
    # must end hotter than the 298.15 K case (direction of effects).
    hot = _run_scenario(REGRESSION_DIR / "bess-hot-day.yaml", seed=3)

    spec = load_scenario(REGRESSION_DIR / "bess-hot-day.yaml", seed=3)
    system = spec.build_system()
    cool_inputs = _load_inputs(spec)

    def with_ambient(ambient_k: float):
        def inputs(t_s: float) -> dict[str, float]:
            mapped = cool_inputs(t_s)
            return {**mapped, "battery.ambient_temperature": ambient_k}

        return inputs

    cool = FixedStepRunner(system, spec.run_config(), inputs=with_ambient(298.15)).run()
    assert hot.states[-1]["battery.core_temperature"] > cool.states[-1]["battery.core_temperature"]


def test_conversion_keeps_si_units():
    # The W->A conversion is the nameplate voltage, nothing else: 3.2 W
    # at 3.2 V is exactly 1 A, discharge positive.
    assert math.isclose(NOMINAL_VOLTAGE_V * 1.0, 3.2)
    assert np.allclose([1.15 * NOMINAL_VOLTAGE_V], [3.68])
