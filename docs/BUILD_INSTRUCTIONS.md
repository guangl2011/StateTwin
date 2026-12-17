# Build instructions for Obvious Autobuild

## 1. Your assignment

Build StateTwin in the repository `guangl2011/StateTwin`, from the current starter to a release 1.0 candidate, by completing initiatives I01 to I08. Work in the cloud, run independent tasks in parallel, and continue without waiting except at the stop points in section 5.

The end result is a tested Python package and a read-only service that estimate hidden states of energy equipment, proven in simulation. It is **not** proven on real equipment, and nothing you write may say that it is.

**The repository is the source of truth.** If the uploaded document and the repository differ, follow the repository and report the difference.

## 2. Before the first task

1. Read `AGENTS.md`, `docs/PRODUCT_DESIGN_SPEC.md`, `docs/SANDBOX.md`, `docs/TEST_PLAN.md`, `docs/TEAM_DESIGN.md` and `docs/BACKLOG.md`.
2. Set up the sandbox with Python 3.12: `pip install -e ".[dev]"`. From I03 on, use `pip install -e ".[dev,sandbox]"`.
3. Confirm that these pass on an unchanged `main`:

```bash
ruff check . && ruff format --check .
pytest
python scripts/factory/trace_reqs.py
```

4. Keep the existing `.obvious/`, `.github/`, `AGENTS.md` and `CLAUDE.md`. Do not regenerate or replace them during onboarding.
5. Reply with your plan: the task order, what runs in parallel, and anything unclear. Start I01 after the owner approves the plan.

## 3. How to map the work

| StateTwin | Obvious |
|---|---|
| Whole build | One initiative: "StateTwin 1.0" |
| I01 to I08 | Eight features |
| Each task, such as I03-2 | One executable, one agent, one pull request |
| "Depends on" column | Executable dependencies |
| "Done when" column | Acceptance criteria |

### Order and parallel work

```mermaid
flowchart LR
  I01[I01 Contracts] --> G0{G0}
  G0 --> I02[I02 Sandbox core]
  I02 --> I03[I03 Battery]
  G0 --> F[I04-1 Filter]
  I03 --> I04[I04 Engine and evaluation]
  F --> I04
  I04 --> I05[I05 ThermoPulse]
  I04 --> I06[I06 Service]
  I05 --> G1{G1}
  G1 --> I07[I07 PowerHubX]
  I06 --> I07
  I07 --> I08[I08 UptimeTwin]
```

- Keep at most 5 pull requests open.
- Changes to `contracts/` and `pyproject.toml` go one at a time, because everything depends on them.
- The simulator and the estimator for a device go to **different agents**. Neither reads the other's code.
- Finish ThermoPulse work before PowerHubX, and PowerHubX before UptimeTwin.

## 4. For every task

1. Start a branch from the latest `main`.
2. Write the tests first, marked with their requirement IDs. Confirm that they fail.
3. Build the smallest change that passes.
4. Run the three commands in section 2.
5. Open a pull request with the template filled in.
6. Wait for `ci` and `claude-review`. Fix every must-fix item on the same branch and reply saying how. Claude reviews again after each push.
7. Merge only when both checks are green, protected files have owner approval, and the owner's merge setting allows it.
8. In the same pull request, set the status in `docs/BACKLOG.md` when an initiative starts or finishes.

If a task is too large for one clear pull request (about 600 changed lines without generated files), split it and keep the ID: I04-7a, I04-7b.

## 5. Stop points

Stop the affected work, ask the owner, and continue with anything that does not depend on it.

| Stop | When | What the owner provides |
|---|---|---|
| Plan | Before I01 | Approval of your plan |
| First pull request | After it opens | Sets `OBVIOUS_BOT_LOGIN`. Claude's check fails until then; re-run it afterwards |
| **G0** | I01 done | Acceptance of the contracts |
| D-01 | Before I05-2 | Gas turbine or reciprocating engine |
| **G1** | I05 done | Gate decision after the holdout run. I07 waits for it |
| D-03 | Before I06-6 | Data rights for the park platform |
| D-05 | Before a pack without targets is scored | Targets for that pack |
| D-06 | Before an adapter is called final | The product's interface document |
| **G3, G4** | I07 done, I08 done | Gate decision |
| Review limit | Three "changes needed" verdicts on one pull request | Direction |

Ask by opening a "Decision needed" issue that contains a recommendation.

**If D-01 is still open when I04 is done:** build I05-1, I05-5 and I06-1 to I06-5, then stop.

## 6. Never do these

1. Weaken a target, test, tolerance or check to get a green result. A missed target is a valid result: report it.
2. Share model code or parameters between the simulator and the estimator, apart from nameplate data.
3. Make up physical parameters, data, test results or sources.
4. Publish a number when the engine should abstain.
5. Add any way to send commands to equipment.
6. Put credentials, customer data, site addresses or company documents in this public repository.
7. Build fuel cell or heat pipe packs, dashboards, neural networks, or anything else not in I01 to I08.
8. Read, print or guess the holdout seed, or tune against holdout results.
9. Describe simulation results as real-world accuracy.

## 7. If something goes wrong

| Problem | Do this |
|---|---|
| A target is missed | Check the test, then the model. Then simplify, or narrow the tested range and report it. Never change the target |
| A state cannot be determined from the sensors | Widen the range or stop publishing that state. Record it in the model card |
| PyBaMM does not install or is too slow | Try a simpler PyBaMM model, then ask. Do not replace it with the estimator's equations |
| No suitable public source for a check | Say so in the pull request, use an analytical check, and list the gap in the model card |
| `main` is red | Fix it before anything else |
| The spec contradicts itself | Open a "Decision needed" issue. Do not choose silently |

## 8. Progress reporting

At the end of each initiative, post in the Obvious project:

- tasks finished, with pull request links
- output of `trace_reqs.py`
- targets met and missed, with numbers
- assumptions made and known weaknesses
- what is waiting for the owner

Claude writes its own review every Monday and at each gate. Work the owner approves from it is added to the matching initiative and takes priority over new features.

## 9. The build is complete when

1. All tasks in I01 to I08 are merged, except those waiting for real data (I06-6, I06-7).
2. `trace_reqs.py` lists no missing requirement except `REQ-CON-07` (an approval rule) and `REQ-SBX-11` (waits for the test bench).
3. Every pack with owner-approved targets has passed or has a reported miss on the holdout set.
4. The same battery pack version runs in both reference systems without code changes.
5. The package and the container build from a tagged commit, and the service starts and answers.
6. Every pack has a model card that states evidence level E1 or E2 and its known weaknesses.
7. The owner has decided G1 and G3. G2 and G4 stay open until real data and product integration exist.
