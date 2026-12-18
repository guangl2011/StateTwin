"""Performance: one simulated hour of the battery reference system in
under 60 s (REQ-SBX-09, I03-7).

The requirement is stated on the CI machine; this sandbox is CI-class
(the I03-1 plant's own performance notes were measured on one). The test
runs the checked-in `bess-steady-discharge` development scenario — the
reference system's standard case — through the I02 machinery (topology
loader, runner, I02-5 load profiles) and asserts the wall-clock budget,
printing the measured time in its output so a run reports its own number:

    REQ-SBX-09: one simulated hour ran in 12.3 s (budget 60 s)

Skips cleanly when PyBaMM (the optional [sandbox] extra) is absent —
CI installs only [dev] — and runs for real with it installed.
"""

from __future__ import annotations

import time
from importlib.util import find_spec
from pathlib import Path

import pytest

from statetwin.sandbox.loads import create_load_profile
from statetwin.sandbox.runner import FixedStepRunner
from statetwin.sandbox.topology import load_scenario

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "src" / "statetwin" / "sandbox" / "scenarios"
DEV_DIR = SCENARIOS_DIR / "dev"

# Nameplate data shared with the estimator pack (twinpacks/bess): the
# nominal cell voltage for the W->A conversion.
NOMINAL_VOLTAGE_V = 3.2

BUDGET_S = 60.0  # REQ-SBX-09: one simulated hour in under 60 s

pytestmark = pytest.mark.skipif(
    find_spec("pybamm") is None,
    reason="pybamm is the optional [sandbox] extra (REQ-SBX-09); "
    "install with pip install -e '.[dev,sandbox]'",
)


def _load_inputs(spec):
    load = dict(spec.extra["load"])
    profile_name = load.pop("profile")
    load.pop("direction", None)
    profile = create_load_profile(profile_name, **load)

    def inputs(t_s: float) -> dict[str, float]:
        return {"battery.current": profile(t_s) / NOMINAL_VOLTAGE_V}

    return inputs


@pytest.mark.req("REQ-SBX-09")
def test_one_simulated_hour_of_the_battery_reference_system_runs_in_under_60_s(
    capsys: pytest.CaptureFixture,
) -> None:
    spec = load_scenario(DEV_DIR / "bess-steady-discharge.yaml", seed=0)
    system = spec.build_system()
    runner = FixedStepRunner(system, spec.run_config(), inputs=_load_inputs(spec))

    start = time.perf_counter()
    result = runner.run()
    wall_s = time.perf_counter() - start

    # The run must be the full simulated hour before the timing counts.
    assert len(result.times) == 3601
    assert result.times[-1] == pytest.approx(3600.0)

    print(f"\nREQ-SBX-09: one simulated hour ran in {wall_s:.1f} s (budget {BUDGET_S:.0f} s)")
    assert wall_s < BUDGET_S, (
        f"one simulated hour took {wall_s:.1f} s; REQ-SBX-09 allows under {BUDGET_S:.0f} s"
    )
