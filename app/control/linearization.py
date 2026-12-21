"""Local finite-difference linearisation of the reduced model (LTV-MPC)."""
from __future__ import annotations

import numpy as np

from app.physics.reduced import ReducedModel


def linearize(model: ReducedModel, x, u, d, dt_s) -> dict:
    J = model.jacobians(np.asarray(x, float), np.asarray(u, float), np.asarray(d, float), dt_s)
    J["c"] = J["f0"] - J["A"] @ np.asarray(x, float) - J["B"] @ np.asarray(u, float)
    J["e"] = J["h0"] - J["C"] @ np.asarray(x, float) - J["D"] @ np.asarray(u, float)
    J["x0"] = np.asarray(x, float).copy()
    J["u0"] = np.asarray(u, float).copy()
    return J
