"""The PyBaMM battery plant: an LFP cell on the SPMe, plus a core-to-surface
thermal node (I03-1).

Electrochemistry
----------------
PyBaMM's single-particle model with electrolyte (SPMe) on the LFP
parameter set PyBaMM ships as ``Prada2013``:

    Prada, E., Di Domenico, D., Creff, Y., Bernard, J.,
    Sauvant-Moynot, V., & Huet, F. (2013). "A simplified electrochemical
    and thermal aging model of LiFePO4-graphite Li-ion batteries: power
    and capacity fade simulations." Journal of The Electrochemical
    Society, 160(4), A616. doi:10.1149/2.053304jes

The set defines the nameplate (2.3 Ah, 2.0-3.6 V) and every
electrochemical parameter. Inside it, the positive-electrode OCP is the
Afshar 2017 fit (arXiv:1709.03970) and the graphite OCP the Chen2020
fit, both as shipped and both cited by the set itself.

Thermal
-------
PyBaMM's lumped thermal model with the lumped surface temperature
(cited by PyBaMM to Lin2014) is the two-node chain the sandbox design
asks for (SANDBOX.md section 4):

    Cc * dTc/dt = q - (Tc - Ts) / Rcs
    Cs * dTs/dt = (Tc - Ts) / Rcs - h*A * (Ts - Tamb)

The core capacity comes from the parameter set's materials. The
core-to-surface resistance and the casing capacity are the plant's
stated assumptions (constructor arguments, marked as assumptions, not
measurements): the parameter paper models a bare cell, not a module
surface.

Parameter provenance
--------------------
Prada2013 is a non-thermal 2013 set: it lacks the 17 thermal and
current-collector entries the lumped thermal model requires. Those are
filled from PyBaMM's Chen2020 set (Chen et al., JES 167 (2020) 080534,
doi:10.1149/1975.080534JES) — a published, cited source, never invented
(AGENTS.md rule 5). The fills are listed in ``_CHEN2020_FILL``.

Performance (measured, pybamm 26.12, CI-class sandbox)
------------------------------------------------------
Reset costs ~0.5 s (the initial-state eSOH solve dominates); warm
stepping costs ~2 ms per 10 s step. One simulated hour at 1 s steps is
~9 s, inside the REQ-SBX-09 budget of 60 s with margin; the SPMe (not
the ~3x slower DFN) is the model choice that keeps that budget.

Operating window
----------------
The plant refuses to integrate past the parameter set's voltage
window: when the terminal voltage reaches 2.0 V (discharge) or 3.6 V
(charge) the solver stops on its cut-off event and the plant raises
:class:`VoltageLimitError` instead of silently stalling the clock.
Scenarios must keep the current within the window.
"""

from __future__ import annotations

import math
from typing import ClassVar

import numpy as np
import pybamm

from statetwin.sandbox.plants.registry import register

# The Prada2013 set predates the lumped thermal model: these 17 entries
# it does not define are filled from Chen2020, a published parameter
# set shipped by PyBaMM (see module docstring, "Parameter provenance").
_CHEN2020_FILL: tuple[str, ...] = (
    "Cell cooling surface area [m2]",
    "Cell volume [m3]",
    "Negative current collector conductivity [S.m-1]",
    "Negative current collector density [kg.m-3]",
    "Negative current collector specific heat capacity [J.kg-1.K-1]",
    "Negative current collector thickness [m]",
    "Negative electrode density [kg.m-3]",
    "Negative electrode specific heat capacity [J.kg-1.K-1]",
    "Positive current collector conductivity [S.m-1]",
    "Positive current collector density [kg.m-3]",
    "Positive current collector specific heat capacity [J.kg-1.K-1]",
    "Positive current collector thickness [m]",
    "Positive electrode density [kg.m-3]",
    "Positive electrode specific heat capacity [J.kg-1.K-1]",
    "Separator density [kg.m-3]",
    "Separator specific heat capacity [J.kg-1.K-1]",
    "Total heat transfer coefficient [W.m-2.K-1]",
)


class VoltageLimitError(RuntimeError):
    """The cell left the parameter set's voltage window during a step."""


@register
class BatteryPlant:
    """A simulated LFP cell: PyBaMM SPMe with a two-node thermal chain.

    Inputs (per step): ``current`` in A, discharge positive (spec
    section 5.1; default 0.0 = rest) and ``ambient_temperature`` in K
    (default 298.15, the set's reference temperature). Missing keys
    fall back to those defaults, as the heated-mass plant does.

    Truth (``state``): ``soc`` (coulomb-counted, exact for the SPM's
    100% coulombic efficiency), ``core_temperature`` and
    ``surface_temperature`` (K), ``heat_generation_w``.

    Observables (``outputs``): ``terminal_voltage`` (V) and
    ``surface_temperature`` (K) — the two signals spec section 5.1
    measures.

    The constructor's thermal arguments are the plant's stated
    assumptions, not measured values, and are the parameters a
    scenario's ``plant_variation`` may draw (I02-7 rebuilds the plant
    on the drawn values).
    """

    name: ClassVar[str] = "battery"

    def __init__(
        self,
        *,
        initial_soc: float = 0.5,
        r_core_surface: float = 5.0,
        c_surface: float = 50.0,
    ) -> None:
        if not math.isfinite(initial_soc) or not 0.0 < initial_soc < 1.0:
            raise ValueError(
                f"initial_soc must be strictly between 0 and 1 (the parameter "
                f"set's voltage window ends at both points), got {initial_soc}"
            )
        if not (r_core_surface > 0.0) or not math.isfinite(r_core_surface):
            raise ValueError(f"r_core_surface must be a positive number, got {r_core_surface}")
        if not (c_surface > 0.0) or not math.isfinite(c_surface):
            raise ValueError(f"c_surface must be a positive number, got {c_surface}")

        self._initial_soc = float(initial_soc)
        # Stated assumptions (see class docstring): a bare-cell surface
        # node is not in the parameter paper.
        self._r_core_surface = float(r_core_surface)
        self._c_surface = float(c_surface)

        # Parameter provenance: Prada2013 electrochemistry, Chen2020
        # thermal fills, the two node assumptions from the constructor.
        self._parameters = pybamm.ParameterValues("Prada2013")
        chen2020 = pybamm.ParameterValues("Chen2020")
        for key in _CHEN2020_FILL:
            self._parameters[key] = chen2020[key]
        self._parameters["Core-to-surface thermal resistance [K.W-1]"] = self._r_core_surface
        self._parameters["Casing heat capacity [J.K-1]"] = self._c_surface

        # Per-step inputs; the initial-state solve runs at rest.
        self._parameters["Current function [A]"] = pybamm.InputParameter("I")
        self._parameters["Ambient temperature [K]"] = pybamm.InputParameter("T_amb")

        self._capacity_ah = float(self._parameters["Nominal cell capacity [A.h]"])
        self._soc = self._initial_soc
        self._simulation: pybamm.Simulation | None = None
        # Cached truth and observables, extracted once per step. Reading
        # `solution[name]` processes the variable over the whole solution
        # history, which grows every step: re-reading it on every
        # state()/outputs() call makes a run quadratic. Extraction at
        # step time keeps it linear.
        self._state_cache: dict[str, float] = {}
        self._output_cache: dict[str, float] = {}

    @property
    def capacity_ah(self) -> float:
        """Nameplate capacity from the parameter set (shared nameplate data)."""
        return self._capacity_ah

    @property
    def r_core_surface(self) -> float:
        """Core-to-surface thermal resistance, K/W (the plant's assumption)."""
        return self._r_core_surface

    @property
    def c_surface(self) -> float:
        """Casing (surface node) heat capacity, J/K (the plant's assumption)."""
        return self._c_surface

    @property
    def surface_conductance_w_per_k(self) -> float:
        """Surface-to-ambient conductance h*A, W/K, from the parameter sets.

        The heat-transfer coefficient is one of the Chen2020 fills and
        the cooling area comes from the Prada2013 electrode geometry;
        together they set the surface node's ambient path.
        """
        h = float(self._parameters["Total heat transfer coefficient [W.m-2.K-1]"])
        area = float(self._parameters["Cell cooling surface area [m2]"])
        return h * area

    def reset(self, rng: np.random.Generator) -> dict[str, float]:
        """Rebuild the cell at the constructor's initial state.

        Draws nothing: any random parameter variation happens when
        I02-7 rebuilds the plant on the drawn values, before `reset` —
        the run's single generator is never touched here (REQ-SBX-01).
        """
        del rng
        # A fresh Simulation on every reset: the initial-state solve is
        # fingerprint-cached on the Simulation object, so reusing one
        # could silently continue from the end of the previous run
        # instead of resetting (the determinism REQ-SBX-01 forbids).
        model = pybamm.lithium_ion.SPMe(
            options={
                "thermal": "lumped",
                "surface temperature": "lumped",
                "heat of mixing": "false",
            }
        )
        sim = pybamm.Simulation(model, parameter_values=self._parameters)
        rest = {"I": 0.0, "T_amb": 298.15}
        sim.set_initial_state(self._initial_soc, inputs=rest)
        # A microsecond at rest primes the observable outputs (terminal
        # voltage) without moving the state: no current, no heat, and
        # the thermal relaxation over 1e-6 s is below double precision.
        sim.step(1e-6, inputs=rest)
        self._simulation = sim
        self._soc = self._initial_soc
        self._refresh_caches()
        return dict(self._state_cache)

    def step(self, inputs: dict[str, float], dt: float) -> None:
        if not (dt > 0.0) or not math.isfinite(dt):
            raise ValueError(f"dt must be a positive finite number, got {dt}")
        if self._simulation is None:
            raise RuntimeError("step called before reset")
        current = float(inputs.get("current", 0.0))
        ambient_k = float(inputs.get("ambient_temperature", 298.15))
        if not math.isfinite(current):
            raise ValueError(f"current must be finite, got {current}")
        if not math.isfinite(ambient_k) or ambient_k <= 0.0:
            raise ValueError(
                f"ambient_temperature must be a positive finite number (kelvin), got {ambient_k}"
            )

        sim = self._simulation
        t_before = float(sim.solution.t[-1])
        try:
            sim.step(dt, inputs={"I": current, "T_amb": ambient_k})
        except pybamm.SolverError as error:
            # The cut-off event sat at the step's start: the cell is at
            # (or past) the voltage window already.
            raise VoltageLimitError(
                f"battery left the parameter set's voltage window "
                f"(2.0-3.6 V) at soc {self._soc:.4f}: {error}"
            ) from error
        advanced = float(sim.solution.t[-1]) - t_before
        if advanced < dt * (1.0 - 1e-6):
            # The solver stopped on a voltage cut-off event inside the
            # step. Advancing the clock anyway would desynchronise the
            # runner; the honest failure is a loud error.
            raise VoltageLimitError(
                f"battery terminal voltage hit the parameter set's "
                f"cut-off within {advanced:.3g} s of a {dt:.3g} s step "
                f"(soc {self._soc:.4f}, current {current:.4g} A); the run "
                f"cannot continue past the 2.0-3.6 V window"
            )

        # Coulomb counting is exact for the SPM's 100% coulombic
        # efficiency: the current is constant across the step.
        self._soc -= current * dt / (3600.0 * self._capacity_ah)
        self._refresh_caches()

    def _refresh_caches(self) -> None:
        """Extract observables from the solution exactly once per step.

        `solution[name]` re-processes the variable over the full solution
        history, which grows each step: sampling it more than once per
        step (or on every state()/outputs() call) makes a run quadratic.
        `last_state` builds each variable from the final solver step
        alone — O(1) per extraction, identical values (verified against
        the full-history entries in the REQ-SBX-10 test suite).
        """
        if self._simulation is None:
            raise RuntimeError("state called before reset")
        last = self._simulation.solution.last_state
        self._state_cache = {
            "soc": self._soc,
            "core_temperature": float(last["Volume-averaged cell temperature [K]"].data[0]),
            "surface_temperature": float(last["Surface temperature [K]"].data[0]),
            "heat_generation_w": float(last["Total heating [W]"].data[0]),
        }
        self._output_cache = {
            "terminal_voltage": float(last["Terminal voltage [V]"].data[0]),
            "surface_temperature": self._state_cache["surface_temperature"],
        }

    def state(self) -> dict[str, float]:
        if not self._state_cache:
            raise RuntimeError("state called before reset")
        return dict(self._state_cache)

    def outputs(self) -> dict[str, float]:
        if not self._output_cache:
            raise RuntimeError("outputs called before reset")
        return dict(self._output_cache)
