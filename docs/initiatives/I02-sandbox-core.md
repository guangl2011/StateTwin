# I02: Sandbox core

**Goal:** A repeatable simulator that produces realistic measurements and keeps the truth apart.
**Status:** Ready. **Target:** 2027-01-31. **Depends on:** I01.
**Read first:** `docs/SANDBOX.md`.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I02-1 | Plant interface and fixed-step runner with seeds | I01 | REQ-SBX-01: two runs with one seed are identical |
| I02-2 | Recorder with separate truth and measurement files | I02-1 | REQ-SBX-02: a test tries to reach truth through the data source and fails |
| I02-3 | Sensor models | I02-1 | REQ-SBX-04: each effect is tested alone, against its stated statistics |
| I02-4 | Fault schedule | I02-3 | REQ-SBX-05: each fault starts and stops on time |
| I02-5 | Load profiles: checkpoint, pulse, job start and stop, daily inference, demand peak | I02-1 | Energy and peak of each profile match its definition |
| I02-6 | YAML topology and scenario loader, with validation | I02-1 | REQ-SBX-06: a new topology of existing plants runs with no code |
| I02-7 | Random plant variation | I02-1 | REQ-SBX-03: the drawn values are written to the truth file |
| I02-8 | Step interface for an external controller | I02-2 | REQ-SBX-07: a sample controller sees measurements only |
| I02-9 | System power balance check | I02-6 | REQ-SBX-08 |

Use the simple heated mass from I01-4 as the test plant.
**Not included:** battery or generator plants, FMU export, user interface.
