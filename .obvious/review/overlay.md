# Review overlay

Architecture and rules: `AGENTS.md`. Skip formatting and lint; `ruff` handles them.

## High-Scrutiny Paths
- `src/statetwin/engine/`, `src/statetwin/margin/`: uncertainty, abstention, unfavourable end of the range
- `src/statetwin/sandbox/`: truth must never reach measurements
- `src/statetwin/twinpacks/`: equations, signs, units, parameter sources
- `acceptance/`, `tests/`: no weakened targets or tests
