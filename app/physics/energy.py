"""Heat losses: coupled conduction / convection / radiation through linings and
water-cooled elements, with explicit area split so that cooling and wall
losses never overlap.

Per region (area A, cooled fraction f_c):
  refractory part (1 - f_c) A :
      q = (T_in - T_s) / (1/h_in + sum t_i/k_i)
        = h_out (T_s - T_amb) + eps sigma (T_s^4 - T_amb^4)      (solve T_s)
  cooled part f_c A (copper element with remnant hot-face refractory):
      slag line: freeze-lining (Stefan-type) - if the bath is superheated an
      accretion grows until its hot face is at the slag liquidus:
          q = h_in (T_bath - T_liq), accretion thickness from the series
          resistance; if no accretion can exist the full conduction path applies;
      reaction shaft and uptake: gas-side accretion with hot face at
          accretion_hot_face_C (1150 / 1100 degC): q = h_in (T_gas - T_acc);
      other zones: q = (T_in - T_w) / (1/h_in + t_rem/k_ref + t_cu/k_cu + 1/h_w)
      cooling water: Q_cool = m_w cp_w (T_out - T_in) gives the predicted water
      temperature rise (measurement check in the estimator).
Inner film coefficients lump convection and radiation (DEMO values).
"""
from __future__ import annotations

import math
from typing import Dict

from scipy.optimize import brentq

from app.domain.geometry import FurnaceGeometry, Region
from app.domain.units import SIGMA_SB, c_to_k

H_IN = {"gas_shaft": 160.0, "gas_settler": 100.0, "gas_uptake": 80.0, "slag": 300.0, "matte": 400.0}
CU_ELEMENT = {"t_cu_m": 0.08, "k_cu": 380.0, "h_water": 4000.0, "remnant_frac": 0.4, "k_accretion": 1.2}
CP_WATER = 4180.0
SLAG_LINE_REMNANT_FRAC = 0.10


def _shell_temp(t_in, r_in_total, h_out, eps, t_amb):
    def f(ts):
        return (t_in - ts) / r_in_total - (h_out * (ts - t_amb) + eps * SIGMA_SB * (ts ** 4 - t_amb ** 4))
    if f(t_amb) <= 0:
        return t_amb
    return brentq(f, t_amb, t_in, xtol=1e-6)


def region_loss(region: Region, area: float, t_in: float, t_amb: float, t_water_in: float,
                t_liq_slag: float | None = None, loss_multiplier: float = 1.0) -> dict:
    h_in = H_IN[region.inner]
    a_ref = area * (1.0 - region.cooled_fraction)
    a_cool = area * region.cooled_fraction
    out = {"region": region.name, "inner": region.inner, "area_m2": area, "T_inner_K": t_in}
    # refractory path
    if a_ref > 0 and region.layers:
        r_layers = [L["thickness_m"] / L["k_W_mK"] for L in region.layers]
        r_tot = 1.0 / h_in + sum(r_layers)
        ts = _shell_temp(t_in, r_tot, region.h_out_W_m2K, region.emissivity, t_amb)
        q = (t_in - ts) / r_tot
        prof = [t_in, t_in - q / h_in]
        for r in r_layers:
            prof.append(prof[-1] - q * r)
        out.update(q_refractory_W=q * a_ref * loss_multiplier, shell_T_K=ts, flux_refractory_W_m2=q,
                   interface_T_K=prof, layers=[{"material": L["material"], "thickness_m": L["thickness_m"],
                                                  "k_W_mK": L["k_W_mK"]} for L in region.layers],
                   hot_face_T_K=prof[1])
    else:
        out.update(q_refractory_W=0.0, shell_T_K=t_amb, flux_refractory_W_m2=0.0, interface_T_K=[], layers=[])
    # cooled path
    q_cool_flux = 0.0
    accretion = None
    if a_cool > 0:
        t_w = t_water_in + 5.0
        # the slag line is the most corroded zone (Treatise on Process Metallurgy; Taskinen &
        # Jokilaakso 2021): the brick in front of the coolers wears back until a freeze lining
        # protects it, so only a thin remnant is assumed there
        rem = SLAG_LINE_REMNANT_FRAC if region.inner == "slag" else CU_ELEMENT["remnant_frac"]
        t_rem = (region.layers[0]["thickness_m"] * rem) if region.layers else 0.0
        k_ref = region.layers[0]["k_W_mK"] if region.layers else 3.0
        r_rest = t_rem / k_ref + CU_ELEMENT["t_cu_m"] / CU_ELEMENT["k_cu"] + 1.0 / CU_ELEMENT["h_water"]
        if region.inner == "slag" and t_liq_slag is not None and t_in > t_liq_slag:
            q_fl = h_in * (t_in - t_liq_slag)
            acc = CU_ELEMENT["k_accretion"] * ((t_liq_slag - t_w) / q_fl - r_rest)
            if acc > 0:
                q_cool_flux = q_fl
                accretion = acc
            else:
                q_cool_flux = (t_in - t_w) / (1.0 / h_in + r_rest)
                accretion = 0.0
        elif region.accretion_hot_face_C is not None and t_in > c_to_k(region.accretion_hot_face_C):
            # gas-side accretion (shaft / uptake): grows until its hot face is at T_acc
            t_acc = c_to_k(region.accretion_hot_face_C)
            q_fl = h_in * (t_in - t_acc)
            acc = CU_ELEMENT["k_accretion"] * ((t_acc - t_w) / q_fl - r_rest)
            if acc > 0:
                q_cool_flux, accretion = q_fl, acc
            else:
                q_cool_flux, accretion = (t_in - t_w) / (1.0 / h_in + r_rest), 0.0
        else:
            q_cool_flux = (t_in - t_w) / (1.0 / h_in + r_rest)
    q_cool = q_cool_flux * a_cool * loss_multiplier
    dt_w = q_cool / (region.water_flow_kg_s * CP_WATER) if region.water_flow_kg_s > 0 else None
    out.update(q_cooled_W=q_cool, flux_cooled_W_m2=q_cool_flux, accretion_m=accretion,
               water_flow_kg_s=region.water_flow_kg_s, water_dT_K=dt_w)
    out["q_total_W"] = out["q_refractory_W"] + q_cool
    return out


def furnace_losses(geom: FurnaceGeometry, t_gas_shaft: float, t_gas_settler: float, t_slag: float,
                   t_matte: float, t_gas_uptake: float, t_liq_slag_K: float | None = None,
                   h_matte=None, h_slag=None, loss_multiplier: float = 1.0) -> Dict[str, dict]:
    areas = geom.region_areas(h_matte, h_slag)
    t_amb = c_to_k(geom.ambient_C)
    t_w = c_to_k(geom.cooling_water_in_C)
    tin = {"gas_shaft": t_gas_shaft, "gas_settler": t_gas_settler, "slag": t_slag, "matte": t_matte,
           "gas_uptake": t_gas_uptake}
    res = {}
    for name, reg in geom.regions.items():
        res[name] = region_loss(reg, areas[name], tin[reg.inner], t_amb, t_w,
                                t_liq_slag_K if reg.inner == "slag" else None, loss_multiplier)
    return res


def summarize_losses(losses: Dict[str, dict]) -> dict:
    furnace = [k for k in losses if k != "uptake_wall"]
    by_inner = {}
    for k, v in losses.items():
        by_inner[v["inner"]] = by_inner.get(v["inner"], 0.0) + v["q_total_W"]
    return dict(
        furnace_total_W=sum(losses[k]["q_total_W"] for k in furnace),
        uptake_total_W=losses.get("uptake_wall", {}).get("q_total_W", 0.0),
        cooled_total_W=sum(v["q_cooled_W"] for v in losses.values()),
        refractory_total_W=sum(v["q_refractory_W"] for v in losses.values()),
        by_inner_W=by_inner,
    )
