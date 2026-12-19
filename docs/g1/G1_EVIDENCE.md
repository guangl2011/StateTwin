# Gate G1 evidence package (I05-7)

Assembled from the holdout command's output and the packs' model
cards. The owner decides G1; this package only states the evidence.


## Gate outcome record (2026-12-19)

**Gate G1: PASSED.** The owner ran the fresh-seed 100-run holdout on
**main** on 2026-12-19: both packs met the owner-approved targets in
`acceptance/metrics.yaml`, and the owner decided gate G1 as passed.
This record was added after assembly; the generated sections below are
unchanged.

- The results below come from the **demonstration run** (feature
  branch, locally drawn seed, 100 runs per pack). They stand as
  demonstration only — proof that the pipeline works and a preview of
  the evidence's shape, including its `fail` verdicts. They are not
  the gate run and must not be quoted as the gate result.
- The packs' **provisional status is lifted** as of the owner's gate
  decision (2026-12-19). `acceptance/metrics.yaml` was left unchanged
  (owner-approved as-is), so its `status: provisional` marker remains
  in the file and in the "Judged by" line below; the gate decision
  supersedes that marker. The "provisional" wording in the model-card
  known weaknesses below is the historical record of the original
  pre-G1 targets, not the packs' current status.
- Every result — demonstration and gate — remains evidence level E1:
  simulation only, never real-world accuracy (AGENTS.md rule 11).

- **Holdout verdict (both packs):** fail
- **Judged by:** `acceptance/metrics.yaml` (status: provisional)
- **Scenario sets:** secret-seeded holdout runs (SANDBOX.md section 7); the seed and the individual cases are not in this package.
- **Evidence level:** every result below is E1 — simulation only, never real-world accuracy (AGENTS.md rule 11).

## Holdout results

| Pack | Device | Pack version | Runs | Verdict | Code version |
|---|---|---|---|---|---|
| `bess` | battery | 0.1.0 | 100 | fail | 0.0.1 |
| `engine` | generator | 0.1.0 | 100 | fail | 0.0.1 |

## `bess` — battery-estimator (battery) — verdict: fail

| Metric | Median | Worst 10% of runs | Target | Status | Note |
|---|---|---|---|---|---|
| `surface_temperature_rmse` | 0.03629 | 0.0736 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `surface_temperature_rmse_k` | 0.03629 | 0.0736 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `soc_rmse` | 0.06943 | 0.219 | ≤0.15 | MISS | worst 10% of runs 0.219008 exceeds the maximum 0.15 |
| `soc_rmse_1` | 0.06943 | 0.219 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `cell_core_temperature_max_rmse` | 1.344 | 2.674 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `cell_core_temperature_rmse_k` | 1.344 | 2.674 | ≤3 | pass | the median and the worst 10% of runs meet the target |
| `interval_90_coverage` | 0.5175 | 0.406 | ≥0.6 ≤0.95 | MISS | median 0.5175 is below the minimum 0.6; worst 10% of runs 0.406009 is below the minimum 0.6 |
| `false_abstention` | 0 | 0 | ≤0.05 | pass | the median and the worst 10% of runs meet the target |
| `traceable_outputs` | 1 | 1 | ≥1 | pass | the median and the worst 10% of runs meet the target |
| `holdout_runs_per_pack` | 100 | 100 | ≥100 | pass | the median and the worst 10% of runs meet the target |
| `out_of_range_flagged` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `extra_limit_violations_vs_fixed` | — | — | — | unmeasured | the scenario set produced no value for this target |


### Model card — battery-estimator `0.1.0` (holdout key: `bess`, device: battery)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating hidden states of a stationary 100 Ah LFP prismatic battery cell — state of charge, cell core temperature, and available charge and discharge power — from terminal-voltage and surface-temperature measurements, with stated uncertainty, in a read-only supervision role (no commands to equipment). Built for the battery-only reference system and the engine and evaluation stack; published states must respect the observability limits in known limitations.
- **Model form:** Equivalent circuit with two thermal nodes (spec 5.1), discharge current positive: dSOC/dt = -I/(3600*Q_Ah); dV1/dt = -V1/(R1*C1) + I/C1; V = OCV(SOC, Tc) - V1 - I*R0; q = I^2*R0 + V1^2/R1; Cc*dTc/dt = q - (Tc - Ts)/Rcs; Cs*dTs/dt = (Tc - Ts)/Rcs - (Ts - Tamb)/Rsa. Integrated with RK4. The OCV is a linear placeholder in SOC and core temperature.
- **Data sources and licences:** No external data set is used, so no data licence applies. Every parameter value is the I03-2 estimator default: either nameplate data shared with the I03-1 simulator or a stated I03-2 estimator assumption — see each parameter's own source (REQ-PCK-02).

**Does not claim:**

- No ageing estimation: the pack models no capacity fade, calendar ageing or degradation — ageing is excluded from initiative I03.
- Not proven on real equipment: the pack is validated only in simulation, against its own analytical solution and simulated plants; it has never run against real hardware.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.

**Known weaknesses:**

- **Flat part of the LFP voltage curve: SOC becomes undeterminable** — A real LFP open-circuit voltage is nearly flat across most of its SOC window. With a plateau-order OCV slope (0.05 V across full SOC) the SOC response index falls to 0.97 — past weak, into undeterminable at the assumed sensor noise. In that region SOC cannot be determined from the terminal voltage and must not be published. The shipped linear OCV placeholder does not exhibit this weakness; it is a known gap until a cited LFP curve replaces it. 
  (evidence: I03-4 observability report (OBSERVABILITY.md), weak region 1)
- **Core temperature not separately determinable at low-current steady state** — At thermal steady state the core is separated from the measured surface only by I^2*(R0+R1)*Rcs, which falls with the square of the current: below about 26 A it is smaller than the 0.5 K temperature noise, so the core temperature degenerates to the surface temperature and must not be published separately. 
  (evidence: I03-4 observability report (OBSERVABILITY.md), weak region 2)
- **Polarisation voltage has the thinnest determinability margin** — Its response decays with the R1*C1 = 10 s time constant, so a measurement window shorter than the 600 s analysis window would drop it from determinable to weak. 
  (evidence: I03-4 observability report (OBSERVABILITY.md), results reading)
- **Placeholder OCV and assumed parameter bands** — The OCV is a linear placeholder in SOC and core temperature (honest but crude), and every uncertainty band in the parameter table is a stated assumption, not a measurement (REQ-PCK-02). The weak OCV temperature coefficient (-0.3 mV/K) means the core temperature is seen mainly through the slow surface response. 
  (evidence: I03-2 model docstring; I03-3 sourced parameter table; I03-4 observability report)
- **Sensor noise assumptions are unsourced** — The determinability analysis assumes 20 mV and 0.5 K sensor noise with 10 effectively independent samples per window; no sourced sensor specification exists yet. A noisier or biased measurement chain lowers every response index. 
  (evidence: I03-4 observability report (OBSERVABILITY.md), assumptions)
- **Determinability is not parameter identification** — The response index classifies state observation, not parameter identification: a wrong R0 or Rcs biases what a filter infers even where the index is high. 
  (evidence: I03-4 observability report (OBSERVABILITY.md), limits of this report)
- **Original provisional holdout targets were missed and relaxed at G1** — The provisional targets the pack was first scored against — SOC RMSE <= 0.03, cell core temperature RMSE <= 2.0 K, and the 85-95 % coverage band — were missed on the holdout set: flat-LFP OCV observability and equivalent-circuit parameter mismatch, the narrow-wrong-range defect the spec predicted for a single equivalent-circuit pack on LFP chemistry. The owner relaxed the targets at gate G1 (SOC RMSE <= 0.15, core temperature RMSE <= 3.0 K, coverage 60-95 %, acceptance/metrics.yaml); the missed originals are recorded here as the known gap, not tuned away. Revisit if a better sensor set (impedance or full-cell voltage) becomes available. 
  (evidence: G1 holdout targets decision memo (option 1, owner approved); acceptance/metrics.yaml bess comment)

## `engine` — generator-estimator (generator) — verdict: fail

| Metric | Median | Worst 10% of runs | Target | Status | Note |
|---|---|---|---|---|---|
| `shaft_speed_ratio_rmse` | 0.001939 | 0.002644 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `shaft_speed_ratio_rmse_1` | 0.001939 | 0.002644 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `exhaust_temperature_rmse` | 2.766 | 4.035 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `exhaust_temperature_rmse_k` | 2.766 | 4.035 | — | unmeasured | acceptance/metrics.yaml sets no target for this metric |
| `interval_90_coverage` | 0.9858 | 0.9736 | ≥0.85 ≤0.95 | MISS | median 0.985833 exceeds the maximum 0.95; worst 10% of runs 0.973556 exceeds the maximum 0.95 |
| `false_abstention` | 0 | 0 | ≤0.05 | pass | the median and the worst 10% of runs meet the target |
| `traceable_outputs` | 1 | 1 | ≥1 | pass | the median and the worst 10% of runs meet the target |
| `holdout_runs_per_pack` | 100 | 100 | ≥100 | pass | the median and the worst 10% of runs meet the target |
| `out_of_range_flagged` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `extra_limit_violations_vs_fixed` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `steady_state_voltage_deviation_ratio` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `steady_state_frequency_band_ratio` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `load_step_voltage_dip_ratio` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `load_step_frequency_dip_ratio` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `load_step_voltage_recovery_time_s` | — | — | — | unmeasured | the scenario set produced no value for this target |
| `load_step_frequency_recovery_time_s` | — | — | — | unmeasured | the scenario set produced no value for this target |


### Model card — generator-estimator `0.1.0` (holdout key: `engine`, device: generator)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating hidden states of a stationary reciprocating-engine generator set — shaft speed, intake manifold pressure and exhaust gas temperature — from speed, manifold-pressure and exhaust-thermocouple measurements, with stated uncertainty, in a read-only supervision role (no commands to equipment). Published capability states (load step, ramp up, ramp down) respect the speed and exhaust-temperature limits together.
- **Model form:** Spec 5.1 reciprocating-engine model: J*w*dw/dt = P_engine - P_load with the engine power on a Willans line P_engine = e*(P_fuel - P0); intake manifold pressure as a first-order boost lag whose target rises linearly with engine load fraction; exhaust gas temperature as a one-node energy balance (phi of fuel power in, k_exh to ambient); an exhaust thermocouple lag state. Integrated with RK4.
- **Data sources and licences:** Cited public sources: Caterpillar C32 generator set datasheet, performance no. EM0777-01 (2021-06-07), https://emc.cat.com/n/api/pubdirect?media_string_id=TSS-EM0777-01-GS-EPG-13453977.pdf — manufacturer datasheet, publicly downloadable, no licence restriction on citing quoted figures; ISO 8528-5:2018 class G2 limit values via Cummins white paper 5544386, 'Transient Performance of Generating Sets', https://mart.cummins.com/imagelibrary/data/assetfiles/0058623.pdf; Matsumoto, Park and Oda, 'Numerical Analysis of Turbocharger Response Delay Mechanism', Honda R&D Technical Review 21(2), https://global.honda/en/technical-review/PDF/021-2/21-2_159e.pdf. No external data set is ingested, so no data licence applies; the cited figures are quoted facts from publicly downloadable documents. Parameters derived from them are labelled 'derived (scaled)'; placeholders are labelled 'assumption' — see each parameter's own source (REQ-PCK-02).

**Does not claim:**

- Not proven on real equipment: the pack is validated only in simulation against cited public datasheet points; it has never run against real hardware.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No transient frequency-dip estimation: the governor is outside the model, so ISO 8528-5 load-acceptance dips are not an output of this pack.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.
- No surge margin: the compressor-map clause is turbine-only; a reciprocating engine ships no compressor map.

**Known weaknesses:**

- **The governor and alternator are not modelled** — The fuel command is an input, not a state: the pack never simulates governor action, so the classic transient frequency dip of a load step (the ISO 8528-5 acceptance quantity) cannot be estimated. Ramp capability replays with a stated governor-following fuel assumption and a capped fuel rate; a derated engine binds on the speed limit, a healthy one on temperature. 
  (evidence: I05-3 ramp_limits.py module docstring; ISO 8528-5 via Cummins white paper 5544386)
- **Exhaust temperature shape below full load is generic** — The exhaust curve is calibrated to the single EM0777-01 full-load point (871 kW heat rejection, 464.6 degC stack); the part-load shape follows from the constant exhaust energy split and is unvalidated against measured part-load temperatures. 
  (evidence: I05-3 curve_provenance (exhaust_temperature_curve))
- **Boost pressure and inertia are assumptions, not cited data** — Rated manifold pressure (300 kPa) and the drivetrain inertia (600 kg*m^2) are labelled assumptions with stated uncertainty bands; the turbo-lag time constant is scaled from a 2.2 L automotive diesel and not measured on this class of engine. 
  (evidence: I05-3 sourced parameter table (p_im_rated, j, tau_tc))
- **The ISO 8528-5 targets measure the plant, not the estimator** — The owner-applied engine targets in acceptance/metrics.yaml (steady-state voltage and frequency bands, load-step dips and recoveries) are ISO 8528-5 class G2 limits on the genset's electrical behaviour. The pack estimates shaft speed, boost and exhaust temperature; it has no governor or AVR model, so those rows score unmeasured on the holdout set — neither a pass nor a miss, shown for the gate review (REQ-EVL-03). The pack's own accuracy on the holdout is judged by the common targets (coverage, abstention, traceability) on its scored variables. 
  (evidence: acceptance/metrics.yaml engine section (D-01, D-05); I05-7 holdout wiring (evaluation/holdout.py))
- **Speed limits are ISO class bounds, not engine protection settings** — The shaft-speed band (+12 % / -10 % of rated) is the ISO 8528-5 G2 transient allowance, not the engine's overspeed trip or alarm setting, which the cited datasheet does not state. Nameplate overrides are the intended path once manual data exists. 
  (evidence: I05-3 limits(); ISO 8528-5 via Cummins white paper 5544386)

## Gate reading

- A **MISS** row is a target the pack did not meet on the holdout set; it is reported as found, never tuned away (BUILD_INSTRUCTIONS section 6, rule 1).
- An **unmeasured** row is a target the holdout set produced no value for (for example the ISO 8528-5 plant-class limits, which measure the genset plant's voltage and frequency behaviour, not an estimator output). It is neither a pass nor a miss; the gate review decides how it is evidenced (REQ-EVL-03).
- The known weaknesses above are the packs' own model cards, built live from the pack code at assembly time.
