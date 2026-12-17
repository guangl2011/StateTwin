# I03: Battery pack and simulated battery

**Goal:** The first real device, as two independent models: one to simulate, one to estimate.
**Status:** Ready. **Target:** 2027-02-14. **Depends on:** I01, I02.
**Read first:** spec section 5.1 "Battery pack", `docs/SANDBOX.md` sections 1 and 4.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I03-1 | Simulated battery with PyBaMM, plus a core-to-surface node | I02 | REQ-SBX-10: voltage curves match a cited published LFP data set or parameter paper |
| I03-2 | Estimator model: equivalent circuit, two thermal nodes | I01-4 | Matches the analytical constant-current solution; REQ-PCK-05 energy balance |
| I03-3 | Parameters with uncertainty and source | I03-2 | REQ-PCK-02: an entry without a source fails validation |
| I03-4 | Which states can be determined from voltage and surface temperature | I03-2 | REQ-PCK-03: a report showing the weak regions, such as the flat part of the LFP voltage curve |
| I03-5 | Available charge and discharge power | I03-2 | REQ-BES-01, 02: power falls as limits get closer, for each limit alone |
| I03-6 | Cell to module scaling with spread | I03-2 | REQ-BES-03 |
| I03-7 | `battery-only` reference system; development and regression scenarios | I03-1 | REQ-SBX-09: one simulated hour in under 60 s |
| I03-8 | Model card | I03-4 | REQ-PCK-06 |

**Rule:** I03-1 and I03-2 are built by different agents. They share only the nameplate data.
**Check licences** before adding any data set, and record them in the model card.
**Not included:** ageing estimation, other battery chemistries.
