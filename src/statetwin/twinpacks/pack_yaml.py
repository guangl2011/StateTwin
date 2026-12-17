"""Load a pack's ``pack.yaml`` into contracts (REQ-PCK-04).

The file is the declaration of record for a pack's identity and its tested
operating range. Structural keys are closed: an unknown one is a typo in the
declaration, not data to ignore — the same policy as the acceptance-metrics
loader. The pack's code must agree with the file; the contract suite checks
both.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from statetwin.contracts import Interval, OperatingDomain, PackInfo

TOP_LEVEL_KEYS = {"name", "version", "device_type", "evidence_level", "domain"}


class PackYamlError(ValueError):
    """The pack.yaml file is missing, unparseable or contains an invalid entry."""


@dataclass(frozen=True)
class PackDeclaration:
    """A pack's identity and tested operating range, as declared."""

    info: PackInfo
    domain: OperatingDomain


def load_pack_yaml(path: Path) -> PackDeclaration:
    """Read one pack.yaml file, rejecting unknown keys and invalid values."""
    path = Path(path)
    if not path.is_file():
        raise PackYamlError(f"{path}: pack.yaml not found")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PackYamlError(f"{path}: not valid YAML: {exc}") from exc
    if not isinstance(raw, dict):
        raise PackYamlError(f"{path}: expected a mapping at the top level")
    unknown = set(raw) - TOP_LEVEL_KEYS
    if unknown:
        raise PackYamlError(
            f"{path}: unknown keys {sorted(unknown)}; allowed: {sorted(TOP_LEVEL_KEYS)}"
        )
    # An empty `domain:` parses as None; treat it like a missing declaration.
    # Checked outside the try below: PackYamlError is a ValueError, and the try
    # wraps contract validation errors into a uniform message.
    declared = raw.get("domain")
    if not isinstance(declared, dict):
        raise PackYamlError(f"{path}: domain must be a mapping of input ranges")
    try:
        info = PackInfo(
            name=raw["name"],
            version=raw["version"],
            device_type=raw["device_type"],
            evidence_level=raw["evidence_level"],
        )
        domain = OperatingDomain(
            input_ranges={
                name: Interval(lower=bound["min"], upper=bound["max"])
                for name, bound in declared.items()
            }
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PackYamlError(f"{path}: invalid pack declaration: {exc}") from exc
    if not domain.input_ranges:
        raise PackYamlError(f"{path}: domain must declare at least one input range")
    return PackDeclaration(info=info, domain=domain)
