"""Published parameters for one real cell: the A123 26650, 2.3 Ah LFP.

Source for every value unless its entry says otherwise:

    X. Lin et al., "A lumped-parameter electro-thermal model for cylindrical
    batteries", Journal of Power Sources 257 (2014) 1-11,
    doi:10.1016/j.jpowsour.2014.01.097.

The paper measured this cell type on a bench. None of these numbers comes from
the simulator, and none was adjusted to agree with it.
"""

from __future__ import annotations

from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack
from statetwin.twinpacks.bess.parameters import SourcedParameter

_PAPER = "Lin et al., J. Power Sources 257 (2014) 1-11"

# (SOC, volts): the average of the C/20 charge and discharge curves in Fig. 7,
# read from the figure's vector coordinates. Reading error is about 2 mV.
OCV_CURVE: tuple[tuple[float, float], ...] = (
    (0.00, 2.399),
    (0.01, 2.743),
    (0.02, 2.871),
    (0.05, 3.054),
    (0.10, 3.197),
    (0.15, 3.224),
    (0.20, 3.252),
    (0.25, 3.271),
    (0.30, 3.286),
    (0.35, 3.297),
    (0.40, 3.304),
    (0.50, 3.311),
    (0.60, 3.322),
    (0.65, 3.329),
    (0.70, 3.339),
    (0.75, 3.345),
    (0.80, 3.347),
    (0.85, 3.350),
    (0.90, 3.355),
    (0.95, 3.370),
    (0.97, 3.393),
    (0.98, 3.421),
    (0.99, 3.474),
    (1.00, 3.578),
)

# Half the gap between the charge and discharge curves in Fig. 7 is 14-30 mV
# between 10% and 95% SOC. The model has one curve, so this is its voltage error.
OCV_HYSTERESIS_STD_V = 0.02

A123_26650 = BatteryConfig(
    capacity_as=2.3 * 3600.0,
    r0=0.0104,
    r1=0.015,
    c1=2300.0,
    c_core=62.7,
    c_surface=4.5,
    rcs=1.94,
    rsa=3.19,
    ocv_mid=3.311,
    d_ocv_d_soc=0.0,
    d_ocv_d_t=0.0,
    t_ref=298.15,
    ocv_curve=OCV_CURVE,
)

PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "capacity": SourcedParameter(
        value=A123_26650.capacity_as,
        unit="A*s/1",
        uncertainty=0.2 * 3600.0,
        source=f"A123 ANR26650M1A datasheet, April 2009: 2.3 Ah nominal. {_PAPER} "
        "measured 2.1 Ah on its own sample, hence the band",
    ),
    "r0": SourcedParameter(
        value=A123_26650.r0,
        unit="V/A",
        uncertainty=0.0015,
        source=f"{_PAPER}, Fig. 8 at 25 degC, mean of charge and discharge; "
        "the band covers 15-35 degC roughly and is an assumption",
    ),
    "r1": SourcedParameter(
        value=A123_26650.r1,
        unit="V/A",
        uncertainty=0.003,
        source=f"{_PAPER}, Fig. 10 at 25 degC, read by eye over 10-90% SOC",
    ),
    "c1": SourcedParameter(
        value=A123_26650.c1,
        unit="A*s/V",
        uncertainty=400.0,
        source=f"{_PAPER}, Fig. 12 at 25 degC, read by eye over 10-90% SOC. The paper's "
        "slower second pair (Figs. 11 and 13) is not modelled",
    ),
    "c_core": SourcedParameter(
        value=A123_26650.c_core,
        unit="J/K",
        uncertainty=1.9,
        source=f"{_PAPER}, Table 1: 62.7 J/K, 95% interval 59.1-66.4",
    ),
    "c_surface": SourcedParameter(
        value=A123_26650.c_surface,
        unit="J/K",
        uncertainty=0.5,
        source=f"{_PAPER}, Table 1: 4.5 J/K, calculated there from the casing; "
        "no interval is given, so the band is an assumption",
    ),
    "rcs": SourcedParameter(
        value=A123_26650.rcs,
        unit="K/W",
        uncertainty=0.04,
        source=f"{_PAPER}, Table 1: 1.94 K/W, 95% interval 1.86-2.01",
    ),
    "rsa": SourcedParameter(
        value=A123_26650.rsa,
        unit="K/W",
        uncertainty=3.0,
        source=f"{_PAPER}, Table 1: 3.19 K/W in the paper's fan-cooled chamber. It depends "
        "on the installation, so the band is a wide assumption",
    ),
    "ocv_mid": SourcedParameter(
        value=A123_26650.ocv_mid,
        unit="V",
        uncertainty=OCV_HYSTERESIS_STD_V,
        source=f"{_PAPER}, Fig. 7 at 50% SOC. The full curve is OCV_CURVE in this module",
    ),
    "d_ocv_d_soc": SourcedParameter(
        value=0.0,
        unit="V",
        uncertainty=0.0,
        source="not used: OCV_CURVE replaces the straight line",
    ),
    "d_ocv_d_t": SourcedParameter(
        value=0.0,
        unit="V/K",
        uncertainty=0.0003,
        source="assumption: the temperature effect on voltage is left out; the band is the "
        "size the default pack assumes",
    ),
    "t_ref": SourcedParameter(
        value=298.15,
        unit="K",
        uncertainty=0.0,
        source="convention: 25 degC reference",
    ),
}


def a123_26650_pack() -> BatteryEstimatorPack:
    """The battery pack for this cell, with its own sources."""
    return BatteryEstimatorPack(A123_26650, parameter_table=PARAMETER_TABLE)
