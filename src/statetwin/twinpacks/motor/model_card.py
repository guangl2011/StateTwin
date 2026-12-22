"""Model card for the motor estimator pack (I08-2, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code — not
a hand-written document that can silently drift, mirroring the sibling
packs' cards. Every D-07 acceptance bound the card states is read live
from `acceptance/metrics.yaml` via `targets.load_pack_targets` (never
hard-coded), and `validate_against` re-checks the pack against the same
file, so neither the card nor the pack can outlive a target change.

Evidence level E1: validated in simulation against the merged seven-node
motor plant only (AGENTS.md rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.motor.model import MotorEstimatorPack
from statetwin.twinpacks.motor.parameters import SourcedParameter
from statetwin.twinpacks.motor.targets import load_pack_targets

THESIS_CITATION = (
    "G. Kylander, 'Thermal modelling of small cage induction motors', "
    "PhD thesis, Chalmers University of Technology, Goteborg, 1995, "
    "ISBN 91-7197-061-4 (publications.lib.chalmers.se) — cited by section, "
    "table and page, not redistributed"
)


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The motor pack's model card (REQ-PCK-06): use, form, parameters,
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
    # The thesis every printed number traces to.
    thesis_citation: str
    # The D-07 acceptance bounds, read live from acceptance/metrics.yaml.
    curve_fit_rmse_max_k: float
    curve_fit_max_error_max_k: float
    steady_state_winding_temperature_error_max_k: float
    energy_balance_closure_ratio_max: float

    def validate_against(self, pack: MotorEstimatorPack) -> None:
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

        # The D-07 bounds: re-read the metrics file and compare.
        live = load_pack_targets()
        for field_name, live_value in (
            ("curve_fit_rmse_max_k", live.curve_fit_rmse_max),
            ("curve_fit_max_error_max_k", live.curve_fit_max_error_max),
            (
                "steady_state_winding_temperature_error_max_k",
                live.steady_state_winding_temperature_error_max_k,
            ),
            ("energy_balance_closure_ratio_max", live.energy_balance_closure_ratio_max),
        ):
            if getattr(self, field_name) != live_value:
                problems.append(
                    f"{field_name}: card says {getattr(self, field_name)}, "
                    f"acceptance/metrics.yaml now says {live_value}"
                )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: MotorEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack's own code."""
    targets = pack.targets()
    limitations = (
        KnownLimitation(
            title="Motor transients are E1 with no published check for the seven-node model",
            detail=(
                "The pack's dynamics are fitted to the merged seven-node "
                "plant's transients, but those transients themselves have no "
                "published check: the Kylander thesis validated its 107-node "
                "model against measurements (its section 7.3), not the "
                "seven-node 'simple model' the plant implements — the "
                "plant's checked property is its steady state. The pack's "
                "transient accuracy therefore inherits the plant's "
                "unvalidated dynamics, and every number in this card is "
                "estimator-versus-plant inside simulation, never "
                "estimator-versus-reality."
            ),
            evidence=(
                "I08-1 plant module docstring ('the transients have no "
                "published check for this model'); Kylander 1995 section 7.3; "
                "D-07 proposal's fidelity-gap statement"
            ),
        ),
        KnownLimitation(
            title="The two-node fit is pinned to one operating point",
            detail=(
                "The four fitted constants reproduce the plant's observable "
                "winding temperature at the worked example's point (48.8 Hz, "
                "26.7 N*m) under the D-07 protocol, with a structural "
                "residual: two nodes cannot carry the seven-node network's "
                "spread of time constants, so the D-07 basis fit's ~2 K RMSE "
                "is a floor at that point. Off the fitted point the "
                "two-node structural error is unmeasured; the D-07 gates "
                "(3.0 K RMSE / 8.0 K peak, LEAST CERTAIN) settle at the "
                "first holdout run across the scenario set."
            ),
            evidence=(
                "acceptance/metrics.yaml packs.motor comments (D-07); fitted-parameter provenance"
            ),
        ),
        KnownLimitation(
            title="The plant's labeled assumptions shape the truth the pack was fitted to",
            detail=(
                "The seven-node plant states assumptions the thesis does not "
                "print, and the pack's fit inherits them as its truth: "
                "stator slot widths (8 mm at the slot bottom, 6 mm at the "
                "bore); the air-conductivity slope in the air gap "
                "(+0.29 %/K, replacing the thesis's inconsistent printed "
                "coefficient); the friction-and-windage routing (the fan "
                "carries it away, no node receives it); the rotor end-ring "
                "fin count (8); and the bearing masses (0.37 kg each, a "
                "46 mm-bore deep-groove bearing). These shift the plant's "
                "transients — the property this pack was fitted against — "
                "while the checked steady state does not see the last two."
            ),
            evidence="I08-1 plant module docstring, 'Stated assumptions' section",
        ),
        KnownLimitation(
            title="The bearing thermocouple is not consumed",
            detail=(
                "The machine carries three sensor channels — the winding's "
                "resistance-method reading, the frame thermocouple and the "
                "bearing thermocouple — and the pack consumes two: a "
                "two-node model has no bearing node, so the bearing channel "
                "has nothing to correct. It stays a plant-observability "
                "channel; a future pack that models the bearing path could "
                "use it."
            ),
            evidence="I08-2 model.py measurements note; the plant's outputs()",
        ),
        KnownLimitation(
            title="The supervision limit assumes insulation class F",
            detail=(
                "The default maximum winding temperature (155 degC) assumes "
                "an ABB class F insulation system — the ABB Motor Guide's "
                "stated general practice for low-voltage motors — because "
                "the Kylander thesis does not print this machine's "
                "insulation class. The assumption is flagged in the limit's "
                "source; an asset nameplate value overrides it."
            ),
            evidence=(
                "ABB Motor Guide (general practice); Kylander 1995 Appendix A (silent on the class)"
            ),
        ),
        KnownLimitation(
            title="The declared tested range excludes the light-load high-speed band",
            detail=(
                "The thesis measured the loaded high-speed corner never: "
                "above 69.9 Hz only the 17.7 N*m level has printed losses. "
                "The pack's declared domain is therefore the full-torque "
                "rectangle up to 69.9 Hz; operation in the light-load "
                "high-speed band is extrapolation and flagged by the "
                "engine's validity gate, even though the step validation "
                "still accepts the measured band's full envelope."
            ),
            evidence="Kylander 1995 Table 1's measured rows; I08-2 model.py domain()",
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating the hidden winding temperature of an ABB MBT112M "
            "4 kW TEFC induction motor from its shaft load, supply frequency "
            "and the winding (resistance method) and frame-thermocouple "
            "channels, with stated uncertainty, for thermal supervision in "
            "a read-only role (no commands to equipment)."
        ),
        model_form=(
            "Spec 5.1 motor model, independently written from the I08-1 "
            "simulator (only the thesis's printed Table 1 rows are shared "
            "as data): the thesis's measured total losses minus the fan's "
            "friction and windage drive Cw*dTw/dt = P - (Tw-Tf)/Rwf and "
            "Cf*dTf/dt = (Tw-Tf)/Rwf - (Tf-Tamb)/Rfa, integrated exactly "
            "per step with the loss frozen over it. State x = [Tw, Tf] "
            "(K); inputs u = [shaft_torque, supply_frequency, "
            "ambient_temperature]. The four constants are fitted under the "
            "D-07 curve-fit protocol against the merged seven-node plant."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "Not proven on real equipment: the pack is validated only in "
            "simulation against the merged seven-node plant; it has never "
            "run against a real motor.",
            "No real-world accuracy: results are evidence level E1 "
            "(simulation) and must never be described as real-world accuracy.",
            "No commands to equipment: the pack estimates and supervises; "
            "it never sets or sends anything to the asset.",
            "No transient fidelity claim beyond the plant: the seven-node "
            "plant's own transients have no published check, so the pack's "
            "fitted dynamics stand on the plant's unvalidated transients.",
        ),
        data_sources_and_licences=(
            "Cited public source: G. Kylander, 'Thermal modelling of small "
            "cage induction motors', PhD thesis, Chalmers, 1995, ISBN "
            "91-7197-061-4 (publications.lib.chalmers.se) — the machine's "
            "nameplate (section 2.1), its measured loss decomposition "
            "(Table 1, p. 34) and the published worked example (Table 4(a), "
            "p. 95), cited by section and table, not redistributed; no "
            "licence restriction on citing quoted figures. The fitted "
            "network constants are the pack's own D-07 fit against the "
            "merged plant — see each parameter's own source (REQ-PCK-02). "
            "No external data set is ingested."
        ),
        thesis_citation=THESIS_CITATION,
        curve_fit_rmse_max_k=targets.curve_fit_rmse_max,
        curve_fit_max_error_max_k=targets.curve_fit_max_error_max,
        steady_state_winding_temperature_error_max_k=(
            targets.steady_state_winding_temperature_error_max_k
        ),
        energy_balance_closure_ratio_max=targets.energy_balance_closure_ratio_max,
    )
