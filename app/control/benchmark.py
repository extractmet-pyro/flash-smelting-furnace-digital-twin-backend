"""Closed-loop benchmark on the high-fidelity simulated plant WITH model
mismatch: open loop (fixed setpoints) vs PI/feed-forward baseline vs advisory
MPC applied in simulation. Same scenario, seed, estimator and instruments for
every strategy. Metrics are computed on the true (simulated) plant outputs.
SIMULATION ONLY."""
from __future__ import annotations

import time
from typing import Callable, Dict, List, Optional

import numpy as np

from app.control.baseline import PIBaseline
from app.control.constraints import MPCConfig
from app.physics.reduced import Y_NAMES, U_NAMES
from app.services.sessions import SimSession

TARGETS = {"production_grade_wt": 62.0, "T_matte_C": 1255.0, "slag_Fe_SiO2": 1.40}
METRIC_CVS = {"matte_Cu_wt": 62.0, "T_matte_C": 1255.0, "slag_Fe_SiO2": 1.40}
YI = {n: i for i, n in enumerate(Y_NAMES)}


def run_strategy(strategy: str, hours: float, scenario: str, seed: int, progress: Optional[Callable] = None,
                 cancel: Optional[Callable] = None) -> dict:
    s = SimSession({"scenario": scenario, "seed": seed, "mismatch": True, "mpc_enabled": strategy == "mpc",
                    "mpc_auto_apply": strategy == "mpc"})
    n = int(hours * 3600 / s.dt)
    pi = None
    if strategy == "pi_baseline":
        pi = PIBaseline(s.mpc_cfg, s.u_now(), TARGETS, s.dt * 2)
    traj = {k: [] for k in list(METRIC_CVS) + ["t_h", "slag_Cu_wt", "slag_tap_tph", "oxygen_Nm3h", "fuel_kgph",
                                               "flux_tph", "air_Nm3h", "offgas_wet_Nm3h", "slag_superheat_K"]}
    lat = []
    infeas = 0
    t0 = time.perf_counter()
    for k in range(n):
        if cancel and cancel():
            raise RuntimeError("cancelled")
        c = s.step(1)[-1]
        if pi is not None and k % 2 == 0:
            y = s.model.h(s.ekf.x, s.u_now())
            u = pi.step({kk: y[YI[kk]] for kk in TARGETS}, s.plant.inp.dry_concentrate_tph)
            for i, nm in enumerate(U_NAMES):
                if nm != "recycle_dry_tph":
                    setattr(s.plant.inp, nm, float(u[i]))
        if "mpc" in c:
            lat.append(c["mpc"]["solve_time_s"] or 0.0)
            if c["mpc"]["status"] != "recommendation":
                infeas += 1
        for key in METRIC_CVS:
            traj[key].append(c[key])
        traj["t_h"].append(c["t_h"]); traj["slag_Cu_wt"].append(c["slag_Cu_wt"])
        traj["slag_tap_tph"].append(c["slag_tap_tph"]); traj["oxygen_Nm3h"].append(c["inputs"]["oxygen_Nm3h"])
        traj["fuel_kgph"].append(c["inputs"]["fuel_kgph"]); traj["flux_tph"].append(c["inputs"]["flux_tph"])
        traj["air_Nm3h"].append(c["inputs"]["air_Nm3h"]); traj["offgas_wet_Nm3h"].append(c["offgas_wet_Nm3h"])
        traj["slag_superheat_K"].append(c["slag_superheat_K"])
        if progress:
            progress((k + 1) / n)
    dt_h = s.dt / 3600
    m = {}
    for key, tgt in METRIC_CVS.items():
        e = np.array(traj[key]) - tgt
        m[f"IAE_{key}"] = float(np.sum(np.abs(e)) * dt_h)
        m[f"ISE_{key}"] = float(np.sum(e ** 2) * dt_h)
        m[f"final_{key}"] = float(traj[key][-1])
    for u in ("oxygen_Nm3h", "fuel_kgph", "flux_tph", "air_Nm3h"):
        m[f"TV_{u}"] = float(np.sum(np.abs(np.diff(traj[u]))))
    m["oxygen_used_kNm3"] = float(np.sum(traj["oxygen_Nm3h"]) * dt_h / 1000)
    m["fuel_used_t"] = float(np.sum(traj["fuel_kgph"]) * dt_h / 1000)
    m["cu_to_slag_t"] = float(np.sum(np.array(traj["slag_tap_tph"]) * np.array(traj["slag_Cu_wt"]) / 100) * dt_h)
    m["offgas_limit_violations"] = int(np.sum(np.array(traj["offgas_wet_Nm3h"]) > 45000))
    m["superheat_below_25K_steps"] = int(np.sum(np.array(traj["slag_superheat_K"]) < 25))
    m["mpc_no_recommendation_count"] = infeas
    m["mpc_solve_time_s_p50"] = float(np.median(lat)) if lat else None
    m["mpc_solve_time_s_p95"] = float(np.percentile(lat, 95)) if lat else None
    m["wall_time_s"] = time.perf_counter() - t0
    return dict(strategy=strategy, metrics=m, trajectory=traj)


def benchmark(hours=4.0, scenario="blend_change", strategies=("open_loop", "pi_baseline", "mpc"), seed=7,
              progress=None, cancel=None) -> dict:
    out = {}
    for i, st in enumerate(strategies):
        sub = (lambda f, i=i: progress((i + f) / len(strategies))) if progress else None
        out[st] = run_strategy(st, hours, scenario, seed, sub, cancel)
    return dict(scenario=scenario, hours=hours, seed=seed, targets=METRIC_CVS, results=out,
                note="true plant has parameter mismatch vs twin models; metrics on simulated plant outputs; "
                     "SIMULATION ONLY")
