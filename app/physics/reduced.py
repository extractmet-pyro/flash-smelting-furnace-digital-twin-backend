"""Reduced-order discrete model shared by the state estimator and the MPC.

x = [M_matte (t), matte Cu fraction (-), M_slag (t), slag Fe3O4 fraction (-),
     slag SiO2 fraction (-), T_slag (K), theta_heat (-), theta_O2 (-)]
u = [dry feed (t/h), O2 stream (Nm3/h), process air (Nm3/h), flux (t/h),
     settler fuel (kg/h), recycle (t/h)]
d = [matte tap (t/h), slag tap (t/h)]

x(k+1) = f_d(x(k), u(k), d(k)):  CSTR mixing of produced matte/slag into the
bath inventories, and an energy balance dT/dt = R(T, u, theta)/C_bath where R
is the furnace energy residual of the first-principles steady model evaluated
at the imposed temperature (formation-enthalpy basis). theta_heat scales the
heat-loss coefficients; theta_O2 scales the effective oxygen supply (lumps
oxygen-flow meter bias and utilisation error). Both are slow random-walk
parameters for the estimator; they are NOT re-fitted every cycle.

y = h(x, u): lab matte Cu, lab slag Fe3O4 and SiO2, matte temperature, bath
level, off-gas SO2 (dry), off-gas O2 (dry), uptake exit temperature, and the
production (instantaneous) matte grade soft sensor.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from app.domain import units as U
from app.physics.steady_state import SteadyInput, solve_forward, InfeasibleError, _geom

X_NAMES = ["M_matte_t", "matte_Cu_frac", "M_slag_t", "slag_Fe3O4_frac", "slag_SiO2_frac", "T_slag_K",
           "theta_heat", "theta_O2"]
U_NAMES = ["dry_concentrate_tph", "oxygen_stream_Nm3h", "air_stream_Nm3h", "flux_tph",
           "settler_burner_fuel_kgph", "recycle_dry_tph"]
D_NAMES = ["matte_tap_tph", "slag_tap_tph"]
Y_NAMES = ["matte_Cu_wt", "slag_Fe3O4_wt", "slag_SiO2_wt", "T_matte_C", "bath_level_m", "SO2_dry_vol_pct",
           "O2_dry_vol_pct", "T_uptake_exit_C", "production_grade_wt", "slag_Fe_SiO2", "T_slag_C",
           "offgas_wet_Nm3h", "slag_Cu_wt"]
REFRACTORY_CAPACITY_FACTOR = 1.3  # hot-face refractory participation (demo)


class ReducedModel:
    def __init__(self, base: SteadyInput):
        self.base = copy.deepcopy(base)
        self.geom = _geom(base)
        self.cache: dict = {}
        self._memo: Dict[tuple, dict] = {}
        self.calls = 0

    def _input(self, u, theta_heat, theta_O2) -> SteadyInput:
        d = self.base.to_dict()
        for name, v in zip(U_NAMES, u):
            d[name] = float(v)
        d["oxygen_stream_Nm3h"] = float(u[1]) * theta_O2
        d["air_stream_Nm3h"] = float(u[2]) * theta_O2
        p = copy.deepcopy(d.get("params") or {})
        p["heat_loss_multiplier"] = theta_heat * p.get("heat_loss_multiplier", 1.0)
        d["params"] = p
        return SteadyInput(**d)

    def production(self, u, T_s, theta_heat, theta_O2) -> dict:
        key = (tuple(np.round(u, 4)), round(T_s, 3), round(theta_heat, 5), round(theta_O2, 5))
        if key in self._memo:
            return self._memo[key]
        self.calls += 1
        try:
            r = solve_forward(self._input(u, theta_heat, theta_O2), shaft_cache=self.cache, fixed_T_slag_K=T_s)
        except InfeasibleError as e:
            raise
        k = r["kpis"]
        so = r["streams_out"]
        out = dict(matte_kgps=so["matte"]["mass_kgps"], grade=k["matte_grade_Cu_wt"] / 100,
                   slag_kgps=so["slag"]["mass_kgps"], fe3o4=k["slag_Fe3O4_wt"] / 100, sio2=k["slag_SiO2_wt"] / 100,
                   R_W=r["balances"]["energy"]["furnace"]["residual_W"], T_m=U.c_to_k(k["T_matte_C"]),
                   so2=k["SO2_dry_vol_pct"], o2=k["O2_dry_vol_pct"], T_up=k["T_uptake_exit_C"],
                   rho_m=k["matte_density_kg_m3"], rho_s=k["slag_density_kg_m3"], fe_sio2=k["slag_Fe_SiO2_elemental"],
                   offgas=k["offgas_wet_Nm3h"], slag_cu=k["slag_Cu_total_wt"],
                   cp_m=600.0, cp_s=1100.0, status=r["status"])  # liquid matte/slag cp (J/kg/K), registry magnitude
        if len(self._memo) > 2000:
            self._memo.clear()
        self._memo[key] = out
        return out

    def f(self, x, u, d, dt_s) -> np.ndarray:
        M_m, g, M_s, wm, ws, T, th, to = x
        p = self.production(u, T, th, to)
        dt_h = dt_s / 3600.0
        m_prod = U.kgps_to_tph(p["matte_kgps"]) * dt_h
        s_prod = U.kgps_to_tph(p["slag_kgps"]) * dt_h
        m_tap = d[0] * dt_h
        s_tap = d[1] * dt_h
        M_m1 = max(M_m + m_prod - m_tap, 1.0)
        g1 = (g * (M_m - m_tap) + p["grade"] * m_prod) / max(M_m - m_tap + m_prod, 1.0)
        M_s1 = max(M_s + s_prod - s_tap, 1.0)
        wm1 = (wm * (M_s - s_tap) + p["fe3o4"] * s_prod) / max(M_s - s_tap + s_prod, 1.0)
        ws1 = (ws * (M_s - s_tap) + p["sio2"] * s_prod) / max(M_s - s_tap + s_prod, 1.0)
        C = REFRACTORY_CAPACITY_FACTOR * (M_m * 1000 * p["cp_m"] + M_s * 1000 * p["cp_s"])
        T1 = T + dt_s * p["R_W"] / max(C, 1e6)
        return np.array([M_m1, g1, M_s1, wm1, ws1, T1, th, to])

    def h(self, x, u) -> np.ndarray:
        M_m, g, M_s, wm, ws, T, th, to = x
        p = self.production(u, T, th, to)
        A = self.geom.hearth_area_m2
        level = M_m * 1000 / p["rho_m"] / A + M_s * 1000 / p["rho_s"] / A
        fe_sio2_bath = p["fe_sio2"] * (p["sio2"] / max(ws, 1e-6))  # Fe kept, SiO2 from bath
        return np.array([100 * g, 100 * wm, 100 * ws, U.k_to_c(p["T_m"]), level, p["so2"], p["o2"], p["T_up"],
                         100 * p["grade"], fe_sio2_bath, U.k_to_c(T), p["offgas"], p["slag_cu"]])

    def jacobians(self, x, u, d, dt_s, eps_x=None, eps_u=None):
        """Finite-difference A = df/dx, B = df/du, C = dh/dx, D = dh/du."""
        x = np.asarray(x, float); u = np.asarray(u, float)
        f0 = self.f(x, u, d, dt_s)
        h0 = self.h(x, u)
        ex = eps_x if eps_x is not None else np.array([1.0, 1e-4, 1.0, 1e-4, 1e-4, 0.5, 1e-3, 1e-3])
        eu = eps_u if eps_u is not None else np.maximum(np.abs(u) * 1e-3, np.array([0.05, 10, 10, 0.02, 1.0, 0.02]))
        nx, nu, ny = len(x), len(u), len(h0)
        A = np.zeros((nx, nx)); C = np.zeros((ny, nx))
        for i in range(nx):
            xp = x.copy(); xp[i] += ex[i]
            A[:, i] = (self.f(xp, u, d, dt_s) - f0) / ex[i]
            C[:, i] = (self.h(xp, u) - h0) / ex[i]
        B = np.zeros((nx, nu)); D = np.zeros((ny, nu))
        for j in range(nu):
            up = u.copy(); up[j] += eu[j]
            B[:, j] = (self.f(x, up, d, dt_s) - f0) / eu[j]
            D[:, j] = (self.h(x, up) - h0) / eu[j]
        return dict(A=A, B=B, C=C, D=D, f0=f0, h0=h0)


def x_from_snapshot(snap: dict, theta_heat=1.0, theta_O2=1.0) -> np.ndarray:
    return np.array([snap["matte_t"], snap["matte_Cu_wt"] / 100, snap["slag_t"], snap["slag_Fe3O4_wt"] / 100,
                     snap["slag_SiO2_wt"] / 100, U.c_to_k(snap["T_slag_C"]), theta_heat, theta_O2])


def u_from_input(inp: SteadyInput) -> np.ndarray:
    return np.array([getattr(inp, n) for n in U_NAMES], dtype=float)
