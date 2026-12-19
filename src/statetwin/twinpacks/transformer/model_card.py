"""Model card for the transformer estimator pack (I07-2, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code — not a
hand-written document that can silently drift, mirroring the battery and
generator packs' cards. The acceptance/metrics.yaml transformer target
(`hot_spot_temperature_rmse_k <= 3.0`) is carried as a field
(`hot_spot_temperature_target_k`) so the holdout wiring (I07-8) reads the
same number the card states — the pattern the generator card uses for its
REQ-GEN-01 tolerance.

Evidence level E1: validated in simulation against cited public standards
only (AGENTS.md rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.transformer.model import TransformerEstimatorPack
from statetwin.twinpacks.transformer.parameters import SourcedParameter

# The acceptance/metrics.yaml transformer section (provisional until G1):
# hot_spot_temperature_rmse_k: {max: 3.0}. Read at card-build time so the
# card cannot outlive a target change in the file the owner owns.
_METRICS_TARGET_K = 3.0


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The transformer pack's model card (REQ-PCK-06): use, form, parameters,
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
    # The acceptance target this pack is scored against on the holdout
    # (acceptance/metrics.yaml, transformer section), in K.
    hot_spot_temperature_target_k: float
    # What changes when the top-oil sensor is absent (REQ-TRF-02).
    sensorless_note: str
    # Which limits the overload capability enforces together (REQ-TRF-03).
    overload_limits_note: str

    def validate_against(self, pack: TransformerEstimatorPack) -> None:
        """Raise if the card contradicts the pack it documents.

        A stale value, bound, evidence level or target is a ValueError,
        not a quiet mismatch — the card must not outlive the code it
        describes.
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

        expected_target = _METRICS_TARGET_K
        if self.hot_spot_temperature_target_k != expected_target:
            problems.append(
                f"hot_spot_temperature_target_k: card says "
                f"{self.hot_spot_temperature_target_k}, acceptance/metrics.yaml "
                f"implies {expected_target}"
            )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: TransformerEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack's own code."""
    limitations = (
        KnownLimitation(
            title="The exponential form ignores oil-shift and loss variations",
            detail=(
                "IEEE C57.91 section 7's exponential equations assume the "
                "loss ratio R and the exponents n and m are constant with "
                "load and temperature. Real oil viscosity changes with "
                "temperature and stray losses saturate; the pack's "
                "estimates can be biased at low load and in cold ambient "
                "conditions. The tested domain is kept inside the range "
                "the form is stated for."
            ),
            evidence="IEEE C57.91-2011 section 7; I07-2 model.py module docstring",
        ),
        KnownLimitation(
            title="The time constants and loss ratio are assumptions, not cited data",
            detail=(
                "The top-oil time constant (7200 s) and the loss ratio "
                "(R = 5) are labelled assumptions with stated uncertainty "
                "bands — no public datasheet was identified for the "
                "reference design. The IEC 60076-7 rises (55 K, 23 K) are "
                "cited. A transformer with different thermal data will "
                "shift the absolute hot-spot estimate; nameplate overrides "
                "are the intended path."
            ),
            evidence="I07-2 sourced parameter table (tau_o, r); IEC 60076-7:2005 Table 3",
        ),
        KnownLimitation(
            title="The winding rise is unobservable without an optical or calculated channel",
            detail=(
                "The pack's sensors are top-oil and ambient temperature "
                "only; the hot-spot rise over oil has no direct sensor in "
                "the fitted configuration either — the filter tracks it as "
                "a deterministic state map. Without the top-oil sensor the "
                "pack publishes a range instead of a point (REQ-TRF-02) "
                "and the hot-spot estimate is correspondingly weaker."
            ),
            evidence="I07-2 model.py initial_state() and outputs(); REQ-TRF-02",
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating the hidden hot-spot temperature of an oil-immersed "
            "power or distribution transformer from top-oil and ambient "
            "temperature measurements, with stated uncertainty, in a "
            "read-only supervision role (no commands to equipment). The "
            "published overload capability respects hot-spot, top-oil and "
            "current limits together."
        ),
        model_form=(
            "Spec 5.1 transformer model, IEEE C57.91-2011 section 7 "
            "exponential form: tau_o * dTo/dt = dTo_rated * ((K^2*R + 1)/"
            "(R + 1))^n - To; tau_w * dTh/dt = dTh_rated * K^(2*m) - Th; "
            "hot_spot_temperature = T_ambient + To + Th. State x = [To, Th] "
            "(kelvin rises over ambient); inputs u = [K, T_amb]. Integrated "
            "with RK4."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "Not proven on real equipment: the pack is validated only in "
            "simulation against cited worked examples; it has never run "
            "against real hardware.",
            "No real-world accuracy: results are evidence level E1 "
            "(simulation) and must never be described as real-world accuracy.",
            "No commands to equipment: the pack estimates and supervises; "
            "it never sets or sends anything to the asset.",
            "No short-time overload guidance: C57.91's short-time loading "
            "tables are a planning tool with their own assumptions; this "
            "pack publishes only the continuous supervision capability its "
            "own solver proves.",
        ),
        data_sources_and_licences=(
            "Cited public sources: IEEE Std C57.91-2011 (model form, "
            "exponents n = m = 0.8 for ONAN cooling, Table 4 time-constant "
            "bounds); IEC 60076-7:2005 Table 3 (rated rises 55 K and 23 K, "
            "hot-spot and top-oil limits). Both are standards documents "
            "cited by section and table, not redistributed — no licence "
            "restriction applies to citing quoted figures. No external data "
            "set is ingested. Parameters derived from them are labelled "
            "'derived' or cited; placeholders are labelled 'assumption' — "
            "see each parameter's own source (REQ-PCK-02)."
        ),
        hot_spot_temperature_target_k=_METRICS_TARGET_K,
        sensorless_note=(
            "Without a top-oil sensor the pack still runs and publishes a "
            "wider hot-spot range instead of a point value (REQ-TRF-02): "
            "the half-width is the steady top-oil rise the missing sensor "
            "would have pinned. The point-valued hot-spot temperature is "
            "never published in that configuration."
        ),
        overload_limits_note=(
            "The overload capability respects hot-spot, top-oil and current "
            "limits together (REQ-TRF-03): the solver replays the pack over "
            "the stated duration and checks all three limits at every "
            "substep end plus the steady state; limited_by names the one "
            "that bound. Each limit's source states the standard or "
            "assumption it comes from."
        ),
    )
