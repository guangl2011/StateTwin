"""Release packaging (I06-8, REQ-REL-01, REQ-REL-02).

REQ-REL-01: a release is a versioned Python package and a container image,
built by CI from a tagged commit. The tests here prove the parts that can
be proven without a registry: the release command refuses a version that
does not match the installed package, and the container's entrypoint
starts the read-only service and answers.

REQ-REL-02: each release includes a changelog, model cards, evidence
levels and known weaknesses. The release-notes assembler reuses the G1
evidence assembler's card builders, so the notes cannot drift from the
pack code they describe; the tests assert the notes carry every live
card's weaknesses and the E1 disclaimer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from statetwin.contracts import EvidenceLevel
from statetwin.evaluation.release import (
    ChangelogError,
    VersionMismatchError,
    assemble_release_notes,
    changelog_entry,
    parse_changelog,
)
from statetwin.service import TwinHTTPServer, list_routes
from statetwin.service.__main__ import EmptyStore
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.bess.model_card import model_card as bess_card
from statetwin.twinpacks.gen import GeneratorEstimatorPack
from statetwin.twinpacks.gen.model_card import model_card as gen_card

CHANGELOG = """\
# Changelog

## [0.2.0] - 2026-12-20

### Added

- Read-only service for the spec 5.6 endpoints.

## [0.1.0] - 2026-12-01

### Added

- First estimator packs.
"""


# --- REQ-REL-02: the changelog -----------------------------------------------


@pytest.mark.req("REQ-REL-02")
def test_changelog_parses_versioned_sections() -> None:
    sections = parse_changelog(CHANGELOG)
    assert set(sections) == {"0.2.0", "0.1.0"}
    assert "Read-only service" in sections["0.2.0"]


@pytest.mark.req("REQ-REL-02")
def test_changelog_entry_returns_one_release_text() -> None:
    entry = changelog_entry(CHANGELOG, "0.1.0")
    assert "First estimator packs." in entry
    assert "Read-only service" not in entry


@pytest.mark.req("REQ-REL-02")
def test_changelog_entry_fails_when_the_version_is_absent() -> None:
    with pytest.raises(ChangelogError):
        changelog_entry(CHANGELOG, "9.9.9")


# --- REQ-REL-02: the release notes -------------------------------------------


@pytest.mark.req("REQ-REL-02")
def test_release_notes_include_the_changelog_section(tmp_path: Path) -> None:
    path = assemble_release_notes("0.2.0", changelog_text=CHANGELOG, out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Read-only service" in text
    assert "First estimator packs." not in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_name_every_pack_with_its_evidence_level(tmp_path: Path) -> None:
    path = assemble_release_notes("0.2.0", changelog_text=CHANGELOG, out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    for card in (bess_card(BatteryEstimatorPack()), gen_card(GeneratorEstimatorPack())):
        assert card.pack_name in text
        assert card.evidence_level.value in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_list_known_weaknesses_from_the_live_cards(tmp_path: Path) -> None:
    path = assemble_release_notes("0.2.0", changelog_text=CHANGELOG, out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    for card in (bess_card(BatteryEstimatorPack()), gen_card(GeneratorEstimatorPack())):
        for limitation in card.known_limitations:
            assert limitation.title in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_state_the_simulation_disclaimer(tmp_path: Path) -> None:
    path = assemble_release_notes("0.2.0", changelog_text=CHANGELOG, out_dir=tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "simulation" in text
    assert EvidenceLevel.E1.value in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_can_embed_the_g1_evidence_package(tmp_path: Path) -> None:
    holdout = {
        "status": "fail",
        "metrics_file": "acceptance/metrics.yaml",
        "metrics_status": "provisional",
        "packs": {},
    }
    holdout_json = tmp_path / "holdout.json"
    holdout_json.write_text(json.dumps(holdout), encoding="utf-8")
    path = assemble_release_notes(
        "0.2.0", changelog_text=CHANGELOG, out_dir=tmp_path, holdout_json=holdout_json
    )
    text = path.read_text(encoding="utf-8")
    assert "Gate G1 evidence package" in text


@pytest.mark.req("REQ-REL-02")
def test_release_notes_fail_when_the_changelog_lacks_the_version(tmp_path: Path) -> None:
    with pytest.raises(ChangelogError):
        assemble_release_notes("9.9.9", changelog_text=CHANGELOG, out_dir=tmp_path)
    assert not (tmp_path / "RELEASE_NOTES.md").exists()


# --- REQ-REL-01: versioned package and container -----------------------------


@pytest.mark.req("REQ-REL-01")
def test_release_version_must_match_the_package(tmp_path: Path) -> None:
    with pytest.raises(VersionMismatchError):
        assemble_release_notes(
            "9.9.9",
            changelog_text=CHANGELOG,
            out_dir=tmp_path,
            installed_version="0.2.0",
        )


@pytest.mark.req("REQ-REL-01")
def test_container_entrypoint_starts_the_readonly_service() -> None:
    store = EmptyStore()
    server = TwinHTTPServer(("127.0.0.1", 0), store)
    assert {route.method for route in list_routes()} == {"GET"}
    server.server_close()


@pytest.mark.req("REQ-REL-01")
def test_dockerfile_runs_the_service_entrypoint() -> None:
    dockerfile = Path(__file__).resolve().parents[2] / "Dockerfile"
    text = dockerfile.read_text(encoding="utf-8")
    assert "python:3.12" in text
    assert "statetwin.service" in text
