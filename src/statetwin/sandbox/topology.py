"""YAML topology and scenario loading: systems of plants from files.

REQ-SBX-06: systems are defined in YAML; a new topology built from
existing plants needs no code. The loader resolves plant types through
the I02-1 name-based registry (`statetwin.sandbox.plants`), validates
the definition up front, and builds a `ConnectedSystem` that itself
satisfies the `Plant` protocol — so the I02-1 `FixedStepRunner` runs a
whole system unchanged, and all plant randomness still flows from the
runner's single seeded generator.

Topology file shape (SI units throughout, K / W / s):

    id: two-masses
    plants:
      heater:
        plant: heated_mass        # a name from the plant registry
        params:                   # passed to the plant's constructor
          c_thermal: 400.0
      cooler:
        plant: heated_mass
    connections:                  # optional; zero-or-more
      - from: heater.surface_temperature
        to: cooler.heating_power

Endpoints are `plant_alias.signal`. Aliases are the caller's names; the
registry key is the `plant` value. Connections feed each plant's inputs
from the *previous* step's outputs (zero-order hold at the step
boundary), so the graph must be acyclic — a cycle is rejected at load
time with the members named.

Scenario files (SANDBOX.md section 6) own the run's clock and point at a
system either inline (`system:` as a mapping) or by file path relative
to the scenario file (`system: battery-only.yaml`). The seed is a
`load_scenario` argument, never a scenario field: holdout seeds come
from the run environment, not from files builders can read. Sections
owned by later tasks (`load`, `sensors`, `faults`, `plant_variation`,
...) are preserved verbatim in `ScenarioSpec.extra` for I02-3/4/5/7 to
interpret; this loader neither drops nor guesses at them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

import numpy as np
import yaml

from statetwin.sandbox.plants import UnknownPlantError, create_plant
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.runner import RunConfig


class TopologyError(ValueError):
    """A topology or scenario definition is invalid (clear, actionable message)."""


class MalformedYAMLError(TopologyError):
    """The file is not parseable YAML at all."""


class CycleError(TopologyError):
    """The connection graph contains a cycle, which the sandbox forbids."""


@dataclass(frozen=True)
class _PlantSpec:
    alias: str
    plant_type: str
    params: dict[str, float]


@dataclass(frozen=True)
class _ConnectionSpec:
    from_alias: str
    from_signal: str
    to_alias: str
    to_input: str


def _expect_mapping(value: object, what: str) -> dict:
    if not isinstance(value, dict):
        raise TopologyError(f"{what} must be a mapping, got {type(value).__name__}")
    return value


def _expect_str(value: object, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise TopologyError(f"{what} must be a non-empty string, got {value!r}")
    return value


def _parse_endpoint(endpoint: object, side: str, index: int) -> tuple[str, str]:
    text = _expect_str(endpoint, f"connection {index} {side!r} endpoint")
    parts = text.split(".", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise TopologyError(f"connection {index} {side!r} endpoint {text!r} must be 'plant.signal'")
    return parts[0], parts[1]


def _parse_topology(data: object) -> tuple[list[_PlantSpec], list[_ConnectionSpec]]:
    root = _expect_mapping(data, "the topology document")

    plants_section = root.get("plants")
    if plants_section is None:
        raise TopologyError("topology needs a 'plants' section")
    plants_map = _expect_mapping(plants_section, "'plants'")
    if not plants_map:
        raise TopologyError("'plants' must name at least one plant")

    specs: list[_PlantSpec] = []
    for alias, entry in plants_map.items():
        alias = _expect_str(alias, "a plant alias")
        entry_map = _expect_mapping(entry, f"plant '{alias}'")
        plant_type = _expect_str(entry_map.get("plant"), f"plant '{alias}': 'plant'")
        raw_params = entry_map.get("params", {})
        params_map = _expect_mapping(raw_params, f"plant '{alias}': 'params'")
        specs.append(_PlantSpec(alias, plant_type, dict(params_map)))

    raw_connections = root.get("connections", [])
    if not isinstance(raw_connections, list):
        raise TopologyError("'connections' must be a list")
    connections: list[_ConnectionSpec] = []
    for i, raw in enumerate(raw_connections):
        conn_map = _expect_mapping(raw, f"connection {i}")
        if "from" not in conn_map or "to" not in conn_map:
            raise TopologyError(f"connection {i} needs 'from' and 'to'")
        from_alias, from_signal = _parse_endpoint(conn_map["from"], "from", i)
        to_alias, to_input = _parse_endpoint(conn_map["to"], "to", i)
        connections.append(_ConnectionSpec(from_alias, from_signal, to_alias, to_input))
    return specs, connections


def _detect_cycle(aliases: set[str], connections: list[_ConnectionSpec]) -> None:
    edges: dict[str, set[str]] = {alias: set() for alias in aliases}
    indegree: dict[str, int] = {alias: 0 for alias in aliases}
    for conn in connections:
        if conn.to_alias not in edges[conn.from_alias]:
            indegree[conn.to_alias] += 1
        edges[conn.from_alias].add(conn.to_alias)

    ready = sorted(a for a, d in indegree.items() if d == 0)
    seen = 0
    while ready:
        node = ready.pop()
        seen += 1
        for nxt in sorted(edges[node]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
    if seen != len(aliases):
        members = sorted(a for a, d in indegree.items() if d > 0)
        raise CycleError(
            "connection graph has a cycle; the sandbox steps plants on the "
            f"previous step's outputs, so feedback loops are forbidden. "
            f"Plants on the cycle: {members}"
        )


@dataclass
class ConnectedSystem:
    """A directed acyclic network of plants, itself a `Plant`.

    `step` snapshots every plant's outputs first, then steps each plant
    in definition order against that snapshot: a plant never sees another
    plant's *same-step* output, which keeps the step deterministic and
    order-independent. External inputs (from a load profile, for example)
    are addressed as `alias.input_name`. State and output keys are
    namespaced as `alias.key`.
    """

    # The Plant protocol requires a `name`; the composite is not a registry
    # plant, so it carries a descriptive name instead of a registration.
    name: ClassVar[str] = "connected_system"

    _plants: list[tuple[str, Plant]]
    _connections: list[_ConnectionSpec]

    @property
    def plant_aliases(self) -> tuple[str, ...]:
        """The aliases of the plants in the system, in definition order."""
        return tuple(alias for alias, _ in self._plants)

    @property
    def connections(self) -> tuple[_ConnectionSpec, ...]:
        """The system's connections, read-only (power balance monitors these)."""
        return tuple(self._connections)

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # Definition order, one shared generator: the runner's seeded rng
        # is the only randomness source in the whole system (REQ-SBX-01).
        state: dict[str, float] = {}
        for alias, plant in self._plants:
            for key, value in plant.reset(rng).items():
                state[f"{alias}.{key}"] = value
        return state

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0):
            raise ValueError(f"dt must be positive, got {dt}")
        external = self._split_external_inputs(inputs)
        feeds: dict[str, dict[str, float]] = {alias: {} for alias, _ in self._plants}
        snapshot = self.outputs()
        for conn in self._connections:
            source = f"{conn.from_alias}.{conn.from_signal}"
            # Defensive: build_system already validated sources against the
            # plants' reported outputs; this surfaces any plant whose
            # outputs() changes shape after reset, with a clear message.
            if source not in snapshot:
                raise TopologyError(
                    f"connection source '{source}' is not an output of plant "
                    f"'{conn.from_alias}' at step time"
                )
            feeds[conn.to_alias][conn.to_input] = snapshot[source]
        for alias, plant in self._plants:
            merged = {**external.get(alias, {}), **feeds[alias]}
            plant.step(merged, dt)

    def state(self) -> dict[str, float]:
        state: dict[str, float] = {}
        for alias, plant in self._plants:
            for key, value in plant.state().items():
                state[f"{alias}.{key}"] = value
        return state

    def outputs(self) -> dict[str, float]:
        outputs: dict[str, float] = {}
        for alias, plant in self._plants:
            for key, value in plant.outputs().items():
                outputs[f"{alias}.{key}"] = value
        return outputs

    def _split_external_inputs(self, inputs: dict[str, float]) -> dict[str, dict[str, float]]:
        known = {alias for alias, _ in self._plants}
        split: dict[str, dict[str, float]] = {}
        for key, value in inputs.items():
            alias, _, signal = key.partition(".")
            if alias not in known or not signal:
                raise TopologyError(
                    f"external input '{key}' must address a plant of the "
                    f"system as 'alias.input' (known aliases: {sorted(known)})"
                )
            split.setdefault(alias, {})[signal] = value
        return split


@dataclass(frozen=True)
class TopologySpec:
    """A validated topology, with its plants already built by the loader.

    Validation happens at load: plant types are resolved through the
    registry here (so unknown types, bad parameters, dangling endpoints
    and cycles are load-time errors), and `build_system` just wires the
    built plants up.
    """

    id: str | None
    plants: tuple[_PlantSpec, ...]
    connections: tuple[_ConnectionSpec, ...]
    built: tuple[tuple[str, Plant], ...] = ()

    def build_system(self) -> ConnectedSystem:
        return ConnectedSystem(_plants=list(self.built), _connections=list(self.connections))


def load_topology(path: Path | str) -> TopologySpec:
    """Load and validate a topology YAML file."""
    path = Path(path)
    if not path.is_file():
        raise TopologyError(f"topology file not found: {path}")
    return load_topology_data(_read_yaml(path, path.name), source=path.name)


def load_topology_data(data: object, source: str = "<data>") -> TopologySpec:
    """Validate an already-parsed topology document and build its plants."""
    plants, connections = _parse_topology(data)
    root = _expect_mapping(data, f"the topology document ({source})")
    topology_id = root.get("id")
    if topology_id is not None:
        topology_id = _expect_str(topology_id, "'id'")

    # Build every plant now: unknown types and bad parameters are load-time
    # errors with the alias in the message, not runtime surprises (REQ-SBX-06).
    built: list[tuple[str, Plant]] = []
    for spec in plants:
        try:
            plant = create_plant(spec.plant_type, **spec.params)
        except UnknownPlantError as exc:
            raise TopologyError(f"plant '{spec.alias}': {exc}") from None
        except TypeError as exc:
            raise TopologyError(f"plant '{spec.alias}': bad parameters: {exc}") from None
        except ValueError as exc:
            raise TopologyError(f"plant '{spec.alias}': {exc}") from None
        built.append((spec.alias, plant))

    known = {alias for alias, _ in built}
    for conn in connections:
        for side, alias in (("from", conn.from_alias), ("to", conn.to_alias)):
            if alias not in known:
                raise TopologyError(
                    f"connection {side} plant '{alias}' is not defined in "
                    f"'plants' (known: {sorted(known)})"
                )
    # The source side of a connection is checkable up front: ask each built
    # plant what it reports. Some plants can only report after `reset`
    # (the battery's initial-state solve, I03-1) — for those the check
    # happens at step time instead: `ConnectedSystem.step` re-validates
    # every source against the live outputs and raises the same
    # TopologyError, so a bad endpoint stays a loud error, only later.
    outputs_by_alias: dict[str, set[str] | None] = {}
    for alias, plant in built:
        try:
            outputs_by_alias[alias] = set(plant.outputs())
        except RuntimeError:
            outputs_by_alias[alias] = None
    for conn in connections:
        reported = outputs_by_alias[conn.from_alias]
        if reported is not None and conn.from_signal not in reported:
            raise TopologyError(
                f"connection source '{conn.from_alias}.{conn.from_signal}' is "
                f"not an output of plant '{conn.from_alias}' (has: "
                f"{sorted(reported)})"
            )

    _detect_cycle(known, connections)
    return TopologySpec(
        id=topology_id,
        plants=tuple(plants),
        connections=tuple(connections),
        built=tuple(built),
    )


@dataclass(frozen=True)
class ScenarioSpec:
    """A validated scenario: clock fields I02-6 owns, plus `extra`.

    `extra` holds the sections later sandbox tasks own (load, sensors,
    faults, plant variation), verbatim, so nothing a scenario says is
    lost between I02-6 and the task that interprets it.
    """

    id: str
    duration_s: float
    step_s: float
    seed: int
    topology: TopologySpec
    extra: dict = field(default_factory=dict)

    def run_config(self) -> RunConfig:
        return RunConfig(step_s=self.step_s, duration_s=self.duration_s, seed=self.seed)

    def build_system(self) -> ConnectedSystem:
        return self.topology.build_system()


def load_scenario(path: Path | str, *, seed: int) -> ScenarioSpec:
    """Load and validate a scenario YAML file; the seed comes from the caller."""
    path = Path(path)
    if not path.is_file():
        raise TopologyError(f"scenario file not found: {path}")
    data = _expect_mapping(_read_yaml(path, path.name), f"the scenario document ({path.name})")

    scenario_id = _expect_str(data.get("id"), "the scenario: 'id'")
    if "duration_s" not in data:
        raise TopologyError("the scenario needs 'duration_s'")
    if "step_s" not in data:
        raise TopologyError("the scenario needs 'step_s'")
    duration_s, step_s = data["duration_s"], data["step_s"]
    for name, value in (("duration_s", duration_s), ("step_s", step_s)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TopologyError(f"'{name}' must be a number, got {value!r}")
        if not math.isfinite(value) or value < 0:
            raise TopologyError(f"'{name}' must be finite and non-negative, got {value}")
    if step_s <= 0:
        raise TopologyError(f"'step_s' must be positive, got {step_s}")

    system = data.get("system")
    if isinstance(system, str):
        topology_path = path.parent / system
        if not topology_path.is_file():
            raise TopologyError(f"scenario '{scenario_id}': system file not found: {topology_path}")
        topology = load_topology(topology_path)
    elif isinstance(system, dict):
        topology = load_topology_data(system, source=f"scenario '{scenario_id}'")
    else:
        raise TopologyError(
            "the scenario needs 'system': an inline topology mapping or a "
            "path to a topology YAML file"
        )

    owned = {"id", "duration_s", "step_s", "system"}
    extra = {key: value for key, value in data.items() if key not in owned}
    return ScenarioSpec(
        id=scenario_id,
        duration_s=float(duration_s),
        step_s=float(step_s),
        seed=seed,
        topology=topology,
        extra=extra,
    )


def _read_yaml(path: Path, source: str) -> object:
    try:
        with open(path, encoding="utf-8") as stream:
            return yaml.safe_load(stream)
    except yaml.YAMLError as exc:
        raise MalformedYAMLError(f"{source} is not valid YAML: {exc}") from None
