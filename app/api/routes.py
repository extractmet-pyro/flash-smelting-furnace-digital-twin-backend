"""All /api/v1 routes. CPU-heavy work runs in the thread pool (sync solves with a
timeout) or as background jobs; the event loop is never blocked."""
from __future__ import annotations

import asyncio
import copy
import json
import math
import time
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from app.adapters import csv_excel
from app.api import schemas as S
from app.config import get_settings
from app.control.benchmark import benchmark
from app.control.constraints import MPCConfig, validate_config
from app.db.models import MaterialLotRow, RunRow
from app.db.session import SessionLocal
from app.domain.geometry import PRESETS, REFRACTORY_LIBRARY, geometry_from_preset, FurnaceGeometry
from app.domain.materials import MaterialLot, demo_library, expand_lot, validate_lot
from app.domain.reactions import REACTIONS, BOOKKEEPING
from app.domain.units import UNITS_DECLARATION
from app.estimation.calibration import calibrate, CALIBRATABLE
from app.estimation.reconciliation import reconcile, window_from_steady
from app.ml.datasets import data_hash
from app.ml.features import TARGETS
from app.ml.inference import predict as ml_predict
from app.ml.registry import Registry
from app.ml.train import train_target
from app.physics.stoichiometry import validate_reactions, dependence_report
from app.physics.steady_state import (SteadyInput, solve_forward, solve_inverse, solve_with_recycle_loop,
                                      sensitivity_sweep, InfeasibleError, MODEL_VERSION, ModelParams)
from app.physics.thermo import ThermoService
from app.services import audit as A
from app.services import jobs
from app.services.auth import current_user, login, require, issue
from app.services.blend import optimize as blend_optimize
from app.services.scenarios import LIBRARY, tornado, pareto
from app.services.sessions import STORE
from app.services.tags import tag_dictionary, tag_csv

router = APIRouter(prefix="/api/v1")
STARTED = time.time()
_mpc_cfg = MPCConfig()


def _registry():
    return Registry(get_settings().model_registry_dir)


def _err(status, code, msg, details=None):
    raise HTTPException(status_code=status, detail={"code": code, "message": msg, "details": details or {}})


async def _timed(fn, *a, **k):
    try:
        return await asyncio.wait_for(run_in_threadpool(fn, *a, **k), timeout=get_settings().solve_timeout_s)
    except asyncio.TimeoutError:
        _err(504, "TIMEOUT", "computation exceeded the configured time limit")
    except InfeasibleError as e:
        _err(422, "INFEASIBLE", str(e))


def _clean(x):
    """JSON-safe (NaN/inf -> None)."""
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    if isinstance(x, np.ndarray):
        return _clean(x.tolist())
    return x


# ------------------------------------------------------------------ core
@router.get("/health")
def health():
    return {"status": "ok", "model_version": MODEL_VERSION, "uptime_s": time.time() - STARTED,
            "sessions": len(STORE.sessions), "auth_mode": get_settings().auth_mode, "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


@router.get("/meta")
def meta():
    return _clean({"model_version": MODEL_VERSION, "units": UNITS_DECLARATION,
                   "thermo": {"service": ThermoService.name, "species": ThermoService().provenance()},
                   "reactions": REACTIONS, "bookkeeping": BOOKKEEPING,
                   "reaction_validation": validate_reactions(),
                   "pathways": {p: dependence_report(p) for p in ("detailed", "net")},
                   "default_params": ModelParams().to_dict(),
                   "presets": PRESETS, "refractories": REFRACTORY_LIBRARY,
                   "calibratable": {k: dict(prior=v[1], sigma=v[2], lower=v[3], upper=v[4], unit=v[5]) for k, v in CALIBRATABLE.items()},
                   "data_kind": "SYNTHETIC DEMO - not plant data",
                   "advisory_only": True})


@router.post("/auth/login")
def auth_login(req: S.LoginReq, request: Request):
    r = login(req.username, req.password)
    A.audit({"user": req.username, "role": r["role"]}, "login", request_id=getattr(request.state, "rid", ""))
    return r


@router.get("/calibration/literature")
def calibration_literature():
    """Literature calibration register: published ranges, provenance, release 1.0
    vs current values and status (literature / in range / site calibration)."""
    from app.physics.literature import register
    return _clean(register())


@router.get("/auth/config")
def auth_config():
    st = get_settings()
    return {"mode": st.auth_mode, "role": st.open_access_role if st.auth_mode == "open" else None}


@router.get("/auth/me")
def auth_me(user=Depends(current_user)):
    return user


@router.post("/auth/stream-token")
def stream_token(user=Depends(require("viewer"))):
    return {"stream_token": issue(user["user"], user["role"], ttl=900, scope="stream"), "expires_in_s": 900}


# ------------------------------------------------------------- geometry
@router.get("/geometry/presets")
def geometry_presets():
    return {k: geometry_from_preset(k).to_dict() for k in PRESETS}


@router.post("/geometry/validate")
def geometry_validate(g: dict):
    try:
        g = dict(g); g.pop("derived", None)
        geom = FurnaceGeometry(**g)
    except Exception as e:
        _err(422, "VALIDATION", f"invalid geometry: {e}")
    return {"errors": geom.validate(), "derived": geom.to_dict()["derived"]}


# ------------------------------------------------------------ materials
def _lot_store():
    lib = demo_library()
    with SessionLocal() as s:
        for r in s.query(MaterialLotRow).order_by(MaterialLotRow.id).all():
            lib[r.lot_id] = MaterialLot(**r.record)
    return lib


@router.get("/materials")
def materials():
    lib = _lot_store()
    out = []
    for k, l in lib.items():
        rep = expand_lot(l)
        out.append(dict(**l.to_dict(), expansion=_clean(rep), validation=validate_lot(l)))
    return out


@router.post("/materials/validate")
def materials_validate(req: S.MaterialReq):
    lot = MaterialLot(**req.model_dump())
    return {"messages": validate_lot(lot), "expansion": _clean(expand_lot(lot))}


@router.post("/materials")
def materials_create(req: S.MaterialReq, request: Request, user=Depends(require("engineer"))):
    lot = MaterialLot(**req.model_dump())
    msgs = validate_lot(lot)
    if any(m["level"] == "error" for m in msgs):
        _err(422, "VALIDATION", "material lot failed validation", {"messages": msgs})
    with SessionLocal() as s:
        prev = s.query(MaterialLotRow).filter_by(lot_id=lot.id).order_by(MaterialLotRow.version.desc()).first()
        lot.version = (prev.version + 1) if prev else 1
        s.add(MaterialLotRow(lot_id=lot.id, version=lot.version, kind=lot.kind, record=lot.to_dict(),
                             created_by=user["user"]))
        s.commit()
    A.audit(user, "material_upsert", lot.id, {"version": lot.version}, getattr(request.state, "rid", ""))
    return {"id": lot.id, "version": lot.version, "messages": msgs}


@router.post("/blend/optimize")
def blend(req: S.BlendReq):
    lots = _lot_store()
    missing = [i for i in req.lot_ids if i not in lots]
    if missing:
        _err(404, "NOT_FOUND", f"unknown lots {missing}")
    return _clean(blend_optimize(req.lot_ids, req.feed_tph, req.horizon_h, req.limits, req.objective, lots))


# ----------------------------------------------------------- steady state
def _inp(req: S.SteadyReq) -> SteadyInput:
    d = req.to_input_dict()
    lots = _lot_store()
    used = {b["lot_id"] for b in d["blend_lots"]} | {d["flux_lot_id"], d["recycle_lot_id"]}
    unknown = [u for u in used if u not in lots]
    if unknown:
        _err(404, "NOT_FOUND", f"unknown material lots {unknown}")
    demo = demo_library()
    stored = {k: lots[k].to_dict() for k in used if k not in demo or lots[k].version > 1}
    d["lots_override"] = {**stored, **d.get("lots_override", {})}
    return SteadyInput(**d)


def _store_run(res, kind, user):
    try:
        with SessionLocal() as s:
            rid = f"{res.get('run_id', kind)}-{int(time.time()*1000)}"
            s.add(RunRow(id=rid, kind=kind, owner=user.get("user"), config_hash=res.get("config_hash"),
                         model_version=MODEL_VERSION, status=res.get("status"),
                         summary=_clean({"kpis": res.get("kpis"), "balances_status": res.get("balances", {}).get("status")})))
            s.commit()
    except Exception:
        pass


@router.post("/steady-state/solve")
async def steady_solve(req: S.SteadyReq, user=Depends(current_user)):
    inp = _inp(req)
    res = await _timed(solve_with_recycle_loop if inp.recycle_mode == "closed_loop" else solve_forward, inp)
    _store_run(res, "steady", user)
    return _clean(res)


@router.post("/steady-state/inverse")
async def steady_inverse(req: S.InverseReq, user=Depends(require("viewer"))):
    inp = _inp(req.base)
    res = await _timed(solve_inverse, inp, req.targets, req.free_vars, req.enrichment_pref_pct, req.n_starts)
    _store_run(res["forward"], "inverse", user)
    return _clean(res)


@router.post("/steady-state/sensitivity")
async def steady_sweep(req: S.SweepReq):
    if req.variable not in SteadyInput().to_dict():
        _err(422, "VALIDATION", f"unknown variable {req.variable}")
    return _clean(await _timed(sensitivity_sweep, _inp(req.base), req.variable, req.values, req.outputs))


@router.post("/scenarios/tornado")
async def scen_tornado(req: S.TornadoReq):
    return _clean(await _timed(tornado, _inp(req.base), req.outputs, req.rel_change))


@router.post("/scenarios/pareto")
async def scen_pareto(req: S.SteadyReq):
    return _clean(await _timed(pareto, _inp(req)))


@router.get("/scenarios/library")
def scen_library():
    return {k: {"title": v["title"], "events": v["events"]} for k, v in LIBRARY.items()}


# ------------------------------------------------------------ simulations
def _sess(sid):
    try:
        return STORE.get(sid)
    except KeyError:
        _err(404, "NOT_FOUND", f"simulation {sid} not found")


@router.post("/simulations")
async def sim_create(req: S.SimCreate, request: Request, user=Depends(require("operator"))):
    if req.scenario not in LIBRARY:
        _err(422, "VALIDATION", f"unknown scenario {req.scenario}")
    cfg = req.model_dump()
    try:
        s = await run_in_threadpool(STORE.create, cfg, user["user"])
    except RuntimeError as e:
        _err(429, "CAPACITY", str(e))
    A.audit(user, "simulation_create", s.id, cfg, getattr(request.state, "rid", ""))
    return _clean(s.state())


@router.get("/simulations")
def sim_list():
    return [dict(id=s.id, status=s.status, t_s=s.plant.t, scenario=s.scenario, owner=s.owner) for s in STORE.sessions.values()]


@router.get("/simulations/{sid}")
def sim_get(sid: str):
    return _clean(_sess(sid).state())


@router.post("/simulations/{sid}/step")
async def sim_step(sid: str, req: S.StepReq, user=Depends(require("operator"))):
    s = _sess(sid)
    if s.running:
        _err(409, "CONFLICT", "session is running; pause before manual stepping")
    try:
        out = await asyncio.wait_for(run_in_threadpool(s.step, req.n), timeout=get_settings().solve_timeout_s * 4)
    except asyncio.TimeoutError:
        _err(504, "TIMEOUT", "step exceeded time limit")
    except RuntimeError as e:
        _err(422, "SOLVER_FAILURE", str(e))
    return _clean({"records": out, "state": s.state()})


@router.post("/simulations/{sid}/run")
def sim_run(sid: str, req: S.RunReq, user=Depends(require("operator"))):
    s = _sess(sid); s.start(req.speed)
    return {"id": sid, "status": s.status, "speed": s.speed}


@router.post("/simulations/{sid}/pause")
def sim_pause(sid: str, user=Depends(require("operator"))):
    s = _sess(sid); s.pause(); s.checkpoint()
    return {"id": sid, "status": s.status}


@router.post("/simulations/{sid}/reset")
async def sim_reset(sid: str, request: Request, user=Depends(require("operator"))):
    s = _sess(sid); s.pause()
    cfg = dict(s.config); cfg["id"] = sid
    STORE.delete(sid)
    ns = await run_in_threadpool(STORE.create, cfg, user["user"])
    A.audit(user, "simulation_reset", sid, {}, getattr(request.state, "rid", ""))
    return _clean(ns.state())


@router.delete("/simulations/{sid}")
def sim_delete(sid: str, user=Depends(require("operator"))):
    STORE.delete(sid)
    return {"deleted": sid}


@router.post("/simulations/{sid}/inputs")
def sim_inputs(sid: str, req: S.InputsReq, request: Request, user=Depends(require("operator"))):
    s = _sess(sid)
    try:
        applied = s.set_inputs(req.changes)
    except ValueError as e:
        _err(422, "VALIDATION", str(e))
    A.audit(user, "simulation_inputs", sid, applied, getattr(request.state, "rid", ""))
    return {"applied": applied, "note": "applied to the SIMULATED plant at the next step"}


@router.post("/simulations/{sid}/fault")
def sim_fault(sid: str, req: S.FaultReq, request: Request, user=Depends(require("engineer"))):
    s = _sess(sid)
    try:
        s.instr.inject_fault(req.tag, req.kind, req.value, s.plant.t, req.rate_per_h)
    except ValueError as e:
        _err(422, "VALIDATION", str(e))
    A.audit(user, "fault_injection", sid, req.model_dump(), getattr(request.state, "rid", ""))
    return {"faults": s.instr.faults}


@router.get("/simulations/{sid}/history")
def sim_history(sid: str, since_seq: int = 0, limit: int = Query(2000, le=4000)):
    s = _sess(sid)
    with s.lock:
        h = [r for r in s.history if r["seq"] > since_seq][-limit:]
    return _clean({"records": h, "seq": s.seq})


@router.get("/simulations/{sid}/measurements")
def sim_meas(sid: str, limit: int = Query(500, le=3000)):
    s = _sess(sid)
    with s.lock:
        return _clean({"measurements": s.measurements[-limit:], "lab": s.lab_results[-200:],
                       "pending_lab": s.instr.pending_lab})


@router.get("/simulations/{sid}/export.csv")
def sim_export(sid: str):
    s = _sess(sid)
    with s.lock:
        rows = []
        for r in s.history:
            flat = {k: v for k, v in r.items() if not isinstance(v, (dict, list))}
            flat.update({f"in_{k}": v for k, v in r["inputs"].items() if not isinstance(v, (list, dict))})
            flat.update({f"est_{k}": v for k, v in r["estimate"]["x"].items()})
            rows.append(flat)
    df = pd.DataFrame(rows)
    return PlainTextResponse("# SIMULATED DATA - Flash smelting furnace digital twin (synthetic demo)\n" +
                             df.to_csv(index=False), media_type="text/csv")


@router.get("/stream/{sid}")
async def sim_stream(sid: str, request: Request, user=Depends(require("viewer")),
                     last_event_id: Optional[str] = Query(default=None),
                     max_seconds: float = Query(default=3600.0, ge=1, le=3600)):
    """Server-sent events with monotonically increasing sequence numbers.
    Reconnect with Last-Event-ID (header) or ?last_event_id= to resume."""
    s = _sess(sid)
    hdr = request.headers.get("last-event-id")
    start = int(hdr or last_event_id or 0)

    async def gen():
        last = start
        idle = 0
        t_end = time.time() + max_seconds  # bounded stream; clients reconnect with Last-Event-ID
        while time.time() < t_end:
            if await request.is_disconnected():
                break
            with s.lock:
                new = [r for r in s.history if r["seq"] > last][-50:]
            for r in new:
                last = r["seq"]
                yield f"id: {r['seq']}\nevent: record\ndata: {json.dumps(_clean(r))}\n\n"
            if not new:
                idle += 1
                if idle % 15 == 0:
                    yield f": keep-alive {time.time():.0f}\n\n"
            else:
                idle = 0
            await asyncio.sleep(1.0)
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# -------------------------------------------------------------- estimation
@router.get("/estimation/{sid}")
def est_get(sid: str):
    s = _sess(sid)
    with s.lock:
        return _clean({"summary": s.ekf.summary(), "observability": s.ekf.observability(),
                       "innovations": list(s.ekf.innov_log)[-200:]})


@router.post("/estimation/{sid}/update")
def est_update(sid: str, tag: str, value: float, sample_time_s: float, user=Depends(require("operator"))):
    s = _sess(sid)
    with s.lock:
        return _clean(s.ekf.update(tag, value, sample_time_s))


@router.post("/estimation/reconcile")
async def est_reconcile(req: S.ReconcileReq):
    if req.measured:
        meas = {k: {"rate_tph": tuple(v["rate_tph"]), "assay": {c: tuple(a) for c, a in v.get("assay", {}).items()}}
                for k, v in req.measured.items()}
        return _clean(await _timed(reconcile, meas))
    ss = await _timed(solve_forward, _inp(req.base))
    w = window_from_steady(ss, np.random.default_rng(req.noise_seed))
    r = await _timed(reconcile, w)
    r["measured_window"] = w
    r["note_demo"] = "measured window synthesised from the steady model with seeded noise"
    return _clean(r)


@router.post("/estimation/calibrate")
def est_calibrate(req: S.CalibrateReq, request: Request, user=Depends(require("engineer"))):
    df = pd.read_csv(_dataset_path())
    rows = df.iloc[np.linspace(50, len(df) - 50, req.n_windows).astype(int)]
    wins = []
    for _, r in rows.iterrows():
        d = SteadyInput().to_dict()
        d.update(dry_concentrate_tph=r.dry_feed_tph, oxygen_stream_Nm3h=r.oxygen_Nm3h, air_stream_Nm3h=r.air_Nm3h,
                 flux_tph=r.flux_tph, settler_burner_fuel_kgph=r.fuel_kgph, recycle_dry_tph=r.recycle_tph)
        from app.ml.datasets import CAMPAIGNS
        d["blend_lots"] = [{"lot_id": l, "fraction": f} for l, f in CAMPAIGNS[int(r.campaign)]["blend"]]
        wins.append({"input": d, "measured": {"matte_grade_Cu_wt": r.matte_Cu_lab, "T_matte_C": r.T_matte_dip,
                                              "slag_Fe3O4_wt": r.slag_Fe3O4_lab, "slag_Cu_total_wt": r.slag_Cu_lab}})
    jid = jobs.submit("calibration", lambda progress, cancel: calibrate(wins, req.parameters, max_nfev=req.max_nfev,
                                                                         progress=progress, cancel=cancel),
                      owner=user["user"])
    A.audit(user, "calibration_job", jid, req.model_dump(), getattr(request.state, "rid", ""))
    return {"job_id": jid, "windows": len(wins), "data_kind": "SYNTHETIC"}


# --------------------------------------------------------------------- ML
def _dataset_path():
    import pathlib
    return pathlib.Path(__file__).resolve().parents[1] / "data" / "demo_ml_dataset_SYNTHETIC.csv"


def train_all(targets, seed, owner, progress=None, cancel=None):
    df = pd.read_csv(_dataset_path())
    h = data_hash(df)
    reg = _registry()
    out = []
    for i, t in enumerate(targets):
        if cancel and cancel():
            raise RuntimeError("cancelled")
        r = train_target(df, t, seed)
        m = reg.save(r, h, owner)
        out.append({"model_id": m["model_id"], "target": t, "test": m["metrics"]["test_holdout_campaign"]})
        if progress:
            progress((i + 1) / len(targets))
    return {"models": out, "training_data_sha256": h, "data_kind": "SYNTHETIC DEMO"}


@router.post("/ml/train")
def ml_train(req: S.TrainReq, request: Request, user=Depends(require("engineer"))):
    bad = [t for t in req.targets if t not in TARGETS]
    if bad:
        _err(422, "VALIDATION", f"unknown targets {bad}")
    jid = jobs.submit("ml_train", lambda progress, cancel: train_all(req.targets, req.seed, user["user"], progress, cancel),
                      owner=user["user"])
    A.audit(user, "ml_train_job", jid, req.model_dump(), getattr(request.state, "rid", ""))
    return {"job_id": jid}


@router.get("/ml/models")
def ml_models():
    return _clean(_registry().list())


@router.get("/ml/models/{model_id}")
def ml_model(model_id: str):
    try:
        return _clean(_registry().meta(model_id))
    except KeyError:
        _err(404, "NOT_FOUND", "model not found")


@router.post("/ml/models/{model_id}/status")
def ml_status(model_id: str, req: S.ModelStatusReq, request: Request, user=Depends(require("engineer"))):
    try:
        m = _registry().set_status(model_id, req.status, user["user"], user["role"], req.note)
    except KeyError:
        _err(404, "NOT_FOUND", "model not found")
    except PermissionError as e:
        _err(403, "FORBIDDEN", str(e))
    A.audit(user, "ml_model_status", model_id, {"status": req.status, "note": req.note}, getattr(request.state, "rid", ""))
    return {"model_id": model_id, "status": m["status"]}


@router.post("/ml/predict")
def ml_pred(req: S.PredictReq):
    reg = _registry()
    mid = req.model_id or reg.active(req.target)
    if not mid:
        return {"value": req.physics_prediction, "source": "physics-only (no model available)",
                "gate": {"passed": False, "reasons": ["no model in registry"]}}
    try:
        b = reg.load(mid)
    except (KeyError, PermissionError) as e:
        return {"value": req.physics_prediction, "source": "physics-only (model unavailable)",
                "gate": {"passed": False, "reasons": [str(e)]}}
    return _clean(ml_predict(b, req.features, req.physics_prediction))


@router.get("/ml/dataset/summary")
def ml_dataset():
    df = pd.read_csv(_dataset_path())
    tail = df.tail(400)
    return _clean({"rows": len(df), "sha256": data_hash(df), "columns": list(df.columns), "data_kind": "SYNTHETIC",
                   "campaigns": df.groupby("campaign").size().to_dict(),
                   "series": {c: tail[c].tolist() for c in ["hour", "matte_Cu_lab", "phys_matte_Cu", "slag_Cu_lab",
                                                            "phys_slag_Cu", "slag_Fe3O4_lab", "phys_slag_Fe3O4",
                                                            "T_matte_dip", "phys_T_matte", "campaign"]}})


@router.get("/ml/evaluate/{model_id}")
def ml_eval_series(model_id: str):
    """Time-ordered predictions on the dataset (physics vs hybrid vs lab) for plots."""
    reg = _registry()
    try:
        b = reg.load(model_id)
    except (KeyError, PermissionError) as e:
        _err(404, "NOT_FOUND", str(e))
    from app.ml.features import build
    df = pd.read_csv(_dataset_path())
    t = b["meta"]["target"]
    X, resid, phys, feats = build(df, t)
    anchor = np.nan_to_num(X["resid_roll6"].values)
    hyb = phys.values + anchor + b["models"]["hgb"].predict(X.values)
    lo = phys.values + anchor + b["models"]["qlo"].predict(X.values) - b["conformal_margin"]
    hi = phys.values + anchor + b["models"]["qhi"].predict(X.values) + b["conformal_margin"]
    sl = slice(len(df) - 500, len(df))
    return _clean({"hour": df["hour"].values[sl].tolist(), "lab": df[t].values[sl].tolist(),
                   "physics": phys.values[sl].tolist(), "hybrid": hyb[sl].tolist(), "lo": lo[sl].tolist(),
                   "hi": hi[sl].tolist(), "campaign": df["campaign"].values[sl].tolist(), "target": t,
                   "holdout_campaign": b["meta"]["splits"]["test_holdout_campaign"]})


# -------------------------------------------------------------------- MPC
@router.get("/mpc/config")
def mpc_get_config():
    return {"config": _mpc_cfg.to_dict(), "hash": _mpc_cfg.hash(), "validation": validate_config(_mpc_cfg)}


@router.put("/mpc/config")
def mpc_put_config(cfg: dict, request: Request, user=Depends(require("engineer"))):
    global _mpc_cfg
    try:
        new = MPCConfig.from_dict(cfg)
    except TypeError as e:
        _err(422, "VALIDATION", str(e))
    msgs = validate_config(new)
    if any(m["level"] == "error" for m in msgs):
        _err(422, "VALIDATION", "MPC configuration invalid", {"messages": msgs})
    _mpc_cfg = new
    for s in STORE.sessions.values():
        with s.lock:
            s.mpc_cfg = new; s.mpc.cfg = new
    A.audit(user, "mpc_config_update", new.hash(), {"messages": msgs}, getattr(request.state, "rid", ""))
    return {"hash": new.hash(), "validation": msgs}


@router.post("/mpc/{sid}/toggle")
def mpc_toggle(sid: str, req: S.MPCToggle, request: Request, user=Depends(require("operator"))):
    s = _sess(sid)
    s.mpc_enabled = req.enabled
    s.mpc_auto_apply = req.auto_apply and req.enabled
    A.audit(user, "mpc_toggle", sid, req.model_dump(), getattr(request.state, "rid", ""))
    return {"mpc_enabled": s.mpc_enabled, "mpc_auto_apply_simulation_only": s.mpc_auto_apply}


@router.post("/mpc/recommend")
async def mpc_recommend(req: S.MPCRecommendReq, user=Depends(require("viewer"))):
    if not req.session_id:
        _err(422, "VALIDATION", "session_id required (MPC runs on a simulation session's estimator state)")
    s = _sess(req.session_id)
    rec = await _timed(lambda: s._run_mpc(s.latest))
    return _clean(rec)


@router.post("/mpc/{sid}/decision")
def mpc_decision(sid: str, req: S.DecisionReq, request: Request, user=Depends(require("operator"))):
    s = _sess(sid)
    try:
        r = s.decide(req.recommendation_id, req.decision, user["user"], req.note)
    except ValueError as e:
        _err(409, "CONFLICT", str(e))
    A.audit(user, f"mpc_{req.decision}", req.recommendation_id, {"session": sid, "note": req.note,
                                                                 "applied": r["applied_to_simulation"]},
            getattr(request.state, "rid", ""))
    return r


@router.post("/mpc/benchmark")
def mpc_benchmark(req: S.BenchmarkReq, request: Request, user=Depends(require("engineer"))):
    if req.scenario not in LIBRARY:
        _err(422, "VALIDATION", "unknown scenario")
    jid = jobs.submit("mpc_benchmark", lambda progress, cancel: benchmark(req.hours, req.scenario, tuple(req.strategies),
                                                                          req.seed, progress, cancel), owner=user["user"])
    A.audit(user, "mpc_benchmark_job", jid, req.model_dump(), getattr(request.state, "rid", ""))
    return {"job_id": jid}


@router.get("/mpc/benchmark/reference")
def mpc_bench_ref():
    import pathlib
    p = pathlib.Path(__file__).resolve().parents[2] / "docs" / "benchmark_results.json"
    if not p.exists():
        _err(404, "NOT_FOUND", "no reference benchmark stored")
    return json.loads(p.read_text())


# ----------------------------------------------------------------- alarms
@router.get("/alarms/{sid}")
def alarms(sid: str):
    return _clean(_sess(sid).alarms.view())


@router.post("/alarms/{sid}/ack")
def alarm_ack(sid: str, req: S.AlarmAction, request: Request, user=Depends(require("operator"))):
    ok = _sess(sid).alarms.ack(req.code, user["user"])
    A.audit(user, "alarm_ack", f"{sid}:{req.code}", {}, getattr(request.state, "rid", ""))
    return {"acknowledged": ok}


@router.post("/alarms/{sid}/shelve")
def alarm_shelve(sid: str, req: S.AlarmAction, request: Request, user=Depends(require("operator"))):
    s = _sess(sid)
    until = s.plant.t + 60 * (req.shelve_minutes or 30)
    s.alarms.shelve(req.code, until, user["user"])
    A.audit(user, "alarm_shelve", f"{sid}:{req.code}", {"until_t_s": until}, getattr(request.state, "rid", ""))
    return {"shelved_until_t_s": until}


# ------------------------------------------------------------------- data
@router.get("/data/tags")
def data_tags():
    return tag_dictionary()


@router.get("/data/tags.csv")
def data_tags_csv():
    return PlainTextResponse(tag_csv(), media_type="text/csv")


@router.get("/data/templates/{name}")
def data_template(name: str):
    if name == "process_data.xlsx":
        return Response(csv_excel.xlsx_template(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=process_data_template.xlsx"})
    if name not in csv_excel.TEMPLATES:
        _err(404, "NOT_FOUND", f"template {name} not found")
    return PlainTextResponse(csv_excel.TEMPLATES[name], media_type="text/csv")


@router.post("/data/import")
async def data_import(request: Request, file: UploadFile = File(...), kind: str = "process", mapping: str = "",
                      user=Depends(require("engineer"))):
    raw = await file.read()
    if len(raw) > get_settings().max_request_bytes:
        _err(413, "TOO_LARGE", "file too large")
    name = (file.filename or "").lower()
    m = json.loads(mapping) if mapping else None
    if name.endswith(".xlsx"):
        res = csv_excel.parse_xlsx(raw)
    elif name.endswith(".csv") or name.endswith(".txt"):
        try:
            res = csv_excel.parse(raw.decode("utf-8-sig"), m, kind)
        except UnicodeDecodeError:
            _err(422, "VALIDATION", "file must be UTF-8 text")
    else:
        _err(415, "UNSUPPORTED", "only .csv and .xlsx are accepted")
    A.audit(user, "data_import", file.filename or "", {"ok": res["ok"], "rows": res.get("n_rows")},
            getattr(request.state, "rid", ""))
    return _clean(res)


# ------------------------------------------------------------------- jobs
@router.get("/jobs/{jid}")
def job_get(jid: str):
    j = jobs.get(jid)
    if not j:
        _err(404, "NOT_FOUND", "job not found")
    return _clean(j)


@router.post("/jobs/{jid}/cancel")
def job_cancel(jid: str, user=Depends(require("operator"))):
    return {"cancel_requested": jobs.cancel(jid)}


# ------------------------------------------------------------------ audit
@router.get("/audit")
def audit_log(limit: int = Query(200, le=1000), user=Depends(require("engineer"))):
    return A.recent(limit)


@router.get("/runs")
def runs(limit: int = Query(50, le=500)):
    with SessionLocal() as s:
        rows = s.query(RunRow).order_by(RunRow.created_at.desc()).limit(limit).all()
        return _clean([dict(id=r.id, kind=r.kind, created_at=r.created_at.isoformat() if r.created_at else None,
                            owner=r.owner, status=r.status, config_hash=r.config_hash, kpis=(r.summary or {}).get("kpis"))
                       for r in rows])
