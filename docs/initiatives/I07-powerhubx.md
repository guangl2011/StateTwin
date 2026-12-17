# I07: PowerHubX packs and adapter

**Goal:** Prove that a second product uses the same module without rebuilding it.
**Status:** Ready after gate G1. **Target:** 2027-10-31. **Gate:** G3.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I07-1 | Simulated transformer (multi-node) | G1 | REQ-SBX-10: matches a cited worked example |
| I07-2 | Transformer pack | G1 | REQ-TRF-01 to 03, REQ-PCK-01 to 06 |
| I07-3 | Simulated power module | G1 | REQ-SBX-10: matches cited datasheet curves |
| I07-4 | Power module pack | G1 | REQ-PWM-01 to 03, REQ-PCK-01 to 06 |
| I07-5 | `powerhubx-flex` reference system and scenarios | I07-1, I07-3 | REQ-SBX-08; runs from load to margin for all devices |
| I07-6 | HubOS adapter: planning and operation | I06-1 | REQ-ADP-01, 02, against a proposed interface (D-06) |
| I07-7 | Reuse check | I07-5 | REQ-BES-04: the battery pack version used in I05 runs unchanged |
| I07-8 | G3 evidence package | All | Holdout report, model cards, known weaknesses |

Different agents build I07-1 and I07-2, and likewise I07-3 and I07-4.
**If the battery pack or the engine has to change for I07-7,** stop new features and ask the owner. It means the interface is wrong.
**Not included:** dispatch, billing, grid connection logic.
