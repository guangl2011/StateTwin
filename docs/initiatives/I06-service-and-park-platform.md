# I06: Service and park platform

**Goal:** Make results available to products, and prepare the connection to the existing park platform.
**Status:** Ready after I04, except I06-6 and I06-7, which need decision D-03.
**Target:** 2027-06-30. **Gate:** G2.

| Task | Build | Depends on | Done when |
|---|---|---|---|
| I06-1 | Read-only REST service with the endpoints in spec section 5.6 | I04 | REQ-SVC-01: a test lists every route and finds only read operations |
| I06-2 | Authentication, configuration and logging | I06-1 | REQ-SVC-02, REQ-SRC-03: no credential appears in logs or error messages |
| I06-3 | OpenAPI file with a CI check | I06-1 | REQ-SVC-03 |
| I06-4 | Park platform connector with a mock platform: history, live readings, virtual points | I01-5 | REQ-SRC-02; the mock rejects any write except virtual points |
| I06-5 | Behaviour when data stops, arrives late or returns | I06-1, I06-4 | REQ-SVC-04 |
| I06-6 | Replay of real battery history, with a report | D-03, I06-4 | First report on real data. Errors only on measured quantities (E3) |
| I06-7 | Live connection to the real platform | D-03, I06-6 | The platform shows state, range and margin |
| I06-8 | Python package, container image and release workflow | I06-1 | REQ-REL-01, 02: a tagged test build produces both |

I06-8 changes protected workflow files, so the owner approves it.
**Rule:** real platform data, addresses and credentials never enter this public repository. I06-6 and I06-7 run in the owner's environment, and only approved summary results are published.
**Not included:** dashboards, data collection, writing to equipment.
