# StateTwin

Estimates what sensors cannot see inside energy equipment: hidden temperatures, available power and distance to safe limits, each with a stated uncertainty. One shared module for ThermoPulse, PowerHubX and UptimeTwin.

**Status:** foundation only. No device model has been built yet.

| Start here | For |
|---|---|
| [Product design spec](docs/PRODUCT_DESIGN_SPEC.md) | What is built and every requirement |
| [Sandbox design](docs/SANDBOX.md) | The simulated test environment |
| [Test plan](docs/TEST_PLAN.md) | Test stages, targets and gates |
| [Team design](docs/TEAM_DESIGN.md) | How agents and people work together, and the setup checklist |
| [Build instructions](docs/BUILD_INSTRUCTIONS.md) | How Obvious runs the full build |
| [Backlog](docs/BACKLOG.md) | What is ready to build |
| [AGENTS.md](AGENTS.md) | Rules for every agent |

```bash
pip install -e ".[dev]"
pytest
python scripts/factory/trace_reqs.py
```
