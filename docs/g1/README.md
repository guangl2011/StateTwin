# Gate G1 evidence (I05-7)

Gate G1 is decided by the owner from a holdout report, the two packs'
model cards, and their known weaknesses (docs/TEST_PLAN.md section 5).

## What is checked in here

- `G1_EVIDENCE.md` — the assembled evidence package. **It is generated,
  not hand-written**: every number in it is quoted from a holdout run's
  output JSON, and the model-card sections are built live from the pack
  code at assembly time.

## How it is regenerated

The holdout command writes the report JSON (no seed, no single-case
results — SANDBOX.md section 7):

```bash
HOLDOUT_SEED=<fresh secret seed> python -m statetwin.evaluation.holdout \
    --packs all --runs 100 --out /tmp/holdout.json
```

The assembler then builds this document from that output:

```bash
python -c "from statetwin.evaluation.g1_evidence import assemble_g1_evidence; \
print(assemble_g1_evidence('/tmp/holdout.json', out_dir='docs/g1'))"
```

## Seed rules (SANDBOX.md section 7)

- At the gate, the reviewer runs the holdout on **main** with a **new
  random seed** in `HOLDOUT_SEED`. Builders never see the seed.
- The checked-in `G1_EVIDENCE.md` was assembled from a **demonstration
  run** on the feature branch with a locally drawn seed (20261218,
  100 runs per pack). It proves the pipeline and previews the shape of
  the evidence; **it is not the gate run**. The reviewer's fresh-seed
  run on main replaces it before the G1 decision.

## What the reviewer reads in the package

- A **MISS** row is a target the pack did not meet on the holdout set;
  it is reported as found, never tuned away (BUILD_INSTRUCTIONS
  section 6, rule 1).
- An **unmeasured** row has no target in `acceptance/metrics.yaml` for
  that output (for example the ISO 8528-5 plant-class limits, which
  measure the genset's voltage and frequency behaviour, not an
  estimator output). It is neither pass nor miss; REQ-EVL-03 keeps it
  visible and the gate review decides how it is evidenced.
- The known weaknesses are the packs' own model cards, rendered live —
  they cannot drift from the code they describe.


## Gate decision (2026-12-19)

The owner ran the fresh-seed 100-run holdout on **main** on 2026-12-19:
**both packs met the approved targets in `acceptance/metrics.yaml`, and
gate G1 is decided as PASSED.**

- The checked-in `G1_EVIDENCE.md` is still the demonstration-run
  package. Its results — including the `fail` verdicts — stand as
  demonstration only and are not the gate result.
- The packs' provisional status is lifted as of the gate decision.
  `acceptance/metrics.yaml` is unchanged (owner-approved as-is), so its
  `status: provisional` marker remains in the file and is superseded by
  the gate decision; `G1_EVIDENCE.md` records this in its gate outcome
  section.
- The "provisional" wording in the packs' model-card known weaknesses
  is the historical record of the original pre-G1 targets, not a
  current status claim.
