"""The D-08 acceptance targets, read live from acceptance/metrics.yaml (I08-4).

No target is written in this pack: the owner-approved D-08 values live in
`acceptance/metrics.yaml` under `packs.chiller`, and the pack's tests and
model card read them from the file at build time, so a target change by
the owner flows through without an edit here (and a removed target fails
loudly instead of silently keeping a stale number).

The pack reads the YAML directly — the architecture rules allow a pack to
import only `contracts`, so the evaluation loader is not reachable from
here. The structure check below mirrors that loader's closed-bound
policy: a metric without {min, max}-shaped bounds is a metrics-file
defect and raises. The tests cross-check these parsed values against
`statetwin.evaluation.metrics.load_acceptance_targets`, so the two
readers cannot drift. The file sits at the repository root; an installed
wheel without the checkout raises a clear error instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

# .../src/statetwin/twinpacks/chiller/targets.py -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_METRICS = _REPO_ROOT / "acceptance" / "metrics.yaml"

_BOUND_KEYS = {"min", "max"}


class ChillerTargetsError(ValueError):
    """The acceptance metrics are missing, unreadable or lack a needed bound."""


@dataclass(frozen=True)
class ChillerTargets:
    """The pack's owner-approved bounds, as the metrics file states them."""

    energy_balance_closure_max: float
    cop_interval_widening_min: float
    cop_interval_degraded_half_width_min: float
    conditioned_residual_cop_relative_rmse_max: float
    condenser_fouling_factor_relative_error_max: float


def _read_bound(section: dict, name: str, key: str) -> float:
    metric = section.get(name)
    if not isinstance(metric, dict) or set(metric) - _BOUND_KEYS or key not in metric:
        raise ChillerTargetsError(
            f"acceptance/metrics.yaml packs.chiller.{name}: expected a {{min, max}} "
            f"bound with '{key}' — the D-08 targets are incomplete"
        )
    return float(metric[key])


def load_pack_targets(metrics_path: Path | None = None) -> ChillerTargets:
    """The `packs.chiller` section of the metrics file, typed."""
    path = metrics_path or _DEFAULT_METRICS
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ChillerTargetsError(
            f"the chiller pack needs the owner-approved D-08 targets from "
            f"acceptance/metrics.yaml (run from the repository checkout): {exc}"
        ) from exc
    except yaml.YAMLError as exc:
        raise ChillerTargetsError(f"{path} is not valid YAML: {exc}") from exc

    packs = raw.get("packs") if isinstance(raw, dict) else None
    section = packs.get("chiller") if isinstance(packs, dict) else None
    if not isinstance(section, dict):
        raise ChillerTargetsError(
            f"{path}: no packs.chiller section — the D-08 targets are not applied"
        )

    return ChillerTargets(
        energy_balance_closure_max=_read_bound(section, "energy_balance_closure_ratio", "max"),
        cop_interval_widening_min=_read_bound(
            section, "cop_interval_widening_on_sensor_error", "min"
        ),
        cop_interval_degraded_half_width_min=_read_bound(
            section, "cop_interval_degraded_half_width_ratio", "min"
        ),
        conditioned_residual_cop_relative_rmse_max=_read_bound(
            section, "conditioned_residual_cop_relative_rmse", "max"
        ),
        condenser_fouling_factor_relative_error_max=_read_bound(
            section, "condenser_fouling_factor_relative_error", "max"
        ),
    )
