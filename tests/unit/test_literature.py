"""Release 1.1 literature calibration: base case inside published plant bands,
fitted kinetics, plant-cycle settings and the unmeasured feeder-bias scenario."""
import numpy as np
import pytest

from app.physics.literature import register, SOURCES
from app.physics.shaft import ShaftParams, ignition_temperature
from app.physics.steady_state import solve_forward, SteadyInput
from app.services.tags import LAB_RELEASE_DELAY_S, LAB_SAMPLE_PERIOD_S


@pytest.fixture(scope="module")
def base():
    return solve_forward(SteadyInput())


def test_base_case_inside_published_plant_bands(base):
    k = base["kpis"]
    assert 5.0 <= k["dust_pct_of_feed"] <= 6.5          # 5-6 % flash smelting
    assert 27.0 <= k["slag_SiO2_wt"] <= 32.0            # Chagres / Huelva
    assert 1.0 <= k["slag_Fe_SiO2_elemental"] <= 1.45   # Chagres
    assert 0.8 <= k["slag_Cu_total_wt"] <= 1.2          # Chagres
    assert k["slag_Cu_dissolved_wt"] > k["slag_Cu_entrained_wt"]   # dissolved-dominant
    assert 0.2 <= k["slag_Cu_entrained_wt"] <= 0.5
    assert 1230.0 <= k["T_matte_C"] <= 1280.0
    assert 20.0 <= k["T_slag_C"] - k["T_matte_C"] <= 50.0
    assert 30.0 <= k["SO2_dry_vol_pct"] <= 40.0
    assert 50.0 <= k["enrichment_O2_mol_pct"] <= 54.0
    assert k["oxygen_utilization_furnace_pct"] > 98.0


def test_ignition_fitted_near_960K():
    p = ShaftParams()
    t = ignition_temperature(p, 32e-6, 0.21)
    assert 940.0 <= t <= 980.0
    # coarser particles lose less heat and ignite earlier (Sohn & Chaubal trend)
    assert ignition_temperature(p, 100e-6, 0.21) < t


def test_labile_sulfur_fully_released_in_shaft(base):
    assert base["shaft"]["labile_S_released_frac"] > 0.95


def test_large_furnace_specific_loss_matches_plant_anchor():
    r = solve_forward(SteadyInput(preset="FSF-L", dry_concentrate_tph=170, oxygen_stream_Nm3h=14100 * 1.7,
                                  air_stream_Nm3h=18000 * 1.7, flux_tph=10.5 * 1.7, recycle_dry_tph=6 * 1.7,
                                  distribution_air_Nm3h=1500 * 1.7, leakage_air_Nm3h=4500 * 1.7,
                                  settler_burner_fuel_kgph=60 * 1.7))
    mj_t = r["kpis"]["heat_loss_furnace_MW"] * 3600 / 170
    assert 195.0 <= mj_t <= 235.0   # Huelva 205-219 MJ/t at 155-165 t/h


def test_register_complete_and_sourced():
    r = register()
    assert r["counts"]["site"] >= 3
    keys = {x["key"] for x in r["rows"]}
    assert {"dust_pct", "slag_Cu_diss", "k_mag", "h_ms", "heat_loss_specific"} <= keys
    for x in r["rows"]:
        assert x["status"] in ("literature", "in range", "site")
        if x["status"] != "site":
            assert x["sources"], x["key"]
        assert all(s["id"] in SOURCES for s in x["sources"])


def test_plant_cycle_settings():
    assert 3600 <= LAB_RELEASE_DELAY_S["LAB.MATTE"] <= 7200   # 1-2 h (Chagres)
    assert LAB_SAMPLE_PERIOD_S == 3600


def test_unmeasured_feeder_bias_scenario():
    from app.services.sessions import STORE
    from app.physics.reduced import U_NAMES
    s = STORE.create({"scenario": "dust_dosing_bias", "mpc_enabled": False}, "test")
    s.step(65)
    i = U_NAMES.index("recycle_dry_tph")
    assert s.plant.inp.recycle_dry_tph == pytest.approx(9.0)   # plant gets +50 %
    assert s.u_now()[i] == pytest.approx(6.0)                  # twin / operator see the setpoint
    meas = [m["value"] for m in s.measurements if m["tag"] == "FSF.RECYCLE.TPH"][-3:]
    assert abs(np.mean(meas) - 6.0) < 1.0                       # feeder signal still shows ~setpoint
