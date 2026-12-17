"""Turn Claude's structured review into a PR comment and a pass/fail check.

Anything unexpected (no output, bad JSON, unknown verdict) fails the check.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MARKER = "<!-- statetwin-claude-verdict:{} -->"
VERDICTS = {
    "approve": "Approved",
    "request_changes": "Changes needed",
    "needs_decision": "Owner decision needed",
}
MAX_ROUNDS = 3


def parse(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("Claude returned no readable review") from exc
    if not isinstance(data, dict) or data.get("verdict") not in VERDICTS:
        raise ValueError("Claude returned no valid verdict")
    if not isinstance(data.get("must_fix"), list) or not str(data.get("summary", "")).strip():
        raise ValueError("Claude's review is incomplete")
    if data["verdict"] == "approve" and data["must_fix"]:
        data["verdict"] = "request_changes"
    return data


def render(data: dict, earlier_rounds: int, owner: str) -> str:
    verdict = data["verdict"]
    lines = [
        MARKER.format(verdict),
        f"## Claude review: {VERDICTS[verdict]}",
        "",
        data["summary"],
    ]
    if data["must_fix"]:
        lines += ["", "### Must fix"]
        for item in data["must_fix"]:
            lines.append(f"- `{item['location']}`: {item['problem']} **Resolve by:** {item['fix']}")
    if data.get("suggestions"):
        lines += ["", "### Suggestions (optional)"] + [f"- {s}" for s in data["suggestions"]]
    if data.get("not_checked"):
        lines += ["", f"**Not checked:** {data['not_checked']}"]
    if verdict == "needs_decision":
        lines += [
            "",
            f"@{owner} **Decision needed:** {data.get('decision_question') or 'see above'}",
        ]
    elif verdict == "request_changes" and earlier_rounds + 1 >= MAX_ROUNDS:
        lines += [
            "",
            f"@{owner} This is round {earlier_rounds + 1} without approval. "
            "Please check whether the task or the spec is the problem.",
        ]
    return "\n".join(lines) + "\n"


def earlier_rounds(comments_json: str) -> int:
    marker = MARKER.format("request_changes")
    return sum(marker in c.get("body", "") for c in json.loads(comments_json)["comments"])


def main() -> int:
    out = Path(os.environ["COMMENT_FILE"])
    owner = os.environ["OWNER"]
    try:
        data = parse(os.environ.get("REVIEW", ""))
        body = render(data, earlier_rounds(os.environ["COMMENTS"]), owner)
    except (ValueError, KeyError, TypeError) as exc:
        out.write_text(
            f"## Claude review: did not complete\n\n{exc}. "
            "The check fails until a review succeeds.\n",
            encoding="utf-8",
        )
        return 1
    out.write_text(body, encoding="utf-8")
    return 0 if data["verdict"] == "approve" else 1


if __name__ == "__main__":
    sys.exit(main())
