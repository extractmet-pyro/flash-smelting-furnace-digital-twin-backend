"""Settler: layer geometry, droplet settling/entrainment and tap hydraulics.

* Phase volumes from densities; layer heights from the configured hearth area
  (rectangular hearth, documented simplification).
* Matte droplets entering the slag layer follow a log-normal size distribution
  (d50, sigma_g: DEMO calibration parameters). Terminal velocity: Stokes with
  Schiller-Naumann drag correction when Re > 0.1 (small-Re assumption checked).
* A droplet of size d is recovered if v(d)*tau_eff >= h_slag where
  tau_eff = plug_factor * tau_slag (dead-zone/short-circuit factor). The mass
  fraction of droplets below the critical size reports to the slag as
  entrained (mechanical) matte. Coalescence is lumped into d50.
* Tap outflow through a tap-hole: Q = Cd*A*sqrt(2 g h_head), bounded by the
  inventory above the tap-hole (no drainage below the tap-hole elevation).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

import numpy as np
from scipy.special import erf

from app.domain.units import G_ACC


@dataclass
class SettlerParams:
    droplet_d50_um: float = 500.0     # settler-inlet population; CFD assumes 200-400 um (Jylha et al. 2020)
    droplet_sigma_g: float = 2.1      # tuned so entrained Cu is 0.2-0.5 wt% (research split); no direct data
    plug_factor: float = 0.6
    droplet_generation_frac: float = 1.0  # fraction of matte passing slag as droplets
    tap_cd: float = 0.6
    k_mag_per_s: float = 2.0e-4           # magnetite reduction rate constant (CSTR), DEMO
    k_cu2o_per_s: float = 2.0e-3          # Cu2O exchange relaxation (fast), DEMO
    h_matte_slag_W_m2K: float = 100.0     # interfacial heat transfer, DEMO

    def to_dict(self):
        return asdict(self)


def settling_velocity(d_m, drho, mu, rho_slag):
    v = max(drho, 0.0) * G_ACC * d_m ** 2 / (18.0 * mu)
    re = rho_slag * v * d_m / mu
    if re > 0.1:
        for _ in range(30):
            f = 1.0 + 0.15 * re ** 0.687
            v_new = max(drho, 0.0) * G_ACC * d_m ** 2 / (18.0 * mu * f)
            re = rho_slag * v_new * d_m / mu
            if abs(v_new - v) < 1e-12:
                break
            v = v_new
    return v, re


def entrainment(h_slag, tau_slag_s, rho_matte, rho_slag, mu_slag, p: SettlerParams):
    """Return mass fraction of matte droplets not recovered + diagnostics."""
    drho = rho_matte - rho_slag
    tau_eff = max(p.plug_factor * tau_slag_s, 1.0)
    v_req = h_slag / tau_eff
    # invert Stokes (with correction) for the critical diameter by bisection
    lo, hi = 1e-7, 5e-3
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        v, _ = settling_velocity(mid, drho, mu_slag, rho_slag)
        if v < v_req:
            lo = mid
        else:
            hi = mid
    d_crit = math.sqrt(lo * hi)
    z = math.log(d_crit / (p.droplet_d50_um * 1e-6)) / math.log(p.droplet_sigma_g)
    frac_unsettled = 0.5 * (1.0 + erf(z / math.sqrt(2.0)))
    v50, re50 = settling_velocity(p.droplet_d50_um * 1e-6, drho, mu_slag, rho_slag)
    sizes = np.geomspace(10, 3000, 40)
    vs = [settling_velocity(s * 1e-6, drho, mu_slag, rho_slag)[0] for s in sizes]
    return dict(d_crit_um=d_crit * 1e6, frac_unsettled=frac_unsettled * p.droplet_generation_frac,
                tau_eff_s=tau_eff, v_required_m_s=v_req, v_d50_m_s=v50, Re_d50=re50,
                stokes_valid_at_d50=re50 < 0.1,
                curve={"d_um": sizes.tolist(), "v_m_s": vs})


def layer_heights(m_matte_kg, m_slag_kg, rho_m, rho_s, hearth_area):
    hm = m_matte_kg / rho_m / hearth_area
    hs = m_slag_kg / rho_s / hearth_area
    return hm, hs


def tap_flow_kgps(rho, head_m, hole_d_m, cd=0.6):
    """Bernoulli tap-hole outflow; zero when the phase head above the hole <= 0.
    A smooth ramp below 2 cm avoids an infinite derivative at zero head."""
    if head_m <= 0:
        return 0.0
    a = math.pi * hole_d_m ** 2 / 4
    h = head_m if head_m > 0.02 else head_m * head_m / 0.02
    return cd * a * math.sqrt(2 * G_ACC * h) * rho
