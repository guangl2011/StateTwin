"""Turn Claude's progress review into an update request (a GitHub issue body)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

STATUS = {"on_track": "On track", "at_risk": "At risk", "blocked": "Blocked"}
NEEDS_HOLDOUT = {"G1", "G2", "G3", "G4"}


def gate_result(mode: str, recommended: str, holdout: dict) -> tuple[str, str]:
    """Claude recommends; missing or failed holdout evidence always overrides."""
    if mode in NEEDS_HOLDOUT and holdout.get("status") != "pass":
        return "Not passed", f"holdout result is '{holdout.get('status', 'missing')}'"
    if recommended == "pass":
        return "Ready for owner decision", "Claude recommends passing"
    return "Not passed", "Claude does not recommend passing"


def render(data: dict, mode: str, holdout: dict) -> str:
    if not isinstance(data, dict) or data.get("status") not in STATUS:
        raise ValueError("Claude returned no valid progress review")
    lines = [f"**Status: {STATUS[data['status']]}**", "", data["summary"]]
    if mode.startswith("G"):
        result, why = gate_result(mode, data.get("gate_recommendation", ""), holdout)
        lines += ["", f"## Gate {mode}: {result}", "", f"Reason: {why}."]
        lines += ["", "| Condition | Met | Evidence |", "|---|---|---|"]
        for c in data.get("gate_conditions", []):
            lines.append(f"| {c['condition']} | {'Yes' if c['met'] else 'No'} | {c['evidence']} |")
    if data.get("findings"):
        lines += ["", "## Findings"] + [f"- {f}" for f in data["findings"]]
    if data.get("decisions"):
        lines += ["", "## Decisions for the owner"]
        for d in data["decisions"]:
            lines += ["", f"**{d['question']}**"]
            lines += [f"- {o}" for o in d["options"]]
            lines.append(f"- *Recommended:* {d['recommendation']}")
    if data.get("work_items"):
        lines += ["", "## Work for Obvious"]
        for n, w in enumerate(data["work_items"], 1):
            lines += ["", f"### {n}. {w['title']}", "", f"**Why:** {w['why']}"]
            if w.get("requirements"):
                lines.append(f"**Requirements:** {', '.join(w['requirements'])}")
            lines += ["", "**Done when:**"] + [f"- [ ] {a}" for a in w["acceptance"]]
        lines += [
            "",
            "---",
            "**Owner:** delete what you do not want, add the label `approved-for-build`, "
            "then paste this section into Autobuild.",
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    holdout_file = Path(".factory/holdout.json")
    holdout = json.loads(holdout_file.read_text()) if holdout_file.exists() else {}
    body = render(json.loads(os.environ.get("REVIEW") or "null"), os.environ["MODE"], holdout)
    Path(os.environ["BODY_FILE"]).write_text(body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
