"""Prediction intervals: quantile gradient boosting (q10/q90) widened by split
conformal calibration on the validation block. Time-series limitation: the
exchangeability assumption behind conformal coverage is violated under drift;
coverage is therefore reported empirically on the time-ordered test block and
by campaign, not guaranteed."""
from __future__ import annotations

import numpy as np


def conformal_margin(lo_val, hi_val, y_val, alpha=0.2) -> float:
    """CQR margin so that [lo - q, hi + q] covers 1-alpha on validation."""
    s = np.maximum(lo_val - y_val, y_val - hi_val)
    n = len(s)
    if n == 0:
        return 0.0
    k = min(int(np.ceil((n + 1) * (1 - alpha))) - 1, n - 1)
    return float(np.sort(s)[k])


def coverage(lo, hi, y) -> float:
    return float(np.mean((y >= lo) & (y <= hi))) if len(y) else float("nan")
