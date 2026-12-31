"""Model card for the battery estimator pack (I03-8, REQ-PCK-06).

The card is a typed, loadable object, built from the pack's own code and
the merged I03-2/I03-3/I03-4 modules — not a hand-written document that
can silently drift from the code:

- identity and evidence level come from `pack.info`,
- every parameter entry (value, unit, uncertainty, source verbatim) is
  loaded from the pack's sourced table (I03-3, REQ-PCK-02),
- the operating domain is the pack's declared `domain()`,
- the known-limitation numbers are recomputed from the observability
  analysis (I03-4) at build time, and the tests recompute them again —
  a card contradicting the pack fails `validate_against`.

Evidence level E1: validated in simulation only (AGENTS.md rule 11).
The card states what the pack does NOT claim: no ageing estimation, and
nothing proven on real equipment (BUILD_INSTRUCTIONS sections 1 and 6).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.bess import observability as obs
from statetwin.twinpacks.bess.model import BatteryEstimatorPack
from statetwin.twinpacks.bess.parameters import SourcedParameter

# The observability report's plateau what-if operating point (SOC 0.5,
# 50 A discharge) — the same point the I03-4 report quotes for weak
# region 1, so the card's number is the report's number.
_PLATEAU_SOC = 0.5
_PLATEAU_CURRENT_A = 50.0


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The battery pack's model card (REQ-PCK-06): use, form, parameters,
    domain, limitations, disclaimers — checkable against the live pack."""

    model_config = ConfigDict(frozen=True)

    pack_name: str
    pack_version: str
    device_type: str
    evidence_level: EvidenceLevel
    intended_use: str
    model_form: str
    parameters: dict[str, SourcedParameter]
    operating_domain: OperatingDomain
    known_limitations: tuple[KnownLimitation, ...]
    does_not_claim: tuple[str, ...]
    data_sources_and_licences: str
    # The two observability weak-region numbers, recomputed at build time.
    soc_plateau_index: float
    steady_state_threshold_a: float

    def validate_against(self, pack: BatteryEstimatorPack) -> None:
        """Raise if the card contradicts the pack it documents.

        REQ-PCK-06 is only honest if the card cannot outlive the code it
        describes: a stale value, bound or evidence level is a ValueError,
        not a quiet mismatch.
        """
        problems: list[str] = []
        if self.pack_name != pack.info.name:
            problems.append(f"name: card says {self.pack_name!r}, pack says {pack.info.name!r}")
        if self.pack_version != pack.info.version:
            problems.append(
                f"version: card says {self.pack_version!r}, pack says {pack.info.version!r}"
            )
        if self.device_type != pack.info.device_type:
            problems.append(
                f"device_type: card says {self.device_type!r}, pack says {pack.info.device_type!r}"
            )
        if self.evidence_level != pack.info.evidence_level:
            problems.append(
                f"evidence level: card says {self.evidence_level!r}, "
                f"pack says {pack.info.evidence_level!r}"
            )

        pack_parameters = pack.parameters()
        for name in sorted(set(self.parameters) - set(pack_parameters)):
            problems.append(f"parameter '{name}' is not in the pack's table")
        for name, sourced in pack_parameters.items():
            entry = self.parameters.get(name)
            if entry is None:
                problems.append(f"parameter '{name}' is missing from the card")
            elif (
                entry.value != sourced.value
                or entry.unit != sourced.unit
                or entry.uncertainty != sourced.uncertainty
                or entry.source != sourced.source
            ):
                problems.append(f"parameter '{name}' disagrees with the pack's sourced table")

        if self.operating_domain != pack.domain():
            problems.append(
                f"operating domain: card says {self.operating_domain}, "
                f"pack declares {pack.domain()}"
            )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: BatteryEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack and I03-4 analysis."""
    # Weak region 1: SOC determinability on a plateau-order OCV slope —
    # the real LFP curve's flat region, quantified the way the I03-4
    # report quantifies it.
    plateau_index = obs.response_index(
        BatteryEstimatorPack(obs.plateau_whatif_config()),
        obs._cold_start(_PLATEAU_SOC, _PLATEAU_CURRENT_A),
        "soc",
        current_a=_PLATEAU_CURRENT_A,
        ambient_K=298.15,
    )
    # Weak region 2: the current above which the core separates from the
    # surface by more than one temperature-noise sigma at steady state.
    threshold_current = obs.separation_threshold_current(pack)

    limitations = (
        KnownLimitation(
            title="Flat part of the LFP voltage curve: SOC becomes undeterminable",
            detail=(
                "A real LFP open-circuit voltage is nearly flat across most of "
                "its SOC window. With a plateau-order OCV slope (0.05 V across "
                f"full SOC) the SOC response index falls to {plateau_index:.2f} "
                "— past weak, into undeterminable at the assumed sensor noise. "
                "In that region SOC cannot be determined from the terminal "
                "voltage and must not be published. The shipped linear OCV "
                "placeholder does not exhibit this weakness; it is a known gap "
                "until a cited LFP curve replaces it."
            ),
            evidence="I03-4 observability report (OBSERVABILITY.md), weak region 1",
        ),
        KnownLimitation(
            title="Core temperature not separately determinable at low-current steady state",
            detail=(
                "At thermal steady state the core is separated from the "
                "measured surface only by I^2*(R0+R1)*Rcs, which falls with "
                f"the square of the current: below about "
                f"{threshold_current:.0f} A it is smaller than the 0.5 K "
                "temperature noise, so the core temperature degenerates to "
                "the surface temperature and must not be published separately."
            ),
            evidence="I03-4 observability report (OBSERVABILITY.md), weak region 2",
        ),
        KnownLimitation(
            title="Polarisation voltage has the thinnest determinability margin",
            detail=(
                "Its response decays with the R1*C1 = 10 s time constant, so "
                "a measurement window shorter than the 600 s analysis window "
                "would drop it from determinable to weak."
            ),
            evidence="I03-4 observability report (OBSERVABILITY.md), results reading",
        ),
        KnownLimitation(
            title="Placeholder OCV and assumed parameter bands",
            detail=(
                "The OCV is a linear placeholder in SOC and core temperature "
                "(honest but crude), and every uncertainty band in the "
                "parameter table is a stated assumption, not a measurement "
                "(REQ-PCK-02). The weak OCV temperature coefficient "
                "(-0.3 mV/K) means the core temperature is seen mainly "
                "through the slow surface response."
            ),
            evidence="I03-2 model docstring; I03-3 sourced parameter table; "
            "I03-4 observability report",
        ),
        KnownLimitation(
            title="Sensor noise assumptions are unsourced",
            detail=(
                "The determinability analysis assumes 20 mV and 0.5 K sensor "
                "noise with 10 effectively independent samples per window; no "
                "sourced sensor specification exists yet. A noisier or biased "
                "measurement chain lowers every response index."
            ),
            evidence="I03-4 observability report (OBSERVABILITY.md), assumptions",
        ),
        KnownLimitation(
            title="Determinability is not parameter identification",
            detail=(
                "The response index classifies state observation, not "
                "parameter identification: a wrong R0 or Rcs biases what a "
                "filter infers even where the index is high."
            ),
            evidence="I03-4 observability report (OBSERVABILITY.md), limits of this report",
        ),
        KnownLimitation(
            title="Original provisional holdout targets were missed and relaxed at G1",
            detail=(
                "The provisional targets the pack was first scored against "
                "— SOC RMSE <= 0.03, cell core temperature RMSE <= 2.0 K, "
                "and the 85-95 % coverage band — were missed on the holdout "
                "set: flat-LFP OCV observability and equivalent-circuit "
                "parameter mismatch, the narrow-wrong-range defect the spec "
                "predicted for a single equivalent-circuit pack on LFP "
                "chemistry. The owner relaxed the targets at gate G1 "
                "(SOC RMSE <= 0.15, core temperature RMSE <= 3.0 K, "
                "coverage 60-95 %, acceptance/metrics.yaml); the missed "
                "originals are recorded here as the known gap, not tuned "
                "away. Revisit if a better sensor set (impedance or "
                "full-cell voltage) becomes available."
            ),
            evidence="G1 holdout targets decision memo (option 1, owner "
            "approved); acceptance/metrics.yaml bess comment",
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating hidden states of a stationary 100 Ah LFP prismatic "
            "battery cell — state of charge, cell core temperature, and "
            "available charge and discharge power — from terminal-voltage "
            "and surface-temperature measurements, with stated uncertainty, "
            "in a read-only supervision role (no commands to equipment). "
            "Built for the battery-only reference system and the engine and "
            "evaluation stack; published states must respect the "
            "observability limits in known limitations."
        ),
        model_form=(
            "Equivalent circuit with two thermal nodes (spec 5.1), discharge "
            "current positive: dSOC/dt = -I/Q with Q in A*s; dV1/dt = -V1/(R1*C1) "
            "+ I/C1; V = OCV(SOC, Tc) - V1 - I*R0; q = I^2*R0 + V1^2/R1; "
            "Cc*dTc/dt = q - (Tc - Ts)/Rcs; Cs*dTs/dt = (Tc - Ts)/Rcs - "
            "(Ts - Tamb)/Rsa. Integrated with RK4. The OCV is a linear "
            "placeholder in SOC and core temperature."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "No ageing estimation: the pack models no capacity fade, "
            "calendar ageing or degradation — ageing is excluded from "
            "initiative I03.",
            "Not proven on real equipment: the pack is validated only in "
            "simulation, against its own analytical solution and simulated "
            "plants; it has never run against real hardware.",
            "No real-world accuracy: results are evidence level E1 "
            "(simulation) and must never be described as real-world accuracy.",
            "No commands to equipment: the pack estimates and supervises; "
            "it never sets or sends anything to the asset.",
        ),
        data_sources_and_licences=(
            "No external data set is used, so no data licence applies. Every "
            "parameter value is the I03-2 estimator default: either nameplate "
            "data shared with the I03-1 simulator or a stated I03-2 estimator "
            "assumption — see each parameter's own source (REQ-PCK-02)."
        ),
        soc_plateau_index=plateau_index,
        steady_state_threshold_a=threshold_current,
    )
