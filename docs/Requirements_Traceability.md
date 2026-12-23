---
title: "FSF Digital Twin — Requirements Traceability Matrix"
---

Requirement source: *Flash Smelting Furnace Master Prompt* (user specification) and the accompanying request. Status: **Met** = implemented and tested; **Partial** = implemented with a documented limitation; **Interface** = interface/mock only by design.

| # | Requirement | Implementation | Verification | Status |
|---|---|---|---|---|
| 1 | Industry-deployable twin, simulator and supervisory control for copper FSF (concentrate → matte) | backend `app/physics`, `app/control`, frontend 17 views | full test suites, e2e | Met |
| 2 | Distinguish FSF from flash converting / direct-to-blister / bath smelting / slag cleaning | scope note, over-oxidation flag in `steady_state.py` | `test_overoxidation_flagged_or_infeasible` | Met |
| 3 | Elemental mass balances at every time step | zone balances, independent recomputation; dynamic interval balance | `test_base_case_accepted`, `test_conservation_every_interval` | Met |
| 4 | Heat balance at every time step, no double counting of reaction heat | formation-enthalpy basis, energy residual per boundary, dynamic E_in/E_out/E_loss states | same tests; theory §5.1 | Met |
| 5 | Reactions with thermodynamics and kinetics; balanced reaction library; no parallel double counting | `domain/reactions.py`, `stoichiometry.py`, pathways, dependence report | `test_all_reactions_balanced_programmatically`, `test_core_reactions_independent` | Met |
| 6 | Heat supply and transfer, mass transfer, reaction kinetics (shaft) | `physics/shaft.py` (Sh=2 + Arrhenius, convection, radiation, dispersion, labile S) | `test_shaft_settler.py` | Met (fitted demo constants) |
| 7 | Dissolution kinetics / phase chemistry (Cu losses, magnetite) | `equilibrium.py`, settler CSTR relaxations, dynamic interface rates | trend tests, dynamic tests | Partial (demo closures) |
| 8 | Heat loss by coupled conduction, convection, radiation; furnace design; refractory thickness/properties | `energy.py`, `geometry.py` regions/layers/cooled fractions; freeze lining | `test_heat_loss.py` | Met |
| 9 | Different dimensions/capacities and operating parameters | presets FSF-S/M/L, editable geometry, `/geometry/validate`, 3D configurator | `test_geometry_presets_scale`, e2e | Met |
| 10 | Bigger picture of the furnace and plant flowsheet with all regions and parameters | views *Plant flowsheet*, *Furnace schematic*, *3D furnace* | screenshots 02–04 | Met |
| 11 | Inputs and outputs composition and weights, time trajectories in results and plots | steady stream tables (species/element wt%, t/h), dynamic trends (10 charts), CSV export | screenshots 05, 07 | Met |
| 12 | Commercial operator-desk look, many sections and plots | 17 views, KPI cards, ECharts, Three.js | screenshots 01–17 | Met |
| 13 | GUI = Python backend + CSS + Three.js, separate frontend and backend folders | two repositories | release ZIPs | Met |
| 14 | Deployable via two GitHub repositories and Render, FastAPI | `render.yaml` ×2, Deployment Guide | guide §5–7; clean-extract test | Met |
| 15 | Material library, assay reconciliation without silent normalisation | `materials.py`, `/materials`, validation | `test_materials.py` | Met |
| 16 | Inverse solver with identifiability and conflicting-target reporting | `solve_inverse` | `test_inverse_reaches_targets`, `test_conflicting_targets_reported` | Met |
| 17 | Dynamic multizone model, tapping, refractory dynamics, dust recycle delay | `physics/dynamic.py` | `test_dynamic.py` | Met |
| 18 | Instruments with noise/dead time/lab delay/faults | `adapters/synthetic.py`, tag dictionary | e2e, scenario faults | Met |
| 19 | State estimation with delayed assays, sensor diagnostics, observability | `estimation/observer.py` | `test_estimation.py` | Met |
| 20 | Data reconciliation and calibration with identifiability | `reconciliation.py`, `calibration.py` | `test_reconciliation_closes_balances`; calibration job | Met |
| 21 | ML soft sensors: leakage-safe splits, baselines, intervals, OOD gates, registry with integrity | `app/ml/*` | `test_ml.py`, API job test | Met |
| 22 | Advisory MPC with constraints, fallback, reason codes, validation, benchmark vs baseline | `app/control/*` | `test_mpc.py`, benchmark | Met |
| 23 | No plant write path; human-in-the-loop accept/reject; expiry | sessions `decide`, no write adapters | `test_no_plant_write_path_in_code`, 409 on stale | Met |
| 24 | Security: auth, roles, CORS allowlist, size/rate limits, audit, secrets via env | `services/auth.py`, `main.py`, `audit.py`, `config.py` | `tests/security` | Met |
| 25 | Persistence with migrations (SQLite / PostgreSQL) | SQLAlchemy models, Alembic `0001` | migration run (SQLite) | Partial (PostgreSQL not tested live) |
| 26 | Background jobs and streaming without blocking the event loop | `services/jobs.py`, thread-pool solves, SSE with resume | API tests | Met |
| 27 | CSV/Excel import with units and mapping; templates | `adapters/csv_excel.py`, `/data/*` | `test_data_import_validation` | Met |
| 28 | Historian / OPC UA read-only adapters | interfaces + mocks | `test_opcua_adapter_refuses_writes` | Interface |
| 29 | Licensed thermodynamic database connector | `LicensedThermoConnector` stub | — | Interface |
| 30 | Pitch and documentation | PPTX pitch deck, DOCX product documentation, guides, reports | delivered files | Met |
| 31 | Literature calibration (release 1.1): constants and base case checked against published plant/lab/model data, with a live register | `physics/literature.py`, `/calibration/literature`, view *Literature calibration* | `tests/unit/test_literature.py`, `test_literature_register_endpoint` | Met (3 parameters need site data) |
| 32 | Plant-cycle realism: hourly sampling, 1–2 h assay delay, unmeasured feeder-bias disturbance | `adapters/synthetic.py`, `services/tags.py`, `sessions.py` (`feeder_bias`) | `test_plant_cycle_settings`, `test_unmeasured_feeder_bias_scenario` | Met |
