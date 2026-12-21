"""Fallback logic and reason codes. On any blocking condition the MPC issues
NO new recommendation; stale recommendations expire and are never replayed.
Plant fallback is site-defined and remains under DCS authority."""
from __future__ import annotations

REASONS = {
    "OK": "recommendation issued",
    "STALE_DATA": "input data older than configured limit",
    "BAD_QUALITY": "required tag quality not good",
    "ESTIMATOR_UNHEALTHY": "state estimator unhealthy (innovation rejects / covariance)",
    "INFEASIBLE": "QP infeasible with hard constraints",
    "SOLVER_FAILURE": "solver error / not converged",
    "TIMEOUT": "solve exceeded time budget",
    "EXTRAPOLATION": "state or input outside model validity envelope",
    "VALIDATION_FAILED": "candidate trajectory violates limits on the nonlinear model",
    "COMMS_FAULT": "communications fault",
    "MODE_BLOCKED": "advisory disabled in current mode",
}


def hold_last_valid(u_prev, u_last_valid, rate):
    """Simulation-only comparison strategy: move toward last valid recommendation
    within rate limits (bounded move)."""
    import numpy as np
    if u_last_valid is None:
        return np.asarray(u_prev, float)
    du = np.clip(np.asarray(u_last_valid) - np.asarray(u_prev), -np.asarray(rate), np.asarray(rate))
    return np.asarray(u_prev) + du
