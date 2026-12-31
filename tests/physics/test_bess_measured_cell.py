"""The A123 26650 cell: published values, and a real LFP voltage curve.

The checks use numbers from the paper (Lin et al., J. Power Sources 257, 2014),
never from the simulator: agreeing with the simulator would prove nothing.
"""

import numpy as np
import pytest

from statetwin.twinpacks.bess import (
    BatteryConfig,
    ModuleConfig,
    build_module_pack,
)
from statetwin.twinpacks.bess.cells import A123_26650, a123_26650_pack


def _rest_voltage(pack, soc: float) -> float:
    x = [soc, 0.0, 298.15, 298.15]
    return float(pack.measure(x, [0.0, 298.15], pack.parameter_vector())[0])


@pytest.mark.req("REQ-PCK-05")
def test_the_published_thermal_values_are_used():
    config = A123_26650
    assert (config.c_core, config.c_surface, config.rcs, config.rsa) == (62.7, 4.5, 1.94, 3.19)
    assert config.capacity_as == 2.3 * 3600.0


@pytest.mark.req("REQ-PCK-05")
def test_the_curve_is_flat_in_the_middle_and_steep_at_the_ends():
    pack = a123_26650_pack()
    volts = {soc: _rest_voltage(pack, soc) for soc in (0.02, 0.1, 0.3, 0.7, 0.95, 1.0)}
    assert volts[0.7] - volts[0.3] < 0.06  # the LFP plateau
    assert volts[0.1] - volts[0.02] > 0.2
    assert volts[1.0] - volts[0.95] > 0.15
    assert _rest_voltage(pack, 0.5) == pytest.approx(3.311, abs=0.005)


@pytest.mark.req("REQ-PCK-05")
def test_every_published_value_names_the_paper():
    parameters = a123_26650_pack().parameters()
    for name in ("c_core", "c_surface", "rcs", "rsa", "r0", "r1", "c1", "ocv_mid"):
        assert "Lin" in parameters[name].source, name


@pytest.mark.req("REQ-PCK-02")
def test_the_table_and_the_model_use_the_same_values():
    pack = a123_26650_pack()
    values = [parameter.value for parameter in pack.parameters().values()]
    np.testing.assert_array_equal(values, pack.parameter_vector())


@pytest.mark.req("REQ-PCK-05")
@pytest.mark.parametrize(
    "curve",
    [
        ((0.0, 3.0),),  # one point
        ((0.0, 3.0), (0.0, 3.1), (1.0, 3.4)),  # SOC repeats
        ((0.1, 3.0), (1.0, 3.4)),  # does not start at empty
        ((0.0, 3.3), (0.5, 3.2), (1.0, 3.4)),  # voltage falls while charging
        ((0.0, 3.0), (1.0, float("nan"))),
    ],
)
def test_an_impossible_curve_is_refused(curve):
    with pytest.raises(ValueError, match="ocv_curve"):
        BatteryConfig(ocv_curve=curve)


@pytest.mark.req("REQ-BES-03")
def test_a_module_keeps_the_cell_curve():
    pack = build_module_pack(ModuleConfig(cell=A123_26650, n_series=2, n_parallel=3))
    x = np.tile([0.05, 0.0, 298.15, 298.15], 2)
    volts = pack.measure(x, [0.0, 298.15], pack.parameter_vector())[0]
    assert volts == pytest.approx(2 * _rest_voltage(a123_26650_pack(), 0.05))
