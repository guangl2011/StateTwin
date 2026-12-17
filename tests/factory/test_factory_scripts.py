import json
import re
from pathlib import Path

import build_package
import pytest
import trace_reqs
import update_request
import verdict

ROOT = Path(__file__).resolve().parents[2]
ITEM = {"location": "a.py:1", "problem": "Wrong sign.", "fix": "Flip it."}


def review(**changes):
    return {"verdict": "approve", "summary": "Fine.", "must_fix": [], **changes}


@pytest.mark.parametrize("raw", ["", "not json", "null", "[]", '{"verdict": "lgtm"}'])
def test_unreadable_review_is_rejected(raw):
    with pytest.raises(ValueError):
        verdict.parse(raw)


def test_approval_with_must_fix_items_becomes_changes_needed():
    assert verdict.parse(json.dumps(review(must_fix=[ITEM])))["verdict"] == "request_changes"


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (json.dumps(review()), 0),
        (json.dumps(review(verdict="request_changes", must_fix=[ITEM])), 1),
        (json.dumps(review(verdict="needs_decision")), 1),
        (json.dumps(review(verdict="request_changes", must_fix=["wrong shape"])), 1),
        ("", 1),
    ],
)
def test_only_a_clean_approval_passes(tmp_path, monkeypatch, raw, code):
    out = tmp_path / "comment.md"
    for key, value in {
        "REVIEW": raw,
        "COMMENTS": '{"comments": []}',
        "OWNER": "owner",
        "COMMENT_FILE": str(out),
    }.items():
        monkeypatch.setenv(key, value)
    assert verdict.main() == code
    assert out.read_text().strip()


def test_third_round_calls_the_owner():
    data = review(verdict="request_changes", must_fix=[ITEM])
    body = verdict.render(data, 0, "owner")
    assert "@owner" not in body
    comments = json.dumps({"comments": [{"body": body}, {"body": body}, {"body": "other"}]})
    assert verdict.earlier_rounds(comments) == 2
    assert "@owner" in verdict.render(data, 2, "owner")


@pytest.mark.parametrize("holdout", [{}, {"status": "fail"}, {"status": "not_built"}])
def test_gate_cannot_pass_without_holdout_evidence(holdout):
    assert update_request.gate_result("G1", "pass", holdout)[0] == "Not passed"


def test_gate_with_evidence_still_goes_to_the_owner():
    result = update_request.gate_result("G1", "pass", {"status": "pass"})[0]
    assert result == "Ready for owner decision"
    assert update_request.gate_result("G1", "not_pass", {"status": "pass"})[0] == "Not passed"


def test_update_request_contains_buildable_work():
    data = {
        "status": "at_risk",
        "summary": "Two gaps.",
        "findings": ["No test for late data."],
        "decisions": [{"question": "Q?", "options": ["A", "B"], "recommendation": "A"}],
        "work_items": [
            {
                "title": "Test late data",
                "why": "Untested.",
                "requirements": ["REQ-ENG-05"],
                "acceptance": ["Late data is counted"],
            }
        ],
    }
    body = update_request.render(data, "weekly", {})
    for text in ("At risk", "Q?", "REQ-ENG-05", "- [ ] Late data is counted"):
        assert text in body
    with pytest.raises(ValueError):
        update_request.render(None, "weekly", {})


def test_spec_requirements_are_readable_and_all_links_are_known():
    result = trace_reqs.build(ROOT)
    assert result["total"] > 50
    assert result["unknown"] == []


def test_upload_package_is_complete_and_has_no_relative_links():
    text = build_package.build()
    for number in range(1, 9):
        assert f"## I0{number}: " in text
    for req in trace_reqs.requirements(ROOT):
        assert req in text
    assert not build_package.LINK.search(text)
    prose = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    assert re.findall(r"^# .*", prose, re.M) == [text.splitlines()[0]]
