"""Reproducible training of physics-residual soft sensors.

For each target: residual = lab label - physics prediction. Candidates:
physics-only (residual 0), persistence (last released residual), ridge
regression, histogram gradient boosting (+ q10/q90 quantile models, CQR).
Splits are time ordered with a gap at least as long as the longest lag
window; scalers are fitted on the training block only; one complete campaign
is held out; rolling-origin evaluation gives three additional folds.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.features import build, TARGETS, leakage_check
from app.ml.gates import OODGate
from app.ml.uncertainty import conformal_margin, coverage

GAP = 24  # >= longest rolling window (24 rows)
HGB_PARAMS = dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20, l2_regularization=1.0)


def _metrics(y, yhat) -> dict:
    e = yhat - y
    ss = float(np.sum((y - y.mean()) ** 2))
    return dict(MAE=float(np.mean(np.abs(e))), RMSE=float(np.sqrt(np.mean(e ** 2))), bias=float(np.mean(e)),
                R2=float(1 - np.sum(e ** 2) / ss) if ss > 0 else float("nan"), n=int(len(y)))


def _fit_models(Xtr, ytr, seed):
    ridge = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(), Ridge(alpha=3.0))
    ridge.fit(Xtr, ytr)
    hgb = HistGradientBoostingRegressor(random_state=seed, **HGB_PARAMS).fit(Xtr, ytr)
    qlo = HistGradientBoostingRegressor(loss="quantile", quantile=0.1, random_state=seed, **HGB_PARAMS).fit(Xtr, ytr)
    qhi = HistGradientBoostingRegressor(loss="quantile", quantile=0.9, random_state=seed, **HGB_PARAMS).fit(Xtr, ytr)
    return ridge, hgb, qlo, qhi


def train_target(df: pd.DataFrame, target: str, seed: int = 0, progress: Optional[Callable] = None) -> dict:
    t0 = time.perf_counter()
    X, resid, phys, feats = build(df, target)
    y_lab = df[target].values
    n = len(df)
    holdout_campaign = int(df["campaign"].max())
    in_cmp = df["campaign"].values == holdout_campaign
    idx = np.arange(n)
    dev = idx[~in_cmp]
    n_dev = len(dev)
    tr_end = int(0.70 * n_dev)
    va_start = tr_end + GAP
    va_end = n_dev
    tr = dev[GAP:tr_end]  # skip warm-up rows of lag features
    va = dev[va_start:va_end]
    te = idx[in_cmp][GAP:]  # held-out campaign (after its own warm-up)
    Xv = X.values
    # anchored residual: learn the deviation from the recent released residual level so that the
    # model handles campaign offsets outside the training range (trees do not extrapolate)
    anchor = np.nan_to_num(X["resid_roll6"].values)
    target_v = resid.values - anchor
    ridge, hgb, qlo, qhi = _fit_models(Xv[tr], target_v[tr], seed)
    if progress:
        progress(0.5)
    q = conformal_margin(anchor[va] + qlo.predict(Xv[va]), anchor[va] + qhi.predict(Xv[va]), resid.values[va], alpha=0.2)
    res = {}
    for split, ii in (("validation", va), ("test_holdout_campaign", te)):
        yp = phys.values[ii]
        y = y_lab[ii]
        pers = np.nan_to_num(X["resid_lag1"].values[ii])
        out = {"physics_only": _metrics(y, yp),
               "persistence": _metrics(y, yp + pers),
               "ridge_residual": _metrics(y, yp + anchor[ii] + ridge.predict(Xv[ii])),
               "hgb_residual": _metrics(y, yp + anchor[ii] + hgb.predict(Xv[ii]))}
        lo = yp + anchor[ii] + qlo.predict(Xv[ii]) - q
        hi = yp + anchor[ii] + qhi.predict(Xv[ii]) + q
        out["interval_80_coverage"] = coverage(lo, hi, y)
        out["interval_mean_width"] = float(np.mean(hi - lo))
        res[split] = out
    # errors by regime (campaign) on the whole time-ordered evaluation
    by_regime = {}
    ev = np.concatenate([va, te])
    for c in sorted(set(df["campaign"].values[ev])):
        m = ev[df["campaign"].values[ev] == c]
        by_regime[int(c)] = {"hgb_residual": _metrics(y_lab[m], phys.values[m] + anchor[m] + hgb.predict(Xv[m])),
                             "physics_only": _metrics(y_lab[m], phys.values[m])}
    # rolling-origin folds (development block only)
    folds = []
    for frac in (0.4, 0.55, 0.7):
        e1 = int(frac * n_dev)
        tri = dev[GAP:e1]
        tei = dev[e1 + GAP:min(e1 + GAP + int(0.12 * n_dev), n_dev)]
        if len(tei) < 20:
            continue
        m = HistGradientBoostingRegressor(random_state=seed, **HGB_PARAMS).fit(Xv[tri], target_v[tri])
        folds.append(dict(train_rows=int(len(tri)), test_rows=int(len(tei)),
                          hgb=_metrics(y_lab[tei], phys.values[tei] + anchor[tei] + m.predict(Xv[tei])),
                          physics_only=_metrics(y_lab[tei], phys.values[tei])))
    gate = OODGate(np.nan_to_num(Xv[tr], nan=np.nanmedian(Xv[tr], axis=0)), feats)
    try:
        from sklearn.inspection import permutation_importance
        pi = permutation_importance(hgb, np.nan_to_num(Xv[va]), target_v[va], n_repeats=5, random_state=seed)
        imp = sorted(zip(feats, pi.importances_mean.tolist()), key=lambda t: -t[1])
    except Exception:  # pragma: no cover
        imp = []
    leak = leakage_check(df, target)
    return dict(
        target=target, physics_feature=TARGETS[target], features=feats, seed=seed,
        hyperparameters=dict(hgb=HGB_PARAMS, ridge_alpha=3.0, gap_rows=GAP, interval="CQR 80 %",
                             target_form="anchored residual: label - physics - rolling mean of last 6 released residuals"),
        splits=dict(train=[int(tr[0]), int(tr[-1])], validation=[int(va[0]), int(va[-1])],
                    test_holdout_campaign=holdout_campaign, test_rows=int(len(te))),
        metrics=res, by_regime=by_regime, rolling_origin=folds, conformal_margin=q,
        feature_importance=[dict(feature=f, importance=v) for f, v in imp],
        importance_note="permutation importance on validation; contribution to prediction, not causation",
        leakage_check=leak, models=dict(ridge=ridge, hgb=hgb, qlo=qlo, qhi=qhi), gate=gate,
        timing_s=time.perf_counter() - t0, data_kind="SYNTHETIC DEMO",
    )
