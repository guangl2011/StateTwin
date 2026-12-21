"""Model card for the power-module estimator pack (I07-4, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code — not
a hand-written document that can silently drift, mirroring the battery,
generator and transformer packs' cards. Every D-05 acceptance bound the
card states is read live from `acceptance/metrics.yaml` via
`targets.load_pack_targets` (never hard-coded), and `validate_against`
re-checks the pack against the same file, so neither the card nor the
pack can outlive a target change.

Evidence level E1: validated in simulation against the cited datasheet
values and the published rainflow example only (AGENTS.md rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.powermodule.model import PowerModuleEstimatorPack
from statetwin.twinpacks.powermodule.parameters import (
    DATASHEET_CITATION,
    SourcedParameter,
)
from statetwin.twinpacks.powermodule.targets import load_pack_targets

RAINFLOW_REFERENCE = (
    "ASTM E1049-85 (Standard Practices for Cycle Counting in Fatigue "
    "Analysis, reapproved 2017), section 5.4.4 rainflow counting — the "
    "pack reproduces the worked example exactly (REQ-PWM-02)"
)


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The power-module pack's model card (REQ-PCK-06): use, form, parameters,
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
    # REQ-PWM-03: what the pack is for and what it must never be used for.
    protection_note: str
    # REQ-PWM-02: the counting method and its published reference.
    rainflow_reference: str
    # The datasheet revision the parameter table cites, with the D-05
    # v2.00 reconciliation note.
    datasheet_citation: str
    # The D-05 acceptance bounds, read live from acceptance/metrics.yaml.
    junction_temperature_max_c: float
    zth_curve_relative_error_max: float
    steady_state_rthjc_min_k_per_w: float
    steady_state_rthjc_max_k_per_w: float
    thermal_cycle_count_mismatch_max: float

    def validate_against(self, pack: PowerModuleEstimatorPack) -> None:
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

        # The D-05 bounds: re-read the metrics file and compare.
        live = load_pack_targets()
        for field_name, live_value in (
            ("junction_temperature_max_c", live.junction_temperature_max_c),
            ("zth_curve_relative_error_max", live.zth_relative_error_max),
            ("steady_state_rthjc_min_k_per_w", live.rthjc_min_k_per_w),
            ("steady_state_rthjc_max_k_per_w", live.rthjc_max_k_per_w),
            (
                "thermal_cycle_count_mismatch_max",
                live.thermal_cycle_count_mismatch_max,
            ),
        ):
            if getattr(self, field_name) != live_value:
                problems.append(
                    f"{field_name}: card says {getattr(self, field_name)}, "
                    f"acceptance/metrics.yaml now says {live_value}"
                )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: PowerModuleEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack's own code."""
    targets = pack.targets()
    limitations = (
        KnownLimitation(
            title="The datasheet's printed numbers anchor only the rated point",
            detail=(
                "The datasheet prints VCE,sat and the switching energies at "
                "three junction temperatures, the rated current and the 600 V "
                "test voltage. The curves' shapes between and beyond those "
                "anchors — linear in temperature, linear in current and "
                "voltage, constant outside the printed temperatures — are "
                "stated assumptions, not curve reads. At operating points far "
                "from the printed anchors the loss estimate is correspondingly "
                "weaker."
            ),
            evidence=(
                "I07-4 parameters.py stated assumptions; FF450R12ME4_B11 datasheet Rev 1.10 Table 4"
            ),
        ),
        KnownLimitation(
            title="The duty cycle is a converter command, not a sensor",
            detail=(
                "The spec's measurement list carries case temperature, "
                "current, DC voltage and switching frequency — no duty "
                "sensor. The pack takes the duty cycle as an input on the "
                "understanding that supervision knows the converter's "
                "command; if it does not, conduction loss is overestimated "
                "at duty below 1 and the junction estimate is biased high. "
                "Biasing high is the safe direction for a supervision limit, "
                "but it is a bias."
            ),
            evidence="spec 5.1 power module measurement list; I07-4 model.py inputs",
        ),
        KnownLimitation(
            title="The case node is a boundary, not a model",
            detail=(
                "The pack takes the case temperature as measured and models "
                "only the junction-to-case Foster network. Cooling-path "
                "degradation (a fouled interface, a slowed fan) raises the "
                "case temperature, which the pack sees, but the pack does "
                "not estimate the case-to-heatsink path — the simulator's "
                "RthCH has no estimator counterpart. The 90 % interval on "
                "the junction estimate covers the case sensor's declared "
                "band (the holdout scoring propagates it in quadrature "
                "with the filter posterior) but not unmodelled "
                "case-to-heatsink dynamics."
            ),
            evidence="I07-4 model.py step(); I07-3 plant's quasi-static case node",
        ),
        KnownLimitation(
            title="Rainflow counting needs the closed window",
            detail=(
                "Cycle counting is exact only over a completed history: the "
                "ranges still open at the window's end count as half cycles "
                "and their classification can change when more points "
                "arrive. The published counts are window-relative; a "
                "different window shifts individual counts while the total "
                "over a closed history is invariant."
            ),
            evidence="ASTM E1049-85 section 5.4.4.1 step 6; I07-4 rainflow.py",
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating the hidden junction temperature of an IGBT power "
            "module from case temperature, current, DC voltage and switching "
            "frequency, with stated uncertainty, and counting thermal cycles "
            "by size for ageing supervision — in a read-only supervision "
            "role (no commands to equipment)."
        ),
        model_form=(
            "Spec 5.1 power module model: P_loss = duty * VCE,sat(Tj, I) * I "
            "+ f_sw * (Eon(Tj, I, VCC) + Eoff(Tj, I, VCC)) from the datasheet "
            "curve anchors at the present junction temperature; per branch "
            "tau_i * dT_i/dt = Rth_i * P_loss - T_i, integrated exactly per "
            "step with the loss frozen over the step; T_junction = T_case + "
            "sum(T_i). State x = [T1..T4] (kelvin rises over case); inputs "
            "u = [I, duty, f_sw, VCC, T_case]."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "Not proven on real equipment: the pack is validated only in "
            "simulation against the cited datasheet values and the published "
            "rainflow example; it has never run against real hardware.",
            "No real-world accuracy: results are evidence level E1 "
            "(simulation) and must never be described as real-world accuracy.",
            "No commands to equipment: the pack estimates and supervises; "
            "it never sets or sends anything to the asset.",
            "No fast device protection: this pack is for supervision only — "
            "its junction estimate and cycle counts arrive at supervision "
            "rates with estimate uncertainty, and must never drive fast "
            "device protection (REQ-PWM-03); protection stays with the "
            "module's rated protection devices and hard-wired limits.",
        ),
        data_sources_and_licences=(
            "Cited public sources: Infineon FF450R12ME4_B11 EconoDUAL 3 "
            "datasheet (Table 3 maximum ratings; Table 4 characteristic "
            "values; section 5 Zth figure inset), cited by section and table, "
            "not redistributed — no licence restriction on citing quoted "
            "figures; and ASTM E1049-85 (reapproved 2017), cited by section. "
            "No external data set is ingested. Parameters taken from the "
            "datasheet are labelled with its revision; placeholders are "
            "labelled 'assumption' — see each parameter's own source "
            "(REQ-PCK-02)."
        ),
        protection_note=(
            "This pack is for supervision only: it estimates junction "
            "temperature and thermal cycles at supervision rates with "
            "stated uncertainty, and it is NOT suitable for fast device "
            "protection (REQ-PWM-03). The D-05 gates in "
            "acceptance/metrics.yaml are estimate-accuracy gates, not "
            "protection settings. Fast overcurrent and overtemperature "
            "protection stays with the module's rated protection devices."
        ),
        rainflow_reference=RAINFLOW_REFERENCE,
        datasheet_citation=(
            DATASHEET_CITATION + ". The D-05 comments cite datasheet v2.00; the values agree "
            "(RthJC 0.066 K/W per IGBT, Tvj,op 150 degC), so the parameter "
            "table and the I07-3 simulator read from one revision (Rev 1.10)."
        ),
        junction_temperature_max_c=targets.junction_temperature_max_c,
        zth_curve_relative_error_max=targets.zth_relative_error_max,
        steady_state_rthjc_min_k_per_w=targets.rthjc_min_k_per_w,
        steady_state_rthjc_max_k_per_w=targets.rthjc_max_k_per_w,
        thermal_cycle_count_mismatch_max=targets.thermal_cycle_count_mismatch_max,
    )
