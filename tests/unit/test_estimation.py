import numpy as np

from app.estimation.observer import EKF
from app.estimation.reconciliation import reconcile, window_from_steady
from app.physics.reduced import ReducedModel, x_from_snapshot, u_from_input
from app.physics.steady_state import SteadyInput


def _ekf():
    m = ReducedModel(SteadyInput())
    x0 = np.array([650, 0.615, 300, 0.082, 0.33, 1533.0, 1.0, 1.0])
    return EKF(m, x0, dt_s=60), u_from_input(SteadyInput())


def test_delayed_assay_corrects_state():
    ekf, u = _ekf()
    for _ in range(10):
        ekf.predict(u, [0, 0])
    t_sample = ekf.hist[3].t
    x_before = ekf.x[1]
    r = ekf.update("matte_Cu_wt", 100 * x_before + 1.0, t_sample)
    assert r["applied"] and r["delayed_steps"] >= 5
    assert ekf.x[1] > x_before


def test_outlier_rejected():
    ekf, u = _ekf()
    for _ in range(3):
        ekf.predict(u, [0, 0])
    r = ekf.update("T_matte_C", 2500.0, ekf.t)
    assert not r["applied"] and "rejected" in r["reason"]


def test_bad_quality_not_applied():
    ekf, u = _ekf()
    ekf.predict(u, [0, 0])
    assert not ekf.update("matte_Cu_wt", 61.0, ekf.t, quality="bad")["applied"]


def test_observability_report():
    ekf, u = _ekf()
    ekf.predict(u, [0, 0])
    o = ekf.observability()
    assert o["rank"] >= 5 and len(o["state_sensitivity_ranking"]) == 8


def test_reconciliation_closes_balances(base_result):
    w = window_from_steady(base_result, np.random.default_rng(5))
    r = reconcile(w)
    assert r["success"]
    assert all(abs(v) < 1e-6 for v in r["imbalance_after"].values())
    raw = {(x["stream"], x["quantity"]): x["measured"] for x in r["rows"]}
    assert raw  # raw values preserved alongside reconciled
