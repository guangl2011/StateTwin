"""Observability analysis for the battery estimator pack (I03-4, REQ-PCK-03).

Which states can the two sensors — terminal voltage and surface
temperature — actually determine, and where does determinability
degrade? The analysis answers with three lenses, all stated in the
generated report (`OBSERVABILITY.md` next to this module):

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
returns classifications, never stand-in state values (AGENTS.md rule 6).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

# The pack's documented state order: x = [soc, V1, Tc, Ts].
STATES: tuple[str, ...] = (
    "soc",
    "polarisation_voltage",
    "core_temperature",
    "surface_temperature",
)
_STATE_INDEX = {name: index for index, name in enumerate(STATES)}

# pack.measure() returns [terminal_voltage, surface_temperature, soc, Tc];
# only the first two channels are sensors. The analysis must not treat the
# last two as measurements — they are the states themselves.
_N_SENSOR_CHANNELS = 2

REPORT_PATH = Path(__file__).resolve().parent / "OBSERVABILITY.md"


# Sensor assumptions (assumption: no sourced sensor specification exists yet).
# `independent_samples` is the number of effectively independent noise
# samples over the window: cell voltage sensor error is dominated by a
# slowly drifting offset, so many seconds of data do not average it away.
@dataclass(frozen=True)
class SensorNoise:
    """Assumed sensor noise, in amplitude and effective sample count."""

    voltage_std_V: float
    temperature_std_K: float
    independent_samples: float = 10.0


DEFAULT_NOISE = SensorNoise(voltage_std_V=0.02, temperature_std_K=0.5, independent_samples=10.0)

# One-perturbation sizes: a meaningful move of each state, not noise scale.
DEFAULT_PERTURBATIONS: dict[str, float] = {
    "soc": 0.05,  # 5 percentage points of SOC
    "polarisation_voltage": 0.1,  # 0.1 V of polarisation
    "core_temperature": 1.0,  # 1 K
    "surface_temperature": 1.0,  # 1 K
}

# Verdict thresholds in noise-sigma units: a response above 3 sigma is
# determinable, above 1 sigma weak, below that the state is not determinable.
DETERMINABLE_INDEX = 3.0
WEAK_INDEX = 1.0

WINDOW_S = 600.0
DT_S = 1.0


@dataclass(frozen=True)
class StateVerdict:
    """Classification of one state at one operating point — no state value."""

    state: str
    index: float
    verdict: str


@dataclass(frozen=True)
class PointResult:
    """All four state verdicts at one operating point."""

    soc: float
    current_a: float
    ambient_temperature_K: float
    window_s: float
    states: tuple[StateVerdict, ...]

    def verdict_of(self, state: str) -> StateVerdict:
        for entry in self.states:
            if entry.state == state:
                return entry
        raise ValueError(f"unknown state '{state}'; known states: {', '.join(STATES)}")

    def verdict(self, state: str) -> str:
        return self.verdict_of(state).verdict


@dataclass(frozen=True)
class SteadyStateSeparation:
    """Core-surface separation at thermal steady state for one current."""

    current_a: float
    separation_K: float
    verdict: str


def classify(index: float) -> str:
    if index >= DETERMINABLE_INDEX:
        return "determinable"
    if index >= WEAK_INDEX:
        return "weak"
    return "undeterminable"


def plateau_whatif_config() -> BatteryConfig:
    """The flat-region what-if: an OCV slope of plateau order.

    assumption: the LFP flat region has a slope of order 0.5-1 mV per %
    SOC, i.e. roughly 0.05-0.1 V across full SOC; 0.05 V is the low end.
    A sourced curve replaces this when I03-3 lands.
    """
    return BatteryConfig(d_ocv_d_soc=0.05)


def _sensor_trajectory(
    pack: BatteryEstimatorPack,
    x0: np.ndarray,
    current_a: float,
    ambient_K: float,
    window_s: float,
    dt: float,
) -> np.ndarray:
    """Sensor channels [V, Ts] sampled every dt over the window, t = 0 included."""
    x = np.array(x0, dtype=float)
    u = np.array([current_a, ambient_K])
    p = pack.parameter_vector()
    rows = [pack.measure(x, u, p)[:_N_SENSOR_CHANNELS]]
    for _ in range(int(round(window_s / dt))):
        x = pack.step(x, u, p, dt)
        rows.append(pack.measure(x, u, p)[:_N_SENSOR_CHANNELS])
    return np.array(rows)


def response_index(
    pack: BatteryEstimatorPack,
    x0: Sequence[float],
    state: str,
    current_a: float,
    ambient_K: float,
    *,
    noise: SensorNoise = DEFAULT_NOISE,
    perturbations: dict[str, float] = DEFAULT_PERTURBATIONS,
    window_s: float = WINDOW_S,
    dt: float = DT_S,
) -> float:
    """Noise-sigma amplitude of the sensor response to one state perturbation.

    The pack is simulated twice over the window — nominal, and with state
    `state` raised by its perturbation — and the difference between the two
    sensor channel trajectories is weighted by the inverse noise standard
    deviations. The index is the energy of that weighted response divided
    by the effective independent sample count, square-rooted: the response
    amplitude of a matched detector, in units of the noise amplitude.
    """
    if state not in _STATE_INDEX:
        raise ValueError(f"unknown state '{state}'; known states: {', '.join(STATES)}")
    if window_s <= 0 or dt <= 0:
        raise ValueError(f"window_s and dt must be positive, got {window_s} and {dt}")
    if noise.voltage_std_V <= 0 or noise.temperature_std_K <= 0:
        raise ValueError("noise standard deviations must be positive")
    if noise.independent_samples < 1:
        raise ValueError("independent_samples must be at least 1")
    delta = perturbations[state]
    if delta <= 0:
        raise ValueError(f"perturbation for {state} must be positive, got {delta}")

    nominal = _sensor_trajectory(
        pack, np.asarray(x0, dtype=float), current_a, ambient_K, window_s, dt
    )
    x0_perturbed = np.array(x0, dtype=float)
    x0_perturbed[_STATE_INDEX[state]] += delta
    perturbed = _sensor_trajectory(pack, x0_perturbed, current_a, ambient_K, window_s, dt)

    weighted = (perturbed - nominal) / np.array([noise.voltage_std_V, noise.temperature_std_K])
    return float(math.sqrt(float((weighted**2).sum()) / noise.independent_samples))


def analyse_point(
    pack: BatteryEstimatorPack,
    x0: Sequence[float],
    *,
    current_a: float,
    ambient_K: float,
    noise: SensorNoise = DEFAULT_NOISE,
    perturbations: dict[str, float] = DEFAULT_PERTURBATIONS,
    window_s: float = WINDOW_S,
    dt: float = DT_S,
) -> PointResult:
    verdicts = []
    for state in STATES:
        index = response_index(
            pack,
            x0,
            state,
            current_a,
            ambient_K,
            noise=noise,
            perturbations=perturbations,
            window_s=window_s,
            dt=dt,
        )
        verdicts.append(StateVerdict(state=state, index=index, verdict=classify(index)))
    return PointResult(
        soc=float(x0[0]),
        current_a=current_a,
        ambient_temperature_K=ambient_K,
        window_s=window_s,
        states=tuple(verdicts),
    )


def analyse_grid(
    pack: BatteryEstimatorPack,
    socs: Iterable[float],
    currents: Iterable[float],
    ambient_K: float = 298.15,
    **kwargs: Any,
) -> list[PointResult]:
    """Every (SOC, current) operating point in the grid, from the cold start."""
    return [
        analyse_point(
            pack,
            _cold_start(soc, current, ambient_K),
            current_a=current,
            ambient_K=ambient_K,
            **kwargs,
        )
        for soc in socs
        for current in currents
    ]


def _cold_start(soc: float, current_a: float, ambient_K: float = 298.15) -> list[float]:
    """Nominal start: V1 at its steady state, both nodes at ambient."""
    r1 = BatteryEstimatorPack().config().r1
    return [soc, current_a * r1, ambient_K, ambient_K]


def steady_state_separation(
    pack: BatteryEstimatorPack,
    currents: Iterable[float],
    ambient_K: float = 298.15,
    noise: SensorNoise = DEFAULT_NOISE,
) -> list[SteadyStateSeparation]:
    """Core-surface separation at thermal steady state, per current.

    At steady state V1 = I*R1, so the heat is q = I^2*(R0+R1) and the
    nodes separate by exactly q*Rcs. When that separation is below the
    temperature noise, the core temperature carries no information the
    surface measurement does not already have.
    """
    del ambient_K  # the separation does not depend on it
    c = pack.config()
    rows = []
    for current in currents:
        separation_K = current**2 * (c.r0 + c.r1) * c.rcs
        rows.append(
            SteadyStateSeparation(
                current_a=current,
                separation_K=separation_K,
                verdict=classify(separation_K / noise.temperature_std_K),
            )
        )
    return rows


def separation_threshold_current(
    pack: BatteryEstimatorPack, noise: SensorNoise = DEFAULT_NOISE
) -> float:
    """The current above which the steady-state separation reaches one sigma:
    I* = sqrt(sigma_T / ((R0+R1)*Rcs))."""
    c = pack.config()
    return math.sqrt(noise.temperature_std_K / ((c.r0 + c.r1) * c.rcs))


def render_report() -> str:
    """The generated report artifact (deterministic: no timestamps)."""
    pack = BatteryEstimatorPack()
    c = pack.config()
    socs = (0.1, 0.3, 0.5, 0.7, 0.9)
    currents = (-50.0, -25.0, -10.0, 0.0, 10.0, 25.0, 50.0, 100.0)
    grid = analyse_grid(pack, socs, currents)
    plateau_grid = analyse_grid(BatteryEstimatorPack(plateau_whatif_config()), (0.5,), (50.0,))
    zero_grid = analyse_grid(BatteryEstimatorPack(BatteryConfig(d_ocv_d_soc=0.0)), (0.5,), (50.0,))
    separation = steady_state_separation(pack, (0.0, 5.0, 10.0, 25.0, 50.0, 100.0))
    threshold = separation_threshold_current(pack)

    lines = [
        "# Battery pack observability report (I03-4, REQ-PCK-03)",
        "",
        f"Pack: battery-estimator {pack.info.version} · evidence level "
        f"{pack.info.evidence_level} · generated from the code by "
        "`statetwin.twinpacks.bess.observability` (regenerate with "
        "`python -m statetwin.twinpacks.bess.observability`; a CI test fails "
        "when this file is stale).",
        "",
        "## Question",
        "",
        "Which states can the two sensors — terminal voltage and surface",
        "temperature — determine, and where does determinability degrade?",
        "",
        "## Method",
        "",
        "1. **Response index per state.** At an operating point the pack is",
        "   simulated over a 600 s window (dt = 1 s) twice: nominal, and with",
        "   one initial state raised by its perturbation (SOC 0.05,",
        "   polarisation voltage 0.1 V, temperatures 1 K). The difference",
        "   between the two sensor-channel trajectories (terminal voltage,",
        "   surface temperature — the last two `measure` channels are the",
        "   states themselves, not sensors) is weighted by the inverse noise",
        "   and summarised as the response amplitude of a matched detector in",
        "   noise-sigma units. Verdicts: determinable >= 3, weak >= 1,",
        "   otherwise undeterminable.",
        "2. **Steady-state thermal separation.** At thermal steady state the",
        "   core is separated from the measured surface only by q*Rcs with",
        "   q = I^2*(R0+R1). When that separation is below the temperature",
        "   noise, the core temperature is not separately determinable from",
        "   the surface, whatever the filter does.",
        "3. **Flat-OCV what-if.** The shipped pack uses a linear OCV",
        "   placeholder with a constant slope, so the LFP plateau cannot",
        "   appear in its own response; lens 1 is rerun with a reduced slope",
        "   of plateau order to quantify the weak region the real LFP curve",
        "   (I03-3) will introduce.",
        "",
        "### Assumptions (no sourced sensor specification exists yet)",
        "",
        f"- Voltage sensor noise {DEFAULT_NOISE.voltage_std_V * 1000:.0f} mV standard deviation —",
        "  assumption: a cell-level measurement chain including calibration",
        f"- Temperature sensor noise {DEFAULT_NOISE.temperature_std_K:.1f} K standard",
        "  deviation — assumption",
        f"- {DEFAULT_NOISE.independent_samples:.0f} effectively independent noise samples over the",
        "  600 s window — assumption: sensor error is dominated by a slowly",
        "  drifting offset, so averaging a window does not reduce it much",
        "- Plateau OCV slope 0.05 V across full SOC — assumption: the LFP",
        "  flat region is of order 0.5-1 mV per % SOC; I03-3 replaces this",
        "  with a cited curve",
        "- Thermal parameters are the I03-2 assumptions (R0+R1 =",
        f" {(c.r0 + c.r1) * 1000:.2f} mOhm, Rcs = {c.rcs} K/W)",
        "",
        "## Results: response index over the operating grid",
        "",
        f"Grid: SOC {', '.join(str(s) for s in socs)} · current",
        f"{', '.join(str(i) for i in currents)} A · ambient 298.15 K · cold start.",
        "",
        "| State | Min index | Max index | Verdict range |",
        "|---|---|---|---|",
    ]
    for state in STATES:
        indexes = [point.verdict_of(state).index for point in grid]
        verdicts = {point.verdict(state) for point in grid}
        lines.append(
            f"| {state} | {min(indexes):.1f} | {max(indexes):.1f} | {', '.join(sorted(verdicts))} |"
        )
    lines += [
        "",
        "The index is uniform across the grid: every equation in the shipped",
        "pack is linear in the states, so a perturbation response does not",
        "depend on the operating point. Operating-point-dependent weak",
        "regions appear through nonlinearities the placeholders do not model",
        "yet — quantified for the two known ones below.",
        "",
        "Reading: the surface temperature is the only directly measured",
        "state — the other three are inferred. The polarisation voltage has",
        "the thinnest margin above the threshold (its response decays with",
        "the 10 s time constant, so a shorter window would drop it to weak);",
        "the core temperature is seen only through the slow surface response",
        "and the weak OCV temperature coefficient",
        f"({c.d_ocv_d_t * 1000:.1f} mV/K).",
        "",
        "## Weak region 1: the flat part of the LFP voltage curve",
        "",
        "Across most of its SOC window a real LFP curve is nearly flat:",
        "with the plateau what-if slope (0.05 V across full SOC) the SOC",
        f"response index falls from {grid[0].verdict_of('soc').index:.1f} to",
        f"{plateau_grid[0].verdict_of('soc').index:.2f} — past weak, into",
        "undeterminable — and the flat region spans most of the SOC range.",
        "There the state of charge cannot be determined from the terminal",
        "voltage at this noise level and must not be published (with the",
        "zero-slope bound the index is exactly",
        f"{zero_grid[0].verdict_of('soc').index:.1f}: no sensitivity means undeterminable,",
        "not a guessed value). The shipped linear OCV does not exhibit this",
        "weakness — it is a known gap until I03-3 sources the real curve.",
        "",
        "## Weak region 2: thermal steady state at low current",
        "",
        "At steady state the core-surface separation is I^2*(R0+R1)*Rcs,",
        "so it falls with the square of the current:",
        "",
        "| Current (A) | Separation (K) | Verdict |",
        "|---|---|---|",
    ]
    lines += [
        f"| {row.current_a:g} | {row.separation_K:.3f} | {row.verdict} |" for row in separation
    ]
    lines += [
        "",
        f"Above about {threshold:.0f} A the separation reaches one noise sigma;",
        "below that — idling, standby, the low-current end of the domain — the",
        "core temperature is not separately determinable from the surface",
        "temperature at thermal steady state.",
        "",
        "## What the pack publishes (REQ-PCK-03)",
        "",
        "- `surface_temperature`: measured directly — publish everywhere.",
        "- `polarisation_voltage`: determinable through its transient — publish.",
        "- `soc`: publish on the shipped linear OCV, but the flat LFP region",
        "  will push it to weak or undeterminable; the filter (I04) and the",
        "  model card (I03-8) must carry the published-SOC restriction, and",
        "  I03-3's curve decides where the boundary sits.",
        "- `cell_core_temperature_max`: determinable in transients and above",
        f" ~{threshold:.0f} A at steady state; below that it degenerates to the",
        "  surface temperature and must not be published separately.",
        "",
        "## Limits of this report",
        "",
        "- Evidence level E1: analysis of the estimator pack itself in",
        "  simulation; no real equipment, no real-world accuracy claim.",
        "- The response index assumes the stated noise model; a noisier or",
        "  biased sensor chain lowers every index.",
        "- Determinability here is about state observation, not parameter",
        "  identification: a wrong R0 or Rcs biases what the filter infers",
        "  even where the index is high.",
        "",
        "## Provenance",
        "",
        "| Test | Requirement |",
        "|---|---|",
        "| `tests/unit/test_bess_observability.py` | REQ-PCK-03 |",
        "",
    ]
    return "\n".join(lines)


def write_report(path: Path = REPORT_PATH) -> Path:
    """Generate the report artifact; used by the module entrypoint and CI."""
    path.write_text(render_report(), encoding="utf-8")
    return path


if __name__ == "__main__":
    write_report()
