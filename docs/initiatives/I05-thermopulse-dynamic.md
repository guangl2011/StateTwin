# I05: Generator pack and ThermoPulse reference system

**Goal:** Run generator, battery and GPU load together, and pass gate G1.
**Status:** Blocked by decision D-01 (gas turbine or reciprocating engine). Only I05-1 and I05-5 may start earlier.
**Target:** 2027-03-31. **Depends on:** I04.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I05-1 | Electrical bus connecting generator, battery and load | I04 | REQ-SBX-08 with two sources |
| I05-2 | Simulated generator of the chosen type | D-01 | REQ-SBX-10: matches cited steady-state and load-step data |
| I05-3 | Generator pack: published states, limits, parameters | D-01 | REQ-PCK-01 to 06, REQ-GEN-01 to 03 |
| I05-4 | `thermopulse-dynamic` reference system and scenarios | I05-1, I05-2 | Runs from load to margin for both devices |
| I05-5 | ThermoPulse adapter with fallback | I04 | REQ-ADP-01, 02 |
| I05-6 | Reuse check | I05-4 | REQ-BES-04: battery pack files are unchanged |
| I05-7 | G1 evidence package | All | Holdout report, model cards, known weaknesses |

If a reciprocating engine is chosen, surge margin does not apply. The owner must add engine targets to `acceptance/metrics.yaml` first.
**If the generator misses its targets,** G1 can pass for the battery only, and the generator result is labelled preliminary.
