import copy

import numpy as np
import pytest

from app.control.constraints import MPCConfig, validate_config
from app.control.mpc import AdvisoryMPC
from app.physics.reduced import ReducedModel, u_from_input, U_NAMES
from app.physics.steady_state import SteadyInput

X0 = np.array([650, 0.6156, 300, 0.0816, 0.33, 1533.0, 1.0, 1.0])


@pytest.fixture(scope="module")
def setup():
    m = ReducedModel(SteadyInput())
    return m, u_from_input(SteadyInput())


def test_recommendation_respects_bounds_and_rates(setup):
    m, u = setup
    mpc = AdvisoryMPC(m)
    r = mpc.advise(X0, u, [0, 0])
    assert r["status"] == "recommendation"
    cfg = mpc.cfg
    for mv in cfg.mvs:
        i = U_NAMES.index(mv["name"])
        traj = np.array(r["mv_trajectory"][mv["name"]])
        assert traj.min() >= mv["lo"] - 1e-6 and traj.max() <= mv["hi"] + 1e-6
        assert abs(r["first_move"][mv["name"]]) <= mv["rate"] + 1e-6
        if not mv["enabled"]:
            assert abs(r["first_move"][mv["name"]]) < 1e-6
    assert r["advisory_only"] is True


def test_hard_limit_never_softened(setup):
    m, u = setup
    cfg = MPCConfig()
    for c in cfg.cvs:
        if c["name"] == "offgas_wet_Nm3h":
            c["hi"] = 20000.0  # far below current flow -> infeasible
    r = AdvisoryMPC(m, cfg).advise(X0, u, [0, 0])
    assert r["status"] == "no_recommendation"
    assert set(r["reason_codes"]) & {"INFEASIBLE", "SOLVER_FAILURE", "VALIDATION_FAILED"}


def test_stale_data_fallback(setup):
    m, u = setup
    r = AdvisoryMPC(m).advise(X0, u, [0, 0], data_age_s=1e5)
    assert r["status"] == "no_recommendation" and r["reason_codes"] == ["STALE_DATA"]


def test_estimator_unhealthy_fallback(setup):
    m, u = setup
    r = AdvisoryMPC(m).advise(X0, u, [0, 0], estimator_ok=False)
    assert r["reason_codes"] == ["ESTIMATOR_UNHEALTHY"]


def test_extrapolation_blocked(setup):
    m, u = setup
    x = X0.copy(); x[5] = 2000.0
    assert AdvisoryMPC(m).advise(x, u, [0, 0])["reason_codes"] == ["EXTRAPOLATION"]


def test_timeout_reason(setup):
    m, u = setup
    cfg = MPCConfig(time_budget_s=1e-4)
    r = AdvisoryMPC(m, cfg).advise(X0, u, [0, 0])
    assert r["status"] == "no_recommendation" and "TIMEOUT" in r["reason_codes"]


def test_config_validation():
    cfg = MPCConfig()
    cfg.mvs[1]["lo"] = 99999
    assert any(x["level"] == "error" for x in validate_config(cfg))


def test_moves_toward_grade_target(setup):
    m, u = setup
    cfg = MPCConfig()
    for c in cfg.cvs:
        if c["name"] == "production_grade_wt":
            c["target"] = 64.0
    r = AdvisoryMPC(m, cfg).advise(X0, u, [0, 0])
    assert r["first_move"]["oxygen_stream_Nm3h"] > 0
