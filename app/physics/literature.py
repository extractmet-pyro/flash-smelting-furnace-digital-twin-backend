"""Literature calibration register (release 1.1, December 2026).

Each entry ties a model parameter or base-case output to published plant,
laboratory or model data: the published range, its provenance, the value used
in release 1.0, the value now used (read live from the model) and a status:

* "literature"  - value set or fitted to a published anchor;
* "in range"    - model output inside the published plant range;
* "site"        - no public data: must be fitted to the customer's plant data.

Provenance: P = industrial plant, L = laboratory, M = model / thermodynamic
calculation. Values are reference anchors, not a validation of any plant.
"""
from __future__ import annotations

from functools import lru_cache

SOURCES = {
    "ChaubalSohn1986": ("Chaubal & Sohn, Intrinsic kinetics of the oxidation of chalcopyrite particles under "
                        "isothermal and nonisothermal conditions, Metall. Trans. B 17B (1986) 51-60",
                        "https://doi.org/10.1007/BF02670818"),
    "SohnChaubal1993": ("Sohn & Chaubal, The ignition and combustion of chalcopyrite concentrate particles under "
                        "suspension-smelting conditions, Metall. Trans. B 24B (1993) 975-985",
                        "https://doi.org/10.1007/BF02660989"),
    "TaskinenJokilaakso2021": ("Taskinen & Jokilaakso, Reaction sequences in flash smelting and converting furnaces: "
                               "an in-depth view, Metall. Mater. Trans. B 52B (2021) 3524-3542",
                               "https://doi.org/10.1007/s11663-021-02283-7"),
    "Schlesinger2011": ("Schlesinger, King, Sole & Davenport, Extractive Metallurgy of Copper, 5th ed., Elsevier 2011", ""),
    "Solnordal2006": ("Solnordal, Jorgensen, Koh & Hunt, CFD modelling of the flow and reactions in the Olympic Dam "
                      "flash furnace smelter reaction shaft, Appl. Math. Modell. 30 (2006) 1310-1325",
                      "https://doi.org/10.1016/j.apm.2006.03.017"),
    "Bacedoni2020": ("Bacedoni, Moreno-Ventas & Rios, Copper flash smelting process balance modeling, "
                     "Metals 10 (2020) 1229", "https://doi.org/10.3390/met10091229"),
    "Bergh2012": ("Bergh, Cornejo, Romero & Sulzer, Improving copper matte grade control in a concentrate flash "
                  "furnace, IFAC MMM 2012 Workshop, Gifu, 13-18",
                  "http://congres.cran.univ-lorraine.fr/2012/MMM2012/papers/0004_MoAT1-03.pdf"),
    "Parada2004": ("Parada, Parra & Wilkomirsky, Dynamic simulation of a flash furnace, Can. Metall. Q. 43(4) (2004) 561-570",
                   "https://doi.org/10.1179/cmq.2004.43.4.561"),
    "Henao2012": ("Henao et al. (UQ), activity coefficient of CuO0.5 in iron-silicate slags, Molten Slags 2012, paper W079",
                  "https://www.pyrometallurgy.co.za/MoltenSlags2012/W079.pdf"),
    "Hidayat2018": ("Hidayat, Fallah-Mehrjardi, Hayes & Jak, gas-slag-matte-spinel equilibria in the Cu-Fe-O-S-Si "
                    "system, Metall. Mater. Trans. B (2018); reviewed in Miner. Process. Extr. Metall. Rev. (2022)",
                    "https://doi.org/10.1080/08827508.2022.2047966"),
    "Liao2022": ("Liao, Liao & Zhao, Comparison of copper smelting slags between flash smelting furnace and "
                 "bottom-blowing furnace, TMS 2022", "https://doi.org/10.1007/978-3-030-92388-4_22"),
    "Genevski2008": ("Genevski & Stefanova, Dispersed matte droplets in industrial slag melts from flash smelting furnace (2008)",
                     "https://www.researchgate.net/publication/272249671"),
    "Jylha2020": ("Jylha, Khan & Jokilaakso, Computational approaches for studying slag-matte interactions in the "
                  "flash smelting furnace settler, Processes 8 (2020) 485", "https://doi.org/10.3390/pr8040485"),
    "Chen2020": ("Chen, Zhao, Taskinen et al., Metall. Mater. Trans. B (2020): flue dust 5-6 % (flash) vs 2-3 % (bottom blowing)", ""),
    "Tenova2024": ("Tenova, Design, construction and performance of the copper cooling system of the first ISACONVERT "
                   "furnace (2024) - cross-technology freeze-lining data", "https://tenova.com"),
    "Shishin2018": ("Shishin, Jak & Decterov, Thermodynamic assessment of slag-matte-metal equilibria in the "
                    "Cu-Fe-O-S-Si system, J. Phase Equilib. Diffus. (2018)", "https://doi.org/10.1007/s11669-018-0661-0"),
}

# key, label, unit, kpi_or_param path, v1.0 value, published range text, provenance, status, sources, note
ENTRIES = [
    ("shaft_k0", "Surface rate pre-exponential k0", "m/s", ("param", "shaft.k0_m_s"), 1.8e5,
     "no comparable published basis; fit to ignition", "L", "literature", ["SohnChaubal1993"],
     "Refitted so the D50 particle ignites at ~960 K in air (Semenov criterion)."),
    ("shaft_T_ign", "Ignition temperature, D50 particle in air", "K", ("shaft", "ignition.T_ign_D50_air_K"), 1082.0,
     "~960 K chalcopyrite; 673-1073 K concentrates", "L", "literature", ["SohnChaubal1993", "TaskinenJokilaakso2021"],
     "Post-ignition oxidation is O2 film-diffusion controlled, so k0 only sets ignition."),
    ("shaft_Ea", "Surface activation energy", "kJ/mol", ("param", "shaft.Ea_J_mol", 1e-3), 120.0,
     "71 (754-873 K) - 215 (<754 K)", "L", "in range", ["ChaubalSohn1986"], ""),
    ("shaft_Ea_dec", "Labile-S decomposition activation energy", "kJ/mol", ("param", "shaft.Ea_dec_J_mol", 1e-3), None,
     "208 (> 873 K), A = 6.52e8 cm2/min with 1/d2", "L", "literature", ["ChaubalSohn1986"],
     "Replaces the linear 800-1100 K release ramp of release 1.0. Check the (1-X) exponent against the 1986 original."),
    ("dust_pct", "Total dust", "% of dry feed", ("kpi", "dust_pct_of_feed"), 7.93,
     "5-6 % flash smelting; ~5 % Outotec FSF; 3-15 % range", "P", "literature", ["Chen2020", "TaskinenJokilaakso2021", "Schlesinger2011"],
     "Carryover coefficient 0.18 -> 0.125 (it multiplies the elutriable fraction, so it is not itself a feed fraction)."),
    ("o2_util_furnace", "O2 utilisation, furnace boundary", "%", ("kpi", "oxygen_utilization_furnace_pct"), 98.7,
     "free O2 at settler roof essentially zero at nominal load", "P", "in range", ["TaskinenJokilaakso2021"],
     "Falls at high feed rate in the shaft model (ignition delayed)."),
    ("slag_SiO2", "Slag SiO2", "wt%", ("kpi", "slag_SiO2_wt"), 35.0,
     "27-32 (Chagres), 27.5-30 (Huelva)", "P", "literature", ["Parada2004", "Bacedoni2020"],
     "Silica flux 12.5 -> 10.5 t/h; CONC-A gangue rebalanced (SiO2 6.2, Al2O3 2.6, CaO 1.4, MgO 1.2 wt%)."),
    ("slag_Fe_SiO2", "Slag Fe/SiO2", "-", ("kpi", "slag_Fe_SiO2_elemental"), 1.19,
     "1.0-1.43 (Chagres); orthosilicate ~1.7", "P", "in range", ["Bergh2012", "TaskinenJokilaakso2021"], ""),
    ("slag_Cu", "Slag Cu, total", "wt%", ("kpi", "slag_Cu_total_wt"), 1.02,
     "0.8-1.2 (Chagres); ~1 (Outotec FSF); 1.2 (Chinese FSF)", "P", "in range", ["Parada2004", "Bacedoni2020", "Liao2022"], ""),
    ("slag_Cu_diss", "Slag Cu, dissolved", "wt%", ("kpi", "slag_Cu_dissolved_wt"), 0.21,
     "dissolved-dominant: ~0.5-0.8 at 60-65 % matte; FactSage D(Cu) 63 at 62 % matte", "P/M", "literature",
     ["Liao2022", "Bacedoni2020", "Hidayat2018"], "Sulfidic term recalibrated: 0.59 wt% at 62 % matte, rising with grade (silica-side trend; FSF slag a(SiO2) 0.6-0.7)."),
    ("slag_Cu_entr", "Slag Cu, entrained matte", "wt%", ("kpi", "slag_Cu_entrained_wt"), 0.81,
     "~0.2-0.5; plant-specific (Pirdop 39 % of loss in droplets)", "P/M", "literature", ["Genevski2008", "Jylha2020"],
     "Droplet sigma_g 2.2 -> 2.1; d50 500 um kept as settler-inlet population (CFD 200-400 um)."),
    ("gamma_CuO05", "Activity coefficient CuO0.5", "-", ("param", "eq.gamma_CuO05"), 2.5,
     "1.4-3.1 (authors disagree)", "L", "in range", ["Henao2012"],
     "Replace by the Shishin/Hidayat/Jak quasichemical database for engineering use."),
    ("T_matte", "Matte temperature", "degC", ("kpi", "T_matte_C"), 1236.0,
     "1230-1280, target 1255 (Chagres); 1240-1300", "P", "in range", ["Bergh2012", "Parada2004"], "MPC target 1235 -> 1255 degC."),
    ("dT_slag_matte", "Slag minus matte temperature", "K", ("kpi_diff", "T_slag_C", "T_matte_C"), 22.3,
     "~20-50 (Chagres)", "P", "in range", ["Bergh2012", "Parada2004"], "h_ms itself has no published value."),
    ("T_shaft_gas", "Reaction-shaft / settler gas temperature", "degC", ("kpi", "T_gas_furnace_C"), 1298.0,
     "1300-1350", "P", "in range", ["TaskinenJokilaakso2021"], ""),
    ("SO2_dry", "Offgas SO2 at uptake exit", "vol% dry", ("kpi", "SO2_dry_vol_pct"), 41.6,
     "30-40 (Kennecott); 20-30 generic Outotec FSF", "P", "literature", ["Bacedoni2020"],
     "Infiltration air 3000 -> 4500 Nm3/h (plant-specific; measure on site)."),
    ("enrichment", "O2 enrichment", "%", ("kpi", "enrichment_O2_mol_pct"), 54.1,
     "50.1-53.8 (Huelva log)", "P", "in range", ["Bacedoni2020"], ""),
    ("o2_coef", "O2 coefficient", "Nm3/t", ("kpi", "oxygen_coefficient_Nm3_per_t"), 174.7,
     "~153 (Chagres, 59 % matte); 186-193 (Huelva, 63-67 %)", "P", "in range", ["Bergh2012", "Bacedoni2020"], ""),
    ("heat_loss_specific", "Furnace heat loss (shaft + settler)", "MJ/t", ("kpi_specific_loss",), 271.6,
     "205-219 at 155-165 t/h (Huelva, operator balance)", "P", "literature", ["Bacedoni2020"],
     "Area-based: shaft/uptake accretion (hot face 1150/1100 degC) and refitted gas-side film coefficients. "
     "FSF-L at 170 t/h gives ~226 MJ/t (about 3 % above the band); smaller furnaces lose more per tonne. Slag-line brick assumed worn to a 10 % remnant behind a freeze lining."),
    ("k_mag", "Magnetite relaxation constant k_mag", "1/s", ("param", "settler.k_mag_per_s"), 2e-4,
     "no published value", "-", "site", [], "Fit to Satmagan trends after O2-coefficient steps."),
    ("h_ms", "Matte-slag heat transfer coefficient", "W/m2K", ("param", "settler.h_matte_slag_W_m2K"), 100.0,
     "no published value (1000 is bath-to-freeze-lining, different interface)", "-", "site", ["Tenova2024"],
     "Fit to measured slag-matte temperature difference."),
    ("lab_delay", "Matte assay delay / sampling", "h", ("const", 1.5), 0.75,
     "1-2 h delay, hourly sampling (Chagres)", "P", "literature", ["Bergh2012"],
     "Assays now sampled at least hourly and released after 1.5 h."),
    ("residence", "Slag residence time", "h", ("kpi", "slag_residence_h"), 6.3,
     "no public data", "-", "site", [], "Derive from bath soundings and tap logs."),
]


def _get(d: dict, path: str):
    cur = d
    for p in path.split("."):
        cur = cur.get(p) if isinstance(cur, dict) else getattr(cur, p, None)
        if cur is None:
            return None
    return cur


@lru_cache(maxsize=1)
def _base_case():
    from app.physics.steady_state import solve_forward, SteadyInput
    return solve_forward(SteadyInput())


def register() -> dict:
    from app.physics.steady_state import ModelParams
    r = _base_case()
    k = r["kpis"]
    params = ModelParams().to_dict()
    rows = []
    for key, label, unit, spec, v10, rng, prov, status, srcs, note in ENTRIES:
        kind = spec[0]
        if kind == "param":
            val = _get(params, spec[1])
            val = None if val is None else val * (spec[2] if len(spec) > 2 else 1.0)
        elif kind == "kpi":
            val = k.get(spec[1])
        elif kind == "kpi_diff":
            val = k.get(spec[1]) - k.get(spec[2])
        elif kind == "shaft":
            val = _get(r["shaft"], spec[1])
        elif kind == "kpi_specific_loss":
            val = k["heat_loss_furnace_MW"] * 3600.0 / k["dry_feed_tph"]
        else:
            val = spec[1]
        rows.append(dict(key=key, parameter=label, unit=unit, value_v1_0=v10,
                         value_now=None if val is None else float(val), published=rng, provenance=prov,
                         status=status, note=note,
                         sources=[dict(id=s, citation=SOURCES[s][0], url=SOURCES[s][1]) for s in srcs]))
    counts = {s: sum(1 for x in rows if x["status"] == s) for s in ("literature", "in range", "site")}
    return dict(release="1.1.0", basis="FSF-M base case, 100 t/h dry CONC-A (synthetic demonstration data)",
                provenance_key={"P": "industrial plant", "L": "laboratory", "M": "model / thermodynamic calculation"},
                counts=counts, rows=rows,
                caveat="Published anchors come mostly from single plants (Chagres, Huelva) and do not transfer "
                       "automatically; 'site' parameters must be fitted to the customer's data before engineering use.")
