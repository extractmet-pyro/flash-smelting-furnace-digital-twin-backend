---
title: "Copper Flash Smelting Furnace Digital Twin — Model Theory, Assumptions and Validation"
subtitle: "Release fsf-twin-1.1.0 · synthetic demonstration data · Industry-X (anonymised)"
---

# 1. Scope and boundaries

The twin represents a **suspension (flash) copper smelting furnace** that converts dried sulfide concentrate, silica flux and recycled dust, with oxygen-enriched process gas, into a **Cu–Fe–S matte**, a **fayalitic slag**, **SO₂-rich off-gas** and **dust**. Three zones are modelled with separate balances:

| Zone | Contents | Time base |
|---|---|---|
| A — reaction shaft | concentrate burner, particle heating, labile-S release, oxidation, dust elutriation | sub-second (quasi-steady closure) |
| B — settler | gas space, slag layer, matte layer, slag–matte interface reactions, entrainment, tapping, linings | minutes–hours |
| C — uptake | residual S₂ combustion, SO₃ formation, dust sulfation and FeS oxidation, wall heat loss | seconds (algebraic) |

Energy boundaries: (1) furnace = shaft + settler; (2) uptake, separate; (3) waste-heat boiler (WHB) reports *recoverable heat only* with an assumed efficiency (no boiler chemistry, no double credit). The plant-wide flowsheet (dryer, ESP, acid plant, converters, slag cleaning) is shown for context and is **not** modelled, except the conserved dust-recycle loop.

**Out of scope (explicitly distinguished):** flash converting, direct-to-blister flash smelting, bath smelting and electric slag cleaning. Oxygen supply that drives the matte to white metal is flagged as outside validity instead of being modelled as blister production.

# 2. Units and conventions

Internal SI basis: kmol, kmol/s, kg, kg/s, J, W, K, Pa (absolute). Normal gas reference 273.15 K, 101 325 Pa, ideal dry gas, 22.414 Nm³/kmol. Display units (t/h, °C, kPa(g), Nm³/h, MW, wt%, vol%) are converted only in `app/domain/units.py`. Moisture is wet-basis wt%; assays are dry basis.

# 3. Material representation and reconciliation

Assays may be elemental-plus-oxide or mineralogical. Elemental Cu–Fe–S assays are expanded by a **bounded normative mineral allocation** (chalcopyrite, bornite, chalcocite, covellite, pyrite, pyrrhotite, and magnetite only if Fe is in excess):

min ‖W_e(A x − b)‖² + ‖W_p(x_Cu − f_pref·Cu)‖² + w‖x_Fe3O4‖², x ≥ 0

Element rows dominate (weight 10⁴); the user's Cu-mineral preference is a soft target and any deviation > 2 % of Cu is reported. Assays are **never silently normalised**: the closure sum, the unassayed remainder (tracked as a conserved `OTHER` pool) and every adjustment are listed. Minor elements (Zn, Pb, As, Ni, Bi, Sb, Ag, Au) are conserved elemental pools with demo partition coefficients to matte/slag/dust/gas; their associated sulfur is not separated (limitation).

Example (demo concentrate CONC-A, 30 Cu / 28 Fe / 31 S): with the preference 90 % chalcopyrite / 10 % chalcocite the allocation closes Cu, Fe and S to < 10⁻⁴ relative with pyrite + pyrrhotite absorbing the excess Fe and S; with a 100 % chalcopyrite preference the allocation is infeasible without either changing the Cu split or adding oxygen as magnetite — the deviation is reported.

# 4. Conservation framework

For every zone: **n_out = n_in + N·ξ**, followed by explicit phase-split and entrainment streams (species amounts redistributed between phases, never created). The element matrix A (20 elements × 33 species) and the stoichiometric matrix N are built programmatically and **A·N = 0 is asserted for every reaction** (`/api/v1/meta`, unit test). The final balances are recomputed **independently** from the final stream objects:

* element residual per element, mass residual, and |n_out − n_in − N·ξ| (stoichiometric consistency);
* energy residual per boundary: ΣH_in − ΣH_out − Q_loss.

Acceptance: element and total mass ≤ 0.1 % of the larger of in/out; energy ≤ 0.5 % of the gross scale (|H| + |Q_loss|). Results that fail are returned with status `balance_not_accepted`, never coerced.

# 5. Thermochemistry

## 5.1 Enthalpy reference

Formation-enthalpy basis: h_i(T) = ΔH°f,i(298.15) + ∫Cp,i dT + Σ ΔH_transitions, with Kelley-form Cp = a + bT + c/T² per segment. Because every species carries its formation enthalpy, reaction heat is contained in ΣH_in − ΣH_out; **no separate heat-of-reaction term is added** (no double counting). Matte and slag components use a dissolved-liquid (supercooled) branch below their pure melting points; the fusion enthalpy of refractory oxides in slag is scaled by 0.5 (demo calibration, ±50 %). Mixing enthalpies of matte and slag are neglected (limitation; uncertainty of a few % of the slag heat content).

Sanity checks of the registry: liquid FeO at 1250 °C ≈ 1.2–1.4 MJ/kg above 298 K solid, liquid Cu₂S at 1200 °C ≈ 0.6–0.8 MJ/kg, 2FeS + 3O₂ → 2FeO + 2SO₂ with ΔH°₂₉₈ = −937.7 kJ — consistent with handbook magnitudes.

## 5.2 Data provenance

Coefficients are of the magnitude quoted in standard compilations (NIST-JANAF; Barin; Kubaschewski et al.). They were entered for this demonstration and **have not been re-verified line by line against a licensed database**; Cp coefficients of some sulfides and sulfates are approximate fits (flagged `fit-approx`). Inert pools are flagged `synthetic`. A licensed FactSage/HSC/Thermo-Calc connector can replace the registry through `ThermoService` (interface only; no proprietary data shipped).

## 5.3 Reaction library

| Id | Reaction | Zone | Closure |
|---|---|---|---|
| R1–R3 | 2CuFeS₂ → Cu₂S + 2FeS + ½S₂; Cu₅FeS₄ → 2.5Cu₂S + FeS + ¼S₂; 2CuS → Cu₂S + ½S₂ | shaft | complete decomposition |
| R4 | FeS₂ → FeS + ½S₂ | shaft | complete |
| R5 | S₂ + 2O₂ → 2SO₂ | shaft/settler/uptake | complete if O₂ available (gas-phase priority) |
| R6 | 2FeS + 3O₂ → 2FeO + 2SO₂ | shaft (+ settler surface) | kinetic shaft closure + O₂ balance |
| R7 | 3FeO + ½O₂ → Fe₃O₄ | shaft | over-oxidation of fines |
| R8 | 2Cu₂S + 3O₂ → 2Cu₂O + 2SO₂ | shaft | over-oxidation of fines |
| R9 | Cu₂O + FeS ⇌ Cu₂S + FeO | settler | equilibrium closure (dissolved Cu₂O) |
| R10 | 3Fe₃O₄ + FeS → 10FeO + SO₂ | settler | kinetic approach to equilibrium (CSTR) |
| R12 | SO₂ + ½O₂ → SO₃ | uptake | fraction of equilibrium |
| R13–R15 | CaCO₃ → CaO + CO₂; CH₄ combustion; H₂O(l) → H₂O(g) | shaft/burners | complete |
| R16f/d | dust sulfation (uptake) / sulfate decomposition (shaft) | uptake / shaft | fraction / complete |
| R17 | 3FeS + 5O₂ → Fe₃O₄ + 3SO₂ | uptake (dust only) | fraction |
| N1–N3 | net alternatives of R1–R3 with S₂ burnt | shaft | "net" pathway only |

Two pathways ("detailed" and "net") share the same thermochemical reference and are never mixed. Linear dependence is documented: R9 = (R6 − R8)/2 and R10 = ½R6 − 3R7 represent distinct settler steps, and each extent is fixed by exactly one closure; the core reaction set of each pathway is linearly independent (unit-tested). Fayalite (2FeO·SiO₂) is **bookkeeping only**.

# 6. Shaft kinetic closure

Particle population: Rosin–Rammler fit of D10/D50/D90 into 10 size bins; plug-flow gas along the shaft axis in 240 cells; burner dispersion as a mixing length; particle velocity = gas velocity + terminal velocity (Stokes with Schiller–Naumann) + decaying jet velocity.

* Heating: convection (Nu = 2) and wall radiation, semi-implicit exponential update coupled implicitly with the cell gas energy (stable for fines).
* Labile S released at a first-order rate dX/dt = (A/d²)·exp(−Eₐ,dec/RT_p)·(1 − X) with Eₐ,dec = 208 kJ/mol and A = 6.52×10⁸ cm²/min (Chaubal & Sohn 1986, sulfur-vaporisation regime above 873 K); the S₂ burns in the gas with priority over heterogeneous oxidation, so no free S₂ reaches the settler (Taskinen & Jokilaakso 2021).
* Oxidation rate per particle: r = A_p·C_O₂ /(1/k_m + 1/k_s), k_m = Sh·D_O₂/d (Sh = 2), k_s = k₀ exp(−Eₐ/RT_p); stage 1 FeS → FeO up to ω₁, stage 2 (over-oxidation) FeO → Fe₃O₄ / Cu₂S → Cu₂O up to ω₂; a retained fraction of reaction heat raises particle temperature; melting latent heat spread over 1350–1450 K.
* Dust: elutriation probability 1/(1 + (v_t/(c·u_uptake))⁴) × carry-over coefficient (0.125, fitted so that total dust is 5.6 % of dry feed; published 5–6 % for flash smelting).

The shaft model supplies **three ratios** to the conserved balances: shaft O₂ utilisation, over-oxidised share of heterogeneous O₂ and dust fraction (and the S₂ slip). Its internal heat bookkeeping is a closure and is not used in the furnace energy balance. After ignition the oxidation is O₂ film-diffusion controlled (Sohn 2014), so the surface Arrhenius pair only sets ignition: Eₐ = 120 kJ/mol lies between the 71 and 215 kJ/mol regimes of Chaubal & Sohn (1986), and k₀ = 9.0×10⁵ m/s is **fitted** so that the D₅₀ particle (32 µm) ignites at 962 K in air by the Semenov criterion — the published chalcopyrite ignition temperature is ≈ 960 K (Sohn & Chaubal 1993). Coarser particles ignite earlier (100 µm: 874 K). No CFD accuracy is claimed.

# 7. Settler closures

* **Oxidic Cu dissolution:** a_Cu₂O = a_Cu₂S·a_FeO /(K₉·a_FeS), x_CuO₀.₅ = √a_Cu₂O / γ_CuO₀.₅ (γ = 2.5, inside the measured 1.4–3.1 range of Henao et al. 2012). Matte activities from a regular solution (β = −8 kJ/mol, demo); a_FeO from a Lumsden-type FeO–SiO₂ regular-solution term (α = −41.8 kJ/mol, demo).
* **Sulfidic Cu:** 0.59·(grade/62)^1.5 wt%, calibrated so that losses are dissolved-dominant (≈ 0.6 wt% dissolved at 62 % matte; Liao et al. 2022, FactSage D(Cu) = 63 in Bacedoni et al. 2020) and rising with matte grade as in silica-saturated slags (FSF tapped slags have a(SiO₂) 0.6–0.7). The spinel-saturated minimum near 60–70 % matte (Hidayat et al. 2018) is not represented.
* **Mechanical Cu (entrainment):** log-normal matte droplets (d₅₀ = 500 µm settler-inlet population — CFD studies assume 200–400 µm; σ_g = 2.1, tuned so entrained Cu is 0.2–0.5 wt%); droplets with v(d)·τ_eff < h_slag report to slag; τ_eff = 0.6·τ_slag. Slag viscosity: Arrhenius × silica factor × Einstein–Roscoe solids correction from solid magnetite above the saturation estimate. Total slag Cu = dissolved + entrained, with no overlap.
* **Magnetite:** a_Fe₃O₄,eq from K₁₀; settler outlet n = (n_in + k_mag·τ·n_eq)/(1 + k_mag·τ) (k_mag = 2×10⁻⁴ s⁻¹; no published value — site calibration).
* **Liquidus / superheat:** demo slag liquidus correlation in Fe/SiO₂, Fe₃O₄ and refractory oxides; approximate Cu₂S–FeS pseudo-binary for matte.
* **Matte temperature:** matte droplets leave the slag at T_slag; the matte layer exchanges h_ms·A·(T_s − T_m) with the slag (h_ms = 100 W/m²K; no published value — fitted to the 20–50 K slag–matte difference reported at Chagres) and loses heat through hearth and lower walls — T_matte is an output, not an imposed offset. T_gas = T_slag + 40 K (closure).
* **Oxygen and sulfur potentials** are reported from FeS/FeO/SO₂ and SO₂ = ½S₂ + O₂ equilibria (base case log pO₂ = −8.3, log pS₂ = −1.1 atm).

# 8. Heat transfer and linings

Each region (shaft wall/roof, settler roof, settler gas walls, slag line, matte walls, hearth, uptake) is split into a refractory path and a water-cooled copper-element path with **explicit area fractions** (no overlap). Refractory path: multi-layer conduction with inner film coefficient, shell losing heat by convection and radiation (shell temperature solved). Cooled path: remnant brick + copper + water film; at the slag line a **freeze lining** forms when the slag is superheated, so the cooled flux equals h_in·(T_slag − T_liquidus) and the accretion thickness follows from the series resistance. On the cooled reaction-shaft and uptake walls a gas-side accretion grows until its hot face reaches 1150 °C and 1100 °C respectively (published shaft hot face ≈ 1200 °C, accretion at 1100–1200 °C; Taskinen & Jokilaakso 2021). Gas-side film coefficients (shaft 160, settler 100, uptake 80 W/m²K) were refitted so that the 170 t/h FSF-L furnace loses ≈ 226 MJ/t through the shaft and settler, about 3 % above the 205–219 MJ/t used at Atlantic Copper (Bacedoni et al. 2020). Smaller furnaces lose more per tonne (FSF-M ≈ 266 MJ/t), because losses scale with surface area, not throughput. At the slag line — the most corroded zone — the brick in front of the coolers is assumed worn to 10 % of its thickness, so a freeze lining (≈ 40 mm in the base case at 86 K superheat) carries the protection. Cooling-water temperature rise is predicted per circuit. In the dynamic model every lining layer is a lumped thermal node.

# 9. Steady-state solution method

Outer fixed-point iteration on the closures (shaft closure, Cu₂O, magnetite, entrainment, matte temperature) with a bracketed root (Brent) for the slag temperature that zeroes the furnace energy residual; under-relaxation after three iterations; convergence |ΔT| < 0.05 K. Typical solve 0.06–0.3 s. Closed dust-loop mode iterates the recycle composition to a fixed point with a purge fraction.

**Inverse problem:** bounded nonlinear least squares (trust-region reflective) on O₂ stream, process air, flux and settler fuel for targets (grade, T_matte, Fe/SiO₂, optionally enrichment, SiO₂), with three starts. Extra degrees of freedom are resolved by weak regularisation (minimum fuel, enrichment near a preference) and reported together with Jacobian singular values, rank, active bounds and sensitivities. Conflicting targets return `infeasible_or_conflicting_targets` with the misfit.

# 10. Dynamic model

States (≈45): matte species (Cu₂S, FeS); slag species (FeO, Fe₃O₄, SiO₂, Al₂O₃, CaO, MgO, Cu₂O, dissolved Cu₂S, entrained Cu₂S/FeS); matte and slag enthalpies; refractory node temperatures (15); cumulative tapped species, bath SO₂ release and energy in/out/loss for interval balance checks. Integration: SciPy BDF with Radau retry, 60 s supervisory step; tap events at step boundaries with level-band policy, Bernoulli tap-hole flow that cannot drain below the hole; matte-near-slag-tap-hole alarm. The shaft and uptake are quasi-steady per step; the gas-space energy closure delivers net heat to the slag surface. Inter-pool transfers carry enthalpy at the source temperature and cancel when summed. Dust loop: ESP catch → two-stage transport delay → bin → recycle (bounded by inventory) with purge. Checkpoints (JSON + SHA-256) allow exact restore.

**Measured conservation (60–240-step runs):** maximum element residual per interval ≈ 10⁻¹¹ %, energy residual ≈ 10⁻⁷ % of gross; the dynamic plant initialised from the steady state reproduces the steady T_matte within 0.1 K. Typical step cost 15 ms (plant only).

# 11. Instruments, estimation and reconciliation

Synthetic instruments add seeded noise, dead time (off-gas analyser 120 s), sampling periods, quality flags and injectable faults (bias, drift, stuck, dropout). Lab samples are taken at every tap opening and at least hourly, and released after 1.5 h (matte and slag), following the hourly matte sampling and 1–2 h assay delay reported at Chagres (Bergh et al. 2012). The covariance is projected onto the positive semi-definite cone after each delayed correction, which these longer delays require. An **unmeasured feeder bias** event (scenario `dust_dosing_bias`: the plant receives 1.5× the dust setpoint while the feeder signal shows the setpoint) reproduces the dominant disturbance found at Chagres (dust dosing, 72 % of feed variance).

**EKF** on the reduced model x = [M_matte, matte Cu, M_slag, slag Fe₃O₄, slag SiO₂, T_slag, θ_heat, θ_O₂]: the production rates and energy residual come from the first-principles steady model evaluated at the imposed temperature; θ_heat scales heat-loss coefficients and θ_O₂ the effective oxygen supply (slow random walks). Delayed measurements are processed against the stored prediction at their sample time and the correction is propagated with stored transition matrices; outliers are rejected by NIS > 12, drift is detected by CUSUM; observability rank and state sensitivity ranking are reported. **Reconciliation** adjusts flows and assays (weighted least squares, SLSQP) to close Cu, Fe, S and SiO₂ balances with a χ² global test and per-measurement gross-error flags; raw values are kept. **Calibration** is bounded and regularised toward priors, for a user-selected subset of parameters, with identifiability from the scaled Jacobian.

# 12. Machine learning

SYNTHETIC hourly dataset (1 200 h, 6 campaigns) generated by the true-plant model with hidden campaign parameters (heat-loss multiplier, over-oxidation scale, droplet size, γ_CuO₀.₅) and seeded label noise; SHA-256 recorded. Targets: lab matte Cu, slag Cu, slag Fe₃O₄ and matte dip temperature. Target form: label − physics − rolling mean of the last six *released* residuals ("anchored residual"). Features use only information available at prediction time (lagged released labels). Time-ordered splits with a 24-row gap; campaign 5 fully held out; three rolling-origin folds; scalers fitted on training data; permutation importance (contribution, not causation); 80 % intervals by quantile gradient boosting widened with split-conformal calibration (coverage reported empirically). Gates: range and Mahalanobis OOD, missing features, interval width → physics-only fallback.

**Held-out campaign RMSE (synthetic):**

| Target | Physics only | Persistence | Ridge residual | HGB residual | 80 % coverage |
|---|---|---|---|---|---|
| Matte Cu (wt%) | 0.445 | 0.516 | **0.378** | 0.417 | 0.84 |
| Slag Cu (wt%) | 0.693 | **0.179** | 0.267 | 0.221 | 0.77 |
| Slag Fe₃O₄ (wt%) | 1.118 | 0.864 | 1.137 | **0.806** | 0.78 |
| Matte T (°C) | 30.4 | 12.0 | 13.7 | **11.9** | 0.77 |

Reading (release 1.1 dataset, regenerated on the recalibrated physics; SHA-256 28ed37c2…): on an unseen campaign the hybrid models clearly beat physics-only, but simple persistence of the last released residual is better for slag Cu and equal for matte temperature. These baselines are kept visible so that ML is not over-sold. Coverage below 80 % on slag Cu and matte temperature shows the drift limitation of conformal intervals.

# 13. Advisory MPC

Linear time-varying MPC on the reduced model: finite-difference linearisation (re-anchored each cycle, re-linearised every third), steady-state target selection projecting operator targets onto the attainable set within MV bounds, condensed QP with move blocking (Np = 45 × 120 s = 90 min, 8 blocks), solved by OSQP with an SLSQP fallback. Cost: tracking (production-grade soft sensor, T_matte, Fe/SiO₂), move suppression, reference terms, normalised economic term (O₂, air, fuel, flux, Cu in slag), quadratic + linear slack penalties and terminal weight. Constraints: MV bounds and rates, enrichment window (linear in O₂/air), **hard** off-gas capacity (never softened), soft limits on Fe₃O₄, SO₂ minimum and CV ranges. Each candidate is validated block-wise on the nonlinear reduced model; only the first move is published, with predictions, uncertainty, active constraints, slacks, objective breakdown and reason codes (OK, STALE_DATA, BAD_QUALITY, ESTIMATOR_UNHEALTHY, INFEASIBLE, SOLVER_FAILURE, TIMEOUT, EXTRAPOLATION, VALIDATION_FAILED, MODE_BLOCKED). Recommendations expire after 300 s and are never replayed.

**Closed-loop benchmark** (release 1.1; 4 h, blend change at 1 h, true plant with +8 % heat loss, +12 % over-oxidation and smaller droplets than the models; same estimator and instruments; assays sampled hourly and released after 1.5 h; `docs/benchmark_results.json`):

| Metric (4 h) | Open loop | PI + feed-forward | Advisory MPC (applied in simulation) |
|---|---|---|---|
| IAE matte grade (wt%·h) | 1.76 | **0.65** | 1.42 |
| IAE matte temperature (K·h) | 32.5 | 20.7 | **16.5** |
| IAE slag Fe/SiO₂ (–·h) | 0.147 | **0.024** | 0.052 |
| Oxygen used (kNm³) | **56.4** | 58.8 | 58.3 |
| Settler fuel used (t) | 0.24 | 0.25 | **0.13** |
| Cu to slag (t) | **2.41** | 2.43 | 2.54 |
| Off-gas capacity violations (steps) | 0 | 65 | **0** |
| Total variation O₂ (Nm³/h) | 0 | 3,284 | 7,966 |
| MPC solve time p50 / p95 (s) | – | – | 0.11 / 0.53 |
| Cycles without recommendation | – | – | 0 |

Release 1.1 changes the picture compared with release 1.0. Both controllers now work at the higher 1255 °C temperature target and Fe/SiO₂ 1.40, with a larger base off-gas volume (infiltration air) and the longer, published 1.5 h assay delay. MPC gave the best temperature control (20 % lower error than PI), used half the settler fuel and kept the plant inside the hard off-gas limit, which PI exceeded for 65 steps (the limit is planned at 95 % of capacity to absorb model–plant mismatch). PI tracked matte grade and Fe/SiO₂ more tightly; MPC moved the MVs more and lost slightly more Cu to slag. Raising the MPC grade weight did not help (tested). A likely cause, not yet isolated, is the slower estimator correction with the 1.5 h assay delay; grade tracking is the first item for site tuning. Single scenario, single seed, synthetic data — not a performance guarantee.

# 14. Assumption register

| # | Assumption / closure | Status | Effect if wrong | How to replace |
|---|---|---|---|---|
| A1 | Thermo registry of compilation magnitude, not re-verified | demo | heat balance bias of a few % | licensed database connector |
| A2 | Mixing enthalpies of matte and slag neglected | simplification | slag enthalpy ±3–5 % | solution model |
| A3 | Refractory-oxide dissolution enthalpy = 0.5 × fusion | demo | small bias in T | calibrate on plant heat balance |
| A4 | Shaft kinetics k₀, Eₐ fitted | demo | O₂ split, dust, magnetite | shaft sampling, dust oxidation degree |
| A5 | Dust carry-over coefficient and velocity factor | demo | dust rate | dust weighing |
| A6 | Cu₂O Henrian coefficient, matte and slag interaction parameters | demo | dissolved Cu | slag Cu speciation |
| A7 | Sulfidic Cu correlation | demo | slag Cu | site data |
| A8 | Droplet size distribution, plug factor | demo | entrained Cu | slag microscopy / calibration |
| A9 | Magnetite rate constant (CSTR) | demo | slag Fe₃O₄ | Satmagan history |
| A10 | Slag liquidus and magnetite solubility correlations | demo | superheat, accretion | phase-equilibrium data |
| A11 | T_gas = T_slag + 40 K | closure | uptake T, losses | pyrometers |
| A12 | Inner film coefficients and refractory conductivities | demo | heat losses | cooling-water calorimetry |
| A13 | Minor-element partition, no hold-up in dynamics | demo | impurity balance | site partition data |
| A14 | Rectangular hearth, contact areas fixed at design levels (dynamics) | simplification | heat-loss trend with level | geometry from drawings |
| A15 | Draft treated as measured disturbance; leakage air (4 500 Nm³/h) enters at uptake | simplification | off-gas O₂ and SO₂ | draft/leakage measurement |
| A16 | Argon lumped with N₂ | simplification | negligible | — |
| A17 | Demo geometries FSF-S/M/L illustrative, not OEM | demo | all absolute values | site drawings |

# 15. Validation evidence (this release)

| Check | Result |
|---|---|
| A·N = 0 for all 20 reactions | max element residual 0 (exact), mass residual < 10⁻⁹ kg/kmol |
| Base case element balance | max 2.1×10⁻¹⁴ %; mass 1.5×10⁻¹⁴ %; stoichiometric consistency 2.8×10⁻¹⁷ kmol/s |
| Base case energy residual | furnace 1.8×10⁻⁸ %, uptake 3.7×10⁻⁶ % of gross |
| Trend tests | more O₂ → higher grade, higher T, higher dissolved Cu; more flux → lower Fe/SiO₂; higher heat loss → colder; finer feed → more dust; more viscous slag / shorter residence → more entrainment; thicker lining → less loss; higher superheat → more slag-line cooling load and thinner accretion |
| Inverse | targets 63 wt% / 1240 °C / 1.22 met within 0.5 wt%; rank ≥ 3; conflicting targets flagged |
| Capacity presets | FSF-S, FSF-M, FSF-L balances accepted |
| Dynamic conservation | element ≈ 10⁻¹¹ %, energy ≈ 10⁻⁷ % per interval; checkpoint restore exact |
| Estimator | delayed assay correction applied with propagation; outliers rejected; bad quality ignored; observability rank 8/8 with the full tag set |
| ML | leakage check passed; reproducible with fixed seed; tampered model file refused; OOD input → physics-only |
| MPC | bounds and rates respected; hard limit infeasibility → no recommendation; stale data, unhealthy estimator, extrapolation and timeout reason codes |
| Security | auth on write endpoints, roles enforced, CORS allowlist, size limit, production secret guard, no plant write path |

**Base case (FSF-M, 100 t/h dry CONC-A, synthetic, release 1.1):** matte 46.7 t/h at 62.4 wt% Cu; slag 50.2 t/h with 0.91 wt% Cu (0.62 dissolved + 0.29 entrained), Fe/SiO₂ 1.40, SiO₂ 30.8 wt%, Fe₃O₄ 8.3 wt% (saturation estimate 15.5 %, unverified); T_matte 1256 °C, T_slag 1279 °C, superheat 86 K; off-gas 35 200 Nm³/h wet with 38.8 vol% SO₂ dry and 2.0 % O₂ (4 500 Nm³/h infiltration); O₂ coefficient 175 Nm³/t at 53.5 % enrichment, furnace O₂ utilisation 99.5 %; dust 6.5 t/h (5.6 % of feed); direct Cu recovery 97.1 %; furnace heat loss 7.4 MW (266 MJ/t), uptake 1.7 MW, WHB recoverable 14.0 MW; shaft O₂ utilisation 99.1 %, over-oxidised share 10.1 %, D₅₀ ignition 962 K. Section 17 compares these values with published plant data. These numbers demonstrate internal consistency on synthetic data only — **they are not a plant validation**.

# 16. Site deployment validation plan

1. Collect two to four weeks of historian data, lab assays and material lots; map tags with the import wizard.
2. Reconcile steady windows; quantify gross errors and instrument bias.
3. Calibrate A3, A4, A8, A9, A12 (identifiable subset only) on half of the windows; validate on the other half and on a held-out campaign.
4. Shadow mode: estimator and MPC run on live (read-only) data; compare recommendations with operator moves; review alarms.
5. Acceptance: grade and temperature prediction errors within agreed bands, balance closure, operator acceptance; then advisory use with management of change.

# 17. Literature calibration (release 1.1)

Release 1.1 checks 23 constants and base-case outputs against published data: 10 are set or fitted to a published anchor, 10 fall inside published plant ranges and 3 (k_mag, h_ms, residence times) have no public data and need site calibration. The full register with sources is in the document *Literature Calibration Register* and live in the GUI (System → Literature calibration, API `GET /api/v1/calibration/literature`).

| Item | Release 1.0 | Release 1.1 | Published | Source |
|---|---|---|---|---|
| D₅₀ ignition (air) | 1082 K | 962 K | ≈ 960 K chalcopyrite | Sohn & Chaubal 1993 |
| Labile-S release | linear 800–1100 K | 208 kJ/mol first order | 208 kJ/mol above 873 K | Chaubal & Sohn 1986 |
| Dust | 7.9 % of feed | 5.6 % | 5–6 % | Chen et al. 2020; Taskinen & Jokilaakso 2021 |
| Slag Cu dissolved / entrained | 0.21 / 0.81 wt% | 0.62 / 0.29 wt% | dissolved-dominant; ~0.5–0.8 / 0.2–0.5 | Liao et al. 2022; Bacedoni et al. 2020 |
| Slag SiO₂ | 35.0 wt% | 30.8 wt% | 27–32 | Parada et al. 2004; Bacedoni et al. 2020 |
| Slag Fe/SiO₂ | 1.19 | 1.40 | 1.0–1.43 | Bergh et al. 2012 |
| T_matte; slag − matte | 1236 °C; 22 K | 1256 °C; 23 K | 1230–1280 (target 1255); 20–50 K | Bergh et al. 2012 |
| Offgas SO₂ dry | 41.6 % | 38.8 % | 30–40 % | Kennecott, via Bacedoni et al. 2020 |
| Enrichment | 54.1 % | 53.5 % | 50.1–53.8 % | Bacedoni et al. 2020 |
| Furnace heat loss, FSF-L 170 t/h | 309 MJ/t (incl. uptake) | 226 MJ/t (furnace; ≈ 3 % above band) | 205–219 MJ/t | Bacedoni et al. 2020 |
| Lab assay delay | 0.75–1 h | 1.5 h, hourly sampling | 1–2 h, hourly | Bergh et al. 2012 |

Caveats: the anchors are mostly single plants (Chagres, Huelva); Huelva's heat loss is an operator balance parameter, not a metered value, and it is not stated whether it includes the uptake; the Chaubal & Sohn rate form was recovered from a secondary extract and must be checked against the 1986 paper before engineering use.
