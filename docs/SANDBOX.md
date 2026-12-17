# Sandbox design

The Sandbox is StateTwin's first test environment. It simulates equipment whose internal state is known exactly, so estimates can be scored against the truth. Products also use it to try controllers before touching real equipment.

## 1. The rule that makes it meaningful

If one model both generates the data and estimates the state, the result always looks good and proves nothing. So:

- The simulated equipment ("plant") is more detailed than the estimator and uses separate code.
- Plant parameters are shifted randomly from the values the estimator assumes.
- The estimator receives only noisy, delayed sensor readings. Truth goes to a separate file that only `evaluation` reads.
- Final acceptance runs use scenarios that the builders never see.

## 2. Structure

```text
sandbox/
  plants/      simulated equipment, one module per device
  topology.py  connects plants into a system from a YAML file
  loads/       GPU, inference and site load profiles
  sensors.py   noise, bias, drift, delay, dropout, quantisation, clock offset
  faults.py    sensor and equipment faults on a schedule
  runner.py    fixed-step simulation clock, seeds, recording
  recorder.py  writes measurements and truth to separate files
  scenarios/   YAML scenario definitions
```

```mermaid
flowchart LR
  S[Scenario YAML + seed] --> R[Runner]
  R --> P[Plants]
  P --> T[(truth.parquet)]
  P --> N[Virtual sensors]
  N --> M[(measurements.parquet)]
  M --> E[Engine and margin]
  E --> Q[Evaluation]
  T --> Q
  C[Product controller, optional] <--> R
```

## 3. Requirements

| ID | Requirement |
|---|---|
| REQ-SBX-01 | The same scenario and seed give identical output on the same platform and dependency versions. |
| REQ-SBX-02 | Measurements and truth are written to separate files. Opening a run as a data source never exposes truth. |
| REQ-SBX-03 | Every run draws plant parameters from a stated distribution that differs from the estimator's values. |
| REQ-SBX-04 | Sensor models support noise, bias, drift, delay, dropout, stuck values, quantisation and clock offset, each testable alone. |
| REQ-SBX-05 | Equipment faults include ageing, reduced cooling, reduced efficiency and loss of one unit. |
| REQ-SBX-06 | Systems are defined in YAML. A new topology built from existing plants needs no code. |
| REQ-SBX-07 | A product controller can be connected through a step interface, and sees only measurements. |
| REQ-SBX-08 | Power balance across a connected system closes within 0.5% at every step. |
| REQ-SBX-09 | One simulated hour of the battery reference system runs in under 60 s on the CI machine. |
| REQ-SBX-10 | A plant is checked against published or analytical results before it is used to score an estimator. |
| REQ-SBX-11 | Plants can be exported as FMUs for later hardware-in-the-loop use. (Waits for the test bench project.) |

## 4. Plants

| Device | Plant model | Estimator model | Independent check of the plant |
|---|---|---|---|
| Battery | [PyBaMM](https://github.com/pybamm-team/PyBaMM) single-particle model with electrolyte and lumped thermal model, plus an added core-to-surface node | Equivalent circuit, two thermal nodes | Published LFP discharge curves |
| Gas turbine | Component model in the style of [NASA T-MATS](https://github.com/nasa/T-MATS), with public compressor maps | Reduced-order dynamic model | Published steady-state points |
| Reciprocating engine | Mean-value engine model | Reduced-order dynamic model | Manufacturer load-step data |
| Transformer | Multi-node thermal network | IEEE / IEC hot-spot model | Standard worked examples |
| Power module | High-order electro-thermal network | Low-order thermal network | Device datasheet curves |
| Motor | Multi-node thermal network | Two thermal nodes | Published motor thermal test data or worked example |
| Chiller | Vapour-compression cycle model with fouling | Energy balance and reference curve | Published chiller performance points |

T-MATS needs MATLAB/Simulink, which the CI machine does not have. Its results are therefore used as reference data, and the plant itself is written in Python.

PyBaMM is an optional dependency (`pip install .[sandbox]`), so products using only the engine do not install it.

## 5. Reference systems

| System | Equipment | Used by |
|---|---|---|
| `battery-only` | Battery and GPU load | I03, I04 |
| `thermopulse-dynamic` | Generator, battery and GPU load | I05, gate G1 |
| `powerhubx-flex` | Grid, transformer, battery with PCS, GPU load | I07, gate G3 |

## 6. Scenario library

| Group | Scenarios |
|---|---|
| Load | Training checkpoint drop and return, synchronised pulses, job start and stop, daily inference curve, demand peak |
| Environment | Hot day, fast temperature change, cold start |
| Equipment | Ageing, reduced cooling, lower efficiency, loss of one unit |
| Data | Drift, stuck value, dropout, delay, clock offset |
| Out of range | Temperature, current or state of charge beyond the tested range, used to test abstention |

Example:

```yaml
id: bess-checkpoint-hot-day
system: battery-only
duration_s: 3600
step_s: 0.1
ambient: {profile: constant, kelvin: 313.15}
load: {profile: gpu_checkpoint, peak_w: 500000, drop_fraction: 0.7, period_s: 600}
plant_variation: {capacity: 0.05, resistance: 0.15, thermal_resistance: 0.2}
sensors:
  terminal_voltage: {noise_std: 0.002, delay_s: 0.1}
  surface_temperature: {noise_std: 0.3, delay_s: 1.0}
faults:
  - {at_s: 1800, target: surface_temperature, kind: drift, rate_per_hour: 2.0}
expect: {sensor_fault_event: true}
```

Values in the example are illustrative.

## 7. Three scenario sets

| Set | Where | Who can see it | Use |
|---|---|---|---|
| Development | `sandbox/scenarios/dev/` | Everyone | Daily work and tuning |
| Regression | `sandbox/scenarios/regression/` | Everyone | Runs on every pull request, small and fast |
| Holdout | Generated from a secret seed when a gate runs | Nobody sees the cases | Decides whether a gate passes |

How the holdout works:

1. `evaluation/holdout.py` turns a seed into scenarios by sampling loads, weather, plant variation and faults from published ranges.
2. At a gate, Claude runs the holdout on `main` with a new random seed in the environment variable `HOLDOUT_SEED`. Builders never see the seed.
3. The report shows totals by scenario group. It never shows the seed or individual cases.
4. Every gate uses a new seed, so a failed gate cannot be tuned against.

Limit: a seed hides the cases, not the ranges. Because builders write the generator, the reviewer checks any change to it against this section.

## 8. What the Sandbox cannot prove

Sandbox results are evidence level E1. They show that the method works on simulated equipment, not how accurate it is on a real battery or turbine. Public data (E2), park data (E3) and a bench (E4) answer that.
