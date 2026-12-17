import re
from pathlib import Path

import build_package
import trace_reqs

ROOT = Path(__file__).resolve().parents[2]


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
