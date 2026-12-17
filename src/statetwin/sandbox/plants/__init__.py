"""Simulated equipment: the Plant interface, the registry and the devices."""

from __future__ import annotations

from statetwin.sandbox.plants import heated_mass  # noqa: F401 - registers plants
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.heated_mass import HeatedMassPlant
from statetwin.sandbox.plants.registry import (
    UnknownPlantError,
    create_plant,
    known_plants,
    register,
)

__all__ = [
    "HeatedMassPlant",
    "Plant",
    "UnknownPlantError",
    "create_plant",
    "known_plants",
    "register",
]
