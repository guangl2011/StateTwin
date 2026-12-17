# Test plan

## 1. Test stages

| Stage | Environment | Evidence | Who runs it |
|---|---|---|---|
| T1 | Sandbox | E1 | Agent factory, on every change |
| T2 | Public experimental data | E2 | Agent factory, after the data licence is checked |
| T3 | Park platform history and live data | E3 | Technical lead with the factory, after data rights are confirmed |
| T4 | Laboratory bench | E4 | Separate project with its own plan and budget |
| T5 | Product field use | E5 | Product teams |

Until a device reaches E4, its estimates must not be used to relax limits on real equipment.

## 2. Test types

| Type | Location | What it covers | When |
|---|---|---|---|
| Unit | `tests/unit/` | Functions, validation, edge cases | Every pull request |
| Physics | `tests/physics/` | Energy balance, known solutions, limits, direction of effects | Every pull request |
| Contract | `tests/contract/` | Schemas, units, pack interface (the same suite runs on every pack) | Every pull request |
| Architecture | `tests/architecture/` | Import rules, no truth leak, no write path | Every pull request |
| Scenario | `tests/scenario/` | Regression scenario set from load to margin | Every pull request, under 10 minutes |
| Performance | `tests/performance/` | Update time, simulation speed | Weekly and at gates |
| Holdout | `evaluation/holdout.py` | Unseen scenarios | Gates only, on `main` |

Physics tests compare against something independent: an analytical solution, a published curve or a conservation law. A test that only compares the model with its own earlier output is a regression test and is labelled as one.

## 3. Linking tests to requirements

Each test names the requirement it proves:

```python
@pytest.mark.req("REQ-CON-01")
def test_estimate_rejects_value_outside_interval(): ...
```

`python scripts/factory/trace_reqs.py` reports every requirement as covered or missing. CI fails if a test names a requirement that does not exist. Missing coverage does not fail CI, because later increments are not built yet. It goes into the weekly review instead, where gaps become update requests.

A marker shows that a test exists, not that it is good. The Claude reviewer checks whether the test would really fail if the requirement were broken.

## 4. Acceptance targets

The values are in [`acceptance/metrics.yaml`](../acceptance/metrics.yaml). Only the owner can change them. They are provisional until gate G1.

| Measure | Target |
|---|---|
| Battery core temperature error (RMSE) | ≤ 2 K |
| Battery state of charge error (RMSE) | ≤ 3 percentage points |
| Transformer hot-spot error (RMSE) | ≤ 3 K |
| Turbine surge margin error (RMSE) | ≤ 3 percentage points |
| 90% range contains the truth | 85%–95% of the time |
| Out-of-range conditions marked `extrapolated` or `abstain` | ≥ 95% |
| Abstaining in normal conditions | ≤ 5% |
| Limit violations compared with a fixed conservative limit | No increase |
| Outputs traceable to model version and data window | 100% |

Scoring rules:

- Score each run separately, then report the median and the worst 10% of runs. Do not pool time steps, because neighbouring steps are not independent.
- Report range width with coverage. A very wide range covers everything and is useless.
- Abstained periods are excluded from error but always reported beside it.
- A gate uses at least 100 holdout runs per pack.

## 5. Gates

| Gate | Passes when |
|---|---|
| G0 | Contracts and pack interface built, tested and accepted by the technical lead and the ThermoPulse team |
| G1 | Battery and generator packs meet targets on the holdout set; ThermoPulse reference system runs from load to margin |
| G2 | First report on real battery data; park platform shows state, range and margin |
| G3 | The same battery pack version runs in ThermoPulse, HubOS and the park platform |
| G4 | UptimeTwin uses StateTwin for physical state and has no separate state model |

Claude prepares the gate report and recommends a result. **The owner decides.** If G1 is missed, simplify the model and narrow the tested range before adding any device.

## 6. Definition of done for a pull request

1. It does one backlog item and names its requirement IDs.
2. Its tests fail without the change and pass with it.
3. CI passes.
4. No threshold, test or architecture rule was weakened to make it pass.
5. Claude's review of the latest commit says "Approved", and the owner has approved if a protected file changed.
6. Documentation changed with the behaviour.
