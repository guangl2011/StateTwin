"""Release notes assembly (I06-8, REQ-REL-02).

Each release carries a changelog, model cards, evidence levels and known
weaknesses. The model-card and evidence content is not re-written here:
the release notes embed the same live card sections the G1 evidence
assembler renders (`g1_evidence._card_section`), so the notes cannot
drift from the pack code they describe — the same one-source-of-truth
rule the G1 package follows.

The changelog is the only hand-written input, and it is checked: a
release whose version has no changelog section fails the build instead
of shipping with silent, missing notes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from statetwin.evaluation.g1_evidence import GateCards, _card_section
from statetwin.twinpacks.bess import BatteryEstimatorPack
from statetwin.twinpacks.bess.model_card import model_card as bess_card
from statetwin.twinpacks.gen import GeneratorEstimatorPack
from statetwin.twinpacks.gen.model_card import model_card as gen_card

_SECTION = re.compile(r"^## \[(?P<version>[^\]]+)\][^\n]*\n(?P<body>.*?)(?=^## \[|\Z)", re.M | re.S)


class ReleaseError(Exception):
    """A release cannot be assembled as asked."""


class ChangelogError(ReleaseError):
    """The changelog does not carry a section for this version."""


class VersionMismatchError(ReleaseError):
    """The release version does not match the installed package."""


def parse_changelog(text: str) -> dict[str, str]:
    """Split a Keep-a-Changelog file into ``{version: section body}``."""
    return {m["version"].strip(): m["body"].strip() for m in _SECTION.finditer(text)}


def changelog_entry(text: str, version: str) -> str:
    """The one release's changelog section; fails loudly when absent."""
    sections = parse_changelog(text)
    try:
        return sections[version]
    except KeyError:
        raise ChangelogError(f"the changelog has no section for version {version}") from None


def _live_cards() -> GateCards:
    """Both wired packs' cards, built live — the G1 assembler's rule."""
    return {
        "bess": bess_card(BatteryEstimatorPack()),
        "engine": gen_card(GeneratorEstimatorPack()),
    }


def assemble_release_notes(
    release_version: str,
    *,
    changelog_text: str,
    out_dir: str | Path,
    holdout_json: str | Path | None = None,
    g4_evidence_path: str | Path | None = None,
    installed_version: str | None = None,
) -> Path:
    """Write ``RELEASE_NOTES.md`` for one release version and return its path.

    The notes carry the version's changelog section, then every wired
    pack's model card — evidence level and known weaknesses included —
    built live from the pack code. With a holdout output, the G1
    evidence document is appended so the release states its own gate
    evidence. With ``g4_evidence_path`` (I08-6), the assembled G4
    evidence package is appended the same way — read from the checked-in
    docs/g4/G4_EVIDENCE.md, never regenerated here, so the release notes
    quote the package the owner's G4 decision reads. Nothing is
    recomputed or re-judged here.
    """
    # The release workflow passes the tag-derived version; when it is not
    # supplied (tests, local drafts) there is nothing to enforce against.
    if installed_version is not None and installed_version != release_version:
        raise VersionMismatchError(
            f"release version {release_version} does not match the installed package "
            f"version {installed_version}"
        )
    entry = changelog_entry(changelog_text, release_version)

    lines = [
        f"# StateTwin {release_version} — release notes",
        "",
        "## What changed",
        "",
        entry,
        "",
        "## Model cards, evidence levels and known weaknesses",
        "",
        "The cards below are built live from the pack code at assembly time,",
        "the same way the G1 evidence package builds them. Every pack is",
        "evidence level E1: validated in simulation only — never real-world",
        "accuracy (AGENTS.md rule 11).",
        "",
    ]
    for pack_key, card in _live_cards().items():
        lines.append(_card_section(pack_key, card))

    if holdout_json is not None:
        from statetwin.evaluation.g1_evidence import build_g1_evidence_markdown

        output = json.loads(Path(holdout_json).read_text(encoding="utf-8"))
        lines.append(build_g1_evidence_markdown(output, cards=_live_cards()))

    if g4_evidence_path is not None:
        lines.append(Path(g4_evidence_path).read_text(encoding="utf-8"))

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "RELEASE_NOTES.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
