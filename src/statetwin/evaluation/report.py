"""The evaluation report: metrics against acceptance targets (I04-9).

REQ-EVL-01: one command runs a pack on a scenario set and writes a JSON and
a Markdown report (`python -m statetwin.evaluation.report`).
REQ-EVL-02: the report shows error, range coverage, range width, abstention
rates and failures — per run, as the median and the worst 10% of runs.
REQ-EVL-03: pass/fail comes only from `acceptance/metrics.yaml`; a metric
the file sets no target for is reported as `unmeasured`, never judged.
REQ-EVL-04: every report records code version, pack version, scenario set,
seeds and dependency versions.

The mapping from computed statistics to target names is a naming convention
(rmse of state X is `{x}_rmse` or `{x}_rmse_{unit}`), not a target: the
bounds themselves exist only in the yaml file.
"""

from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path

from statetwin.contracts import PackInfo
from statetwin.evaluation.aggregate import AggregateScore, MetricStats, aggregate_runs
from statetwin.evaluation.evidence import claim_for_data_type
from statetwin.evaluation.metrics import (
    AcceptanceTargets,
    MetricTarget,
    load_acceptance_targets,
)
from statetwin.evaluation.runs import RunObservations, score_run

SCHEMA_VERSION = 1

# Dependencies whose versions a report records (REQ-EVL-04). statetwin is
# the code version itself; the rest shape the numbers.
_DEPENDENCIES = ("statetwin", "numpy", "scipy", "pydantic", "pyyaml")

# Common-target name -> the run-level statistic that measures it.
_COMMON_METRIC_SOURCES = {
    "interval_90_coverage": "coverage",
    "false_abstention": "abstention_rate",
    "out_of_range_flagged": "out_of_range_flagged_rate",
    "traceable_outputs": "traceable_rate",
}

_REPORT_JSON = "evaluation_report.json"
_REPORT_MD = "evaluation_report.md"


@dataclass(frozen=True)
class MetricResult:
    """One metric's value against its target (or the lack of one)."""

    name: str
    scope: str  # "pack" or "common"
    median: float | None
    worst_tail: float | None
    target_min: float | None = None
    target_max: float | None = None
    status: str = "unmeasured"  # "pass" | "fail" | "unmeasured"
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "scope": self.scope,
            "median": self.median,
            "worst_tail": self.worst_tail,
            "target_min": self.target_min,
            "target_max": self.target_max,
            "status": self.status,
            "reason": self.reason,
        }


# --- Provenance --------------------------------------------------------------


def _code_version() -> str | None:
    try:
        return package_version("statetwin")
    except PackageNotFoundError:  # pragma: no cover - only outside an install
        return None


def _git_commit() -> str | None:
    """The repository commit the report was produced from, when known."""
    repo_root = Path(__file__).resolve().parents[3]
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _dependency_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in _DEPENDENCIES:
        try:
            versions[name] = package_version(name)
        except PackageNotFoundError:
            continue  # an optional extra not installed for this report
    return versions


def _provenance(
    pack: PackInfo,
    scenario_names: Sequence[str],
    seeds: Sequence[int],
    data_type: str,
) -> dict:
    code_version = _code_version()
    return {
        "code_version": code_version,
        "git_commit": _git_commit(),
        "pack": {
            "name": pack.name,
            "version": pack.version,
            "device_type": pack.device_type,
            "evidence_level": pack.evidence_level,
        },
        "scenario_set": list(scenario_names),
        "seeds": list(seeds),
        "data_type": data_type,
        "claim": claim_for_data_type(data_type),
        "dependency_versions": _dependency_versions(),
    }


# --- Metrics against targets -------------------------------------------------


def evaluate_metrics(
    aggregate: AggregateScore,
    targets: AcceptanceTargets,
    *,
    pack_name: str,
    variable_units: Mapping[str, str],
) -> list[MetricResult]:
    """Compare computed metrics with the acceptance targets.

    Every computed metric is listed; a target in the yaml without a
    computed value is listed as unmeasured, and so is a computed metric the
    yaml sets no target for. Nothing else decides pass or fail.
    """
    lookup = _metric_lookup(aggregate, variable_units)

    results: list[MetricResult] = []
    for name, (stats, scope) in lookup.items():
        target = _target_for(targets, pack_name, name)
        results.append(_judge(name, stats, target, scope))

    # Targets the run did not measure at all (margin or holdout metrics, for
    # instance) stay visible in the report instead of vanishing.
    seen = set(lookup)
    for name in targets.common:
        if name not in seen:
            results.append(_unmeasured(name, "common"))
    pack_targets = targets.packs.get(pack_name, {})
    for name in pack_targets:
        if name not in seen:
            results.append(_unmeasured(name, "pack"))
    return results


def _metric_lookup(
    aggregate: AggregateScore, variable_units: Mapping[str, str]
) -> dict[str, tuple[MetricStats, str]]:
    """Map target-file metric names to computed statistics and their scope."""
    lookup: dict[str, tuple[MetricStats, str]] = {}
    for variable, metrics in aggregate.variables.items():
        rmse = metrics.get("rmse")
        if rmse is None:
            continue
        unit = variable_units.get(variable, "")
        names = [f"{variable}_rmse"]
        if unit:
            names.append(f"{variable}_rmse_{unit.lower()}")
        for name in names:
            lookup.setdefault(name, (rmse, "pack"))
    for target_name, metric in _COMMON_METRIC_SOURCES.items():
        stats = aggregate.run.get(metric)
        if stats is not None:
            lookup.setdefault(target_name, (stats, "common"))
    return lookup


def _target_for(targets: AcceptanceTargets, pack_name: str, name: str) -> MetricTarget | None:
    # A pack's own target wins over the common one; both come from the yaml.
    pack_target = targets.packs.get(pack_name, {}).get(name)
    if pack_target is not None:
        return pack_target
    return targets.common.get(name)


def _unmeasured(name: str, scope: str) -> MetricResult:
    return MetricResult(
        name=name,
        scope=scope,
        median=None,
        worst_tail=None,
        status="unmeasured",
        reason="the scenario set produced no value for this target",
    )


def _judge(name: str, stats: MetricStats, target: MetricTarget | None, scope: str) -> MetricResult:
    if target is None:
        return MetricResult(
            name=name,
            scope=scope,
            median=stats.median,
            worst_tail=stats.worst_tail,
            status="unmeasured",
            reason="acceptance/metrics.yaml sets no target for this metric",
        )
    median_reason = _bound_violation("median", stats.median, target)
    tail_reason = _bound_violation("worst 10% of runs", stats.worst_tail, target)
    if median_reason or tail_reason:
        reason = "; ".join(part for part in (median_reason, tail_reason) if part)
        return MetricResult(
            name=name,
            scope=scope,
            median=stats.median,
            worst_tail=stats.worst_tail,
            target_min=target.min,
            target_max=target.max,
            status="fail",
            reason=reason,
        )
    return MetricResult(
        name=name,
        scope=scope,
        median=stats.median,
        worst_tail=stats.worst_tail,
        target_min=target.min,
        target_max=target.max,
        status="pass",
        reason="the median and the worst 10% of runs meet the target",
    )


def _bound_violation(what: str, value: float, target: MetricTarget) -> str | None:
    if target.max is not None and value > target.max:
        return f"{what} {value:g} exceeds the maximum {target.max:g}"
    if target.min is not None and value < target.min:
        return f"{what} {value:g} is below the minimum {target.min:g}"
    return None


def report_status(metrics: Sequence[MetricResult]) -> str:
    """pass only when every measured metric passed; unmeasured keeps it honest."""
    if any(metric.status == "fail" for metric in metrics):
        return "fail"
    if not metrics or any(metric.status == "unmeasured" for metric in metrics):
        return "incomplete"
    return "pass"


# --- Report assembly and writers ----------------------------------------------


def build_report(
    *,
    pack: PackInfo,
    scenario_names: Sequence[str],
    seeds: Sequence[int],
    metrics_path: str,
    metrics_status: str,
    aggregate: AggregateScore,
    variable_units: Mapping[str, str],
    targets: AcceptanceTargets | None = None,
    data_type: str = "sandbox",
) -> dict:
    """Assemble the report dict from an aggregate and the acceptance targets."""
    metrics = (
        evaluate_metrics(aggregate, targets, pack_name=pack.name, variable_units=variable_units)
        if targets is not None
        else []
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "status": report_status(metrics),
        "provenance": _provenance(pack, scenario_names, seeds, data_type),
        "targets": {"file": metrics_path, "status": metrics_status},
        "scoring": {"unit": "run", "reported": ["median", "worst_10pct_tail"]},
        "n_runs": aggregate.n_runs,
        "aggregate": _aggregate_to_dict(aggregate),
        "metrics": [metric.to_dict() for metric in metrics],
    }


def _aggregate_to_dict(aggregate: AggregateScore) -> dict:
    return {
        "n_runs": aggregate.n_runs,
        "variables": {
            variable: {
                metric: {"median": stats.median, "worst_tail": stats.worst_tail}
                for metric, stats in metrics.items()
            }
            for variable, metrics in aggregate.variables.items()
        },
        "run": {
            metric: {"median": stats.median, "worst_tail": stats.worst_tail}
            for metric, stats in aggregate.run.items()
        },
    }


def render_markdown(report: Mapping) -> str:
    """The same report as Markdown: provenance, aggregates, targets."""
    provenance = report["provenance"]
    lines: list[str] = [
        "# StateTwin evaluation report",
        "",
        f"Status: **{report['status']}**"
        f" (targets: {report['targets']['file']}, {report['targets']['status']})",
        "",
        "## Provenance",
        "",
        f"- Code version: {provenance['code_version']}"
        f"{', commit ' + provenance['git_commit'] if provenance['git_commit'] else ''}",
        f"- Pack: {provenance['pack']['name']} v{provenance['pack']['version']}"
        f" ({provenance['pack']['device_type']}), evidence level "
        f"{provenance['pack']['evidence_level']}",
        f"- Scenario set: {', '.join(provenance['scenario_set'])}",
        f"- Seeds: {', '.join(str(seed) for seed in provenance['seeds'])}",
        f'- Data type: {provenance["data_type"]} — claim: "{provenance["claim"]}"',
        "- Dependency versions: "
        + ", ".join(
            f"{name} {value}" for name, value in sorted(provenance["dependency_versions"].items())
        ),
        f"- Runs: {report['n_runs']} (scored per run: median and worst 10%)",
        "",
        "## Aggregate",
        "",
        "| Variable | Metric | Median | Worst 10% |",
        "|---|---|---|---|",
    ]
    for variable, metrics in report["aggregate"]["variables"].items():
        for metric, stats in sorted(metrics.items()):
            lines.append(
                f"| {variable} | {metric} | {_fmt(stats['median'])} | {_fmt(stats['worst_tail'])} |"
            )
    lines.extend(["", "### Run-level", "", "| Metric | Median | Worst 10% |", "|---|---|---|"])
    for metric, stats in sorted(report["aggregate"]["run"].items()):
        lines.append(f"| {metric} | {_fmt(stats['median'])} | {_fmt(stats['worst_tail'])} |")
    lines.extend(
        [
            "",
            "## Targets",
            "",
            "| Metric | Scope | Target | Median | Worst 10% | Status |",
            "|---|---|---|---|---|---|",
        ]
    )
    for metric in report["metrics"]:
        bound = _fmt_bound(metric["target_min"], metric["target_max"])
        lines.append(
            f"| {metric['name']} | {metric['scope']} | {bound} "
            f"| {_fmt(metric['median'])} | {_fmt(metric['worst_tail'])} | {metric['status']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.4g}"


def _fmt_bound(minimum: float | None, maximum: float | None) -> str:
    if minimum is not None and maximum is not None:
        return f"{minimum:g}–{maximum:g}"
    if maximum is not None:
        return f"≤ {maximum:g}"
    if minimum is not None:
        return f"≥ {minimum:g}"
    return "—"


def write_reports(report: Mapping, out_dir: str | Path) -> tuple[Path, Path]:
    """Write the JSON and Markdown report; returns both paths (REQ-EVL-01)."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / _REPORT_JSON
    markdown_path = directory / _REPORT_MD
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, markdown_path


# --- The one command ---------------------------------------------------------


def _parse_settings(pairs: Sequence[str], what: str) -> dict[str, float]:
    parsed: dict[str, float] = {}
    for item in pairs:
        name, separator, raw = item.partition("=")
        if not separator or not name:
            raise SystemExit(f"{what} entries must be name=value, got {item!r}")
        try:
            parsed[name] = float(raw)
        except ValueError:
            raise SystemExit(f"{what} needs a number for {name!r}, got {raw!r}") from None
    return parsed


def _parse_string_map(pairs: Sequence[str], what: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in pairs:
        name, separator, value = item.partition("=")
        if not separator or not name or not value:
            raise SystemExit(f"{what} entries must be name=value, got {item!r}")
        parsed[name] = value
    return parsed


def _load_pack(spec: str):
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise SystemExit("--pack must be 'module:attribute' (a TwinPack class or instance)")
    try:
        module = importlib.import_module(module_name)
        attribute_value = getattr(module, attribute)
    except (ImportError, AttributeError) as error:
        raise SystemExit(f"cannot import pack {spec!r}: {error}") from None
    return attribute_value() if isinstance(attribute_value, type) else attribute_value


def _scenario_files(paths: Sequence[str]) -> list[str]:
    files: list[str] = []
    for path in paths:
        entry = Path(path)
        if entry.is_dir():
            files.extend(str(item) for item in sorted(entry.glob("*.yaml")))
        elif entry.is_file():
            files.append(str(entry))
        else:
            raise SystemExit(f"--scenarios path not found: {path}")
    if not files:
        raise SystemExit("--scenarios gave no scenario YAML files")
    return files


def main(argv: Sequence[str] | None = None) -> int:
    """Run a pack on a scenario set; write the JSON and Markdown report."""
    parser = argparse.ArgumentParser(
        prog="python -m statetwin.evaluation.report",
        description="Score a TwinPack on a scenario set against acceptance/metrics.yaml.",
    )
    parser.add_argument("--pack", required=True, help="pack as 'module:attribute'")
    parser.add_argument(
        "--scenarios", required=True, nargs="+", help="scenario YAML files or directories"
    )
    parser.add_argument("--seed", required=True, type=int, help="the run seed")
    parser.add_argument("--process-std", action="append", default=[], help="state=value")
    parser.add_argument("--measurement-std", action="append", default=[], help="state=value")
    parser.add_argument("--units", action="append", default=[], help="observable=SI-unit")
    parser.add_argument("--truth-map", action="append", default=[], help="observable=state-key")
    parser.add_argument("--inputs", action="append", default=[], help="input=value (default 0)")
    parser.add_argument("--metrics", default="acceptance/metrics.yaml")
    parser.add_argument("--out", default=".factory/evaluation")

    args = parser.parse_args(argv)
    # The harness pulls in sandbox and engine modules; keep them out of --help.
    from statetwin.evaluation.harness import FilterSettings, run_pack_on_scenarios

    pack = _load_pack(args.pack)
    filter_settings = FilterSettings(
        process_std=_parse_settings(args.process_std, "--process-std"),
        measurement_std=_parse_settings(args.measurement_std, "--measurement-std"),
    )
    scenario_files = _scenario_files(args.scenarios)

    runs = run_pack_on_scenarios(
        pack,
        scenario_files,
        seed=args.seed,
        filter_settings=filter_settings,
        measurement_units=_parse_string_map(args.units, "--units"),
        inputs=_parse_settings(args.inputs, "--inputs"),
        truth_map=_parse_string_map(args.truth_map, "--truth-map"),
    )
    scores = [
        score_run(
            RunObservations(
                pairs=run.pairs,
                steps=run.steps,
                out_of_domain_steps=run.out_of_domain_steps,
                out_of_domain_flagged=run.out_of_domain_flagged,
                n_estimates=run.n_estimates,
                n_traceable=run.n_traceable,
            )
        )
        for run in runs
    ]
    aggregate = aggregate_runs(scores)
    targets = load_acceptance_targets(args.metrics)
    report = build_report(
        pack=pack.info,
        scenario_names=[Path(path).name for path in scenario_files],
        seeds=[args.seed],
        metrics_path=str(args.metrics),
        metrics_status=str(targets.status or "unspecified"),
        aggregate=aggregate,
        variable_units=_parse_string_map(args.units, "--units"),
        targets=targets,
    )
    json_path, markdown_path = write_reports(report, args.out)
    print(f"wrote {json_path}")
    print(f"wrote {markdown_path}")
    print(f"status: {report['status']}")
    return 0


if __name__ == "__main__":  # pragma: no cover - manual runs
    sys.exit(main())
