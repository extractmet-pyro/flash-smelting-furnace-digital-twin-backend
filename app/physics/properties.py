"""Temperature/composition-dependent physical properties with validity limits.

All correlations here are REDUCED-ORDER DEMO CORRELATIONS of literature-typical
magnitude, not fitted to a plant. Each function returns (value, valid) where
valid is False outside the stated range; callers propagate a limited-fidelity
flag instead of extrapolating silently.
"""
from __future__ import annotations

import math

import numpy as np

from app.domain.units import R_J_PER_MOL_K

VALIDITY = {
    "matte_density": "grade 30-80 wt% Cu, 1373-1673 K",
    "slag_density": "FeO_t 30-65 wt%, 1423-1673 K",
    "slag_viscosity": "SiO2 20-40 wt%, 1423-1673 K, solids < 25 vol%",
    "matte_viscosity": "1373-1673 K",
    "matte_liquidus": "Cu2S-FeS pseudo-binary, approximate curve",
    "slag_liquidus": "fayalite-type slag, Fe/SiO2 0.8-2.0, Fe3O4 < 25 wt% (demo correlation)",
    "magnetite_solubility": "fayalite-type slag 1423-1623 K (demo correlation)",
}


def matte_density(grade_wt: float, t_k: float):
    v = 3900.0 + 18.5 * grade_wt - 0.3 * (t_k - 1473.0)
    return v, (30 <= grade_wt <= 80 and 1373 <= t_k <= 1673)


def slag_density(feo_t_wt: float, t_k: float):
    v = 2460.0 + 18.0 * feo_t_wt - 0.2 * (t_k - 1523.0)
    return v, (30 <= feo_t_wt <= 65 and 1423 <= t_k <= 1673)


def slag_viscosity(sio2_wt: float, t_k: float, solids_vol_frac: float = 0.0):
    """Pa s. Arrhenius base x silica factor x Einstein-Roscoe solids correction."""
    e_act = 150_000.0
    mu = 0.15 * math.exp(e_act / R_J_PER_MOL_K * (1.0 / t_k - 1.0 / 1523.0)) * math.exp(0.05 * (sio2_wt - 30.0))
    phi = min(max(solids_vol_frac, 0.0), 0.5)
    mu_eff = mu * (1.0 - 1.35 * phi) ** -2.5
    return mu_eff, (20 <= sio2_wt <= 40 and 1423 <= t_k <= 1673 and phi < 0.25)


def matte_viscosity(t_k: float):
    return 0.004 * math.exp(40_000.0 / R_J_PER_MOL_K * (1.0 / t_k - 1.0 / 1473.0)), 1373 <= t_k <= 1673


_ML = np.array([[0, 1190], [20, 1080], [40, 990], [55, 950], [68, 940], [80, 990], [90, 1060], [100, 1130]],
               dtype=float)


def matte_liquidus_C(cu2s_wt_in_matte: float):
    """Approximate Cu2S-FeS pseudo-binary liquidus (degC). Demo curve; verify
    against a phase-diagram assessment before use."""
    return float(np.interp(cu2s_wt_in_matte, _ML[:, 0], _ML[:, 1])), True


def slag_liquidus_C(fe_sio2: float, fe3o4_wt: float, cao_mgo_al2o3_wt: float):
    """Demo correlation for fayalite-type copper smelting slag liquidus (degC):
    minimum near Fe/SiO2 ~ 1.2, rising with magnetite above saturation level and
    weakly with refractory oxides."""
    t = 1140.0 + 55.0 * (fe_sio2 - 1.2) ** 2 + 9.0 * max(fe3o4_wt - 4.0, 0.0) + 2.0 * max(cao_mgo_al2o3_wt - 6.0, 0.0)
    return t, (0.8 <= fe_sio2 <= 2.0 and fe3o4_wt <= 25)


def magnetite_solubility_wt(t_k: float, fe_sio2: float):
    """Demo: Fe3O4 saturation in fayalite slag (wt%), increasing with T,
    decreasing with Fe/SiO2. Requires calibration (e.g. measured slag solids)."""
    v = 12.0 * math.exp(0.010 * (t_k - 1523.0)) - 3.0 * (fe_sio2 - 1.2)
    return max(v, 1.0), (1423 <= t_k <= 1623)


SURFACE_TENSION = {"slag_N_m": (0.40, "typical fayalite slag magnitude"),
                   "matte_N_m": (0.38, "typical matte magnitude"),
                   "matte_slag_interfacial_N_m": (0.06, "order of magnitude; strongly composition dependent")}
THERMAL_CONDUCTIVITY = {"slag_W_mK": (1.5, "liquid fayalite slag magnitude"),
                        "matte_W_mK": (15.0, "liquid matte magnitude; uncertain")}


def property_table(grade_wt, t_m, feo_t, sio2, t_s, solids):
    rho_m, vm = matte_density(grade_wt, t_m)
    rho_s, vs = slag_density(feo_t, t_s)
    mu_s, vmu = slag_viscosity(sio2, t_s, solids)
    mu_m, vmm = matte_viscosity(t_m)
    rows = [
        dict(property="matte density", value=rho_m, unit="kg/m3", valid=vm, basis=VALIDITY["matte_density"]),
        dict(property="slag density", value=rho_s, unit="kg/m3", valid=vs, basis=VALIDITY["slag_density"]),
        dict(property="slag viscosity", value=mu_s, unit="Pa s", valid=vmu, basis=VALIDITY["slag_viscosity"]),
        dict(property="matte viscosity", value=mu_m, unit="Pa s", valid=vmm, basis=VALIDITY["matte_viscosity"]),
        dict(property="slag surface tension", value=SURFACE_TENSION["slag_N_m"][0], unit="N/m", valid=True,
             basis=SURFACE_TENSION["slag_N_m"][1]),
        dict(property="matte surface tension", value=SURFACE_TENSION["matte_N_m"][0], unit="N/m", valid=True,
             basis=SURFACE_TENSION["matte_N_m"][1]),
        dict(property="matte-slag interfacial tension", value=SURFACE_TENSION["matte_slag_interfacial_N_m"][0],
             unit="N/m", valid=True, basis=SURFACE_TENSION["matte_slag_interfacial_N_m"][1]),
        dict(property="slag thermal conductivity", value=THERMAL_CONDUCTIVITY["slag_W_mK"][0], unit="W/m/K",
             valid=True, basis=THERMAL_CONDUCTIVITY["slag_W_mK"][1]),
        dict(property="matte thermal conductivity", value=THERMAL_CONDUCTIVITY["matte_W_mK"][0], unit="W/m/K",
             valid=True, basis=THERMAL_CONDUCTIVITY["matte_W_mK"][1]),
    ]
    return rows
