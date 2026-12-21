"""Units and conversions.

Internal basis (declared, used everywhere in the engine):
    amount      kmol           flows kmol/s
    mass        kg             flows kg/s
    energy      J              power W
    temperature K
    pressure    Pa (absolute)
Normal gas reference (demo): 273.15 K, 101325 Pa, ideal dry gas,
molar volume 22.414 Nm3/kmol.

The UI may show t/h, degC, kPa(g), Nm3/h, MW, wt% and vol%; every conversion
lives in this module so that no other module hard-codes a factor.
"""
from __future__ import annotations

T_NORMAL_K = 273.15
P_NORMAL_PA = 101325.0
R_J_PER_MOL_K = 8.314462618
R_J_PER_KMOL_K = R_J_PER_MOL_K * 1000.0
V_NORMAL_NM3_PER_KMOL = R_J_PER_KMOL_K * T_NORMAL_K / P_NORMAL_PA  # 22.414
SIGMA_SB = 5.670374419e-8  # W m-2 K-4
G_ACC = 9.80665
T_REF_K = 298.15
O2_IN_AIR_MOL_FRAC = 0.2095
AR_IN_AIR_LUMPED_AS_N2 = True  # argon lumped with N2 in demo gas library


def c_to_k(t_c: float) -> float:
    return t_c + 273.15


def k_to_c(t_k: float) -> float:
    return t_k - 273.15


def tph_to_kgps(tph: float) -> float:
    return tph * 1000.0 / 3600.0


def kgps_to_tph(kgps: float) -> float:
    return kgps * 3.6


def nm3h_to_kmolps(nm3h: float) -> float:
    return nm3h / V_NORMAL_NM3_PER_KMOL / 3600.0


def kmolps_to_nm3h(kmolps: float) -> float:
    return kmolps * V_NORMAL_NM3_PER_KMOL * 3600.0


def kgph_to_kgps(kgph: float) -> float:
    return kgph / 3600.0


def w_to_mw(w: float) -> float:
    return w / 1.0e6


def kpag_to_pa_abs(kpag: float, p_atm_pa: float = P_NORMAL_PA) -> float:
    return kpag * 1000.0 + p_atm_pa


def pa_abs_to_kpag(pa: float, p_atm_pa: float = P_NORMAL_PA) -> float:
    return (pa - p_atm_pa) / 1000.0


def actual_m3s_from_kmolps(kmolps: float, t_k: float, p_pa: float = P_NORMAL_PA) -> float:
    """Actual volumetric flow of an ideal gas."""
    return kmolps * R_J_PER_KMOL_K * t_k / p_pa


UNITS_DECLARATION = {
    "amount": "kmol",
    "molar_flow": "kmol/s",
    "mass": "kg",
    "mass_flow": "kg/s",
    "energy": "J",
    "power": "W",
    "temperature": "K",
    "pressure": "Pa (absolute)",
    "normal_reference": {"T_K": T_NORMAL_K, "P_Pa": P_NORMAL_PA, "basis": "ideal dry gas",
                          "Vm_Nm3_per_kmol": round(V_NORMAL_NM3_PER_KMOL, 4)},
    "display": {"mass_flow": "t/h", "temperature": "degC", "pressure": "kPa(g)",
                "gas_flow": "Nm3/h", "power": "MW", "composition": "wt% / vol%"},
}
