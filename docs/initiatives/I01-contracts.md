# I01: Contracts and foundation

**Goal:** Fix the shared data types and the pack interface, so later work can run in parallel.
**Status:** Ready. **Target:** 2027-01-15. **Gate:** G0.
**Read first:** `AGENTS.md`, product design spec sections 3 to 5.1.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I01-1 | `contracts/` models: `Asset`, `Measurement`, `MeasurementFrame`, `Estimate`, `Forecast`, `Margin`, `Event`, `Limit`, `OperatingDomain`, `PackInfo`, `StateDistribution` | — | REQ-CON-01 to 04 and 06 have tests, including invalid input |
| I01-2 | Allowed units and checks, SI only | I01-1 | REQ-CON-03: kWh, °C and % are rejected with a clear message |
| I01-3 | JSON Schema export to `schemas/`, with a CI check for outdated files | I01-1 | REQ-CON-05: changing a field without exporting fails CI |
| I01-4 | `TwinPack` interface and a reusable contract test suite for packs | I01-1 | REQ-PCK-01 to 04: a small example pack (one heated mass) in `tests/` passes the suite |
| I01-5 | `MeasurementSource` interface and recorded-file source | I01-1 | REQ-SRC-01, REQ-ARC-03: reading a file gives valid frames in time order |
| I01-6 | Acceptance target loader for `acceptance/metrics.yaml` | — | REQ-EVL-03: unknown keys and missing packs raise errors |
| I01-7 | Read-only check: no write method in `sources`, `adapters` or `service` towards equipment | I01-5 | REQ-ARC-04: the test fails when such a method is added |

**Not included:** any device model, filter, REST service.
**Owner decision at the end:** accept the contracts (G0).
