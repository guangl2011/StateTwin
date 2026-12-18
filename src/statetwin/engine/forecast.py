"""Forecast for an assumed load (I04-5).

Spec section 5.3, last pipeline stage: "Forecast for an assumed load". A
forecast answers one question: *if the load went like this, where would the
equipment drift to, and how sure are we?* It propagates a filtered posterior
through the pack's predict model with the measurement updates switched off —
no measurement arrives in the future — so the uncertainty ranges grow with
time by construction (initiative I04-5, "done when").

The assumed load is the I02 load-profile seam: any callable from forecast
time to `{input_name: value}` (see `statetwin.sandbox.loads.profiles`, whose
`as_input_profile` adapters fit directly). This module imports nothing from
the sandbox — a profile is passed in as the plain callable it is — so the
architecture's import table (REQ-ARC-01) stays intact.

The load assumption's own uncertainty is stated, not hidden: an input with a
declared standard deviation is propagated deterministically through the same
unscented transform as the state (the tensor product of state and input sigma
points). Nothing here draws randomness, so the same posterior and the same
assumption give the same forecast (REQ-ENG-07).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from statetwin.contracts import StateDistribution
from statetwin.engine.ukf import UnscentedKalmanFilter

LoadProfile = Callable[[float], Mapping[str, float]]
"""Forecast time in seconds -> the assumed inputs over the next step.

The I02 load profiles (`CheckpointLoad`, `PulseLoad`, ...) implement this
signature already; a plain function works too.
"""

InputUncertainty = Mapping[str, float]
"""Standard deviation, in the input's own unit, of one assumed input."""


@dataclass(frozen=True)
class ForecastStep:
    """One forecast step's outcome: where the state would be, and how sure.

    `distribution` carries the marginal mean and standard deviation per
    named state; `inputs` records the assumption the step ran on, so a
    published forecast is traceable to the load it assumed.
    """

    time_s: float
    inputs: Mapping[str, float]
    distribution: StateDistribution


@dataclass(frozen=True)
class Forecast:
    """The whole horizon: one `ForecastStep` per step, earliest first."""

    steps: tuple[ForecastStep, ...]


def _as_covariance(value: Sequence[Sequence[float]] | np.ndarray, n: int, what: str) -> np.ndarray:
    """Validate one state-space covariance: square, finite, symmetric, PSD."""
    matrix = np.asarray(value, dtype=float)
    if matrix.shape != (n, n):
        raise ValueError(f"{what} must have shape ({n}, {n}), got {matrix.shape}")
    if not np.all(np.isfinite(matrix)):
        raise ValueError(f"{what} must be finite")
    if np.linalg.eigvalsh(matrix).min() < 0:
        raise ValueError(
            f"{what} must be positive semi-definite — a negative variance is not "
            f"a covariance (smallest eigenvalue {np.linalg.eigvalsh(matrix).min():.3e})"
        )
    return matrix


def _joint_sigma_points(
    mean: np.ndarray,
    cov: np.ndarray,
    u: np.ndarray,
    u_cov: np.ndarray,
    alpha: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Sigma points of the joint (state, input) distribution and their weights.

    The assumed input is uncertain, so it joins the state in one unscented
    transform over the block-diagonal joint covariance — the standard
    augmented-input form. One sigma_points call on the joint keeps the
    weights a single consistent set (weight products across two separate
    transforms do not reconstruct the joint covariance).
    """
    n = len(mean)
    joint_mean = np.concatenate([mean, u])
    joint_cov = np.zeros((len(joint_mean), len(joint_mean)))
    joint_cov[:n, :n] = cov
    joint_cov[n:, n:] = u_cov
    return UnscentedKalmanFilter.sigma_points(joint_mean, joint_cov, alpha=alpha)


def forecast(
    *,
    names: Sequence[str],
    mean: Sequence[float] | np.ndarray,
    cov: Sequence[Sequence[float]] | np.ndarray,
    predict: Callable[[np.ndarray, np.ndarray, float], np.ndarray],
    load: LoadProfile,
    input_names: Sequence[str],
    horizon_s: float,
    step_s: float,
    process_noise: Sequence[Sequence[float]] | np.ndarray | None = None,
    input_uncertainty: InputUncertainty | None = None,
    alpha: float = 1.0,
) -> Forecast:
    """Propagate a posterior over an assumed load, without measurement updates.

    `names`, `mean`, `cov` are the filtered posterior (the pack's state
    order, mean and covariance); `predict` is the pack's step model in the
    UKF's callable form (`pack_callables` adapts a TwinPack to it). `load`
    is the assumed input profile, sampled at each step's start time; every
    name in `input_names` must be present at every step, or the assumption
    is incomplete and the forecast refuses to run — an honest gap beats a
    forecast that silently assumed zero.

    `process_noise` is the pack's per-step process covariance (the same one
    the filter predicts with); `input_uncertainty` states, per input name,
    how unsure the assumed load is in the input's own unit. Either may be
    omitted; at least one source of future uncertainty should be given, or
    the forecast pretends the assumption is exact.

    Returns a `Forecast` whose step standard deviations grow with time when
    the system is driven or disturbed — never a confident line into the
    future.
    """
    if not input_names:
        raise ValueError("input_names must name the assumed load's inputs")
    if not (step_s > 0) or not np.isfinite(step_s):
        raise ValueError(f"step_s must be a positive finite number, got {step_s}")
    if not (horizon_s > 0) or not np.isfinite(horizon_s):
        raise ValueError(f"horizon_s must be a positive finite number, got {horizon_s}")
    n_steps = horizon_s / step_s
    if n_steps != round(n_steps):
        raise ValueError(f"horizon_s ({horizon_s}) must be a whole number of step_s ({step_s})")
    steps = round(n_steps)

    mean = np.asarray(mean, dtype=float)
    n = len(names)
    if mean.shape != (n,):
        raise ValueError(f"mean must have shape ({n},), got {mean.shape}")
    cov = _as_covariance(cov, n, "cov")
    if process_noise is not None:
        process_noise = _as_covariance(process_noise, n, "process_noise")
    if not np.all(np.isfinite(mean)):
        raise ValueError("mean must be finite")

    u_names = tuple(input_names)
    if input_uncertainty is not None:
        unknown = sorted(set(input_uncertainty) - set(u_names))
        if unknown:
            raise ValueError(
                f"input_uncertainty names {unknown}, which the assumed load "
                f"does not provide; its inputs are {list(u_names)}"
            )
        bad = [k for k, v in input_uncertainty.items() if not (v >= 0 and np.isfinite(v))]
        if bad:
            raise ValueError(f"input_uncertainty values must be non-negative and finite, got {bad}")
        u_sigma = np.array([input_uncertainty.get(name, 0.0) for name in u_names])
        u_cov = np.diag(u_sigma**2)
    else:
        u_cov = np.zeros((len(u_names), len(u_names)))

    work_mean = mean.copy()
    work_cov = cov.copy()
    out: list[ForecastStep] = []
    for k in range(1, steps + 1):
        u_map = dict(load((k - 1) * step_s))
        missing = [name for name in u_names if name not in u_map]
        if missing:
            raise ValueError(
                f"the assumed load must provide {missing} at every step; "
                f"it provided {sorted(u_map)}"
            )
        u = np.array([float(u_map[name]) for name in u_names])
        if not np.all(np.isfinite(u)):
            raise ValueError("the assumed load's inputs must be finite")

        points, w_mean, w_cov = _joint_sigma_points(work_mean, work_cov, u, u_cov, alpha)
        mapped = np.array([predict(pt[:n], pt[n:], step_s) for pt in points], dtype=float)
        if not np.all(np.isfinite(mapped)):
            raise ValueError(
                "the predict model produced a non-finite forecast — refusing to "
                "publish numbers from a broken state"
            )
        new_mean = w_mean @ mapped
        centered = mapped - new_mean
        new_cov = (centered * w_cov[:, None]).T @ centered
        if process_noise is not None:
            new_cov = new_cov + process_noise
        work_mean = new_mean
        work_cov = 0.5 * (new_cov + new_cov.T)

        out.append(
            ForecastStep(
                time_s=k * step_s,
                inputs=dict(u_map),
                distribution=StateDistribution(
                    names=list(names),
                    mean=work_mean.tolist(),
                    std=np.sqrt(np.diag(work_cov)).tolist(),
                ),
            )
        )
    return Forecast(steps=tuple(out))
