"""The pack-agnostic Unscented Kalman filter (I04-1, REQ-ENG-01).

The filter knows only callables — predict and measure — so it runs every
TwinPack through the same code path (`pack_callables` adapts the protocol).
The linear case proves it equals the exact Kalman filter, the battery
estimator pack proves the nonlinear case converges on hidden states, and
the PyBaMM plant (I03-1) serves as an independent nonlinear truth source.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

from statetwin.engine.ukf import UnscentedKalmanFilter, pack_callables
from statetwin.twinpacks.bess.model import BatteryConfig, BatteryEstimatorPack

# The estimator pack's documented state order: x = [soc, V1, Tc, Ts].
X0 = np.array([0.5, 0.0, 298.15, 298.15])
U = np.array([10.0, 298.15])  # 10 A discharge, ambient 298.15 K


def bess_pack(capacity_as: float = 360000.0) -> BatteryEstimatorPack:
    return BatteryEstimatorPack(BatteryConfig(capacity_as=capacity_as))


@dataclass
class Noise:
    """One-sigma process and sensor noise for the bess pack.

    assumption: no sourced sensor specification exists yet (the
    observability analysis, I03-4, uses the same order of magnitude).
    """

    process: np.ndarray = field(default_factory=lambda: np.array([1e-6, 1e-3, 1e-3, 1e-2]))
    voltage: float = 0.02  # V
    temperature: float = 0.5  # K


def linear_kf_step(
    mean: np.ndarray,
    cov: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
    u: np.ndarray,
    process_cov: np.ndarray,
    h: np.ndarray,
    meas_cov: np.ndarray,
    y: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """One exact Kalman filter step, written out independently of the UKF."""
    prior_mean = a @ mean + b @ u
    prior_cov = a @ cov @ a.T + process_cov
    innovation_cov = h @ prior_cov @ h.T + meas_cov
    gain = np.linalg.solve(innovation_cov, h @ prior_cov).T
    residual = y - h @ prior_mean
    return prior_mean + gain @ residual, (np.eye(len(mean)) - gain @ h) @ prior_cov


@pytest.mark.req("REQ-ENG-01")
def test_ukf_equals_exact_kalman_filter_on_linear_system():
    """On a linear system the UKF reproduces the exact KF to round-off.

    The model: x_{k+1} = A x_k + B u_k, y = H x. The UKF reconstructs
    exactly what the KF computes because sigma points of a linear map
    transform exactly: mean and covariance follow the same algebra.
    """
    rng = np.random.default_rng(7)
    n, m = 3, 2
    a = rng.normal(size=(n, n))
    # Keep the test system stable (spectral radius 0.9): an unbounded
    # trajectory amplifies round-off differences between the two filters
    # and makes the equivalence unreadable.
    a = a * (0.9 / max(abs(np.linalg.eigvals(a))))
    b = rng.normal(size=(n, m))
    h = rng.normal(size=(m, n))
    process_cov = 0.01 * np.eye(n)
    meas_cov = 0.1 * np.eye(m)
    steps = 25

    kf_mean, kf_cov = np.zeros(n), 0.5 * np.eye(n)
    ukf = UnscentedKalmanFilter(
        names=["a", "b", "c"],
        initial_mean=kf_mean.copy(),
        initial_cov=kf_cov.copy(),
        process_noise=process_cov.copy(),
        measurement_noise=meas_cov.copy(),
        predict=lambda x, u, dt: a @ x + b @ u,
        measure=lambda x, u: h @ x,
    )
    x_true = rng.normal(size=n)
    for _ in range(steps):
        driving = rng.normal(size=m)
        x_true = a @ x_true + b @ driving
        y = h @ x_true + np.sqrt(np.diag(meas_cov)) * rng.normal(size=m)
        kf_mean, kf_cov = linear_kf_step(
            kf_mean, kf_cov, a, b, driving, process_cov, h, meas_cov, y
        )
        ukf.step(driving, dt=1.0, measurement=y)

    np.testing.assert_allclose(ukf.mean, kf_mean, rtol=1e-9, atol=1e-10)
    np.testing.assert_allclose(ukf.covariance, kf_cov, rtol=1e-9, atol=1e-10)


@pytest.mark.req("REQ-ENG-01")
def test_ukf_update_alone_equals_the_exact_kalman_measurement_update():
    """The update stage, in isolation, reproduces the exact linear update."""
    rng = np.random.default_rng(13)
    n, m = 4, 2
    h = rng.normal(size=(m, n))
    cov = rng.normal(size=(n, n))
    cov = cov @ cov.T + np.eye(n)
    meas_cov = 0.2 * np.eye(m)
    y = rng.normal(size=m)
    predicted = rng.normal(size=n)

    innovation_cov = h @ cov @ h.T + meas_cov
    gain = np.linalg.solve(innovation_cov, h @ cov).T
    kf_mean = predicted + gain @ (y - h @ predicted)
    kf_cov = (np.eye(n) - gain @ h) @ cov

    ukf = UnscentedKalmanFilter(
        names=[f"x{i}" for i in range(n)],
        initial_mean=predicted.copy(),
        initial_cov=cov.copy(),
        process_noise=np.zeros((n, n)),
        measurement_noise=meas_cov.copy(),
        predict=lambda x, u, dt: x,
        measure=lambda x, u: h @ x,
    )
    ukf.update(np.zeros(m), y)
    np.testing.assert_allclose(ukf.mean, kf_mean, rtol=1e-9)
    np.testing.assert_allclose(ukf.covariance, kf_cov, rtol=1e-9)


@pytest.mark.req("REQ-ENG-01")
def test_ukf_sigma_points_carry_the_first_two_moments_exactly():
    """The 2n+1 sigma-point set reproduces mean and covariance exactly."""
    rng = np.random.default_rng(11)
    cov = rng.normal(size=(4, 4))
    cov = cov @ cov.T + 4 * np.eye(4)
    mean = rng.normal(size=4)
    points, w_mean, w_cov = UnscentedKalmanFilter.sigma_points(mean, cov)
    assert points.shape == (9, 4)
    np.testing.assert_allclose(points.T @ w_mean, mean, rtol=1e-10)
    centered = points - mean
    np.testing.assert_allclose((centered * w_cov[:, None]).T @ centered, cov, rtol=1e-10)


@pytest.mark.req("REQ-ENG-01")
def test_ukf_predict_matches_a_monte_carlo_covariance_on_the_bess_pack():
    """The sigma-point covariance tracks a Monte-Carlo estimate (bess pack).

    Independent check of the nonlinear predict stage: 4000 samples through
    the pack's equivalent-circuit step give the propagated covariance to
    sampling error; the UKF's 2n+1-point quadrature must agree within a
    few standard errors.
    """
    pack = bess_pack()
    p = pack.parameter_vector()
    cov0 = np.diag([0.01, 0.01, 4.0, 0.25])
    noise = Noise()
    predict_fn, measure_fn = pack_callables(pack, p)
    f = UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=X0,
        initial_cov=cov0,
        process_noise=np.diag(noise.process),
        measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
        predict=predict_fn,
        measure=measure_fn,
    )
    f.predict(U, dt=1.0)
    propagated = f.covariance

    rng = np.random.default_rng(3)
    samples = rng.multivariate_normal(X0, cov0, size=4000)
    stepped = np.array([pack.step(x, U, p, 1.0) for x in samples])
    mc_cov = np.cov(stepped, rowvar=False) + np.diag(noise.process)
    # Sampling error of a covariance entry is roughly sqrt(2/(N-1)) times
    # the product of the two standard deviations.
    sd = np.sqrt(np.diag(mc_cov))
    tol = 5.0 * np.sqrt(2.0 / (len(samples) - 1)) * np.outer(sd, sd) + 1e-12
    assert np.all(np.abs(propagated - mc_cov) <= tol)


@pytest.mark.req("REQ-ENG-01")
def test_ukf_step_split_into_predict_and_update_is_the_same_operation():
    """step(u, dt, y) == predict(u, dt) followed by update(y)."""
    pack = bess_pack()
    p = pack.parameter_vector()
    cov0 = np.diag([0.01, 0.01, 4.0, 0.25])
    noise = Noise()
    y = np.array([3.25, 298.4])
    predict_fn, measure_fn = pack_callables(pack, p, sensor_channels=(0, 1))
    filters = [
        UnscentedKalmanFilter(
            names=list(pack.observable_states()),
            initial_mean=X0.copy(),
            initial_cov=cov0.copy(),
            process_noise=np.diag(noise.process),
            measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
            predict=predict_fn,
            measure=measure_fn,
        )
        for _ in range(2)
    ]
    filters[0].step(U, dt=1.0, measurement=y)
    filters[1].predict(U, dt=1.0)
    filters[1].update(U, y)
    np.testing.assert_allclose(filters[0].mean, filters[1].mean, rtol=1e-12)
    np.testing.assert_allclose(filters[0].covariance, filters[1].covariance, rtol=1e-12)


def test_ukf_rejects_invalid_inputs():
    """Dimension mismatches, non-finite values and bad covariances raise."""
    pack = bess_pack()
    p = pack.parameter_vector()
    noise = Noise()
    predict_fn, measure_fn = pack_callables(pack, p)
    f = UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=X0,
        initial_cov=np.diag([0.01, 0.01, 4.0, 0.25]),
        process_noise=np.diag(noise.process),
        measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
        predict=predict_fn,
        measure=measure_fn,
    )
    with pytest.raises(ValueError):  # mean/covariance dimension mismatch
        UnscentedKalmanFilter.sigma_points(X0, np.eye(3))
    with pytest.raises(ValueError):  # non-finite measurement
        f.step(U, dt=1.0, measurement=np.array([np.nan, 298.0]))
    with pytest.raises(ValueError):  # wrong measurement dimension
        f.step(U, dt=1.0, measurement=np.array([3.2]))
    with pytest.raises(ValueError):  # dt must be positive
        f.predict(U, dt=0.0)
    with pytest.raises(ValueError):  # negative variance in initial_cov
        UnscentedKalmanFilter(
            names=["a"],
            initial_mean=np.zeros(1),
            initial_cov=np.array([[-1.0]]),
            process_noise=np.eye(1),
            measurement_noise=np.eye(1),
            predict=lambda x, u, dt: x,
            measure=lambda x, u: x,
        )
    with pytest.raises(ValueError):  # non-finite entry in process noise
        UnscentedKalmanFilter(
            names=["a"],
            initial_mean=np.zeros(1),
            initial_cov=np.eye(1),
            process_noise=np.array([[np.inf]]),
            measurement_noise=np.eye(1),
            predict=lambda x, u, dt: x,
            measure=lambda x, u: x,
        )


@pytest.mark.req("REQ-ENG-01")
def test_ukf_tracks_hidden_bess_states_from_two_sensor_channels():
    """Through the bess pack the filter converges on hidden SOC and core T.

    The filter sees only the two sensor channels (terminal voltage,
    surface temperature); SOC and core temperature are never measured.
    The truth is a pack-internal run the engine never reads. RMSE targets
    are scored by I04-9 against acceptance/metrics.yaml — these gates pin
    direction and rough scale only, wide (not tuned) and never a
    confidence claim (AGENTS.md rule 11).
    """
    pack = bess_pack()
    p = pack.parameter_vector()
    noise = Noise()
    rng = np.random.default_rng(42)
    n_steps, dt = 600, 1.0

    # Truth: a sinusoidal discharge/charge profile around rest.
    x_true = np.array([0.7, 0.01, 298.15, 298.15])
    ys, us, truth_soc, truth_core = [], [], [], []
    for k in range(n_steps):
        u = np.array([20.0 * np.sin(2 * np.pi * k / 240.0), 298.15])
        x_true = pack.step(x_true, u, p, dt)
        v, ts = pack.measure(x_true, u, p)[:2]
        ys.append(
            np.array([v, ts]) + np.array([noise.voltage, noise.temperature]) * rng.normal(size=2)
        )
        us.append(u)
        truth_soc.append(x_true[0])
        truth_core.append(x_true[2])

    # The filter gets the input sequence (sources deliver it) and the two
    # noisy sensor channels; it starts deliberately wrong on the hidden
    # states and must converge on them through the residuals.
    predict_fn, measure_fn = pack_callables(pack, p, sensor_channels=(0, 1))
    f = UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=np.array([0.5, 0.0, 298.15, 298.15]),
        initial_cov=np.diag([0.04, 0.04, 25.0, 4.0]),
        process_noise=np.diag(noise.process),
        measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
        predict=predict_fn,
        measure=measure_fn,
    )
    soc_err, core_err = [], []
    for k, (y, u) in enumerate(zip(ys, us, strict=True)):
        f.step(u, dt=dt, measurement=y)
        if k > 120:  # the initial transient has washed out
            soc_err.append(f.mean[0] - truth_soc[k])
            core_err.append(f.mean[2] - truth_core[k])

    # Wide, direction-only gates (acceptance scoring is I04-9's job).
    assert np.sqrt(np.mean(np.square(soc_err))) < 0.05  # 5 pp; target is 3 pp
    assert np.sqrt(np.mean(np.square(core_err))) < 3.0  # 3 K; target is 2 K
    # The uncertainty never collapses: mid-range LFP voltage is flat, so a
    # wide SOC range is the correct answer, not a defect (initiative note).
    assert f.covariance[0, 0] > 1e-6


pybamm = pytest.importorskip(
    "pybamm",
    reason=(
        "pybamm is the optional [sandbox] extra (REQ-SBX-10 battery plant); "
        "install with `pip install -e '.[dev,sandbox]'`"
    ),
)


def test_ukf_tracks_the_pybamm_plant_through_its_outputs():
    """The same filter class follows the I03-1 PyBaMM plant's nonlinear truth.

    The plant generates the truth through `outputs()` — the engine never
    sees plant internals (AGENTS.md rule 4). The estimator is the bess
    pack configured to the plant's nameplate data (2.3 Ah, the only data
    shared between simulator and estimator). Its linear-OCV placeholder
    cannot reproduce the real LFP curve, so SOC is deliberately not gated
    here: per the initiative's expected-difficulty note, mid-range SOC may
    drift and a wide uncertainty range is the correct answer. Temperature
    and voltage predictions are gated wide.
    """
    from statetwin.sandbox.plants import create_plant

    plant = create_plant("battery", initial_soc=0.5)
    plant.reset(np.random.default_rng(0))

    pack = bess_pack(capacity_as=2.3 * 3600.0)  # nameplate only (AGENTS.md 4)
    p = pack.parameter_vector()
    noise = Noise()
    rng = np.random.default_rng(5)
    dt = 5.0

    predict_fn, measure_fn = pack_callables(pack, p, sensor_channels=(0, 1))
    f = UnscentedKalmanFilter(
        names=list(pack.observable_states()),
        initial_mean=np.array([0.5, 0.0, 298.15, 298.15]),
        initial_cov=np.diag([0.04, 0.04, 25.0, 4.0]),
        process_noise=np.diag(noise.process),
        measurement_noise=np.diag([noise.voltage**2, noise.temperature**2]),
        predict=predict_fn,
        measure=measure_fn,
    )
    v_err, ts_err = [], []
    for k in range(200):
        current = 2.0 * (1.0 if k % 40 < 20 else -1.0)  # ±2 A around a 2.3 Ah cell
        u = np.array([current, 298.15])
        plant.step({"current": current, "ambient_temperature": 298.15}, dt)
        v_true = plant.outputs()["terminal_voltage"]
        ts_true = plant.outputs()["surface_temperature"]
        y = np.array([v_true, ts_true]) + np.array([noise.voltage, noise.temperature]) * rng.normal(
            size=2
        )
        f.step(u, dt=dt, measurement=y)
        v_pred, ts_pred = pack.measure(f.mean, u, p)[:2]
        v_err.append(v_pred - v_true)
        ts_err.append(ts_pred - ts_true)

    assert np.sqrt(np.mean(np.square(v_err))) < 0.05  # 50 mV
    assert np.sqrt(np.mean(np.square(ts_err))) < 2.0  # 2 K
