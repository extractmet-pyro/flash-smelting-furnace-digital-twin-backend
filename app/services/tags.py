"""Canonical tag dictionary (demo naming). Plant tags are mapped to these
names by the import wizard / adapter configuration."""
from __future__ import annotations

TAGS = [
    # tag, description, unit, kind, estimator_name, noise_sd, dead_time_s, period_s, lo, hi
    ("FSF.FEED.CONC_DRY_TPH", "dry concentrate feed rate (weigher)", "t/h", "continuous", None, 0.8, 0, 60, 0, 200),
    ("FSF.O2.FLOW_NM3H", "oxygen stream flow", "Nm3/h", "continuous", None, 80, 0, 60, 0, 40000),
    ("FSF.O2.PURITY_PCT", "oxygen purity", "mol%", "continuous", None, 0.2, 0, 60, 80, 100),
    ("FSF.AIR.FLOW_NM3H", "process air flow", "Nm3/h", "continuous", None, 150, 0, 60, 0, 50000),
    ("FSF.FLUX.TPH", "silica flux feed rate", "t/h", "continuous", None, 0.2, 0, 60, 0, 40),
    ("FSF.FUEL.SETTLER_KGPH", "settler burner fuel", "kg/h", "continuous", None, 5, 0, 60, 0, 3000),
    ("FSF.RECYCLE.TPH", "recycled dust feed rate", "t/h", "continuous", None, 0.2, 0, 60, 0, 30),
    ("FSF.OFFGAS.SO2_DRY_PCT", "uptake off-gas SO2 (dry, analyser)", "vol%", "continuous", "SO2_dry_vol_pct", 0.6, 120, 60, 0, 80),
    ("FSF.OFFGAS.O2_DRY_PCT", "uptake off-gas O2 (dry, analyser)", "vol%", "continuous", "O2_dry_vol_pct", 0.2, 120, 60, 0, 21),
    ("FSF.OFFGAS.FLOW_NM3H", "off-gas flow to WHB (wet)", "Nm3/h", "continuous", None, 900, 0, 60, 0, 90000),
    ("FSF.UPTAKE.T_EXIT_C", "uptake exit gas temperature", "degC", "continuous", "T_uptake_exit_C", 12, 30, 60, 0, 1700),
    ("FSF.SETTLER.GAS_T_C", "settler gas temperature (pyrometer)", "degC", "continuous", None, 15, 0, 60, 0, 1800),
    ("FSF.SHAFT.T_EXIT_C", "reaction shaft exit temperature (estimate/pyrometer)", "degC", "continuous", None, 25, 0, 60, 0, 2000),
    ("FSF.BATH.LEVEL_M", "bath level (sounding)", "m", "sporadic", "bath_level_m", 0.025, 0, 900, 0, 4),
    ("FSF.MATTE.T_DIP_C", "matte temperature (dip thermocouple at tap)", "degC", "sporadic", "T_matte_C", 7, 0, 1800, 900, 1500),
    ("FSF.SLAG.T_DIP_C", "slag temperature (dip thermocouple at tap)", "degC", "sporadic", "T_slag_C", 9, 0, 1800, 900, 1600),
    ("FSF.COOL.TOTAL_DT_K", "cooling-water temperature rise (all circuits)", "K", "continuous", None, 0.1, 0, 60, 0, 30),
    ("FSF.DRAFT_KPAG", "furnace draft", "kPa(g)", "continuous", None, 0.01, 0, 60, -1, 1),
    ("LAB.MATTE.CU_PCT", "matte Cu assay", "wt%", "lab", "matte_Cu_wt", 0.35, 0, 3600, 20, 80),
    ("LAB.MATTE.FE_PCT", "matte Fe assay", "wt%", "lab", None, 0.3, 0, 3600, 0, 50),
    ("LAB.SLAG.CU_PCT", "slag Cu assay", "wt%", "lab", "slag_Cu_wt", 0.08, 0, 3600, 0, 10),
    ("LAB.SLAG.FE3O4_PCT", "slag Fe3O4 assay (Satmagan-type)", "wt%", "lab", "slag_Fe3O4_wt", 0.6, 0, 3600, 0, 40),
    ("LAB.SLAG.SIO2_PCT", "slag SiO2 assay", "wt%", "lab", "slag_SiO2_wt", 0.5, 0, 3600, 10, 50),
]
# Release delay of laboratory assays after sampling: 1-2 h at Chagres (Bergh et al., IFAC MMM 2012)
LAB_RELEASE_DELAY_S = {"LAB.MATTE": 5400, "LAB.SLAG": 5400}
LAB_SAMPLE_PERIOD_S = 3600  # at least hourly matte and slag sampling (Chagres)


def tag_dictionary():
    return [dict(tag=t[0], description=t[1], unit=t[2], kind=t[3], estimator_name=t[4], noise_sd=t[5],
                 dead_time_s=t[6], period_s=t[7], valid_lo=t[8], valid_hi=t[9]) for t in TAGS]


def tag_csv() -> str:
    rows = ["tag,description,unit,kind,estimator_name,noise_sd,dead_time_s,period_s,valid_lo,valid_hi"]
    for d in tag_dictionary():
        rows.append(",".join(str(d[k]) if d[k] is not None else "" for k in
                             ["tag", "description", "unit", "kind", "estimator_name", "noise_sd", "dead_time_s",
                              "period_s", "valid_lo", "valid_hi"]))
    return "\n".join(rows) + "\n"
