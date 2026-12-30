"""The pack-agnostic Unscented Kalman filter (I04-1, REQ-ENG-01).

Spec section 5.3: one engine runs every pack and contains no device-specific
code. This module is the engine core for I04-1 — it consumes only callables,
and `pack_callables` adapts any TwinPack to them, so the filter never sees a
pack-specific name (REQ-PCK-01).

Method (Julier & Uhlmann's unscented transform; Wan & van der Merwe's
scaled form is available through the `alpha` parameter): each stage
propagates 2n+1 sigma points through the model and rebuilds mean and
covariance by quadrature. No Jacobians are formed. On a linear system the
quadrature is exact, so the filter equals the classic Kalman filter — the
equivalence the tests pin (initiative I04-1, "done when").

Determinism (REQ-ENG-07 for this stage): the filter draws nothing. All
randomness lives in the measurement stream the sources deliver; predict and
update are pure functions of the state, the inputs and the covariances.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from statetwin.contracts import StateDistribution
from statetwin.twinpacks import TwinPack

PredictFn = Callable[[np.ndarray, np.ndarray, float], np.ndarray]
MeasureFn = Callable[[np.ndarray, np.ndarray], np.ndarray]


class FilterDiverged(ValueError):
    """The filter's state is no longer a usable covariance; it must not publish.

    A subclass of ValueError, so callers that treat any validation failure the
    same keep working, while the validity gate can convert exactly this signal
    into an abstain (REQ-ENG-03) and nothing else.
    """


def pack_callables(
    pack: TwinPack, p: Any, sensor_channels: Sequence[int] | None = None
) -> tuple[
    Callable[[np.ndarray, np.ndarray, float], np.ndarray],
    Callable[[np.ndarray, np.ndarray], np.ndarray],
]:
    """Adapt a TwinPack to the filter's predict/measure callables.

    `p` is the pack's parameter vector in its own documented order (the
    pack owns the convention; the engine never reads a name from it).
    `sensor_channels` selects which `measure()` channels are real sensors —
    a pack may echo deterministic state channels there; the choice is
    configuration, not pack-specific engine code. The default uses every
    channel.

    A pack may declare `probe_floor`: per state, `(floor, slack)` or None.
    The filter's sigma points spread around the mean, so near a physical
    floor some of them fall below it although the state itself does not. A
    point within `slack` of the floor is evaluated at the floor; anything
    lower goes to the pack unchanged, so its own guard still refuses it. A
    state without a declared floor is never altered.
    """
    floors = [
        (index, *bound)
        for index, bound in enumerate(getattr(pack, "probe_floor", ()))
        if bound is not None
    ]

    def predict(x: np.ndarray, u: np.ndarray, dt: float) -> np.ndarray:
        if floors:
            x = np.array(x, dtype=float)
            for index, floor, slack in floors:
                if floor - slack <= x[index] < floor:
                    x[index] = floor
        return np.asarray(pack.step(x, u, p, dt), dtype=float)

    def measure(x: np.ndarray, u: np.ndarray) -> np.ndarray:
        y = np.asarray(pack.measure(x, u, p), dtype=float)
        return y if sensor_channels is None else y[list(sensor_channels)]

    return predict, measure


def _as_state_vector(value: Sequence[float] | np.ndarray, n: int, what: str) -> np.ndarray:
    """Validate one state vector: right shape, finite."""
    vector = np.asarray(value, dtype=float)
    if vector.shape != (n,):
        raise ValueError(f"{what} must have shape ({n},), got {vector.shape}")
    if not np.all(np.isfinite(vector)):
        raise ValueError(f"{what} must be finite")
    return vector


def _as_covariance(
    value: Sequence[Sequence[float]] | np.ndarray, n: int | None, what: str
) -> np.ndarray:
    """Validate one covariance matrix: square, finite, symmetric, PSD.

    `n` pins the dimension when the covariance lives in state space; None
    leaves the dimension to the caller (measurement noise is sized by the
    measurement, which the filter only sees at update time).
    """
    matrix = np.asarray(value, dtype=float)
    if (
        matrix.ndim != 2
        or matrix.shape[0] != matrix.shape[1]
        or (n is not None and matrix.shape[0] != n)
    ):
        expected = f"({n}, {n})" if n is not None else "a square matrix"
        raise ValueError(f"{what} must have shape {expected}, got {matrix.shape}")
    if not np.all(np.isfinite(matrix)):
        raise ValueError(f"{what} must be finite")
    if not np.allclose(matrix, matrix.T, rtol=1e-8, atol=1e-10):
        raise ValueError(f"{what} must be symmetric")
    smallest = np.linalg.eigvalsh(matrix).min()
    if smallest < 0:
        raise ValueError(
            f"{what} must be positive semi-definite — a negative variance is not a "
            f"covariance (smallest eigenvalue {smallest:.3e})"
        )
    return matrix


def _cholesky(cov: np.ndarray, what: str) -> np.ndarray:
    """Cholesky root with the smallest jitter that restores definiteness.

    Update-stage subtractions can leave tiny negative eigenvalues; a jitter
    of their own order of magnitude fixes the factorisation without moving
    the covariance meaningfully. A covariance that stays indefinite even
    with jitter means the filter has diverged.
    """
    cov = 0.5 * (cov + cov.T)
    jitter = 1e-12
    for _ in range(12):
        try:
            return np.linalg.cholesky(cov)
        except np.linalg.LinAlgError:
            cov = cov + jitter * np.eye(len(cov))
            jitter *= 10.0
    raise FilterDiverged(
        f"{what} is not positive definite even with jitter — the filter has "
        "diverged; refusing to publish estimates from a broken state"
    )


def _quadrature(
    points: np.ndarray,
    w_mean: np.ndarray,
    w_cov: np.ndarray,
    transform: Callable[[np.ndarray], np.ndarray],
    what: str,
) -> tuple[np.ndarray, np.ndarray]:
    """Mean and centred deviations of the transformed sigma points.

    Returns (mean, centered); covariance and cross-covariance are built
    from `centered` by the caller, weighted by `w_cov`.
    """
    mapped = np.array([transform(point) for point in points], dtype=float)
    if not np.all(np.isfinite(mapped)):
        raise FilterDiverged(
            f"{what} produced a non-finite output — the filter has diverged; "
            "refusing to publish estimates"
        )
    mean = w_mean @ mapped
    return mean, mapped - mean


class UnscentedKalmanFilter:
    """A scaled unscented Kalman filter over callable predict/measure models.

    The state is a vector of named states (`names`, the pack's state order);
    `mean` and `covariance` are the current posterior. Inputs `u` flow
    through to the callables untouched — the filter is input-agnostic.

    The posterior is re-symmetrised after every stage, and sigma-point
    generation factorises the covariance, so a step that would produce a
    non-representable (indefinite) covariance raises instead of publishing
    numbers (AGENTS.md: an honest failure beats a confident wrong number).
    """

    def __init__(
        self,
        *,
        names: Sequence[str],
        initial_mean: Sequence[float] | np.ndarray,
        initial_cov: Sequence[Sequence[float]] | np.ndarray,
        process_noise: Sequence[Sequence[float]] | np.ndarray,
        measurement_noise: Sequence[Sequence[float]] | np.ndarray,
        predict: PredictFn,
        measure: MeasureFn,
        alpha: float = 1.0,
        beta: float = 2.0,
        kappa: float = 0.0,
    ) -> None:
        if not names or len(set(names)) != len(names):
            raise ValueError("state names must be non-empty and unique")
        if alpha <= 0 or beta < 0 or kappa < 0:
            raise ValueError(
                "UKF parameters must satisfy alpha > 0, beta >= 0, kappa >= 0 "
                f"(got alpha={alpha}, beta={beta}, kappa={kappa})"
            )
        self._names = tuple(names)
        n = len(self._names)
        self._mean = _as_state_vector(initial_mean, n, "initial_mean")
        self._covariance = _as_covariance(initial_cov, n, "initial_cov")
        self._process_noise = _as_covariance(process_noise, n, "process_noise")
        self._measurement_noise = _as_covariance(measurement_noise, None, "measurement_noise")
        self._predict = predict
        self._measure = measure
        self._alpha = float(alpha)
        self._beta = float(beta)
        self._kappa = float(kappa)

    # -- public state ------------------------------------------------------

    @property
    def names(self) -> tuple[str, ...]:
        """The state names, in the pack's state order."""
        return self._names

    @property
    def mean(self) -> np.ndarray:
        """The posterior state mean (a copy; the filter owns its state)."""
        return self._mean.copy()

    @property
    def covariance(self) -> np.ndarray:
        """The posterior state covariance (a copy)."""
        return self._covariance.copy()

    @property
    def process_noise(self) -> np.ndarray:
        """The process-noise covariance (a copy)."""
        return self._process_noise.copy()

    @property
    def measurement_noise(self) -> np.ndarray:
        """The measurement-noise covariance (a copy)."""
        return self._measurement_noise.copy()

    @property
    def alpha(self) -> float:
        """The sigma-point spread parameter."""
        return self._alpha

    @property
    def beta(self) -> float:
        """The prior-knowledge weight on the centre point."""
        return self._beta

    @property
    def kappa(self) -> float:
        """The secondary scaling parameter."""
        return self._kappa

    def distribution(self) -> StateDistribution:
        """The posterior as the contract's mean/std form (marginal stds)."""
        return StateDistribution(
            names=list(self._names),
            mean=self._mean.tolist(),
            std=np.sqrt(np.diag(self._covariance)).tolist(),
        )

    # -- stages --------------------------------------------------------------

    @staticmethod
    def sigma_points(
        mean: np.ndarray,
        cov: np.ndarray,
        alpha: float = 1.0,
        beta: float = 2.0,
        kappa: float = 0.0,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The 2n+1 sigma points and their mean/covariance weights.

        Points are `mean` plus scaled columns of the Cholesky root; the
        weights reconstruct the first two moments of `(mean, cov)` exactly,
        which the tests pin. The default alpha=1 gives lam=0 and a zero
        center weight — O(1/2n) weights throughout. A small alpha (the
        scaled transform of Wan & van der Merwe) shrinks the spread but
        costs six orders of magnitude in the weight range, and the
        resulting cancellation is visible in the linear equivalence, so it
        is opt-in rather than the default.
        """
        mean = np.asarray(mean, dtype=float)
        cov = np.asarray(cov, dtype=float)
        n = mean.size
        if cov.shape != (n, n):
            raise ValueError(f"mean and cov must have equal dimension, got {n} and {cov.shape}")
        if not np.all(np.isfinite(mean)) or not np.all(np.isfinite(cov)):
            raise ValueError("mean and cov must be finite")
        if np.linalg.eigvalsh(cov).min() < 0:
            raise ValueError("cov must be positive semi-definite")
        lam = alpha**2 * (n + kappa) - n
        scale = n + lam
        root = _cholesky(cov, "cov")
        # Columns of the Cholesky factor, not rows: P = L L^T = sum of the
        # outer products of the columns, so the ± column set reconstructs P
        # exactly (rows would give L^T L, a different matrix).
        spread = np.sqrt(scale) * root.T
        points = np.vstack([mean[None, :], mean + spread, mean - spread])
        w_mean = np.full(2 * n + 1, 1.0 / (2.0 * scale))
        w_mean[0] = lam / scale
        w_cov = w_mean.copy()
        w_cov[0] += 1.0 - alpha**2 + beta
        return points, w_mean, w_cov

    def predict(self, u: np.ndarray, dt: float) -> None:
        """Propagate the state through the model by one step of `dt` seconds."""
        if not (dt > 0):
            raise ValueError(f"dt must be positive, got {dt}")
        u = np.asarray(u, dtype=float)
        if not np.all(np.isfinite(u)):
            raise ValueError("inputs u must be finite")
        points, w_mean, w_cov = self.sigma_points(
            self._mean, self._covariance, self._alpha, self._beta, self._kappa
        )
        mean, centered = _quadrature(
            points, w_mean, w_cov, lambda x: self._predict(x, u, dt), "the predict model"
        )
        cov = (centered * w_cov[:, None]).T @ centered + self._process_noise
        self._mean = mean
        self._covariance = 0.5 * (cov + cov.T)

    def update(self, u: np.ndarray, measurement: np.ndarray) -> None:
        """Correct the state with one measurement vector.

        `u` is the input the measurement responded to; the measurement
        mapping may depend on it (a battery's terminal voltage depends on
        the current), so it is passed through to `measure`.
        """
        y = np.asarray(measurement, dtype=float)
        if not np.all(np.isfinite(y)):
            raise ValueError("measurement must be finite")
        u = np.asarray(u, dtype=float)
        points, w_mean, w_cov = self.sigma_points(
            self._mean, self._covariance, self._alpha, self._beta, self._kappa
        )
        meas_mean, centered_y = _quadrature(
            points, w_mean, w_cov, lambda x: self._measure(x, u), "the measurement model"
        )
        if centered_y.shape[1] != y.size:
            raise ValueError(
                f"measurement has {y.size} channels but the model produces {centered_y.shape[1]}"
            )
        centered_x = points - self._mean
        if self._measurement_noise.shape != (y.size, y.size):
            raise ValueError(
                f"measurement_noise must have shape ({y.size}, {y.size}) for a "
                f"measurement with {y.size} channels, got {self._measurement_noise.shape}"
            )
        meas_cov = (centered_y * w_cov[:, None]).T @ centered_y
        cross_cov = centered_x.T @ (centered_y * w_cov[:, None])
        innovation = meas_cov + self._measurement_noise
        innovation = 0.5 * (innovation + innovation.T)
        try:
            gain = np.linalg.solve(innovation, cross_cov.T).T
        except np.linalg.LinAlgError as error:
            raise FilterDiverged(
                "the innovation covariance is singular — the filter has diverged; "
                f"refusing to publish estimates ({error})"
            ) from error
        self._mean = self._mean + gain @ (y - meas_mean)
        cov = self._covariance - gain @ innovation @ gain.T
        self._covariance = 0.5 * (cov + cov.T)

    def step(self, u: np.ndarray, dt: float, measurement: np.ndarray) -> None:
        """One filter step: predict with `u` over `dt`, then update."""
        self.predict(u, dt)
        self.update(u, measurement)
