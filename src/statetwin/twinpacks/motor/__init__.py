"""Motor estimator pack (I08-2): two-node thermal model fitted to the
seven-node MBT112M plant."""

from statetwin.twinpacks.motor.model import (
    INPUT_ORDER,
    MotorEstimatorPack,
    exact_step,
    network_loss_w,
    system_matrix,
)
from statetwin.twinpacks.motor.model_card import (
    THESIS_CITATION,
    KnownLimitation,
    ModelCard,
    model_card,
)
from statetwin.twinpacks.motor.parameters import (
    FIT_PROTOCOL_CITATION,
    PARAMETER_ORDER,
    SourcedParameter,
    load_sourced_parameters,
)
from statetwin.twinpacks.motor.targets import MotorTargets, load_pack_targets

__all__ = [
    "FIT_PROTOCOL_CITATION",
    "INPUT_ORDER",
    "KnownLimitation",
    "MotorEstimatorPack",
    "MotorTargets",
    "ModelCard",
    "PARAMETER_ORDER",
    "SourcedParameter",
    "THESIS_CITATION",
    "exact_step",
    "load_pack_targets",
    "load_sourced_parameters",
    "model_card",
    "network_loss_w",
    "system_matrix",
]
