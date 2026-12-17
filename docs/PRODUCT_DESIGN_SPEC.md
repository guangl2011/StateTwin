# StateTwin product design spec

| Item | Value |
|---|---|
| Version | 1.0 (2026-12-17), draft until gate G0 |
| Based on | Approved product direction v0.2 |
| Companion documents | [Test plan](TEST_PLAN.md), [Sandbox design](SANDBOX.md), [Team design](TEAM_DESIGN.md) |
| Changes | Requirements change only through a [decision record](decisions/README.md) |

Every requirement has an ID such as `REQ-ENG-03`. Tests name the IDs they prove, and `scripts/factory/trace_reqs.py` lists requirements that have no test.

## 1. Purpose

StateTwin estimates what sensors cannot see inside energy equipment. For each asset it answers three questions:

1. What is the internal state now?
2. What will it be over the next minutes?
3. How far is it from a safe limit?

Every answer carries an uncertainty range. When StateTwin has no sound basis for an answer, it says so ("abstains").

It is one shared module. Device models are built once and used by three products, in this order: **ThermoPulse, PowerHubX, UptimeTwin**.

### Out of scope

- Control, dispatch optimisation, economics and maintenance decisions. The products own these.
- Data collection, 3D visualisation and dashboards. The existing park platform owns these.
- Certified safety functions. Equipment protection always stays with the equipment controller.
- Writing commands to equipment. StateTwin is read-only.

## 2. Users and what they need

| User | Need | First release |
|---|---|---|
| ThermoPulse controller developer | Battery temperature and power capability while GPU load swings | Yes |
| ThermoPulse Studio analyst | Repeatable simulation of generator, battery and GPU load | Yes |
| Park platform engineer | Estimated values shown as virtual measurement points | Second step |
| PowerHubX HubOS developer | Transformer and battery headroom for site planning and operation | Third step |
| UptimeTwin developer | Temperatures, residuals and sensor health | Last |

## 3. Architecture

```mermaid
flowchart TB
  subgraph Products
    TP[ThermoPulse] 
    PH[PowerHubX HubOS]
    UT[UptimeTwin]
  end
  AD[adapters: names, units, limit policy, fallback]
  subgraph StateTwin
    EV[evaluation: scoring, evidence, registry]
    MG[margin: limits, headroom, time to limit]
    EN[engine: state, range, forecast, validity]
    PK[twinpacks: one package per device type]
    CT[contracts: shared data types]
    SB[sandbox: plants, sensors, scenarios, faults]
  end
  SRC[(Data source: Sandbox, recorded data, park platform, bench)]
  TP --> AD
  PH --> AD
  UT --> AD
  AD --> MG
  MG --> EN
  EN --> PK
  SB -- measurements only --> SRC
  SRC --> EN
  SB -- truth --> EV
  MG --> EV
```

The main rule: **the engine cannot tell whether data is simulated or real.** Moving from Sandbox to park data to a test bench changes only the data source.

### 3.1 Repository structure

| Path | Module | May import |
|---|---|---|
| `src/statetwin/contracts/` | Shared data types and interfaces | Nothing else in StateTwin |
| `src/statetwin/twinpacks/<device>/` | S1 device packages | contracts |
| `src/statetwin/sandbox/` | S2 simulation | contracts |
| `src/statetwin/engine/` | S3 estimation | contracts, twinpacks |
| `src/statetwin/margin/` | S4 limits and headroom | contracts, twinpacks |
| `src/statetwin/evaluation/` | S5 scoring and registry | contracts, sandbox, engine, margin, twinpacks |
| `src/statetwin/sources/` | Data source connectors | contracts |
| `src/statetwin/adapters/<product>/` | Product adapters | contracts, engine, margin, twinpacks |
| `src/statetwin/service/` | Read-only REST service | All except sandbox and evaluation |

`tests/architecture/test_boundaries.py` enforces this table.

| ID | Requirement |
|---|---|
| REQ-ARC-01 | Modules import only what the table above allows. |
| REQ-ARC-02 | The simulated equipment and the estimator use different model code. `sandbox` never imports `twinpacks`, and `engine` never imports `sandbox`. |
| REQ-ARC-03 | Changing the data source needs no change in `engine`, `margin` or `twinpacks`. |
| REQ-ARC-04 | No code path sends a command or setpoint to equipment. |

## 4. Data contracts

Contracts are Pydantic v2 models, exported as JSON Schema to `schemas/`. All values use SI units: K, W, A, V, J, s. State of charge, efficiency and margins expressed as ratios use 0–1.

| Object | Fields |
|---|---|
| `Asset` | `asset_id`, `device_type`, `nameplate`, `twinpack` (name@version), `bindings` (measurement name to source tag) |
| `Measurement` | `asset_id`, `variable`, `value`, `unit`, `measured_at`, `received_at`, `quality` (`good`, `suspect`, `missing`) |
| `Estimate` | `asset_id`, `variable`, `value`, `unit`, `interval_90`, `validity`, `reason`, `timestamp`, `expires_at`, `model_version`, `evidence_level`, `data_window` |
| `Forecast` | `asset_id`, `variable`, `unit`, `times`, `values`, `lower_90`, `upper_90`, `assumed_load`, `validity`, `model_version` |
| `Margin` | `asset_id`, `limit_name`, `limit_value`, `limit_source`, `headroom`, `time_to_limit_p10`, `time_to_limit_p50`, `status`, `assumed_load` |
| `Event` | `asset_id`, `kind` (`limit_warning`, `sensor_fault`, `drift`, `abstain`), `severity`, `started_at`, `evidence` |

`validity` has three values:

| Value | Meaning | What a product does |
|---|---|---|
| `in_domain` | Inputs are inside the tested range | Use it, taking the unfavourable end of the range |
| `extrapolated` | Outside the tested range but still physically plausible | May display it or tighten a limit, never relax one |
| `abstain` | No sound basis | Fall back to the fixed conservative limit |

| ID | Requirement |
|---|---|
| REQ-CON-01 | `Estimate` is rejected unless lower ≤ value ≤ upper and `expires_at` is later than `timestamp`. |
| REQ-CON-02 | An abstaining `Estimate` has no value or range, and always has a `reason`. |
| REQ-CON-03 | Units are checked when an object is created. Non-SI input is rejected, not silently converted. |
| REQ-CON-04 | Timestamps are timezone-aware UTC. |
| REQ-CON-05 | JSON Schema files are generated from the code, and CI fails when they are out of date. |
| REQ-CON-06 | Every output carries a model version, an evidence level and the data window it used. |
| REQ-CON-07 | Breaking contract changes need a decision record and a major version increase. |

## 5. Modules

### 5.1 S1: TwinPack

A TwinPack holds everything specific to one device type:

```text
twinpacks/bess/
  pack.yaml        name, version, device type, evidence level, tested range
  model.py         state equations, measurement equations
  parameters.py    parameter values, uncertainty and the source of each
  limits.py        limits with source, and the unfavourable direction
  MODEL_CARD.md    intended use, test results, known weaknesses
```

Interface that each pack implements (defined in `contracts`):

```python
class TwinPack(Protocol):
    info: PackInfo

    def initial_state(self, first: MeasurementFrame) -> StateDistribution: ...
    def step(self, x: Array, u: Array, p: Array, dt: float) -> Array: ...
    def measure(self, x: Array, u: Array, p: Array) -> Array: ...
    def outputs(self, x: Array, u: Array, p: Array) -> Mapping[str, float]: ...
    def limits(self, asset: Asset) -> Sequence[Limit]: ...
    def domain(self) -> OperatingDomain: ...
```

| ID | Requirement |
|---|---|
| REQ-PCK-01 | A new device type is added without editing `engine`, `margin` or `sandbox` core code. |
| REQ-PCK-02 | Every parameter records its value, unit, uncertainty and source. |
| REQ-PCK-03 | Each pack reports which states its available sensors can determine. States that cannot be determined are not published. |
| REQ-PCK-04 | Each pack declares its tested operating range in `pack.yaml`. |
| REQ-PCK-05 | Energy balance closes within 1% over each pack's standard test cycle. |
| REQ-PCK-06 | Each pack has a model card with its current evidence level. |

#### Battery pack (first)

The estimator is an equivalent circuit with a two-node thermal model. Discharge current is positive.

| Quantity | Equation |
|---|---|
| State of charge | `dSOC/dt = -I / (3600 * Q_Ah)` |
| Polarisation voltage | `dV1/dt = -V1/(R1*C1) + I/C1` |
| Terminal voltage | `V = OCV(SOC, T) - V1 - I*R0(SOC, T)` |
| Heat generated | `q = I^2*R0 + V1^2/R1` (reversible heat is added if tests show it matters) |
| Core temperature | `Cc*dTc/dt = q - (Tc - Ts)/Rcs` |
| Surface temperature | `Cs*dTs/dt = (Tc - Ts)/Rcs - (Ts - Tamb)/Rsa` |

Inputs: current and coolant or ambient temperature. Measurements: terminal voltage and surface temperature. Published states: `soc`, `cell_core_temperature_max`, `available_discharge_power`, `available_charge_power`.

| ID | Requirement |
|---|---|
| REQ-BES-01 | Available power for a stated duration respects voltage, current, state-of-charge and core temperature limits together. |
| REQ-BES-02 | Available power is computed from the unfavourable end of each range. |
| REQ-BES-03 | The first version covers one LFP cell format, scaled to module level with a stated cell-to-cell spread. |
| REQ-BES-04 | The same pack version runs in the ThermoPulse and PowerHubX reference systems with no code change. |

#### Later packs

| Order | Pack | Published states | Estimator | Status |
|---|---|---|---|---|
| 2 | Gas turbine or reciprocating engine | Surge margin (turbine only), exhaust temperature, ramp capability | Reduced-order dynamic model | Waits for decision D-01 |
| 3 | Transformer | Hot-spot temperature, overload capability | IEEE C57.91 / IEC 60076-7 thermal model | Planned |
| 4 | Power module (PCS, SST) | Junction temperature, thermal cycle count | Low-order thermal network | Planned |
| 5 | Fuel cell and heat pipe | Temperature gradient, exchange effectiveness | Delivered by the ThermoPulse team | Built outside this repository |
| 6 | Motor, pump, fan, chiller | Winding temperature, efficiency | To be defined | Planned |

### 5.2 S2: Sandbox

See [Sandbox design](SANDBOX.md), which holds requirements `REQ-SBX-*`.

### 5.3 S3: Estimation engine

```mermaid
flowchart LR
  A[Measurement frame] --> B[Check quality and time]
  B --> C[Predict with pack model]
  C --> D[Correct with measurements]
  D --> E[Check residuals and tested range]
  E --> F[Publish estimate or abstain]
  F --> G[Forecast for an assumed load]
```

The first version uses an unscented Kalman filter. More complex methods (neural residuals, particle filters, moving horizon) are added only if the simple method misses a target and a decision record approves it.

| ID | Requirement |
|---|---|
| REQ-ENG-01 | One engine runs every pack. It contains no device-specific code. |
| REQ-ENG-02 | A 90% range contains the true value 85%–95% of the time on acceptance scenarios. |
| REQ-ENG-03 | The engine abstains when inputs are missing for longer than the pack allows, when state uncertainty exceeds the pack limit, or when the filter diverges. |
| REQ-ENG-04 | Inputs outside the tested range give `extrapolated` or `abstain`, never `in_domain`. |
| REQ-ENG-05 | Late and out-of-order measurements are handled by measurement time. Those beyond the allowed delay are dropped and counted. |
| REQ-ENG-06 | A stuck, drifting or missing sensor raises a `sensor_fault` event. |
| REQ-ENG-07 | The same inputs and seed give the same outputs. |
| REQ-ENG-08 | Saved state can be restored and gives the same next estimate. |
| REQ-ENG-09 | Online parameter updates that reduce headroom apply automatically. Updates that increase it are held for human approval. |
| REQ-ENG-10 | One update of one battery asset takes less than 50 ms at the 95th percentile on the CI machine. |

### 5.4 S4: Margin engine

| ID | Requirement |
|---|---|
| REQ-MAR-01 | Headroom uses the unfavourable end of the 90% range. |
| REQ-MAR-02 | When several limits apply, the strictest one is reported, with its source. |
| REQ-MAR-03 | Time to limit states its assumed load, and reports "not reached" when the limit is not hit within the forecast. |
| REQ-MAR-04 | If the estimate abstains or has expired, margin status is `unavailable` and headroom is empty. |
| REQ-MAR-05 | Below evidence level E4, a margin is flagged `may_relax_limit = false`. |

### 5.5 S5: Evaluation and registry

| ID | Requirement |
|---|---|
| REQ-EVL-01 | One command runs a pack on a scenario set and writes a JSON and a Markdown report. |
| REQ-EVL-02 | Reports include error, range coverage, range width, abstention rates and failures, not only averages. |
| REQ-EVL-03 | Targets are read from `acceptance/metrics.yaml`. No target is written in code. |
| REQ-EVL-04 | Each report records code version, pack version, scenario set, seeds and dependency versions. |
| REQ-EVL-05 | An evidence level can only be raised by a report of the matching data type plus an owner decision. |
| REQ-EVL-06 | Product value compares three cases: fixed conservative limit, StateTwin margin, and perfect knowledge of the true state. |

### 5.6 Sources, adapters and service

| ID | Requirement |
|---|---|
| REQ-SRC-01 | Sandbox, recorded files and live connectors provide the same `MeasurementFrame`. |
| REQ-SRC-02 | The park platform connector exchanges data only through its API and is read-only towards equipment. It may write virtual measurement points to the platform's database. |
| REQ-SRC-03 | Credentials come from the environment. None are stored in the repository or in logs. |
| REQ-ADP-01 | Each adapter falls back to the product's fixed conservative limit when an estimate abstains or expires, and never reuses an old value. |
| REQ-ADP-02 | Product-specific names and policies live only in that product's adapter. |
| REQ-SVC-01 | The service offers only read operations on estimates, forecasts, margins, events and model information. |
| REQ-SVC-02 | The service needs authentication unless it is bound to the local machine. |

Planned read-only endpoints: `/v1/assets`, `/v1/assets/{id}/estimates`, `/v1/assets/{id}/forecasts`, `/v1/assets/{id}/margins`, `/v1/events`, `/v1/models`.

## 6. Evidence levels

Claims may never go beyond the evidence level.

| Level | Data | Allowed claim |
|---|---|---|
| E1 | Sandbox | "In simulation..." |
| E2 | Public experiments | "On public data..." |
| E3 | Operating data from a real site | Error on quantities that were measured |
| E4 | Laboratory bench with internal sensors | Accuracy for that model within the tested range |
| E5 | Product field use | Performance at that site |

Nothing built by the agent factory alone can go above E2. Levels E3 to E5 need physical data.

## 7. Delivery increments

| Initiative | Delivers | Target | Gate |
|---|---|---|---|
| [I01](initiatives/I01-contracts.md) | Contracts, pack interface, project foundation | 2027-01-15 | G0 |
| [I02](initiatives/I02-sandbox-core.md) | Sandbox core, sensors, faults, scenarios | 2027-01-31 | |
| [I03](initiatives/I03-battery-pack.md) | Battery pack and simulated battery | 2027-02-14 | |
| [I04](initiatives/I04-engine-and-evaluation.md) | Estimation, margin and evaluation | 2027-02-28 | |
| [I05](initiatives/I05-thermopulse-dynamic.md) | Generator pack and ThermoPulse reference system | 2027-03-31 | G1 |
| I06 | Service, park platform replay and live connection | 2027-06-30 | G2 |
| I07 | Transformer and power module packs, HubOS adapter | 2027-10-31 | G3 |
| I08 | UptimeTwin adapter, motor and chiller packs | From 2027-11 | G4 |

I06 to I08 are specified after the gate before them, using what was learned.

## 8. Open decisions

| ID | Decision | Owner | Needed by | Until then |
|---|---|---|---|---|
| D-01 | First generator: gas turbine or reciprocating engine | Product owner and technical lead | 2026-12-23 | I01 to I04 continue; the I05 generator work waits |
| D-02 | Battery cell type and public data set for E2 checks | Technical lead | 2027-01-15 | Use a PyBaMM LFP parameter set |
| D-03 | Ownership and data rights of the park platform | Product owner | 2027-01-15 | No platform code or data enters this repository |
| D-04 | Licence for this public repository | Product owner | Before accepting outside contributions | No licence is granted; outside pull requests are not merged |
