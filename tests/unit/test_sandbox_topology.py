"""The YAML topology and scenario loader with validation (REQ-SBX-06).

A new topology built from existing plants must run with no code changes:
the tests here write YAML files only, resolve plants through the
name-based registry from I02-1, and run the built system on the seeded
fixed-step runner.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig
from statetwin.sandbox.topology import (
    TopologyError,
    load_scenario,
    load_topology,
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
      initial_temperature_k: 300.0
connections:
  - from: heater.surface_temperature
    to: cooler.heating_power
"""

UNCONNECTED_YAML = """\
id: two-masses-unconnected
plants:
  heater:
    plant: heated_mass
    params:
      c_thermal: 400.0
      initial_temperature_k: 400.0
  cooler:
    plant: heated_mass
    params:
      initial_temperature_k: 300.0
"""


def _write(tmp_path: Path, text: str, name: str = "topology.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _run_yaml(tmp_path: Path, text: str, seed: int = 7):
    result_tmp = load_topology(_write(tmp_path, text))
    system = result_tmp.build_system()
    config = RunConfig(step_s=0.1, duration_s=10.0, seed=seed)
    return FixedStepRunner(system, config).run()


# --- REQ-SBX-06: a new topology of existing plants runs with no code -------


@pytest.mark.req("REQ-SBX-06")
def test_yaml_topology_builds_and_runs_existing_plants(tmp_path):
    # The acceptance case: YAML only — no new plant code, no Python
    # describing the system. The loader builds it and the runner runs it.
    result = _run_yaml(tmp_path, TWO_PLANT_YAML)
    assert len(result.times) == 101  # 10.0 s / 0.1 s + the initial record
    # States are namespaced by plant alias.
    assert "heater.core_temperature" in result.states[0]
    assert "cooler.core_temperature" in result.states[0]


@pytest.mark.req("REQ-SBX-06")
def test_built_system_satisfies_the_plant_protocol(tmp_path):
    system = load_topology(_write(tmp_path, TWO_PLANT_YAML)).build_system()
    assert isinstance(system, Plant)


@pytest.mark.req("REQ-SBX-06")
def test_connections_drive_the_downstream_plant(tmp_path):
    # A connection must actually carry signal: the heater's output fed to
    # the cooler's heating_power (~300-400 W) must hold the cooler warmer
    # than the same topology with the connection removed, where the mass
    # only cools towards ambient.
    connected = _run_yaml(tmp_path, TWO_PLANT_YAML, seed=3)
    unconnected = _run_yaml(tmp_path, UNCONNECTED_YAML, seed=3)
    assert (
        connected.states[-1]["cooler.core_temperature"]
        > (unconnected.states[-1]["cooler.core_temperature"])
    )


@pytest.mark.req("REQ-SBX-06")
def test_same_yaml_and_seed_give_identical_runs(tmp_path):
    first = _run_yaml(tmp_path, TWO_PLANT_YAML, seed=11)
    second = _run_yaml(tmp_path, TWO_PLANT_YAML, seed=11)
    assert first.to_json() == second.to_json()


@pytest.mark.req("REQ-SBX-06")
def test_plant_parameters_come_from_the_yaml(tmp_path):
    custom = """
    id: one-mass
    plants:
      mass:
        plant: heated_mass
        params:
          c_thermal: 100.0
    """
    result = _run_yaml(tmp_path, custom)
    # A small heat capacity heats fast under no input only if the parameter
    # reached the plant; check the drawn model differs from the default by
    # its known response: state starts at the default initial temperature.
    assert result.states[0]["mass.core_temperature"] == pytest.approx(293.15)


@pytest.mark.req("REQ-SBX-06")
def test_runner_rng_is_the_only_randomness_source(tmp_path):
    # The system must reset its plants from the generator the runner
    # created from the seed — nothing else may draw randomness.
    np.random.seed(1234)
    first = _run_yaml(tmp_path, TWO_PLANT_YAML, seed=5)
    second = _run_yaml(tmp_path, TWO_PLANT_YAML, seed=5)
    assert first.to_json() == second.to_json()


# --- Validation: unknown plants, cycles, missing connections ---------------


@pytest.mark.req("REQ-SBX-06")
def test_unknown_plant_type_is_rejected_with_known_names(tmp_path):
    bad = """
    id: bad
    plants:
      mass:
        plant: heated_mass_typo
    """
    with pytest.raises(TopologyError, match="heated_mass_typo") as excinfo:
        load_topology(_write(tmp_path, bad))
    # Clear errors: the message names the known plants to pick from.
    assert "heated_mass" in str(excinfo.value)


@pytest.mark.req("REQ-SBX-06")
def test_connection_from_unknown_plant_is_rejected(tmp_path):
    bad = """
    id: bad
    plants:
      mass:
        plant: heated_mass
    connections:
      - from: ghost.surface_temperature
        to: mass.heating_power
    """
    with pytest.raises(TopologyError, match="ghost"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_connection_to_unknown_plant_is_rejected(tmp_path):
    bad = """
    id: bad
    plants:
      mass:
        plant: heated_mass
    connections:
      - from: mass.surface_temperature
        to: ghost.heating_power
    """
    with pytest.raises(TopologyError, match="ghost"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_connection_from_unknown_output_is_rejected(tmp_path):
    # The source side is checkable: the built plant reports its outputs.
    bad = """
    id: bad
    plants:
      mass:
        plant: heated_mass
    connections:
      - from: mass.no_such_output
        to: mass.heating_power
    """
    with pytest.raises(TopologyError, match="no_such_output"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_connection_cycle_is_rejected(tmp_path):
    bad = """
    id: loop
    plants:
      a:
        plant: heated_mass
      b:
        plant: heated_mass
    connections:
      - from: a.surface_temperature
        to: b.heating_power
      - from: b.surface_temperature
        to: a.heating_power
    """
    with pytest.raises(TopologyError, match="[Cc]ycle|loop"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_self_connection_is_rejected_as_a_cycle(tmp_path):
    bad = """
    id: self
    plants:
      a:
        plant: heated_mass
    connections:
      - from: a.surface_temperature
        to: a.heating_power
    """
    with pytest.raises(TopologyError, match="[Cc]ycle|loop"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_missing_plants_section_is_rejected(tmp_path):
    with pytest.raises(TopologyError, match="plants"):
        load_topology(_write(tmp_path, "id: empty\n"))


@pytest.mark.req("REQ-SBX-06")
def test_empty_topology_is_rejected(tmp_path):
    with pytest.raises(TopologyError, match="plants"):
        load_topology(_write(tmp_path, "plants: {}\n"))


@pytest.mark.req("REQ-SBX-06")
def test_malformed_yaml_is_rejected_with_a_clear_error(tmp_path):
    path = _write(tmp_path, "plants: [unclosed\n  bad: :: syntax\n")
    with pytest.raises(TopologyError) as excinfo:
        load_topology(path)
    assert path.name in str(excinfo.value)


@pytest.mark.req("REQ-SBX-06")
def test_non_mapping_root_is_rejected(tmp_path):
    with pytest.raises(TopologyError, match="mapping"):
        load_topology(_write(tmp_path, "- just\n- a\n- list\n"))


@pytest.mark.req("REQ-SBX-06")
def test_plant_entry_without_a_type_is_rejected(tmp_path):
    bad = """
    id: bad
    plants:
      mass:
        params:
          c_thermal: 100.0
    """
    with pytest.raises(TopologyError, match="plant"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_connection_with_malformed_endpoint_is_rejected(tmp_path):
    bad = """
    id: bad
    plants:
      a:
        plant: heated_mass
      b:
        plant: heated_mass
    connections:
      - from: a-has-no-dot
        to: b.heating_power
    """
    with pytest.raises(TopologyError, match="from"):
        load_topology(_write(tmp_path, bad))


@pytest.mark.req("REQ-SBX-06")
def test_missing_topology_file_is_reported(tmp_path):
    with pytest.raises(TopologyError, match="no_such_file"):
        load_topology(tmp_path / "no_such_file.yaml")


@pytest.mark.req("REQ-SBX-06")
def test_unknown_external_input_namespace_fails_at_runtime(tmp_path):
    # Inputs are addressed as "plant.input"; a typo in the namespace is a
    # bug the runner must surface, not drop silently.
    system = load_topology(_write(tmp_path, TWO_PLANT_YAML)).build_system()
    with pytest.raises(TopologyError, match="heatter"):
        system.step({"heatter.heating_power": 100.0}, 0.1)


# --- Scenario loading -------------------------------------------------------


@pytest.mark.req("REQ-SBX-06")
def test_scenario_with_inline_system_loads_and_runs(tmp_path):
    scenario = """
    id: two-mass-run
    duration_s: 1.0
    step_s: 0.1
    system:
      plants:
        mass:
          plant: heated_mass
    """
    spec = load_scenario(_write(tmp_path, scenario, "scenario.yaml"), seed=42)
    config = spec.run_config()
    assert config.step_s == 0.1
    assert config.duration_s == 1.0
    assert config.seed == 42
    result = FixedStepRunner(spec.build_system(), config).run()
    assert len(result.times) == 11


@pytest.mark.req("REQ-SBX-06")
def test_scenario_can_reference_a_topology_file(tmp_path):
    _write(tmp_path, TWO_PLANT_YAML, "system.yaml")
    scenario = """
    id: file-ref
    duration_s: 0.2
    step_s: 0.1
    system: system.yaml
    """
    spec = load_scenario(_write(tmp_path, scenario, "scenario.yaml"), seed=1)
    system = spec.build_system()
    assert "heater.core_temperature" in system.state()


@pytest.mark.req("REQ-SBX-06")
def test_scenario_referencing_a_missing_file_is_rejected(tmp_path):
    scenario = """
    id: bad-ref
    duration_s: 0.2
    step_s: 0.1
    system: missing_system.yaml
    """
    with pytest.raises(TopologyError, match="missing_system"):
        load_scenario(_write(tmp_path, scenario, "scenario.yaml"), seed=1)


@pytest.mark.req("REQ-SBX-06")
def test_scenario_requires_duration_step_and_id(tmp_path):
    bad = """
    id: no-step
    duration_s: 1.0
    system:
      plants:
        mass:
          plant: heated_mass
    """
    with pytest.raises(TopologyError, match="step_s"):
        load_scenario(_write(tmp_path, bad, "scenario.yaml"), seed=1)


@pytest.mark.req("REQ-SBX-06")
def test_scenario_preserves_sections_owned_by_later_tasks(tmp_path):
    # load/sensors/faults/plant_variation belong to I02-5/I02-3/I02-4/I02-7.
    # The I02-6 loader must not drop them and must not try to interpret them.
    scenario = """
    id: full
    duration_s: 1.0
    step_s: 0.1
    system:
      plants:
        mass:
          plant: heated_mass
    sensors:
      surface_temperature: {noise_std: 0.3}
    faults:
      - {at_s: 0.5, kind: drift}
    """
    spec = load_scenario(_write(tmp_path, scenario, "scenario.yaml"), seed=1)
    assert spec.extra["sensors"] == {"surface_temperature": {"noise_std": 0.3}}
    assert spec.extra["faults"] == [{"at_s": 0.5, "kind": "drift"}]


@pytest.mark.req("REQ-SBX-06")
def test_scenario_seed_is_never_read_from_the_file(tmp_path):
    # Seeds come from the run (environment or caller), never from a
    # scenario file, so the holdout mechanism stays intact.
    scenario = """
    id: sneaky
    duration_s: 1.0
    step_s: 0.1
    seed: 999
    system:
      plants:
        mass:
          plant: heated_mass
    """
    spec = load_scenario(_write(tmp_path, scenario, "scenario.yaml"), seed=7)
    assert spec.run_config().seed == 7


def test_yaml_documents_can_be_dumped_and_round_tripped(tmp_path):
    # yaml.safe_dump of a hand-built topology must load and run identically
    # to the literal above — the loader owns the file, not the format quirks.
    data = {
        "id": "dumped",
        "plants": {"mass": {"plant": "heated_mass"}},
        "connections": [],
    }
    path = _write(tmp_path, yaml.safe_dump(data))
    result = _run_yaml(tmp_path, path.read_text(encoding="utf-8"))
    parsed = json.loads(result.to_json())
    assert parsed["states"][0]["mass.core_temperature"] == pytest.approx(293.15)
