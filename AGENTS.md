# Rules for every agent in this repository

StateTwin estimates hidden states of energy equipment (temperature, available power, distance to a limit) with a stated uncertainty. Mistakes here can lead a product to run equipment too hard, so an honest "I don't know" is better than a confident wrong number.

## Read before working
1. Your task in `docs/initiatives/`
2. The requirements it names in `docs/PRODUCT_DESIGN_SPEC.md`
3. `docs/SANDBOX.md` if you touch simulation; `docs/TEST_PLAN.md` if you write tests
4. `docs/TEAM_DESIGN.md` for roles and handoffs

## Commands
```bash
pip install -e ".[dev]"
ruff check . && ruff format --check .
pytest
python scripts/factory/trace_reqs.py
```

## Hard rules
1. **One task, one pull request.** Name the task and requirement IDs.
2. **Write the failing test first**, marked with `@pytest.mark.req("REQ-...")`.
3. **Never weaken a check to make it pass.** This covers targets, tests, tolerances, architecture rules and CI. If a check looks wrong, open a "Decision needed" issue.
4. **Keep the simulator and the estimator apart.** No shared model code. The engine never sees truth.
5. **Never invent data.** Every physical parameter needs a source. Mark assumptions as assumptions.
6. **Abstain instead of guessing.** Never return an old or default value as if it were an estimate.
7. **SI units inside the code.**
8. **Read-only towards equipment.** No commands, no setpoints.
9. **No secrets, customer data, park platform code or company documents** in this repository. It is public, including issues, pull requests and logs.
10. **New dependencies need owner approval.** State the licence.
11. **Simulation results are evidence level E1.** Never describe them as real-world accuracy.

## Protected files
`.github/CODEOWNERS` lists files that need owner approval. Propose changes to them in a separate pull request.

## When blocked
Open a "Decision needed" issue with the question, the options and your recommendation, then continue with another task.

## Style
Python 3.12, type hints on public functions, small modules. Comments explain why, not what. Prefer the simplest method that meets the target.
