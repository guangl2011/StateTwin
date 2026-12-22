"""Motor estimator pack — a two-node thermal model fitted to the seven-node
plant (I08-2).

Spec 5.1 (motor column): the estimator's equations are the classic
two-node motor thermal network, written independently of the I08-1
simulator (AGENTS.md rule 4 — only the thesis's printed numbers are
shared as data, never model code):

    Losses      P = P_tot(f, T) - P_friction_windage(f, T)
                (the fan carries the friction and windage away)
    Winding     Cw * dTw/dt = P - (Tw - Tf) / Rwf
    Frame       Cf * dTf/dt = (Tw - Tf) / Rwf - (Tf - Tamb) / Rfa

State x = [Tw, Tf] (K, absolute); inputs u = [shaft_torque,
supply_frequency, ambient_temperature] (N*m, Hz, K); parameters p in
order (see parameters.py PARAMETER_ORDER):

    [c_winding, c_frame, r_winding_frame, r_frame_ambient]

The four constants are fitted against the merged seven-node plant under
the owner-approved D-07 curve-fit protocol (90 min heating from cold at
the worked example's point, 48.8 Hz / 26.7 N*m, then 90 min cooling with
the load off and the fan running, 1 s steps, 295.65 K ambient), scored on
the plant's observable winding temperature — the conductor-length-weighted
coil-sides/end-windings average the resistance method reads. The protocol
and the measured fit quality live in the parameters' provenance strings;
the protocol is pinned in tests/physics/test_motor_estimator.py.

The loss term P comes from the thesis's measured Table 1 loss
decomposition (p. 34), retyped below and interpolated piecewise-linearly
in frequency within a torque level and across the three measured torque
levels — the same printed rows the simulator cites, independently
implemented. The friction and windage leave with the fan (no node
receives them), consistent with the plant's documented frame balance.

Each step integrates the linear two-node system exactly (losses frozen
over the step): the 2x2 matrix exponential is evaluated in closed form
via the eigenvalues, so the step carries no explicit-Euler discretisation
of its own. The energy ledger (REQ-PCK-05) is exposed by
`energy_ledger`, which computes the step's exact flux integrals.

Measurements (three sensor channels on the machine): the winding
temperature by the resistance method, the frame thermocouple, and the
bearing thermocouple. The pack consumes the first two — its two nodes are
exactly those states; the bearing channel has no node in a two-node model
and is not consumed (the model card states this). Published states:
`winding_temperature` (the hidden state the D-07 gates score) and
`frame_temperature`.

Evidence level E1: validated only in simulation against the merged plant
(AGENTS.md rule 11). The plant's own transients have NO published check —
the thesis validated its 107-node model, not this seven-node one — so the
pack's dynamics inherit that gap; the model card states it and the
standard no-real-world-accuracy clause.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np

from statetwin.contracts import (
    Asset,
    Interval,
    Limit,
    MeasurementFrame,
    OperatingDomain,
    PackInfo,
    StateDistribution,
)
from statetwin.twinpacks import Parameter
from statetwin.twinpacks.motor.parameters import (
    PARAMETER_ORDER,
    load_sourced_parameters,
)
from statetwin.twinpacks.motor.targets import MotorTargets, load_pack_targets

# Evidence level E1: validated only in simulation (AGENTS.md rule 11).
_INFO = PackInfo(name="motor-estimator", version="0.1.0", device_type="motor", evidence_level="E1")

# x = [Tw, Tf] (K, absolute); u = [shaft_torque, supply_frequency,
# ambient_temperature].
_OBSERVABLE: tuple[str, ...] = ("winding_temperature", "frame_temperature")

INPUT_ORDER: tuple[str, ...] = ("shaft_torque", "supply_frequency", "ambient_temperature")

# --- the measured operating envelope (the thesis's Table 1 rows, p. 34) ---
_TORQUE_MIN_NM = 0.0
_TORQUE_MAX_NM = 26.7
_FREQUENCY_MIN_HZ = 10.6
_FREQUENCY_MAX_HZ = 89.2
# Above 69.9 Hz only the 17.7 N*m level was measured; the loaded
# high-speed corner has no published data and is rejected.
_LIGHT_LOAD_NM = 17.7
_LIGHT_LOAD_MAX_HZ = 69.9

# The measured loss decomposition (Table 1, p. 34), retyped: per torque
# level, the measured frequencies and the (total, friction-and-windage)
# loss pair the network needs. Stator copper, iron, rotor and stray
# losses are not split further — the two-node model is driven by the
# network total minus the fan's windage.
_TORQUE_LEVELS_NM = (0.0, 17.7, 26.7)
_LEVEL_FREQUENCIES_HZ = (
    (11.1, 30.3, 50.4, 69.5, 88.4),
    (10.6, 29.6, 49.8, 69.2, 89.2),
    (29.5, 48.8, 69.9),
)
_LEVEL_LOSSES_W = (
    ((113.0, 4.0), (169.0, 14.0), (138.0, 31.0), (338.0, 48.0), (367.0, 92.0)),
    ((318.0, 4.0), (351.0, 14.0), (445.0, 31.0), (528.0, 48.0), (641.0, 92.0)),
    ((722.0, 14.0), (768.0, 31.0), (861.0, 48.0)),
)

# Declared initial spread (one standard deviation, K): the resistance
# method's band on the winding channel is an assumption; a missing frame
# channel defaults to the winding reading with a wider, stated spread.
_WINDING_INITIAL_STD_K = 2.0
_FRAME_INITIAL_STD_K = 10.0

# The supervision limit's fallback: ABB builds its low-voltage motors
# with class F insulation systems (155 degC, IEC 60034-1 thermal class
# 155). The Kylander thesis does not print this machine's insulation
# class — stated as an assumption in the model card; the asset's
# nameplate overrides.
_MAX_WINDING_TEMPERATURE_K = 428.15


def _validate_operating_point(shaft_torque_nm: float, frequency_hz: float) -> None:
    """The measured envelope of Table 1: errors, not extrapolations."""
    if not (math.isfinite(shaft_torque_nm) and _TORQUE_MIN_NM <= shaft_torque_nm <= _TORQUE_MAX_NM):
        raise ValueError(
            f"shaft torque must be within the measured envelope "
            f"({_TORQUE_MIN_NM}..{_TORQUE_MAX_NM} N*m), got {shaft_torque_nm}"
        )
    if not (math.isfinite(frequency_hz) and _FREQUENCY_MIN_HZ <= frequency_hz <= _FREQUENCY_MAX_HZ):
        raise ValueError(
            f"supply frequency must be within the measured band "
            f"({_FREQUENCY_MIN_HZ}..{_FREQUENCY_MAX_HZ} Hz), got {frequency_hz}"
        )
    if frequency_hz > _LIGHT_LOAD_MAX_HZ and shaft_torque_nm > _LIGHT_LOAD_NM:
        raise ValueError(
            f"operating point ({frequency_hz} Hz, {shaft_torque_nm} N*m) lies "
            "outside the measured envelope: above 69.9 Hz only 17.7 N*m "
            "was measured"
        )


def network_loss_w(shaft_torque_nm: float, frequency_hz: float) -> float:
    """The loss the two-node network receives (W) at an operating point.

    The thesis's measured total losses minus the friction and windage the
    external fan carries away, interpolated piecewise-linearly from the
    printed Table 1 rows. At a measured row the printed values come back
    exactly. Outside the measured envelope: an error, not an
    extrapolation.
    """
    _validate_operating_point(shaft_torque_nm, frequency_hz)

    level_pairs = [
        (
            float(np.interp(frequency_hz, knots, [row[0] for row in rows])),
            float(np.interp(frequency_hz, knots, [row[1] for row in rows])),
        )
        for knots, rows in zip(_LEVEL_FREQUENCIES_HZ, _LEVEL_LOSSES_W, strict=True)
    ]
    upper = min(
        int(np.searchsorted(_TORQUE_LEVELS_NM, shaft_torque_nm, side="right")),
        len(_TORQUE_LEVELS_NM) - 1,
    )
    lower = max(upper - 1, 0)
    if _TORQUE_LEVELS_NM[upper] == _TORQUE_LEVELS_NM[lower]:
        total, windage = level_pairs[upper]
    else:
        share = (shaft_torque_nm - _TORQUE_LEVELS_NM[lower]) / (
            _TORQUE_LEVELS_NM[upper] - _TORQUE_LEVELS_NM[lower]
        )
        total = level_pairs[lower][0] + (level_pairs[upper][0] - level_pairs[lower][0]) * share
        windage = level_pairs[lower][1] + (level_pairs[upper][1] - level_pairs[lower][1]) * share
    return total - windage


def system_matrix(p: np.ndarray) -> np.ndarray:
    """The two-node dynamics matrix dtheta/dt = A theta + b, 1/(K*s)."""
    c_w, c_f, r_wf, r_fa = (float(v) for v in p)
    if not (c_w > 0.0 and c_f > 0.0 and r_wf > 0.0 and r_fa > 0.0):
        raise ValueError("capacitances and resistances must be positive")
    return np.array(
        [
            [-1.0 / (c_w * r_wf), 1.0 / (c_w * r_wf)],
            [1.0 / (c_f * r_wf), -(1.0 / (c_f * r_wf) + 1.0 / (c_f * r_fa))],
        ]
    )


def _input_vector(u: np.ndarray, p: np.ndarray) -> tuple[float, np.ndarray]:
    """Ambient temperature and the b term of dtheta/dt = A theta + b."""
    c_w, c_f, _, r_fa = (float(v) for v in p)
    ambient_k = float(u[2])
    power = network_loss_w(float(u[0]), float(u[1]))
    return ambient_k, np.array([power / c_w, ambient_k / (c_f * r_fa)])


def _expm2(a: np.ndarray, dt: float) -> np.ndarray:
    """The exact 2x2 matrix exponential (Putzer's closed form).

    A thermal network's A is similar to a symmetric negative-definite
    matrix, so its eigenvalues are real and non-positive; the repeated-
    eigenvalue case takes the limit of the quotient.
    """
    trace = a[0, 0] + a[1, 1]
    det = a[0, 0] * a[1, 1] - a[0, 1] * a[1, 0]
    root = math.sqrt(max(trace * trace - 4.0 * det, 0.0))
    lam1 = 0.5 * (trace + root)
    lam2 = 0.5 * (trace - root)
    e1 = math.exp(lam1 * dt)
    e2 = math.exp(lam2 * dt)
    if abs(lam2 - lam1) > 1e-12 * max(1.0, abs(lam1), abs(lam2)):
        w = (e2 - e1) / (lam2 - lam1)
    else:
        w = dt * e1
    return e1 * np.eye(2) + w * (a - lam1 * np.eye(2))


def exact_step(theta: np.ndarray, u: np.ndarray, p: np.ndarray, dt: float) -> np.ndarray:
    """One exact step of the two-node system with the loss frozen over it."""
    a = system_matrix(p)
    _, b = _input_vector(u, p)
    e = _expm2(a, dt)
    a_inv = np.linalg.inv(a)
    theta = np.asarray(theta, dtype=float)
    return e @ theta + a_inv @ ((e - np.eye(2)) @ b)


class MotorEstimatorPack:
    """Motor estimator: two-node thermal model fitted to the seven-node plant."""

    info: PackInfo = _INFO

    def __init__(self) -> None:
        # REQ-PCK-02: the sourced table is validated here, at pack load
        # time, so an entry without a source can never reach the engine.
        self._parameters = load_sourced_parameters()
        # The D-07 targets, read from acceptance/metrics.yaml at build
        # time — never hard-coded (see targets.py).
        self._targets = load_pack_targets()

    def targets(self) -> MotorTargets:
        """The D-07 acceptance targets the pack was built against."""
        return self._targets

    def parameters(self) -> Mapping[str, Parameter]:
        """The sourced parameter map, loaded and validated at construction."""
        return dict(self._parameters)

    def parameter_vector(self) -> np.ndarray:
        """The default p vector in the documented order (module docstring)."""
        return np.array([float(self._parameters[name].value) for name in PARAMETER_ORDER])

    def observable_states(self) -> Sequence[str]:
        return _OBSERVABLE

    # -- the protocol -----------------------------------------------------

    def initial_state(self, first: MeasurementFrame) -> StateDistribution:
        """Start from the first frame's sensor readings.

        The winding temperature arrives by the resistance method and the
        frame by thermocouple; either channel missing starts that node at
        the other's reading with the wider declared spread — the spread
        is stated, not measured (AGENTS.md rule 6).
        """
        readings = {m.variable: float(m.value) for m in first.measurements}
        winding = readings.get("winding_temperature")
        if winding is None:
            raise ValueError("motor-estimator pack needs a winding_temperature measurement")
        frame = readings.get("frame_temperature", winding)
        return StateDistribution(
            names=list(_OBSERVABLE),
            mean=[winding, frame],
            std=[_WINDING_INITIAL_STD_K, _FRAME_INITIAL_STD_K],
        )

    def step(self, x, u, p, dt: float):
        """One exact per-step integration with the loss frozen over it."""
        if not dt > 0.0:
            raise ValueError(f"dt must be positive, got {dt}")
        u = np.asarray(u, dtype=float)
        if not np.isfinite(u).all():
            raise ValueError(f"inputs must be finite, got {u}")
        theta = np.asarray(x, dtype=float)
        if theta.shape != (2,) or not np.isfinite(theta).all():
            raise ValueError(f"state must be two finite node temperatures, got {theta}")
        return exact_step(theta, u, np.asarray(p, dtype=float), dt)

    def measure(self, x, u, p):
        """Sensor values in observable_states order.

        Both nodes are directly sensed (resistance method, thermocouple);
        the deterministic state map is the identity — the pack never
        guesses a reading (AGENTS.md rule 6).
        """
        del u, p
        return np.asarray(x, dtype=float).copy()

    def outputs(self, x, u, p) -> Mapping[str, float]:
        del u, p
        theta = np.asarray(x, dtype=float)
        return {
            "winding_temperature": float(theta[0]),
            "frame_temperature": float(theta[1]),
        }

    # -- ledger -----------------------------------------------------------

    def energy_ledger(
        self, theta: np.ndarray, theta_next: np.ndarray, u: np.ndarray, p: np.ndarray, dt: float
    ) -> tuple[float, float]:
        """The step's stored energy and ambient out-flux (J), exactly.

        The linear system's exact solution gives the exact time integral
        of the state over the step, so the ambient out-flux integral is
        not a quadrature — the ledger gates the pack's arithmetic
        (REQ-PCK-05), not a discretisation.
        """
        a = system_matrix(p)
        ambient_k, b = _input_vector(np.asarray(u, dtype=float), np.asarray(p, dtype=float))
        e = _expm2(a, dt)
        a_inv = np.linalg.inv(a)
        theta0 = np.asarray(theta, dtype=float)
        integral_theta = a_inv @ ((e - np.eye(2)) @ theta0) + a_inv @ (
            (a_inv @ (e - np.eye(2)) - dt * np.eye(2)) @ b
        )
        c_w, c_f = float(p[0]), float(p[1])
        r_fa = float(p[3])
        stored = c_w * (float(theta_next[0]) - float(theta0[0])) + c_f * (
            float(theta_next[1]) - float(theta0[1])
        )
        out = (float(integral_theta[1]) - dt * ambient_k) / r_fa
        return stored, out

    # -- limits, domain ---------------------------------------------------

    def limits(self, asset: Asset) -> Sequence[Limit]:
        # Read-only towards equipment: a supervision limit, not a setpoint.
        nameplate = asset.nameplate or {}
        return [
            Limit(
                name="max_winding_temperature",
                value=float(nameplate.get("max_winding_temperature_K", _MAX_WINDING_TEMPERATURE_K)),
                unit="K",
                source=(
                    "Assumption (the Kylander thesis does not print this "
                    "machine's insulation class): ABB low-voltage motor "
                    "practice — class F insulation system, 155 degC per "
                    "IEC 60034-1 thermal class 155, the ABB Motor Guide's "
                    "stated general practice; converted to K. Nameplate "
                    "overrides"
                ),
                direction="upper",
            ),
        ]

    def domain(self) -> OperatingDomain:
        return OperatingDomain(
            input_ranges={
                # The tested range declared conservatively: the rectangle
                # where the full torque band was measured. Above 69.9 Hz
                # only the 17.7 N*m level was measured (the loaded
                # high-speed corner has no published data), so the
                # light-load high-speed band is excluded here — running
                # there is extrapolation, flagged by the engine's validity
                # gate, even though step() still validates against the
                # full measured envelope.
                "shaft_torque": Interval(lower=_TORQUE_MIN_NM, upper=_TORQUE_MAX_NM),
                "supply_frequency": Interval(lower=_FREQUENCY_MIN_HZ, upper=_LIGHT_LOAD_MAX_HZ),
                "ambient_temperature": Interval(lower=273.15, upper=313.15),
            }
        )

    def example_asset(self) -> Asset:
        """A minimal Asset wired to this pack, for tests and tooling."""
        return Asset(
            asset_id="motor-01",
            device_type="motor",
            nameplate={},
            twinpack=f"{self.info.name}@{self.info.version}",
            bindings={
                "winding_temperature": "bench",
                "frame_temperature": "bench",
                "shaft_torque": "bench",
                "supply_frequency": "bench",
            },
        )
