"""SYNTHETIC hourly dataset generator for the ML demo (clearly marked, kept
separate from any real dataset).

"True plant" = first-principles model with campaign-dependent hidden
parameters (heat-loss multiplier, over-oxidation scale, droplet size, Cu2O
activity coefficient) drifting slowly; "physics" = nominal model. Labels are
true-plant outputs plus seeded measurement noise, sampled hourly with a lab
release delay; inputs follow seeded AR(1) disturbances around campaign means.
"""
from __future__ import annotations

import copy
import hashlib
import io
import time
from typing import Callable, Optional

import numpy as np
import pandas as pd

from app.physics.steady_state import SteadyInput, solve_forward, InfeasibleError

CAMPAIGNS = [
    {"blend": [("CONC-A", 1.0)], "hl": 1.00, "ox": 1.00, "d50": 500, "g": 2.5},
    {"blend": [("CONC-A", 0.6), ("CONC-B", 0.4)], "hl": 1.10, "ox": 1.15, "d50": 450, "g": 2.3},
    {"blend": [("CONC-B", 0.7), ("CONC-C", 0.3)], "hl": 1.18, "ox": 1.30, "d50": 420, "g": 2.1},
    {"blend": [("CONC-A", 0.5), ("CONC-C", 0.5)], "hl": 0.95, "ox": 0.90, "d50": 560, "g": 2.8},
    {"blend": [("CONC-A", 0.8), ("CONC-B", 0.2)], "hl": 1.05, "ox": 1.05, "d50": 480, "g": 2.6},
    {"blend": [("CONC-C", 0.6), ("CONC-B", 0.4)], "hl": 1.22, "ox": 1.25, "d50": 400, "g": 2.0},
]
LABEL_NOISE = {"matte_Cu_lab": 0.35, "slag_Cu_lab": 0.10, "slag_Fe3O4_lab": 0.6, "T_matte_dip": 8.0}
TARGET_MAP = {"matte_Cu_lab": "matte_grade_Cu_wt", "slag_Cu_lab": "slag_Cu_total_wt",
              "slag_Fe3O4_lab": "slag_Fe3O4_wt", "T_matte_dip": "T_matte_C"}


def generate(n_hours: int = 1200, seed: int = 11, progress: Optional[Callable] = None) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    base = SteadyInput()
    per = n_hours // len(CAMPAIGNS)
    rows = []
    state = np.zeros(6)
    phi = 0.9
    cache_true, cache_phys = {}, {}
    t0 = time.perf_counter()
    for h in range(n_hours):
        ci = min(h // per, len(CAMPAIGNS) - 1)
        c = CAMPAIGNS[ci]
        state = phi * state + rng.normal(0, 1, 6) * np.sqrt(1 - phi ** 2)
        feed = 100.0 * (1 + 0.04 * state[0])
        cu = sum(f * {"CONC-A": 30.0, "CONC-B": 24.0, "CONC-C": 38.0}[l] for l, f in c["blend"])
        o2 = base.oxygen_stream_Nm3h * (feed / 100.0) * (1 + 0.03 * state[1]) * (1 + 0.004 * (30 - cu))
        air = base.air_stream_Nm3h * (1 + 0.05 * state[2])
        flux = base.flux_tph * (feed / 100.0) * (1 + 0.06 * state[3])
        fuel = max(base.settler_burner_fuel_kgph * (1 + 0.5 * state[4]), 0.0)
        rec = max(base.recycle_dry_tph * (1 + 0.15 * state[5]), 0.0)
        drift = 1 + 0.03 * np.sin(2 * np.pi * h / 97.0)
        inp_d = base.to_dict()
        inp_d.update(dry_concentrate_tph=feed, oxygen_stream_Nm3h=o2, air_stream_Nm3h=air, flux_tph=flux,
                     settler_burner_fuel_kgph=fuel, recycle_dry_tph=rec,
                     blend_lots=[{"lot_id": l, "fraction": f} for l, f in c["blend"]])
        true_d = copy.deepcopy(inp_d)
        true_d["params"] = {"heat_loss_multiplier": c["hl"] * drift, "overox_scale": c["ox"],
                            "settler": {"droplet_d50_um": c["d50"]}, "eq": {"gamma_CuO05": c["g"]}}
        try:
            rt = solve_forward(SteadyInput(**true_d), shaft_cache=cache_true)
            rp = solve_forward(SteadyInput(**inp_d), shaft_cache=cache_phys)
        except InfeasibleError:
            continue
        kt, kp = rt["kpis"], rp["kpis"]
        blend_assay = {"Cu": 0.0, "Fe": 0.0, "S": 0.0, "SiO2": 0.0}
        for l, f in c["blend"]:
            a = {"CONC-A": {"Cu": 30, "Fe": 28, "S": 31, "SiO2": 7}, "CONC-B": {"Cu": 24, "Fe": 30.5, "S": 32.85, "SiO2": 8},
                 "CONC-C": {"Cu": 38, "Fe": 22, "S": 29, "SiO2": 6}}[l]
            for k in blend_assay:
                blend_assay[k] += f * a[k]
        row = dict(hour=h, campaign=ci, synthetic=True,
                   dry_feed_tph=feed, oxygen_Nm3h=o2, air_Nm3h=air, flux_tph=flux, fuel_kgph=fuel, recycle_tph=rec,
                   feed_Cu=blend_assay["Cu"], feed_Fe=blend_assay["Fe"], feed_S=blend_assay["S"],
                   feed_SiO2=blend_assay["SiO2"], o2_coef=kp["oxygen_coefficient_Nm3_per_t"],
                   enrichment=kp["enrichment_O2_mol_pct"], flux_ratio=flux / feed,
                   phys_matte_Cu=kp["matte_grade_Cu_wt"], phys_slag_Cu=kp["slag_Cu_total_wt"],
                   phys_slag_Fe3O4=kp["slag_Fe3O4_wt"], phys_T_matte=kp["T_matte_C"],
                   phys_T_uptake=kp["T_uptake_exit_C"], phys_SO2=kp["SO2_dry_vol_pct"],
                   meas_T_uptake=kt["T_uptake_exit_C"] + rng.normal(0, 15),
                   meas_SO2=kt["SO2_dry_vol_pct"] + rng.normal(0, 0.8))
        for lab, kk in TARGET_MAP.items():
            row[lab] = kt[kk] + rng.normal(0, LABEL_NOISE[lab])
            row["true_" + lab] = kt[kk]
        rows.append(row)
        if progress and h % 20 == 0:
            progress(h / n_hours)
    df = pd.DataFrame(rows)
    df.attrs["generator"] = dict(seed=seed, n_hours=n_hours, timing_s=time.perf_counter() - t0)
    return df


def data_hash(df: pd.DataFrame) -> str:
    buf = io.StringIO()
    df.to_csv(buf, index=False, float_format="%.6g")
    return hashlib.sha256(buf.getvalue().encode()).hexdigest()
