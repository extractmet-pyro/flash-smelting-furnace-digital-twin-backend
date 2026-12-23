"""Extended Kalman filter on the reduced physics model, with delayed and
out-of-sequence measurements, innovation-based sensor checks and observability
diagnostics.

Why EKF (baseline): the reduced model is smooth, low-dimensional (8 states)
and its Jacobians are cheap by finite differences, so an EKF meets the
supervisory time budget; MHE is a documented extension.

Delayed measurements (laboratory assays released long after sampling, analyser
dead time): the filter keeps a bounded history of (x_k, P_k, A_k, C_k, h_k).
A measurement with sample time t_s is processed against the stored prediction
at t_s and its correction is propagated to the present with the stored
transition matrices (Phi = A_{n-1}...A_k):
    S = H P_k H' + R,   dx_now = Phi P_k H' S^-1 nu,
    P_now <- P_now - (Phi P_k H') S^-1 (Phi P_k H')'.
Assays are never treated as continuous measurements; each is applied once.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from app.physics.reduced import ReducedModel, X_NAMES, Y_NAMES

Y_INDEX = {n: i for i, n in enumerate(Y_NAMES)}

DEFAULT_R = {  # measurement noise std (engineering units) - DEMO
    "matte_Cu_wt": 0.35, "slag_Fe3O4_wt": 0.6, "slag_SiO2_wt": 0.5, "T_matte_C": 8.0, "bath_level_m": 0.03,
    "SO2_dry_vol_pct": 0.8, "O2_dry_vol_pct": 0.3, "T_uptake_exit_C": 15.0, "T_slag_C": 10.0, "slag_Cu_wt": 0.12,
}
DEFAULT_Q = np.array([0.5, 2e-4, 0.5, 5e-4, 5e-4, 1.5, 1.5e-3, 1.0e-3]) ** 2
NIS_REJECT = 12.0  # ~3.5 sigma for a scalar innovation


def _psd(P: np.ndarray, floor: float = 1e-12) -> np.ndarray:
    """Symmetrise and project onto the positive semi-definite cone. Needed with
    long assay delays (1-2 h): the delayed-measurement correction uses the
    covariance stored at the sample time and can otherwise drive P indefinite."""
    P = 0.5 * (P + P.T)
    w, V = np.linalg.eigh(P)
    if w.min() >= floor:
        return P
    return (V * np.maximum(w, floor)) @ V.T


@dataclass
class HistEntry:
    t: float
    x: np.ndarray
    P: np.ndarray
    A: np.ndarray
    C: np.ndarray
    h: np.ndarray
    u: np.ndarray
    d: np.ndarray


class EKF:
    def __init__(self, model: ReducedModel, x0, P0=None, dt_s=60.0, window_steps=240, jac_every=5,
                 R: Optional[Dict[str, float]] = None, Q=None):
        self.m = model
        self.x = np.asarray(x0, float)
        self.P = np.diag(P0) if P0 is not None else np.diag([25.0, 2e-4, 25.0, 1e-4, 1e-4, 100.0, 0.01, 0.004])
        self.dt = dt_s
        self.t = 0.0
        self.R = dict(DEFAULT_R, **(R or {}))
        self.Q = np.diag(Q if Q is not None else DEFAULT_Q)
        self.hist: deque = deque(maxlen=window_steps)
        self.jac_every = jac_every
        self._k = 0
        self._J = None
        self.cusum = {k: 0.0 for k in self.R}
        self.innov_log: deque = deque(maxlen=500)
        self.flags: Dict[str, str] = {}
        self.lb = np.array([10, 0.30, 10, 0.0, 0.10, 1300, 0.5, 0.7])
        self.ub = np.array([5000, 0.80, 5000, 0.40, 0.50, 1800, 2.0, 1.3])

    # ------------------------------------------------------------ predict
    def predict(self, u, d):
        u = np.asarray(u, float); d = np.asarray(d, float)
        if self._J is None or self._k % self.jac_every == 0:
            self._J = self.m.jacobians(self.x, u, d, self.dt)
        A, C = self._J["A"], self._J["C"]
        self.x = np.clip(self.m.f(self.x, u, d, self.dt), self.lb, self.ub)
        self.P = A @ self.P @ A.T + self.Q
        self.P = 0.5 * (self.P + self.P.T)
        self.t += self.dt
        self._k += 1
        h = self.m.h(self.x, u)
        self.hist.append(HistEntry(self.t, self.x.copy(), self.P.copy(), A.copy(), C.copy(), h, u.copy(), d.copy()))
        return self.x

    # ------------------------------------------------------------- update
    def update(self, tag: str, value: float, sample_time: float, quality: str = "good") -> dict:
        if tag not in Y_INDEX or tag not in self.R:
            return dict(tag=tag, applied=False, reason="no measurement model for tag")
        if quality != "good" or value is None or not np.isfinite(value):
            return dict(tag=tag, applied=False, reason=f"quality={quality}")
        if not self.hist:
            return dict(tag=tag, applied=False, reason="no history")
        # locate stored prediction at sample time (bounded history)
        k = None
        for i in range(len(self.hist) - 1, -1, -1):
            if self.hist[i].t <= sample_time + 1e-6:
                k = i
                break
        if k is None:
            return dict(tag=tag, applied=False, reason="sample older than estimator history window")
        e = self.hist[k]
        yi = Y_INDEX[tag]
        H = e.C[yi:yi + 1, :]
        r = self.R[tag] ** 2
        nu = float(value - e.h[yi])
        S = max(float((H @ e.P @ H.T).item()), 0.0) + r   # stored P is PSD-projected; guard anyway
        nis = nu * nu / S
        # CUSUM drift detector on normalised innovation
        z = nu / math.sqrt(S)
        self.cusum[tag] = max(0.0, self.cusum[tag] + abs(z) - 1.0)
        drift = self.cusum[tag] > 8.0
        rec = dict(tag=tag, t=self.t, sample_time=sample_time, value=value, predicted=float(e.h[yi]), innovation=nu,
                   S=S, nis=nis, delayed_steps=len(self.hist) - 1 - k, drift_suspected=drift)
        if nis > NIS_REJECT:
            rec.update(applied=False, reason=f"rejected: NIS {nis:.1f} > {NIS_REJECT}")
            self.flags[tag] = "rejected (innovation outlier)"
            self.innov_log.append(rec)
            return rec
        if drift:
            self.flags[tag] = "drift suspected (CUSUM) - down-weighted"
            r *= 4.0
            S = max(float((H @ e.P @ H.T).item()), 0.0) + r
        # propagate correction from k to now
        Phi = np.eye(len(self.x))
        for j in range(k + 1, len(self.hist)):
            Phi = self.hist[j].A @ Phi
        PHt = Phi @ e.P @ H.T  # cov(x_now, y_k)
        K = PHt / S
        self.x = np.clip(self.x + (K * nu).ravel(), self.lb, self.ub)
        self.P = self.P - (PHt @ PHt.T) / S
        self.P = _psd(self.P)
        if self.hist:
            self.hist[-1].x = self.x.copy()
            self.hist[-1].P = self.P.copy()
        rec.update(applied=True, reason="ok", gain_norm=float(np.linalg.norm(K)))
        if not drift:
            self.flags.pop(tag, None)
        self.innov_log.append(rec)
        return rec

    # ---------------------------------------------------------- diagnostics
    def observability(self, tags: Optional[List[str]] = None, horizon: int = 8) -> dict:
        if self._J is None:
            return {}
        A, C = self._J["A"], self._J["C"]
        tags = tags or list(self.R.keys())
        rows = [Y_INDEX[t] for t in tags if t in Y_INDEX]
        Cs = C[rows, :] / np.array([self.R[t] for t in tags if t in Y_INDEX])[:, None]
        blocks = []
        Ak = np.eye(A.shape[0])
        for _ in range(horizon):
            blocks.append(Cs @ Ak)
            Ak = A @ Ak
        O = np.vstack(blocks)
        sv = np.linalg.svd(O, compute_uv=False)
        rank = int(np.sum(sv > 1e-8 * sv[0]))
        col = np.linalg.norm(O, axis=0)
        ranking = sorted(zip(X_NAMES, col.tolist()), key=lambda t: -t[1])
        return dict(rank=rank, n_states=A.shape[0], singular_values=sv.tolist(),
                    state_sensitivity_ranking=[dict(state=s, score=v) for s, v in ranking], tags=tags)

    def summary(self) -> dict:
        sd = np.sqrt(np.clip(np.diag(self.P), 0, None))
        return dict(t=self.t, states={n: float(v) for n, v in zip(X_NAMES, self.x)},
                    std={n: float(v) for n, v in zip(X_NAMES, sd)}, flags=dict(self.flags),
                    recent_innovations=list(self.innov_log)[-25:], history_len=len(self.hist),
                    method="EKF (reduced physics model, delayed-measurement propagation)")
