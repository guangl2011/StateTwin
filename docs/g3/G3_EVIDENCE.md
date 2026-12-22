# Gate G3 evidence package (I07-8)

Assembled from the holdout command's output and the I07 packs' model
cards. The owner decides G3; this package only states the evidence.

- **Holdout verdict (both packs):** pass
- **Judged by:** `acceptance/metrics.yaml` (status: provisional)
- **Scenario sets:** secret-seeded holdout runs (SANDBOX.md section 7); the seed and the individual cases are not in this package.
- **Evidence level:** every result below is E1 — simulation only, never real-world accuracy (AGENTS.md rule 11).

> **Run history.** The scored run below is the noise-injected holdout: the feed draws the I02-3 declared sensor noise — one additive Gaussian per sensor per step, at the wiring's published band — so `interval_90_coverage` measures real interval calibration against noisy observations. Two earlier demonstration runs stay on record, each superseded in turn: the 2026-12-19 original (seed 20261219) gave way to the 2026-12-21 propagation re-run because the scoring path had treated the power module's measured case offset as variance-free; the propagation re-run gives way to this run because the feed then injected no sensor noise, so truth sat inside every honest interval and coverage saturated (transformer 1.0000, power module 0.9975).

## Holdout results

| Pack | Device | Pack version | Runs | Verdict | Code version |
|---|---|---|---|---|---|
| `power_module` | power_module | 0.1.0 | 100 | pass | 0.0.1 |
| `transformer` | transformer | 0.1.0 | 100 | pass | 0.0.1 |

## `power_module` — power-module-estimator (power_module) — verdict: pass

| Metric | Median | Worst 10% of runs | Target | Status | Note |
|---|---|---|---|---|---|
| `junction_temperature_max_rmse` | 0.7316 | 0.7728 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `junction_temperature_max_rmse_k` | 0.7316 | 0.7728 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `interval_90_coverage` | 0.9117 | 0.9073 | ≥0.85 ≤0.95 | pass | the median and the worst 10% of runs meet the target |
| `false_abstention` | 0 | 0 | ≤0.05 | pass | the median and the worst 10% of runs meet the target |
| `out_of_range_flagged` | 1 | 1 | ≥0.95 | pass | the median and the worst 10% of runs meet the target |
| `traceable_outputs` | 1 | 1 | ≥1 | pass | the median and the worst 10% of runs meet the target |
| `holdout_runs_per_pack` | 100 | 100 | ≥100 | pass | the median and the worst 10% of runs meet the target |
| `extra_limit_violations_vs_fixed` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `junction_temperature_max_c` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `zth_curve_relative_error` | — | — | — | unmeasured | the scenario set produced no value for this target — the target itself is marked LEAST CERTAIN (D-05) |
| `steady_state_rthjc_k_per_w` | — | — | — | unmeasured | the scenario set produced no value for this target — the target itself is marked LEAST CERTAIN (D-05) |
| `rainflow_reference_example_exact_match` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `thermal_cycle_count_mismatch` | — | — | — | unmeasured | the scenario set produced no value for this target |


### Model card — power-module-estimator `0.1.0` (holdout key: `power_module`, device: power_module)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating the hidden junction temperature of an IGBT power module from case temperature, current, DC voltage and switching frequency, with stated uncertainty, and counting thermal cycles by size for ageing supervision — in a read-only supervision role (no commands to equipment).
- **Model form:** Spec 5.1 power module model: P_loss = duty * VCE,sat(Tj, I) * I + f_sw * (Eon(Tj, I, VCC) + Eoff(Tj, I, VCC)) from the datasheet curve anchors at the present junction temperature; per branch tau_i * dT_i/dt = Rth_i * P_loss - T_i, integrated exactly per step with the loss frozen over the step; T_junction = T_case + sum(T_i). State x = [T1..T4] (kelvin rises over case); inputs u = [I, duty, f_sw, VCC, T_case].
- **Data sources and licences:** Cited public sources: Infineon FF450R12ME4_B11 EconoDUAL 3 datasheet (Table 3 maximum ratings; Table 4 characteristic values; section 5 Zth figure inset), cited by section and table, not redistributed — no licence restriction on citing quoted figures; and ASTM E1049-85 (reapproved 2017), cited by section. No external data set is ingested. Parameters taken from the datasheet are labelled with its revision; placeholders are labelled 'assumption' — see each parameter's own source (REQ-PCK-02).

**Does not claim:**

- Not proven on real equipment: the pack is validated only in simulation against the cited datasheet values and the published rainflow example; it has never run against real hardware.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.
- No fast device protection: this pack is for supervision only — its junction estimate and cycle counts arrive at supervision rates with estimate uncertainty, and must never drive fast device protection (REQ-PWM-03); protection stays with the module's rated protection devices and hard-wired limits.

**Known weaknesses:**

- **The datasheet's printed numbers anchor only the rated point** — The datasheet prints VCE,sat and the switching energies at three junction temperatures, the rated current and the 600 V test voltage. The curves' shapes between and beyond those anchors — linear in temperature, linear in current and voltage, constant outside the printed temperatures — are stated assumptions, not curve reads. At operating points far from the printed anchors the loss estimate is correspondingly weaker. 
  (evidence: I07-4 parameters.py stated assumptions; FF450R12ME4_B11 datasheet Rev 1.10 Table 4)
- **The duty cycle is a converter command, not a sensor** — The spec's measurement list carries case temperature, current, DC voltage and switching frequency — no duty sensor. The pack takes the duty cycle as an input on the understanding that supervision knows the converter's command; if it does not, conduction loss is overestimated at duty below 1 and the junction estimate is biased high. Biasing high is the safe direction for a supervision limit, but it is a bias. 
  (evidence: spec 5.1 power module measurement list; I07-4 model.py inputs)
- **The case node is a boundary, not a model** — The pack takes the case temperature as measured and models only the junction-to-case Foster network. Cooling-path degradation (a fouled interface, a slowed fan) raises the case temperature, which the pack sees, but the pack does not estimate the case-to-heatsink path — the simulator's RthCH has no estimator counterpart. The 90 % interval on the junction estimate covers the case sensor's declared band (the holdout scoring propagates it in quadrature with the filter posterior) but not unmodelled case-to-heatsink dynamics. 
  (evidence: I07-4 model.py step(); I07-3 plant's quasi-static case node)
- **Rainflow counting needs the closed window** — Cycle counting is exact only over a completed history: the ranges still open at the window's end count as half cycles and their classification can change when more points arrive. The published counts are window-relative; a different window shifts individual counts while the total over a closed history is invariant. 
  (evidence: ASTM E1049-85 section 5.4.4.1 step 6; I07-4 rainflow.py)

## `transformer` — transformer-estimator (transformer) — verdict: pass

| Metric | Median | Worst 10% of runs | Target | Status | Note |
|---|---|---|---|---|---|
| `hot_spot_temperature_rmse` | 1.557 | 1.588 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `hot_spot_temperature_rmse_k` | 1.557 | 1.588 | ≤3 | pass | the median and the worst 10% of runs meet the target |
| `interval_90_coverage` | 0.9337 | 0.9272 | ≥0.85 ≤0.95 | pass | the median and the worst 10% of runs meet the target |
| `false_abstention` | 0 | 0 | ≤0.05 | pass | the median and the worst 10% of runs meet the target |
| `traceable_outputs` | 1 | 1 | ≥1 | pass | the median and the worst 10% of runs meet the target |
| `holdout_runs_per_pack` | 100 | 100 | ≥100 | pass | the median and the worst 10% of runs meet the target |
| `out_of_range_flagged` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `extra_limit_violations_vs_fixed` | — | — | — | unmeasured | the scenario set produced no value for this target |


### Model card — transformer-estimator `0.1.0` (holdout key: `transformer`, device: transformer)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating the hidden hot-spot temperature of an oil-immersed power or distribution transformer from top-oil and ambient temperature measurements, with stated uncertainty, in a read-only supervision role (no commands to equipment). The published overload capability respects hot-spot, top-oil and current limits together.
- **Model form:** Spec 5.1 transformer model, IEEE C57.91-2011 section 7 exponential form: tau_o * dTo/dt = dTo_rated * ((K^2*R + 1)/(R + 1))^n - To; tau_w * dTh/dt = dTh_rated * K^(2*m) - Th; hot_spot_temperature = T_ambient + To + Th. State x = [To, Th] (kelvin rises over ambient); inputs u = [K, T_amb]. Integrated with RK4.
- **Data sources and licences:** Cited public sources: IEEE Std C57.91-2011 (model form, exponents n = m = 0.8 for ONAN cooling, Table 4 time-constant bounds); IEC 60076-7:2005 Table 3 (rated rises 55 K and 23 K, hot-spot and top-oil limits). Both are standards documents cited by section and table, not redistributed — no licence restriction applies to citing quoted figures. No external data set is ingested. Parameters derived from them are labelled 'derived' or cited; placeholders are labelled 'assumption' — see each parameter's own source (REQ-PCK-02).

**Does not claim:**

- Not proven on real equipment: the pack is validated only in simulation against cited worked examples; it has never run against real hardware.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.
- No short-time overload guidance: C57.91's short-time loading tables are a planning tool with their own assumptions; this pack publishes only the continuous supervision capability its own solver proves.

**Known weaknesses:**

- **The exponential form ignores oil-shift and loss variations** — IEEE C57.91 section 7's exponential equations assume the loss ratio R and the exponents n and m are constant with load and temperature. Real oil viscosity changes with temperature and stray losses saturate; the pack's estimates can be biased at low load and in cold ambient conditions. The tested domain is kept inside the range the form is stated for. 
  (evidence: IEEE C57.91-2011 section 7; I07-2 model.py module docstring)
- **The time constants and loss ratio are assumptions, not cited data** — The top-oil time constant (7200 s) and the loss ratio (R = 5) are labelled assumptions with stated uncertainty bands — no public datasheet was identified for the reference design. The IEC 60076-7 rises (55 K, 23 K) are cited. A transformer with different thermal data will shift the absolute hot-spot estimate; nameplate overrides are the intended path. 
  (evidence: I07-2 sourced parameter table (tau_o, r); IEC 60076-7:2005 Table 3)
- **The winding rise is unobservable without an optical or calculated channel** — The pack's sensors are top-oil and ambient temperature only; the hot-spot rise over oil has no direct sensor in the fitted configuration either — the filter tracks it as a deterministic state map. Without the top-oil sensor the pack publishes a range instead of a point (REQ-TRF-02) and the hot-spot estimate is correspondingly weaker. 
  (evidence: I07-2 model.py initial_state() and outputs(); REQ-TRF-02)

## Gate reading

- A **MISS** row is a target the pack did not meet on the holdout set; it is reported as found, never tuned away (BUILD_INSTRUCTIONS section 6, rule 1).
- An **unmeasured** row is a target the holdout set produced no value for. For the power-module pack these are the D-05 datasheet rows — the Zth curve, the steady-state RthJC band, the rainflow example and the cycle-count mismatch are properties of the pack against its cited datasheet and the published ASTM example, proven by the pack's physics tests, not by a sandbox run; and `junction_temperature_max_c` is a physical limit, not an accuracy metric. Neither kind is a pass or a miss; the gate review decides how each is evidenced (REQ-EVL-03).
- The rows marked **LEAST CERTAIN** (`zth_curve_relative_error`, `steady_state_rthjc_k_per_w`) carry D-05's own flag: the 10 % tolerances are engineering choices no standard derives. The G1 gate set the precedent for settling such bounds at scoring — the BESS relaxation was decided from its holdout memo then, and the same owner decision settles these at G3.
- The known weaknesses above are the packs' own model cards, built live from the pack code at assembly time.
- Beyond this package, gate G3 also reads the powerhubx-flex reference system's load-to-margin proof (I07-5) and the battery pack's reuse check (I07-7): the same battery pack version the G1 evidence scored must run the PowerHubX chain unchanged (tests/architecture/test_reuse.py pins it).
