---
title: "FSF Digital Twin — API Reference (v1)"
---

Base path `/api/v1`. JSON request/response; errors use the envelope `{"error": {"code", "message", "details", "request_id"}}`. Authentication: in the default password-free mode (`AUTH_MODE=open`) no token is needed and every request gets `OPEN_ACCESS_ROLE`; `GET /auth/config` reports the mode. In `AUTH_MODE=login`, `POST /auth/login` returns a bearer token; SSE uses a short-lived `stream_token` query parameter. Interactive OpenAPI: `/docs`. Role column: minimum role (anonymous users have viewer rights when `DEMO_OPEN_ACCESS=true`).

| Method | Path | Min. role | Summary |
|---|---|---|---|
| GET | `/` | public / viewer | Root |
| GET | `/api/v1/health` | public / viewer | Health |
| GET | `/api/v1/meta` | public / viewer | Meta |
| POST | `/api/v1/auth/login` | public / viewer | Auth Login |
| GET | `/api/v1/calibration/literature` | public / viewer | Literature calibration register (published ranges, provenance, release 1.0 vs current, status, sources) |
| GET | `/api/v1/auth/config` | public | Auth mode (`open` or `login`) and the open-access role |
| GET | `/api/v1/auth/me` | public / viewer | Auth Me |
| POST | `/api/v1/auth/stream-token` | viewer | Stream Token |
| GET | `/api/v1/geometry/presets` | public / viewer | Geometry Presets |
| POST | `/api/v1/geometry/validate` | public / viewer | Geometry Validate |
| GET | `/api/v1/materials` | public / viewer | Materials |
| POST | `/api/v1/materials` | engineer | Materials Create |
| POST | `/api/v1/materials/validate` | public / viewer | Materials Validate |
| POST | `/api/v1/blend/optimize` | public / viewer | Blend |
| POST | `/api/v1/steady-state/solve` | public / viewer | Steady Solve |
| POST | `/api/v1/steady-state/inverse` | viewer | Steady Inverse |
| POST | `/api/v1/steady-state/sensitivity` | public / viewer | Steady Sweep |
| POST | `/api/v1/scenarios/tornado` | public / viewer | Scen Tornado |
| POST | `/api/v1/scenarios/pareto` | public / viewer | Scen Pareto |
| GET | `/api/v1/scenarios/library` | public / viewer | Scen Library |
| POST | `/api/v1/simulations` | operator | Sim Create |
| GET | `/api/v1/simulations` | public / viewer | Sim List |
| GET | `/api/v1/simulations/{sid}` | public / viewer | Sim Get |
| DELETE | `/api/v1/simulations/{sid}` | operator | Sim Delete |
| POST | `/api/v1/simulations/{sid}/step` | operator | Sim Step |
| POST | `/api/v1/simulations/{sid}/run` | operator | Sim Run |
| POST | `/api/v1/simulations/{sid}/pause` | operator | Sim Pause |
| POST | `/api/v1/simulations/{sid}/reset` | operator | Sim Reset |
| POST | `/api/v1/simulations/{sid}/inputs` | operator | Sim Inputs |
| POST | `/api/v1/simulations/{sid}/fault` | engineer | Sim Fault |
| GET | `/api/v1/simulations/{sid}/history` | public / viewer | Sim History |
| GET | `/api/v1/simulations/{sid}/measurements` | public / viewer | Sim Meas |
| GET | `/api/v1/simulations/{sid}/export.csv` | public / viewer | Sim Export |
| GET | `/api/v1/stream/{sid}` | viewer | Sim Stream — Server-sent events with monotonically increasing sequence numbers. |
| GET | `/api/v1/estimation/{sid}` | public / viewer | Est Get |
| POST | `/api/v1/estimation/{sid}/update` | operator | Est Update |
| POST | `/api/v1/estimation/reconcile` | public / viewer | Est Reconcile |
| POST | `/api/v1/estimation/calibrate` | engineer | Est Calibrate |
| POST | `/api/v1/ml/train` | engineer | Ml Train |
| GET | `/api/v1/ml/models` | public / viewer | Ml Models |
| GET | `/api/v1/ml/models/{model_id}` | public / viewer | Ml Model |
| POST | `/api/v1/ml/models/{model_id}/status` | engineer | Ml Status |
| POST | `/api/v1/ml/predict` | public / viewer | Ml Pred |
| GET | `/api/v1/ml/dataset/summary` | public / viewer | Ml Dataset |
| GET | `/api/v1/ml/evaluate/{model_id}` | public / viewer | Ml Eval Series — Time-ordered predictions on the dataset (physics vs hybrid vs lab) for plots. |
| GET | `/api/v1/mpc/config` | public / viewer | Mpc Get Config |
| PUT | `/api/v1/mpc/config` | engineer | Mpc Put Config |
| POST | `/api/v1/mpc/{sid}/toggle` | operator | Mpc Toggle |
| POST | `/api/v1/mpc/recommend` | viewer | Mpc Recommend |
| POST | `/api/v1/mpc/{sid}/decision` | operator | Mpc Decision |
| POST | `/api/v1/mpc/benchmark` | engineer | Mpc Benchmark |
| GET | `/api/v1/mpc/benchmark/reference` | public / viewer | Mpc Bench Ref |
| GET | `/api/v1/alarms/{sid}` | public / viewer | Alarms |
| POST | `/api/v1/alarms/{sid}/ack` | operator | Alarm Ack |
| POST | `/api/v1/alarms/{sid}/shelve` | operator | Alarm Shelve |
| GET | `/api/v1/data/tags` | public / viewer | Data Tags |
| GET | `/api/v1/data/tags.csv` | public / viewer | Data Tags Csv |
| GET | `/api/v1/data/templates/{name}` | public / viewer | Data Template |
| POST | `/api/v1/data/import` | engineer | Data Import |
| GET | `/api/v1/jobs/{jid}` | public / viewer | Job Get |
| POST | `/api/v1/jobs/{jid}/cancel` | operator | Job Cancel |
| GET | `/api/v1/audit` | engineer | Audit Log |
| GET | `/api/v1/runs` | public / viewer | Runs |

## Main request bodies

* `POST /steady-state/solve` — all fields optional (defaults = demo base case): `preset` (FSF-S/M/L), `dry_concentrate_tph`, `blend_lots[{lot_id,fraction}]` (fractions must sum to 1), `flux_tph`, `recycle_dry_tph`, `recycle_mode` (fixed/closed_loop), `purge_frac`, `oxygen_stream_Nm3h`, `oxygen_purity_mol_frac`, `air_stream_Nm3h`, `distribution_air_Nm3h`, `leakage_air_Nm3h`, `shaft_fuel_kgph`, `settler_burner_fuel_kgph`, `feed_temp_C`, `gas_preheat_C`, `geometry{...}`, `params{pathway, heat_loss_multiplier, shaft{...}, settler{...}, eq{...}}`.
* Response: `kpis`, `streams_in/out` (mass, species wt%, element wt%, enthalpy, gas analysis), `balances` (element/mass/energy residuals, acceptance), `thermochemistry` (extents, heats, activities, closures, properties, validity flags), `heat_losses`, `shaft` (profiles by size bin), `geometry`, `reconciliation`, `warnings`, `provenance`.
* `POST /steady-state/inverse` — `{base, targets{matte_grade_Cu_wt, T_matte_C, slag_Fe_SiO2_elemental, slag_SiO2_wt, enrichment_O2_mol_pct}, free_vars, enrichment_pref_pct, n_starts}`.
* `POST /simulations` — `{preset, inputs{}, dt_s, seed, mismatch, scenario, mpc_enabled, mpc_auto_apply}`; `POST /simulations/{id}/step {n}`; `/run {speed}`; `/inputs {changes{}}`; `/fault {tag, kind, value, rate_per_h}`.
* `POST /mpc/{id}/decision` — `{recommendation_id, decision: accept|reject, note}`; expired or superseded recommendations return 409.
* `PUT /mpc/config` — full MPC configuration (MVs, CVs, horizons, prices); validated, audited.
* `POST /data/import` — multipart file (.csv with units row, or .xlsx with `process_data` sheet).
