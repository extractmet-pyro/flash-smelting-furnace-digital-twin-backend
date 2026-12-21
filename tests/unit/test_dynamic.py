import numpy as np
import pytest

from app.physics.dynamic import DynamicFurnace
from app.physics.steady_state import SteadyInput


@pytest.fixture(scope="module")
def plant():
    p = DynamicFurnace(SteadyInput(), dt_s=60, seed=1)
    recs = [p.step() for _ in range(60)]
    return p, recs


def test_conservation_every_interval(plant):
    _, recs = plant
    assert max(r["balance"]["max_element_residual_pct"] for r in recs) < 1e-6
    assert max(abs(r["balance"]["energy_residual_pct"]) for r in recs) < 1e-4


def test_starts_near_steady_state(plant):
    p, recs = plant
    k = p.ss0["kpis"]
    assert abs(recs[0]["T_matte_C"] - k["T_matte_C"]) < 3.0
    assert abs(recs[0]["matte_Cu_wt"] - k["matte_grade_Cu_wt"]) < 0.3


def test_levels_rise_without_tapping(plant):
    _, recs = plant
    if not any(r["matte_tap_open"] for r in recs):
        assert recs[-1]["h_matte_m"] > recs[0]["h_matte_m"]


def test_tapping_lowers_level_and_respects_taphole():
    p = DynamicFurnace(SteadyInput(), dt_s=120, seed=2)
    p.tap_policy["matte_high_m"] = p.geom.matte_depth_m - 0.01
    recs = [p.step() for _ in range(40)]
    assert any(r["matte_tap_open"] for r in recs)
    assert min(r["h_matte_m"] for r in recs) > p.geom.matte_taphole_m


def test_oxygen_step_responds_fast_temperature_slow():
    p = DynamicFurnace(SteadyInput(), dt_s=120, seed=3)
    r0 = p.step()
    p.inp.oxygen_stream_Nm3h *= 1.05
    rs = [p.step() for _ in range(20)]
    so2 = [r["SO2_dry_vol_pct"] for r in rs]
    T = [r["T_slag_C"] for r in rs]
    assert abs(so2[0] - so2[-1]) < 0.5 * abs(so2[0] - r0["SO2_dry_vol_pct"]) + 0.2  # gas responds within a step
    assert T[-1] - r0["T_slag_C"] > 2 * (T[0] - r0["T_slag_C"])  # thermal response is gradual


def test_checkpoint_roundtrip(plant):
    p, _ = plant
    ck = p.checkpoint()
    q = DynamicFurnace.restore(ck)
    a, b = p.step(), q.step()
    assert abs(a["T_slag_C"] - b["T_slag_C"]) < 1e-6
    assert abs(a["matte_Cu_wt"] - b["matte_Cu_wt"]) < 1e-9


def test_closed_dust_loop_bounded():
    p = DynamicFurnace(SteadyInput(recycle_mode="closed_loop", recycle_dry_tph=5.0, purge_frac=0.1), dt_s=300, seed=4)
    recs = [p.step() for _ in range(24)]
    assert all(r["dust_bin_t"] >= 0 for r in recs)
    assert recs[-1]["dust_in_transit_t"] > 0
