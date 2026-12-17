# I04: Estimation, margin and evaluation

**Goal:** Turn measurements into estimates and headroom, then score them honestly.
**Status:** Ready. **Target:** 2027-02-28. **Depends on:** I01, I02, I03.
**Read first:** spec sections 5.3 to 5.5, `docs/TEST_PLAN.md`.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I04-1 | Unscented Kalman filter that works with any pack | I01-4 | REQ-ENG-01; on a linear system it equals the exact Kalman filter |
| I04-2 | Input quality, late and out-of-order data | I04-1 | REQ-ENG-05 |
| I04-3 | Validity: in domain, extrapolated, abstain | I04-1 | REQ-ENG-03, 04: one test per reason |
| I04-4 | Sensor fault detection | I04-2 | REQ-ENG-06: detection delay and false alarm rate are reported |
| I04-5 | Forecast for an assumed load | I04-1 | Ranges grow with time; tested against the simulated truth |
| I04-6 | Save and restore; repeatability; speed | I04-1 | REQ-ENG-07, 08, 10 |
| I04-7 | Margin engine | I04-5 | REQ-MAR-01 to 05 |
| I04-8 | Parameter updates with approval hold | I04-1 | REQ-ENG-09: an update that increases headroom has no effect until approved |
| I04-9 | Scoring and reports | I04-3 | REQ-EVL-01, 02, 04, 05 |
| I04-10 | Three-case product value comparison | I04-7, I04-9 | REQ-EVL-06 |
| I04-11 | `evaluation/holdout.py` (interface below) | I04-9 | REQ-ENG-02 can be scored; output contains no seed or single case |

**Holdout interface**, used by the gate workflow:

```bash
python -m statetwin.evaluation.holdout --packs bess --runs 100 --out .factory/holdout.json
```

`--packs all` runs every pack that has targets and code. It reads the seed from `HOLDOUT_SEED`. The output holds `{"status": "pass" | "fail", "packs": {...}}`, where `status` comes only from `acceptance/metrics.yaml`.

**Expected difficulty:** LFP voltage is nearly flat in mid-range, so state of charge may drift there. A wide range is the correct answer. A narrow wrong one is a defect.
**Not included:** neural networks, particle filters, REST service.
