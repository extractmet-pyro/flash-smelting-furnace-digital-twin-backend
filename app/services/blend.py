"""Concentrate blend optimiser (linear programme). Blend assays mix linearly
on a dry-mass basis. Objective: minimise cost (or maximise contained Cu)
subject to quality windows, impurity caps and inventory limits. If
infeasible, each constraint group is relaxed in turn to explain the conflict."""
from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.optimize import linprog

from app.domain.materials import demo_library, MaterialLot


def optimize(lot_ids: List[str], feed_tph: float, horizon_h: float, limits: Dict[str, list], objective="max_cu",
             lots: Dict[str, MaterialLot] | None = None) -> dict:
    lib = lots or demo_library()
    L = [lib[i] for i in lot_ids]
    keys = sorted({k for l in L for k in l.assay_wt_pct})
    A = {k: np.array([l.assay_wt_pct.get(k, 0.0) for l in L]) for k in keys}
    n = len(L)
    c = -A.get("Cu", np.zeros(n)) if objective == "max_cu" else np.array([l.cost_per_t for l in L])
    A_ub, b_ub, labels = [], [], []
    for k, (lo, hi) in limits.items():
        if k == "S_Cu_ratio":
            if hi is not None:
                A_ub.append(A["S"] - hi * A["Cu"]); b_ub.append(0.0); labels.append("S/Cu max")
            if lo is not None:
                A_ub.append(lo * A["Cu"] - A["S"]); b_ub.append(0.0); labels.append("S/Cu min")
            continue
        if k not in A:
            continue
        if hi is not None:
            A_ub.append(A[k]); b_ub.append(hi); labels.append(f"{k} max")
        if lo is not None:
            A_ub.append(-A[k]); b_ub.append(-lo); labels.append(f"{k} min")
    bounds = [(0.0, min(1.0, l.inventory_t / max(feed_tph * horizon_h, 1e-9))) for l in L]
    A_eq = [np.ones(n)]; b_eq = [1.0]

    def solve(Au, bu):
        return linprog(c, A_ub=np.array(Au) if Au else None, b_ub=np.array(bu) if bu else None, A_eq=A_eq, b_eq=b_eq,
                       bounds=bounds, method="highs")
    r = solve(A_ub, b_ub)
    out = dict(lots=lot_ids, objective=objective, feasible=bool(r.success), message=r.message)
    if r.success:
        f = r.x
        out.update(fractions={l.id: float(x) for l, x in zip(L, f)},
                   blend_assay={k: float(A[k] @ f) for k in keys},
                   tonnage_over_horizon_t={l.id: float(x * feed_tph * horizon_h) for l, x in zip(L, f)},
                   binding=[labels[i] for i in range(len(labels))
                            if abs(np.array(A_ub[i]) @ f - b_ub[i]) < 1e-7])
    else:
        expl = []
        for i, lab in enumerate(labels):
            r2 = solve([a for j, a in enumerate(A_ub) if j != i], [b for j, b in enumerate(b_ub) if j != i])
            if r2.success:
                expl.append(f"feasible if '{lab}' is relaxed")
        out["explanation"] = expl or ["infeasible even with single relaxations - check inventories / lot set"]
    return out
