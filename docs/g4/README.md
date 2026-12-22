# Gate G4 evidence (I08-6)

Gate G4 is decided by the owner from this package: the gate question's
own adapter evidence, the per-gate holdout records, the motor and chiller
packs' target gates, and all six packs' model cards and known weaknesses —
plus the release 1.0 candidate's requirement coverage, which the same
package states.

## What is checked in here

- `G4_EVIDENCE.md` — the assembled evidence package. **It is generated,
  not hand-written**: the model-card sections are built live from the
  pack code at assembly time, and the scored-run verdicts are quoted
  from the gate packages (docs/g1/, docs/g3/), never recomputed.

## How it is regenerated

```bash
python -c "from statetwin.evaluation.g4_evidence import assemble_g4_evidence; \
print(assemble_g4_evidence(out_dir='docs/g4'))"
```

The assembler takes no holdout output: G4 is not a coverage gate, and
the scored runs' per-pack tables live in the G1 and G3 packages, which
the document quotes instead of reproducing.

## Seed rules (SANDBOX.md section 7)

- The scored holdout runs behind section 2 of the package ran with
  **secret seeds** the builders never see; no seed appears in this
  package — not as a value, not as an assignment.
- The G1 and G3 packages' own READMEs record those runs' provenance and
  supersession history; this package carries it by reference.

## What the reviewer reads in the package

- **Section 1** answers the gate question itself: the UptimeTwin
  adapter's read-only, stateless design (REQ-ADP-01, 02), proven by
  tests — not by a holdout run.
- **Section 2** quotes each scored pack's gate verdict from its own
  gate package: G1's owner decision (2026-12-19) and G3's scored
  noise-injected run. MISS rows are reported as found in those
  packages, never tuned away (BUILD_INSTRUCTIONS section 6, rule 1).
- **Section 3** states the motor and chiller packs' owner-approved
  target gates (D-07, D-08) as what they are — suite-enforced physics
  tests against the live metrics file, not holdout scores — and keeps
  every LEAST CERTAIN flag visible with the BESS precedent for settling
  them at scoring.
- **Sections 4–5** carry all six packs' model cards (evidence level E1
  and known weaknesses included, built live from the pack code) and the
  release's requirement-coverage record — the done condition of
  BUILD_INSTRUCTIONS section 9, item 2.
- **Sections 6–7** state what the release 1.0 candidate is and what G4
  does not close: G2 waits for real battery data, and the product
  integration itself stays open until UptimeTwin runs it in production.
