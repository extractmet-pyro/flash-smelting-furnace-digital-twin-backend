"""Hybrid inference: y_hybrid = y_physics + dy_ML in MEASUREMENT SPACE only.
The ML correction is never written back into conserved inventories; the
conserved balances remain those of the physics model. Gate failures fall back
to physics-only and are logged with reasons. ML never overrides hard
constraints or protection systems."""
from __future__ import annotations

import time
from typing import Dict

import numpy as np


def predict(bundle: dict, features: Dict[str, float], phys_pred: float, max_interval_width: float | None = None) -> dict:
    t0 = time.perf_counter()
    names = bundle["features"]
    x = np.array([features.get(n, np.nan) if n != "phys_pred" else phys_pred for n in names], dtype=float)
    m = bundle["models"]
    q = bundle["conformal_margin"]
    gate = bundle["gate"]
    xin = x.reshape(1, -1)
    lo = hi = None
    anchor = features.get("resid_roll6", 0.0)
    anchor = 0.0 if anchor is None or not np.isfinite(anchor) else float(anchor)
    try:
        dy = anchor + float(m["hgb"].predict(xin)[0])
        lo = phys_pred + anchor + float(m["qlo"].predict(xin)[0]) - q
        hi = phys_pred + anchor + float(m["qhi"].predict(xin)[0]) + q
    except Exception as e:  # pragma: no cover
        return dict(value=phys_pred, source="physics-only", gate=dict(passed=False, reasons=[f"model error: {e}"]))
    g = gate.check(x, interval_width=(hi - lo), max_width=max_interval_width)
    if g["passed"]:
        val, src = phys_pred + dy, "hybrid (physics + ML residual)"
    else:
        val, src = phys_pred, "physics-only (gate fallback)"
    return dict(value=val, physics=phys_pred, ml_residual=dy, interval_80=[lo, hi], source=src, gate=g,
                model_id=bundle["meta"]["model_id"], latency_ms=1000 * (time.perf_counter() - t0),
                note="measurement-space correction; not used as a conserved inventory")
