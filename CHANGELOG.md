# Changelog

## 1.1.0 — literature calibration (December 2026)

Constants and the base case were checked against published plant, laboratory and model data (see `docs/Literature_Calibration.md`).

**Physics**
- Reaction shaft: labile-sulfur release now a first-order rate with Ea = 208 kJ/mol and A = 6.52e8 cm²/min (Chaubal & Sohn 1986), replacing the linear 800–1100 K ramp; surface k0 refitted (1.8e5 → 9.0e5 m/s) so the D50 particle ignites at 962 K in air (published ≈ 960 K); new Semenov ignition diagnostic in the shaft output.
- Dust carryover coefficient 0.18 → 0.125: total dust 7.9 → 5.6 % of dry feed (published 5–6 %).
- Slag copper: sulfidic dissolution recalibrated (0.59 wt% at 62 % matte, rising with grade); droplet σg 2.2 → 2.1. Split 0.21 dissolved + 0.81 entrained → 0.62 + 0.29 wt% (dissolved-dominant, as published).
- Heat loss: gas-side accretion on cooled shaft (hot face 1150 °C) and uptake (1100 °C) walls; slag-line brick worn to a 10 % remnant behind a freeze lining (≈ 40 mm); gas film coefficients refitted. FSF-L at 170 t/h ≈ 226 MJ/t (published 205–219 MJ/t at Huelva).
- New KPI `oxygen_utilization_furnace_pct` (furnace boundary, excludes uptake leakage).

**Operating defaults**
- Silica flux 12.5 → 10.5 t/h; CONC-A gangue rebalanced → slag SiO2 30.8 wt%, Fe/SiO2 1.40.
- O2 14,200 → 14,100 Nm³/h and air 17,500 → 18,000 Nm³/h (enrichment 53.5 %); infiltration air 3,000 → 4,500 Nm³/h (SO2 38.8 % dry).
- MPC and inverse targets: T_matte 1235 → 1255 °C, Fe/SiO2 1.20 → 1.40. Hard off-gas limit planned with a 5 % back-off for model–plant mismatch; published moves are clipped to limits after the solve.

**Plant cycle and estimation**
- Laboratory samples at least hourly, released after 1.5 h (published 1–2 h).
- EKF covariance projected onto the PSD cone after each delayed correction.
- New scenario `dust_dosing_bias`: unmeasured dust-feeder over-delivery (+50 %).

**Product**
- Literature calibration register: `GET /api/v1/calibration/literature` and the new view *Literature calibration* (18 views).
- ML dataset regenerated, models retrained and MPC benchmark rerun on the recalibrated physics.
- 8 new backend tests (97 in total).

## 1.0.1 — password-free access
- `AUTH_MODE=open` (default): no login; `OPEN_ACCESS_ROLE` sets the role. `AUTH_MODE=login` restores passwords.

## 1.0.0 — first release
