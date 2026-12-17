"""The system power-balance monitor (REQ-SBX-08).

The monitor wraps a `ConnectedSystem` as a `Plant` and, at every step,
checks the energy ledger of each plant in the system: the heating power
fed to a plant must equal the power it stores plus the power it loses,
within the tolerance `docs/SANDBOX.md` states for REQ-SBX-08 (0.5%).

The tests here use `load_topology`/`load_topology_data` from the I02-6
loader and the fixed-step runner from I02-1; the leaky probe plant is a
test double built directly (never registered), so the shared registry
stays untouched.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
import yaml

from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.power_balance import (
    DEFAULT_TOLERANCE,
    PlantLedger,
    PowerBalanceError,
    PowerBalanceMonitor,
    power_terms,
)
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.topology import (
    ConnectedSystem,
    TopologySpec,
    load_topology_data,
)

TWO_PLANT_YAML = """\
id: two-masses
plants:
  heater:
    plant: heated_mass
    params:
      c_thermal: 400.0
      initial_temperature_k: 400.0
  cooler:
    plant: heated_mass
    params:
      c_thermal: 900.0
      h_a: 30.0
      ambient_k: 300.0
      initial_temperature_k: 300.0
"""


class _LeakyProbe:
    """A deliberately unbalanced plant: fed power, stores and loses none.

    It sits at ambient, so with no input its ledger closes exactly and
    any failure is attributable to the input power it swallows.
    """

    name = "leaky_probe"

    _AMBIENT = 293.15

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        del rng
        return {"core_temperature": self._AMBIENT}

    def step(self, inputs: dict[str, float], dt: float) -> None:
        del inputs, dt  # the probe swallows the input power

    def state(self) -> dict[str, float]:
        return {"core_temperature": self._AMBIENT}

    def outputs(self) -> dict[str, float]:
        return {"surface_temperature": self._AMBIENT}


def _two_plant_spec() -> TopologySpec:
    return load_topology_data(yaml.safe_load(TWO_PLANT_YAML), source="test")


def _constant_profile(alias: str, watts: float):
    def profile(_t_s: float) -> dict[str, float]:
        return {f"{alias}.heating_power": watts}

    return profile


class TestPowerTerms:
    """The pure ledger arithmetic the monitor checks against."""

    def test_input_equals_storage_plus_loss_for_heated_mass(self):
        # A heated mass integrating exactly: q = c*dT/dt + h_a*(T - T_amb).
        # Pick the terms so each is hand-checkable: c=100, dT=0.5 over
        # dt=1 -> 50 W stored; h_a=10, T-T_amb=5 -> 50 W lost; q=100 W.
        ledger = PlantLedger(c_thermal=100.0, h_a=10.0, ambient_k=300.0)
        stored, lost, residual, scale = power_terms(
            q_w=100.0,
            temperature_before_k=305.0,
            temperature_after_k=305.5,
            dt_s=1.0,
            ledger=ledger,
        )
        assert stored == pytest.approx(50.0)
        assert lost == pytest.approx(50.0)
        assert residual == pytest.approx(0.0)
        assert scale == pytest.approx(100.0)

    def test_residual_is_signed_input_minus_storage_minus_loss(self):
        ledger = PlantLedger(c_thermal=100.0, h_a=0.0, ambient_k=300.0)
        # Same temperatures as above, but no input: the plant made 50 W
        # of energy appear from nothing.
        _, _, residual, _ = power_terms(
            q_w=0.0,
            temperature_before_k=305.0,
            temperature_after_k=305.5,
            dt_s=1.0,
            ledger=ledger,
        )
        assert residual == pytest.approx(-50.0)


class TestMonitorDelegation:
    """The monitor is a Plant that changes nothing about the run."""

    def test_satisfies_plant_protocol(self):
        monitor = PowerBalanceMonitor.from_topology(_two_plant_spec())
        assert isinstance(monitor, Plant)

    def test_wrapped_run_is_identical_to_unwrapped_run(self):
        spec = _two_plant_spec()
        config = RunConfig(step_s=1.0, duration_s=50.0, seed=42)
        plain = FixedStepRunner(
            spec.build_system(), config, inputs=_constant_profile("heater", 500.0)
        ).run()
        wrapped = FixedStepRunner(
            PowerBalanceMonitor.from_topology(spec),
            config,
            inputs=_constant_profile("heater", 500.0),
        ).run()
        assert wrapped.to_json() == plain.to_json()

    def test_state_and_outputs_are_namespaced_as_before(self):
        monitor = PowerBalanceMonitor.from_topology(_two_plant_spec())
        monitor.reset(np.random.default_rng(0))
        assert set(monitor.state()) == {"heater.core_temperature", "cooler.core_temperature"}
        assert set(monitor.outputs()) == {
            "heater.surface_temperature",
            "cooler.surface_temperature",
        }


class TestBalanceCloses:
    @pytest.mark.req("REQ-SBX-08")
    def test_single_mass_under_constant_power_closes_at_every_step(self):
        spec = load_topology_data(
            yaml.safe_load(
                "id: one-mass\nplants:\n  mass:\n    plant: heated_mass\n"
                "    params:\n      initial_temperature_k: 350.0\n"
            ),
            source="test",
        )
        monitor = PowerBalanceMonitor.from_topology(spec)
        runner = FixedStepRunner(
            monitor,
            RunConfig(step_s=1.0, duration_s=120.0, seed=7),
            inputs=_constant_profile("mass", 1000.0),
        )
        runner.run()  # must not raise

    @pytest.mark.req("REQ-SBX-08")
    def test_connected_system_from_loader_closes_at_every_step(self):
        spec = _two_plant_spec()
        monitor = PowerBalanceMonitor.from_topology(spec)
        runner = FixedStepRunner(
            monitor,
            RunConfig(step_s=0.5, duration_s=200.0, seed=3),
            inputs=_constant_profile("heater", 800.0),
        )
        runner.run()  # must not raise

    @pytest.mark.req("REQ-SBX-08")
    def test_idle_system_at_ambient_closes(self):
        # Zero input power, plants at ambient: every ledger term is zero.
        spec = _two_plant_spec()
        monitor = PowerBalanceMonitor.from_topology(spec)
        runner = FixedStepRunner(monitor, RunConfig(step_s=1.0, duration_s=10.0, seed=1))
        runner.run()  # must not raise


class TestBalanceFails:
    @pytest.mark.req("REQ-SBX-08")
    def test_unbalanced_plant_named_with_step(self):
        leaky = ConnectedSystem(_plants=[("leak", _LeakyProbe())], _connections=[])
        monitor = PowerBalanceMonitor(
            leaky, {"leak": PlantLedger(c_thermal=800.0, h_a=50.0, ambient_k=293.15)}
        )
        runner = FixedStepRunner(
            monitor,
            RunConfig(step_s=1.0, duration_s=10.0, seed=0),
            inputs=_constant_profile("leak", 500.0),
        )
        with pytest.raises(PowerBalanceError) as excinfo:
            runner.run()
        message = str(excinfo.value)
        assert "leak" in message, message
        assert "step 1" in message, message

    def test_error_reports_the_ledger_terms(self):
        leaky = ConnectedSystem(_plants=[("leak", _LeakyProbe())], _connections=[])
        monitor = PowerBalanceMonitor(
            leaky, {"leak": PlantLedger(c_thermal=800.0, h_a=50.0, ambient_k=293.15)}
        )
        monitor.reset(np.random.default_rng(0))
        with pytest.raises(PowerBalanceError) as excinfo:
            monitor.step({"leak.heating_power": 500.0}, 1.0)
        message = str(excinfo.value)
        assert "500" in message, message  # the input power, unaccounted

    def test_first_balanced_step_does_not_mask_a_later_violation(self):
        # A plant that only starts leaking after a while is still caught,
        # at the step where it leaks.
        leaky = ConnectedSystem(_plants=[("leak", _LeakyProbe())], _connections=[])
        monitor = PowerBalanceMonitor(
            leaky, {"leak": PlantLedger(c_thermal=800.0, h_a=50.0, ambient_k=293.15)}
        )
        monitor.reset(np.random.default_rng(0))
        monitor.step({"leak.heating_power": 0.0}, 1.0)  # step 1: balanced
        with pytest.raises(PowerBalanceError) as excinfo:
            monitor.step({"leak.heating_power": 500.0}, 1.0)  # step 2
        assert "step 2" in str(excinfo.value)


class TestConstruction:
    def test_tolerance_defaults_to_half_a_percent(self):
        assert DEFAULT_TOLERANCE == pytest.approx(0.005)

    @pytest.mark.parametrize("tolerance", [0.0, -0.1, math.nan, math.inf])
    def test_invalid_tolerance_rejected(self, tolerance):
        with pytest.raises(ValueError, match="tolerance"):
            PowerBalanceMonitor.from_topology(_two_plant_spec(), tolerance=tolerance)

    def test_ledger_params_taken_from_yaml_params_and_defaults(self):
        spec = _two_plant_spec()
        monitor = PowerBalanceMonitor.from_topology(spec)
        # 'heater' sets only c_thermal in YAML; h_a and ambient_k come
        # from the plant's constructor defaults (50.0 W/K, 293.15 K in
        # heated_mass.py).
        assert monitor.ledgers["heater"].c_thermal == pytest.approx(400.0)
        assert monitor.ledgers["heater"].h_a == pytest.approx(50.0)
        assert monitor.ledgers["heater"].ambient_k == pytest.approx(293.15)
        assert monitor.ledgers["cooler"].c_thermal == pytest.approx(900.0)
        assert monitor.ledgers["cooler"].h_a == pytest.approx(30.0)
        assert monitor.ledgers["cooler"].ambient_k == pytest.approx(300.0)

    def test_ledgers_use_each_plants_own_temperature_state(self):
        # The ledger must read the temperature the plant itself reports,
        # so a future plant with a different state key fails loudly here
        # rather than silently checking the wrong signal.
        spec = _two_plant_spec()
        monitor = PowerBalanceMonitor.from_topology(spec)
        assert monitor.ledgers["heater"].temperature_state == "core_temperature"

    def test_plant_without_temperature_state_rejected_at_construction(self):
        probe = ConnectedSystem(_plants=[("odd", _NoTemperatureProbe())], _connections=[])
        with pytest.raises(ValueError, match="core_temperature"):
            PowerBalanceMonitor(
                probe, {"odd": PlantLedger(c_thermal=1.0, h_a=1.0, ambient_k=300.0)}
            )


class _NoTemperatureProbe(_LeakyProbe):
    def state(self) -> dict[str, float]:
        return {"something_else": 300.0}
