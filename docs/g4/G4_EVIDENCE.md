# Gate G4 evidence package (I08-6)

Assembled from the six packs' gate evidence and their live model
cards. The owner decides G4; this package only states the evidence.

- **Gate question (docs/TEST_PLAN.md section 5):** UptimeTwin uses
  StateTwin for physical state and has no separate state model.
- **Evidence level:** every result below is E1 — simulation only,
  never real-world accuracy (AGENTS.md rule 11).
- **Seeds:** the scored holdout runs are secret-seeded
  (SANDBOX.md section 7); no seed appears in this package.

## 1. The gate question's own evidence (adapters, not numbers)

G4 is not a coverage gate. Its pass condition is an architecture fact
about the UptimeTwin integration, proven by tests, not by a holdout run:

- The adapter (I08-5) is read-only over the six existing GET routes,
  follows the owner-approved D-06 interface pattern (the HubOS
  adapter's), and carries no adapter-side state that could serve an old
  answer (REQ-ADP-01) — "never reuse an old value" is structural.
- Every UptimeTwin-specific value lives in the adapter package and
  nowhere else (REQ-ADP-02): the platform carries no UptimeTwin code —
  the separation the gate question asks for.
- Estimates provide values and intervals; fault/drift events carry the
  aggregate `residual_std` evidence forwarded as-is (the owner's
  residuals decision, option A). The adapter never recomputes a
  residual, an interval or an evidence level.

## 2. Holdout evidence — the four wired packs

Four packs are wired to the holdout command and were scored on
secret-seeded holdout sets (100 runs per pack). The scored run draws
the declared sensor noise into the measurement channel, so
`interval_90_coverage` measures real calibration against noisy
observations.

- `bess`, `engine` — gate G1: the owner decided **passed** on
  2026-12-19 (docs/g1/G1_EVIDENCE.md, gate outcome record); the
  demonstration-run tables there carry MISS rows reported as found.
- `transformer`, `power_module` — gate G3's noise-injected holdout
  scored both packs **pass** (coverage 0.934 transformer, 0.912 power
  module), per the gate's supersession record (docs/g3/G3_EVIDENCE.md);
  the owner's G3 decision follows this package's pull request.

Per-pack metric tables live in the gate packages above; they are not
reproduced here — one source of truth per gate.

## 3. Motor and chiller — targets gated by tests, not by a holdout run

These two packs have **no holdout wiring**: `_WIRINGS` in
`src/statetwin/evaluation/holdout.py` carries bess, engine,
transformer and power_module only. Their owner-approved targets are
gated by the packs' physics tests, which read the bounds live from
`acceptance/metrics.yaml` at run time:

- **motor** (D-07, owner-approved as-is 2026-12-21):
  - `two_node_curve_fit_rmse_k` ≤ 3.0 and `two_node_curve_fit_max_error_k` ≤ 8.0 — both marked LEAST CERTAIN (engineering choices no standard derives, ~50 % margin over the D-07 fit's measured 2.04 K RMSE);
  - `steady_state_winding_temperature_error_k` ≤ 5.0 — the plant's own steady-state bound, held to the estimator equally;
  - `energy_balance_closure_ratio` ≤ 0.01 — the spec's own 1 % bound (REQ-PCK-05);
  - `interval_90_coverage` 0.60–0.95 — the BESS precedent applied from the start (one hidden state, three sensor channels).
  - Gated by tests/physics/test_motor_estimator.py (REQ-MTR-01, REQ-PCK-05).
- **chiller** (D-08, owner-approved as-is 2026-12-20):
  - `energy_balance_closure_ratio` ≤ 0.01 — the spec's own 1 % bound (REQ-PCK-05);
  - `cop_interval_widening_on_sensor_error` ≥ 1.0 and `cop_interval_degraded_half_width_ratio` ≥ 0.01 — both marked LEAST CERTAIN (settled at scoring like the BESS G1 relaxation);
  - `conditioned_residual_cop_relative_rmse` ≤ 0.02 — LEAST CERTAIN; the curve-pinning is the point, so a fit cannot hide fouling in the efficiency curve;
  - `condenser_fouling_factor_relative_error` ≤ 0.10 — LEAST CERTAIN; scored on scenarios where the truth fouling factor is at or near its asymptote.
  - Gated by tests/physics/test_chiller_estimator.py (REQ-CHL-01, REQ-CHL-02, REQ-PCK-05).

The LEAST CERTAIN flags carry through from the metrics file: D-05's
`zth_curve_relative_error` and `steady_state_rthjc_k_per_w` (the G3
package quotes those rows), D-07's two-node fit bounds and D-08's
engineering-choice bounds above — no standard derives any of them,
and the BESS G1 relaxation remains the precedent for settling such
bounds at scoring.

The full-suite run is green at this package's commit. These bounds
are suite results against the packs' plants and cited sources —
not a holdout run — a different evidence kind from section 2's
per-run holdout tables, stated here without converting one into the
other. Every bound above is quoted from
`acceptance/metrics.yaml` (REQ-EVL-03); none is restated in code.

## 4. Model cards — all six packs

The cards below are built live from the pack code at assembly
time, so they cannot drift from the code they describe. Every pack
is evidence level E1: validated in simulation only — never
real-world accuracy (AGENTS.md rule 11).

### Model card — battery-estimator `0.1.0` (pack key: `bess`, device: battery)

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


### Model card — generator-estimator `0.1.0` (pack key: `engine`, device: generator)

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


### Model card — transformer-estimator `0.1.0` (pack key: `transformer`, device: transformer)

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


### Model card — power-module-estimator `0.1.0` (pack key: `power_module`, device: power_module)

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


### Model card — motor-estimator `0.1.0` (pack key: `motor`, device: motor)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating the hidden winding temperature of an ABB MBT112M 4 kW TEFC induction motor from its shaft load, supply frequency and the winding (resistance method) and frame-thermocouple channels, with stated uncertainty, for thermal supervision in a read-only role (no commands to equipment).
- **Model form:** Spec 5.1 motor model, independently written from the I08-1 simulator (only the thesis's printed Table 1 rows are shared as data): the thesis's measured total losses minus the fan's friction and windage drive Cw*dTw/dt = P - (Tw-Tf)/Rwf and Cf*dTf/dt = (Tw-Tf)/Rwf - (Tf-Tamb)/Rfa, integrated exactly per step with the loss frozen over it. State x = [Tw, Tf] (K); inputs u = [shaft_torque, supply_frequency, ambient_temperature]. The four constants are fitted under the D-07 curve-fit protocol against the merged seven-node plant.
- **Data sources and licences:** Cited public source: G. Kylander, 'Thermal modelling of small cage induction motors', PhD thesis, Chalmers, 1995, ISBN 91-7197-061-4 (publications.lib.chalmers.se) — the machine's nameplate (section 2.1), its measured loss decomposition (Table 1, p. 34) and the published worked example (Table 4(a), p. 95), cited by section and table, not redistributed; no licence restriction on citing quoted figures. The fitted network constants are the pack's own D-07 fit against the merged plant — see each parameter's own source (REQ-PCK-02). No external data set is ingested.
- **Thesis citation:** G. Kylander, 'Thermal modelling of small cage induction motors', PhD thesis, Chalmers University of Technology, Goteborg, 1995, ISBN 91-7197-061-4 (publications.lib.chalmers.se) — cited by section, table and page, not redistributed

**Does not claim:**

- Not proven on real equipment: the pack is validated only in simulation against the merged seven-node plant; it has never run against a real motor.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.
- No transient fidelity claim beyond the plant: the seven-node plant's own transients have no published check, so the pack's fitted dynamics stand on the plant's unvalidated transients.

**Known weaknesses:**

- **Motor transients are E1 with no published check for the seven-node model** — The pack's dynamics are fitted to the merged seven-node plant's transients, but those transients themselves have no published check: the Kylander thesis validated its 107-node model against measurements (its section 7.3), not the seven-node 'simple model' the plant implements — the plant's checked property is its steady state. The pack's transient accuracy therefore inherits the plant's unvalidated dynamics, and every number in this card is estimator-versus-plant inside simulation, never estimator-versus-reality. 
  (evidence: I08-1 plant module docstring ('the transients have no published check for this model'); Kylander 1995 section 7.3; D-07 proposal's fidelity-gap statement)
- **The two-node fit is pinned to one operating point** — The four fitted constants reproduce the plant's observable winding temperature at the worked example's point (48.8 Hz, 26.7 N*m) under the D-07 protocol, with a structural residual: two nodes cannot carry the seven-node network's spread of time constants, so the D-07 basis fit's ~2 K RMSE is a floor at that point. Off the fitted point the two-node structural error is unmeasured; the D-07 gates (3.0 K RMSE / 8.0 K peak, LEAST CERTAIN) settle at the first holdout run across the scenario set. 
  (evidence: acceptance/metrics.yaml packs.motor comments (D-07); fitted-parameter provenance)
- **The plant's labeled assumptions shape the truth the pack was fitted to** — The seven-node plant states assumptions the thesis does not print, and the pack's fit inherits them as its truth: stator slot widths (8 mm at the slot bottom, 6 mm at the bore); the air-conductivity slope in the air gap (+0.29 %/K, replacing the thesis's inconsistent printed coefficient); the friction-and-windage routing (the fan carries it away, no node receives it); the rotor end-ring fin count (8); and the bearing masses (0.37 kg each, a 46 mm-bore deep-groove bearing). These shift the plant's transients — the property this pack was fitted against — while the checked steady state does not see the last two. 
  (evidence: I08-1 plant module docstring, 'Stated assumptions' section)
- **The bearing thermocouple is not consumed** — The machine carries three sensor channels — the winding's resistance-method reading, the frame thermocouple and the bearing thermocouple — and the pack consumes two: a two-node model has no bearing node, so the bearing channel has nothing to correct. It stays a plant-observability channel; a future pack that models the bearing path could use it. 
  (evidence: I08-2 model.py measurements note; the plant's outputs())
- **The supervision limit assumes insulation class F** — The default maximum winding temperature (155 degC) assumes an ABB class F insulation system — the ABB Motor Guide's stated general practice for low-voltage motors — because the Kylander thesis does not print this machine's insulation class. The assumption is flagged in the limit's source; an asset nameplate value overrides it. 
  (evidence: ABB Motor Guide (general practice); Kylander 1995 Appendix A (silent on the class))
- **The declared tested range excludes the light-load high-speed band** — The thesis measured the loaded high-speed corner never: above 69.9 Hz only the 17.7 N*m level has printed losses. The pack's declared domain is therefore the full-torque rectangle up to 69.9 Hz; operation in the light-load high-speed band is extrapolation and flagged by the engine's validity gate, even though the step validation still accepts the measured band's full envelope. 
  (evidence: Kylander 1995 Table 1's measured rows; I08-2 model.py domain())


### Model card — chiller-estimator `0.1.0` (pack key: `chiller`, device: chiller)

- **Evidence level:** E1 — the card's own disclaimers apply to every number in this package.
- **Intended use:** Estimating the coefficient of performance (with a stated 90 % interval), the condensing temperature and the condenser fouling resistance of a water-cooled screw chiller from its water-side and power measurements — in a read-only supervision role (no commands to equipment).
- **Model form:** Spec 5.1 chiller model: energy balance and reference curve. The evaporating temperature follows the clean-evaporator conductance balance; the measured COP (Q_ev/W, the flow-meter heat computation over the power meter) is inverted through the PINNED part-load efficiency curve eta(phi) = eta_full (1 - sigma (1 - phi)) to get the condensing temperature the measurements imply; the model's condensing temperature T_cw_mean + Q_cd (1/UA_cd + rho) is linear in the area-normalised fouling resistance rho, so a scalar Kalman filter tracks rho exactly (the innovation's sensitivity is Q_cd). State x = [rho] (K/W); inputs u = [Q_ev, W, T_chw_out, T_cw_in, T_cw_out]. The published ledger satisfies the first law Q_cd = Q_ev + W exactly.
- **Data sources and licences:** Cited public sources: Carrier 30XW-V catalog, preliminary performance data (model 30XW-V160: 566.6 kW, COP 5.67, IPLV 9.61; the 29.4 / 23.8 / 18.3 / 18.3 degC rating schedule), cited, not redistributed; and ANSI/AHRI Standard 551/591-2026 (SI) — equation 38 water specific heat, equation 22 IPLV part-load weights, Table 6 fouling allowances — cited by section and table, not redistributed. The TEMA fouled-service value 0.000176 m2*K/W is cited from public reproductions of the TEMA fouling-resistance table. No external data set is ingested. Parameters taken from the catalog or the standard are labelled with their source; placeholders are labelled 'assumption' — see each parameter's own source (REQ-PCK-02).
- **Simulator assumptions (stated, not facts):** The tested range rests on the I08-3 plant's labeled assumptions (AGENTS.md rule 5 — assumptions, not facts): design approaches at rating of 3.0 K (evaporator) and 4.0 K (condenser); design heat fluxes of 9 kW/m2 (evaporator) and 15 kW/m2 (condenser), which fix the heat-exchanger areas and give the fouling state its area-normalisation; 60 s water residence times per circuit; a fouling time constant of 90 days (no cited rate); a condenser fouling asymptote of 0.000176 m2*K/W (TEMA treated cooling-tower water) net of the AHRI rating allowance, and a clean evaporator (zero asymptote); and the quasi-steady refrigerant side. None of these is published for this machine.
- **Efficiency-curve pinning:** D-08: the efficiency curve is calibrated once at the published rating point (eta_full from the full-load COP; sigma fitted to the published IPLV through the AHRI part-load weights) and then PINNED — the pack never refits eta/sigma per scenario. The pinning is the point: with the curve left free, a fit hides fouling inside the efficiency curve (D-08 measured a free-fit drive the fouling estimate to zero), and 'changed operating conditions' swallows 'lower performance' — exactly what REQ-CHL-02 forbids. The only free health state is the condenser fouling resistance, tracked recursively.

**Does not claim:**

- Not proven on real equipment: the pack is validated only in simulation against the merged I08-3 chiller plant; it has never run against real hardware.
- No real-world accuracy: results are evidence level E1 (simulation) and must never be described as real-world accuracy.
- No commands to equipment: the pack estimates and supervises; it never sets or sends anything to the asset.
- No failure prediction or maintenance advice: fouling detection is a state estimate with stated uncertainty, not a maintenance decision.

**Known weaknesses:**

- **The estimator assumes a clean evaporator** — The evaporating temperature is reconstructed with the rated evaporator conductance — no evaporator fouling state exists. The plant's labeled fouling model covers the condenser (its evaporator asymptote is zero: a closed chilled-water loop stays clean), and REQ-CHL-02's scope is condenser-fouling detection. If an evaporator actually fouls, the pack attributes the loss to the condenser state or to the pinned curve, and the COP estimate degrades. 
  (evidence: I08-4 model.py clean-evaporator balance; the I08-3 plant's fouling scope)
- **Relative fouling error is unmeasurable while truth is near zero** — The condenser-fouling gate is a relative error, scored on scenarios where the truth fouling factor is at or near its asymptote. Early in life (truth near the clean value) a relative comparison against a near-zero denominator is meaningless; the tracker's estimate there is governed by its prior and should be read absolutely, not as a ratio. 
  (evidence: acceptance/metrics.yaml packs.chiller.condenser_fouling_factor_relative_error comment (D-08))
- **Beyond the tested envelope the estimate is extrapolated or withheld** — The tested range is the plant's: the four AHRI load fractions (25-100 % of rated) with condenser water 18.3-29.4 degC and flows at their full-load values. Below 25 % load the COP inversion is noise dominated (the tracker holds below 10 % of rated load); above rated load the plant's supply temperature floats unboundedly and no test covers the pack. Outside the declared domain the engine flags the estimate extrapolated or abstains — the corners are not tested. 
  (evidence: I08-4 pack.yaml and domain(); I08-3 plant's tested envelope and no-trip overload note)
- **Score at dt <= 10 s: the plant's 60 s steps sit on an Euler edge** — The sandbox's explicit-Euler water masses are stable and accurate at dt = 10 s, but the plant's 60 s default sits on an Euler stability edge where per-step COP oscillates (measured in the D-08 analysis). Pack scoring runs use dt <= 10 s; estimates scored at 60 s inherit the plant's oscillation, which is not a pack defect. 
  (evidence: D-08 analysis (2026-12-20), acceptance/metrics.yaml packs.chiller comments)
- **The pinned curve is a one-parameter shape, not a measurement** — The part-load second-law efficiency is linear in load fraction with one parameter fitted to the published IPLV — the machine has no public part-load efficiency curve. Between and beyond the four AHRI points the curve's shape is an assumption, and the pack's fitted sigma (0.054) is its own calibration, slightly different from the plant's (0.0605): each side fits independently to the same published IPLV. The conditioned-residual gate (2 %) carries this spread. 
  (evidence: I08-4 parameters.py calibration; the I08-3 plant's sigma fit; Carrier 30XW-V catalog IPLV)


## 5. Requirement coverage (the release's done condition)

`python scripts/factory/trace_reqs.py` reports these rows as the
build's only missing requirements at this commit:

```
  missing  REQ-CON-07  Breaking contract changes need a decision record and a major version increase.
  missing  REQ-SBX-11  Plants can be exported as FMUs for later hardware-in-the-loop use. (Waits for the test bench project.)
```

This is the done condition of BUILD_INSTRUCTIONS section 9, item 2:
**no missing item except those waiting for real data or an approval
rule.** REQ-CON-07 is an approval rule enforced by `CODEOWNERS`
(itself proven by a test); REQ-SBX-11 waits for the test bench
project (I06-6 and I06-7 wait for real data the same way).

## 6. Release 1.0 candidate (REQ-REL-01/02)

The candidate is **version 1.0.0**: a versioned Python package and a
container image built by CI from a tagged commit (REQ-REL-01), with
release notes that carry the changelog section, every wired pack's
model card, evidence levels and known weaknesses (REQ-REL-02) —
assembled by `statetwin.evaluation.release`, the I06-8 machinery,
unchanged here.

What this package adds to that machinery is this G4 evidence
document (docs/g4/), and a release-notes option to embed it beside
the G1 package: `assemble_release_notes(..., g4_evidence_path=...)`.
Passing it appends this document to `RELEASE_NOTES.md` — no gate
evidence is recomputed or re-judged, and the notes still fail
loudly when the changelog lacks the version's section.

- The tag `v1.0.0` is **not cut** by this pull request. Tagging and
  publishing are the owner's act, after the G4 gate decision this
  package supports.
- The `status: provisional` marker in `acceptance/metrics.yaml` stays
  as the owner left it: every pack's section is owner-approved as-is
  (D-05/D-07/D-08), so the marker describes the file's global status,
  not any pack's bounds. The owner may lift it at the G4 decision;
  this package changes nothing in the file.

## 7. What G4 does not close

Per BUILD_INSTRUCTIONS section 9: G2 stays open until real battery
data exists; G4's product-integration half stays open until
UptimeTwin runs the integration in production. Every pack remains
evidence level E1. Real-world accuracy is claimed nowhere in this
package.
