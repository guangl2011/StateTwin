# Battery pack observability report (I03-4, REQ-PCK-03)

Pack: battery-estimator 0.1.0 · evidence level E1 · generated from the code by `statetwin.twinpacks.bess.observability` (regenerate with `python -m statetwin.twinpacks.bess.observability`; a CI test fails when this file is stale).

## Question

Which states can the two sensors — terminal voltage and surface
temperature — determine, and where does determinability degrade?

## Method

1. **Response index per state.** At an operating point the pack is
   simulated over a 600 s window (dt = 1 s) twice: nominal, and with
   one initial state raised by its perturbation (SOC 0.05,
   polarisation voltage 0.1 V, temperatures 1 K). The difference
   between the two sensor-channel trajectories (terminal voltage,
   surface temperature — the last two `measure` channels are the
   states themselves, not sensors) is weighted by the inverse noise
   and summarised as the response amplitude of a matched detector in
   noise-sigma units. Verdicts: determinable >= 3, weak >= 1,
   otherwise undeterminable.
2. **Steady-state thermal separation.** At thermal steady state the
   core is separated from the measured surface only by q*Rcs with
   q = I^2*(R0+R1). When that separation is below the temperature
   noise, the core temperature is not separately determinable from
   the surface, whatever the filter does.
3. **Flat-OCV what-if.** The shipped pack uses a linear OCV
   placeholder with a constant slope, so the LFP plateau cannot
   appear in its own response; lens 1 is rerun with a reduced slope
   of plateau order to quantify the weak region the real LFP curve
   (I03-3) will introduce.

### Assumptions (no sourced sensor specification exists yet)

- Voltage sensor noise 20 mV standard deviation —
  assumption: a cell-level measurement chain including calibration
- Temperature sensor noise 0.5 K standard
  deviation — assumption
- 10 effectively independent noise samples over the
  600 s window — assumption: sensor error is dominated by a slowly
  drifting offset, so averaging a window does not reduce it much
- Plateau OCV slope 0.05 V across full SOC — assumption: the LFP
  flat region is of order 0.5-1 mV per % SOC; I03-3 replaces this
  with a cited curve
- Thermal parameters are the I03-2 assumptions (R0+R1 =
 1.50 mOhm, Rcs = 0.5 K/W)

## Results: response index over the operating grid

Grid: SOC 0.1, 0.3, 0.5, 0.7, 0.9 · current
-50.0, -25.0, -10.0, 0.0, 10.0, 25.0, 50.0, 100.0 A · ambient 298.15 K · cold start.

| State | Min index | Max index | Verdict range |
|---|---|---|---|
| soc | 11.6 | 11.6 | determinable |
| polarisation_voltage | 3.7 | 3.8 | determinable |
| core_temperature | 8.4 | 8.4 | determinable |
| surface_temperature | 6.1 | 6.1 | determinable |

The index is uniform across the grid: every equation in the shipped
pack is linear in the states, so a perturbation response does not
depend on the operating point. Operating-point-dependent weak
regions appear through nonlinearities the placeholders do not model
yet — quantified for the two known ones below.

Reading: the surface temperature is the only directly measured
state — the other three are inferred. The polarisation voltage has
the thinnest margin above the threshold (its response decays with
the 10 s time constant, so a shorter window would drop it to weak);
the core temperature is seen only through the slow surface response
and the weak OCV temperature coefficient
(-0.3 mV/K).

## Weak region 1: the flat part of the LFP voltage curve

Across most of its SOC window a real LFP curve is nearly flat:
with the plateau what-if slope (0.05 V across full SOC) the SOC
response index falls from 11.6 to
0.97 — past weak, into
undeterminable — and the flat region spans most of the SOC range.
There the state of charge cannot be determined from the terminal
voltage at this noise level and must not be published (with the
zero-slope bound the index is exactly
0.0: no sensitivity means undeterminable,
not a guessed value). The shipped linear OCV does not exhibit this
weakness — it is a known gap until I03-3 sources the real curve.

## Weak region 2: thermal steady state at low current

At steady state the core-surface separation is I^2*(R0+R1)*Rcs,
so it falls with the square of the current:

| Current (A) | Separation (K) | Verdict |
|---|---|---|
| 0 | 0.000 | undeterminable |
| 5 | 0.019 | undeterminable |
| 10 | 0.075 | undeterminable |
| 25 | 0.469 | undeterminable |
| 50 | 1.875 | determinable |
| 100 | 7.500 | determinable |

Above about 26 A the separation reaches one noise sigma;
below that — idling, standby, the low-current end of the domain — the
core temperature is not separately determinable from the surface
temperature at thermal steady state.

## What the pack publishes (REQ-PCK-03)

- `surface_temperature`: measured directly — publish everywhere.
- `polarisation_voltage`: determinable through its transient — publish.
- `soc`: publish on the shipped linear OCV, but the flat LFP region
  will push it to weak or undeterminable; the filter (I04) and the
  model card (I03-8) must carry the published-SOC restriction, and
  I03-3's curve decides where the boundary sits.
- `cell_core_temperature_max`: determinable in transients and above
 ~26 A at steady state; below that it degenerates to the
  surface temperature and must not be published separately.

## Limits of this report

- Evidence level E1: analysis of the estimator pack itself in
  simulation; no real equipment, no real-world accuracy claim.
- The response index assumes the stated noise model; a noisier or
  biased sensor chain lowers every index.
- Determinability here is about state observation, not parameter
  identification: a wrong R0 or Rcs biases what the filter infers
  even where the index is high.

## Provenance

| Test | Requirement |
|---|---|
| `tests/unit/test_bess_observability.py` | REQ-PCK-03 |
