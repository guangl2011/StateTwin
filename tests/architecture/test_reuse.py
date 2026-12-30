"""Guard REQ-BES-04: the battery pack is reused, never forked or modified.

The ThermoPulse work added a second pack (``twinpacks/gen``) and the
``thermopulse-dynamic`` reference system alongside the battery pack. The
requirement is that this generator work leaves the battery pack unchanged:
the same pack version must run in the ThermoPulse and the future PowerHubX
reference systems with no code change (PRODUCT_DESIGN_SPEC.md REQ-BES-04).

The check freezes a sha256 digest per battery-pack file. It is a checked-in
baseline rather than a live ``git log`` query on purpose: CI checkouts can
be shallow, and the point of an architecture test is to fail on the diff
under review, not to re-derive history. When a change to the pack is
deliberate, the baseline is regenerated and reviewed in the same pull
request — updating it is a visible, discussable act, never a silent one
(AGENTS.md hard rule 3).

Baseline provenance: the last commit that touched
``src/statetwin/twinpacks/bess`` is d4f50c1 (I03-6, REQ-BES-03). At the
time this test was written the pack tree at d4f50c1 was byte-identical to
main e813beb (``git diff --stat d4f50c1 main -- src/statetwin/twinpacks/bess``
is empty), so the digests below are the pack as the ThermoPulse reference
system inherited it.

The one deliberate exception: ``model_card.py`` was regenerated at I05-7
(G1 evidence package) to record the owner-approved G1 target relaxation as
a known limitation, as the ``acceptance/metrics.yaml`` bess comment
directs. The card is documentation of the pack, not model code; the
digest below is its I05-7 content.

Second deliberate change (2026-12-30): ``model.py`` divided the current by
3600 twice, so charge moved 3600 times too slowly. The equation in
``model.py`` and its statement in ``model_card.py`` were corrected and both
digests regenerated. tests/physics/test_bess_charge_balance.py proves the
rate from plain arithmetic.

Third deliberate change (2026-12-30): ``cells.py`` adds a real cell with
published values, and ``model.py``, ``module.py`` and ``parameters.py`` accept
its measured voltage curve. The default pack's equations are unchanged.

The self-verification tests follow ``test_readonly.py``: synthetic
violations in ``tmp_path`` prove the check would really fail.

I07-7 (PowerHubX) extends the guard to the reuse it was written for: the
battery pack class the powerhubx-flex reference system imports must
resolve into this frozen tree, the pack version the I05 holdout wiring
constructs must be the version PowerHubX instantiates, and the
repository must ship no second battery pack a fork could hide in. The
PowerHubX-facing runtime proof lives in
tests/scenario/test_powerhubx_reference_system.py.
"""

import hashlib
import inspect
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BESS_PACK = REPO / "src" / "statetwin" / "twinpacks" / "bess"

# Frozen at d4f50c1 (I03-6, "cell-to-module scaling with spread",
# authored 2026-12-18T01:25:30Z) — the last bess-pack change before the
# ThermoPulse reference system was built. sha256 of each file's bytes,
# keyed by path relative to the pack directory.
BESS_BASELINE: dict[str, str] = {
    "OBSERVABILITY.md": "b69ecc58f637fdd4e0b3da7e03bfd1a1e68bb6650fc06fbae493d009e5237040",
    "__init__.py": "9abf3ed3d33ec8c5bf48b1bbdea4b7baf43256ef447a3147a97f8badf89b2054",
    "cells.py": "9f80d75df1234afce24d92874810329d78c59c476db44b43a403f56fc629d1b8",
    "model.py": "87b49bfc3b5c79f46059b406c47f5b6cb899d58065b0641110108106f2eb37a9",
    "model_card.py": "6a056b41ef42604c37da37f969037d3b03c2492f4755eca64284ca354456f8e3",
    "module.py": "fedd23a7f2fc8cc1b96f8f6bfbcc1706330d0fb92ed536ac8186ff82fe416982",
    "observability.py": "567b111229b435509acfbe59f24a4761e1569f4216fe50b2be80f2324e3335d4",
    "pack.yaml": "07afff2a1cb06fdb485d96460f882b74a1a9778b410e16b1a7e280661f651e55",
    "parameters.py": "bf3af6a2e2ffa2750edf7c9de37b3e0facc0bc89fc662c1899fffe3eaefecf98",
    "power_limits.py": "9641b51da133b756858573e29f2196b4f7dfe3dff1df0bd79cbc5f90e1e8e1e8",
}

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pack_files(pack_dir: Path) -> dict[str, str]:
    """Digest every pack source file, keyed by path relative to ``pack_dir``.

    ``__pycache__`` directories are Python's bytecode caches, not pack
    files (they are gitignored): importing the package creates them
    mid-suite, so the walk must skip them or the guard would fail on its
    own test run.
    """
    actual: dict[str, str] = {}
    for path in sorted(pack_dir.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            actual[str(path.relative_to(pack_dir))] = _digest(path)
    return actual


def pack_violations(pack_dir: Path, baseline: dict[str, str]) -> list[str]:
    """Return every way ``pack_dir`` differs from ``baseline``.

    Pure so the self-verification tests can point it at synthetic trees.
    """
    found: list[str] = []
    actual = _pack_files(pack_dir)
    for name, expected in sorted(baseline.items()):
        if name not in actual:
            found.append(f"missing: {name}")
        elif actual[name] != expected:
            found.append(f"modified: {name}")
    for name in sorted(actual):
        if name not in baseline:
            found.append(f"unexpected file: {name}")
    return found


@pytest.mark.req("REQ-BES-04")
def test_battery_pack_files_are_unchanged():
    assert pack_violations(BESS_PACK, BESS_BASELINE) == [], (
        "the battery pack must run unchanged in every reference system "
        "(REQ-BES-04); if the change is deliberate, regenerate "
        "BESS_BASELINE and get it reviewed in this pull request"
    )


def test_the_baseline_covers_the_whole_pack():
    # A file present but absent from the baseline would be silently
    # unguarded, so coverage itself is asserted, not assumed.
    assert set(_pack_files(BESS_PACK)) == set(BESS_BASELINE)


def test_the_baseline_entries_are_sha256_hex():
    for name, digest in BESS_BASELINE.items():
        assert _SHA256.fullmatch(digest), f"{name}: baseline entry is not a sha256 hex digest"


@pytest.mark.parametrize(
    ("written", "baseline", "expected"),
    [
        # Changed content against the frozen digest.
        ({"model.py": "class Tampered: ..."}, {"model.py": "0" * 64}, ["modified: model.py"]),
        # Matching content plus a file the pack never shipped.
        (
            {"model.py": "real", "extra.py": "x = 1\n"},
            {"model.py": hashlib.sha256(b"real").hexdigest()},
            ["unexpected file: extra.py"],
        ),
    ],
)
def test_the_check_catches_violations(tmp_path, written, baseline, expected):
    for name, text in written.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert pack_violations(tmp_path, baseline) == expected


def test_the_check_catches_a_missing_file(tmp_path):
    violations = pack_violations(tmp_path, {"model.py": "0" * 64})
    assert violations == ["missing: model.py"]


def test_the_check_passes_on_a_matching_tree(tmp_path):
    (tmp_path / "model.py").write_bytes(b"content")
    assert pack_violations(tmp_path, {"model.py": hashlib.sha256(b"content").hexdigest()}) == []


# --- I07-7: the I05 pack version is what PowerHubX runs (REQ-BES-04) ---------

# The powerhubx-flex reference system (I07-5) instantiates the battery
# pack by class. These checks bind that import to the I05 provenance:
# the class must resolve into the frozen tree (no shadowing copy higher
# on sys.path), the version the I05 holdout wiring constructs must be
# the version PowerHubX instantiates and the one pack.yaml declares,
# and the repository must carry no second battery pack a fork could
# hide in.

TWINPACKS = REPO / "src" / "statetwin" / "twinpacks"


def _battery_pack_dirs(twinpacks_dir: Path) -> list[str]:
    """Pack directories whose ``pack.yaml`` declares ``device_type: battery``.

    Pure so the self-verification test can point it at a synthetic tree.
    """
    found: list[str] = []
    for declaration in sorted(twinpacks_dir.glob("*/pack.yaml")):
        text = declaration.read_text(encoding="utf-8")
        if re.search(r"^device_type:\s*battery\s*$", text, re.MULTILINE):
            found.append(declaration.parent.name)
    return found


@pytest.mark.req("REQ-BES-04")
def test_the_pack_class_powerhubx_imports_resolves_into_the_frozen_tree():
    from statetwin.twinpacks.bess import BatteryEstimatorPack

    assert BatteryEstimatorPack.__module__.startswith("statetwin.twinpacks.bess")
    source = Path(inspect.getfile(BatteryEstimatorPack)).resolve()
    assert source.is_relative_to(BESS_PACK.resolve())
    assert pack_violations(BESS_PACK, BESS_BASELINE) == []


@pytest.mark.req("REQ-BES-04")
def test_the_i05_wired_pack_version_is_what_powerhubx_runs():
    from statetwin.evaluation.holdout import bess_wiring
    from statetwin.twinpacks.bess import BatteryEstimatorPack

    # The pack the I05 holdout wiring constructs — the wiring the G1
    # evidence scored — must be the same class and version the
    # powerhubx-flex chain instantiates.
    wired = bess_wiring().pack_factory()
    assert type(wired) is BatteryEstimatorPack
    # The declaration of record the digest baseline freezes names the
    # version; the wired pack's declared info must agree with it and
    # with a directly instantiated pack.
    declared = next(
        line.split(":", 1)[1].strip()
        for line in (BESS_PACK / "pack.yaml").read_text(encoding="utf-8").splitlines()
        if line.startswith("version:")
    )
    assert wired.info.version == declared == BatteryEstimatorPack().info.version


@pytest.mark.req("REQ-BES-04")
def test_the_repo_ships_the_battery_pack_only_under_bess():
    assert _battery_pack_dirs(TWINPACKS) == ["bess"]


def test_the_fork_scan_catches_a_second_battery_pack(tmp_path):
    fork = tmp_path / "battery_fork"
    fork.mkdir()
    (fork / "pack.yaml").write_text("device_type: battery\n", encoding="utf-8")
    assert _battery_pack_dirs(tmp_path) == ["battery_fork"]
