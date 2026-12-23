"""Simulation sessions: one isolated plant + instruments + estimator + advisory
MPC + alarms per session (no global mutable process state). Thread-safe via a
per-session lock; checkpoints persisted to the database with a content hash.

The simulated plant can run with PARAMETER MISMATCH relative to the twin's
own models (true plant != model), so estimation and MPC are tested honestly.
Accepting an MPC recommendation in a simulation session changes the simulated
inputs only (SIMULATION ONLY); there is no path to a real plant.
"""
from __future__ import annotations

import copy
import threading
import time
import uuid
from typing import Dict, List, Optional

import numpy as np

from app.adapters.synthetic import SyntheticInstruments
from app.config import get_settings
from app.control.constraints import MPCConfig
from app.control.mpc import AdvisoryMPC
from app.db.models import SimulationRow, RecommendationRow, now
from app.db.session import SessionLocal
from app.domain import units as U
from app.estimation.observer import EKF
from app.physics.dynamic import DynamicFurnace
from app.physics.reduced import ReducedModel, x_from_snapshot, u_from_input, U_NAMES, Y_NAMES
from app.physics.steady_state import SteadyInput
from app.services.alarms import AlarmManager
from app.services.scenarios import LIBRARY

DEFAULT_MISMATCH = {"heat_loss_multiplier": 1.08, "overox_scale": 1.12, "settler": {"droplet_d50_um": 470.0}}
FEEDER_TAGS = {"recycle_dry_tph": "FSF.RECYCLE.TPH", "flux_tph": "FSF.FLUX.TPH",
               "dry_concentrate_tph": "FSF.FEED.CONC_DRY_TPH"}
INPUT_LIMITS = {"dry_concentrate_tph": (0, 200), "oxygen_stream_Nm3h": (0, 40000), "air_stream_Nm3h": (0, 50000),
                "flux_tph": (0, 40), "settler_burner_fuel_kgph": (0, 3000), "recycle_dry_tph": (0, 30),
                "oxygen_purity_mol_frac": (0.8, 1.0), "distribution_air_Nm3h": (0, 10000),
                "leakage_air_Nm3h": (0, 20000)}


class SimSession:
    def __init__(self, config: dict, owner: str = "anonymous"):
        self.id = config.get("id") or f"sim-{uuid.uuid4().hex[:10]}"
        self.owner = owner
        self.config = copy.deepcopy(config)
        inputs = dict(config.get("inputs") or {})
        inputs.setdefault("preset", config.get("preset", "FSF-M"))
        self.base_input = SteadyInput(**{**SteadyInput().to_dict(), **inputs})
        self.dt = float(config.get("dt_s", 60.0))
        self.seed = int(config.get("seed", 42))
        mismatch = config.get("mismatch", True)
        self.plant = DynamicFurnace(self.base_input, dt_s=self.dt, seed=self.seed,
                                    param_overrides=(DEFAULT_MISMATCH if mismatch is True else (mismatch or None)))
        self.instr = SyntheticInstruments(self.seed, self.dt)
        self.model = ReducedModel(self.base_input)
        snap0 = self.plant.snapshot(rates=self.plant._last_rates) if False else None
        self.plant.step(0.0001) if False else None
        rec0 = self._initial_record()
        self.ekf = EKF(self.model, x_from_snapshot(rec0), dt_s=self.dt)
        self.mpc_cfg = MPCConfig.from_dict(config.get("mpc"))
        self.mpc = AdvisoryMPC(self.model, self.mpc_cfg)
        self.mpc_enabled = bool(config.get("mpc_enabled", False))
        self.mpc_auto_apply = bool(config.get("mpc_auto_apply", False))
        self.alarms = AlarmManager(self.plant.geom, {"grade": 62.0})
        self.scenario = config.get("scenario", "baseline")
        self.events = copy.deepcopy(LIBRARY.get(self.scenario, LIBRARY["baseline"])["events"])
        self.feeder_bias: dict = {}   # field -> true-minus-setpoint offset (unmeasured dosing error)
        self.feeder_mult: dict = {}
        self.applied_events: List[dict] = []
        self.history: List[dict] = []
        self.measurements: List[dict] = []
        self.lab_results: List[dict] = []
        self.recommendations: List[dict] = []
        self.last_rec: Optional[dict] = None
        self.lock = threading.RLock()
        self.seq = 0
        self.running = False
        self.speed = 1.0
        self._runner: Optional[threading.Thread] = None
        self.status = "ready"
        self.created = time.time()
        self.last_meas_t = {}
        self.latest = rec0
        self.ml_predictions: Dict[str, dict] = {}

    def _initial_record(self):
        p = self.plant
        p._refresh_algebraic()
        p._rhs(0.0, p.y, {"matte": False, "slag": False})
        from app.physics.uptake import uptake_zone
        from app.domain.streams import Stream
        r = p._last_rates
        gas_furn = Stream("g", r["gas_out"], r["T_g"], "auto", "gas")
        dust = Stream("d", p.alg["zA"]["dust_n"], p.alg["T_A"], "auto")
        UZ = uptake_zone(gas_furn, dust, p.alg["F"]["leakage_air"], p.geom, p.P)
        rec = p.snapshot(UZ, r, {"elements": {}, "energy_residual_pct": 0.0, "max_element_residual_pct": 0.0}, [], None, 0.0)
        return rec

    # ------------------------------------------------------------ events
    def _apply_events(self):
        t_h = self.plant.t / 3600.0
        due = [e for e in self.events if e["t_h"] <= t_h + 1e-9]
        self.events = [e for e in self.events if e["t_h"] > t_h + 1e-9]
        for e in due:
            a = e["action"]
            if a == "set_input":
                setattr(self.plant.inp, e["field"], copy.deepcopy(e["value"]))
                if e["field"] in ("blend_lots",):  # known feed-forward information for the twin model
                    setattr(self.model.base, e["field"], copy.deepcopy(e["value"]))
                    self.model._memo.clear()
            elif a == "scale_input":
                setattr(self.plant.inp, e["field"], getattr(self.plant.inp, e["field"]) * e["value"])
            elif a == "set_param":
                self.plant.set_param(e["field"], e["value"])
            elif a == "fault":
                self.instr.inject_fault(e["tag"], e["kind"], e.get("value", 0.0), self.plant.t, e.get("rate_per_h", 0.0))
            elif a == "tap_block":
                self.plant.tap_block[e["phase"]] = bool(e["value"])
            elif a == "feeder_bias":
                # unmeasured dosing error: the plant receives setpoint x value while the
                # feeder signal and the operator/twin still see the setpoint (Chagres dust
                # feeder: set 2.6 t/h, delivered 3.9 t/h - Bergh et al., IFAC MMM 2012)
                f = e["field"]
                sp = getattr(self.plant.inp, f) - self.feeder_bias.get(f, 0.0) / 1.0
                self.feeder_mult[f] = float(e["value"])
                self.feeder_bias[f] = sp * (self.feeder_mult[f] - 1.0)
                setattr(self.plant.inp, f, sp + self.feeder_bias[f])
                tag = FEEDER_TAGS.get(f)
                if tag:
                    self.instr.inject_fault(tag, "bias", -self.feeder_bias[f], self.plant.t, 0.0)
            self.applied_events.append(dict(e, applied_t_s=self.plant.t))

    def set_inputs(self, changes: dict) -> dict:
        with self.lock:
            applied = {}
            for k, v in changes.items():
                if k not in INPUT_LIMITS:
                    raise ValueError(f"input '{k}' cannot be changed here")
                lo, hi = INPUT_LIMITS[k]
                if not (lo <= float(v) <= hi):
                    raise ValueError(f"{k}={v} outside allowed range [{lo}, {hi}]")
                mult = self.feeder_mult.get(k, 1.0)
                if mult != 1.0:  # keep an active unmeasured feeder bias proportional to the new setpoint
                    self.feeder_bias[k] = float(v) * (mult - 1.0)
                    tag = FEEDER_TAGS.get(k)
                    if tag:
                        self.instr.inject_fault(tag, "bias", -self.feeder_bias[k], self.plant.t, 0.0)
                setattr(self.plant.inp, k, float(v) * mult)
                applied[k] = float(v)
            return applied

    def u_now(self):
        """Operator setpoints (what the twin knows): true plant inputs minus any
        unmeasured feeder bias."""
        u = u_from_input(self.plant.inp)
        for f, b in self.feeder_bias.items():
            if f in U_NAMES:
                u[U_NAMES.index(f)] -= b
        return u

    # -------------------------------------------------------------- step
    def step(self, n: int = 1) -> List[dict]:
        out = []
        with self.lock:
            for _ in range(n):
                self._apply_events()
                rec = self.plant.step()
                meas = self.instr.measure(self.plant.t, rec, rec["events"])
                # estimator: predict with the operator inputs and measured tap rates
                u = self.u_now()
                d = np.array([rec["matte_tap_tph"], rec["slag_tap_tph"]])
                self.ekf.predict(u, d)
                upd = []
                for m in meas:
                    if m.get("estimator_name") and m["value"] is not None:
                        upd.append(self.ekf.update(m["estimator_name"], m["value"], m["sample_time"], m["quality"]))
                    if m["kind"] == "lab":
                        self.lab_results.append(m)
                    self.last_meas_t[m["tag"]] = m["ingestion_time"]
                self.measurements.extend(meas)
                self.measurements = self.measurements[-3000:]
                self.lab_results = self.lab_results[-500:]
                est = self.ekf.summary()
                xs = est["states"]
                extra = [dict(code=f"SENSOR_{k}", priority="low", message=f"{k}: {v}") for k, v in self.ekf.flags.items()]
                changes = self.alarms.evaluate(self.plant.t, rec, extra)
                recommendation = None
                mpc_every = max(int(round(self.mpc_cfg.dt_s / self.dt)), 1)
                if self.mpc_enabled and self.plant.solver_stats["steps"] % mpc_every == 0:
                    recommendation = self._run_mpc(rec)
                self.seq += 1
                compact = self._compact(rec, est, meas, changes, recommendation, upd)
                self.history.append(compact)
                self.history = self.history[-4000:]
                self.latest = rec
                out.append(compact)
                if self.plant.solver_stats["steps"] % 10 == 0:
                    self.checkpoint()
        return out

    def _run_mpc(self, rec):
        x = self.ekf.x
        u = self.u_now()
        d = np.array([0.0, 0.0])
        ages = [self.plant.t - self.last_meas_t.get(t, -1e9) for t in ("FSF.OFFGAS.SO2_DRY_PCT", "FSF.UPTAKE.T_EXIT_C")]
        rejects = sum(1 for i in list(self.ekf.innov_log)[-10:] if not i.get("applied"))
        y_meas = {}
        r = self.mpc.advise(x, u, d, data_age_s=max(ages), estimator_ok=rejects < 6, y_meas=None,
                            P_x=self.ekf.P, mode="simulation")
        r["sim_t_s"] = self.plant.t
        r["session_id"] = self.id
        self.last_rec = r
        self.recommendations.append({k: r.get(k) for k in ("id", "status", "reason_codes", "sim_t_s", "first_move",
                                                            "solve_time_s", "active_constraints")})
        self.recommendations = self.recommendations[-300:]
        try:
            with SessionLocal() as s:
                s.add(RecommendationRow(id=r["id"], session_id=self.id, status=r["status"], payload=_safe(r)))
                s.commit()
        except Exception:
            pass
        if self.mpc_auto_apply and r["status"] == "recommendation":
            for k, v in r["recommended_u"].items():
                if k in INPUT_LIMITS:
                    setattr(self.plant.inp, k, float(v))
            r["applied_in_simulation"] = True
        return r

    def decide(self, rec_id: str, decision: str, user: str, note: str = "") -> dict:
        if decision not in ("accept", "reject"):
            raise ValueError("decision must be accept|reject")
        with self.lock:
            r = self.last_rec
            if not r or r["id"] != rec_id:
                raise ValueError("recommendation not current (expired or superseded) - not applied")
            age = self.plant.t - r.get("sim_t_s", 0)
            if age > r.get("ttl_s", 300):
                raise ValueError("recommendation expired - not applied")
            if r["status"] != "recommendation":
                raise ValueError("no actionable recommendation")
            applied = {}
            if decision == "accept":
                for k, v in r["recommended_u"].items():
                    if k in INPUT_LIMITS:
                        setattr(self.plant.inp, k, float(v)); applied[k] = float(v)
            try:
                with SessionLocal() as s:
                    row = s.get(RecommendationRow, rec_id)
                    if row:
                        row.decision = decision; row.decided_by = user; row.decided_at = now(); row.decision_note = note
                        s.commit()
            except Exception:
                pass
            r["decision"] = decision
            return dict(id=rec_id, decision=decision, applied_to_simulation=applied,
                        note="SIMULATION ONLY - no plant write path exists")

    def _compact(self, rec, est, meas, changes, recommendation, upd):
        keys = ["t_s", "t_h", "matte_t", "slag_t", "h_matte_m", "h_slag_m", "bath_level_m", "matte_Cu_wt",
                "matte_Fe_wt", "slag_Cu_wt", "slag_Cu_entrained_wt", "slag_Fe3O4_wt", "slag_SiO2_wt", "slag_Fe_SiO2",
                "T_matte_C", "T_slag_C", "T_gas_settler_C", "T_shaft_exit_C", "T_uptake_exit_C", "slag_superheat_K",
                "matte_superheat_K", "slag_liquidus_C", "matte_liquidus_C", "SO2_dry_vol_pct", "O2_dry_vol_pct",
                "offgas_wet_Nm3h", "matte_tap_tph", "slag_tap_tph", "matte_tap_open", "slag_tap_open",
                "Q_gas_to_bath_MW", "Q_cooling_MW", "Q_shell_MW", "Q_shaft_MW", "Q_uptake_MW", "whb_recoverable_MW",
                "entrainment_frac", "slag_viscosity_Pa_s", "slag_residence_h", "dust_tph", "dust_bin_t",
                "dust_in_transit_t", "shaft_eta_O2", "r_magnetite_kmolps"]
        c = {k: rec.get(k) for k in keys}
        c["inputs"] = rec["inputs"]
        c["seq"] = self.seq
        c["refractory_nodes_K"] = rec["refractory_nodes_K"]
        c["balance"] = {"max_element_residual_pct": rec["balance"]["max_element_residual_pct"],
                        "energy_residual_pct": rec["balance"]["energy_residual_pct"]}
        c["events"] = rec["events"]
        c["estimate"] = {"x": est["states"], "std": est["std"], "flags": est["flags"]}
        c["measurements"] = {m["tag"]: m["value"] for m in meas}
        c["lab"] = [m for m in meas if m["kind"] == "lab"]
        c["alarm_changes"] = changes
        c["estimator_updates"] = [u for u in upd if u.get("tag")][:20]
        c["solver"] = rec["solver"]
        if recommendation:
            c["mpc"] = {k: recommendation.get(k) for k in ("id", "status", "reason_codes", "solve_time_s",
                                                           "first_move", "active_constraints")}
        return c

    # ------------------------------------------------------------ runner
    def start(self, speed: float = 1.0, max_steps: int = 100000):
        self.speed = max(0.1, min(float(speed), 50.0))
        if self.running:
            return
        self.running = True
        self.status = "running"

        def loop():
            k = 0
            while self.running and k < max_steps:
                t0 = time.time()
                try:
                    self.step(1)
                except Exception as exc:
                    self.status = f"error: {exc}"
                    self.running = False
                    break
                k += 1
                time.sleep(max(0.0, 1.0 / self.speed - (time.time() - t0)))
            if self.status == "running":
                self.status = "paused"
        self._runner = threading.Thread(target=loop, daemon=True, name=f"runner-{self.id}")
        self._runner.start()

    def pause(self):
        self.running = False
        self.status = "paused"

    def checkpoint(self):
        try:
            ck = self.plant.checkpoint()
            with SessionLocal() as s:
                row = s.get(SimulationRow, self.id)
                if row is None:
                    row = SimulationRow(id=self.id, owner=self.owner, config=_safe(self.config))
                    s.add(row)
                row.checkpoint = _safe(ck); row.checkpoint_hash = ck["hash"]; row.status = self.status
                row.updated_at = now(); row.version = (row.version or 0) + 1
                s.commit()
        except Exception:
            pass

    def state(self) -> dict:
        with self.lock:
            return dict(id=self.id, status=self.status, running=self.running, seq=self.seq, t_s=self.plant.t,
                        dt_s=self.dt, scenario=self.scenario, pending_events=self.events,
                        applied_events=self.applied_events[-50:], latest=_safe(self.latest),
                        estimator=_safe(self.ekf.summary()), alarms=self.alarms.view(),
                        recommendation=_safe(self.last_rec), mpc_enabled=self.mpc_enabled,
                        mpc_auto_apply=self.mpc_auto_apply, inputs=_safe(self.plant.inp.to_dict()),
                        mismatch=self.config.get("mismatch", True), geometry=self.plant.geom.to_dict(),
                        tap_policy=self.plant.tap_policy, tap_block=self.plant.tap_block,
                        solver_stats=self.plant.solver_stats, faults=self.instr.faults,
                        pending_lab=len(self.instr.pending_lab), data_kind="SIMULATED (synthetic instruments)")


def _safe(x):
    import json
    return json.loads(json.dumps(x, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))


class SessionStore:
    def __init__(self):
        self.sessions: Dict[str, SimSession] = {}
        self.lock = threading.Lock()

    def create(self, config: dict, owner: str) -> SimSession:
        with self.lock:
            if len(self.sessions) >= get_settings().max_sessions:
                # evict the oldest idle session
                idle = [s for s in self.sessions.values() if not s.running]
                if not idle:
                    raise RuntimeError("maximum concurrent sessions reached")
                old = min(idle, key=lambda s: s.created)
                old.checkpoint()
                self.sessions.pop(old.id)
            s = SimSession(config, owner)
            self.sessions[s.id] = s
        s.checkpoint()
        return s

    def get(self, sid: str) -> SimSession:
        s = self.sessions.get(sid)
        if s:
            return s
        # restore from persisted checkpoint (estimator re-initialised from plant state - documented)
        with SessionLocal() as db:
            row = db.get(SimulationRow, sid)
            if not row or not row.checkpoint:
                raise KeyError(sid)
            cfg = dict(row.config or {}); cfg["id"] = sid
        s = SimSession(cfg, row.owner or "anonymous")
        s.plant = DynamicFurnace.restore(row.checkpoint)
        s.status = "restored"
        with self.lock:
            self.sessions[sid] = s
        return s

    def delete(self, sid: str):
        with self.lock:
            s = self.sessions.pop(sid, None)
        if s:
            s.pause()


STORE = SessionStore()
