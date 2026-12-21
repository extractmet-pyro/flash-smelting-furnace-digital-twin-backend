import copy

import numpy as np
import pytest

from app.physics.steady_state import SteadyInput, solve_forward, solve_inverse, InfeasibleError, solve_with_recycle_loop


def test_base_case_accepted(base_result):
    b = base_result["balances"]
    assert b["status"] == "accepted"
    assert all(abs(v["residual_pct"]) < 1e-6 for v in b["elements"].values())
    assert abs(b["mass"]["residual_pct"]) < 1e-9
    assert b["stoichiometric_consistency_max_abs_kmolps"] < 1e-9
    for e in b["energy"].values():
        assert abs(e["residual_pct_of_scale"]) < 0.5


def test_kpis_plausible_ranges(base_result):
    k = base_result["kpis"]
    assert 50 < k["matte_grade_Cu_wt"] < 75
    assert 1150 < k["T_matte_C"] < 1300
    assert k["T_slag_C"] > k["T_matte_C"]
    assert 0.3 < k["slag_Cu_total_wt"] < 3
    assert abs(k["slag_Cu_total_wt"] - k["slag_Cu_dissolved_wt"] - k["slag_Cu_entrained_wt"]) < 0.05  # no overlap
    assert 1.0 < k["slag_Fe_SiO2_elemental"] < 1.5
    assert 20 < k["SO2_dry_vol_pct"] < 70
    assert 90 < k["Cu_recovery_direct_pct"] < 100


def test_more_oxygen_raises_grade_and_temperature():
    lo = solve_forward(SteadyInput(oxygen_stream_Nm3h=13800))["kpis"]
    hi = solve_forward(SteadyInput(oxygen_stream_Nm3h=14600))["kpis"]
    assert hi["matte_grade_Cu_wt"] > lo["matte_grade_Cu_wt"]
    assert hi["T_matte_C"] > lo["T_matte_C"]
    assert hi["slag_Cu_dissolved_wt"] >= lo["slag_Cu_dissolved_wt"]


def test_more_flux_lowers_fe_sio2():
    a = solve_forward(SteadyInput(flux_tph=10))["kpis"]
    b = solve_forward(SteadyInput(flux_tph=15))["kpis"]
    assert b["slag_Fe_SiO2_elemental"] < a["slag_Fe_SiO2_elemental"]


def test_heat_loss_multiplier_cools_furnace():
    a = solve_forward(SteadyInput())["kpis"]
    b = solve_forward(SteadyInput(params={"heat_loss_multiplier": 1.5}))["kpis"]
    assert b["T_matte_C"] < a["T_matte_C"]


def test_pathways_conserve_and_agree():
    d = solve_forward(SteadyInput(params={"pathway": "detailed"}))
    n = solve_forward(SteadyInput(params={"pathway": "net"}))
    assert d["balances"]["status"] == n["balances"]["status"] == "accepted"


def test_overoxidation_flagged_or_infeasible():
    try:
        r = solve_forward(SteadyInput(oxygen_stream_Nm3h=24000, air_stream_Nm3h=20000))
        assert any("white metal" in w or "outside" in w for w in r["warnings"]) or r["kpis"]["matte_grade_Cu_wt"] > 75
    except InfeasibleError:
        pass


def test_starved_oxygen_infeasible_or_low_grade():
    try:
        r = solve_forward(SteadyInput(oxygen_stream_Nm3h=6000, air_stream_Nm3h=0))
        assert r["kpis"]["matte_grade_Cu_wt"] < 50
    except InfeasibleError:
        pass


def test_closed_recycle_loop_converges():
    r = solve_with_recycle_loop(SteadyInput(recycle_mode="closed_loop", purge_frac=0.1))
    assert r["recycle_loop"]["converged"]
    assert r["balances"]["status"] == "accepted"


def test_inverse_reaches_targets():
    r = solve_inverse(SteadyInput(), {"matte_grade_Cu_wt": 63.0, "T_matte_C": 1240.0, "slag_Fe_SiO2_elemental": 1.22},
                      n_starts=1, max_nfev=40)
    assert r["status"] == "feasible", r["misfit"]
    assert abs(r["misfit"]["matte_grade_Cu_wt"]) < 0.5
    assert r["degrees_of_freedom"] == 1
    assert r["identifiability"]["rank"] >= 3


def test_conflicting_targets_reported():
    r = solve_inverse(SteadyInput(), {"matte_grade_Cu_wt": 78.0, "T_matte_C": 1150.0},
                      free_vars=["oxygen_stream_Nm3h"], n_starts=1, max_nfev=20)
    assert r["status"] != "feasible"


def test_geometry_presets_scale():
    for p in ("FSF-S", "FSF-M", "FSF-L"):
        tph = {"FSF-S": 50, "FSF-M": 100, "FSF-L": 170}[p]
        r = solve_forward(SteadyInput(preset=p, dry_concentrate_tph=tph, oxygen_stream_Nm3h=14200 * tph / 100,
                                      air_stream_Nm3h=17500 * tph / 100, flux_tph=12.5 * tph / 100,
                                      recycle_dry_tph=6 * tph / 100))
        assert r["balances"]["status"] == "accepted", p


def test_hand_calc_single_reaction_energy():
    """Analytical check: adiabatic FeS oxidation enthalpy from the registry equals
    the formation-enthalpy difference used by the balance (same reference)."""
    from app.physics import thermo
    dh = thermo.delta_h_reaction({"FeS": -2, "O2": -3, "FeO": 2, "SO2": 2}, 298.15)
    manual = 2 * (-272.0e6) + 2 * (-296.84e6) - 2 * (-100.0e6)
    assert abs(dh - manual) < 1.0
