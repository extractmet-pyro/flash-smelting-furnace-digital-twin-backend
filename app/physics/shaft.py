"""Reaction-shaft reduced-order particle model (sub-second time base).

Plug-flow gas along the shaft axis with population bins of particles
(Rosin-Rammler fit of D10/D50/D90). Per bin:
  * heating by gas convection (Nu = 2) and wall radiation, semi-implicit
    exponential update (stiff for fines);
  * labile-sulfur release (chalcopyrite/pyrite decomposition) as a first-order
    rate  dX/dt = A_dec/d^2 exp(-Ea_dec/RT_p) (1 - X)  with Ea_dec = 208 kJ/mol
    and A_dec = 6.52e8 cm2/min (Chaubal & Sohn, Metall. Trans. B 17B (1986) 51,
    sulfur-vaporisation regime above 873 K); released S2 is burnt in the gas
    phase first if O2 is available (heat to gas; Taskinen & Jokilaakso 2021);
  * heterogeneous oxidation with external O2 mass transfer (Sh = 2) in series
    with an intrinsic Arrhenius surface rate:
        r = A_p * C_O2 / (1/k_m + 1/k_s),  k_s = k0 exp(-Ea/RT_p)
    stage 1: FeS -> FeO (+SO2) up to omega1 (kmol O2/kg);
    stage 2 (over-oxidation of fines): FeO -> Fe3O4, Cu2S -> Cu2O up to omega2;
  * retained fraction of heterogeneous reaction heat raises particle T;
  * melting latent heat spread over T_melt_lo..T_melt_hi.
Rates are limited by available reactant capacity in each bin and by the gas O2
inventory of each cell.

The shaft model is a KINETIC CLOSURE: it supplies the shaft O2 utilisation,
the over-oxidised fraction of consumed oxygen and the dust elutriation
fraction to the conserved zone balances (app.physics.steady_state). Its own
heat bookkeeping is internal to the closure and is NOT used for the furnace
energy balance. After ignition the oxidation is controlled by O2 film
diffusion (Sohn, Treatise on Process Metallurgy vol. 3, 2014), so the surface
Arrhenius pair only sets the ignition point: Ea = 120 kJ/mol lies between the
71 and 215 kJ/mol regimes of Chaubal & Sohn (1986) and k0 is FITTED so that the
D50 particle ignites (Semenov criterion, in air) near 960 K, the published
chalcopyrite ignition temperature (Sohn & Chaubal, Metall. Trans. B 24B (1993)
975). The dust carryover coefficient is fitted so that total dust is ~5.5 %
of dry feed (published 5-6 % for flash smelting). No CFD accuracy is claimed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

import numpy as np

from app.domain.units import R_J_PER_KMOL_K, R_J_PER_MOL_K, SIGMA_SB, G_ACC, P_NORMAL_PA


@dataclass
class ShaftParams:
    k0_m_s: float = 9.0e5            # fitted: D50 (32 um) ignition 962 K in air; literature ~960 K
    Ea_J_mol: float = 120_000.0      # within 71-215 kJ/mol (Chaubal & Sohn 1986)
    A_dec_m2_s: float = 1086.7       # 6.52e8 cm2/min, Chaubal & Sohn 1986 (k = A/d^2 exp(-Ea/RT))
    Ea_dec_J_mol: float = 208_000.0  # S-vaporisation regime > 873 K, Chaubal & Sohn 1986
    rho_p: float = 4200.0
    cp_p: float = 750.0
    emissivity_p: float = 0.8
    view_factor: float = 0.5
    heat_retained_frac: float = 0.7
    T_melt_lo: float = 1350.0
    T_melt_hi: float = 1450.0
    latent_melt_J_kg: float = 2.0e5
    recirculation_frac: float = 0.25
    jet_velocity_m_s: float = 6.0
    jet_decay_m: float = 1.5
    n_bins: int = 10
    n_cells: int = 240
    dust_carryover: float = 0.125    # fitted: total dust ~5.5 % of dry feed (published 5-6 %, Chen et al. 2020; Taskinen & Jokilaakso 2021)
    dust_velocity_factor: float = 0.02
    dH_stage1_J_per_kmolO2: float = -3.10e8   # FeS oxidation per kmol O2 (from registry, ~298 K)
    dH_stage2_J_per_kmolO2: float = -5.0e8    # FeO->Fe3O4 dominated
    dH_S2_J_per_kmolO2: float = -3.61e8

    def to_dict(self):
        return asdict(self)


def rosin_rammler(d10, d50, d90, n_bins):
    n = (math.log(-math.log(0.1)) - math.log(-math.log(0.9))) / math.log(d90 / d10)
    d63 = d90 / (-math.log(0.1)) ** (1.0 / n)
    lo, hi = max(0.5, d10 / 6.0), d90 * 3.0
    edges = np.geomspace(lo, hi, n_bins + 1)
    F = 1.0 - np.exp(-(edges / d63) ** n)
    F[0] = 0.0
    F[-1] = 1.0
    w = np.diff(F)
    d = np.sqrt(edges[:-1] * edges[1:])
    d50_fit = d63 * (math.log(2.0)) ** (1.0 / n)
    return d * 1e-6, w / w.sum(), dict(n=n, d63_um=d63, d50_fit_um=d50_fit, d50_input_um=d50,
                                      edges_um=edges.tolist())


def gas_viscosity(t):
    return 4.5e-5 * (t / 1500.0) ** 0.7


def terminal_velocity(d, rho_p, t_g, m_gas=30.0, p=P_NORMAL_PA):
    rho_g = p * m_gas / (R_J_PER_KMOL_K * t_g)
    mu = gas_viscosity(t_g)
    v = (rho_p - rho_g) * G_ACC * d ** 2 / (18 * mu)
    for _ in range(20):
        re = rho_g * v * d / mu
        f = 1.0 + 0.15 * re ** 0.687 if re < 1000 else 0.44 * re / 24.0
        v_new = (rho_p - rho_g) * G_ACC * d ** 2 / (18 * mu * f)
        if abs(v_new - v) < 1e-9:
            break
        v = 0.5 * (v + v_new)
    return v, rho_g * v * d / mu


def ignition_temperature(p: "ShaftParams", d: float, x_o2: float = 0.21, p_pa: float = P_NORMAL_PA):
    """Semenov ignition gas temperature (K) of a particle of diameter d (m):
    lowest gas temperature at which heat release (film diffusion in series with
    the surface rate) exceeds convective + radiative loss for every particle
    temperature within 250 K above the gas, i.e. no low-temperature steady state."""
    def net(tp, tg):
        tf = 0.5 * (tp + tg)
        c = x_o2 * p_pa / (R_J_PER_KMOL_K * tf)
        k_m = 2.0 * 1.8e-5 * (tf / 298.0) ** 1.75 * (P_NORMAL_PA / p_pa) / d
        k_s = p.k0_m_s * math.exp(-p.Ea_J_mol / (R_J_PER_MOL_K * tp))
        q = c / (1.0 / k_m + 1.0 / k_s) * (-p.dH_stage1_J_per_kmolO2) * p.heat_retained_frac
        h = 2.0 * (0.025 + 6.0e-5 * tf) / d
        return q - h * (tp - tg) - p.emissivity_p * SIGMA_SB * p.view_factor * (tp ** 4 - tg ** 4)
    for tg in np.arange(500.0, 1800.0, 2.0):
        if all(net(tp, tg) > 0 for tp in np.arange(tg + 0.5, tg + 250.0, 2.0)):
            return float(tg)
    return None


def run_shaft(*, solids_kgps, omega1, omega2, s_labile_kmolS2_per_kg, gas_in_kmolps: dict,
              t_gas_in, t_feed, t_wall, t_hot_estimate, shaft_d, shaft_h, uptake_d,
              psd_um, params: ShaftParams | None = None, p_pa=P_NORMAL_PA,
              q_wall_W=0.0, n_profile=60) -> dict:
    p = params or ShaftParams()
    d, w, rr = rosin_rammler(psd_um["D10"], psd_um["D50"], psd_um["D90"], p.n_bins)
    nb = len(d)
    area = math.pi * shaft_d ** 2 / 4
    mdot_b = solids_kgps * w
    m_p = p.rho_p * math.pi * d ** 3 / 6
    a_p = math.pi * d ** 2
    npart = np.where(m_p > 0, mdot_b / m_p, 0.0)  # particles/s per bin

    gas = {k: float(v) for k, v in gas_in_kmolps.items()}
    o2_in = gas.get("O2", 0.0)
    x_o2_in = o2_in / max(sum(gas.values()), 1e-12)
    o2_unmixed = o2_in      # burner dispersion: O2 not yet mixed with the particle cloud
    o2 = 0.0                # O2 accessible to particles (mixed pool)
    tg = (1 - p.recirculation_frac) * t_gas_in + p.recirculation_frac * t_hot_estimate
    tp = np.full(nb, float(t_feed))
    omega = np.zeros(nb)
    s_rel = np.zeros(nb)  # fraction of labile S released
    s2_unburnt = 0.0
    cp_gas_molar = 34_000.0  # J/kmol/K mean
    dz = shaft_h / p.n_cells
    q_wall_per_m = q_wall_W / shaft_h
    t_res = np.zeros(nb)
    peak_tp = tp.copy()
    prof = {"z_m": [], "T_gas_K": [], "pO2_atm": [], "u_gas_m_s": [], "T_p_K": [], "X_stage1": []}
    every = max(1, p.n_cells // n_profile)
    o2_hetero = 0.0
    o2_stage2 = 0.0
    o2_s2 = 0.0
    mix_len = max(p.jet_decay_m, 0.2)
    for ic in range(p.n_cells):
        z = (ic + 0.5) * dz
        # dispersion closure: unmixed O2 joins the particle cloud with length scale mix_len
        dmix = o2_unmixed * (1.0 - math.exp(-dz / mix_len))
        o2_unmixed -= dmix
        o2 += dmix
        n_tot = max(sum(gas.values()), 1e-12)
        u_g = n_tot * R_J_PER_KMOL_K * tg / p_pa / area
        x_o2 = max(o2 + o2_unmixed, 0.0) / n_tot
        x_o2_mixed = max(o2, 0.0) / n_tot
        p_o2 = x_o2_mixed * p_pa
        vt = np.array([terminal_velocity(di, p.rho_p, tg)[0] for di in d])
        u_p = u_g + vt + p.jet_velocity_m_s * math.exp(-z / p.jet_decay_m)
        dt = dz / u_p
        t_res += dt
        k_g = 0.025 + 6.0e-5 * tg  # W/m/K gas conductivity (approx)
        h_conv = 2.0 * k_g / d
        h_rad_lin = 4 * p.emissivity_p * SIGMA_SB * p.view_factor * tp ** 3
        q_rad_src = p.emissivity_p * SIGMA_SB * p.view_factor * (t_wall ** 4 - tp ** 4) + h_rad_lin * tp
        cp_eff = p.cp_p + np.where((tp > p.T_melt_lo) & (tp < p.T_melt_hi),
                                   p.latent_melt_J_kg / (p.T_melt_hi - p.T_melt_lo), 0.0)
        # oxidation rate: external mass transfer in series with intrinsic surface rate
        t_film = 0.5 * (tp + tg)
        c_o2 = p_o2 / (R_J_PER_KMOL_K * t_film)
        d_o2 = 1.8e-5 * (t_film / 298.0) ** 1.75 * (P_NORMAL_PA / p_pa)
        k_m = 2.0 * d_o2 / d
        k_s = p.k0_m_s * np.exp(-p.Ea_J_mol / (R_J_PER_MOL_K * tp))
        k_eff = 1.0 / (1.0 / k_m + 1.0 / k_s)
        r_part = a_p * k_eff * c_o2  # kmol O2/s per particle
        # labile S release from the previous particle temperature (one-cell lag);
        # gas-phase S2 combustion takes priority over heterogeneous oxidation
        k_dec = p.A_dec_m2_s / d ** 2 * np.exp(-p.Ea_dec_J_mol / (R_J_PER_MOL_K * tp))
        dsr = (1.0 - s_rel) * (1.0 - np.exp(-k_dec * dt))
        s_rel += dsr
        s2_rel = (dsr * mdot_b * s_labile_kmolS2_per_kg).sum()
        s2_burn_o2 = min(2.0 * (s2_rel + s2_unburnt), max(o2, 0.0))
        s2_unburnt = s2_unburnt + s2_rel - 0.5 * s2_burn_o2
        o2_for_particles = max(o2 - s2_burn_o2, 0.0)
        cap = np.maximum(omega1 + omega2 - omega, 0.0) * m_p
        dom_part = np.minimum(r_part * dt, cap)
        cons = npart * dom_part  # kmol O2/s consumed in this cell, per bin
        tot_cons = cons.sum()
        avail = o2_for_particles * 0.95
        scale = min(1.0, avail / tot_cons) if tot_cons > 0 else 1.0
        dom_part = dom_part * scale
        cons = cons * scale
        in_s1 = np.minimum(omega + dom_part / m_p, omega1) - np.minimum(omega, omega1)
        frac_s1 = np.where(dom_part > 0, np.clip(in_s1 * m_p / np.maximum(dom_part, 1e-300), 0, 1), 1.0)
        dh_part = (frac_s1 * p.dH_stage1_J_per_kmolO2 + (1 - frac_s1) * p.dH_stage2_J_per_kmolO2) * dom_part
        src = -p.heat_retained_frac * dh_part / dt / a_p  # W/m2 retained by particle
        q_s2 = -p.dH_S2_J_per_kmolO2 * s2_burn_o2
        # implicit particle/gas energy coupling in this cell (linear in new T_gas)
        E = np.exp(-(h_conv + h_rad_lin) * a_p / (m_p * cp_eff) * dt)
        alpha = h_conv / (h_conv + h_rad_lin)
        beta = (q_rad_src + src) / (h_conv + h_rad_lin)
        mcp = mdot_b * cp_eff
        c1 = (mcp * (1 - E) * alpha).sum()
        c0 = (mcp * (1 - E) * (beta - tp)).sum()
        q_released = (-dh_part * npart).sum()
        q_rad_in = (npart * dt * a_p * p.emissivity_p * SIGMA_SB * p.view_factor * (t_wall ** 4 - tp ** 4)).sum()
        G = n_tot * cp_gas_molar
        Q = q_released + q_rad_in + q_s2 - q_wall_per_m * dz
        tg_new = (G * tg + Q - c0) / (G + c1)
        tp_new = (1 - E) * (alpha * tg_new + beta) + E * tp
        tg = max(tg_new, 300.0)
        omega += dom_part / m_p
        o2 = o2 - cons.sum() - s2_burn_o2
        o2_hetero += (cons * frac_s1).sum()
        o2_stage2 += (cons * (1 - frac_s1)).sum()
        o2_s2 += s2_burn_o2
        gas["O2"] = o2 + o2_unmixed
        gas["SO2"] = gas.get("SO2", 0.0) + (cons * frac_s1).sum() * (2.0 / 3.0) + s2_burn_o2
        tp = tp_new
        peak_tp = np.maximum(peak_tp, tp)
        if ic % every == 0 or ic == p.n_cells - 1:
            prof["z_m"].append(z)
            prof["T_gas_K"].append(tg)
            prof["pO2_atm"].append(x_o2)
            prof["u_gas_m_s"].append(u_g)
            prof["T_p_K"].append(tp.tolist())
            prof["X_stage1"].append((np.minimum(omega, omega1) / max(omega1, 1e-12)).tolist())

    x1 = np.minimum(omega, omega1) / max(omega1, 1e-12)
    over = np.maximum(omega - omega1, 0.0)
    o2_cons = o2_hetero + o2_stage2
    eta_shaft = (o2_cons + o2_s2) / o2_in if o2_in > 0 else 0.0
    o2 = o2 + o2_unmixed
    # dust elutriation into settler gas space / uptake
    a_up = math.pi * uptake_d ** 2 / 4
    n_tot = max(sum(gas.values()), 1e-12)
    u_up = n_tot * R_J_PER_KMOL_K * tg / p_pa / a_up
    vt_exit = np.array([terminal_velocity(di, p.rho_p, tg)[0] for di in d])
    p_el = 1.0 / (1.0 + (vt_exit / (p.dust_velocity_factor * u_up)) ** 4)
    dust_frac = float(p.dust_carryover * (w * p_el).sum())
    d50 = psd_um["D50"] * 1e-6
    return dict(
        ignition=dict(T_ign_D50_air_K=ignition_temperature(p, d50, 0.21),
                      T_ign_D50_shaft_K=ignition_temperature(p, d50, max(x_o2_in, 0.21)),
                      T_ign_100um_air_K=ignition_temperature(p, 100e-6, 0.21),
                      target_K="~960 K chalcopyrite (Sohn & Chaubal 1993); 673-1073 K concentrates (Jorgensen & Koh 2001)"),
        labile_S_released_frac=float((w * s_rel).sum()),
        bins_um=(d * 1e6).tolist(), mass_frac=w.tolist(), rosin_rammler=rr,
        residence_s=t_res.tolist(), peak_T_p_K=peak_tp.tolist(), exit_T_p_K=tp.tolist(),
        X_stage1_exit=x1.tolist(), overox_O2_per_kg=over.tolist(),
        mean_X_stage1=float((w * x1).sum()),
        underoxidised_mass_frac=float((w * (x1 < 0.98)).sum()),
        overoxidised_mass_frac=float((w * (over > 1e-9)).sum()),
        O2_in_kmolps=o2_in, O2_hetero_kmolps=o2_hetero, O2_stage2_kmolps=o2_stage2,
        O2_S2_kmolps=o2_s2, O2_exit_kmolps=max(o2, 0.0),
        eta_O2_shaft=eta_shaft, overox_share_of_hetero_O2=(o2_stage2 / o2_cons) if o2_cons > 0 else 0.0,
        S2_unburnt_kmolps=s2_unburnt, T_gas_exit_K=tg, u_uptake_m_s=u_up,
        dust_elutriation_prob=p_el.tolist(), dust_frac=dust_frac,
        profile=prof, params=p.to_dict(),
        status="closure (fitted demo kinetics)",
    )
