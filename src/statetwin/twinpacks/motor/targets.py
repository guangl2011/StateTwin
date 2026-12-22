"""The D-07 acceptance targets, read live from acceptance/metrics.yaml (I08-2).

No target is written in this pack: the owner-approved D-07 values live in
`acceptance/metrics.yaml` under `packs.motor`, and the pack's model card
reads them from the file at build time, so a target change by the owner
flows through without an edit here (and a removed target fails loudly
instead of silently keeping a stale number).

The pack reads the YAML directly — the architecture rules allow a pack to
import only `contracts`, so the evaluation loader is not reachable from
here. The structure check below mirrors that loader's closed-bound policy:
a metric without {min, max}-shaped bounds is a metrics-file defect and
raises. The unit tests cross-check these parsed values against
`statetwin.evaluation.metrics.load_acceptance_targets`, so the two readers
cannot drift. The file sits at the repository root; an installed wheel
without the checkout raises a clear error instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

# .../src/statetwin/twinpacks/motor/targets.py -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_METRICS = _REPO_ROOT / "acceptance" / "metrics.yaml"

_BOUND_KEYS = {"min", "max"}


class MotorTargetsError(ValueError):
    """The acceptance metrics are missing, unreadable or lack a needed bound."""


@dataclass(frozen=True)
class MotorTargets:
    """The pack's owner-approved bounds, as the metrics file states them."""

    curve_fit_rmse_max: float
    curve_fit_max_error_max: float
    steady_state_winding_temperature_error_max_k: float
    energy_balance_closure_ratio_max: float


def _read_bound(section: dict, name: str, key: str) -> float:
    metric = section.get(name)
    if not isinstance(metric, dict) or set(metric) - _BOUND_KEYS or key not in metric:
        raise MotorTargetsError(
            f"acceptance/metrics.yaml packs.motor.{name}: expected a "
            f"{{min, max}} bound with '{key}' — the D-07 targets are incomplete"
        )
    return float(metric[key])


def load_pack_targets(metrics_path: Path | None = None) -> MotorTargets:
    """The `packs.motor` section of the metrics file, typed."""
    path = metrics_path or _DEFAULT_METRICS
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise MotorTargetsError(
            f"the motor pack needs the owner-approved D-07 targets from "
            f"acceptance/metrics.yaml (run from the repository checkout): {exc}"
        ) from exc
    except yaml.YAMLError as exc:
        raise MotorTargetsError(f"{path} is not valid YAML: {exc}") from exc

    packs = raw.get("packs") if isinstance(raw, dict) else None
    section = packs.get("motor") if isinstance(packs, dict) else None
    if not isinstance(section, dict):
        raise MotorTargetsError(
            f"{path}: no packs.motor section — the D-07 targets are not applied"
        )

    return MotorTargets(
        curve_fit_rmse_max=_read_bound(section, "two_node_curve_fit_rmse_k", "max"),
        curve_fit_max_error_max=_read_bound(section, "two_node_curve_fit_max_error_k", "max"),
        steady_state_winding_temperature_error_max_k=_read_bound(
            section, "steady_state_winding_temperature_error_k", "max"
        ),
        energy_balance_closure_ratio_max=_read_bound(
            section, "energy_balance_closure_ratio", "max"
        ),
    )
