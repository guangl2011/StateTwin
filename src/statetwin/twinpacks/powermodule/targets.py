"""The D-05 acceptance targets, read live from acceptance/metrics.yaml (I07-4).

No target is written in this pack: the owner-approved D-05 values live in
`acceptance/metrics.yaml` under `packs.power_module`, and the pack's
limits and model card read them from the file at build time, so a target
change by the owner flows through without an edit here (and a removed
target fails loudly instead of silently keeping a stale number).

The pack reads the YAML directly — the architecture rules allow a pack to
import only `contracts`, so the evaluation loader is not reachable from
here. The structure check below mirrors that loader's closed-bound policy:
a metric without {min, max}-shaped bounds is a metrics-file defect and
raises. The tests cross-check these parsed values against
`statetwin.evaluation.metrics.load_acceptance_targets`, so the two readers
cannot drift. The file sits at the repository root; an installed wheel
without the checkout raises a clear error instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

# .../src/statetwin/twinpacks/powermodule/targets.py -> repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_DEFAULT_METRICS = _REPO_ROOT / "acceptance" / "metrics.yaml"

_BOUND_KEYS = {"min", "max"}


class PowerModuleTargetsError(ValueError):
    """The acceptance metrics are missing, unreadable or lack a needed bound."""


@dataclass(frozen=True)
class PowerModuleTargets:
    """The pack's owner-approved bounds, as the metrics file states them."""

    junction_temperature_max_c: float
    zth_relative_error_max: float
    rthjc_min_k_per_w: float
    rthjc_max_k_per_w: float
    rainflow_example_exact_min: float
    thermal_cycle_count_mismatch_max: float


def _read_bound(section: dict, name: str, key: str) -> float:
    metric = section.get(name)
    if not isinstance(metric, dict) or set(metric) - _BOUND_KEYS or key not in metric:
        raise PowerModuleTargetsError(
            f"acceptance/metrics.yaml packs.power_module.{name}: expected a "
            f"{{min, max}} bound with '{key}' — the D-05 targets are incomplete"
        )
    return float(metric[key])


def load_pack_targets(metrics_path: Path | None = None) -> PowerModuleTargets:
    """The `packs.power_module` section of the metrics file, typed."""
    path = metrics_path or _DEFAULT_METRICS
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PowerModuleTargetsError(
            f"the power-module pack needs the owner-approved D-05 targets from "
            f"acceptance/metrics.yaml (run from the repository checkout): {exc}"
        ) from exc
    except yaml.YAMLError as exc:
        raise PowerModuleTargetsError(f"{path} is not valid YAML: {exc}") from exc

    packs = raw.get("packs") if isinstance(raw, dict) else None
    section = packs.get("power_module") if isinstance(packs, dict) else None
    if not isinstance(section, dict):
        raise PowerModuleTargetsError(
            f"{path}: no packs.power_module section — the D-05 targets are not applied"
        )

    return PowerModuleTargets(
        junction_temperature_max_c=_read_bound(section, "junction_temperature_max_c", "max"),
        zth_relative_error_max=_read_bound(section, "zth_curve_relative_error", "max"),
        rthjc_min_k_per_w=_read_bound(section, "steady_state_rthjc_k_per_w", "min"),
        rthjc_max_k_per_w=_read_bound(section, "steady_state_rthjc_k_per_w", "max"),
        rainflow_example_exact_min=_read_bound(
            section, "rainflow_reference_example_exact_match", "min"
        ),
        thermal_cycle_count_mismatch_max=_read_bound(
            section, "thermal_cycle_count_mismatch", "max"
        ),
    )
