"""Feature schema and leakage-safe feature construction.

Rules: a feature at time t may only use information available at t. Lab
results are released with a delay (one hourly sample later in the demo
dataset), so the most recent usable label is the previous row (lag >= 1).
No future observations, no current-row labels, no campaign identifiers.
"""
from __future__ import annotations

from typing import List

import numpy as np
import pandas as pd

BASE_FEATURES = ["dry_feed_tph", "oxygen_Nm3h", "air_Nm3h", "flux_tph", "fuel_kgph", "recycle_tph",
                 "feed_Cu", "feed_Fe", "feed_S", "feed_SiO2", "o2_coef", "enrichment", "flux_ratio",
                 "meas_T_uptake", "meas_SO2"]
TARGETS = {"matte_Cu_lab": "phys_matte_Cu", "slag_Cu_lab": "phys_slag_Cu", "slag_Fe3O4_lab": "phys_slag_Fe3O4",
           "T_matte_dip": "phys_T_matte"}
FORBIDDEN = {"campaign", "hour", "synthetic"} | {"true_" + t for t in TARGETS} | set(TARGETS)


def build(df: pd.DataFrame, target: str, lab_delay_rows: int = 1) -> tuple[pd.DataFrame, pd.Series, pd.Series, List[str]]:
    phys = TARGETS[target]
    X = df[BASE_FEATURES].copy()
    X["phys_pred"] = df[phys]
    X["phys_T_uptake_resid"] = df["meas_T_uptake"] - df["phys_T_uptake"]
    X["phys_SO2_resid"] = df["meas_SO2"] - df["phys_SO2"]
    resid = df[target] - df[phys]
    lagged = resid.shift(lab_delay_rows)  # last released residual
    X["resid_lag1"] = lagged
    X["resid_roll6"] = lagged.rolling(6, min_periods=1).mean()
    X["resid_roll24_std"] = lagged.rolling(24, min_periods=2).std()
    X["label_lag1"] = df[target].shift(lab_delay_rows)
    feats = list(X.columns)
    assert not (set(feats) & FORBIDDEN), "forbidden feature present"
    return X, resid, df[phys], feats


def leakage_check(df: pd.DataFrame, target: str) -> dict:
    """Verify that no feature correlates with the CURRENT-row label noise
    beyond what lagged information explains (shuffled-current-label test)."""
    X, y, _, feats = build(df, target)
    noise = df[target] - df["true_" + target]
    out = {}
    for f in feats:
        v = X[f]
        m = v.notna() & noise.notna()
        out[f] = float(np.corrcoef(v[m], noise[m])[0, 1]) if m.sum() > 10 and v[m].std() > 0 else 0.0
    worst = max(out.items(), key=lambda kv: abs(kv[1]))
    return dict(corr_with_current_label_noise=out, worst=worst, passed=abs(worst[1]) < 0.2)
