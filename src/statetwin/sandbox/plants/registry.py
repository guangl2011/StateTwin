"""The plant registry: name to plant class, the seam YAML topology uses."""

from __future__ import annotations

from statetwin.sandbox.plants.base import Plant

_REGISTRY: dict[str, type] = {}


class UnknownPlantError(ValueError):
    """Raised when a plant name is not in the registry."""


def register(cls: type) -> type:
    """Add a Plant class to the registry under its `name` class attribute."""
    key = cls.name
    if key in _REGISTRY:
        raise ValueError(f"plant '{key}' is registered twice")
    _REGISTRY[key] = cls
    return cls


def create_plant(name: str, **kwargs: object) -> Plant:
    """Build a registered plant by name.

    This is the hook I02-6's YAML topology loader calls: a new topology
    of existing plants needs no code, only names.
    """
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise UnknownPlantError(
            f"unknown plant '{name}'; known plants: {sorted(_REGISTRY)}"
        ) from None
    return cls(**kwargs)  # type: ignore[arg-type] - registry holds Plant classes


def known_plants() -> list[str]:
    """The registered plant names, sorted (stable error messages, tests)."""
    return sorted(_REGISTRY)
