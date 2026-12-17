"""Equipment faults on a schedule: the four kinds of REQ-SBX-05.

A fault degrades the plant for a scheduled window of steps and is gone
after it. The four kinds of the scenario library (`docs/SANDBOX.md`
section 6) are `ageing`, `reduced_cooling`, `reduced_efficiency` and
`loss_of_one_unit`. Each fault states a `target` — a plant parameter
name for the thermal kinds, a plant input name for efficiency — and a
`magnitude`, the fraction of that target's effect lost at full
degradation. The per-kind mapping onto the heated-mass plant (I01-4)
is a modelling assumption at evidence level E1, not measured data
(AGENTS.md rule 5):

- `reduced_cooling`: the cooling path fouls or a fan slows — the
  cooling conductance `h_a` steps down by `magnitude` for the window.
- `loss_of_one_unit`: one unit of a redundant set drops out — its
  share of the capacity (`c_thermal` here) steps down by `magnitude`.
- `reduced_efficiency`: the heater delivers less of the commanded
  power — the `heating_power` input is scaled down by `magnitude`.
- `ageing`: the target parameter degrades progressively, linearly from
  no degradation at `start_s` to `magnitude` at `end_s`.

Timing contract: a fault is active on exactly the steps that BEGIN
within its window — start_s <= t < end_s, the same half-open windows
the load profiles use. The step beginning at `start_s` is the first
faulted one and the step beginning at `end_s` runs unfaulted, so the
fault's first effect is the sample stamped `start_s + step_s`, and
deactivation lands on the scheduled step exactly. Ageing's ramp is
evaluated at the sample each step produces, so the sample stamped `s`
carries the degradation progressed to `s`. Membership comparison
carries a tolerance of a millionth of a step, so float arithmetic in
the runner's exact clock (`t0 + i * step`, where `i * 0.1` is not
binary-exact) can never shift activation or deactivation by a step.

No residue: when a window ends, every patched parameter is restored to
the exact float captured when the fault activated, before the next
step runs — the plant's dynamics after `end_s` are those of the
unfaulted plant. The state itself keeps the thermal history (a lump
overheated while cooling was reduced does not snap back); that is the
fault's honest effect, not residue. Overlapping faults of
different kinds compose multiplicatively from the plant's own value;
overlapping duplicates (same kind and target) are rejected — two
faults describing one degradation is a scenario error.

Determinism (REQ-SBX-01): `reset` accepts the runner's single seeded
generator, the same seam as the I02-3 sensors
(`schedule.reset(runner.rng)`). The faults here draw nothing — fault
timing is scheduled, not sampled — so runs with one seed are identical.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from statetwin.sandbox.plants.base import Plant

FaultKind = Literal["ageing", "reduced_cooling", "reduced_efficiency", "loss_of_one_unit"]
KINDS: frozenset[str] = frozenset(get_args(FaultKind))
# Kinds that degrade a plant input (scaled before the plant's step);
# every other kind patches a plant parameter.
INPUT_KINDS = frozenset({"reduced_efficiency"})

# Membership tolerance: a millionth of a step — far above the float
# fuzz of `t0 + i * step` (about one part in 10^16) and far below a
# step, so it can never move a boundary across a neighbouring step.
_TOLERANCE_PER_STEP = 1e-6


@dataclass(frozen=True)
class EquipmentFault:
    """One fault window: kind, timing, severity and target.

    `target` is a plant parameter name for the parameter kinds
    (`h_a`, `c_thermal`, ...) or a plant input name for
    `reduced_efficiency` (`heating_power`, ...). `magnitude` is the
    fraction of the target's effect lost at full degradation, in
    (0, 1): a fault that removes an entire parameter (factor zero)
    can drive a model into a division by zero and is out of scope.
    """

    kind: FaultKind
    start_s: float
    end_s: float
    magnitude: float
    target: str

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown fault kind {self.kind!r}; known kinds: {sorted(KINDS)}")
        if self.start_s < 0.0 or not math.isfinite(self.start_s):
            raise ValueError(f"start_s must be a non-negative finite number, got {self.start_s}")
        if self.end_s <= self.start_s or not math.isfinite(self.end_s):
            raise ValueError(
                f"end_s must be a finite number greater than start_s "
                f"({self.start_s}), got {self.end_s}"
            )
        if not (0.0 < self.magnitude < 1.0) or not math.isfinite(self.magnitude):
            raise ValueError(
                f"magnitude must be a finite number strictly between 0 and 1, got {self.magnitude}"
            )
        if not self.target:
            raise ValueError("target must name a plant parameter or input")

    def factor_at(self, t_s: float) -> float:
        """The multiplicative factor the target carries at sample time `t_s`.

        Step kinds hold `1 - magnitude` for the whole window; ageing
        ramps linearly from 1 at `start_s` to `1 - magnitude` at
        `end_s`. The schedule evaluates the factor at the sample each
        step produces (`t + step_s`), so a step's degradation is the
        one in force when its result is observed.
        """
        if self.kind == "ageing":
            progress = (t_s - self.start_s) / (self.end_s - self.start_s)
            progress = min(1.0, max(0.0, progress))
            return 1.0 - self.magnitude * progress
        return 1.0 - self.magnitude


def _parameter_slot(plant: Plant, parameter: str) -> str:
    """Find the attribute of `plant` holding constructor parameter `parameter`.

    Plants keep their parameters in instance attributes named after the
    constructor keyword (`h_a`) or underscored (`_h_a`); the fault needs
    the attribute name to patch and restore. A target the plant does
    not expose is an error at first application, not a silently
    ignored fault.
    """
    for attr in (parameter, f"_{parameter}"):
        value = getattr(plant, attr, None)
        if isinstance(value, float) and math.isfinite(value):
            return attr
    name = getattr(plant, "name", type(plant).__name__)
    raise ValueError(
        f"plant '{name}' exposes no numeric parameter {parameter!r} to fault; "
        f"a fault's target must name a plant parameter"
    )


class FaultSchedule:
    """Applies equipment faults to a plant on a schedule of step windows.

    The runner hands the schedule the step's inputs and the plant just
    before each `plant.step` call; the schedule patches parameter
    attributes for active faults, scales inputs for efficiency faults,
    and restores every patched attribute when its window ends.
    """

    def __init__(self, faults: Sequence[EquipmentFault], *, step_s: float) -> None:
        if not (step_s > 0.0) or not math.isfinite(step_s):
            raise ValueError(f"step_s must be a positive finite number, got {step_s}")
        self._step_s = float(step_s)
        self._reject_overlapping_duplicates(faults)
        # A fixed order keeps the multiplicative composition of
        # overlapping faults independent of how the scenario was
        # written (REQ-SBX-01).
        self._faults: tuple[EquipmentFault, ...] = tuple(
            sorted(faults, key=lambda f: (f.start_s, f.end_s, f.kind, f.target, f.magnitude))
        )
        # Bookkeeping for exact restoration: attribute name -> the
        # plant's own value captured when the first fault patched it.
        self._applied: dict[str, float] = {}
        self._patched_plant: Plant | None = None

    @staticmethod
    def _reject_overlapping_duplicates(faults: Sequence[EquipmentFault]) -> None:
        for i, a in enumerate(faults):
            for b in faults[i + 1 :]:
                if (
                    a.kind == b.kind
                    and a.target == b.target
                    and a.start_s < b.end_s
                    and b.start_s < a.end_s
                ):
                    raise ValueError(
                        f"overlapping duplicate faults: two {a.kind!r} faults on "
                        f"{a.target!r} both cover [{max(a.start_s, b.start_s)}, "
                        f"{min(a.end_s, b.end_s)}); describe one degradation once"
                    )

    @property
    def faults(self) -> tuple[EquipmentFault, ...]:
        """The schedule's faults, in deterministic application order."""
        return self._faults

    def reset(self, rng: object | None = None) -> None:
        """Start of a run: restore anything still applied.

        Accepts the runner's single seeded generator (REQ-SBX-01) — the
        I02-3 sensor seam. The scheduled faults here draw nothing from
        it; a future stochastic fault timing would draw here and stay
        deterministic.
        """
        del rng  # deterministic faults draw nothing; the seam stays
        self._restore_all()

    def before_step(
        self, t_s: float, inputs: Mapping[str, float], plant: Plant
    ) -> Mapping[str, float]:
        """Apply every fault active at step time `t_s`, release the rest.

        Called by the runner just before `plant.step`. Parameter faults
        patch the plant directly; efficiency faults return scaled
        inputs (a fresh mapping, so the caller's is never mutated).
        """
        # A patch bookkeeping left from another run belongs to another
        # plant object: restore it before patching this one.
        if self._patched_plant is not None and plant is not self._patched_plant:
            self._restore_all()

        active = [f for f in self._faults if self._is_active_at(f, t_s)]
        # Factors are evaluated at the sample each step produces: the
        # step [t, t + step_s) is observed at t + step_s.
        sample_s = t_s + self._step_s
        adjusted = inputs
        touched: dict[str, list[EquipmentFault]] = {}
        for fault in active:
            if fault.kind in INPUT_KINDS:
                if adjusted is inputs:
                    adjusted = dict(inputs)
                if fault.target not in adjusted:
                    name = getattr(plant, "name", type(plant).__name__)
                    raise ValueError(
                        f"fault {fault.kind!r} targets input {fault.target!r}, "
                        f"which the plant '{name}' receives no value for at t={t_s}"
                    )
                adjusted[fault.target] = adjusted[fault.target] * fault.factor_at(sample_s)
            else:
                slot = _parameter_slot(plant, fault.target)
                touched.setdefault(slot, []).append(fault)

        # Release windows that ended: restore the plant's own values
        # exactly, so the trajectory rejoins the unfaulted run.
        for slot in list(self._applied):
            if slot not in touched:
                setattr(plant, slot, self._applied.pop(slot))
        # Apply the active parameter faults, every factor measured from
        # the plant's own captured value: order-independent composition.
        for slot, group in touched.items():
            if slot not in self._applied:
                self._applied[slot] = getattr(plant, slot)
            value = self._applied[slot]
            for fault in group:
                value *= fault.factor_at(sample_s)
            setattr(plant, slot, value)
        self._patched_plant = plant
        return adjusted

    def _is_active_at(self, fault: EquipmentFault, t_s: float) -> bool:
        """Half-open window [start_s, end_s), tolerant of float clock fuzz."""
        tolerance = self._step_s * _TOLERANCE_PER_STEP
        return t_s >= fault.start_s - tolerance and t_s < fault.end_s - tolerance

    def _restore_all(self) -> None:
        if self._patched_plant is None:
            return
        for slot, value in self._applied.items():
            setattr(self._patched_plant, slot, value)
        self._applied.clear()
        self._patched_plant = None
