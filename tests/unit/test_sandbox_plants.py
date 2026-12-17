"""The plant registry and the heated-mass test plant."""

from __future__ import annotations

import pytest

from statetwin.sandbox.plants import create_plant, known_plants, register
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.plants.registry import UnknownPlantError


def test_heated_mass_is_registered_under_its_name():
    assert "heated_mass" in known_plants()
    plant = create_plant("heated_mass")
    assert isinstance(plant, HeatedMassPlant)
    assert isinstance(plant, Plant)


def test_unknown_plant_name_is_rejected():
    with pytest.raises(UnknownPlantError, match="no_such_device"):
        create_plant("no_such_device")
    # The error says what does exist, so a YAML typo (I02-6) is fixable.
    with pytest.raises(UnknownPlantError) as exc:
        create_plant("no_such_device")
    assert "heated_mass" in str(exc.value)


def test_double_registration_is_an_error():
    with pytest.raises(ValueError, match="registered twice"):

        @register
        class DuplicateHeatedMass(HeatedMassPlant):  # noqa: N801 - local test class
            pass


def test_cooling_without_input_approaches_ambient():
    plant = HeatedMassPlant(initial_temperature_k=313.15)
    plant.reset(plant_rng_never_used())
    for _ in range(100):
        plant.step({}, dt=1.0)
    state = plant.state()["core_temperature"]
    assert 293.15 < state < 313.15


def plant_rng_never_used() -> object:
    class _Dead:
        def normal(self, *a, **k):  # pragma: no cover - must never be called
            raise AssertionError("plant drew from rng outside reset")

    return _Dead()


def test_heating_raises_temperature():
    plant = HeatedMassPlant()
    plant.reset(plant_rng_never_used())
    before = plant.state()["core_temperature"]
    plant.step({"heating_power": 1000.0}, dt=1.0)
    assert plant.state()["core_temperature"] > before


def test_unknown_input_variables_are_ignored():
    # The plant states what it consumes; extra keys come from a shared
    # profile and are not errors.
    plant = HeatedMassPlant(initial_temperature_k=300.0)  # above ambient, so it cools
    plant.reset(plant_rng_never_used())
    before = plant.state()["core_temperature"]
    plant.step({"heating_power": 0.0, "unrelated_signal": 5.0}, dt=1.0)
    assert plant.state()["core_temperature"] < before  # cooled, ignored the extra key


def test_negative_step_is_rejected_by_the_plant_too():
    plant = HeatedMassPlant()
    plant.reset(plant_rng_never_used())
    with pytest.raises(ValueError, match="dt"):
        plant.step({}, dt=-1.0)
