"""The reciprocating-engine genset plant: a mean-value engine model (I05-2).

Model shape (SANDBOX.md section 4: "Reciprocating engine — mean-value
engine model"; the estimator is a reduced-order model written separately,
AGENTS.md rule 4 — no model code is shared, only nameplate data):

- an isochronous speed governor (PI) over a fuel map, with an actuator
  lag and the engine's torque-production delay;
- a first-order turbocharger boost lag with a fuel/air (smoke) limit,
  the standard mean-value treatment of turbocharged transients;
- the rotor swing equation, 2H dw/dt = T_m - T_e;
- a first-order automatic voltage regulator over an armature-reaction
  drop, feeding a constant-impedance (resistive) load.

Cited public data
-----------------

Steady-state and transient limits (the REQ-SBX-10 reference): ISO
8528-5 Table 1, performance class G2, as reproduced in Cummins' white
paper "Transient Performance of Generating Sets" (P. Ponte, Bulletin
5544421, mart.cummins.com/imagelibrary/data/assetfiles/0058629.pdf,
values from ISO 8528-5:2018): steady-state frequency band 1.5 %,
steady-state voltage deviation 2.5 %, load-increase frequency dip
10 %, load-increase voltage dip 20 %, frequency recovery 5 s into a
2 % band, voltage recovery 6 s, load-decrease rises 12 % (frequency)
and 25 % (voltage). The acceptance targets in `acceptance/metrics.yaml`
(D-01) are these same G2 numbers; the scoring targets live there, not
in code (REQ-EVL-03).

Nameplate (shared with the generator pack, AGENTS.md rule 4) and the
steady-state fuel map: the Caterpillar C32 generator set datasheet,
performance no. EM0777-01 (2021-06-07): 1000 ekW at 1500 rpm (a
4-pole machine, 50 Hz synchronous speed); fuel consumption 249.0 /
183.0 / 126.7 / 74.0 L/h at 100 / 75 / 50 / 25 % load with fuel LHV
42 780 kJ/kg and density 850 g/L; exhaust stack gas temperature
464.6 degC at 100 % load. The fuel map interpolates those four points
linearly (a Willans-line interpolation of the datasheet's own figures,
labelled as a fit, never as measured engine data).

Single-step load capability: 33 % of rated for base loads up to 67 % —
the typical diesel-engine load-acceptance diagram cited by
Bernecker-Castro et al., "Methodology for identification of controller
parameters of a diesel generator in islanded grid operation" (TU Munich,
mediatum.ub.tum.de/doc/1740827/1740827.pdf). The same paper identifies
a diesel genset's governor/exciter structure (Woodward DEGOV over IEEE
EXAC1) and quotes the engine time delay (0.01 s) and the exciter time
constant (Te = 0.8 s) used below.

Stated assumptions (not measurements — no public source quotes them
for the EM0777-01 machine)
----------------------------------------------------

- the rotor inertia constant H = 0.6 s, the value identified for a
  275 kVA / 400 V / PF 0.8 diesel genset by Bernecker-Castro et al.,
  carried here as a same-class assumption;
- governor gains and the actuator lag (tuned so the plant sits inside
  the G2 limits with margin; controller settings, not physics);
- the turbocharger lag and the armature-reaction drop (0.6 s and
  0.30 pu, a typical machine transient-reactance class);
- the exciter ceiling (1.5 pu emf);
- friction and windage (3 % of rated torque at rated speed) and the
  naturally aspirated torque floor (50 % of rated), the two module
  constants that stand in for the turbocharged machine's loss and
  smoke-limit behaviour below its boost range;
- the exhaust-temperature shape between the datasheet's single quoted
  point (linear in load, pinned at the 464.6 degC stack temperature at
  100 % load) and its thermal lag;
- the rated terminal voltage (400 V, a common class voltage; the
  datasheet extract does not quote one).

Units are SI throughout (W, V, Hz, K, s); per-unit quantities are
ratios of the nameplate values above.
"""

from __future__ import annotations

import math
from collections import deque
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register

# Nameplate: Caterpillar C32 datasheet, performance no. EM0777-01 —
# 1000 ekW (rated real power) at 1500 rpm, a 4-pole machine.
_RATED_REAL_POWER_W = 1.0e6
_RATED_FREQUENCY_HZ = 50.0

# Datasheet fuel points, converted with the datasheet's own LHV and
# density: fuel power (W) = L/h * 0.850 kg/L * 42780 kJ/kg / 3600 s.
_FUEL_L_PER_H = (74.0, 126.7, 183.0, 249.0)  # at 25 / 50 / 75 / 100 % load
_FUEL_POWER_W = tuple(litres * 0.850 * 42.780e6 / 3600.0 for litres in _FUEL_L_PER_H)
# Willans-line grid: load fraction vs fuel fraction of the rated fuel
# power. Zero fuel makes zero load; the four datasheet points anchor
# the rest; beyond rated fuel the last segment extrapolates linearly
# (the transient fuel limit leaves a ~10 % torque reserve).
_LOAD_GRID = (0.0, 0.25, 0.50, 0.75, 1.00)
_FUEL_GRID_PU = (0.0, *(p / _FUEL_POWER_W[3] for p in _FUEL_POWER_W))

# Datasheet stack gas temperature at 100 % load: 464.6 degC.
_STACK_TEMP_100_K = 464.6 + 273.15

# Transient fuel limit (Woodward DEGOV Trmax; Bernecker-Castro Table 6)
# and the exciter's emf ceiling (an assumption, see module docstring).
_MAX_FUEL_PU = 1.1
_EXCITER_CEILING_PU = 1.5

# Assumption: friction and windage, as a fraction of rated torque at
# rated speed (a large-engine class value, ~3 %). It brakes the rotor
# after a load rejection (the governor cuts to idle fuel, the losses
# slow it back) and it is what idle fuel covers at no load. The
# datasheet's fuel points are genset OUTPUT figures, so the steady
# fuel at a load is the map inverse of load + friction — see
# `steady_fuel_pu`.
_FRICTION_TORQUE_PU = 0.03

# Assumption: the torque a non-boosted (naturally aspirated) engine
# makes, as a fraction of rated. The smoke limit caps fueling at what
# boost supports ON TOP of this floor, so small load steps do not wait
# for the turbocharger — the mean-value analogue of the observed fact
# that a set accepts a ~1/3 load step without spooling the turbo first.
_NA_TORQUE_LIMIT_PU = 0.5


def _torque_from_fuel_pu(fuel_pu: float) -> float:
    """Load fraction the fuel map produces at a fuel fraction (pure)."""
    if fuel_pu <= _FUEL_GRID_PU[-1]:
        return float(np.interp(fuel_pu, _FUEL_GRID_PU, _LOAD_GRID))
    slope_last = (_LOAD_GRID[-1] - _LOAD_GRID[-2]) / (_FUEL_GRID_PU[-1] - _FUEL_GRID_PU[-2])
    return _LOAD_GRID[-1] + (fuel_pu - _FUEL_GRID_PU[-1]) * slope_last


def steady_fuel_pu(load_pu: float) -> float:
    """Steady fuel fraction that holds a load fraction at rated speed.

    The datasheet's consumption points are genset output figures, so
    the gross torque the map must produce is the load plus the
    friction loss carried as the plant's assumption (module docstring).
    """
    return _torque_inverse_pu(load_pu + _FRICTION_TORQUE_PU)


def _torque_inverse_pu(load_pu: float) -> float:
    """The inverse fuel map: fuel fraction for a gross load fraction (pure)."""
    if load_pu <= _LOAD_GRID[-1]:
        return float(np.interp(load_pu, _LOAD_GRID, _FUEL_GRID_PU))
    slope_last = (_FUEL_GRID_PU[-1] - _FUEL_GRID_PU[-2]) / (_LOAD_GRID[-1] - _LOAD_GRID[-2])
    return _FUEL_GRID_PU[-1] + (load_pu - _LOAD_GRID[-1]) * slope_last


@register
class ReciprocatingEnginePlant:
    """A simulated diesel genset: governor, turbo lag, swing, AVR.

    Inputs (per step): ``p_load`` in W — the electrical load applied to
    the generator terminals (default 0.0 = no load). The constant-
    impedance load model draws ``p_load * V^2``, so a voltage dip
    reduces the drawn power the way a resistive load bank does.

    Truth (``state``): ``speed_pu``, ``fuel_pu`` (the fuel actually
    burned, after the actuator and the engine delay), ``boost_pu``,
    ``excitation_pu``, ``exhaust_temperature_k`` and the cumulative
    ``energy_generated_j``.

    Observables (``outputs``): ``frequency_hz``, ``terminal_voltage_v``,
    ``p_generator`` (W delivered — the electrical bus's ``p_generator``
    port) and ``exhaust_temperature_k``.

    Constructor arguments other than the nameplate are the plant's
    stated assumptions (see module docstring) and are the parameters a
    scenario's ``plant_variation`` may draw (I02-7).
    """

    name: ClassVar[str] = "reciprocating_engine"

    def __init__(
        self,
        *,
        rated_voltage_v: float = 400.0,
        # Assumption: the identified 275 kVA genset's inertia constant
        # (Bernecker-Castro et al.), carried over as a same-class value.
        inertia_constant_s: float = 0.6,
        # Assumption: isochronous PI governor tuning, inside the G2
        # envelope with margin.
        governor_gain_p: float = 4.0,
        governor_gain_i: float = 4.0,
        # Assumption: governor actuator lag.
        actuator_time_constant_s: float = 0.02,
        # Cited: engine time delay 0.01 s (Bernecker-Castro et al.).
        engine_delay_s: float = 0.01,
        # Assumption: turbocharger boost lag.
        turbo_time_constant_s: float = 0.6,
        # Cited: exciter time constant Te = 0.8 s (IEEE EXAC1,
        # Bernecker-Castro et al. Table 4).
        exciter_time_constant_s: float = 0.8,
        # Assumption: armature-reaction drop, transient-reactance class.
        armature_reactance_pu: float = 0.30,
        # Assumption: exhaust thermal lag; the 100 % load target is the
        # datasheet stack temperature, the shape between loads is not
        # quoted publicly.
        exhaust_time_constant_s: float = 15.0,
        ambient_temperature_k: float = 298.15,
    ) -> None:
        if not (rated_voltage_v > 0.0) or not math.isfinite(rated_voltage_v):
            raise ValueError(f"rated_voltage_v must be positive, got {rated_voltage_v}")
        if not (inertia_constant_s > 0.0) or not math.isfinite(inertia_constant_s):
            raise ValueError(f"inertia_constant_s must be positive, got {inertia_constant_s}")
        if not (actuator_time_constant_s > 0.0) or not math.isfinite(actuator_time_constant_s):
            raise ValueError(
                f"actuator_time_constant_s must be positive, got {actuator_time_constant_s}"
            )
        if not (engine_delay_s > 0.0) or not math.isfinite(engine_delay_s):
            raise ValueError(f"engine_delay_s must be positive, got {engine_delay_s}")
        if not (turbo_time_constant_s > 0.0) or not math.isfinite(turbo_time_constant_s):
            raise ValueError(f"turbo_time_constant_s must be positive, got {turbo_time_constant_s}")
        if not (exciter_time_constant_s > 0.0) or not math.isfinite(exciter_time_constant_s):
            raise ValueError(
                f"exciter_time_constant_s must be positive, got {exciter_time_constant_s}"
            )
        if not (armature_reactance_pu > 0.0) or not math.isfinite(armature_reactance_pu):
            raise ValueError(f"armature_reactance_pu must be positive, got {armature_reactance_pu}")
        if not (exhaust_time_constant_s > 0.0) or not math.isfinite(exhaust_time_constant_s):
            raise ValueError(
                f"exhaust_time_constant_s must be positive, got {exhaust_time_constant_s}"
            )
        if not math.isfinite(ambient_temperature_k) or ambient_temperature_k <= 0.0:
            raise ValueError(
                f"ambient_temperature_k must be a positive finite number (kelvin), "
                f"got {ambient_temperature_k}"
            )

        self._rated_voltage_v = float(rated_voltage_v)
        self._inertia_h_s = float(inertia_constant_s)
        self._governor_gain_p = float(governor_gain_p)
        self._governor_gain_i = float(governor_gain_i)
        self._actuator_tau_s = float(actuator_time_constant_s)
        self._engine_delay_s = float(engine_delay_s)
        self._turbo_tau_s = float(turbo_time_constant_s)
        self._exciter_tau_s = float(exciter_time_constant_s)
        self._armature_x_pu = float(armature_reactance_pu)
        self._exhaust_tau_s = float(exhaust_time_constant_s)
        self._ambient_k = float(ambient_temperature_k)

        # Internal fixed substep: fast enough to resolve the engine
        # delay and keep the swing integration stable at any scenario
        # step size; the plant integrates exactly dt by looping.
        self._max_substep_s = 0.01

        # No state until reset(): stepping an unreset plant is an error,
        # never a silent default (AGENTS.md rule 6).
        self._reset_done = False

    # -- nameplate (shared with the pack, AGENTS.md rule 4) ---------------

    @property
    def rated_real_power_w(self) -> float:
        """Rated real power: 1000 ekW (datasheet EM0777-01)."""
        return _RATED_REAL_POWER_W

    @property
    def rated_frequency_hz(self) -> float:
        """Rated frequency: 1500 rpm, 4-pole -> 50 Hz."""
        return _RATED_FREQUENCY_HZ

    @property
    def rated_voltage_v(self) -> float:
        """Rated terminal voltage (the plant's stated default, V)."""
        return self._rated_voltage_v

    # -- Plant interface ---------------------------------------------------

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        """Reset to the no-load, synchronized-at-rated state.

        Draws nothing: variation rebuilds the plant on drawn values
        before `reset` (see the battery plant), so the run's single
        generator is never touched here (REQ-SBX-01).
        """
        del rng
        self._speed_pu = 1.0
        self._integral_pu = 0.0
        self._actuator_pu = 0.0
        self._boost_pu = 0.0
        self._excitation_pu = 1.0
        self._exhaust_k = self._ambient_k
        self._energy_j = 0.0
        self._p_load_pu = 0.0
        self._p_e_prev_pu = 0.0
        self._fuel_pu = 0.0
        # The engine-delay queue holds actuator positions not yet burned.
        self._delay_queue: deque[float] = deque([0.0])
        self._reset_done = True
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        self._require_reset()
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        raw = inputs.get("p_load", 0.0)
        try:
            p_load_w = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise ValueError(f"p_load must be a number, got {raw!r}") from None
        if not math.isfinite(p_load_w) or p_load_w < 0.0:
            raise ValueError(f"p_load must be a non-negative finite number (W), got {raw!r}")

        n_substeps = math.ceil(dt / self._max_substep_s)
        h = dt / n_substeps
        # The engine's torque-production delay (cited: 0.01 s), rounded
        # to whole substeps.
        n_delay = max(1, round(self._engine_delay_s / h))

        p_load_pu = p_load_w / _RATED_REAL_POWER_W
        for _ in range(n_substeps):
            self._substep(p_load_pu, h, n_delay)

    def state(self) -> dict[str, float]:
        self._require_reset()
        return {
            "speed_pu": self._speed_pu,
            "fuel_pu": self._fuel_pu,
            "boost_pu": self._boost_pu,
            "excitation_pu": self._excitation_pu,
            "exhaust_temperature_k": self._exhaust_k,
            "energy_generated_j": self._energy_j,
        }

    def outputs(self) -> dict[str, float]:
        self._require_reset()
        terminal_v_pu = self._terminal_voltage_pu()
        return {
            "frequency_hz": _RATED_FREQUENCY_HZ * self._speed_pu,
            "terminal_voltage_v": self._rated_voltage_v * terminal_v_pu,
            "p_generator": _RATED_REAL_POWER_W * self._p_electrical_pu(terminal_v_pu),
            "exhaust_temperature_k": self._exhaust_k,
        }

    # -- model internals -----------------------------------------------------

    def _require_reset(self) -> None:
        if not self._reset_done:
            raise RuntimeError("plant stepped, read or observed before reset()")

    def _terminal_voltage_pu(self) -> float:
        """Terminal voltage: speed-scaled excitation emf less the
        armature-reaction drop.

        The machine's internal emf is flux (excitation) times speed;
        leaving out the speed factor makes the electrical torque rise
        like 1/w as the rotor slows — an unphysical runaway the real
        set cannot exhibit, since its load power falls with speed.
        """
        return self._excitation_pu * self._speed_pu - self._armature_x_pu * self._p_e_prev_pu

    def _p_electrical_pu(self, terminal_v_pu: float) -> float:
        """Real power the constant-impedance load draws at this voltage."""
        return self._p_load_pu * terminal_v_pu * terminal_v_pu

    def _substep(self, p_load_pu: float, h: float, n_delay: int) -> None:
        self._p_load_pu = p_load_pu
        terminal_v_pu = self._terminal_voltage_pu()
        p_e_pu = self._p_electrical_pu(terminal_v_pu)

        # Governor: isochronous PI on the speed error, clamped to the
        # fuel limits (max is the DEGOV transient limit). The integral
        # stops winding up while the command is saturated (anti-windup).
        speed_error = 1.0 - self._speed_pu
        command_pu = self._governor_gain_p * speed_error + self._governor_gain_i * self._integral_pu
        saturated_low, saturated_high = command_pu <= 0.0, command_pu >= _MAX_FUEL_PU
        if not ((saturated_low and speed_error < 0.0) or (saturated_high and speed_error > 0.0)):
            self._integral_pu += speed_error * h
            command_pu = (
                self._governor_gain_p * speed_error + self._governor_gain_i * self._integral_pu
            )
        fuel_command = min(max(command_pu, 0.0), _MAX_FUEL_PU)
        # Actuator lag, exact exponential update (stable at any h).
        self._actuator_pu += (fuel_command - self._actuator_pu) * (
            1.0 - math.exp(-h / self._actuator_tau_s)
        )

        # Engine delay: the fuel burned now is what the actuator set
        # one engine delay ago. The queue adapts if a scenario changes
        # the step size mid-run; padding enters as zero fuel.
        while len(self._delay_queue) < n_delay:
            self._delay_queue.appendleft(0.0)
        while len(self._delay_queue) > n_delay:
            self._delay_queue.popleft()
        fuel_burned = self._delay_queue.popleft()
        self._delay_queue.append(self._actuator_pu)
        self._fuel_pu = fuel_burned

        # Turbocharger: boost chases the burned fuel with a lag; the
        # smoke limit burns only what the boost supports beyond the
        # naturally aspirated floor.
        self._boost_pu += (fuel_burned - self._boost_pu) * (1.0 - math.exp(-h / self._turbo_tau_s))
        torque_pu = _torque_from_fuel_pu(min(fuel_burned, self._boost_pu + _NA_TORQUE_LIMIT_PU))
        # Friction and windage, braking the rotor whenever it turns.
        torque_net_pu = torque_pu - _FRICTION_TORQUE_PU * self._speed_pu * self._speed_pu

        # Rotor swing: 2H dw/dt = T_m - T_e, T_e = P_e / w.
        torque_electrical_pu = p_e_pu / max(self._speed_pu, 0.1)
        self._speed_pu += (torque_net_pu - torque_electrical_pu) * h / (2.0 * self._inertia_h_s)

        # AVR: the exciter settles toward the emf (per unit flux) that
        # holds the terminal voltage at rated under the present load
        # and speed (first-order, Te cited); bounded by the exciter
        # ceiling.
        excitation_target = min(
            (1.0 + self._armature_x_pu * p_e_pu) / max(self._speed_pu, 0.5),
            _EXCITER_CEILING_PU,
        )
        self._excitation_pu += (excitation_target - self._excitation_pu) * (
            1.0 - math.exp(-h / self._exciter_tau_s)
        )

        # Exhaust: first-order lag toward the datasheet stack
        # temperature at the NET load fraction (the datasheet quotes
        # genset output; shape between loads: assumption).
        net_load_pu = max(
            _torque_from_fuel_pu(fuel_burned)
            - _FRICTION_TORQUE_PU * self._speed_pu * self._speed_pu,
            0.0,
        )
        exhaust_target = self._ambient_k + (_STACK_TEMP_100_K - self._ambient_k) * net_load_pu
        self._exhaust_k += (exhaust_target - self._exhaust_k) * (
            1.0 - math.exp(-h / self._exhaust_tau_s)
        )

        self._energy_j += p_e_pu * _RATED_REAL_POWER_W * h
        self._p_e_prev_pu = p_e_pu
