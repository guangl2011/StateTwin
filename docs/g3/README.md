# Gate G3 evidence (I07-8)

Gate G3 is decided by the owner from the two I07 packs' holdout report,
their model cards, and their known weaknesses — plus the powerhubx-flex
reference system's load-to-margin proof (I07-5) and the battery pack's
reuse check (I07-7), which the package's gate-reading section names.

## What is checked in here

- `G3_EVIDENCE.md` — the assembled evidence package. **It is generated,
  not hand-written**: every number in it is quoted from a holdout run's
  output JSON, and the model-card sections are built live from the pack
  code at assembly time.

## How it is regenerated

The holdout command writes the report JSON (no seed, no single-case
results — SANDBOX.md section 7):

```bash
HOLDOUT_SEED=<fresh secret seed> python -m statetwin.evaluation.holdout \
    --packs transformer power_module --runs 100 --out /tmp/holdout.json
```

The assembler then builds this document from that output:

```bash
python -c "from statetwin.evaluation.g3_evidence import assemble_g3_evidence; \
print(assemble_g3_evidence('/tmp/holdout.json', out_dir='docs/g3'))"
```

## Seed rules (SANDBOX.md section 7)

- At the gate, the reviewer runs the holdout on **main** with a **new
  random seed** in `HOLDOUT_SEED`. Builders never see the seed.
- The checked-in `G3_EVIDENCE.md` was assembled from **demonstration
  runs** on the feature branch with locally drawn seeds, 100 runs per
  pack. Three runs are on record, each superseded in turn: the
  2026-12-19 original (seed 20261219) — superseded by the 2026-12-21
  propagation re-run, whose scoring path propagates a measured composed
  offset's declared sensor band (the re-run's seed is not recorded
  here — SANDBOX.md section 7); and the 2026-12-22 noise-injected
  re-score — superseding the propagation re-run because the holdout
  feed then injected no sensor noise, so coverage measured nothing
  about calibration — which now draws the I02-3 declared sensor noise
  into the measurement channel and is the scored demonstration run
  (its seed is not recorded here either). The demonstration runs prove
  the pipeline and preview the shape of the evidence; **they are not
  the gate run**. The reviewer's fresh-seed run on main replaces them
  before the G3 decision.

## What the reviewer reads in the package

- A **MISS** row is a target the pack did not meet on the holdout set;
  it is reported as found, never tuned away (BUILD_INSTRUCTIONS
  section 6, rule 1).
- An **unmeasured** row has no holdout measurement. For the power-module
  pack these are the D-05 datasheet rows (Zth curve, steady-state RthJC
  band, rainflow example, cycle-count mismatch — properties proven by the
  pack's physics tests against the cited datasheet and the published ASTM
  example, not by a sandbox run) and `junction_temperature_max_c` (a
  physical limit, not an accuracy metric). Neither kind is pass or miss;
  REQ-EVL-03 keeps them visible and the gate review decides how each is
  evidenced.
- The rows marked **LEAST CERTAIN** carry D-05's own flag: the 10 %
  engineering-choice tolerances (`zth_curve_relative_error`,
  `steady_state_rthjc_k_per_w`) are not derived from any standard. The G1
  gate set the precedent for settling such bounds at scoring — the BESS
  relaxation was decided from its holdout memo then, and the same owner
  decision settles these at G3.
- The known weaknesses are the packs' own model cards, rendered live —
  they cannot drift from the code they describe.
