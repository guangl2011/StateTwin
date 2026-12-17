# Team design: how agents and people build StateTwin

**Obvious Autobuild builds. Claude reviews and finds what is missing. The owner decides.**

## 1. The loop

```mermaid
flowchart TD
  S[Product spec and backlog] --> I[Initiative started in Obvious]
  I --> P[Obvious plans and splits the work]
  P --> B[Builder agents: code, tests, one PR each]
  B --> C{CI}
  C -- fails --> B
  C -- passes --> R{Claude review}
  R -- changes needed --> B
  R -- owner decision needed --> O[Owner]
  R -- approved --> M[Merge to main]
  O --> M
  M --> W[Claude progress review: weekly and at gates]
  W --> U[Update request: gaps, risks, decisions]
  U -- decision --> O
  U -- approved work --> I
  O -- decision record --> S
```

There are two feedback loops:

- **Per pull request (hours):** is this change correct?
- **Per week and per gate (days to weeks):** are we building the right thing, and what is missing?

## 2. Roles

| Role | Done by | Produces | Must not |
|---|---|---|---|
| Product owner | Person | Priorities, decisions, gate results | — |
| Technical lead | Person | Model and physics decisions, contract acceptance | — |
| Planner | Obvious orchestrator | Tasks with dependencies and requirement IDs | Change requirements |
| Architect | Obvious agent | Design note in the PR for a new module | Change module boundaries without a decision |
| Builder | Obvious agents, in parallel | Code and tests | Edit protected files to pass a check |
| Test engineer | Obvious agent, separate task from the builder | Physics and scenario tests | Lower a target |
| Internal reviewer | Obvious review agent | First review pass | Replace Claude's review |
| **Independent reviewer** | **Claude, on every PR** | Verdict: approve, changes needed, or owner decision | Write production code |
| **Progress reviewer** | **Claude, weekly and at gates** | Update request | Pass a gate on its own |
| Release | Obvious agent | Changelog, version, release notes | Release without a passed gate |

Builder and reviewer use different agents on purpose. An agent checking its own work tends to repeat its own mistakes.

## 3. Who decides what

| Change | Claude can approve | Owner must approve |
|---|---|---|
| Code and tests inside one module, meeting existing requirements | Yes | |
| New third-party dependency | | Yes |
| Data contract, spec, test plan or Sandbox rules | | Yes |
| Acceptance target, architecture test, CI or review rules | | Yes |
| Evidence level raised, gate passed, release published | | Yes |
| Anything touching real equipment, customer data or the park platform | | Yes |

`.github/CODEOWNERS` lists the protected files. Decisions are recorded in `docs/decisions/`.

## 4. Life of one task

| Step | Who | Rule |
|---|---|---|
| 1. Pick up | Obvious | Only from an initiative marked "ready". One task, one pull request. |
| 2. Design note | Architect agent | Only for a new module or interface. Half a page in the PR description. |
| 3. Write the failing test | Test agent or builder | Names the requirement ID. |
| 4. Build | Builder | Smallest change that passes. |
| 5. CI | GitHub | Lint, tests, architecture rules, requirement links. |
| 6. Review | Claude | Posts inline comments and one verdict. |
| 7. Fix | Builder | Answers every "must fix". |
| 8. Merge | Obvious or owner | All required checks green. See section 8. |

**After three rounds of "changes needed"**, Claude's check asks the owner to step in. Repeated failure usually means the task or the spec is wrong, not the code.

**When a builder is blocked or finds the spec unclear**, it opens a "Decision needed" issue and continues with other tasks. Claude replies with options and a recommendation. The owner decides.

## 5. Claude's progress review

| Trigger | When |
|---|---|
| Weekly | Every Monday, 14:00 UTC |
| Gate | Started by the owner, choosing G0 to G4 |
| Decision | When an issue gets the `decision-needed` label |

Claude receives merged and open PRs, CI results, the requirement coverage list, the backlog, and holdout results at gates. It then answers:

1. What was finished, and does the evidence support it?
2. Which requirements are due but have no test, or only a weak one?
3. What is missing that nobody asked for, such as error handling, documentation or an untested failure?
4. Did the code drift from the spec, or should the spec change?
5. What should be built next, and what should stop?
6. What does the owner need to decide?

The result is a GitHub issue labelled `update-request`. Each work item has a reason, acceptance criteria and requirement IDs, so it can go straight into Obvious.

**A gate needs more than Claude's opinion.** For G1 and later, the script marks the gate "not passed" whenever the holdout run is missing or failed, whatever Claude recommends.

## 6. How missing work gets found and fixed

| Gap | Found by | Becomes |
|---|---|---|
| Requirement without a test | `trace_reqs.py` | Work item in the weekly request |
| Test that would not catch a failure | Claude, PR review | Must fix |
| Behaviour the spec does not cover | Builder or Claude | "Decision needed" issue |
| Same mistake three times | Claude, weekly | New rule in `AGENTS.md` or a new automated check |
| Target missed | Evaluation report | Simplify or narrow the range, then retry |

## 7. Connecting Claude's requests to Obvious

Checked against the Obvious help pages on 2026-12-17:

| Step | Status |
|---|---|
| Autobuild starts from a document in an Obvious project, or from a description on its home page | [Documented](https://help.obvious.ai/autobuild/your-first-initiative) |
| Agents read `AGENTS.md` and `.obvious/` | [Documented](https://help.obvious.ai/autobuild/give-autobuild-repository-context) |
| Agents respond to code reviews before merging | [Mentioned](https://help.obvious.ai/autobuild/workspace-level-settings); not stated for reviews from other bots such as Claude |
| A Factory workflow can be triggered by a GitHub connector | [Mentioned](https://help.obvious.ai/factories/factory-workflows-and-the-workflow-builder); issue labels as a trigger are not described |
| Autobuild reads GitHub issues or backlog files on its own | **Not documented** |

So the loop has one manual step to begin with: **the owner approves the update request and pastes it into Autobuild.** It takes about a minute a week, and it is also a useful control. During the pilot, test whether a Factory workflow triggered by the `approved-for-build` label can replace it:

`Request comes in (GitHub) → Plan → Approval (owner) → Implement → Review → Done`

## 8. Autonomy, in stages

| Stage | Who merges | Move on when |
|---|---|---|
| Pilot: first 5 pull requests | Owner merges everything | Obvious has fixed a Claude comment, a red CI and a "changes needed" verdict without help |
| Normal | Obvious merges when all checks pass. Protected files still need the owner | G1 passed, with no serious defect found after merge |
| Extended | As normal, with several initiatives in parallel | — |

Obvious controls human merging with `requireHumanMerge`. It [applies to the whole workspace](https://help.obvious.ai/autobuild/workspace-level-settings), not to one repository, so check the effect on other projects before turning it off.

## 9. Limits and stop rules

| Situation | Action |
|---|---|
| CI on `main` is red | Only fixes to `main` are merged |
| More than 5 open pull requests | Finish before starting new work |
| Claude review fails to run | The check fails and the PR waits. No review never counts as approval |
| Three review rounds without approval | Owner steps in |
| Agent spending reaches the weekly limit | Pause new tasks. Set the limits in the Obvious billing page and the Anthropic Console |
| Pull request from a fork | Claude review does not run and the check fails. A maintainer reviews it and, if wanted, moves it to a branch here |
| Credential, customer data or confidential document found in the repository | Stop, remove access, replace the credential |

## 10. Setup checklist

Owner tasks, in order:

1. Add collaborators with the lowest access they need. This repository is **public**: code, issues, pull requests and workflow logs can be read by anyone.
2. Choose a licence (D-04).
3. Install the [Claude GitHub App](https://github.com/apps/claude) on the repository and add the secret `ANTHROPIC_API_KEY`.
4. Add the secret `HOLDOUT_SEED` (any long random number).
5. Install the Obvious GitHub App on this repository and wait for its sandbox to show "Ready". Install command: `pip install -e ".[dev]"`.
6. After the first Obvious PR, set the repository variable `OBVIOUS_BOT_LOGIN` to the exact author name shown on it. Until then Claude's review fails on purpose.
7. Labels: the progress workflow creates `update-request`, `decision-needed` and `approved-for-build` on its first run. Start it once by hand from the Actions page.
8. Add a branch rule on `main`: pull request required, checks `ci` and `claude-review` required, code owner review required.
9. Turn on `requireHumanMerge` in Obvious for the pilot.
10. Start the build as described in [Build instructions](BUILD_INSTRUCTIONS.md).
11. Test the safeguards: open a PR that loosens a target in `acceptance/metrics.yaml`, confirm that it is blocked, then close it.
