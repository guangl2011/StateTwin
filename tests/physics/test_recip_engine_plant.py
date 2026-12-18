"""Independent checks of the reciprocating-engine plant (I05-2, REQ-SBX-10).

The plant is a mean-value engine model (MVEM) genset: an isochronous
speed governor over a fuel map, a first-order turbocharger lag with a
fuel/air (smoke) limit, a swing equation for the rotor, and a
first-order AVR over an armature-reaction drop. The checks below
compare its behaviour against two independent public references:

1. Steady-state and transient limits — ISO 8528-5, Table 1, performance
   class G2, as reproduced in Cummins' white paper "Transient
   Performance of Generating Sets" (P. Ponte, Bulletin 5544421,
   mart.cummins.com/imagelibrary/data/assetfiles/0058629.pdf, values
   from ISO 8528-5:2018):

   - steady-state frequency band beta_f <= 1.5 % of rated;
   - steady-state voltage deviation delta_Ust <= 2.5 % of rated;
   - transient frequency deviation on a load increase from the initial
     frequency >= -10 % (G2, isochronous);
   - transient voltage deviation on a load increase >= -20 %;
   - frequency recovery time t_f,in <= 5 s into the recovery band
     alpha_f = 2 % of rated (load increase); after a load decrease the
     recovery time is AMC (agreed between manufacturer and customer),
     so the plant is checked for convergence, not against a standard
     time;
   - voltage recovery time t_U,in/t_U,de <= 6 s back into the
     steady-state band;
   - on a load decrease: frequency rise <= +12 %, voltage rise
     <= +25 %.

   The owner's targets in `acceptance/metrics.yaml` (D-01, G1 memo)
   carry the same G2 numbers. No target is restated here from memory:
   every limit this file asserts is quoted above with its source.

2. Nameplate and steady-state fuel map — the Caterpillar C32 generator
   set datasheet, performance no. EM0777-01 (2021-06-07): 1000 ekW at
   1500 rpm (4-pole, 50 Hz), fuel consumption 249.0 / 183.0 / 126.7 /
   74.0 L/h at 100 / 75 / 50 / 25 % load, fuel LHV 42 780 kJ/kg,
   density 850 g/L, exhaust stack gas temperature 464.6 degC at 100 %
   load. Fuel power is computed from the datasheet's own LHV and
   density — no conversion is assumed.

Nameplate data is the one quantity the simulator and the estimator may
share (AGENTS.md rule 4); both use the EM0777-01 machine. Controller
time constants, the armature-reactance drop, the turbocharger lag, the
rotor inertia constant, friction/windage and the exhaust-temperature
shape between the two quoted loads are the plant's stated assumptions
(marked in the plant docstring), not measured data: no public source
quotes them for this machine.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.recip_engine import (
    ReciprocatingEnginePlant,
    steady_fuel_pu,
)
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

# Nameplate (Caterpillar C32 datasheet, performance no. EM0777-01):
# 1000 ekW at 1500 rpm. 1500 rpm is synchronous speed of a 4-pole
# machine at 50 Hz.
P_RATED_W = 1.0e6
F_RATED_HZ = 50.0
V_RATED_V = 400.0  # the plant's stated default (assumption for this class)

# Datasheet fuel points (L/h at 25 / 50 / 75 / 100 % load); the
# steady-fuel expectations below run them through the plant's
# `steady_fuel_pu`, which converts with the datasheet's own LHV
# (42 780 kJ/kg) and density (850 g/L).
FUEL_L_PER_H = (74.0, 126.7, 183.0, 249.0)
FUEL_POWER_W = tuple(litres * 0.850 * 42.780e6 / 3600.0 for litres in FUEL_L_PER_H)
FUEL_PU = tuple(p / FUEL_POWER_W[3] for p in FUEL_POWER_W)
LOAD_FRACTIONS = (0.25, 0.50, 0.75, 1.00)

# ISO 8528-5 G2 limits (Cummins white paper 5544421, Table 1), ratios
# of rated values.
SS_FREQUENCY_BAND = 0.015
SS_VOLTAGE_BAND = 0.025
LOAD_STEP_FREQUENCY_DIP_LIMIT = 0.10
LOAD_STEP_VOLTAGE_DIP_LIMIT = 0.20
LOAD_STEP_FREQUENCY_RISE_LIMIT = 0.12
LOAD_STEP_VOLTAGE_RISE_LIMIT = 0.25
FREQUENCY_RECOVERY_BAND = 0.02  # alpha_f, G2
FREQUENCY_RECOVERY_TIME_S = 5.0
VOLTAGE_RECOVERY_TIME_S = 6.0

# The datasheet's single-step load-acceptance figure for base loads up
# to 67 % (see plant docstring sources): the largest step the plant is
# asked to accept in one jump.
SINGLE_STEP_FRACTION = 0.33

T_STEP_S = 30.0  # load steps happen here, after settling
SETTLE_S = 10.0  # steady-state judged over the last window before a step
DT_S = 0.1


def _run(inputs, duration_s: float, **kwargs) -> tuple[np.ndarray, ...]:
    """Run the engine and return (times, frequency, voltage, power_out)."""
    runner = FixedStepRunner(
        ReciprocatingEnginePlant(**kwargs),
        RunConfig(step_s=DT_S, duration_s=duration_s, seed=0),
        inputs=inputs,
    )
    result = runner.run()
    times = np.array(result.times)
    frequency = np.array([o["frequency_hz"] for o in result.outputs])
    voltage = np.array([o["terminal_voltage_v"] for o in result.outputs])
    power = np.array([o["p_generator"] for o in result.outputs])
    return times, frequency, voltage, power


def _steady_values(times: np.ndarray, values: np.ndarray, t_end: float) -> np.ndarray:
    """The samples of the settled window just before `t_end`."""
    window = (times >= t_end - SETTLE_S) & (times < t_end)
    assert window.sum() >= 10, "settled window too short to judge steady state"
    return values[window]


def _dip_ratio(
    times: np.ndarray, values: np.ndarray, t_step: float, pre: float, rated: float
) -> float:
    """The deepest excursion below `pre` after the step, as a ratio of rated."""
    window = (times > t_step) & (times <= t_step + 3.0)
    return float((pre - values[window].min()) / rated)


def _rise_ratio(
    times: np.ndarray, values: np.ndarray, t_step: float, pre: float, rated: float
) -> float:
    """The highest excursion above `pre` after the step, as a ratio of rated."""
    window = (times > t_step) & (times <= t_step + 3.0)
    return float((values[window].max() - pre) / rated)


def _recovery_time_s(
    times: np.ndarray, values: np.ndarray, t_step: float, center: float, band: float
) -> float:
    """Time from the step until the signal stays inside its band for good.

    Measured the way ISO 8528-5 defines recovery: the last instant the
    signal sits outside the band after the step. A limit cycle that
    re-exits the band therefore fails, as it should.
    """
    outside = (times > t_step) & (np.abs(values - center) > band)
    if not outside.any():
        return 0.0
    return float(times[np.max(np.nonzero(outside)[0])] - t_step)


def _constant(load_w: float):
    return lambda t: {"p_load": load_w}


def _step_at(load_before_w: float, load_after_w: float):
    return lambda t: {"p_load": load_before_w if t < T_STEP_S else load_after_w}


class TestRegistry:
    def test_engine_is_registered_under_its_name(self) -> None:
        assert "reciprocating_engine" in known_plants()
        plant = create_plant("reciprocating_engine")
        assert isinstance(plant, ReciprocatingEnginePlant)
        assert isinstance(plant, Plant)


class TestNameplateAgainstDatasheet:
    """REQ-SBX-10: the nameplate is the cited C32 machine, exactly."""

    @pytest.mark.req("REQ-SBX-10")
    def test_nameplate_matches_the_cited_datasheet(self) -> None:
        plant = ReciprocatingEnginePlant()
        assert plant.rated_real_power_w == pytest.approx(P_RATED_W)
        assert plant.rated_frequency_hz == pytest.approx(F_RATED_HZ)


class TestSteadyStateBands:
    """REQ-SBX-10: settled operation inside the ISO 8528-5 G2 bands."""

    @pytest.mark.req("REQ-SBX-10")
    @pytest.mark.parametrize("load_fraction", LOAD_FRACTIONS)
    def test_frequency_and_voltage_hold_the_g2_bands(self, load_fraction) -> None:
        times, frequency, voltage, power = _run(
            _constant(load_fraction * P_RATED_W), duration_s=60.0
        )
        freq_window = _steady_values(times, frequency, 60.0)
        volt_window = _steady_values(times, voltage, 60.0)
        power_window = _steady_values(times, power, 60.0)
        assert np.max(np.abs(freq_window - F_RATED_HZ)) / F_RATED_HZ <= SS_FREQUENCY_BAND
        assert np.max(np.abs(volt_window - V_RATED_V)) / V_RATED_V <= SS_VOLTAGE_BAND
        # What the bus cares about: the plant actually delivers the load.
        demand = load_fraction * P_RATED_W
        assert np.max(np.abs(power_window - demand)) / demand <= 0.01


class TestSteadyStateFuelMap:
    """REQ-SBX-10: settled fuel sits on the datasheet's consumption points."""

    @pytest.mark.req("REQ-SBX-10")
    @pytest.mark.parametrize("load_fraction", LOAD_FRACTIONS)
    def test_steady_fuel_matches_the_datasheet_points(self, load_fraction) -> None:
        # Expected fuel: the datasheet point for the load plus the
        # plant's friction assumption (the datasheet quotes genset
        # output; friction rides on top) — `steady_fuel_pu` makes that
        # bookkeeping explicit.
        expected_pu = steady_fuel_pu(load_fraction)
        runner = FixedStepRunner(
            ReciprocatingEnginePlant(),
            RunConfig(step_s=DT_S, duration_s=60.0, seed=0),
            inputs=_constant(load_fraction * P_RATED_W),
        )
        result = runner.run()
        fuel_window = _steady_values(
            np.array(result.times),
            np.array([s["fuel_pu"] for s in result.states]),
            60.0,
        )
        assert np.max(np.abs(fuel_window - expected_pu)) <= 0.01


class TestLoadAcceptance:
    """REQ-SBX-10: a single-step load acceptance inside the G2 limits."""

    @pytest.mark.req("REQ-SBX-10")
    def test_step_dips_stay_inside_the_g2_limits(self) -> None:
        after = SINGLE_STEP_FRACTION * P_RATED_W
        times, frequency, voltage, _ = _run(_step_at(0.0, after), duration_s=60.0)
        f_pre = np.mean(_steady_values(times, frequency, T_STEP_S))
        v_pre = np.mean(_steady_values(times, voltage, T_STEP_S))
        freq_dip = _dip_ratio(times, frequency, T_STEP_S, f_pre, F_RATED_HZ)
        volt_dip = _dip_ratio(times, voltage, T_STEP_S, v_pre, V_RATED_V)
        assert freq_dip <= LOAD_STEP_FREQUENCY_DIP_LIMIT, f"frequency dip {freq_dip:.4f}"
        assert volt_dip <= LOAD_STEP_VOLTAGE_DIP_LIMIT, f"voltage dip {volt_dip:.4f}"

    @pytest.mark.req("REQ-SBX-10")
    def test_step_recovers_within_the_g2_times(self) -> None:
        after = SINGLE_STEP_FRACTION * P_RATED_W
        times, frequency, voltage, _ = _run(_step_at(0.0, after), duration_s=60.0)
        f_pre = np.mean(_steady_values(times, frequency, T_STEP_S))
        freq_recovery = _recovery_time_s(
            times, frequency, T_STEP_S, f_pre, FREQUENCY_RECOVERY_BAND * F_RATED_HZ
        )
        volt_recovery = _recovery_time_s(
            times, voltage, T_STEP_S, V_RATED_V, SS_VOLTAGE_BAND * V_RATED_V
        )
        assert freq_recovery <= FREQUENCY_RECOVERY_TIME_S, (
            f"frequency recovery {freq_recovery:.2f} s"
        )
        assert volt_recovery <= VOLTAGE_RECOVERY_TIME_S, f"voltage recovery {volt_recovery:.2f} s"

    @pytest.mark.req("REQ-SBX-10")
    def test_step_from_a_loaded_base_stays_inside_the_g2_limits(self) -> None:
        # The datasheet's single-step capability applies from base loads
        # up to 67 %: 30 % -> 63 % sits inside that contract.
        before, after = 0.30 * P_RATED_W, 0.63 * P_RATED_W
        times, frequency, voltage, _ = _run(_step_at(before, after), duration_s=60.0)
        f_pre = np.mean(_steady_values(times, frequency, T_STEP_S))
        v_pre = np.mean(_steady_values(times, voltage, T_STEP_S))
        assert _dip_ratio(times, frequency, T_STEP_S, f_pre, F_RATED_HZ) <= (
            LOAD_STEP_FREQUENCY_DIP_LIMIT
        )
        assert _dip_ratio(times, voltage, T_STEP_S, v_pre, V_RATED_V) <= (
            LOAD_STEP_VOLTAGE_DIP_LIMIT
        )


class TestLoadRejection:
    """REQ-SBX-10: load rejection inside the G2 rise limits."""

    @pytest.mark.req("REQ-SBX-10")
    def test_rejection_rises_stay_inside_the_g2_limits(self) -> None:
        before = 0.50 * P_RATED_W
        times, frequency, voltage, _ = _run(_step_at(before, 0.0), duration_s=60.0)
        f_pre = np.mean(_steady_values(times, frequency, T_STEP_S))
        v_pre = np.mean(_steady_values(times, voltage, T_STEP_S))
        freq_rise = _rise_ratio(times, frequency, T_STEP_S, f_pre, F_RATED_HZ)
        volt_rise = _rise_ratio(times, voltage, T_STEP_S, v_pre, V_RATED_V)
        assert freq_rise <= LOAD_STEP_FREQUENCY_RISE_LIMIT, f"frequency rise {freq_rise:.4f}"
        assert volt_rise <= LOAD_STEP_VOLTAGE_RISE_LIMIT, f"voltage rise {volt_rise:.4f}"

    @pytest.mark.req("REQ-SBX-10")
    def test_rejection_recovers_within_the_g2_times(self) -> None:
        before = 0.50 * P_RATED_W
        times, frequency, voltage, _ = _run(_step_at(before, 0.0), duration_s=60.0)
        # Voltage recovery after a load decrease is bounded (6 s).
        volt_recovery = _recovery_time_s(
            times, voltage, T_STEP_S, V_RATED_V, SS_VOLTAGE_BAND * V_RATED_V
        )
        assert volt_recovery <= VOLTAGE_RECOVERY_TIME_S, f"voltage recovery {volt_recovery:.2f} s"
        # Frequency recovery after a load decrease is AMC in ISO
        # 8528-5:2018 (no standard time bound): the plant is required
        # to converge back into the recovery band, not to do so within
        # a quoted time.
        assert np.max(np.abs(frequency[-50:] - F_RATED_HZ)) <= (
            FREQUENCY_RECOVERY_BAND * F_RATED_HZ
        )


class TestExhaustTemperature:
    """The 100 % load point is cited datasheet data; the shape is an assumption."""

    @pytest.mark.req("REQ-SBX-10")
    def test_steady_stack_temperature_at_rated_load_matches_the_datasheet(self) -> None:
        runner = FixedStepRunner(
            ReciprocatingEnginePlant(),
            RunConfig(step_s=DT_S, duration_s=120.0, seed=0),
            inputs=_constant(P_RATED_W),
        )
        result = runner.run()
        temp_window = _steady_values(
            np.array(result.times),
            np.array([s["exhaust_temperature_k"] for s in result.states]),
            120.0,
        )
        stack_100_k = 464.6 + 273.15  # datasheet EM0777-01, 100 % load
        assert np.max(np.abs(temp_window - stack_100_k)) <= 1.0

    def test_stack_temperature_rises_monotonically_with_load(self) -> None:
        def settled_stack(load_w: float) -> float:
            runner = FixedStepRunner(
                ReciprocatingEnginePlant(),
                RunConfig(step_s=DT_S, duration_s=120.0, seed=0),
                inputs=_constant(load_w),
            )
            result = runner.run()
            return float(
                np.mean(
                    _steady_values(
                        np.array(result.times),
                        np.array([s["exhaust_temperature_k"] for s in result.states]),
                        120.0,
                    )
                )
            )

        quarter = settled_stack(0.25 * P_RATED_W)
        full = settled_stack(P_RATED_W)
        assert quarter < full


class TestMechanics:
    def test_step_before_reset_raises(self) -> None:
        plant = ReciprocatingEnginePlant()
        with pytest.raises(RuntimeError, match="reset"):
            plant.step({"p_load": 0.0}, dt=0.1)

    def test_rejects_a_negative_or_non_finite_load(self) -> None:
        plant = ReciprocatingEnginePlant()
        plant.reset(np.random.default_rng(0))
        for bad in (-1.0, float("nan"), float("inf")):
            with pytest.raises(ValueError, match="p_load"):
                plant.step({"p_load": bad}, dt=0.1)

    def test_rejects_a_non_positive_dt(self) -> None:
        plant = ReciprocatingEnginePlant()
        plant.reset(np.random.default_rng(0))
        with pytest.raises(ValueError, match="dt"):
            plant.step({"p_load": 0.0}, dt=0.0)

    def test_same_inputs_give_byte_identical_runs(self) -> None:
        runs = []
        for _ in range(2):
            runner = FixedStepRunner(
                ReciprocatingEnginePlant(),
                RunConfig(step_s=DT_S, duration_s=10.0, seed=0),
                inputs=_step_at(0.0, SINGLE_STEP_FRACTION * P_RATED_W),
            )
            runs.append(runner.run().to_json())
        assert runs[0] == runs[1]

    def test_energy_counter_accumulates_delivered_energy(self) -> None:
        runner = FixedStepRunner(
            ReciprocatingEnginePlant(),
            RunConfig(step_s=DT_S, duration_s=10.0, seed=0),
            inputs=_constant(0.25 * P_RATED_W),
        )
        result = runner.run()
        energy = [s["energy_generated_j"] for s in result.states]
        assert energy[0] == 0.0
        assert energy[-1] > 0.9 * 0.25 * P_RATED_W * 10.0
