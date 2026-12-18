"""Filter state persistence and repeatability (I04-6, REQ-ENG-07/08).

The filter is a pure function of its numeric state: it draws nothing, so a
snapshot of (mean, covariance, noise covariances, UKF parameters) plus the
same predict/measure callables reproduces the filter exactly. The tests pin
two consequences:

- REQ-ENG-07: the same inputs and seed give the same outputs — two filters
  driven by one seeded stream stay bit-identical at every step.
- REQ-ENG-08: saved state restores into a fresh filter and gives the same
  next estimate — a restored filter and the original, fed the same stream
  from the restore point, agree bit-for-bit.

The battery estimator pack provides the nonlinear case; the callables come
from `pack_callables`, the same adaptation the engine uses in production.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.engine.persistence import (
    FilterSnapshot,
    restore_filter,
    save_snapshot,
    snapshot_from_dict,
    snapshot_to_dict,
)
from statetwin.engine.ukf import UnscentedKalmanFilter, pack_callables
from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

X0 = np.array([0.5, 0.0, 298.15, 298.15])
U = np.array([10.0, 298.15])  # 10 A discharge, ambient 298.15 K

# assumption: no sourced sensor specification exists yet; the same
# one-sigma orders of magnitude as the I04-1 engine tests.
PROCESS_STD = np.array([1e-6, 1e-3, 1e-3, 1e-2])
VOLTAGE_STD = 0.02  # V
TEMPERATURE_STD = 0.5  # K

DT = 1.0
STEPS = 20
RESTORE_AT = 7


def make_filter() -> UnscentedKalmanFilter:
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    # Channels 0 and 1 are the real sensors (voltage, surface thermocouple);
    # channels 2 and 3 are the deterministic state echo, not measurements.
    predict, measure = pack_callables(pack, pack.parameter_vector(), sensor_channels=[0, 1])
    return UnscentedKalmanFilter(
        names=["soc", "V1", "Tc", "Ts"],
        initial_mean=X0.copy(),
        initial_cov=0.01 * np.eye(4),
        process_noise=np.diag(PROCESS_STD**2),
        measurement_noise=np.diag([VOLTAGE_STD**2, TEMPERATURE_STD**2]),
        predict=predict,
        measure=measure,
    )


def seeded_stream(seed: int, steps: int) -> list[np.ndarray]:
    """A seeded measurement stream: pack output plus sensor noise.

    The engine draws nothing (REQ-ENG-07 by construction); the seed lives
    here, in the data the sources deliver.
    """
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    p = pack.parameter_vector()
    rng = np.random.default_rng(seed)
    stream = []
    for _ in range(steps):
        y = pack.measure(X0, U, p)[:2]
        noisy = y + np.array([VOLTAGE_STD, TEMPERATURE_STD]) * rng.standard_normal(2)
        stream.append(noisy)
    return stream


@pytest.mark.req("REQ-ENG-07")
def test_same_inputs_and_seed_give_bit_identical_outputs():
    """Two filters on one seeded stream agree exactly at every step.

    Bit-identical, not close: the filter draws nothing and every step is
    the same sequence of floating-point operations, so any difference would
    be a real nondeterminism (hidden state, iteration order, randomness),
    not round-off.
    """
    stream = seeded_stream(seed=42, steps=STEPS)
    first, second = make_filter(), make_filter()
    for y in stream:
        first.step(U, DT, y)
        second.step(U, DT, y)
        assert np.array_equal(first.mean, second.mean)
        assert np.array_equal(first.covariance, second.covariance)


@pytest.mark.req("REQ-ENG-08")
def test_restored_filter_gives_the_same_next_estimate():
    """Save mid-stream, restore into a fresh filter, continue: identical.

    The restored filter sees the same remaining measurements as the
    original and reproduces its posterior bit-for-bit — so a restart loses
    nothing and never publishes a stale estimate as a fresh one.
    """
    stream = seeded_stream(seed=7, steps=STEPS)
    original = make_filter()
    for y in stream[:RESTORE_AT]:
        original.step(U, DT, y)

    snapshot = save_snapshot(original)
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    callables = pack_callables(pack, pack.parameter_vector(), sensor_channels=[0, 1])
    restored = restore_filter(snapshot, *callables)

    for y in stream[RESTORE_AT:]:
        original.step(U, DT, y)
        restored.step(U, DT, y)

    assert np.array_equal(original.mean, restored.mean)
    assert np.array_equal(original.covariance, restored.covariance)


@pytest.mark.req("REQ-ENG-08")
def test_snapshot_round_trips_through_a_plain_dict():
    """Saved state survives a JSON-shaped dict round trip exactly.

    "Saved" means it can leave the process: `to_dict`/`from_dict` use only
    lists, floats and strings, so a JSON file or a service payload carries
    it without a NumPy or pickle dependency.
    """
    f = make_filter()
    for y in seeded_stream(seed=3, steps=RESTORE_AT):
        f.step(U, DT, y)

    round_tripped = snapshot_from_dict(snapshot_to_dict(save_snapshot(f)))
    pack = BatteryEstimatorPack(BatteryConfig(capacity_as=360000.0))
    restored = restore_filter(
        round_tripped, *pack_callables(pack, pack.parameter_vector(), sensor_channels=[0, 1])
    )

    for y in seeded_stream(seed=3, steps=STEPS)[RESTORE_AT:]:
        f.step(U, DT, y)
        restored.step(U, DT, y)

    assert np.array_equal(f.mean, restored.mean)
    assert np.array_equal(f.covariance, restored.covariance)


@pytest.mark.req("REQ-ENG-08")
def test_snapshot_is_immune_to_later_mutation():
    """A snapshot is a copy: later filter steps cannot alter saved state."""
    f = make_filter()
    snapshot = save_snapshot(f)
    before = snapshot.mean.copy()
    for y in seeded_stream(seed=1, steps=5):
        f.step(U, DT, y)
    assert np.array_equal(snapshot.mean, before)


@pytest.mark.req("REQ-ENG-08")
def test_restore_rejects_a_corrupted_snapshot():
    """A snapshot that is not a valid filter state raises, never restores.

    The same validators that guard the constructor guard the restore path:
    a truncated mean, a non-PSD covariance or an out-of-range UKF parameter
    is a corrupted save, and restoring it would silently publish wrong
    numbers (AGENTS.md: an honest failure beats a confident wrong number).
    """
    good = save_snapshot(make_filter())

    truncated = FilterSnapshot(
        names=good.names,
        mean=good.mean[:-1],
        covariance=good.covariance,
        process_noise=good.process_noise,
        measurement_noise=good.measurement_noise,
        alpha=good.alpha,
        beta=good.beta,
        kappa=good.kappa,
    )
    with pytest.raises(ValueError, match="initial_mean"):
        restore_filter(truncated, np.arange, np.arange)

    indefinite = FilterSnapshot(
        names=good.names,
        mean=good.mean,
        covariance=np.diag([1.0, 1.0, 1.0, -1e-6]),
        process_noise=good.process_noise,
        measurement_noise=good.measurement_noise,
        alpha=good.alpha,
        beta=good.beta,
        kappa=good.kappa,
    )
    with pytest.raises(ValueError, match="positive semi-definite"):
        restore_filter(indefinite, np.arange, np.arange)

    bad_param = FilterSnapshot(
        names=good.names,
        mean=good.mean,
        covariance=good.covariance,
        process_noise=good.process_noise,
        measurement_noise=good.measurement_noise,
        alpha=-1.0,
        beta=good.beta,
        kappa=good.kappa,
    )
    with pytest.raises(ValueError, match="UKF parameters"):
        restore_filter(bad_param, np.arange, np.arange)
