"""Power-module estimator pack (I07-4): datasheet Foster model, supervision only."""

from statetwin.twinpacks.powermodule.model import (
    FosterLadder,
    PowerModuleEstimatorPack,
    loss_power_w,
    switching_energies_j,
    vce_sat_v,
)
from statetwin.twinpacks.powermodule.model_card import (
    KnownLimitation,
    ModelCard,
    model_card,
)
from statetwin.twinpacks.powermodule.parameters import (
    SourcedParameter,
    load_sourced_parameters,
)
from statetwin.twinpacks.powermodule.rainflow import (
    RainflowCounter,
    cycles_by_range,
    rainflow_cycles,
    turning_points,
)
from statetwin.twinpacks.powermodule.targets import (
    PowerModuleTargets,
    load_pack_targets,
)

__all__ = [
    "FosterLadder",
    "KnownLimitation",
    "ModelCard",
    "PowerModuleEstimatorPack",
    "PowerModuleTargets",
    "RainflowCounter",
    "SourcedParameter",
    "cycles_by_range",
    "load_pack_targets",
    "load_sourced_parameters",
    "loss_power_w",
    "model_card",
    "rainflow_cycles",
    "switching_energies_j",
    "turning_points",
    "vce_sat_v",
]
