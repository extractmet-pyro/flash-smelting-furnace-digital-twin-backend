"""Regression: the full stream balance of the base case must stay within
tolerance of the stored reference (update the reference deliberately with
scripts/update_regression_reference.py when the model changes)."""
import json
import pathlib

REF = pathlib.Path(__file__).with_name("reference_base_case.json")
KEYS = ["matte_grade_Cu_wt", "T_matte_C", "T_slag_C", "slag_Cu_total_wt", "slag_Fe3O4_wt", "slag_Fe_SiO2_elemental",
        "SO2_dry_vol_pct", "matte_tph", "slag_tph", "dust_tph", "offgas_wet_Nm3h", "heat_loss_furnace_MW"]
TOL = {"T_matte_C": 0.5, "T_slag_C": 0.5}


def test_base_case_matches_reference(base_result):
    ref = json.loads(REF.read_text())
    for k in KEYS:
        tol = TOL.get(k, 1e-3 * max(abs(ref[k]), 1.0))
        assert abs(base_result["kpis"][k] - ref[k]) <= tol, (k, base_result["kpis"][k], ref[k])
