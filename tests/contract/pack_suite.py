"""Reusable contract suite for TwinPacks (product design spec section 5.1).

Every pack — the example heated mass here, the battery pack in I02, the
generator pack in I05 — runs the same checks. The suite is plain functions so
a pack's test module can parametrise over packs and mark requirements once;
`test_pack_contract.py` is the pytest layer that does this for the example
pack. A check raises AssertionError or ValueError with the requirement named;
it never fixes or works around a pack.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pydantic import ValidationError

from statetwin.contracts import (
    BASE_SI_UNITS,
    NON_SI_UNIT_HINTS,
    Asset,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
)
from statetwin.twinpacks import TwinPack, load_pack_yaml


@dataclass(frozen=True)
class PackCase:
    """One pack plus the valid inputs needed to exercise it.

    `x`, `u` and `p` are one valid state, input and parameter vector; the
    engine's array conventions are the pack's own, so the case carries them.
    """

    pack: TwinPack
    x: np.ndarray
    u: np.ndarray
    p: np.ndarray
    first_frame: MeasurementFrame
    asset: Asset
    pack_yaml: Path | None = None


def check_interface(case: PackCase) -> None:
    """The pack implements the TwinPack protocol and carries a PackInfo."""
    pack = case.pack
    assert isinstance(pack, TwinPack), "pack does not implement the TwinPack protocol"
    assert isinstance(pack.info, PackInfo), "pack.info must be a PackInfo"
    assert pack.info.name and pack.info.version and pack.info.device_type


def check_pack_yaml(case: PackCase) -> None:
    """pack.yaml agrees with the pack's info and domain (REQ-PCK-04)."""
    if case.pack_yaml is None:
        return
    loaded = load_pack_yaml(case.pack_yaml)
    assert loaded.info == case.pack.info, "pack.yaml does not match pack.info"
    assert loaded.domain == case.pack.domain(), "pack.yaml does not match pack.domain()"


def check_domain(case: PackCase) -> None:
    """The pack declares a non-empty, finite tested range (REQ-PCK-04)."""
    domain = case.pack.domain()
    assert isinstance(domain, OperatingDomain)
    assert domain.input_ranges, "a pack must declare its tested operating range"
    for name, interval in domain.input_ranges.items():
        assert name, "input range names must be non-empty"
        assert np.isfinite([interval.lower, interval.upper]).all(), f"{name}: non-finite bound"


def check_parameters(case: PackCase) -> None:
    """Every parameter records value, unit, uncertainty and source (REQ-PCK-02)."""
    parameters = case.pack.parameters()
    assert parameters, "a pack with no parameters cannot be checked against REQ-PCK-02"
    for name, parameter in parameters.items():
        assert name, "parameter names must be non-empty"
        assert parameter.source, f"{name}: every parameter needs a source"
        assert parameter.uncertainty >= 0, f"{name}: uncertainty must be non-negative"
        assert parameter.unit, f"{name}: every parameter needs a unit"
        # The contracts registry owns unit validation: a unit it flags as non-SI
        # must be converted at the source, not smuggled into a parameter.
        assert parameter.unit in BASE_SI_UNITS or "/" in parameter.unit, (
            f"{name}: unit '{parameter.unit}' is not an SI or derived-SI unit"
        )
        assert parameter.unit not in NON_SI_UNIT_HINTS, (
            f"{name}: unit '{parameter.unit}' is non-SI; convert it at the source"
        )


def check_observable_states(case: PackCase) -> None:
    """Only sensor-determinable states are published (REQ-PCK-03)."""
    pack = case.pack
    observable = list(pack.observable_states())
    assert observable, "a pack must report which states its sensors can determine"
    outputs = pack.outputs(case.x, case.u, case.p)
    unpublished = set(outputs) - set(observable)
    assert not unpublished, f"outputs publish states no sensor can determine: {sorted(unpublished)}"
    initial = pack.initial_state(case.first_frame)
    undeterminable = set(initial.names) - set(observable)
    assert not undeterminable, (
        f"initial state names undeterminable states: {sorted(undeterminable)}"
    )


def check_step_and_measure(case: PackCase) -> None:
    """step keeps the state shape and rejects invalid dt; measure is finite."""
    pack = case.pack
    n = len(case.x)
    nxt = pack.step(case.x, case.u, case.p, 1.0)
    assert len(nxt) == n, "step must return a state of the same shape"
    assert np.isfinite(nxt).all(), "step returned non-finite values"
    measured = pack.measure(case.x, case.u, case.p)
    assert len(measured) == len(pack.observable_states()), (
        "measure must return one value per observable state"
    )
    assert np.isfinite(measured).all(), "measure returned non-finite values"
    for bad_dt in (0.0, -1.0):
        try:
            pack.step(case.x, case.u, case.p, bad_dt)
        except (ValueError, ValidationError):
            continue
        raise AssertionError(f"step accepted dt={bad_dt}; a non-positive step is invalid")


def check_initial_state(case: PackCase) -> None:
    """initial_state builds a valid distribution from the first frame."""
    initial = case.pack.initial_state(case.first_frame)
    assert initial.names, "initial_state must name its states"
    assert len(initial.mean) == len(initial.std) == len(initial.names)
    assert all(s >= 0 for s in initial.std), "initial std must be non-negative"


def check_limits(case: PackCase) -> None:
    """Limits have an unfavourable direction and a source."""
    limits = case.pack.limits(case.asset)
    for limit in limits:
        assert limit.direction in ("upper", "lower"), f"{limit.name}: unknown direction"
        assert limit.source, f"{limit.name}: every limit needs a source"
        assert limit.unit in BASE_SI_UNITS, f"{limit.name}: unit '{limit.unit}' is not SI"


def run_all(case: PackCase) -> None:
    """Run every check; used by packs that want the whole suite in one call."""
    for check in (
        check_interface,
        check_pack_yaml,
        check_domain,
        check_parameters,
        check_observable_states,
        check_step_and_measure,
        check_initial_state,
        check_limits,
    ):
        check(case)
