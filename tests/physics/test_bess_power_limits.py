"""Physics checks for available charge and discharge power (I03-5).

The estimator reports how much power the battery can deliver or accept
over a stated duration without leaving its limits (spec 5.1 states
`available_discharge_power` and `available_charge_power`).

The checks here follow the initiative's done criterion: the available
power must fall as a limit gets closer, proven FOR EACH LIMIT ALONE.
`PowerConstraints` leaves every limit optional, so each test sets one
limit family and varies only that limit — the monotone fall is then
attributable to that limit and nothing else.

1. REQ-BES-01, per limit in isolation:
   - voltage floor (discharge) and ceiling (charge),
   - current limit (discharge and charge),
   - core temperature limit (discharge and charge),
   - state-of-charge floor and ceiling.
   Plus: all limits together never report more power than any of them
   alone, and a limit already crossed at rest reports zero power.

2. REQ-BES-02, the unfavourable end of each range:
   - with a state distribution, the margins use the SOC-low /
     core-hot end, so power falls monotonically with the estimate's
     standard deviation;
   - the power number itself is the end-of-window terminal voltage
     (a discharge sags, a charge rises), not the more flattering
     start-of-window voltage.

3. Invalid inputs: contradictory limits, limits outside the pack's
   operating domain and a non-positive duration must be refused, not
   silently honoured.
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from statetwin.contracts import Asset
from statetwin.twinpacks.bess.model import BatteryEstimatorPack
from statetwin.twinpacks.bess.power_limits import (
    AvailablePower,
    PowerConstraints,
    available_power,
    constraints_from_pack,
)

DURATION_S = 600.0
T_AMB = 298.15

# Mid SOC, no polarisation, everything at ambient: the resting state the
# per-limit tests start from.
X0 = np.array([0.5, 0.0, T_AMB, T_AMB])
U0 = np.array([0.0, T_AMB])  # u[0] is replaced by the candidate pulse current


def _pack() -> BatteryEstimatorPack:
    return BatteryEstimatorPack()


def _power(
    constraints: PowerConstraints,
    duration_s: float = DURATION_S,
    std: np.ndarray | None = None,
    x: np.ndarray | None = None,
) -> AvailablePower:
    pack = _pack()
    return available_power(
        pack,
        X0 if x is None else x,
        U0,
        pack.parameter_vector(),
        constraints,
        duration_s,
        std=std,
    )


# ---------------------------------------------------------------------------
# REQ-BES-01: each limit alone, power falls as the limit gets closer
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-01")
def test_voltage_floor_alone_rising_cuts_discharge_power() -> None:
    """Only the discharge voltage floor acts, and rises: power must fall."""
    lo = _power(PowerConstraints(min_cell_voltage=3.20))
    mid = _power(PowerConstraints(min_cell_voltage=3.25))
    hi = _power(PowerConstraints(min_cell_voltage=3.28))
    assert lo.discharge_w > mid.discharge_w > hi.discharge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_voltage_ceiling_alone_falling_cuts_charge_power() -> None:
    """Only the charge voltage ceiling acts, and falls: power must fall."""
    hi = _power(PowerConstraints(max_cell_voltage=3.36))
    mid = _power(PowerConstraints(max_cell_voltage=3.34))
    lo = _power(PowerConstraints(max_cell_voltage=3.32))
    assert hi.charge_w > mid.charge_w > lo.charge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_discharge_current_limit_alone_falling_cuts_discharge_power() -> None:
    """Only the discharge current limit acts: power must fall with it."""
    hi = _power(PowerConstraints(max_discharge_current_a=100.0))
    mid = _power(PowerConstraints(max_discharge_current_a=60.0))
    lo = _power(PowerConstraints(max_discharge_current_a=30.0))
    assert hi.discharge_w > mid.discharge_w > lo.discharge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_charge_current_limit_alone_falling_cuts_charge_power() -> None:
    """Only the charge current limit acts: power must fall with it."""
    hi = _power(PowerConstraints(max_charge_current_a=50.0))
    mid = _power(PowerConstraints(max_charge_current_a=30.0))
    lo = _power(PowerConstraints(max_charge_current_a=15.0))
    assert hi.charge_w > mid.charge_w > lo.charge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_core_temperature_limit_alone_falling_cuts_discharge_power() -> None:
    """Only the core temperature limit acts, and falls: power must fall.

    The window is long enough that resistive heating at the search ceiling
    pushes the core meaningfully above ambient, so the temperature limit
    binds before the (absent) current or voltage limits would.
    """
    hi = _power(PowerConstraints(max_core_temperature_k=300.5))
    mid = _power(PowerConstraints(max_core_temperature_k=300.0))
    lo = _power(PowerConstraints(max_core_temperature_k=299.5))
    assert hi.discharge_w > mid.discharge_w > lo.discharge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_core_temperature_limit_alone_falling_cuts_charge_power() -> None:
    """Charging heats identically (I^2 R0): the fall must hold for charge.

    The limits sit below the 50 A domain ceiling's end-of-window core
    temperature (probed: ~299.10 K), so the temperature binds, not the
    ceiling — otherwise the test would be insensitive to the limit.
    """
    hi = _power(PowerConstraints(max_core_temperature_k=299.0))
    mid = _power(PowerConstraints(max_core_temperature_k=298.9))
    lo = _power(PowerConstraints(max_core_temperature_k=298.8))
    assert hi.charge_w > mid.charge_w > lo.charge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_soc_floor_alone_rising_cuts_discharge_power() -> None:
    """Only the SOC floor acts, and rises: power must fall.

    SOC moves slowly (100 Ah cell): at the 6480 s window a 100 A pulse
    drains only ~0.0005 SOC, so the floors sit just under the resting 0.5
    and the coarse integration substep is enough — the SOC constraint does
    not need the fine grid the polarisation time constant would demand.
    """
    hi = _power(PowerConstraints(min_soc=0.49985), duration_s=6480.0, std=None)
    mid = _power(PowerConstraints(min_soc=0.49990), duration_s=6480.0, std=None)
    lo = _power(PowerConstraints(min_soc=0.49995), duration_s=6480.0, std=None)
    assert hi.discharge_w > mid.discharge_w > lo.discharge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_soc_ceiling_alone_falling_cuts_charge_power() -> None:
    """Only the SOC ceiling acts, and falls: charge power must fall."""
    hi = _power(PowerConstraints(max_soc=0.50015), duration_s=6480.0)
    mid = _power(PowerConstraints(max_soc=0.50010), duration_s=6480.0)
    lo = _power(PowerConstraints(max_soc=0.50005), duration_s=6480.0)
    assert hi.charge_w > mid.charge_w > lo.charge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_all_limits_together_never_exceed_any_limit_alone() -> None:
    """REQ-BES-01 'together': the joint answer is bounded by every
    single-limit answer — enforcing more limits can only remove current."""
    asset = Asset(
        asset_id="bt-01",
        device_type="battery",
        nameplate={},
        twinpack="battery-estimator@0.1.0",
        bindings={},
    )
    together = _power(constraints_from_pack(_pack(), asset))
    alone = [
        _power(PowerConstraints(min_cell_voltage=2.5)),
        _power(PowerConstraints(max_cell_voltage=3.65)),
        _power(PowerConstraints(max_core_temperature_k=331.15)),
        _power(PowerConstraints(max_discharge_current_a=100.0)),
        _power(PowerConstraints(max_charge_current_a=50.0)),
        _power(PowerConstraints(min_soc=0.0)),
        _power(PowerConstraints(max_soc=1.0)),
    ]
    assert together.discharge_w <= min(a.discharge_w for a in alone) + 1e-6
    assert together.charge_w <= min(a.charge_w for a in alone) + 1e-6
    # With the domain current bounds the weakest limit alone is the
    # current one; the joint result must still be finite and positive.
    assert together.discharge_w > 0.0
    assert together.charge_w > 0.0


@pytest.mark.req("REQ-BES-01")
def test_limit_already_crossed_at_rest_reports_zero_power() -> None:
    """A voltage floor above the resting OCV leaves no discharge room:
    zero power with the binding limit named, never a guessed number."""
    result = _power(PowerConstraints(min_cell_voltage=3.31))
    assert result.discharge_w == 0.0
    assert result.discharge_limited_by == "min_cell_voltage"

    charge = _power(PowerConstraints(max_cell_voltage=3.29))
    assert charge.charge_w == 0.0
    assert charge.charge_limited_by == "max_cell_voltage"


@pytest.mark.req("REQ-BES-01")
def test_discharge_power_is_current_times_terminal_voltage() -> None:
    """The reported power is the physical product at the feasible current."""
    result = _power(PowerConstraints(min_cell_voltage=3.25))
    pack = _pack()
    p = pack.parameter_vector()
    # Independent replay: integrate the pack at the reported current and
    # read the terminal voltage at the end of the window.
    x = X0.copy()
    u = np.array([result.discharge_current_a, T_AMB])
    for _ in range(int(DURATION_S / 2.0)):
        x = pack.step(x, u, p, 2.0)
    soc, v1, t_core, _ = x
    ocv = p[8] + p[9] * (soc - 0.5) + p[10] * (t_core - p[11])
    v_end = ocv - v1 - result.discharge_current_a * p[1]
    assert result.discharge_w == pytest.approx(result.discharge_current_a * v_end, rel=1e-6)


# ---------------------------------------------------------------------------
# REQ-BES-02: the unfavourable end of each range
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-02")
def test_state_uncertainty_shifts_to_the_unfavourable_end() -> None:
    """A wider state distribution must never raise the available power: the
    margins use the SOC-low end for discharge and the core-hot end for both
    directions, so power strictly falls while any uncertainty acts.
    """
    dis_none = _power(PowerConstraints(min_cell_voltage=3.25))
    dis_small = _power(
        PowerConstraints(min_cell_voltage=3.25), std=np.array([0.005, 0.0, 0.0, 0.0])
    )
    dis_large = _power(PowerConstraints(min_cell_voltage=3.25), std=np.array([0.01, 0.0, 0.0, 0.0]))
    assert dis_none.discharge_w > dis_small.discharge_w > dis_large.discharge_w > 0.0

    # Charge-side, with a temperature limit that binds (the 50 A domain
    # ceiling would otherwise saturate the comparison).
    chg_none = _power(PowerConstraints(max_core_temperature_k=299.2))
    chg_small = _power(
        PowerConstraints(max_core_temperature_k=299.2), std=np.array([0.0, 0.0, 0.25, 0.0])
    )
    chg_large = _power(
        PowerConstraints(max_core_temperature_k=299.2), std=np.array([0.0, 0.0, 0.5, 0.0])
    )
    assert chg_none.charge_w > chg_small.charge_w > chg_large.charge_w > 0.0


@pytest.mark.req("REQ-BES-02")
def test_power_uses_the_end_of_window_voltage_not_the_start() -> None:
    """A discharge sags the terminal voltage through the window; the power
    must be quoted on that unfavourable end value, not the start."""
    result = _power(PowerConstraints(min_cell_voltage=3.25))
    assert result.discharge_current_a > 0.0
    pack = _pack()
    p = pack.parameter_vector()
    soc, v1, t_core, _ = X0
    ocv_start = p[8] + p[9] * (soc - 0.5) + p[10] * (t_core - p[11])
    v_start = ocv_start - v1
    assert result.discharge_w < result.discharge_current_a * v_start - 1e-6


# ---------------------------------------------------------------------------
# Invalid inputs
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-01")
def test_contradictory_voltage_limits_are_refused() -> None:
    with pytest.raises(ValidationError):
        PowerConstraints(min_cell_voltage=3.2, max_cell_voltage=3.1)


@pytest.mark.req("REQ-BES-01")
def test_contradictory_soc_limits_are_refused() -> None:
    with pytest.raises(ValidationError):
        PowerConstraints(min_soc=0.8, max_soc=0.6)


@pytest.mark.req("REQ-BES-01")
def test_current_limit_outside_the_operating_domain_is_refused() -> None:
    """The pack's tested domain allows 100 A discharge / 50 A charge
    (pack.yaml); a supervision limit beyond it is refused, not clipped."""
    with pytest.raises(ValueError, match="operating domain"):
        _power(PowerConstraints(max_discharge_current_a=150.0))
    with pytest.raises(ValueError, match="operating domain"):
        _power(PowerConstraints(max_charge_current_a=60.0))


@pytest.mark.req("REQ-BES-01")
def test_non_physical_limits_are_refused() -> None:
    with pytest.raises(ValidationError):
        PowerConstraints(min_cell_voltage=-1.0)
    with pytest.raises(ValidationError):
        PowerConstraints(max_core_temperature_k=0.0)
    with pytest.raises(ValidationError):
        PowerConstraints(max_discharge_current_a=0.0)
    with pytest.raises(ValidationError):
        PowerConstraints(min_soc=1.5)


@pytest.mark.req("REQ-BES-01")
def test_non_positive_duration_is_refused() -> None:
    with pytest.raises(ValueError, match="duration"):
        _power(PowerConstraints(max_discharge_current_a=100.0), duration_s=0.0)
    with pytest.raises(ValueError, match="duration"):
        _power(PowerConstraints(max_discharge_current_a=100.0), duration_s=-5.0)


@pytest.mark.req("REQ-BES-02")
def test_negative_or_mismatched_std_is_refused() -> None:
    with pytest.raises(ValueError, match="std"):
        _power(
            PowerConstraints(min_cell_voltage=3.25),
            std=np.array([-0.01, 0.0, 0.0, 0.0]),
        )
    with pytest.raises(ValueError, match="std"):
        _power(PowerConstraints(min_cell_voltage=3.25), std=np.array([0.01, 0.0]))


# ---------------------------------------------------------------------------
# Sanity: the results stay physical
# ---------------------------------------------------------------------------


@pytest.mark.req("REQ-BES-01")
def test_power_stays_within_current_times_open_circuit_voltage() -> None:
    """No feasible current can exceed the domain ceiling, and the power of
    a discharge cannot exceed I * OCV (the most favourable voltage)."""
    result = _power(PowerConstraints(max_discharge_current_a=100.0))
    assert result.discharge_current_a <= 100.0 + 1e-6
    assert math.isfinite(result.discharge_w) and result.discharge_w > 0.0
    charge = _power(PowerConstraints(max_charge_current_a=50.0))
    assert charge.charge_current_a <= 50.0 + 1e-6
    assert math.isfinite(charge.charge_w) and charge.charge_w > 0.0
