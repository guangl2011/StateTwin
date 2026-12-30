"""The holdout command on the real battery pack and plant (I04-11).

The bess wiring is the only shipped one, so the end-to-end run uses it: two
sampled runs of the reference hour, scored against the real
acceptance/metrics.yaml. What the test pins is the machinery — REQ-ENG-02
measured through the command, the metric-name alias to the yaml, nothing
case-level in the output — not a passing score. Whether the pack meets the
targets is a gate finding, reported honestly either way.

Skipped without pybamm, like every sandbox test that runs the battery plant.
"""

from __future__ import annotations

import json
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import pytest

from statetwin.evaluation.holdout import SEED_ENV

pybamm_installed = find_spec("pybamm") is not None
requires_pybamm = pytest.mark.skipif(
    not pybamm_installed,
    reason="pybamm is the optional [sandbox] extra; install with pip install -e '.[dev,sandbox]'",
)


@pytest.mark.req("REQ-ENG-02")
@requires_pybamm
def test_holdout_scores_bess_end_to_end(monkeypatch, tmp_path: Path):  # noqa: ARG001 - find_spec guards the import inside holdout's wiring module
    monkeypatch.setenv(SEED_ENV, "2026")
    out = tmp_path / "holdout.json"
    from statetwin.evaluation.holdout import main

    code = main(
        [
            "--packs",
            "bess",
            "--runs",
            "2",
            "--out",
            str(out),
        ]
    )
    report = json.loads(out.read_text(encoding="utf-8"))
    assert code in (0, 1)
    assert set(report["packs"]) == {"bess"}
    pack = report["packs"]["bess"]
    assert pack["n_runs"] == 2
    names = {metric["name"] for metric in pack["metrics"]}
    # REQ-ENG-02 scored, and the pack-level targets judged under their yaml
    # names via the wiring's alias.
    assert "interval_90_coverage" in names
    assert "soc_rmse" in names
    assert "cell_core_temperature_rmse_k" in names
    assert "seed" not in json.dumps(report).lower()


@requires_pybamm
def test_bess_wiring_state_layout_matches_the_pack():
    """The wiring hardcodes the pack's documented state layout [soc, V1, Tc, Ts].

    This test pins it against the pack's own equations, so a layout change in
    the pack fails here instead of silently feeding the filter wrong channels.
    """
    from statetwin.evaluation.holdout import bess_wiring

    wiring = bess_wiring()
    pack = wiring.pack_factory()
    p = np.array([parameter.value for parameter in pack.parameters().values()], dtype=float)

    soc, v1, t_core, t_surface = 0.5, 0.01, 300.0, 310.0
    current, t_amb = 1.0, 300.0
    state = np.array([soc, v1, t_core, t_surface])
    u = np.array([current, t_amb])

    # The A123 26650 cell reads 3.311 V at SOC 0.5 (Lin et al. 2014, Fig. 7);
    # its pack leaves out the temperature effect.
    ocv = 3.311
    voltage = ocv - v1 - current * p[1]
    measured = pack.measure(state, u, p)
    assert measured[0] == pytest.approx(voltage)
    assert measured[1] == pytest.approx(t_surface)
    assert measured[2] == pytest.approx(soc)
    assert measured[3] == pytest.approx(t_core)
    # The sensor channels are the two real sensors, in observable order.
    assert [pack.observable_states()[i] for i in wiring.sensor_channels] == [
        "terminal_voltage",
        "surface_temperature",
    ]
    # Every scored variable maps to a declared filter state and a plant
    # truth key, and the priors cover every state the pack cannot start.
    assert set(wiring.state_for_variable) == set(wiring.scored_variables)
    assert set(wiring.truth_for_variable) == set(wiring.scored_variables)
    assert wiring.state_names == ("soc", "V1", "cell_core_temperature", "surface_temperature")
    assert set(wiring.priors) == {"soc", "V1", "cell_core_temperature"}
