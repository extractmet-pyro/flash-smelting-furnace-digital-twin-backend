import numpy as np

from app.physics.shaft import run_shaft, rosin_rammler
from app.physics.settler import entrainment, SettlerParams, tap_flow_kgps


def _run(**kw):
    a = dict(solids_kgps=30.0, omega1=7.0e-3, omega2=1.2e-3, s_labile_kmolS2_per_kg=1.0e-3,
             gas_in_kmolps={"O2": 0.20, "N2": 0.10}, t_gas_in=300, t_feed=330, t_wall=1500, t_hot_estimate=1550,
             shaft_d=6.4, shaft_h=7.0, uptake_d=4.6, psd_um={"D10": 6, "D50": 32, "D90": 105}, q_wall_W=3e6)
    a.update(kw)
    return run_shaft(**a)


def test_rosin_rammler_mass_fractions():
    d, w, rr = rosin_rammler(6, 32, 105, 10)
    assert abs(w.sum() - 1) < 1e-12 and np.all(np.diff(d) > 0)


def test_fines_burn_out_faster_than_coarse():
    r = _run()
    x = r["X_stage1_exit"]
    assert x[0] >= x[-1]
    assert 0 < r["eta_O2_shaft"] <= 1.0 + 1e-9


def test_finer_feed_more_dust():
    a = _run(psd_um={"D10": 4, "D50": 20, "D90": 70})
    b = _run(psd_um={"D10": 10, "D50": 50, "D90": 160})
    assert a["dust_frac"] > b["dust_frac"]


def test_entrainment_trends():
    p = SettlerParams()
    a = entrainment(0.5, 6 * 3600, 5000, 3400, 0.15, p)
    b = entrainment(0.5, 6 * 3600, 5000, 3400, 0.45, p)  # more viscous slag
    c = entrainment(0.5, 2 * 3600, 5000, 3400, 0.15, p)  # shorter residence
    assert b["frac_unsettled"] > a["frac_unsettled"]
    assert c["frac_unsettled"] > a["frac_unsettled"]


def test_tap_flow_zero_below_taphole():
    assert tap_flow_kgps(5000, -0.1, 0.07) == 0.0
    assert tap_flow_kgps(5000, 0.5, 0.07) > tap_flow_kgps(5000, 0.1, 0.07) > 0
