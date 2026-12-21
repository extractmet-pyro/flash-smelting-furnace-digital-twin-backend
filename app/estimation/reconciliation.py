"""Weighted least-squares data reconciliation constrained by conservation.

Measured stream rates and assays are adjusted minimally (in units of their
standard deviations) so that Cu, Fe, S and SiO2 balances close over a steady
window:  min sum((x - y)/sigma)^2  s.t.  sum_in F*w - sum_out F*w = 0.
Raw values are preserved; the result lists every adjustment, its size in
sigma, a global chi-square test and individual gross-error flags.
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.optimize import minimize
from scipy.stats import chi2

# stream -> (direction, {component: assay key})
DEFAULT_TOPOLOGY = {
    "concentrate": ("in", {"Cu": "Cu", "Fe": "Fe", "S": "S", "SiO2": "SiO2"}),
    "flux": ("in", {"SiO2": "SiO2", "Fe": "Fe"}),
    "recycle": ("in", {"Cu": "Cu", "Fe": "Fe", "S": "S", "SiO2": "SiO2"}),
    "matte": ("out", {"Cu": "Cu", "Fe": "Fe", "S": "S"}),
    "slag": ("out", {"Cu": "Cu", "Fe": "Fe", "S": "S", "SiO2": "SiO2"}),
    "dust": ("out", {"Cu": "Cu", "Fe": "Fe", "S": "S", "SiO2": "SiO2"}),
    "gas": ("out", {"S": "S"}),
}


def reconcile(measured: Dict[str, dict], topology=None, components=("Cu", "Fe", "S", "SiO2")) -> dict:
    """measured[stream] = {"rate_tph": (value, sigma), "assay": {comp: (wt%, sigma)}}"""
    topo = topology or DEFAULT_TOPOLOGY
    names, y, sig = [], [], []
    for st, (_, comps) in topo.items():
        if st not in measured:
            continue
        v, s = measured[st]["rate_tph"]
        names.append((st, "rate")); y.append(v); sig.append(max(s, 1e-6))
        for c in comps:
            if c in measured[st].get("assay", {}):
                v, s = measured[st]["assay"][c]
                names.append((st, c)); y.append(v); sig.append(max(s, 1e-6))
    y = np.array(y, float); sig = np.array(sig, float)
    idx = {n: i for i, n in enumerate(names)}

    def bal(x, comp):
        tot = 0.0
        for st, (dirn, comps) in topo.items():
            if comp not in comps or (st, "rate") not in idx or (st, comp) not in idx:
                continue
            f = x[idx[(st, "rate")]] * x[idx[(st, comp)]] / 100.0
            tot += f if dirn == "in" else -f
        return tot

    comps_used = [c for c in components if any((st, c) in idx for st in topo)]
    cons = [{"type": "eq", "fun": (lambda x, c=c: bal(x, c))} for c in comps_used]
    obj = lambda x: float(np.sum(((x - y) / sig) ** 2))
    res = minimize(obj, y.copy(), constraints=cons, method="SLSQP", bounds=[(0, None)] * len(y),
                   options={"maxiter": 300, "ftol": 1e-12})
    x = res.x
    adj = (x - y) / sig
    dof = len(comps_used)
    chi = float(np.sum(adj ** 2))
    crit = float(chi2.ppf(0.95, dof)) if dof > 0 else 0.0
    rows = [dict(stream=n[0], quantity=n[1], measured=float(y[i]), sigma=float(sig[i]), reconciled=float(x[i]),
                 adjustment=float(x[i] - y[i]), adjustment_sigma=float(adj[i]),
                 gross_error_suspect=bool(abs(adj[i]) > 3.0)) for i, n in enumerate(names)]
    return dict(success=bool(res.success), message=str(res.message), rows=rows,
                imbalance_before={c: float(bal(y, c)) for c in comps_used},
                imbalance_after={c: float(bal(x, c)) for c in comps_used},
                chi_square=chi, chi_square_critical_95=crit, degrees_of_freedom=dof,
                global_test_passed=chi <= crit,
                note="raw measurements preserved; reconciled values stored separately")


def window_from_steady(ss: dict, rng=None, rel_noise=None) -> Dict[str, dict]:
    """Build a (noisy) measured window from a steady-state result for demos/tests."""
    rng = rng or np.random.default_rng(0)
    rel_noise = rel_noise or {"rate": 0.02, "assay": 0.02}
    out = {}
    so = ss["streams_out"]; si = ss["streams_in"]
    src = {"concentrate": si["concentrate"], "flux": si["flux"], "recycle": si["recycle"],
           "matte": so["matte"], "slag": so["slag"], "dust": so["dust"], "gas": so["gas"]}
    for st, d in src.items():
        rate = d["mass_tph"]
        if rate <= 0:
            continue
        ew = d["element_wt_pct"]
        assay = {}
        for c in ("Cu", "Fe", "S"):
            if c in ew:
                v = ew[c]
                assay[c] = (v * (1 + rng.normal(0, rel_noise["assay"])), max(v * rel_noise["assay"], 0.05))
        if "SiO2" in d["species_wt_pct"]:
            v = d["species_wt_pct"]["SiO2"]
            assay["SiO2"] = (v * (1 + rng.normal(0, rel_noise["assay"])), max(v * rel_noise["assay"], 0.05))
        out[st] = {"rate_tph": (rate * (1 + rng.normal(0, rel_noise["rate"])), rate * rel_noise["rate"]),
                   "assay": assay}
    return out
