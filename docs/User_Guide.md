---
title: "Copper Flash Smelting Furnace Digital Twin — User Guide"
subtitle: "Operator desk, simulator and advisory control · release 1.1.0 · Extractmet Private Limited"
---

> **Demonstration data.** All plant data in this release are synthetic. The simulated "true plant" deliberately differs from the model (heat loss ×1.08, over-oxidation ×1.12, droplet d50 470 µm instead of 500 µm) so that estimation and control are tested against model mismatch. The plant is anonymised as Industry-X. Closure constants are demonstration values that require site calibration.

> **Advisory only.** No part of the software writes to a DCS, PLC, historian or any plant system. "Accept" applies a recommendation to the simulated plant only.

# 1. Getting started

## 1.1 Signing in and roles

Open the frontend URL. The banner shows the backend status, the data mode (SYNTHETIC) and the advisory badge.

**Password-free (default).** With the backend set to `AUTH_MODE=open` there is no login: the top-right button reads **Open access · admin** and every feature is available. The role given to everyone is set by `OPEN_ACCESS_ROLE`.

**Login mode.** With `AUTH_MODE=login`, use **Log in** (top right). Four roles exist:

| Role | Can do |
|---|---|
| viewer | View every screen, trends and reports |
| operator | Run, pause and step the simulator; accept or reject MPC recommendations; acknowledge alarms |
| engineer | Everything above, plus steady/inverse solves, calibration, scenario runs, ML training, configuration changes |
| admin | Everything above, plus audit log and administration |

In login mode, demo accounts (`viewer/viewer-demo`, `operator/operator-demo`, `engineer/engineer-demo`, `admin/admin-demo`) exist only in development. A production backend refuses to start until `SECRET_KEY` and `DEMO_USERS` are set (Deployment Guide §6.3).

## 1.2 Layout of the desk

* **Left navigation** — 18 views grouped into Operate, Process engineering, Supervisory / AI and System.
* **Banner** — product name, data-mode badge, advisory badge, backend health, signed-in user.
* **Status bar** (bottom) — simulator controls: **Step**, **Step ×10**, **Run**, **Pause**, **Reset** and speed (steps/s), with alarm count and MPC status. Simulated time and sequence number appear in the banner. Every view reads the same simulation session, so trends started on one screen continue on another.
* **Live updates** arrive by Server-Sent Events; the desk falls back to polling if a proxy blocks them.

## 1.3 Typical workflow

1. Pick capacity and geometry on **3D furnace** or **Schematic** (FSF-S 50 t/h, FSF-M 100 t/h, FSF-L 170 t/h, or custom).
2. Choose the concentrate blend on **Materials**.
3. Solve the operating point on **Steady state** (forward or inverse).
4. Press **Run** and watch **Overview**, **Dynamic** and **Alarms**.
5. Inspect the zones on **Shaft**, **Settler**, **Heat & linings** and **Thermo**.
6. Check the estimator on **Estimation**, the soft sensors on **ML**, and decide on recommendations on **MPC**.
7. Test upsets on **Scenarios**.

# 2. Plant views

## 2.1 Overview

![Overview — KPIs, live trends and active alarms](screenshots/01_overview.png)

Headline KPIs (matte grade, matte and slag temperatures, offgas SO₂, O₂ coefficient, Cu recovery, heat loss, slag Cu), each with the estimator value and the latest lab assay where one exists. Below: live trends of grade, temperatures and offgas, and the active-alarm list. KPI tiles change colour at the alarm limits.

## 2.2 Flowsheet

![Plant flowsheet with live stream labels](screenshots/02_flowsheet.png)

The full plant: concentrate and flux bins, dryer, concentrate burner, reaction shaft, settler, uptake, waste-heat boiler, ESP, dust recycle, acid plant, matte to converting, slag to slag cleaning. Every stream label shows live flow, temperature and the main composition figure. Click a unit to jump to its detail view.

## 2.3 3D furnace

![3D furnace — orbit, section and capacity configurator](screenshots/03_furnace3d.png)

A Three.js model drawn from the current geometry: shaft, settler, uptake, burner, tap holes, linings and cooling elements. Particle sprites show the concentrate jet; matte and slag layers rise and fall with the bath levels; colours follow temperature. Controls: orbit (drag), zoom (wheel), cut-away section and view reset. The right panel edits the capacity preset and dimensions and re-solves the steady state with the new geometry.

## 2.4 Schematic

![Scaled schematic — regions, dimensions and linings](screenshots/04_schematic.png)

A 2D section drawn to scale with every region labelled (shaft, settler roof, side walls, slag line, matte zone, hearth, uptake), dimensions, lining layers and live temperatures and levels. The table lists each region's area, lining thickness, hot-face and shell temperatures, heat loss and freeze-lining thickness.

# 3. Process views

## 3.1 Dynamic

![Dynamic simulation and process trajectories](screenshots/05_dynamic.png)

Operator inputs (concentrate feed, O₂, air, flux, recycle dust, settler fuel) can be changed while the simulator runs. Trends show the "true plant", the estimator and lab assays (sampled at least hourly, released 1.5 h after sampling, as at Chagres) for matte grade, temperatures, slag chemistry, bath levels, offgas and the interval element and energy balance residuals. Tap events are marked. Every step closes the element balance (≈10⁻¹¹ %) and the energy balance (≈10⁻⁷ %).

## 3.2 Alarms

![Alarm list and event log](screenshots/06_alarms.png)

Advisory alarms by priority (urgent, high, medium, low) with hysteresis, acknowledgement, shelving and flood suppression; the active and shelved lists and the event journal. Sensor flags come from estimator innovation tests and CUSUM drift detection. Engineers can inject an instrument fault (bias, drift, freeze) on any tag to test the estimator. These alarms do not replace DCS alarms or protection systems.

## 3.3 Steady state

![Steady-state heat and mass balance](screenshots/07_steady.png)

**Forward** mode solves the furnace for given inputs. **Inverse** mode takes targets (matte grade, matte temperature, slag Fe/SiO₂, optionally offgas O₂) and finds O₂, air, flux and fuel, reporting degrees of freedom, active bounds and any target conflict. Results: every input and output stream with composition (wt%) and weight (t/h), element distribution between matte, slag, dust and gas, the energy balance by boundary, and the balance residuals recomputed independently from the final streams.

Base case, FSF-M, 100 t/h dry CONC-A (synthetic; release 1.1, recalibrated against published plant data — see 4.5):

| Output | Value |
|---|---|
| Matte | 46.69 t/h at 62.38 wt% Cu, 1256 °C |
| Slag | 50.22 t/h, 0.91 wt% Cu (0.62 dissolved + 0.29 entrained), Fe/SiO₂ 1.40, SiO₂ 30.8 wt%, Fe₃O₄ 8.3 wt%, 1279 °C |
| Offgas | 35,229 Nm³/h wet, 38.8 % SO₂ dry, 2.0 % O₂, 1199 °C at uptake exit (with 4,500 Nm³/h infiltration air) |
| Dust | 6.51 t/h (5.6 % of feed) |
| Oxygen | 174.8 Nm³/t, enrichment 53.5 %, utilisation 99.5 % in the furnace (96.2 % including uptake leakage) |
| Heat | furnace losses 7.38 MW (266 MJ/t), uptake 1.67 MW, recoverable at WHB 14.0 MW; slag-line freeze lining ≈ 40 mm |
| Balances | element ≤ 2×10⁻¹⁴ %, energy 2×10⁻⁸ % (furnace), 4×10⁻⁶ % (uptake) |

## 3.4 Materials

![Materials and blend](screenshots/08_materials.png)

Concentrate, flux and recycle-dust lots with assays, moisture and particle size; the bounded mineral expansion computed from each assay, with every adjustment reported. The blend optimiser (linear programme) chooses lot fractions to maximise contained Cu within limits on Cu, SiO₂, As and S/Cu. Engineers can add or revise lots and import process or lab data from CSV or Excel; unit mismatches are rejected.

## 3.5 Shaft

![Reaction shaft profiles](screenshots/09_shaft.png)

Axial profiles along the shaft: gas and particle temperatures by size bin, O₂ and SO₂ concentrations, sulfur removal and particle conversion, overoxidation of fines and the dust elutriated. Shows where ignition happens and how much oxygen reaches the settler.

## 3.6 Settler

![Settler — slag chemistry, losses and residence](screenshots/10_settler.png)

Matte and slag inventories and residence times, dissolved and entrained Cu, magnetite against saturation, slag liquidus and superheat, droplet settling curve, tap-hole flows and levels against the tapping band.

## 3.7 Heat & linings

![Heat losses by region and lining profiles](screenshots/11_heat.png)

Heat loss by region (shaft wall and roof, settler roof and walls, slag line, matte walls, hearth, uptake), split between the shell path (lining conduction, then natural and forced convection plus radiation from the shell) and the water-cooled copper path. Temperature profiles through each lining, the region table (areas, hot-face and shell temperatures, heat flux, water flow and ΔT), slag-line freeze-lining thickness and the transient refractory node temperatures from the dynamic model.

## 3.8 Thermo

![Thermochemistry](screenshots/12_thermo.png)

Oxygen and sulfur potentials (log pO₂, log pS₂), FeO activities, slag and matte liquidus and superheat; reaction extents and heats by zone with their equations; element distribution to matte, slag, gas and dust; matte and slag compositions; and the closure values (Cu₂O and magnetite equilibrium constants, activities and activity coefficients).

# 4. Analysis and control views

## 4.1 Estimation

![State estimation, reconciliation and calibration](screenshots/13_estimation.png)

The EKF estimate against the true plant and the lab assays, the slow parameters it tracks (heat-loss and oxygen-supply mismatch), innovation tests with rejected measurements, CUSUM sensor-drift flags, and the observability ranking. **Reconcile** adjusts measured flows and assays so that Cu, Fe, S and SiO₂ balances close and reports the χ² gross-error test. **Calibrate** fits the bounded model parameters on a chosen window (engineer).

## 4.2 ML

![Hybrid ML soft sensors](screenshots/14_ml.png)

Soft sensors for matte Cu, slag Cu, slag Fe₃O₄ and matte temperature. Each predicts the residual between the lab value and the physics model. The screen shows the model registry with data hashes, lab against physics and hybrid predictions with the 80 % interval over the held-out campaign, RMSE by method against physics-only, persistence and ridge baselines, and permutation importance (contribution, not causation). Inputs outside the training range fall back to physics. Training is engineer-only; approval of a candidate model is role-gated and audited.

Held-out RMSE on the synthetic campaign:

| Target | Physics | Persistence | Ridge | Hybrid | Coverage (80 %) |
|---|---|---|---|---|---|
| Matte Cu, wt% | 0.445 | 0.516 | 0.378 | 0.417 | 0.84 |
| Slag Cu, wt% | 0.693 | 0.179 | 0.267 | 0.221 | 0.77 |
| Slag Fe₃O₄, wt% | 1.118 | 0.864 | 1.137 | 0.806 | 0.78 |
| Matte T, °C | 30.4 | 12.0 | 13.7 | 11.9 | 0.77 |

Persistence beats the hybrid model for slag Cu and ties it for matte temperature on this data set, and interval coverage is below the 80 % target for slag Cu, Fe₃O₄ and matte temperature. Both are shown rather than hidden.

## 4.3 MPC

![Advisory MPC](screenshots/15_mpc.png)

The recommendation panel lists the suggested O₂, air, flux and fuel moves with their limits, the predicted trajectories of matte grade, temperature, Fe/SiO₂ and offgas over the 90-minute horizon, the active constraints and reason codes. A recommendation expires after 300 s. Before publication it is checked on the nonlinear model; if that check fails, no recommendation is shown and the reason is given. **Accept** applies the moves to the simulated plant; **Reject** records the decision with an optional note. Both are audited.

Benchmark (release 1.1; 4 h blend change, mismatched plant, same estimator and instruments, 1.5 h assay delay):

| Metric | Open loop | PI + feed-forward | Advisory MPC |
|---|---|---|---|
| IAE matte grade, wt%·h | 1.76 | 0.65 | 1.42 |
| IAE matte T, K·h | 32.5 | 20.7 | 16.5 |
| Oxygen used, kNm³ | 56.4 | 58.8 | 58.3 |
| Settler fuel used, t | 0.24 | 0.25 | 0.13 |
| Cu to slag, t | 2.41 | 2.43 | 2.54 |
| Offgas limit violations | 0 | 65 | 0 |
| MPC solve time p50 / p95, s | — | — | 0.11 / 0.53 |

MPC controls temperature best, uses half the settler fuel and never exceeds the off-gas limit; PI tracks matte grade more tightly in this scenario. One scenario and one seed, simulation only; not a performance guarantee.

## 4.4 Scenarios

![Scenario library, tornado and Pareto](screenshots/16_scenarios.png)

Eleven scripted upsets: baseline, blend change, feed ramp, oxygen-purity drop, recycle surge, heat-loss increase, SO₂ analyser bias, matte assay bias, tap-hole block, unmeasured dust-feeder over-delivery (+50 %, the dominant disturbance found at Chagres), overblow. **Start session** replaces the current simulation with that scenario. The tornado chart (12 converged steady solves) ranks the effect of ±5 % input changes on a chosen output; the oxygen-supply trade-off (7 solves) shows grade against slag Cu, Cu recovery and matte temperature.

## 4.5 Literature calibration

![Literature calibration register](screenshots/17_calibration.png)

Release 1.1 checks every key constant and base-case output against published plant (P), laboratory (L) or model (M) data. For each entry the register shows the release 1.0 value, the value now used (read live from the model), the published range with provenance, a status — *literature* (set or fitted to a published anchor), *in range* (inside the published plant range) or *site* (no public data: fit to the customer's plant) — and numbered sources. The same table is available as `GET /api/v1/calibration/literature` and in the document *Literature Calibration Register*.

## 4.6 System & help

![System, data dictionary and help](screenshots/18_admin.png)

Service status (API base, model version, uptime, sessions, data mode, plant write path: none), internal units, roles and what each may do, the key equations, the tag dictionary (unit, noise, dead time, sample period for every tag) and the limitations to read before use. The audit log is available through the API (admin).

# 5. Data exchange

* **Import** — lots and historian extracts in CSV or Excel (tag dictionary in `docs/tag_dictionary.csv`).
* **Export** — every table can be downloaded as CSV; the steady-state result as JSON; session trends as CSV.
* **API** — every screen uses the documented REST API (API Reference), so results can be pulled into other tools.

# 6. Limits of this release

* Synthetic data only; no plant has been calibrated.
* Built-in thermochemical data are literature values with provenance flags; a licensed database connector is defined but not supplied.
* Settler closures (dissolution, entrainment, magnetite) are correlations with demonstration constants.
* Historian and OPC UA adapters are read-only stubs; live connection needs an OT security review.
* One backend worker holds simulation sessions in memory (Deployment Guide §11).
