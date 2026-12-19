"""The transformer plant: a multi-node thermal network (I07-1).

Five thermal states solve the same network the IEC 60076-7 loading
guide's exponential method approximates (clause 8.2.2, equations (5)
to (9), and its differential formulation in Annex C): a top-oil node
in the tank, and per winding (HV, LV) a two-node hot-spot pair whose
difference is the winding's hot-spot rise over oil. In rise form
(rises in K over ambient, temperatures in K, SI throughout):

    dtheta_oil/dt = (theta_oil_target - theta_oil) / (k11 * tau_o)
    dtheta_h1/dt  = (k21 * theta_w_target - theta_h1) / (k21 * tau_w)
    dtheta_h2/dt  = ((k21 - 1) * theta_w_target - theta_h2) / (tau_o / k22)
    theta_w_rise  = theta_h1 - theta_h2

    theta_oil_target = delta_theta_or * ((1 + R * K**2) / (1 + R)) ** x
    theta_w_target   = gr * H * K ** y

where K is the load factor (per-unit rated current), R the ratio of
load to no-load losses, and x, y the oil and winding exponents. The
two-sub-node hot-spot is what produces the guide's f2(t) overshoot —
the oil circulation takes time to adapt to a higher load, so the
hot-spot gradient temporarily exceeds its steady value (the guide's
Figure 9). On a load decrease the guide's equation (6) drops the
gradient to its new steady value at once, and the plant does the same:
the transient applies to increases only, exactly as the standard
states. The guide's per-step exponential solution and this
differential form agree at every step end of the worked example the
plant is checked against (REQ-SBX-10,
tests/physics/test_transformer_plant.py).

The plant code is written independently in the simulator; no model
code is shared with any pack (AGENTS.md rule 4). The hot-spot the
guide publishes is the hottest winding's; here the HV node carries
that gradient in full and the LV node a stated fraction of it — the
one parameter in this module that is a stated assumption, not a value
from the standard. The published hot-spot is the hotter of the two
nodes, which is the HV node for every gradient share below 1.
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np

from statetwin.sandbox.plants.registry import register


@register
class TransformerPlant:
    """An oil-immersed, ON-cooled power transformer's thermal network."""

    name: ClassVar[str] = "transformer"

    def __init__(
        self,
        *,
        ambient_k: float = 293.15,
        delta_theta_or_k: float = 38.3,
        r_ratio: float = 1000.0,
        gr_k: float = 14.5,
        h_factor: float = 1.4,
        tau_w_min: float = 7.0,
        tau_o_min: float = 150.0,
        k11: float = 0.5,
        k21: float = 2.0,
        k22: float = 2.0,
        x_exp: float = 0.8,
        y_exp: float = 1.3,
        lv_gradient_factor: float = 0.6,
        initial_top_oil_rise_k: float | None = None,
        initial_winding_rise_k: float | None = None,
    ) -> None:
        """
        Defaults are the guide's Table 5 ONAF column. The initial rises
        default to steady state at rated load; pass the worked example's
        12.7 K and 0 K to reproduce its non-equilibrium start.
        """
        positive = {
            "delta_theta_or_k": delta_theta_or_k,
            "r_ratio": r_ratio,
            "gr_k": gr_k,
            "h_factor": h_factor,
            "tau_w_min": tau_w_min,
            "tau_o_min": tau_o_min,
            "k11": k11,
            "k21": k21,
            "k22": k22,
            "x_exp": x_exp,
            "y_exp": y_exp,
        }
        bad = [k for k, v in positive.items() if not (v > 0.0) or not math.isfinite(v)]
        if bad:
            raise ValueError(f"parameters must be positive finite, bad: {bad}")
        if not math.isfinite(ambient_k):
            raise ValueError("ambient_k must be finite")
        if not (0.0 < lv_gradient_factor <= 1.0):
            raise ValueError(f"lv_gradient_factor must be in (0, 1], got {lv_gradient_factor}")
        if initial_top_oil_rise_k is None:
            initial_top_oil_rise_k = delta_theta_or_k
        if initial_winding_rise_k is None:
            initial_winding_rise_k = gr_k * h_factor
        if initial_top_oil_rise_k < 0.0 or initial_winding_rise_k < 0.0:
            raise ValueError("initial rises must be non-negative")
        if not all(math.isfinite(v) for v in (initial_top_oil_rise_k, initial_winding_rise_k)):
            raise ValueError("initial rises must be finite")

        self._ambient = float(ambient_k)
        self._delta_theta_or = float(delta_theta_or_k)
        self._r_ratio = float(r_ratio)
        self._gr_h = float(gr_k) * float(h_factor)
        self._tau_w_s = float(tau_w_min) * 60.0
        self._tau_o_s = float(tau_o_min) * 60.0
        self._k11 = float(k11)
        self._k21 = float(k21)
        self._k22 = float(k22)
        self._x = float(x_exp)
        self._y = float(y_exp)
        self._lv_share = float(lv_gradient_factor)
        self._initial_oil_rise = float(initial_top_oil_rise_k)
        self._initial_winding_rise = float(initial_winding_rise_k)
        self._oil_rise = self._initial_oil_rise
        # Hot-spot sub-nodes per winding, initialised consistent with
        # the stated initial gradient: h1 - h2 = gradient, in the ratio
        # the sub-node targets keep at steady state.
        self._h1 = {"hv": 0.0, "lv": 0.0}
        self._h2 = {"hv": 0.0, "lv": 0.0}
        self._previous_load_factor = 0.0
        self._reset_winding_nodes()

    def _reset_winding_nodes(self) -> None:
        for winding, share in self._winding_shares():
            initial = self._initial_winding_rise * share
            self._h1[winding] = self._k21 * initial
            self._h2[winding] = (self._k21 - 1.0) * initial

    def _winding_shares(self) -> tuple[tuple[str, float], ...]:
        return (("hv", 1.0), ("lv", self._lv_share))

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        # The generator is accepted (and unused for now) so that I02-7's
        # random parameter variation can draw here without an interface
        # change; the plant itself draws nothing yet.
        del rng
        self._oil_rise = self._initial_oil_rise
        self._reset_winding_nodes()
        self._previous_load_factor = 0.0
        return self.state()

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        load_factor = float(inputs.get("load_factor", 0.0))
        if not (load_factor >= 0.0) or not math.isfinite(load_factor):
            raise ValueError(f"load_factor must be a non-negative finite number, got {load_factor}")
        total_losses_pu = 1.0 + self._r_ratio * load_factor**2
        oil_target = self._delta_theta_or * ((total_losses_pu / (1.0 + self._r_ratio)) ** self._x)
        # Explicit Euler on the node equations; at the sandbox's step
        # sizes (dt << every time constant here) the discretisation
        # error is negligible against the published-table tolerance.
        self._oil_rise += (oil_target - self._oil_rise) * dt / (self._k11 * self._tau_o_s)
        winding_target = self._gr_h * load_factor**self._y
        for winding, share in self._winding_shares():
            self._advance_winding(winding, share, winding_target, load_factor, dt)
        self._previous_load_factor = load_factor

    def _advance_winding(
        self, winding: str, share: float, target: float, load_factor: float, dt: float
    ) -> None:
        """Advance one winding's hot-spot sub-nodes by one step.

        The guide's equation (5) governs a load increase: the gradient
        overshoots through the two sub-nodes before settling. Its
        equation (6) governs a decrease: the gradient drops to the new
        steady value at once. Which one applies is read from the load
        step the inputs made, not from the gradient's own position —
        the overshoot itself must never be mistaken for a decrease.
        """
        scaled = target * share
        if load_factor < self._previous_load_factor:
            # Decrease: equation (6), the gradient settles instantly.
            self._h1[winding] = self._k21 * scaled
            self._h2[winding] = (self._k21 - 1.0) * scaled
            return
        # Increase (or hold): equation (5) through the two sub-nodes.
        h1 = self._h1[winding]
        h2 = self._h2[winding]
        self._h1[winding] = h1 + (self._k21 * scaled - h1) * dt / (self._k21 * self._tau_w_s)
        self._h2[winding] = h2 + ((self._k21 - 1.0) * scaled - h2) * dt / (
            self._tau_o_s / self._k22
        )

    def state(self) -> dict[str, float]:
        oil = self._ambient + self._oil_rise
        hv = oil + self._h1["hv"] - self._h2["hv"]
        lv = oil + self._h1["lv"] - self._h2["lv"]
        return {
            "top_oil_temperature": oil,
            "hv_hot_spot_temperature": hv,
            "lv_hot_spot_temperature": lv,
            "hot_spot_temperature": max(hv, lv),
        }

    def outputs(self) -> dict[str, float]:
        # What a sensor could observe: the top-oil probe and the fibre
        # optic hot-spot channel. The per-winding nodes stay truth-only.
        state = self.state()
        return {
            "top_oil_temperature": state["top_oil_temperature"],
            "hot_spot_temperature": state["hot_spot_temperature"],
        }
