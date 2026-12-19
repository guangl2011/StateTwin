"""Model card for the generator estimator pack (I05-3, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code — not a
hand-written document that can silently drift, mirroring the battery pack's
card. REQ-GEN-01 puts the steady-state tolerance in the card, so the card
carries it as a field (`steady_state_tolerance_w`) that the physics tests
read; the REQ-GEN-03 reciprocating interpretation is a stated field too
(`reciprocating_provenance_note`), not prose buried in a README.

Evidence level E1: validated in simulation against cited public datasheet
points only (AGENTS.md rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.gen.model import GeneratorEstimatorPack
from statetwin.twinpacks.gen.parameters import SourcedParameter

# REQ-GEN-01 tolerance: 2.5 % of rated output. The fit residuals against the
# four EM0777-01 points stay below 18.2 kW; the tolerance gives headroom.
_STEADY_STATE_TOLERANCE_FRACTION = 0.025

CAT_C32_CITATION = (
    "Caterpillar C32 generator set datasheet, performance no. EM0777-01 "
    "(2021-06-07), https://emc.cat.com/n/api/pubdirect?"
    "media_string_id=TSS-EM0777-01-GS-EPG-13453977.pdf — manufacturer "
    "datasheet, publicly downloadable, no licence restriction on citing "
    "quoted figures"
)
ISO_8528_CITATION = (
    "ISO 8528-5:2018 class G2 limit values via Cummins white paper 5544386, "
    "'Transient Performance of Generating Sets', "
    "https://mart.cummins.com/imagelibrary/data/assetfiles/0058623.pdf"
)
HONDA_CITATION = (
    "Matsumoto, Park and Oda, 'Numerical Analysis of Turbocharger Response "
    "Delay Mechanism', Honda R&D Technical Review 21(2), "
    "https://global.honda/en/technical-review/PDF/021-2/21-2_159e.pdf"
)


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The generator pack's model card (REQ-PCK-06): use, form, parameters,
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
    # REQ-GEN-01: the steady-state tolerance against the cited points, in W.
    steady_state_tolerance_w: float
    # REQ-GEN-03: the reciprocating interpretation of the compressor-map clause.
    reciprocating_provenance_note: str

    def validate_against(self, pack: GeneratorEstimatorPack) -> None:
        """Raise if the card contradicts the pack it documents.

        A stale value, bound, evidence level or tolerance is a ValueError,
        not a quiet mismatch — the card must not outlive the code it describes.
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

        expected_tolerance = _STEADY_STATE_TOLERANCE_FRACTION * pack.config().p_rated
        if self.steady_state_tolerance_w != expected_tolerance:
            problems.append(
                f"steady_state_tolerance_w: card says {self.steady_state_tolerance_w}, "
                f"pack rated power implies {expected_tolerance}"
            )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: GeneratorEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack's own code."""
    limitations = (
        KnownLimitation(
            title="The governor and alternator are not modelled",
            detail=(
                "The fuel command is an input, not a state: the pack never "
                "simulates governor action, so the classic transient "
                "frequency dip of a load step (the ISO 8528-5 acceptance "
                "quantity) cannot be estimated. Ramp capability replays with "
                "a stated governor-following fuel assumption and a capped "
                "fuel rate; a derated engine binds on the speed limit, a "
                "healthy one on temperature."
            ),
            evidence="I05-3 ramp_limits.py module docstring; ISO 8528-5 via "
            "Cummins white paper 5544386",
        ),
        KnownLimitation(
            title="Exhaust temperature shape below full load is generic",
            detail=(
                "The exhaust curve is calibrated to the single EM0777-01 "
                "full-load point (871 kW heat rejection, 464.6 degC stack); "
                "the part-load shape follows from the constant exhaust "
                "energy split and is unvalidated against measured part-load "
                "temperatures."
            ),
            evidence="I05-3 curve_provenance (exhaust_temperature_curve)",
        ),
        KnownLimitation(
            title="Boost pressure and inertia are assumptions, not cited data",
            detail=(
                "Rated manifold pressure (300 kPa) and the drivetrain "
                "inertia (600 kg*m^2) are labelled assumptions with stated "
                "uncertainty bands; the turbo-lag time constant is scaled "
                "from a 2.2 L automotive diesel and not measured on this "
                "class of engine."
            ),
            evidence="I05-3 sourced parameter table (p_im_rated, j, tau_tc)",
        ),
        KnownLimitation(
            title="The ISO 8528-5 targets measure the plant, not the estimator",
            detail=(
                "The owner-applied engine targets in acceptance/metrics.yaml "
                "(steady-state voltage and frequency bands, load-step dips "
                "and recoveries) are ISO 8528-5 class G2 limits on the "
                "genset's electrical behaviour. The pack estimates shaft "
                "speed, boost and exhaust temperature; it has no governor "
                "or AVR model, so those rows score unmeasured on the "
                "holdout set — neither a pass nor a miss, shown for the "
                "gate review (REQ-EVL-03). The pack's own accuracy on the "
                "holdout is judged by the common targets (coverage, "
                "abstention, traceability) on its scored variables."
            ),
            evidence="acceptance/metrics.yaml engine section (D-01, D-05); "
            "I05-7 holdout wiring (evaluation/holdout.py)",
        ),
        KnownLimitation(
            title="Speed limits are ISO class bounds, not engine protection settings",
            detail=(
                "The shaft-speed band (+12 % / -10 % of rated) is the ISO "
                "8528-5 G2 transient allowance, not the engine's overspeed "
                "trip or alarm setting, which the cited datasheet does not "
                "state. Nameplate overrides are the intended path once "
                "manual data exists."
            ),
            evidence="I05-3 limits(); ISO 8528-5 via Cummins white paper 5544386",
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating hidden states of a stationary reciprocating-engine "
            "generator set — shaft speed, intake manifold pressure and "
            "exhaust gas temperature — from speed, manifold-pressure and "
            "exhaust-thermocouple measurements, with stated uncertainty, in "
            "a read-only supervision role (no commands to equipment). "
            "Published capability states (load step, ramp up, ramp down) "
            "respect the speed and exhaust-temperature limits together."
        ),
        model_form=(
            "Spec 5.1 reciprocating-engine model: J*w*dw/dt = P_engine - "
            "P_load with the engine power on a Willans line "
            "P_engine = e*(P_fuel - P0); intake manifold pressure as a "
            "first-order boost lag whose target rises linearly with engine "
            "load fraction; exhaust gas temperature as a one-node energy "
            "balance (phi of fuel power in, k_exh to ambient); an exhaust "
            "thermocouple lag state. Integrated with RK4."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "Not proven on real equipment: the pack is validated only in "
            "simulation against cited public datasheet points; it has never "
            "run against real hardware.",
            "No real-world accuracy: results are evidence level E1 "
            "(simulation) and must never be described as real-world accuracy.",
            "No transient frequency-dip estimation: the governor is outside "
            "the model, so ISO 8528-5 load-acceptance dips are not an "
            "output of this pack.",
            "No commands to equipment: the pack estimates and supervises; "
            "it never sets or sends anything to the asset.",
            "No surge margin: the compressor-map clause is turbine-only; a "
            "reciprocating engine ships no compressor map.",
        ),
        data_sources_and_licences=(
            "Cited public sources: "
            f"{CAT_C32_CITATION}; {ISO_8528_CITATION}; {HONDA_CITATION}. No "
            "external data set is ingested, so no data licence applies; the "
            "cited figures are quoted facts from publicly downloadable "
            "documents. Parameters derived from them are labelled 'derived "
            "(scaled)'; placeholders are labelled 'assumption' — see each "
            "parameter's own source (REQ-PCK-02)."
        ),
        steady_state_tolerance_w=_STEADY_STATE_TOLERANCE_FRACTION * pack.config().p_rated,
        reciprocating_provenance_note=(
            "The REQ-GEN-03 compressor map clause is turbine-only and has no "
            "object for a reciprocating engine (decision D-01). Its "
            "provenance intent is applied instead: every performance curve "
            "the pack ships — the Willans fuel map, the exhaust temperature "
            "curve and the boost pressure curve — states its source via "
            "curve_provenance(), and scaled or generic data is labelled as "
            "such."
        ),
    )
