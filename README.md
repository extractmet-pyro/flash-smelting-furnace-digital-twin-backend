# Flash Smelting Furnace Digital Twin — Backend (FastAPI)

First-principles digital twin, process simulator and **advisory** supervisory-control engine for a copper flash smelting furnace (concentrate → Cu–Fe–S matte, fayalitic slag, SO₂ off-gas, dust). Companion frontend: `flash-smelting-furnace-digital-twin-frontend`.

> SYNTHETIC DEMO DATA · ADVISORY ONLY · no write path to any plant system · plant identity anonymised (Industry-X).

## What is inside

* **Steady state** zone model (shaft → settler → uptake) with independent element/mass/energy residual checks, closed dust loop, inverse setpoint solver, sensitivity, tornado and trade-off studies.
* **Reaction-shaft particle model** (size bins, heating, labile-S release, diffusion + Arrhenius oxidation, over-oxidation of fines, dust elutriation).
* **Settler** closures: oxidic/sulfidic Cu dissolution, mechanical entrainment (Stokes/Schiller–Naumann), magnetite kinetics, liquidus/superheat, matte temperature from the matte-zone balance.
* **Heat losses** through multi-layer linings and water-cooled elements with freeze lining.
* **Dynamic multizone** plant (BDF), tapping, refractory nodes, dust-recycle delay, checkpoints.
* **Instruments** with noise, dead time, lab delays and faults; **EKF** with delayed assays; **reconciliation**; **calibration**.
* **ML soft sensors** (physics-residual gradient boosting, baselines, conformal intervals, OOD gates, integrity-checked registry).
* **Advisory LTV-MPC** (OSQP) with fallback reason codes, nonlinear validation and a closed-loop benchmark against PI and open loop.
* REST API + SSE, roles, audit trail, SQLAlchemy/Alembic, background jobs.

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env && set -a && source .env && set +a
alembic upgrade head
uvicorn app.main:app --reload --port 8000      # http://localhost:8000/docs
python -m pytest -q                            # 84 tests
```

Deployment on Render, environment variables and troubleshooting: **docs/Deployment_Guide.md**. Theory, assumptions and validation: **docs/Model_Theory_and_Validation.md**. Endpoints: **docs/API_Reference.md**.


## Literature calibration (release 1.1)

Constants and the base case are checked against published plant, laboratory and model data: `docs/Literature_Calibration.md`, the *Literature calibration* view, and `GET /api/v1/calibration/literature`. Three parameters (magnetite rate, matte–slag heat transfer, residence times) have no public data and must be fitted on site. See `CHANGELOG.md`.

## Access (password-free by default)

`AUTH_MODE=open` (default) — no login screen; everyone gets `OPEN_ACCESS_ROLE` (default `admin`). Anyone with the URL can operate the simulator, so use it for synthetic-data demos.
`AUTH_MODE=login` — usernames and passwords from `DEMO_USERS` (`user:password:role,...`).
Check the mode: `GET /api/v1/auth/config`.

## Scripts

* `python -m scripts.generate_demo_ml_dataset` — regenerate the synthetic ML dataset (seeded).
* `python -m scripts.run_mpc_benchmark --hours 4` — closed-loop benchmark → `docs/benchmark_results.json`.
* `python scripts/update_regression_reference.py` — deliberate regression-reference update.

## Licence / data

Demonstration software. Thermochemical coefficients are of standard-compilation magnitude and not re-verified against a licensed database; all closures marked *demo* require site calibration before engineering use.
