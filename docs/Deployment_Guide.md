---
title: "Copper Flash Smelting Furnace Digital Twin — Deployment Guide"
subtitle: "Two GitHub repositories (FastAPI backend, Vite/Three.js frontend) on Render · release 1.1.0"
---

# 1. What you are deploying

| Component | Repository | Technology | Render service type |
|---|---|---|---|
| Backend API, physics engine, estimator, ML, advisory MPC | `flash-smelting-furnace-digital-twin-backend` | Python 3.12, FastAPI, NumPy/SciPy, scikit-learn, OSQP, SQLAlchemy/Alembic | Web Service (Python) |
| Operator desk (18 views) | `flash-smelting-furnace-digital-twin-frontend` | HTML/CSS/JavaScript (ES modules), Three.js 0.170, ECharts 5.5, Vite 5 | Static Site |

The frontend is a static bundle that calls the backend over HTTPS. All state (simulation sessions, runs, recommendations, audit trail) lives in the backend.

**Safety posture.** The twin is advisory only. No code path writes to a DCS, PLC, historian or any plant system. MPC recommendations may be accepted only into the *simulated* plant. All demo data are synthetic; plant identity is anonymised as Industry-X.

```
Browser ──HTTPS──► Render Static Site (frontend/dist)
   │
   └──HTTPS (REST + Server-Sent Events)──► Render Web Service (uvicorn app.main:app)
                                              ├─ SQLite (ephemeral)  or  Render PostgreSQL
                                              └─ model registry dir (persistent disk recommended)
```

# 2. Prerequisites

* GitHub account with permission to create two repositories.
* Render account (render.com). A paid **Starter** instance (512 MB+) is recommended for the backend; free instances sleep after inactivity and cold-start in about a minute.
* Locally: Python 3.12 (tested 3.12.3), Node.js 20 LTS (tested 20.18 / 22), Git.

# 3. Repository layouts

**Backend**

```
flash-smelting-furnace-digital-twin-backend/
  app/
    main.py              FastAPI app, middleware, error envelope, startup
    config.py            environment settings (validated)
    api/                 routes.py (all /api/v1 endpoints), schemas.py
    domain/              units, materials, geometry, reactions, streams
    physics/             thermo(+data), stoichiometry, steady_state, shaft, settler,
                         energy, equilibrium, properties, uptake, dynamic, reduced
    estimation/          observer (EKF), reconciliation, calibration
    ml/                  datasets, features, train, gates, uncertainty, registry, inference
    control/             constraints, linearization, mpc, targets, economic, fallback,
                         validation, baseline (PI), benchmark
    services/            auth, audit, jobs, sessions, alarms, scenarios, blend, tags
    adapters/            synthetic instruments, csv/excel import, historian (read-only),
                         opcua_readonly (interface)
    db/                  models.py, session.py, migrations/ (Alembic)
    data/                demo_ml_dataset_SYNTHETIC.csv
  tests/                 unit/ integration/ regression/ mpc/ security/
  scripts/               dataset generation, MPC benchmark, regression reference
  docs/                  guides, reports, screenshots, benchmark_results.json
  requirements.txt  requirements-dev.txt  render.yaml  alembic.ini  .env.example
  .python-version  .github/workflows/ci.yml
```

**Frontend**

```
flash-smelting-furnace-digital-twin-frontend/
  index.html  public/config.js  public/favicon.svg
  src/main.js  src/styles.css
  src/lib/      api.js (client, auth), store.js, charts.js (ECharts), format.js
  src/views/    18 views (overview, flowsheet, furnace3d, schematic, dynamic, alarms,
                steady, materials, shaft, settler, heat, thermo, estimation, ml, mpc,
                scenarios, calibration, admin)
  tests/unit/   Vitest   tests/e2e/e2e_screens.py (Playwright)
  package.json package-lock.json vite.config.js render.yaml .env.example .nvmrc
  docs/         guides, screenshots
```

# 4. Run locally (both services)

## 4.1 Backend

```bash
cd flash-smelting-furnace-digital-twin-backend
python3.12 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements-dev.txt
cp .env.example .env                 # edit SECRET_KEY; keep demo users only for local use
set -a; source .env; set +a          # Windows PowerShell: set the variables manually
alembic upgrade head                 # creates the database schema
uvicorn app.main:app --reload --port 8000
```

Check: <http://localhost:8000/api/v1/health> returns `{"status":"ok",...}`; interactive API docs at <http://localhost:8000/docs>. On first start the backend trains the four demo soft-sensor models in the background (about 10 s) because the registry is empty (`BOOTSTRAP_ML=true`).

## 4.2 Frontend

```bash
cd flash-smelting-furnace-digital-twin-frontend
npm ci
cp .env.example .env                 # VITE_API_BASE_URL=http://localhost:8000
npm run dev                          # http://localhost:5173
```

For a production-like check: `npm run build && npm run preview` (http://localhost:4173).

No login is needed: by default (`AUTH_MODE=open`) the desk is password-free and everyone gets the `OPEN_ACCESS_ROLE` role (default `admin`); the top-right button reads **Open access · admin**. To require passwords, set `AUTH_MODE=login`; then local demo users from `.env.example` apply (`operator / operator-demo`, `engineer / engineer-demo`), and production refuses to start without explicit `DEMO_USERS` and `SECRET_KEY`.

## 4.3 Tests

```bash
# backend (≈1 min)
python -m pytest -q
# frontend
npm run lint && npm test && npm run build
# end-to-end + screenshots (both servers running, Playwright + Chrome installed)
pip install playwright && python -m playwright install chromium
python tests/e2e/e2e_screens.py --steps 240
```

# 5. Create the two GitHub repositories

Create two **empty** repositories on GitHub (no README, no licence), then from each extracted folder:

```bash
cd flash-smelting-furnace-digital-twin-backend
git init -b main
git add .
git commit -m "FSF digital twin backend 1.1.0"
git remote add origin https://github.com/<your-org>/flash-smelting-furnace-digital-twin-backend.git
git push -u origin main

cd ../flash-smelting-furnace-digital-twin-frontend
git init -b main
git add .
git commit -m "FSF digital twin frontend 1.1.0"
git remote add origin https://github.com/<your-org>/flash-smelting-furnace-digital-twin-frontend.git
git push -u origin main
```

The `.gitignore` files exclude virtual environments, `node_modules`, `dist`, `.env`, databases and the local model registry. Do not commit `.env` files or secrets. Both repositories contain a GitHub Actions workflow (`.github/workflows/ci.yml`) that runs the tests on every push.

# 6. Deploy the backend on Render

## 6.1 Option A — Blueprint (render.yaml)

1. Render dashboard → **New → Blueprint** → connect the backend repository.
2. Render reads `render.yaml` and proposes the `fsf-twin-backend` web service. Review plan and region.
3. Fill the variables marked `sync: false` (Section 6.3) and create.

## 6.2 Option B — manual Web Service

| Setting | Value |
|---|---|
| Runtime | Python 3 |
| Branch | `main` |
| Build command | `pip install --upgrade pip && pip install -r requirements.txt` |
| Start command | `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers` |
| Health check path | `/api/v1/health` |
| Instance | Starter or higher (512 MB minimum; 1 GB recommended for MPC benchmarks and ML jobs) |

Use **one worker**. Simulation sessions and background jobs are held in-process; checkpoints are persisted to the database, but a session is served fastest by the worker that owns it. Scale vertically first; horizontal scaling needs an external job queue and session affinity (Section 11).

## 6.3 Environment variables (backend)

| Variable | Required | Example / default | Purpose |
|---|---|---|---|
| `APP_ENV` | yes | `production` | Enables production guards |
| `AUTH_MODE` | no | `open` | `open` = password-free desk (no login screen); `login` = usernames and passwords from `DEMO_USERS` |
| `OPEN_ACCESS_ROLE` | no | `admin` | Role everyone gets when `AUTH_MODE=open`: `viewer`, `operator`, `engineer` or `admin` |
| `SECRET_KEY` | login mode | generated by Render | HMAC key for tokens (≥32 random chars); auto-generated in open mode |
| `DEMO_USERS` | login mode | `alice:<pw>:engineer,bob:<pw>:operator` | `user:password:role` list; only used when `AUTH_MODE=login` |
| `CORS_ORIGINS` | yes | `https://fsf-twin-frontend.onrender.com` | Comma-separated exact origins; no wildcard in production |
| `DATABASE_URL` | recommended | Render PostgreSQL *Internal* URL | Without it SQLite is used and data are lost on redeploy |
| `DEMO_OPEN_ACCESS` | no | `true` | Login mode only: anonymous users get read-only viewer access |
| `AUTO_CREATE_TABLES` | no | `false` | Use Alembic migrations in production |
| `BOOTSTRAP_ML` | no | `true` | Train demo models at start if the registry is empty |
| `MODEL_REGISTRY_DIR` | no | `/var/data/model_registry` | Put on a persistent disk |
| `MAX_SESSIONS` | no | `6` | Concurrent simulation sessions (memory bound) |
| `RATE_LIMIT_PER_MIN` | no | `240` | Per-IP request limit |
| `MAX_REQUEST_BYTES` | no | `5242880` | Request/upload size limit |
| `TOKEN_TTL_S` | no | `28800` | Token lifetime |
| `SOLVE_TIMEOUT_S` | no | `60` | Synchronous solve timeout |
| `LOG_LEVEL` | no | `INFO` | JSON request logs |
| `PYTHON_VERSION` | yes | `3.12.3` | Pins the Render Python runtime |

## 6.4 Database (optional but recommended)

Render → **New → PostgreSQL**. Copy the *Internal Database URL* into `DATABASE_URL` (the backend converts `postgres://`/`postgresql://` to the `psycopg` driver automatically). `alembic upgrade head` in the start command creates or migrates the schema. The release was tested with SQLite; the PostgreSQL driver (`psycopg[binary]`) is installed and the migrations are dialect-neutral, but validate against your PostgreSQL instance before go-live.

## 6.5 Persistent model registry

The Render filesystem is ephemeral. Attach a **Disk** (paid plans) mounted at `/var/data` and set `MODEL_REGISTRY_DIR=/var/data/model_registry`, otherwise trained/approved models are lost on redeploy (the demo models are re-trained automatically at start).

## 6.6 Verify the backend

```bash
BASE=https://fsf-twin-backend.onrender.com
curl -s $BASE/api/v1/health
curl -s -X POST $BASE/api/v1/steady-state/solve -H 'Content-Type: application/json' -d '{}' \
  | python -c "import sys,json;d=json.load(sys.stdin);print(d['kpis']['matte_grade_Cu_wt'],d['balances']['status'])"
curl -s $BASE/api/v1/auth/config            # {"mode":"open","role":"admin"} in password-free mode
curl -s -X POST $BASE/api/v1/simulations -H 'Content-Type: application/json' -d '{}' | head -c 300
# login mode only: get a token first and add -H "Authorization: Bearer $TOKEN"
# TOKEN=$(curl -s -X POST $BASE/api/v1/auth/login -H 'Content-Type: application/json' \
#   -d '{"username":"alice","password":"<pw>"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
```

Expected for the default case (release 1.1): matte grade ≈ 62.38 wt% Cu and `accepted`.

# 7. Deploy the frontend on Render

1. Render → **New → Static Site** (or Blueprint with the frontend `render.yaml`).
2. Build command `npm ci && npm run build`; publish directory `dist`.
3. Environment variable `VITE_API_BASE_URL=https://<your-backend>.onrender.com` (read at build time) and `NODE_VERSION=20.18.1`.
4. Add a rewrite `/*` → `/index.html` (included in `render.yaml`; routing is hash-based so deep links work either way).
5. After the first deploy, put the static-site URL into the backend `CORS_ORIGINS` and redeploy the backend.

**Changing the backend URL without a rebuild.** `public/config.js` (served as `/config.js`) may set `window.FSF_CONFIG = { apiBase: "https://..." }`; it takes precedence over `VITE_API_BASE_URL`.

**Content-Security-Policy.** `index.html` sets a CSP allowing `connect-src https:` and localhost. If you serve the backend over plain HTTP elsewhere, add that origin to `connect-src`.

# 8. First use after deployment

1. Open the frontend; the banner shows `API ✓ fsf-twin-1.1.0` when the backend is reachable.
2. No login in the default password-free mode (top right shows **Open access · admin**). In `AUTH_MODE=login`, log in as an operator or engineer.
3. Use the status bar: **Step** / **Run** starts a simulation session (simulated plant with deliberate model mismatch, synthetic instruments, delayed lab assays, EKF, advisory MPC and alarms).
4. Explore: *Plant flowsheet* and *3D furnace* (capacity presets FSF-S/M/L, editable dimensions → re-solve), *Steady state & inverse*, *Reaction shaft*, *Settler*, *Heat transfer*, *Thermochemistry*, *State estimation*, *ML soft sensors*, *Advisory MPC* (accept/reject into the simulation; stored benchmark), *Scenarios*.

# 9. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Banner: "API unreachable" | Wrong `VITE_API_BASE_URL`/`config.js`, backend sleeping | Check URL; wait ~60 s on free plans; open `/api/v1/health` directly |
| Browser console: CORS error | Frontend origin not in `CORS_ORIGINS` | Add the exact origin (scheme+host, no trailing slash), redeploy backend |
| Backend fails at start: "SECRET_KEY must be set" / "DEMO_USERS must be set" | Production guard | Set the variables |
| Login box appears or password rejected | Backend runs `AUTH_MODE=login` (or an older backend without `/auth/config`), or the password does not match `DEMO_USERS` | Set `AUTH_MODE=open` on the backend and redeploy for a password-free desk; in login mode, use exactly the `user:password` pairs in `DEMO_USERS` (demo defaults such as `engineer-demo` do not exist in production) |
| 401 on simulation endpoints | Login mode: not logged in / token expired | Log in again, or switch to `AUTH_MODE=open` |
| 429 `CAPACITY` when starting a session | `MAX_SESSIONS` reached | Reset/delete sessions or raise the limit (memory permitting) |
| Live trends update only every ~2 s | SSE blocked by a proxy; client fell back to polling | Normal fallback; ensure proxies do not buffer `text/event-stream` |
| Trained/approved models disappear after redeploy | Ephemeral filesystem | Persistent disk + `MODEL_REGISTRY_DIR` |
| Runs/sessions disappear after redeploy | SQLite on ephemeral disk | Use Render PostgreSQL via `DATABASE_URL` |
| Out-of-memory restarts during benchmark/training | Instance too small | 1 GB instance; run benchmarks off-peak |
| `pip` build fails on an older Python | Version mismatch | Keep `PYTHON_VERSION=3.12.3` |

# 10. Security checklist (before exposing beyond a demo)

* **Password-free mode (`AUTH_MODE=open`) means anyone with the URL can operate the simulator, change configuration and approve models.** It is meant for demonstrations on synthetic data. Use `OPEN_ACCESS_ROLE=viewer` for a read-only public demo, or `AUTH_MODE=login` before connecting site data.
* In login mode: strong `SECRET_KEY`; unique `DEMO_USERS` passwords; consider an identity provider in front (SSO/OIDC) for real deployments.
* `CORS_ORIGINS` limited to the frontend origin; HTTPS only (Render default).
* `DEMO_OPEN_ACCESS=false` if anonymous read access is not wanted.
* Keep request-size and rate limits; review `/api/v1/audit` regularly (engineer/admin).
* Dependency review: `pip-audit -r requirements.txt` and `npm audit` (CI runs both, report-only).
* Never connect the read-only historian/OPC UA adapters to a live plant without OT security review, DMZ architecture and site approval. There is no write adapter by design.

# 11. Operations, upgrades and scaling

* **Upgrade:** push to `main`; Render rebuilds; `alembic upgrade head` migrates; roll back from the Render dashboard ("Rollback to this deploy").
* **Model change:** regenerate the regression reference deliberately with `python scripts/update_regression_reference.py` and review the diff.
* **Backups:** use Render PostgreSQL backups; export simulation runs from the API (`/simulations/{id}/export.csv`).
* **Scaling:** one worker per instance; for more concurrent users raise instance size and `MAX_SESSIONS`. Horizontal scaling requires an external queue (e.g. Redis-based) for jobs and sticky sessions or checkpoint-restore on every request (supported by `SessionStore.get`, with the estimator re-initialised from the plant checkpoint).

# 12. Release contents and checksums

The release ships two ZIP archives (one per repository) with SHA-256 checksums in `SHA256SUMS.txt`. Verify with `sha256sum -c SHA256SUMS.txt`.
