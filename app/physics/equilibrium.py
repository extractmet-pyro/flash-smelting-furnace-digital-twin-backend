"""Reduced-order, explicitly bounded partition/solubility closures.

This is NOT a CALPHAD database. It provides:
* matte activities (regular-solution Cu2S-FeS, demo interaction parameter);
* slag FeO activity (regular-solution FeO-SiO2 term of Lumsden type, demo
  parameter) on a molecular-species basis;
* oxidic copper dissolution from the Cu2O + FeS = Cu2S + FeO equilibrium
  (K9 from the thermo registry) with a Henrian coefficient for CuO0.5;
* sulfidic copper dissolution (demo correlation in matte grade);
* equilibrium magnetite from 3Fe3O4 + FeS = 10FeO + SO2 (K10);
* oxygen and sulfur potentials from FeS/FeO/SO2 and SO2 = 0.5S2 + O2;
* SO3 equilibrium fraction.
Every parameter is listed in PARAMS with status "demo" and must be calibrated
or replaced by a validated model before engineering use.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

from app.domain.units import R_J_PER_MOL_K
from app.physics import thermo
from app.physics.thermo_data import molar_mass

LIQ = "liq"


@dataclass
class EqParams:
    alpha_FeO_SiO2_J: float = -41840.0   # regular-solution term (Lumsden-type, demo)
    beta_matte_J: float = -8000.0        # Cu2S-FeS regular-solution parameter (demo)
    gamma_CuO05: float = 2.5             # Henrian coefficient of CuO0.5; measured 1.4-3.1 (Henao et al., Molten Slags 2012)
    gamma_Fe3O4: float = 1.5             # magnetite activity coefficient (demo)
    sulfidic_cu_wt_at_62pct: float = 0.59       # sulfidic Cu at 62 % matte (see sulfidic_cu_wt)
    sulfidic_cu_grade_exponent: float = 1.5
    so3_eq_fraction: float = 0.10        # uptake SO3 kinetic approach to equilibrium (demo)

    def to_dict(self):
        return asdict(self)


PARAM_STATUS = {k: "demo (calibration required)" for k in EqParams().to_dict()}

K9_STOICH = {"Cu2O": -1, "FeS": -1, "Cu2S": 1, "FeO": 1}
K10_STOICH = {"Fe3O4": -3, "FeS": -1, "FeO": 10, "SO2": 1}
K_FES_OX = {"FeS": -1, "O2": -1.5, "FeO": 1, "SO2": 1}
K_SO2_FROM_S2 = {"S2": -0.5, "O2": -1, "SO2": 1}
K_SO3 = {"SO2": -1, "O2": -0.5, "SO3": 1}
_ST = {"Cu2O": LIQ, "FeS": LIQ, "Cu2S": LIQ, "FeO": LIQ, "Fe3O4": LIQ}


def matte_activities(n_cu2s: float, n_fes: float, t_k: float, p: EqParams):
    tot = max(n_cu2s + n_fes, 1e-30)
    x_c, x_f = n_cu2s / tot, n_fes / tot
    rt = R_J_PER_MOL_K * t_k
    g_c = math.exp(p.beta_matte_J * x_f ** 2 / rt)
    g_f = math.exp(p.beta_matte_J * x_c ** 2 / rt)
    return dict(x_Cu2S=x_c, x_FeS=x_f, a_Cu2S=x_c * g_c, a_FeS=max(x_f * g_f, 1e-12),
                gamma_Cu2S=g_c, gamma_FeS=g_f)


def slag_mole_fractions(n: dict):
    keys = ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO"]
    tot = sum(max(n.get(k, 0.0), 0.0) for k in keys) + 2.0 * max(n.get("Cu2O", 0.0), 0.0)
    tot = max(tot, 1e-30)
    x = {k: max(n.get(k, 0.0), 0.0) / tot for k in keys}
    x["CuO0.5"] = 2.0 * max(n.get("Cu2O", 0.0), 0.0) / tot
    return x, tot


def a_feo(x: dict, t_k: float, p: EqParams):
    g = math.exp(p.alpha_FeO_SiO2_J * x["SiO2"] ** 2 / (R_J_PER_MOL_K * t_k))
    return max(x["FeO"] * g, 1e-9), g


def oxidic_cu2o_kmol(n_slag: dict, matte_act: dict, t_k: float, p: EqParams):
    """Equilibrium dissolved Cu2O (kmol, same basis as n_slag) via K9."""
    x, tot = slag_mole_fractions(n_slag)
    afeo, _ = a_feo(x, t_k, p)
    k9 = thermo.equilibrium_constant(K9_STOICH, t_k, _ST)
    a_cu2o = matte_act["a_Cu2S"] * afeo / (k9 * matte_act["a_FeS"])
    a_cuo05 = math.sqrt(max(a_cu2o, 0.0))
    x_cuo05 = a_cuo05 / p.gamma_CuO05
    # x = 2n/(tot_others + 2n)  ->  n = x*tot_others/(2(1-x))
    tot_others = tot - 2.0 * n_slag.get("Cu2O", 0.0)
    n_cu2o = x_cuo05 * tot_others / (2.0 * max(1.0 - x_cuo05, 1e-6))
    return n_cu2o, dict(K9=k9, a_FeO=afeo, a_Cu2O=a_cu2o, a_CuO05=a_cuo05, x_CuO05=x_cuo05)


def sulfidic_cu_wt(grade_wt: float, p: EqParams):
    """Sulfidically dissolved Cu (wt%), rising with matte grade:
        Cu_sulf = c62 * (grade / 62)^n ,  c62 = 0.59 wt%, n = 1.5.
    Calibration: total dissolved Cu ~0.6 wt% at 62 % matte, i.e. dissolved-
    dominant losses (Liao, Liao & Zhao TMS 2022; FactSage D(Cu) = 63 at 62 %
    matte, Bacedoni et al. Metals 10 (2020) 1229). Trend: dissolved Cu rises
    with matte grade as in silica-saturated slags (Hidayat/Jak group) - chosen
    because FSF tapped slags have a(SiO2) 0.6-0.7, much nearer silica than
    spinel saturation (Taskinen & Jokilaakso 2021) - and as reported at Tamano
    (higher grade, higher Cu loss). The spinel-saturated minimum near 60-70 %
    matte (Hidayat et al. 2018) is NOT represented. Replace with a quasichemical
    database lookup for engineering use."""
    return max(p.sulfidic_cu_wt_at_62pct * (max(grade_wt, 0.0) / 62.0) ** p.sulfidic_cu_grade_exponent, 0.0)


def magnetite_equilibrium_kmol(n_slag: dict, matte_act: dict, p_so2_atm: float, t_k: float, p: EqParams):
    x, tot = slag_mole_fractions(n_slag)
    afeo, _ = a_feo(x, t_k, p)
    k10 = thermo.equilibrium_constant(K10_STOICH, t_k, _ST)
    a_m = (afeo ** 10 * max(p_so2_atm, 1e-6) / (k10 * matte_act["a_FeS"])) ** (1.0 / 3.0)
    x_m = min(a_m / p.gamma_Fe3O4, 0.5)
    tot_others = tot - n_slag.get("Fe3O4", 0.0)
    n_m = x_m * tot_others / max(1.0 - x_m, 1e-6)
    return n_m, dict(K10=k10, a_Fe3O4_eq=a_m, x_Fe3O4_eq=x_m)


def potentials(matte_act: dict, a_feo_v: float, p_so2_atm: float, t_k: float):
    k = thermo.equilibrium_constant(K_FES_OX, t_k, {"FeS": LIQ, "FeO": LIQ})
    po2 = (a_feo_v * max(p_so2_atm, 1e-6) / (k * matte_act["a_FeS"])) ** (2.0 / 3.0)
    k2 = thermo.equilibrium_constant(K_SO2_FROM_S2, t_k)
    ps2 = (max(p_so2_atm, 1e-6) / (k2 * po2)) ** 2
    return dict(log10_pO2_atm=math.log10(max(po2, 1e-300)), log10_pS2_atm=math.log10(max(ps2, 1e-300)))


def so3_equilibrium_ratio(p_o2_atm: float, t_k: float):
    """SO3/SO2 molar ratio at equilibrium."""
    k = thermo.equilibrium_constant(K_SO3, t_k)
    return k * math.sqrt(max(p_o2_atm, 0.0))


def cu_wt_from_kmol(n_cu2o: float, slag_mass: float):
    return 100.0 * 2 * n_cu2o * 63.546 / max(slag_mass, 1e-12)
