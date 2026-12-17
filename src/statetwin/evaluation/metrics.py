"""Acceptance targets read from ``acceptance/metrics.yaml`` (REQ-EVL-03).

No target is written in code: metric names, packs and bounds all come from the
file. Structural keys (top level, bound keys) are closed — an unknown one is a
configuration error and must fail loudly instead of being ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TOP_LEVEL_KEYS = {"version", "status", "common", "packs"}
BOUND_KEYS = {"min", "max"}


class MetricsError(ValueError):
    """Base class for acceptance-metrics problems."""


class InvalidMetricsError(MetricsError):
    """The metrics file is missing, unparseable or contains an invalid entry."""


class UnknownPackError(MetricsError):
    """A pack without acceptance targets was requested."""


@dataclass(frozen=True)
class MetricTarget:
    """One acceptance bound: at least one of ``min`` or ``max``."""

    name: str
    min: float | None = None
    max: float | None = None


@dataclass(frozen=True)
class AcceptanceTargets:
    """Typed view of the whole metrics file."""

    version: int
    common: dict[str, MetricTarget]
    packs: dict[str, dict[str, MetricTarget]] = field(default_factory=dict)
    status: str | None = None

    def targets_for_pack(self, pack: str) -> dict[str, MetricTarget]:
        try:
            return self.packs[pack]
        except KeyError:
            known = ", ".join(sorted(self.packs)) or "none"
            raise UnknownPackError(
                f"no acceptance targets for pack '{pack}' (packs with targets: {known})"
            ) from None


def load_acceptance_targets(path: str | Path) -> AcceptanceTargets:
    """Read and validate a metrics YAML file."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InvalidMetricsError(f"cannot read metrics file {path}: {exc}") from exc
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise InvalidMetricsError(f"{path} is not valid YAML: {exc}") from exc
    return parse_acceptance_targets(raw, source=str(path))


def parse_acceptance_targets(raw: Any, source: str = "metrics") -> AcceptanceTargets:
    """Validate an already-loaded metrics document into typed targets.

    Pure: no file I/O, so callers can score from any mapping.
    """
    if not isinstance(raw, dict):
        raise InvalidMetricsError(f"{source}: expected a mapping at the top level")
    _reject_unknown_keys(raw, TOP_LEVEL_KEYS, source, "top level")

    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise InvalidMetricsError(f"{source}: 'version' must be an integer")

    common = raw.get("common") or {}
    if not isinstance(common, dict):
        raise InvalidMetricsError(f"{source}: 'common' must be a mapping")
    common_targets = _parse_bound_map(common, source, "common")

    packs_raw = raw.get("packs") or {}
    if not isinstance(packs_raw, dict):
        raise InvalidMetricsError(f"{source}: 'packs' must be a mapping")
    packs = {
        pack: _parse_bound_map(metrics, source, f"packs.{pack}")
        for pack, metrics in packs_raw.items()
    }
    return AcceptanceTargets(
        version=version,
        common=common_targets,
        packs=packs,
        status=raw.get("status"),
    )


def _parse_bound_map(section: dict[str, Any], source: str, where: str) -> dict[str, MetricTarget]:
    parsed: dict[str, MetricTarget] = {}
    for name, value in section.items():
        bound = _parse_bound(value, source, f"{where}.{name}")
        parsed[str(name)] = MetricTarget(name=str(name), min=bound[0], max=bound[1])
    return parsed


def _parse_bound(value: Any, source: str, where: str) -> tuple[float | None, float | None]:
    if not isinstance(value, dict):
        raise InvalidMetricsError(
            f"{source}: {where} must be a mapping with 'min' and/or 'max', got {value!r}"
        )
    _reject_unknown_keys(value, BOUND_KEYS, source, where)

    bounds = []
    for key in ("min", "max"):
        raw_value = value.get(key)
        if raw_value is None:
            bounds.append(None)
            continue
        if isinstance(raw_value, bool) or not isinstance(raw_value, int | float):
            raise InvalidMetricsError(
                f"{source}: {where}.{key} must be a number, got {raw_value!r}"
            )
        bounds.append(float(raw_value))
    if bounds == [None, None]:
        raise InvalidMetricsError(f"{source}: {where} has neither 'min' nor 'max'")
    return bounds[0], bounds[1]


def _reject_unknown_keys(
    mapping: dict[str, Any], allowed: set[str], source: str, where: str
) -> None:
    unknown = set(mapping) - allowed
    if unknown:
        keys = ", ".join(sorted(str(k) for k in unknown))
        allowed_keys = ", ".join(sorted(allowed))
        raise InvalidMetricsError(
            f"{source}: unknown key(s) {keys} in {where}; allowed keys: {allowed_keys}"
        )
