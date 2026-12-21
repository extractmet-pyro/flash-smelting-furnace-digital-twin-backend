"""Confidence / out-of-distribution gates. Fall back to physics-only when the
input is outside the training domain, data are missing, the predictive
interval is too wide or the model is unavailable. Every decision is logged."""
from __future__ import annotations

from typing import Dict, List

import numpy as np


class OODGate:
    def __init__(self, X_train: np.ndarray, feature_names: List[str], margin: float = 0.05, q: float = 0.995):
        self.names = list(feature_names)
        Xt = np.asarray(X_train, float)
        Xt = Xt[~np.isnan(Xt).any(axis=1)]
        self.lo = np.nanmin(Xt, axis=0)
        self.hi = np.nanmax(Xt, axis=0)
        span = np.maximum(self.hi - self.lo, 1e-9)
        self.lo_m = self.lo - margin * span
        self.hi_m = self.hi + margin * span
        self.mu = Xt.mean(axis=0)
        cov = np.cov(Xt, rowvar=False) + 1e-6 * np.eye(Xt.shape[1])
        self.icov = np.linalg.pinv(cov)
        d = np.einsum("ij,jk,ik->i", Xt - self.mu, self.icov, Xt - self.mu)
        self.d_thr = float(np.quantile(d, q))

    def check(self, x: np.ndarray, interval_width: float | None = None, max_width: float | None = None) -> Dict:
        x = np.asarray(x, float)
        reasons = []
        if np.isnan(x).any():
            missing = [self.names[i] for i in np.where(np.isnan(x))[0]]
            reasons.append(f"missing features: {missing}")
            return dict(passed=False, reasons=reasons, mahalanobis=None, threshold=self.d_thr)
        out = [self.names[i] for i in np.where((x < self.lo_m) | (x > self.hi_m))[0]]
        if out:
            reasons.append(f"outside training range: {out}")
        d = float((x - self.mu) @ self.icov @ (x - self.mu))
        if d > self.d_thr:
            reasons.append(f"Mahalanobis distance {d:.1f} > {self.d_thr:.1f}")
        if interval_width is not None and max_width is not None and interval_width > max_width:
            reasons.append(f"prediction interval {interval_width:.3g} wider than limit {max_width:.3g}")
        return dict(passed=not reasons, reasons=reasons, mahalanobis=d, threshold=self.d_thr)

    def to_dict(self):
        return dict(names=self.names, lo=self.lo.tolist(), hi=self.hi.tolist(), lo_m=self.lo_m.tolist(),
                    hi_m=self.hi_m.tolist(), mu=self.mu.tolist(), icov=self.icov.tolist(), d_thr=self.d_thr)

    @classmethod
    def from_dict(cls, d):
        g = cls.__new__(cls)
        g.names = d["names"]; g.lo = np.array(d["lo"]); g.hi = np.array(d["hi"])
        g.lo_m = np.array(d["lo_m"]); g.hi_m = np.array(d["hi_m"]); g.mu = np.array(d["mu"])
        g.icov = np.array(d["icov"]); g.d_thr = d["d_thr"]
        return g
