"""Simulated equipment: the Plant interface, the registry and the devices."""

from __future__ import annotations

import importlib.util

from statetwin.sandbox.plants import (  # noqa: F401 - registers plants
    chiller,
    electrical_bus,
    grid_source,
    heated_mass,
    motor,
    power_module,
    recip_engine,
    transformer,
)
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.chiller import ChillerPlant
from statetwin.sandbox.plants.electrical_bus import ElectricalBusPlant
from statetwin.sandbox.plants.grid_source import GridSourcePlant
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.plants.motor import MotorPlant
from statetwin.sandbox.plants.power_module import PowerModulePlant
from statetwin.sandbox.plants.recip_engine import ReciprocatingEnginePlant
from statetwin.sandbox.plants.registry import (
    UnknownPlantError,
    create_plant,
    known_plants,
    register,
)
from statetwin.sandbox.plants.transformer import TransformerPlant

# The battery plant needs PyBaMM, the optional [sandbox] extra: importing
# it unconditionally would break every environment without it. Checking
# the spec first (instead of catching ImportError) means a broken battery
# module still raises loudly when PyBaMM *is* installed.
if importlib.util.find_spec("pybamm") is not None:
    from statetwin.sandbox.plants import battery  # noqa: F401 - registers plants
    from statetwin.sandbox.plants.battery import BatteryPlant
else:  # pragma: no cover - depends on the environment's extras
    BatteryPlant = None  # type: ignore[assignment, misc]

__all__ = [
    "BatteryPlant",
    "ChillerPlant",
    "ElectricalBusPlant",
    "GridSourcePlant",
    "HeatedMassPlant",
    "MotorPlant",
    "PowerModulePlant",
    "ReciprocatingEnginePlant",
    "TransformerPlant",
    "Plant",
    "UnknownPlantError",
    "create_plant",
    "known_plants",
    "register",
]
