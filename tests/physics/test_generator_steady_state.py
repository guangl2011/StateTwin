"""Steady-state output of the generator estimator pack against cited data.

REQ-GEN-01: the steady-state output must match real public reciprocating-engine
data within the tolerance stated in the model card. The reference points are
the Caterpillar C32 generator set datasheet, performance no. EM0777-01
(2021-06-07): 1000 ekW at 1500 rpm, fuel consumption 249.0 / 183.0 / 126.7 /
74.0 L/h at 100 / 75 / 50 / 25 % load, fuel LHV 42 780 kJ/kg and density
850 g/L, exhaust stack gas temperature 464.6 °C at 100 % load.

REQ-PCK-05: the pack's standard cycle energy balance must close within 1 %.

REQ-GEN-03 (provenance intent, reciprocating interpretation): the fuel map the
pack ships states its source and is labelled as a fit (scaled), never as
measured engine data.
"""

from __future__ import annotations

import numpy as np
import pytest

from statetwin.twinpacks.gen import GeneratorEstimatorPack, model_card

T_AMB = 298.15
DT = 1.0

# Cited reference points (datasheet EM0777-01): genset output power and the
# fuel rate the datasheet quotes at that load. Fuel power = L/h * 0.850 kg/L *
# 42780 kJ/kg / 3600 s — the datasheet's own fuel spec, no conversion assumed.
RATED_W = 1.0e6
LOAD_FRACTIONS = (0.25, 0.50, 0.75, 1.00)
FUEL_L_PER_H = (74.0, 126.7, 183.0, 249.0)
FUEL_POWER_W = tuple(litres * 0.850 * 42.780e6 / 3600.0 for litres in FUEL_L_PER_H)
# Exhaust stack gas temperature at 100 % load (datasheet): 464.6 °C.
T_STACK_100_K = 464.6 + 273.15


def _steady_output(pack: GeneratorEstimatorPack, fuel_w: float) -> dict[str, float]:
    """The pack's steady-state solution at one fuel rate."""
    u = np.array([fuel_w, 0.0, T_AMB])
    return pack.steady_state(u, pack.parameter_vector())


@pytest.mark.req("REQ-GEN-01")
@pytest.mark.parametrize("load_fraction,fuel_w", zip(LOAD_FRACTIONS, FUEL_POWER_W, strict=True))
def test_steady_state_output_matches_the_cited_reference_points(
    load_fraction: float, fuel_w: float
) -> None:
    """Each datasheet (fuel, load) point is matched within the card tolerance.

    The tolerance is read from the model card, not restated here (REQ-GEN-01
    puts it in the card): the test fails if the card's tolerance no longer
    holds, and the card cannot drift from what the tests enforce.
    """
    pack = GeneratorEstimatorPack()
    card = model_card(pack)
    predicted = _steady_output(pack, fuel_w)["output_power"]
    residual = abs(predicted - load_fraction * RATED_W)
    assert residual <= card.steady_state_tolerance_w, (
        f"at {load_fraction:.0%} load: predicted {predicted:.0f} W, cited "
        f"{load_fraction * RATED_W:.0f} W, residual {residual:.0f} W exceeds "
        f"the card tolerance {card.steady_state_tolerance_w:.0f} W"
    )


@pytest.mark.req("REQ-GEN-01")
def test_steady_state_exhaust_temperature_matches_the_cited_full_load_point() -> None:
    """The exhaust model reproduces the datasheet stack temperature at 100 %.

    The curve is calibrated to this single point; the model card states that
    the shape below full load is generic and unvalidated (REQ-GEN-03).
    """
    pack = GeneratorEstimatorPack()
    t_exh = _steady_output(pack, FUEL_POWER_W[-1])["exhaust_temperature"]
    assert abs(t_exh - T_STACK_100_K) <= 1.0, (
        f"steady-state exhaust temperature {t_exh:.2f} K deviates from the "
        f"cited {T_STACK_100_K:.2f} K"
    )


@pytest.mark.req("REQ-GEN-01")
def test_steady_state_outputs_rise_monotonically_with_fuel() -> None:
    """Direction of effects: more fuel means more power and a hotter exhaust."""
    pack = GeneratorEstimatorPack()
    outputs = [_steady_output(pack, fuel_w) for fuel_w in FUEL_POWER_W]
    powers = [o["output_power"] for o in outputs]
    temps = [o["exhaust_temperature"] for o in outputs]
    boosts = [o["intake_manifold_pressure_ratio"] for o in outputs]
    assert powers == sorted(powers)
    assert temps == sorted(temps)
    assert boosts == sorted(boosts)


@pytest.mark.req("REQ-GEN-03")
def test_the_fuel_map_states_its_source_and_is_labelled_a_fit() -> None:
    """REQ-GEN-03 provenance intent: the shipped fuel map is cited and labelled.

    A reciprocating engine has no compressor map (that clause is turbine-only);
    its provenance intent applies to the characteristic curves the pack does
    ship: every curve names its source, and scaled or generic data says so.
    """
    pack = GeneratorEstimatorPack()
    curves = pack.curve_provenance()
    assert "willans_fuel_map" in curves
    entry = curves["willans_fuel_map"]
    assert "EM0777-01" in entry.source
    assert entry.scaled, "a least-squares fit to datasheet points is scaled data"


@pytest.mark.req("REQ-PCK-05")
def test_standard_cycle_energy_balance_closes() -> None:
    """REQ-PCK-05: the pack's standard cycle energy accounting closes within 1 %.

    Standard cycle: 600 s at the 75 % load fuel rate against a 600 kW load,
    then 600 s at the 25 % load fuel rate against a 200 kW load, both with
    fuel held away from the load so the shaft speed actually moves. The
    conservation identity is

        E_fuel - E_other_losses - E_load - E_exhaust_out
            = delta(rotational energy) + delta(exhaust thermal energy)

    with E_other_losses = integral of (P_fuel - P_engine - phi*P_fuel) dt —
    the Willans deficit the model does not route through the exhaust node.
    """
    pack = GeneratorEstimatorPack()
    p = pack.parameter_vector()
    j, p0_fuel, e_willans = p[0], p[1], p[2]
    phi_exh, k_exh, tau_exh = p[7], p[8], p[9]

    def engine_power(fuel_w: float) -> float:
        return e_willans * max(0.0, fuel_w - p0_fuel)

    def run_phase(
        x: np.ndarray, fuel_w: float, load_w: float, steps: int
    ) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        omega_t, pim_t, texh_t, tsens_t = [x[0]], [x[1]], [x[2]], [x[3]]
        u = np.array([fuel_w, load_w, T_AMB])
        for _ in range(steps):
            x = pack.step(x, u, p, DT)
            omega_t.append(x[0])
            pim_t.append(x[1])
            texh_t.append(x[2])
            tsens_t.append(x[3])
        trajectory = {
            "omega": np.array(omega_t),
            "texh": np.array(texh_t),
        }
        return x, trajectory

    def balance_residual(trajectory: dict[str, np.ndarray], fuel_w: float, load_w: float) -> dict:
        omega = trajectory["omega"]
        theta = trajectory["texh"] - T_AMB
        e_fuel = float(np.trapezoid(np.full(len(theta), fuel_w), dx=DT))
        e_load = float(np.trapezoid(np.full(len(theta), load_w), dx=DT))
        e_exhaust = float(np.trapezoid(k_exh * theta, dx=DT))
        p_engine = engine_power(fuel_w)
        other_rate_w = fuel_w - p_engine - phi_exh * fuel_w
        e_other = float(np.trapezoid(np.full(len(theta), other_rate_w), dx=DT))
        delta_rot = 0.5 * j * (omega[-1] ** 2 - omega[0] ** 2)
        c_exh = tau_exh * k_exh
        delta_thermal = c_exh * (theta[-1] - theta[0])
        residual = e_fuel - e_other - e_load - e_exhaust - delta_rot - delta_thermal
        return {
            "residual": residual,
            "throughput": abs(e_fuel) + abs(e_load) + abs(e_exhaust),
        }

    x = np.array([1500.0 * 2.0 * np.pi / 60.0, 200000.0, 600.0, 595.0])
    x, first = run_phase(x, FUEL_POWER_W[2], 600000.0, 600)
    _, second = run_phase(x, FUEL_POWER_W[0], 200000.0, 600)

    for name, trajectory, fuel_w, load_w in (
        ("high-load phase", first, FUEL_POWER_W[2], 600000.0),
        ("low-load phase", second, FUEL_POWER_W[0], 200000.0),
    ):
        terms = balance_residual(trajectory, fuel_w, load_w)
        assert abs(terms["residual"]) <= 0.01 * terms["throughput"], (
            f"{name}: energy balance residual {terms['residual']:.1f} J exceeds "
            f"1 % of {terms['throughput']:.1f} J"
        )
