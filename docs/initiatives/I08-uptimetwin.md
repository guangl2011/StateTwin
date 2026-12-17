# I08: Motor and chiller packs, UptimeTwin adapter

**Goal:** Give UptimeTwin physical state estimates, so it needs no state model of its own.
**Status:** Ready after I07. **Target:** from 2027-11. **Gate:** G4.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I08-1 | Simulated motor | I07 | REQ-SBX-10 |
| I08-2 | Motor pack | I07 | REQ-MTR-01, REQ-PCK-01 to 06 |
| I08-3 | Simulated chiller with fouling | I07 | REQ-SBX-10 |
| I08-4 | Chiller pack | I07 | REQ-CHL-01, 02, REQ-PCK-01 to 06 |
| I08-5 | UptimeTwin adapter: states, residuals, sensor health | I08-2, I08-4 | REQ-ADP-01, 02, against a proposed interface (D-06) |
| I08-6 | Final evidence package and release 1.0 candidate | All | REQ-REL-02; requirement list shows no missing item except those waiting for real data |

Public data sets may be used for E2 checks after their licence is recorded.
**Not included:** degradation, failure prediction, maintenance decisions, cold-storage testing.
