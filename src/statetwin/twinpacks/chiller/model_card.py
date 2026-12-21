"""Model card for the chiller estimator pack (I08-4, REQ-PCK-06).

The card is a typed, loadable object built from the pack's own code — not
a hand-written document that can silently drift, mirroring the battery,
generator, transformer and power-module packs' cards. Every D-08
acceptance bound the card states is read live from
`acceptance/metrics.yaml` via `targets.load_pack_targets` (never
hard-coded), and `validate_against` re-checks the card against the pack,
so neither the card nor the pack can outlive a target change.

Evidence level E1: validated only in simulation against the merged I08-3
chiller plant (AGENTS.md rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from statetwin.contracts import EvidenceLevel, OperatingDomain
from statetwin.twinpacks.chiller.model import ChillerEstimatorPack
from statetwin.twinpacks.chiller.parameters import SourcedParameter
from statetwin.twinpacks.chiller.targets import load_pack_targets


@dataclass(frozen=True)
class KnownLimitation:
    """One known weakness of the pack, with the finding it comes from."""

    title: str
    detail: str
    evidence: str


class ModelCard(BaseModel):
    """The chiller pack's model card (REQ-PCK-06): use, form, parameters,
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
    # The plant's labeled assumptions the tested range rests on
    # (AGENTS.md rule 5) — stated here as assumptions, never as facts.
    simulator_assumptions: str
    # The D-08 pinning decision and why it is the point of the design.
    efficiency_curve_note: str
    # The D-08 acceptance bounds, read live from acceptance/metrics.yaml.
    energy_balance_closure_max: float
    cop_interval_widening_min: float
    cop_interval_degraded_half_width_min: float
    conditioned_residual_cop_relative_rmse_max: float
    condenser_fouling_factor_relative_error_max: float

    def validate_against(self, pack: ChillerEstimatorPack) -> None:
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

        # The D-08 bounds: re-read the metrics file and compare.
        live = load_pack_targets()
        for field_name, live_value in (
            ("energy_balance_closure_max", live.energy_balance_closure_max),
            ("cop_interval_widening_min", live.cop_interval_widening_min),
            ("cop_interval_degraded_half_width_min", live.cop_interval_degraded_half_width_min),
            (
                "conditioned_residual_cop_relative_rmse_max",
                live.conditioned_residual_cop_relative_rmse_max,
            ),
            (
                "condenser_fouling_factor_relative_error_max",
                live.condenser_fouling_factor_relative_error_max,
            ),
        ):
            if getattr(self, field_name) != live_value:
                problems.append(
                    f"{field_name}: card says {getattr(self, field_name)}, "
                    f"acceptance/metrics.yaml now says {live_value}"
                )

        if problems:
            raise ValueError("model card contradicts the pack: " + "; ".join(problems))


def model_card(pack: ChillerEstimatorPack) -> ModelCard:
    """The pack's model card, built live from the pack's own code."""
    targets = pack.targets()
    limitations = (
        KnownLimitation(
            title="The estimator assumes a clean evaporator",
            detail=(
                "The evaporating temperature is reconstructed with the rated "
                "evaporator conductance — no evaporator fouling state exists. The "
                "plant's labeled fouling model covers the condenser (its evaporator "
                "asymptote is zero: a closed chilled-water loop stays clean), and "
                "REQ-CHL-02's scope is condenser-fouling detection. If an evaporator "
                "actually fouls, the pack attributes the loss to the condenser state "
                "or to the pinned curve, and the COP estimate degrades."
            ),
            evidence="I08-4 model.py clean-evaporator balance; the I08-3 plant's fouling scope",
        ),
        KnownLimitation(
            title="Relative fouling error is unmeasurable while truth is near zero",
            detail=(
                "The condenser-fouling gate is a relative error, scored on scenarios "
                "where the truth fouling factor is at or near its asymptote. Early in "
                "life (truth near the clean value) a relative comparison against a "
                "near-zero denominator is meaningless; the tracker's estimate there is "
                "governed by its prior and should be read absolutely, not as a ratio."
            ),
            evidence=(
                "acceptance/metrics.yaml packs.chiller.condenser_fouling_factor_relative_error "
                "comment (D-08)"
            ),
        ),
        KnownLimitation(
            title="Beyond the tested envelope the estimate is extrapolated or withheld",
            detail=(
                "The tested range is the plant's: the four AHRI load fractions "
                "(25-100 % of rated) with condenser water 18.3-29.4 degC and flows at "
                "their full-load values. Below 25 % load the COP inversion is noise "
                "dominated (the tracker holds below 10 % of rated load); above rated "
                "load the plant's supply temperature floats unboundedly and no test "
                "covers the pack. Outside the declared domain the engine flags the "
                "estimate extrapolated or abstains — the corners are not tested."
            ),
            evidence=(
                "I08-4 pack.yaml and domain(); I08-3 plant's tested envelope and "
                "no-trip overload note"
            ),
        ),
        KnownLimitation(
            title="Score at dt <= 10 s: the plant's 60 s steps sit on an Euler edge",
            detail=(
                "The sandbox's explicit-Euler water masses are stable and accurate at "
                "dt = 10 s, but the plant's 60 s default sits on an Euler stability "
                "edge where per-step COP oscillates (measured in the D-08 analysis). "
                "Pack scoring runs use dt <= 10 s; estimates scored at 60 s inherit "
                "the plant's oscillation, which is not a pack defect."
            ),
            evidence="D-08 analysis (2026-12-20), acceptance/metrics.yaml packs.chiller comments",
        ),
        KnownLimitation(
            title="The pinned curve is a one-parameter shape, not a measurement",
            detail=(
                "The part-load second-law efficiency is linear in load fraction with "
                "one parameter fitted to the published IPLV — the machine has no "
                "public part-load efficiency curve. Between and beyond the four AHRI "
                "points the curve's shape is an assumption, and the pack's fitted "
                "sigma (0.054) is its own calibration, slightly different from the "
                "plant's (0.0605): each side fits independently to the same published "
                "IPLV. The conditioned-residual gate (2 %) carries this spread."
            ),
            evidence=(
                "I08-4 parameters.py calibration; the I08-3 plant's sigma fit; "
                "Carrier 30XW-V catalog IPLV"
            ),
        ),
    )

    return ModelCard(
        pack_name=pack.info.name,
        pack_version=pack.info.version,
        device_type=pack.info.device_type,
        evidence_level=pack.info.evidence_level,
        intended_use=(
            "Estimating the coefficient of performance (with a stated 90 % "
            "interval), the condensing temperature and the condenser fouling "
            "resistance of a water-cooled screw chiller from its water-side and "
            "power measurements — in a read-only supervision role (no commands "
            "to equipment)."
        ),
        model_form=(
            "Spec 5.1 chiller model: energy balance and reference curve. The "
            "evaporating temperature follows the clean-evaporator conductance "
            "balance; the measured COP (Q_ev/W, the flow-meter heat computation "
            "over the power meter) is inverted through the PINNED part-load "
            "efficiency curve eta(phi) = eta_full (1 - sigma (1 - phi)) to get the "
            "condensing temperature the measurements imply; the model's condensing "
            "temperature T_cw_mean + Q_cd (1/UA_cd + rho) is linear in the "
            "area-normalised fouling resistance rho, so a scalar Kalman filter "
            "tracks rho exactly (the innovation's sensitivity is Q_cd). State "
            "x = [rho] (K/W); inputs u = [Q_ev, W, T_chw_out, T_cw_in, T_cw_out]. "
            "The published ledger satisfies the first law Q_cd = Q_ev + W exactly."
        ),
        parameters=dict(pack.parameters()),
        operating_domain=pack.domain(),
        known_limitations=limitations,
        does_not_claim=(
            "Not proven on real equipment: the pack is validated only in "
            "simulation against the merged I08-3 chiller plant; it has never run "
            "against real hardware.",
            "No real-world accuracy: results are evidence level E1 (simulation) "
            "and must never be described as real-world accuracy.",
            "No commands to equipment: the pack estimates and supervises; it "
            "never sets or sends anything to the asset.",
            "No failure prediction or maintenance advice: fouling detection is a "
            "state estimate with stated uncertainty, not a maintenance decision.",
        ),
        data_sources_and_licences=(
            "Cited public sources: Carrier 30XW-V catalog, preliminary performance "
            "data (model 30XW-V160: 566.6 kW, COP 5.67, IPLV 9.61; the 29.4 / 23.8 "
            "/ 18.3 / 18.3 degC rating schedule), cited, not redistributed; and "
            "ANSI/AHRI Standard 551/591-2026 (SI) — equation 38 water specific "
            "heat, equation 22 IPLV part-load weights, Table 6 fouling allowances "
            "— cited by section and table, not redistributed. The TEMA "
            "fouled-service value 0.000176 m2*K/W is cited from public "
            "reproductions of the TEMA fouling-resistance table. No external data "
            "set is ingested. Parameters taken from the catalog or the standard "
            "are labelled with their source; placeholders are labelled "
            "'assumption' — see each parameter's own source (REQ-PCK-02)."
        ),
        simulator_assumptions=(
            "The tested range rests on the I08-3 plant's labeled assumptions "
            "(AGENTS.md rule 5 — assumptions, not facts): design approaches at "
            "rating of 3.0 K (evaporator) and 4.0 K (condenser); design heat "
            "fluxes of 9 kW/m2 (evaporator) and 15 kW/m2 (condenser), which fix "
            "the heat-exchanger areas and give the fouling state its "
            "area-normalisation; 60 s water residence times per circuit; a fouling "
            "time constant of 90 days (no cited rate); a condenser fouling asymptote "
            "of 0.000176 m2*K/W (TEMA treated cooling-tower water) net of the AHRI "
            "rating allowance, and a clean evaporator (zero asymptote); and the "
            "quasi-steady refrigerant side. None of these is published for this "
            "machine."
        ),
        efficiency_curve_note=(
            "D-08: the efficiency curve is calibrated once at the published "
            "rating point (eta_full from the full-load COP; sigma fitted to the "
            "published IPLV through the AHRI part-load weights) and then PINNED — "
            "the pack never refits eta/sigma per scenario. The pinning is the "
            "point: with the curve left free, a fit hides fouling inside the "
            "efficiency curve (D-08 measured a free-fit drive the fouling "
            "estimate to zero), and 'changed operating conditions' swallows "
            "'lower performance' — exactly what REQ-CHL-02 forbids. The only "
            "free health state is the condenser fouling resistance, tracked "
            "recursively."
        ),
        energy_balance_closure_max=targets.energy_balance_closure_max,
        cop_interval_widening_min=targets.cop_interval_widening_min,
        cop_interval_degraded_half_width_min=targets.cop_interval_degraded_half_width_min,
        conditioned_residual_cop_relative_rmse_max=(
            targets.conditioned_residual_cop_relative_rmse_max
        ),
        condenser_fouling_factor_relative_error_max=(
            targets.condenser_fouling_factor_relative_error_max
        ),
    )
