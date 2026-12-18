"""Observability analysis for the battery estimator pack (I03-4, REQ-PCK-03).

The question: which states can the two sensors (terminal voltage, surface
temperature) actually determine, and where does determinability degrade?

Method under test (stated fully in the generated report):

1. Response index per state. Perturb one initial state by a documented
   amount, simulate the pack over a fixed window at an operating point,
   and compare the measurement response with the assumed sensor noise.
   The index is the response amplitude of a matched detector in units of
   the noise amplitude; states are classified determinable (>= 3),
   weak (>= 1) or undeterminable (< 1).
2. Steady-state thermal separation. At thermal steady state the core is
   separated from the measured surface only by q * Rcs; when that
   separation is below the temperature noise, the core temperature is
   not separately determinable.
3. Flat-OCV what-if. The shipped pack uses a linear OCV placeholder, so
   the LFP plateau cannot appear in it; the analysis reruns the response
   index with a reduced OCV slope of plateau order to quantify the weak
   region the real LFP curve (I03-3) will introduce.

An undeterminable state is reported as undeterminable — the analysis
never returns a stand-in value (AGENTS.md rule 6).
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from statetwin.twinpacks.bess import BatteryConfig, BatteryEstimatorPack
from statetwin.twinpacks.bess import observability as obs

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "src" / "statetwin" / "twinpacks" / "bess" / "OBSERVABILITY.md"


def _start(soc: float, current: float, ambient: float = 298.15) -> list[float]:
    """Cold-start state: surface and core at ambient, V1 at its steady state."""
    pack = BatteryEstimatorPack()
    r1 = pack.config().r1
    return [soc, current * r1, ambient, ambient]


@pytest.mark.req("REQ-PCK-03")
def test_every_state_gets_a_verdict_and_no_value_is_invented():
    """The analysis classifies all four states; it carries no state estimate."""
    pack = BatteryEstimatorPack()
    result = obs.analyse_point(pack, _start(0.5, 50.0), current_a=50.0, ambient_K=298.15)
    assert {v.state for v in result.states} == set(obs.STATES)
    assert {v.verdict for v in result.states} <= {"determinable", "weak", "undeterminable"}
    # "reported as undeterminable, not guessed": the result type carries a
    # classification, never a stand-in state value.
    names = {f.name for f in dataclasses.fields(obs.StateVerdict)}
    assert names == {"state", "index", "verdict"}


@pytest.mark.req("REQ-PCK-03")
def test_state_with_no_measurement_sensitivity_is_undeterminable():
    """Zero OCV slope: SOC provably cannot be seen; the analysis must say so."""
    pack = BatteryEstimatorPack(BatteryConfig(d_ocv_d_soc=0.0))
    result = obs.analyse_point(pack, _start(0.5, 50.0), current_a=50.0, ambient_K=298.15)
    verdict = result.verdict("soc")
    assert verdict == "undeterminable"
    assert result.verdict_of("soc").index == pytest.approx(0.0)


@pytest.mark.req("REQ-PCK-03")
def test_soc_determinable_with_the_shipped_linear_ocv():
    pack = BatteryEstimatorPack()
    for soc in (0.1, 0.5, 0.9):
        for current in (-50.0, 10.0, 100.0):
            result = obs.analyse_point(
                pack, _start(soc, current), current_a=current, ambient_K=298.15
            )
            assert result.verdict("soc") == "determinable", (soc, current)


@pytest.mark.req("REQ-PCK-03")
def test_flat_ocv_whatif_shows_the_lfp_plateau_weak_region():
    """With a plateau-order OCV slope the SOC response sinks below the noise."""
    plateau = obs.plateau_whatif_config()
    pack = BatteryEstimatorPack(plateau)
    result = obs.analyse_point(pack, _start(0.5, 50.0), current_a=50.0, ambient_K=298.15)
    assert result.verdict("soc") in {"weak", "undeterminable"}
    # and the plateau slope must really be much flatter than the shipped one
    assert plateau.d_ocv_d_soc < BatteryConfig().d_ocv_d_soc / 5.0


@pytest.mark.req("REQ-PCK-03")
def test_polarisation_voltage_is_determinable_through_its_transient():
    pack = BatteryEstimatorPack()
    result = obs.analyse_point(pack, _start(0.5, 50.0), current_a=50.0, ambient_K=298.15)
    assert result.verdict("polarisation_voltage") == "determinable"


@pytest.mark.req("REQ-PCK-03")
def test_surface_temperature_is_directly_determinable():
    pack = BatteryEstimatorPack()
    result = obs.analyse_point(pack, _start(0.5, 50.0), current_a=50.0, ambient_K=298.15)
    assert result.verdict("surface_temperature") == "determinable"


@pytest.mark.req("REQ-PCK-03")
def test_steady_state_core_separation_falls_with_current():
    """The core-surface separation q*Rcs shrinks with I^2; below the noise
    the core temperature is not separately determinable at steady state."""
    pack = BatteryEstimatorPack()
    rows = obs.steady_state_separation(pack, currents=(0.0, 10.0, 50.0, 100.0))
    by_current = {row.current_a: row for row in rows}
    assert by_current[0.0].verdict == "undeterminable"
    assert by_current[100.0].verdict == "determinable"
    assert by_current[100.0].separation_K > by_current[10.0].separation_K
    # the crossing point must match the closed form I* = sqrt(sigma_T / ((R0+R1)*Rcs))
    c = pack.config()
    threshold = (c.r0 + c.r1) * c.rcs
    assert obs.separation_threshold_current(pack) == pytest.approx(
        (obs.DEFAULT_NOISE.temperature_std_K / threshold) ** 0.5, rel=1e-9
    )


@pytest.mark.req("REQ-PCK-03")
def test_invalid_inputs_are_rejected_not_swallowed():
    pack = BatteryEstimatorPack()
    with pytest.raises(ValueError, match="unknown state"):
        obs.response_index(pack, _start(0.5, 50.0), "no_such_state", 50.0, 298.15)
    with pytest.raises(ValueError, match="perturbation"):
        obs.response_index(pack, _start(0.5, 50.0), "soc", 50.0, 298.15, perturbations={"soc": 0.0})
    with pytest.raises(ValueError, match="noise"):
        obs.response_index(
            pack,
            _start(0.5, 50.0),
            "soc",
            50.0,
            298.15,
            noise=obs.SensorNoise(voltage_std_V=0.0, temperature_std_K=0.5),
        )
    with pytest.raises(ValueError, match="window"):
        obs.response_index(pack, _start(0.5, 50.0), "soc", 50.0, 298.15, window_s=0.0)
    with pytest.raises(ValueError, match="window"):
        obs.response_index(pack, _start(0.5, 50.0), "soc", 50.0, 298.15, dt=-1.0)
    assert obs.classify(0.0) == "undeterminable"


@pytest.mark.req("REQ-PCK-03")
def test_report_is_checked_in_and_current():
    """The generated report artifact exists and matches regeneration (CI
    freshness, same convention as the schema export)."""
    assert REPORT.is_file(), "OBSERVABILITY.md has not been generated"
    assert REPORT.read_text(encoding="utf-8") == obs.render_report()


def test_report_states_its_method_and_is_honest_about_weak_regions():
    report = REPORT.read_text(encoding="utf-8")
    # method and evidence level are stated
    assert "Method" in report and "E1" in report
    # assumptions are labelled as assumptions
    assert "assumption" in report
    # the known weak regions are named, not hidden
    assert "plateau" in report and "flat" in report
    assert "steady state" in report and "low current" in report
    # no real-world accuracy claims (AGENTS.md rule 11): results are stated
    # as simulation-only, evidence level E1
    assert "simulation" in report.lower()
