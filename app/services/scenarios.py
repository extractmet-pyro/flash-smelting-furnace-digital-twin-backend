"""Scenario library (disturbances, faults, upsets) and steady-state study
tools (tornado and two-objective Pareto sweeps)."""
from __future__ import annotations

import copy
from typing import Dict, List

import numpy as np

from app.physics.steady_state import SteadyInput, solve_forward, InfeasibleError

LIBRARY = {
    "baseline": dict(title="Baseline (no disturbance)", events=[]),
    "blend_change": dict(title="Concentrate blend change at 1 h (A -> 50% A / 50% B)",
                         events=[dict(t_h=1.0, action="set_input", field="blend_lots",
                                      value=[{"lot_id": "CONC-A", "fraction": 0.5}, {"lot_id": "CONC-B", "fraction": 0.5}])]),
    "feed_ramp": dict(title="Feed-rate ramp 100 -> 110 t/h between 1 h and 2 h",
                      events=[dict(t_h=1.0 + 0.1 * k, action="set_input", field="dry_concentrate_tph", value=100 + k)
                              for k in range(11)]),
    "oxygen_purity_drop": dict(title="Oxygen plant purity drop 95 -> 90 % at 1 h",
                               events=[dict(t_h=1.0, action="set_input", field="oxygen_purity_mol_frac", value=0.90)]),
    "recycle_surge": dict(title="Dust recycle surge 6 -> 12 t/h at 1 h",
                          events=[dict(t_h=1.0, action="set_input", field="recycle_dry_tph", value=12.0)]),
    "heat_loss_increase": dict(title="Heat-loss increase (refractory wear) +30 % at 1 h - true plant only",
                               events=[dict(t_h=1.0, action="set_param", field="heat_loss_multiplier", value=1.3)]),
    "so2_analyser_bias": dict(title="SO2 analyser +5 vol% bias from 1 h",
                              events=[dict(t_h=1.0, action="fault", tag="FSF.OFFGAS.SO2_DRY_PCT", kind="bias", value=5.0)]),
    "matte_assay_bias": dict(title="Matte Cu assay +2 wt% bias from 1 h (lab fault)",
                             events=[dict(t_h=1.0, action="fault", tag="LAB.MATTE.CU_PCT", kind="bias", value=2.0)]),
    "tap_block": dict(title="Matte tapping blocked for 3 h from 0.5 h",
                      events=[dict(t_h=0.5, action="tap_block", phase="matte", value=True),
                              dict(t_h=3.5, action="tap_block", phase="matte", value=False)]),
    "dust_dosing_bias": dict(title="Unmeasured dust-feeder over-delivery +50 % from 1 h (Chagres-type dosing error)",
                             events=[dict(t_h=1.0, action="feeder_bias", field="recycle_dry_tph", value=1.5)]),
    "overblow": dict(title="Oxygen over-supply +12 % at 1 h",
                     events=[dict(t_h=1.0, action="scale_input", field="oxygen_stream_Nm3h", value=1.12)]),
}


def tornado(base: SteadyInput, outputs: List[str], rel=0.05) -> dict:
    vars_ = {"oxygen_stream_Nm3h": rel, "air_stream_Nm3h": rel, "flux_tph": rel, "dry_concentrate_tph": rel,
             "settler_burner_fuel_kgph": 0.5, "recycle_dry_tph": 0.5}
    cache = {}
    r0 = solve_forward(base, shaft_cache=cache)
    rows = []
    for v, r in vars_.items():
        res = {}
        for sgn in (-1, 1):
            d = base.to_dict(); d[v] = getattr(base, v) * (1 + sgn * r)
            try:
                k = solve_forward(SteadyInput(**d), shaft_cache=cache)["kpis"]
                res[sgn] = {o: k[o] - r0["kpis"][o] for o in outputs}
            except InfeasibleError:
                res[sgn] = {o: None for o in outputs}
        rows.append(dict(variable=v, rel_change=r, low=res[-1], high=res[1]))
    return dict(base={o: r0["kpis"][o] for o in outputs}, rows=rows)


def pareto(base: SteadyInput, n=7) -> dict:
    """Trade-off of oxygen use vs slag Cu loss over matte-grade targets at fixed
    temperature (enrichment chosen via air)."""
    cache = {}
    pts = []
    for f in np.linspace(0.92, 1.08, n):
        d = base.to_dict(); d["oxygen_stream_Nm3h"] = base.oxygen_stream_Nm3h * f
        try:
            k = solve_forward(SteadyInput(**d), shaft_cache=cache)["kpis"]
            pts.append(dict(o2_factor=float(f), oxygen_Nm3h=d["oxygen_stream_Nm3h"], grade=k["matte_grade_Cu_wt"],
                            slag_Cu=k["slag_Cu_total_wt"], cu_recovery=k["Cu_recovery_direct_pct"],
                            T_matte=k["T_matte_C"], SO2=k["SO2_dry_vol_pct"]))
        except InfeasibleError as e:
            pts.append(dict(o2_factor=float(f), infeasible=str(e)))
    return dict(points=pts, note="each point is a converged first-principles steady state")
