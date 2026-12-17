# Team design: how agents and people build StateTwin

**Obvious Autobuild builds. Claude reviews when the owner asks, and only advises. The owner approves.**

## 1. The loop

```mermaid
flowchart TD
  S[Product spec and backlog] --> I[Initiative started in Obvious]
  I --> P[Obvious plans and splits the work]
  P --> B[Builder agents: code, tests, one PR each]
  B --> C{CI}
  C -- fails --> B
  C -- passes --> O{Owner}
  O -. asks for review .-> R[Claude review: advice only]
  R -. findings .-> O
  O -- changes needed --> B
  O -- approves --> M[Merge to main]
  M --> W[Claude progress review: when the owner asks]
  W --> U[Update request: gaps, risks, decisions]
  U -- decision --> O
  U -- approved work --> I
  O -- decision record --> S
```

There are two feedback loops:

- **Per pull request (hours):** is this change correct?
- **Per progress review and per gate (days to weeks):** are we building the right thing, and what is missing?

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
| **Independent reviewer** | **Claude, when the owner asks** | Findings and advice | Approve, merge or write production code |
| **Progress reviewer** | **Claude, when the owner asks** | Update request (`.md` file) | Approve work or pass a gate |
| Release | Obvious agent | Changelog, version, release notes | Release without a passed gate |

Builder and reviewer use different agents on purpose. An agent checking its own work tends to repeat its own mistakes.

## 3. Who decides what

**Only the owner approves.** Claude has no approval power, and a review is never an approval.

These need an explicit owner decision, not only a merge:

- New third-party dependency
- Data contract, spec, test plan or Sandbox rules
- Acceptance target, architecture test, CI or review rules
- Evidence level raised, gate passed, release published
- Anything touching real equipment, customer data or the park platform

`.github/CODEOWNERS` lists the protected files. Decisions are recorded in `docs/decisions/`.

## 4. Life of one task

| Step | Who | Rule |
|---|---|---|
| 1. Pick up | Obvious | Only from an initiative marked "ready". One task, one pull request. |
| 2. Design note | Architect agent | Only for a new module or interface. Half a page in the PR description. |
| 3. Write the failing test | Test agent or builder | Names the requirement ID. |
| 4. Build | Builder | Smallest change that passes. |
| 5. CI | GitHub | Lint, tests, architecture rules, requirement links. |
| 6. Review | Claude, if the owner asks | Findings go to the owner, who passes them to Obvious. |
| 7. Fix | Builder | Answers every "must fix". |
| 8. Merge | Owner, or Obvious after the owner approves | CI is green. |

**After three rounds of "changes needed"**, stop and ask the owner. Repeated failure usually means the task or the spec is wrong, not the code.

**When a builder is blocked or finds the spec unclear**, it opens a "Decision needed" issue and continues with other tasks. Claude gives options and a recommendation in the next review. The owner decides.

## 5. Claude's progress review

Claude reviews from the owner's Claude Code session. There is no review bot, no API key and no GitHub workflow for it. The owner asks:

| Ask | Claude does |
|---|---|
| "Review" | Reviews the open pull requests and reports findings |
| "Update" | Writes the update request as a `.md` file |
| "Review gate G1" | Checks the gate conditions and recommends a result |

For a progress review Claude reads merged and open pull requests, CI results, the requirement coverage list and the backlog. It then answers:

1. What was finished, and does the evidence support it?
2. Which requirements are due but have no test, or only a weak one?
3. What is missing that nobody asked for, such as error handling, documentation or an untested failure?
4. Did the code drift from the spec, or should the spec change?
5. What should be built next, and what should stop?
6. What does the owner need to decide?

The result is an update request. Each work item has a reason, acceptance criteria and requirement IDs, so it can go straight into Obvious.

**A gate needs more than Claude's opinion.** For G1 and later, the gate is "not passed" whenever the holdout run is missing or failed.

## 6. How missing work gets found and fixed

| Gap | Found by | Becomes |
|---|---|---|
| Requirement without a test | `trace_reqs.py` | Work item in the update request |
| Test that would not catch a failure | Claude, PR review | Must fix |
| Behaviour the spec does not cover | Builder or Claude | "Decision needed" issue |
| Same mistake three times | Claude, progress review | New rule in `AGENTS.md` or a new automated check |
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

So the loop has one manual step to begin with: **the owner approves the update request and pastes it into Autobuild.** It is also a useful control.

## 8. Merging

The owner approves every merge. Only the owner can relax this.

Obvious controls human merging with `requireHumanMerge`. It [applies to the whole workspace](https://help.obvious.ai/autobuild/workspace-level-settings), not to one repository, so check the effect on other projects before turning it off.

## 9. Limits and stop rules

| Situation | Action |
|---|---|
| CI on `main` is red | Only fixes to `main` are merged |
| More than 5 open pull requests | Finish before starting new work |
| Three review rounds with must-fix items | Owner steps in |
| Agent spending reaches the weekly limit | Pause new tasks. Set the limit in the Obvious billing page |
| Pull request from a fork | A maintainer reviews it and, if wanted, moves it to a branch here |
| Credential, customer data or confidential document found in the repository | Stop, remove access, replace the credential |

## 10. Setup checklist

Owner tasks, in order:

1. Add collaborators with the lowest access they need. This repository is **public**: code, issues, pull requests and workflow logs can be read by anyone.
2. Choose a licence (D-04).
3. Install the Obvious GitHub App on this repository and wait for its sandbox to show "Ready". Install command: `pip install -e ".[dev]"`.
4. Turn on `requireHumanMerge` in Obvious, so that merges wait for the owner.
5. Start the build as described in [Build instructions](BUILD_INSTRUCTIONS.md).
