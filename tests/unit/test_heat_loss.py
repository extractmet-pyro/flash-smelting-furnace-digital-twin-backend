from app.domain.geometry import geometry_from_preset
from app.physics.energy import region_loss, furnace_losses, summarize_losses


def test_refractory_profile_monotone_and_balanced():
    g = geometry_from_preset("FSF-M")
    r = region_loss(g.regions["hearth"], 100.0, 1500.0, 303.15, 308.15)
    T = r["interface_T_K"]
    assert all(a > b for a, b in zip(T, T[1:]))
    assert 303.15 < r["shell_T_K"] < 700


def test_thicker_lining_less_loss():
    g = geometry_from_preset("FSF-M")
    reg = g.regions["matte_walls"]
    q1 = region_loss(reg, 50, 1500, 303, 308)["q_total_W"]
    reg.layers[0]["thickness_m"] *= 2
    q2 = region_loss(reg, 50, 1500, 303, 308)["q_total_W"]
    assert q2 < q1


def test_freeze_lining_superheat_dependence():
    g = geometry_from_preset("FSF-M")
    reg = g.regions["slag_line"]
    a = region_loss(reg, 30, 1520, 303, 308, t_liq_slag=1450)
    b = region_loss(reg, 30, 1560, 303, 308, t_liq_slag=1450)
    assert b["q_cooled_W"] > a["q_cooled_W"]
    assert a["accretion_m"] is not None and a["accretion_m"] >= b["accretion_m"]


def test_no_double_count_area_split():
    g = geometry_from_preset("FSF-M")
    L = furnace_losses(g, 1550, 1550, 1530, 1505, 1400, 1450)
    s = summarize_losses(L)
    assert abs(s["cooled_total_W"] + s["refractory_total_W"] - s["furnace_total_W"] - s["uptake_total_W"]) < 1e-6
