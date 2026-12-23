---
title: "Literature Calibration Register — Copper FSF Digital Twin"
subtitle: "Release 1.1.0 · published plant, laboratory and model data behind each constant"
---

> **Basis.** FSF-M base case, 100 t/h dry CONC-A, synthetic demonstration data. Published anchors come mostly from single plants (Chagres, Huelva) and do not transfer automatically. Parameters marked **site** have no public data and must be fitted to the customer's plant data before engineering use.

# 1. What changed in release 1.1

| Area | Release 1.0 | Release 1.1 | Evidence |
|---|---|---|---|
| Shaft kinetics | single Arrhenius pair, k₀ = 1.8×10⁵ m/s (ignition 1082 K); labile S released on a linear 800–1100 K ramp | k₀ = 9.0×10⁵ m/s fitted to ignition 962 K (D₅₀, air); labile S released at 208 kJ/mol first-order rate; post-ignition O₂ film-diffusion control | Chaubal & Sohn 1986; Sohn & Chaubal 1993; Sohn 2014 |
| Dust | 7.9 % of feed (carryover coefficient 0.18) | 5.6 % of feed (0.125) | 5–6 % flash smelting (Chen et al. 2020; Taskinen & Jokilaakso 2021) |
| Slag Cu split | 0.21 dissolved + 0.81 entrained | ≈ 0.62 dissolved + 0.29 entrained | dissolved-dominant (Liao et al. 2022; FactSage D(Cu) 63, Bacedoni et al. 2020) |
| Slag SiO₂ | 35 wt% (flux 12.5 t/h) | ≈ 31 wt%, Fe/SiO₂ 1.40 (flux 10.5 t/h, rebalanced gangue) | 27–32 % (Chagres, Huelva) |
| Heat loss | per-region physics, no plant anchor; FSF-L 309 MJ/t | shaft/uptake accretion + refitted gas film coefficients; FSF-L ≈ 226 MJ/t (about 3 % above the band), FSF-M ≈ 266 MJ/t; slag-line freeze lining ≈ 40 mm | 205–219 MJ/t at 155–165 t/h (Huelva) |
| Offgas | 41.6 % SO₂ dry, leakage 3000 Nm³/h | ≈ 38.8 % SO₂ dry, leakage 4500 Nm³/h | 30–40 % (Kennecott) |
| Operating point | 54.1 % enrichment, T_matte 1236 °C | ≈ 53.5 % enrichment, T_matte ≈ 1256 °C; MPC targets 1255 °C, Fe/SiO₂ 1.40 | Huelva 50.1–53.8 %; Chagres target 1255 °C |
| Plant cycle | lab samples at tap openings, released after 45/60 min | at least hourly sampling, 1.5 h release delay; covariance projected PSD | Chagres: hourly sampling, 1–2 h delay (Bergh et al. 2012) |
| Disturbances | 10 scenarios | + unmeasured dust-feeder over-delivery (+50 %) | Chagres dust dosing = 72 % of feed variance |
| Register | — | live register in the GUI (System → Literature calibration) and API `GET /api/v1/calibration/literature` | — |

# 2. Register

Counts: 10 set or fitted to literature · 10 inside published plant range · 3 require site calibration. Provenance: P plant, L laboratory, M model.

| Parameter | Unit | Release 1.0 | Release 1.1 | Published | Prov. | Status | Ref. |
|---|---|---|---|---|---|---|---|
| Surface rate pre-exponential k0 | m/s | 1.80e+05 | **9.00e+05** | no comparable published basis; fit to ignition | L | literature | [1] |
| Ignition temperature, D50 particle in air | K | 1082.0 | **962.0** | ~960 K chalcopyrite; 673-1073 K concentrates | L | literature | [1] [2] |
| Surface activation energy | kJ/mol | 120.0 | **120.0** | 71 (754-873 K) - 215 (<754 K) | L | in range | [3] |
| Labile-S decomposition activation energy | kJ/mol | — | **208.0** | 208 (> 873 K), A = 6.52e8 cm2/min with 1/d2 | L | literature | [3] |
| Total dust | % of dry feed | 7.930 | **5.567** | 5-6 % flash smelting; ~5 % Outotec FSF; 3-15 % range | P | literature | [4] [2] [5] |
| O2 utilisation, furnace boundary | % | 98.70 | **99.51** | free O2 at settler roof essentially zero at nominal load | P | in range | [2] |
| Slag SiO2 | wt% | 35.00 | **30.84** | 27-32 (Chagres), 27.5-30 (Huelva) | P | literature | [6] [7] |
| Slag Fe/SiO2 | - | 1.190 | **1.401** | 1.0-1.43 (Chagres); orthosilicate ~1.7 | P | in range | [8] [2] |
| Slag Cu, total | wt% | 1.020 | **0.911** | 0.8-1.2 (Chagres); ~1 (Outotec FSF); 1.2 (Chinese FSF) | P | in range | [6] [7] [9] |
| Slag Cu, dissolved | wt% | 0.210 | **0.616** | dissolved-dominant: ~0.5-0.8 at 60-65 % matte; FactSage D(Cu) 63 at 62 % matte | P/M | literature | [9] [7] [10] |
| Slag Cu, entrained matte | wt% | 0.810 | **0.294** | ~0.2-0.5; plant-specific (Pirdop 39 % of loss in droplets) | P/M | literature | [11] [12] |
| Activity coefficient CuO0.5 | - | 2.500 | **2.500** | 1.4-3.1 (authors disagree) | L | in range | [13] |
| Matte temperature | degC | 1236.0 | **1256.2** | 1230-1280, target 1255 (Chagres); 1240-1300 | P | in range | [8] [6] |
| Slag minus matte temperature | K | 22.30 | **22.54** | ~20-50 (Chagres) | P | in range | [8] [6] |
| Reaction-shaft / settler gas temperature | degC | 1298.0 | **1318.7** | 1300-1350 | P | in range | [2] |
| Offgas SO2 at uptake exit | vol% dry | 41.60 | **38.82** | 30-40 (Kennecott); 20-30 generic Outotec FSF | P | literature | [7] |
| O2 enrichment | % | 54.10 | **53.48** | 50.1-53.8 (Huelva log) | P | in range | [7] |
| O2 coefficient | Nm3/t | 174.7 | **174.8** | ~153 (Chagres, 59 % matte); 186-193 (Huelva, 63-67 %) | P | in range | [8] [7] |
| Furnace heat loss (shaft + settler) | MJ/t | 271.6 | **265.7** | 205-219 at 155-165 t/h (Huelva, operator balance) | P | literature | [7] |
| Magnetite relaxation constant k_mag | 1/s | 2.00e-04 | **2.00e-04** | no published value | - | site |  |
| Matte-slag heat transfer coefficient | W/m2K | 100.0 | **100.0** | no published value (1000 is bath-to-freeze-lining, different interface) | - | site | [14] |
| Matte assay delay / sampling | h | 0.750 | **1.500** | 1-2 h delay, hourly sampling (Chagres) | P | literature | [8] |
| Slag residence time | h | 6.300 | **6.286** | no public data | - | site |  |

Notes on individual entries:

* **Surface rate pre-exponential k0** — Refitted so the D50 particle ignites at ~960 K in air (Semenov criterion).
* **Ignition temperature, D50 particle in air** — Post-ignition oxidation is O2 film-diffusion controlled, so k0 only sets ignition.
* **Labile-S decomposition activation energy** — Replaces the linear 800-1100 K release ramp of release 1.0. Check the (1-X) exponent against the 1986 original.
* **Total dust** — Carryover coefficient 0.18 -> 0.125 (it multiplies the elutriable fraction, so it is not itself a feed fraction).
* **O2 utilisation, furnace boundary** — Falls at high feed rate in the shaft model (ignition delayed).
* **Slag SiO2** — Silica flux 12.5 -> 10.5 t/h; CONC-A gangue rebalanced (SiO2 6.2, Al2O3 2.6, CaO 1.4, MgO 1.2 wt%).
* **Slag Cu, dissolved** — Sulfidic term recalibrated: 0.59 wt% at 62 % matte, rising with grade (silica-side trend; FSF slag a(SiO2) 0.6-0.7).
* **Slag Cu, entrained matte** — Droplet sigma_g 2.2 -> 2.1; d50 500 um kept as settler-inlet population (CFD 200-400 um).
* **Activity coefficient CuO0.5** — Replace by the Shishin/Hidayat/Jak quasichemical database for engineering use.
* **Matte temperature** — MPC target 1235 -> 1255 degC.
* **Slag minus matte temperature** — h_ms itself has no published value.
* **Offgas SO2 at uptake exit** — Infiltration air 3000 -> 4500 Nm3/h (plant-specific; measure on site).
* **Furnace heat loss (shaft + settler)** — Area-based: shaft/uptake accretion (hot face 1150/1100 degC) and refitted gas-side film coefficients. FSF-L at 170 t/h gives ~226 MJ/t (about 3 % above the band); smaller furnaces lose more per tonne. Slag-line brick assumed worn to a 10 % remnant behind a freeze lining.
* **Magnetite relaxation constant k_mag** — Fit to Satmagan trends after O2-coefficient steps.
* **Matte-slag heat transfer coefficient** — Fit to measured slag-matte temperature difference.
* **Matte assay delay / sampling** — Assays now sampled at least hourly and released after 1.5 h.
* **Slag residence time** — Derive from bath soundings and tap logs.

# 3. Still open (no public data)

* Magnetite relaxation constant k_mag — fit to Satmagan trends after O₂-coefficient steps.
* Matte–slag heat transfer coefficient h_ms — fit to the measured slag–matte temperature difference.
* Slag and matte residence times, tap-hole practice, bath-level bands — from tap logs and soundings.
* Regional heat-loss split — from cooling-water ΔT × flow per circuit.
* Waste-heat-boiler recovery — from boiler steam balance.
* Magnetite saturation at the twin's pO₂ and pSO₂ — compute with FactSage/MTDATA (the built-in estimate is unverified).
* Step-response time constants of grade and temperature — from plant step tests in shadow mode.

# 4. Sources

1. Sohn & Chaubal, The ignition and combustion of chalcopyrite concentrate particles under suspension-smelting conditions, Metall. Trans. B 24B (1993) 975-985 — https://doi.org/10.1007/BF02660989
2. Taskinen & Jokilaakso, Reaction sequences in flash smelting and converting furnaces: an in-depth view, Metall. Mater. Trans. B 52B (2021) 3524-3542 — https://doi.org/10.1007/s11663-021-02283-7
3. Chaubal & Sohn, Intrinsic kinetics of the oxidation of chalcopyrite particles under isothermal and nonisothermal conditions, Metall. Trans. B 17B (1986) 51-60 — https://doi.org/10.1007/BF02670818
4. Chen, Zhao, Taskinen et al., Metall. Mater. Trans. B (2020): flue dust 5-6 % (flash) vs 2-3 % (bottom blowing)
5. Schlesinger, King, Sole & Davenport, Extractive Metallurgy of Copper, 5th ed., Elsevier 2011
6. Parada, Parra & Wilkomirsky, Dynamic simulation of a flash furnace, Can. Metall. Q. 43(4) (2004) 561-570 — https://doi.org/10.1179/cmq.2004.43.4.561
7. Bacedoni, Moreno-Ventas & Rios, Copper flash smelting process balance modeling, Metals 10 (2020) 1229 — https://doi.org/10.3390/met10091229
8. Bergh, Cornejo, Romero & Sulzer, Improving copper matte grade control in a concentrate flash furnace, IFAC MMM 2012 Workshop, Gifu, 13-18 — http://congres.cran.univ-lorraine.fr/2012/MMM2012/papers/0004_MoAT1-03.pdf
9. Liao, Liao & Zhao, Comparison of copper smelting slags between flash smelting furnace and bottom-blowing furnace, TMS 2022 — https://doi.org/10.1007/978-3-030-92388-4_22
10. Hidayat, Fallah-Mehrjardi, Hayes & Jak, gas-slag-matte-spinel equilibria in the Cu-Fe-O-S-Si system, Metall. Mater. Trans. B (2018); reviewed in Miner. Process. Extr. Metall. Rev. (2022) — https://doi.org/10.1080/08827508.2022.2047966
11. Genevski & Stefanova, Dispersed matte droplets in industrial slag melts from flash smelting furnace (2008) — https://www.researchgate.net/publication/272249671
12. Jylha, Khan & Jokilaakso, Computational approaches for studying slag-matte interactions in the flash smelting furnace settler, Processes 8 (2020) 485 — https://doi.org/10.3390/pr8040485
13. Henao et al. (UQ), activity coefficient of CuO0.5 in iron-silicate slags, Molten Slags 2012, paper W079 — https://www.pyrometallurgy.co.za/MoltenSlags2012/W079.pdf
14. Tenova, Design, construction and performance of the copper cooling system of the first ISACONVERT furnace (2024) - cross-technology freeze-lining data — https://tenova.com

Additional sources used for context: Chaubal & Sohn (1986) rate form recovered from a secondary extract — check the (1 − X) exponent against the original before engineering use; Davenport/Schlesinger table values read from extracts.
