"""Bounded, regularised parameter calibration with identifiability report.

Objective (documented):
    J(theta) = sum_windows sum_targets ((y_model - y_meas)/sigma)^2
             + sum_params ((theta - theta_prior)/sigma_prior)^2
subject to bounds. Only parameters listed in CALIBRATABLE may be fitted, and
only a user-selected subset is estimated per run (never all every cycle).
Identifiability: singular values of the scaled Jacobian at the optimum; a
parameter whose column norm is < 1 % of the largest is reported unidentifiable.
"""
from __future__ import annotations

import copy
import time
from typing import Dict, List

import numpy as np
from scipy.optimize import least_squares

from app.physics.steady_state import SteadyInput, solve_forward, InfeasibleError

# name -> (path in params, prior, prior_sigma, lower, upper, unit, status)
CALIBRATABLE = {
    "heat_loss_multiplier": (("heat_loss_multiplier",), 1.0, 0.2, 0.5, 2.0, "-", "demo"),
    "overox_scale": (("overox_scale",), 1.0, 0.3, 0.3, 2.5, "-", "demo"),
    "k_mag_per_s": (("settler", "k_mag_per_s"), 2.0e-4, 1.0e-4, 2e-5, 2e-3, "1/s", "demo"),
    "droplet_d50_um": (("settler", "droplet_d50_um"), 500.0, 150.0, 100.0, 1500.0, "um", "demo"),
    "gamma_CuO05": (("eq", "gamma_CuO05"), 2.5, 1.0, 0.8, 8.0, "-", "demo"),
}
TARGET_SIGMA = {"matte_grade_Cu_wt": 0.4, "T_matte_C": 8.0, "slag_Fe3O4_wt": 0.6, "slag_Cu_total_wt": 0.12,
                "T_uptake_exit_C": 15.0, "O2_dry_vol_pct": 0.3}


def _set(params: dict, path, value):
    d = params
    for p in path[:-1]:
        d = d.setdefault(p, {})
    d[path[-1]] = value


def calibrate(windows: List[dict], names: List[str], targets: List[str] | None = None, max_nfev: int = 25,
              progress=None, cancel=None) -> dict:
    """windows: [{"input": SteadyInput dict, "measured": {kpi: value}}]"""
    t0 = time.perf_counter()
    targets = targets or ["matte_grade_Cu_wt", "T_matte_C", "slag_Fe3O4_wt", "slag_Cu_total_wt"]
    for n in names:
        if n not in CALIBRATABLE:
            raise ValueError(f"parameter {n} is not calibratable")
    prior = np.array([CALIBRATABLE[n][1] for n in names])
    psig = np.array([CALIBRATABLE[n][2] for n in names])
    lb = np.array([CALIBRATABLE[n][3] for n in names])
    ub = np.array([CALIBRATABLE[n][4] for n in names])
    caches = [dict() for _ in windows]
    n_eval = {"n": 0}

    def resid(z):
        if cancel is not None and cancel():
            raise RuntimeError("cancelled")
        theta = prior + z * psig
        res = []
        for wi, w in enumerate(windows):
            d = copy.deepcopy(w["input"])
            p = copy.deepcopy(d.get("params") or {})
            for n, v in zip(names, theta):
                _set(p, CALIBRATABLE[n][0], float(v))
            d["params"] = p
            try:
                r = solve_forward(SteadyInput(**d), shaft_cache=caches[wi])
                for t in targets:
                    if t in w["measured"] and w["measured"][t] is not None:
                        res.append((r["kpis"][t] - w["measured"][t]) / TARGET_SIGMA.get(t, 1.0))
            except InfeasibleError:
                res += [30.0] * len(targets)
        n_eval["n"] += 1
        if progress:
            progress(min(n_eval["n"] / max(max_nfev * (len(names) + 1), 1), 0.99))
        return np.concatenate([np.array(res), z])  # regularisation toward prior

    z0 = np.zeros(len(names))
    sol = least_squares(resid, z0, bounds=((lb - prior) / psig, (ub - prior) / psig), max_nfev=max_nfev,
                        diff_step=1e-2)
    theta = prior + sol.x * psig
    J = sol.jac[:-len(names)] if sol.jac is not None else np.zeros((1, len(names)))
    sv = np.linalg.svd(J, compute_uv=False) if J.size else np.array([])
    coln = np.linalg.norm(J, axis=0) if J.size else np.zeros(len(names))
    ident = {n: bool(c > 0.01 * (coln.max() if coln.size else 1)) for n, c in zip(names, coln)}
    try:
        cov = np.linalg.inv(sol.jac.T @ sol.jac)
        sd = np.sqrt(np.diag(cov)) * psig
    except np.linalg.LinAlgError:
        sd = np.full(len(names), np.nan)
    data_part = sol.fun[:-len(names)]
    return dict(parameters=[dict(name=n, prior=float(prior[i]), estimate=float(theta[i]), std=float(sd[i]),
                                 lower=float(lb[i]), upper=float(ub[i]), unit=CALIBRATABLE[n][5],
                                 identifiable=ident[n], status=CALIBRATABLE[n][6]) for i, n in enumerate(names)],
                objective=dict(data=float(np.sum(data_part ** 2)), regularisation=float(np.sum(sol.x ** 2)),
                               definition="sum((y_model-y_meas)/sigma)^2 + sum((theta-prior)/sigma_prior)^2"),
                jacobian_singular_values=sv.tolist(), evaluations=n_eval["n"], success=bool(sol.success),
                message=str(sol.message), targets=targets, n_windows=len(windows),
                timing_s=time.perf_counter() - t0)
