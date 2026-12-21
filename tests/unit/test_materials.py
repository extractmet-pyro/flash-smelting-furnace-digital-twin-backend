from app.domain.materials import demo_library, expand_lot, validate_lot, allocate_minerals, MaterialLot


def test_demo_lots_expand_and_close():
    for k, lot in demo_library().items():
        rep = expand_lot(lot)
        assert abs(rep["closure_sum_wt_pct"] + rep["species_kg_per_kg_dry"].get("OTHER", 0) * 100 - 100) < 0.6 or \
            rep["closure_sum_wt_pct"] <= 100.5
        if lot.kind == "concentrate":
            assert rep["mineral_allocation"]["feasible"], k


def test_allocation_conserves_elements():
    a = allocate_minerals(0.30, 0.28, 0.31, {"CuFeS2": 0.9, "Cu2S": 0.1})
    assert all(v < 1e-4 for v in a["element_residual_rel"].values())


def test_infeasible_preference_reported():
    lot = MaterialLot(id="X", kind="concentrate", assay_wt_pct={"Cu": 30, "Fe": 28, "S": 31, "SiO2": 7, "Al2O3": 2,
                                                                 "CaO": 1, "MgO": 1}, cu_mineral_pref={"CuFeS2": 1.0})
    rep = expand_lot(lot)
    assert rep["adjustments"], "deviation from preference or Fe3O4 adjustment must be reported"


def test_validation_messages():
    lot = MaterialLot(id="BAD", kind="concentrate", assay_wt_pct={"Cu": -1, "Fe": 120}, moisture_wt_pct=45,
                      psd_um={"D10": 50, "D50": 20, "D90": 10})
    msgs = validate_lot(lot)
    fields = {m["field"] for m in msgs if m["level"] == "error"}
    assert {"Cu", "Fe", "moisture_wt_pct", "psd_um"} <= fields


def test_no_silent_normalisation():
    lot = MaterialLot(id="OVER", kind="flux", assay_wt_pct={"SiO2": 95, "Al2O3": 8})
    rep = expand_lot(lot)
    assert any("over-closes" in w for w in rep["warnings"])
    assert abs(rep["species_kg_per_kg_dry"]["SiO2"] - 0.95) < 1e-12
