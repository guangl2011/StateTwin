"""Filter state persistence (I04-6, REQ-ENG-07/08).

Save a running filter's numeric state and restore it into a fresh filter
that reproduces it exactly: REQ-ENG-08 says restored state gives the same
next estimate, so the snapshot must carry everything the posterior depends
on and nothing else may drift. The filter draws nothing (REQ-ENG-07 by
construction — see the I04-1 module docstring), so a snapshot of the mean,
covariance, noise covariances and UKF parameters fully determines every
future step once the predict/measure callables are rebound.

The callables are deliberately not part of the snapshot: they are code, not
state. A saved filter without its model is meaningless anyway, and serialising
functions (pickle) would let saved state silently bind to different model
code. `restore_filter` takes them the way the constructor does, so a restored
filter is validated by exactly the checks that guard construction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from statetwin.engine.ukf import MeasureFn, PredictFn, UnscentedKalmanFilter


@dataclass(frozen=True)
class FilterSnapshot:
    """The complete numeric state of one `UnscentedKalmanFilter`.

    Arrays are copies: a snapshot taken from a running filter never changes
    when the filter keeps stepping. The constructor performs no validation —
    `restore_filter` runs the filter's own validators, so validation happens
    exactly once, at the point the state is trusted again.
    """

    names: tuple[str, ...]
    mean: np.ndarray
    covariance: np.ndarray
    process_noise: np.ndarray
    measurement_noise: np.ndarray
    alpha: float
    beta: float
    kappa: float

    def to_dict(self) -> dict[str, Any]:
        """A JSON-shaped plain dict: lists, floats and strings only."""
        return {
            "names": list(self.names),
            "mean": self.mean.tolist(),
            "covariance": self.covariance.tolist(),
            "process_noise": self.process_noise.tolist(),
            "measurement_noise": self.measurement_noise.tolist(),
            "alpha": self.alpha,
            "beta": self.beta,
            "kappa": self.kappa,
        }


def save_snapshot(filter: UnscentedKalmanFilter) -> FilterSnapshot:
    """Copy a running filter's state into an immutable snapshot."""
    return FilterSnapshot(
        names=filter.names,
        mean=filter.mean,
        covariance=filter.covariance,
        process_noise=filter.process_noise,
        measurement_noise=filter.measurement_noise,
        alpha=filter.alpha,
        beta=filter.beta,
        kappa=filter.kappa,
    )


def snapshot_to_dict(snapshot: FilterSnapshot) -> dict[str, Any]:
    """The snapshot as a JSON-shaped dict, ready for `json.dumps`."""
    return snapshot.to_dict()


def snapshot_from_dict(data: dict[str, Any]) -> FilterSnapshot:
    """Rebuild a snapshot from `snapshot_to_dict` output.

    Raises `KeyError` on a dict that is not a snapshot; anything that is a
    snapshot but not a valid filter state fails later, in `restore_filter`,
    with the constructor's message.
    """
    return FilterSnapshot(
        names=tuple(data["names"]),
        mean=np.asarray(data["mean"], dtype=float),
        covariance=np.asarray(data["covariance"], dtype=float),
        process_noise=np.asarray(data["process_noise"], dtype=float),
        measurement_noise=np.asarray(data["measurement_noise"], dtype=float),
        alpha=float(data["alpha"]),
        beta=float(data["beta"]),
        kappa=float(data["kappa"]),
    )


def restore_filter(
    snapshot: FilterSnapshot,
    predict: PredictFn,
    measure: MeasureFn,
) -> UnscentedKalmanFilter:
    """A fresh filter from saved state, bound to fresh callables.

    Construction runs every validator the filter runs — finite vectors,
    symmetric positive-semi-definite covariances, sane UKF parameters — so
    a corrupted snapshot raises `ValueError` here instead of restoring into
    a filter that would silently publish wrong numbers.
    """
    return UnscentedKalmanFilter(
        names=snapshot.names,
        initial_mean=snapshot.mean,
        initial_cov=snapshot.covariance,
        process_noise=snapshot.process_noise,
        measurement_noise=snapshot.measurement_noise,
        predict=predict,
        measure=measure,
        alpha=snapshot.alpha,
        beta=snapshot.beta,
        kappa=snapshot.kappa,
    )
