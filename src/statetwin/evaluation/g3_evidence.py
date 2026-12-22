"""The G3 evidence package assembler (I07-8).

Gate G3 (docs/TEST_PLAN.md section 5) passes when the transformer and
power-module packs meet their targets on the holdout set, the powerhubx-flex
reference system runs from load to margin for all devices, and the battery
pack runs unchanged (the I07-7 reuse check). This module assembles the
evidence the owner reads to decide G3: it takes the holdout command's output
JSON plus the two I07 packs' live model cards and renders one Markdown
document with the verdicts quoted from the metrics file and the known
weaknesses stated beside them — the G1 package's shape, for the I07 packs.

It decides nothing and tunes nothing: a missed target is reported as a
miss with its numbers (BUILD_INSTRUCTIONS section 6, rule 1), an
unmeasured target stays visible for the review (REQ-EVL-03), and the
output carries no seed and no single-case results (SANDBOX.md section 7) —
the holdout command already guarantees that, and this module renders only
its per-pack totals.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from statetwin.twinpacks.powermodule.model_card import ModelCard as PowerModuleModelCard
from statetwin.twinpacks.transformer.model_card import ModelCard as TransformerModelCard

# The two wired I07 packs, in gate order. The cards' types are structural
# (the same pydantic shape); the union keeps both cards in one mapping.
GateCards = Mapping[str, TransformerModelCard | PowerModuleModelCard]

_STATUS_MARK = {"pass": "pass", "fail": "MISS", "unmeasured": "unmeasured"}

# The D-05 engineering-choice tolerances, flagged LEAST CERTAIN in
# acceptance/metrics.yaml (nothing there derives them from a standard).
# The package carries the flag over honestly: these bounds were the G1
# gate's own precedent to settle at scoring — the BESS relaxation was.
_LEAST_CERTAIN = (
    "zth_curve_relative_error",
    "steady_state_rthjc_k_per_w",
)


@dataclass(frozen=True)
class GateSummary:
    """The one-line verdict per pack, quoted from the holdout output."""

    pack_key: str
    pack_name: str
    pack_version: str
    device_type: str
    evidence_level: str
    n_runs: int
    status: str
    code_version: str | None


def _fmt(value: object) -> str:
    """A metric number for the table, or a dash when the run gave none."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value)


def _fmt_bound(metric: Mapping[str, object]) -> str:
    minimum, maximum = metric.get("target_min"), metric.get("target_max")
    if minimum is None and maximum is None:
        return "—"
    low = "≥" + _fmt(minimum) if minimum is not None else ""
    high = "≤" + _fmt(maximum) if maximum is not None else ""
    return " ".join(part for part in (low, high) if part)


def _pack_summaries(output: Mapping) -> list[GateSummary]:
    summaries = []
    for pack_key, pack in output.get("packs", {}).items():
        info = pack.get("pack", {})
        summaries.append(
            GateSummary(
                pack_key=pack_key,
                pack_name=str(info.get("name", "unknown")),
                pack_version=str(info.get("version", "unknown")),
                device_type=str(info.get("device_type", "unknown")),
                evidence_level=str(info.get("evidence_level", "unknown")),
                n_runs=int(pack.get("n_runs", 0)),
                status=str(pack.get("status", "unknown")),
                code_version=pack.get("code_version"),
            )
        )
    return summaries


def _metrics_table(pack: Mapping) -> str:
    """Every metric row, pass or miss or unmeasured, in the output's order."""
    header = (
        "| Metric | Median | Worst 10% of runs | Target | Status | Note |\n"
        "|---|---|---|---|---|---|\n"
    )
    rows = []
    for metric in pack.get("metrics", []):
        name = str(metric.get("name", "?"))
        mark = _STATUS_MARK.get(str(metric.get("status")), str(metric.get("status")))
        note = metric.get("reason", "") or "—"
        if name in _LEAST_CERTAIN:
            note = f"{note} — the target itself is marked LEAST CERTAIN (D-05)".strip(" —")
        rows.append(
            f"| `{name}` | {_fmt(metric.get('median'))} "
            f"| {_fmt(metric.get('worst_tail'))} | {_fmt_bound(metric)} "
            f"| {mark} | {note} |"
        )
    return header + "\n".join(rows) + "\n"


def _card_section(pack_key: str, card: TransformerModelCard | PowerModuleModelCard) -> str:
    """One pack's model card: identity, claims, and every known weakness."""
    lines = [
        f"### Model card — {card.pack_name} `{card.pack_version}` "
        f"(holdout key: `{pack_key}`, device: {card.device_type})",
        "",
        f"- **Evidence level:** {card.evidence_level.value} — the card's own "
        "disclaimers apply to every number in this package.",
        f"- **Intended use:** {card.intended_use}",
        f"- **Model form:** {card.model_form}",
        f"- **Data sources and licences:** {card.data_sources_and_licences}",
        "",
        "**Does not claim:**",
        "",
        *(f"- {claim}" for claim in card.does_not_claim),
        "",
        "**Known weaknesses:**",
        "",
    ]
    for limitation in card.known_limitations:
        lines.append(f"- **{limitation.title}** — {limitation.detail} ")
        lines.append(f"  (evidence: {limitation.evidence})")
    return "\n".join(lines) + "\n"


def build_g3_evidence_markdown(output: Mapping, *, cards: GateCards) -> str:
    """Render the G3 evidence document from a holdout output and the cards.

    Pure: the same holdout output and cards render the same document. The
    verdicts are quoted, never recomputed — pass/fail has one source of
    truth, the metrics file the holdout command judged.
    """
    summaries = _pack_summaries(output)
    overall = str(output.get("status", "unknown"))
    lines = [
        "# Gate G3 evidence package (I07-8)",
        "",
        "Assembled from the holdout command's output and the I07 packs' model",
        "cards. The owner decides G3; this package only states the evidence.",
        "",
        f"- **Holdout verdict (both packs):** {overall}",
        f"- **Judged by:** `{output.get('metrics_file', 'acceptance/metrics.yaml')}` "
        f"(status: {output.get('metrics_status', 'unspecified')})",
        "- **Scenario sets:** secret-seeded holdout runs (SANDBOX.md section 7); "
        "the seed and the individual cases are not in this package.",
        "- **Evidence level:** every result below is E1 — simulation only, "
        "never real-world accuracy (AGENTS.md rule 11).",
        "",
        "> **Run history.** The scored run below is the noise-injected holdout: "
        "the feed draws the I02-3 declared sensor noise — one additive "
        "Gaussian per sensor per step, at the wiring's published band — so "
        "`interval_90_coverage` measures real interval calibration against "
        "noisy observations. Two earlier demonstration runs stay on record, "
        "each superseded in turn: the 2026-12-19 original (seed 20261219) "
        "gave way to the 2026-12-21 propagation re-run because the scoring "
        "path had treated the power module's measured case offset as "
        "variance-free; the propagation re-run gives way to this run because "
        "the feed then injected no sensor noise, so truth sat inside every "
        "honest interval and coverage saturated (transformer 1.0000, power "
        "module 0.9975).",
        "",
        "## Holdout results",
        "",
        "| Pack | Device | Pack version | Runs | Verdict | Code version |",
        "|---|---|---|---|---|---|",
        *(
            f"| `{s.pack_key}` | {s.device_type} | {s.pack_version} | {s.n_runs} "
            f"| {s.status} | {s.code_version or 'unknown'} |"
            for s in summaries
        ),
        "",
    ]
    for pack_key, pack in output.get("packs", {}).items():
        info = pack.get("pack", {})
        lines.append(
            f"## `{pack_key}` — {info.get('name', 'unknown')} "
            f"({info.get('device_type', 'unknown')}) — verdict: {pack.get('status', 'unknown')}"
        )
        lines.append("")
        lines.append(_metrics_table(pack))
        lines.append("")
        card = cards.get(pack_key)
        if card is not None:
            lines.append(_card_section(pack_key, card))
        else:
            lines.append(
                f"### Model card — missing\n\nNo model card was supplied for "
                f"`{pack_key}`; the package is incomplete without it.\n"
            )
    lines.append(
        "## Gate reading\n\n"
        "- A **MISS** row is a target the pack did not meet on the holdout "
        "set; it is reported as found, never tuned away (BUILD_INSTRUCTIONS "
        "section 6, rule 1).\n"
        "- An **unmeasured** row is a target the holdout set produced no "
        "value for. For the power-module pack these are the D-05 datasheet "
        "rows — the Zth curve, the steady-state RthJC band, the rainflow "
        "example and the cycle-count mismatch are properties of the pack "
        "against its cited datasheet and the published ASTM example, proven "
        "by the pack's physics tests, not by a sandbox run; and "
        "`junction_temperature_max_c` is a physical limit, not an accuracy "
        "metric. Neither kind is a pass or a miss; the gate review decides "
        "how each is evidenced (REQ-EVL-03).\n"
        "- The rows marked **LEAST CERTAIN** (`zth_curve_relative_error`, "
        "`steady_state_rthjc_k_per_w`) carry D-05's own flag: the 10 % "
        "tolerances are engineering choices no standard derives. The G1 "
        "gate set the precedent for settling such bounds at scoring — the "
        "BESS relaxation was decided from its holdout memo then, and the "
        "same owner decision settles these at G3.\n"
        "- The known weaknesses above are the packs' own model cards, built "
        "live from the pack code at assembly time.\n"
        "- Beyond this package, gate G3 also reads the powerhubx-flex "
        "reference system's load-to-margin proof (I07-5) and the battery "
        "pack's reuse check (I07-7): the same battery pack version the G1 "
        "evidence scored must run the PowerHubX chain unchanged "
        "(tests/architecture/test_reuse.py pins it).\n"
    )
    return "\n".join(lines)


def assemble_g3_evidence(holdout_json: str | Path, *, out_dir: str | Path) -> Path:
    """Read a holdout output, build both I07 packs' cards live, write the package.

    The cards are built from the packs at assembly time, so the evidence
    cannot drift from the code it describes.
    """
    from statetwin.twinpacks.powermodule import PowerModuleEstimatorPack
    from statetwin.twinpacks.powermodule.model_card import model_card as power_module_card
    from statetwin.twinpacks.transformer import TransformerEstimatorPack
    from statetwin.twinpacks.transformer.model_card import model_card as transformer_card

    output = json.loads(Path(holdout_json).read_text(encoding="utf-8"))
    cards: GateCards = {
        "transformer": transformer_card(TransformerEstimatorPack()),
        "power_module": power_module_card(PowerModuleEstimatorPack()),
    }
    text = build_g3_evidence_markdown(output, cards=cards)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "G3_EVIDENCE.md"
    path.write_text(text, encoding="utf-8")
    return path
