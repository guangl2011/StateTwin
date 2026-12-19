"""Independent checks of the transformer plant (I07-1, REQ-SBX-10).

The plant is a multi-node thermal network: a top-oil node driven by
the total losses, plus two winding hot-spot nodes (HV and LV), each
coupled to the oil and heated by its share of the load losses. The
checks below compare its behaviour against one independent public
reference — the worked example the loading guide itself is built on:

    IEC 60076-7, "Loading guide for mineral-oil-immersed power
    transformers", part 7, edition 1.0, 2005-12, Annex B
    (informative), "Practical example of the exponential equations
    method": Table B.1, "Load steps of the 250 MVA transformer", and
    Table B.2, "Temperatures at the end of each load step".

    Read and verified this session from IS 2026 (Part 7) : 2009, the
    Bureau of Indian Standards adoption of IEC 60076-7:2005 (public
    copy at law.resource.org/pub/in/bis/S05/is.2026.7.2009.pdf,
    Annex B, PDF pages 36-40). The same example appears as Annex H,
    Tables H.1 and H.2, in IEC 60076-7:2018 (edition 2.0).

The example: a 250 MVA, ONAF-cooled transformer runs the six-step load
cycle of Table B.1 over 750 minutes at an ambient of 25.6 degrees C,
starting from a non-equilibrium state (the preceding evening ended
with a 1.49 p.u. overload test): top-oil rise 12.7 K, hot-spot rise
over oil 0 K. The guide's exponential method, applied by the committee
to the machine's heat-run data, produces the calculated temperatures
of Table B.2 at the end of each step.

The test feeds the Table B.1 cycle to the plant as load factor and
requires the plant's top-oil and hot-spot temperatures to land on
Table B.2's calculated column at every step end. The plant solves the
same thermal network as differential equations instead of the guide's
per-step exponentials, so agreement is not automatic.

Tolerance: the published column deviates from the guide's own stated
method and parameters (its equations (5) to (9) with the Annex B
values) by up to about 1.5 K, concentrated on the short 735-minute
step — hand-calculation rounding in the 2005 table, not physics. The
plant reproduces the method's equations, so 2.0 K covers that
publication noise with margin while still failing any real modelling
error. Deviations measured with the plant, top-oil then hot-spot, in
K: 0.07/0.02, 0.01/0.04, 0.15/0.69, 0.51/0.47, 0.75/1.51, 0.64/0.64.

Parameters, all stated values from the Annex B example and the guide's
Table 5 (not assumptions of this plant): Delta-theta_or = 38.3 K,
R = 1000 (the "short-circuit method" test), H = 1.4 (measured),
g_r = 14.5 K (the gradient the Annex B equations use), tau_w = 7 min
and tau_o = 150 min (the Table 5 values Annex B states it uses),
k11 = 0.5, k21 = 2.0, k22 = 2.0, x = 0.8, y = 1.3 (the ONAF column of
Table 5), ambient 25.6 degrees C, initial rises as above.

Stated assumptions of the plant (not from the standard): the LV
winding's share of the hot-spot gradient (the guide publishes one
hot-spot, for the hottest — innermost — winding, which the HV node
carries in full), and one continuous formulation of the winding
gradient where the guide switches off the gradient transient on load
decreases; the two agree at every step end used here, and differ only
in the first few minutes of a step (winding time constant 7 to
14 minutes).
"""

from __future__ import annotations

import pytest

from statetwin.sandbox.plants import create_plant, known_plants
from statetwin.sandbox.plants.base import Plant
from statetwin.sandbox.plants.transformer import TransformerPlant
from statetwin.sandbox.runner import FixedStepRunner, RunConfig

# Annex B characteristic data of the 250 MVA ONAF transformer (see the
# module docstring for the source of every number).
AMBIENT_C = 25.6  # degC, Annex B section B.2
DELTA_THETA_OR_K = 38.3  # K, top-oil rise at rated losses
R_RATIO = 1000.0  # load/no-load loss ratio, "short-circuit method"
GR_K = 14.5  # K, average-winding-to-oil gradient at rated current
H_FACTOR = 1.4  # hot-spot factor, measured
TAU_W_MIN = 7.0  # min, winding time constant (guide Table 5 value)
TAU_O_MIN = 150.0  # min, oil time constant (guide Table 5 value)
K11 = 0.5  # guide Table 5, ONAF column
K21 = 2.0  # guide Table 5, ONAF column
K22 = 2.0  # guide Table 5, ONAF column
X_EXP = 0.8  # oil exponent, ONAF
Y_EXP = 1.3  # winding exponent, ONAF
INITIAL_OIL_RISE_K = 12.7  # K, Annex B section B.2
INITIAL_WINDING_RISE_K = 0.0  # K, Annex B section B.2

# Table B.1 and the calculated column of Table B.2, one row per load
# step: (end-of-step time in min, load factor, top-oil degC,
# hot-spot degC). Rows 190/1.0, 500/1.5 and 735/2.1 are the bold
# load-increase entries the standard says its method is intended for.
TABLE_B2 = (
    (190.0, 1.0, 61.8, 83.8),
    (365.0, 0.6, 44.4, 54.9),
    (500.0, 1.5, 89.7, 127.5),
    (710.0, 0.3, 35.3, 39.5),
    (735.0, 2.1, 67.0, 138.2),
    (750.0, 0.0, 59.5, 59.5),
)

TOLERANCE_K = 2.0  # see the module docstring for the budget


def _annex_b_plant(**overrides: object) -> TransformerPlant:
    """The cited 250 MVA ONAF machine with its Annex B parameters."""
    params: dict[str, object] = dict(
        ambient_k=AMBIENT_C + 273.15,
        delta_theta_or_k=DELTA_THETA_OR_K,
        r_ratio=R_RATIO,
        gr_k=GR_K,
        h_factor=H_FACTOR,
        tau_w_min=TAU_W_MIN,
        tau_o_min=TAU_O_MIN,
        k11=K11,
        k21=K21,
        k22=K22,
        x_exp=X_EXP,
        y_exp=Y_EXP,
        initial_top_oil_rise_k=INITIAL_OIL_RISE_K,
        initial_winding_rise_k=INITIAL_WINDING_RISE_K,
    )
    params.update(overrides)
    return TransformerPlant(**params)  # type: ignore[arg-type]


def _run_table_b1_cycle(plant: Plant) -> list[dict[str, float]]:
    """Run the Table B.1 load cycle, return the state at each step end.

    Stepped at 1 s so the differential solution tracks the guide's
    per-step exponentials closely; the load factor switches exactly at
    the Table B.1 boundaries.
    """
    step_s = 1.0

    def inputs(t_s: float) -> dict[str, float]:
        for end_min, k, _, _ in TABLE_B2:
            if t_s < end_min * 60.0:
                return {"load_factor": k}
        return {"load_factor": TABLE_B2[-1][1]}

    runner = FixedStepRunner(
        plant,
        RunConfig(step_s=step_s, duration_s=TABLE_B2[-1][0] * 60.0, seed=0),
        inputs=inputs,
    )
    result = runner.run()
    # The runner records at t0 and after each step; pick the samples at
    # the end of each Table B.1 step.
    return [result.states[round(t_min * 60.0 / step_s)] for t_min, _, _, _ in TABLE_B2]


@pytest.mark.req("REQ-SBX-10")
def test_transformer_is_registered() -> None:
    assert "transformer" in known_plants()
    plant = create_plant("transformer")
    assert isinstance(plant, TransformerPlant)
    assert isinstance(plant, Plant)


@pytest.mark.req("REQ-SBX-10")
def test_end_of_step_temperatures_match_iec_60076_7_table_b2() -> None:
    """REQ-SBX-10: the plant matches the cited worked example.

    The Table B.1 load cycle of the 250 MVA ONAF transformer, run
    through the plant, must reproduce the calculated top-oil and
    hot-spot temperatures of Table B.2 at the end of every load step.
    """
    samples = _run_table_b1_cycle(_annex_b_plant())
    for i, (t_min, k, oil_c, hot_c) in enumerate(TABLE_B2):
        state = samples[i]
        oil_sim = state["top_oil_temperature"] - 273.15
        hot_sim = state["hot_spot_temperature"] - 273.15
        assert abs(oil_sim - oil_c) < TOLERANCE_K, (
            f"step {i + 1} (t={t_min:.0f} min, K={k}): top-oil "
            f"{oil_sim:.2f} degC vs published {oil_c} degC"
        )
        assert abs(hot_sim - hot_c) < TOLERANCE_K, (
            f"step {i + 1} (t={t_min:.0f} min, K={k}): hot-spot "
            f"{hot_sim:.2f} degC vs published {hot_c} degC"
        )


@pytest.mark.req("REQ-SBX-10")
def test_winding_nodes_track_the_gradient_split() -> None:
    """The two winding nodes carry the gradient split the plant states.

    The guide publishes one hot-spot (the hottest winding); the HV node
    carries that gradient in full and the LV node its stated share. The
    check: with the LV share at 1.0 the two nodes agree and the
    machine's hot-spot is either one; at the default share the LV node
    runs cooler while the oil node, set by the total losses, is
    unchanged.
    """

    def _run(plant: TransformerPlant) -> tuple[float, float, float, float]:
        runner = FixedStepRunner(
            plant,
            RunConfig(step_s=1.0, duration_s=190.0 * 60.0, seed=0),
            inputs=lambda t: {"load_factor": 1.0},
        )
        final = runner.run().states[-1]
        return (
            final["hv_hot_spot_temperature"],
            final["lv_hot_spot_temperature"],
            final["hot_spot_temperature"],
            final["top_oil_temperature"],
        )

    full = _run(_annex_b_plant(lv_gradient_factor=1.0))
    split = _run(_annex_b_plant())
    hv_full, lv_full, hot_full, oil_full = full
    hv_split, lv_split, hot_split, oil_split = split
    # Share 1.0: both nodes sit on the same gradient.
    assert lv_full == pytest.approx(hv_full, abs=1e-6)
    assert hot_full == pytest.approx(hv_full, abs=1e-6)
    # Default share: the LV node runs cooler; the hot-spot stays the HV
    # node; the oil node is set by the total losses, which did not move.
    assert lv_split < hv_split
    assert hot_split == pytest.approx(hv_split, abs=1e-6)
    assert oil_split == pytest.approx(oil_full, abs=1e-6)
