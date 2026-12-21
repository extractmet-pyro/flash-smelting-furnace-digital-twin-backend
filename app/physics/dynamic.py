"""Dynamic multizone furnace model (hybrid ODE + algebraic closures).

Time bases
  * reaction shaft (sub-second particle kinetics) - quasi-steady closure
    evaluated once per supervisory step (app.physics.shaft via zone_a);
  * gas space / uptake (seconds) - algebraic (quasi-steady);
  * settler pools, refractory nodes (minutes-hours) - stiff ODEs integrated
    with scipy solve_ivp (BDF) between discrete tap events;
  * dust recycle bin and delay (hours) - conservative discrete update.

State vector y (all SI):
  matte pool kmol: Cu2S, FeS
  slag pool kmol : FeO, Fe3O4, SiO2, Al2O3, CaO, MgO, Cu2O, Cu2S_dis, Cu2S_ent, FeS_ent
  H_matte, H_slag (J, formation-enthalpy basis)
  refractory node temperatures (one node per lining layer) for hearth,
  matte walls, slag line, settler gas walls and settler roof
  cumulative outflows for balance checks: tapped species (12), SO2 released
  from the bath, cumulative energy in/out/loss (3)

Balances: d(m_i)/dt = inflow - outflow + reaction source + interzone transfer.
Inter-pool transfers carry enthalpy at the source-pool temperature and cancel
when pools are summed; tap events withdraw at pool composition and temperature.
Minor-element pools are passed through with instantaneous partition (no hold-up;
documented limitation). Contact areas are fixed at design levels.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from app.domain import units as U
from app.domain.geometry import REFRACTORY_LIBRARY
from app.domain.streams import Stream, zeros
from app.physics import thermo
from app.physics.energy import H_IN, CU_ELEMENT, CP_WATER, region_loss
from app.physics.equilibrium import (matte_activities, oxidic_cu2o_kmol, magnetite_equilibrium_kmol,
                                     sulfidic_cu_wt)
from app.physics.properties import (matte_density, slag_density, slag_viscosity, slag_liquidus_C,
                                    magnetite_solubility_wt, matte_liquidus_C)
from app.physics.settler import entrainment, tap_flow_kgps
from app.physics.steady_state import (SteadyInput, ModelParams, build_feeds, zone_a, solve_forward, _geom,
                                      GAS_IDX, COND_IDX, MINOR_IDX, MINOR_PARTITION, _apply, InfeasibleError,
                                      MODEL_VERSION)
from app.physics.stoichiometry import SP_INDEX as I, MW, A_MAT, SPECIES_IDS
from app.physics.thermo_data import ATOMIC_MASS, ELEMENTS, MINOR_POOLS, molar_mass
from app.physics.uptake import uptake_zone

MATTE = ["Cu2S", "FeS"]
SLAG = ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O", "Cu2S_dis", "Cu2S_ent", "FeS_ent"]
SLAG_CHEM = {"Cu2S_dis": "Cu2S", "Cu2S_ent": "Cu2S", "FeS_ent": "FeS"}
NODE_REGIONS = ["hearth", "matte_walls", "slag_line", "settler_gas_walls", "settler_roof"]
EL_IDX = {e: i for i, e in enumerate(ELEMENTS)}


def _lin_h(sid):
    """Liquid-branch enthalpy is exactly linear in T: h = A + B T (J/kmol)."""
    h1 = thermo.h(sid, 1400.0, "liq")
    h2 = thermo.h(sid, 1600.0, "liq")
    b = (h2 - h1) / 200.0
    return h1 - b * 1400.0, b


LIN = {s: _lin_h(SLAG_CHEM.get(s, s)) for s in MATTE + SLAG}
MW_POOL = {s: MW[I[SLAG_CHEM.get(s, s)]] for s in MATTE + SLAG}


@dataclass
class TapState:
    matte_open: bool = False
    slag_open: bool = False
    matte_tapped_this_event_kg: float = 0.0
    slag_tapped_this_event_kg: float = 0.0
    events: List[dict] = field(default_factory=list)


class DynamicFurnace:
    """High-fidelity (multizone) simulated plant. Per-session instance; no globals."""

    def __init__(self, inp: SteadyInput, dt_s: float = 60.0, seed: int = 0,
                 param_overrides: Optional[dict] = None, start_from_steady: bool = True,
                 tap_policy: Optional[dict] = None):
        self.inp = copy.deepcopy(inp)
        if param_overrides:
            d = copy.deepcopy(self.inp.params or {})
            for k, v in param_overrides.items():
                if isinstance(v, dict):
                    d.setdefault(k, {}).update(v)
                else:
                    d[k] = v
            self.inp.params = d
        self.P = ModelParams.from_dict(self.inp.params)
        self.geom = _geom(self.inp)
        self.dt = dt_s
        self.t = 0.0
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        self.shaft_cache: dict = {}
        self.tap = TapState()
        self.tap_block = {"matte": False, "slag": False}
        g = self.geom
        self.tap_policy = tap_policy or {
            "matte_high_m": g.matte_depth_m + 0.08, "matte_low_m": g.matte_depth_m - 0.10,
            "slag_high_m": g.matte_depth_m + g.slag_depth_m + 0.06,
            "slag_low_m": g.slag_taphole_m + 0.10,
        }
        self.diag: List[dict] = []
        self._build_index()
        self.ss0 = solve_forward(self.inp, shaft_cache=self.shaft_cache)
        self.y = self._initial_state(self.ss0)
        self.last = {}
        self.history: List[dict] = []
        self.dust_bin = {"inventory_kmol": zeros(), "delay": [zeros(), zeros()], "purged_kmol": zeros()}
        self.solver_stats = {"steps": 0, "rejected": 0, "nfev": 0, "failures": 0}
        self._refresh_algebraic()

    # ------------------------------------------------------------------ setup
    def _build_index(self):
        idx = {}
        k = 0
        for s in MATTE:
            idx["m:" + s] = k; k += 1
        for s in SLAG:
            idx["s:" + s] = k; k += 1
        idx["H_m"] = k; k += 1
        idx["H_s"] = k; k += 1
        self.node_map = {}
        for r in NODE_REGIONS:
            nl = len(self.geom.regions[r].layers)
            self.node_map[r] = list(range(k, k + nl))
            k += nl
        self.cum_tap = {}
        for s in MATTE:
            self.cum_tap["m:" + s] = k; k += 1
        for s in SLAG:
            self.cum_tap["s:" + s] = k; k += 1
        idx["cum_SO2"] = k; k += 1
        idx["E_in"] = k; k += 1
        idx["E_out"] = k; k += 1
        idx["E_loss"] = k; k += 1
        self.idx = idx
        self.ny = k
        areas = self.geom.region_areas()
        self.node_par = {}
        for r in NODE_REGIONS:
            reg = self.geom.regions[r]
            a = areas[r] * (1 - reg.cooled_fraction)
            C, R = [], []
            for L in reg.layers:
                lib = REFRACTORY_LIBRARY.get(L["material"], {"rho": 2500, "cp": 1000})
                C.append(lib["rho"] * lib["cp"] * L["thickness_m"] * a)
                R.append(L["thickness_m"] / L["k_W_mK"])
            self.node_par[r] = dict(area=a, area_cooled=areas[r] * reg.cooled_fraction, C=np.array(C),
                                    R=np.array(R), h_in=H_IN[reg.inner], h_out=reg.h_out_W_m2K,
                                    eps=reg.emissivity, inner=reg.inner)

    def _initial_state(self, ss):
        y = np.zeros(self.ny)
        g = self.geom
        k = ss["kpis"]
        mt = ss["streams_out"]["matte"]["species_kmolps"]
        sl = ss["streams_out"]["slag"]["species_kmolps"]
        rho_m, rho_s = k["matte_density_kg_m3"], k["slag_density_kg_m3"]
        M_m = rho_m * g.hearth_area_m2 * g.matte_depth_m
        M_s = rho_s * g.hearth_area_m2 * g.slag_depth_m
        mm = sum(mt.get(s, 0) * MW[I[s]] for s in MATTE)
        for s in MATTE:
            y[self.idx["m:" + s]] = mt.get(s, 0) * M_m / mm
        th = ss["thermochemistry"]
        sl_mass = sum(v * MW[I[s]] for s, v in sl.items() if s in ("FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO",
                                                                    "Cu2O", "Cu2S", "FeS"))
        f = M_s / sl_mass
        for s in ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O"]:
            y[self.idx["s:" + s]] = sl.get(s, 0) * f
        cu_ent_wt = k["slag_Cu_entrained_wt"]
        n_cu2s_ent = cu_ent_wt / 100 * M_s / (2 * ATOMIC_MASS["Cu"])
        y[self.idx["s:Cu2S_ent"]] = n_cu2s_ent
        y[self.idx["s:Cu2S_dis"]] = max(sl.get("Cu2S", 0) * f - n_cu2s_ent, 0.0)
        y[self.idx["s:FeS_ent"]] = sl.get("FeS", 0) * f
        T_m = U.c_to_k(k["T_matte_C"])
        T_s = U.c_to_k(k["T_slag_C"])
        y[self.idx["H_m"]] = self._H(y, "m", T_m)
        y[self.idx["H_s"]] = self._H(y, "s", T_s)
        for r in NODE_REGIONS:
            prof = ss["heat_losses"][r].get("interface_T_K", [])
            nodes = self.node_map[r]
            if len(prof) >= len(nodes) + 2:
                for j, ni in enumerate(nodes):
                    y[ni] = 0.5 * (prof[j + 1] + prof[j + 2])
            else:
                for ni in nodes:
                    y[ni] = 600.0
        return y

    # --------------------------------------------------------------- helpers
    def _pool(self, y, which):
        names = MATTE if which == "m" else SLAG
        return {s: max(y[self.idx[f"{which}:{s}"]], 0.0) for s in names}

    def _H(self, y, which, T):
        pool = self._pool(y, which)
        return sum(n * (LIN[s][0] + LIN[s][1] * T) for s, n in pool.items())

    def _T(self, y, which):
        pool = self._pool(y, which)
        A = sum(n * LIN[s][0] for s, n in pool.items())
        B = sum(n * LIN[s][1] for s, n in pool.items())
        return (y[self.idx["H_" + which]] - A) / max(B, 1e-9)

    def _mass(self, y, which):
        return sum(n * MW_POOL[s] for s, n in self._pool(y, which).items())

    def _levels(self, y, T_m, T_s):
        mm = self._mass(y, "m")
        ms = self._mass(y, "s")
        cu = self._pool(y, "m")["Cu2S"] * 2 * ATOMIC_MASS["Cu"]
        grade = 100 * cu / max(mm, 1e-9)
        rho_m, _ = matte_density(grade, T_m)
        pool_s = self._pool(y, "s")
        feo_t = 100 * (pool_s["FeO"] * MW[I["FeO"]] + pool_s["Fe3O4"] * 3 * MW[I["FeO"]]) / max(ms, 1e-9)
        rho_s, _ = slag_density(feo_t, T_s)
        A = self.geom.hearth_area_m2
        return mm / rho_m / A, ms / rho_s / A, rho_m, rho_s, grade

    # ----------------------------------------------------- algebraic zones
    def _refresh_algebraic(self):
        """Per-step quasi-steady zones: shaft (zone A energy), gas space inputs,
        closure targets (Cu2O, magnetite, sulfidic Cu), entrainment, liquidus."""
        y = self.y
        P = self.P
        T_m = self._T(y, "m")
        T_s = self._T(y, "s")
        T_g = T_s + P.dT_gas_above_slag_K
        fb = build_feeds(self.inp, self._recycle_vec())
        F = fb["feeds"]
        zA = zone_a(self.inp, P, self.geom, fb, T_g, self.shaft_cache)
        # shaft zone energy: products (condensed to settler + dust + gas) leave at T_A
        H_in_A = sum(F[k].enthalpy_W() for k in ("concentrate", "flux", "recycle", "oxygen", "process_air",
                                                  "distribution_air", "shaft_fuel"))
        areas = self.geom.region_areas()
        amb = U.c_to_k(self.geom.ambient_C)
        tw = U.c_to_k(self.geom.cooling_water_in_C)

        def q_shaft(ta):
            return sum(region_loss(self.geom.regions[r], areas[r], ta, amb, tw,
                                   loss_multiplier=P.heat_loss_multiplier)["q_total_W"] for r in ("shaft_wall", "shaft_roof"))

        cond = zA["to_settler_cond"]
        dust = zA["dust_n"]
        gas = zA["gasA"]

        q_sh_fixed = q_shaft(T_g)

        def resid(ta):
            return (H_in_A - Stream("c", cond, ta, "liq").enthalpy_W() - Stream("d", dust, ta, "auto").enthalpy_W()
                    - Stream("g", gas, ta, "auto").enthalpy_W() - q_sh_fixed)
        try:
            T_A = brentq(resid, 900.0, 2600.0, xtol=0.01)
        except ValueError:
            T_A = T_g
        Q_shaft = q_sh_fixed
        # NOTE: shaft wall losses evaluated at the shaft gas temperature (same closure as steady state)
        # settler-zone gas space inputs
        burner = F["settler_burner"].n
        nB = gas + burner
        nB = _apply(nB, {"R14": nB[I["CH4"]]})
        s2b = min(nB[I["S2"]], max(nB[I["O2"]], 0) / 2.0)
        nB = _apply(nB, {"R5": s2b})
        o2_res = max(nB[I["O2"]], 0.0)
        r6b = P.eta_settler_O2 * o2_res / 3.0  # extent of R6 at the bath surface
        # pass-through minors
        minors_settler = {m: cond[I[m]] for m in MINOR_POOLS}
        # closure targets
        pm = self._pool(y, "m")
        ps = self._pool(y, "s")
        mact = matte_activities(pm["Cu2S"], pm["FeS"], T_m, P.eq)
        slag_chem = {s: ps[s] for s in ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O"]}
        n_eq_cu2o, _ = oxidic_cu2o_kmol(slag_chem, mact, T_s, P.eq)
        gas_tot = nB[GAS_IDX].sum()
        p_so2 = nB[I["SO2"]] / max(gas_tot, 1e-12)
        n_eq_mag, _ = magnetite_equilibrium_kmol(slag_chem, mact, p_so2, T_s, P.eq)
        h_m, h_s, rho_m, rho_s, grade = self._levels(y, T_m, T_s)
        ms = self._mass(y, "s")
        n_dis_target = sulfidic_cu_wt(grade, P.eq) / 100 * ms / (2 * ATOMIC_MASS["Cu"])
        slag_rate = sum(cond[I[s]] * MW[I[s]] for s in ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O"])
        tau_s = ms / max(slag_rate, 1e-9)
        sio2 = 100 * ps["SiO2"] * MW[I["SiO2"]] / max(ms, 1e-9)
        fe = (ps["FeO"] + 3 * ps["Fe3O4"]) * ATOMIC_MASS["Fe"]
        fe_sio2 = fe / max(ps["SiO2"] * MW[I["SiO2"]], 1e-9)
        fe3o4_wt = 100 * ps["Fe3O4"] * MW[I["Fe3O4"]] / max(ms, 1e-9)
        sat, _ = magnetite_solubility_wt(T_s, fe_sio2)
        solids_vol = max(fe3o4_wt - sat, 0) / 100 * rho_s / 5100.0
        mu_s, _ = slag_viscosity(sio2, T_s, solids_vol)
        ent = entrainment(max(h_s, 0.05), tau_s, rho_m, rho_s, mu_s, P.settler)
        oth = 100 * (ps["CaO"] * MW[I["CaO"]] + ps["MgO"] * MW[I["MgO"]] + ps["Al2O3"] * MW[I["Al2O3"]]) / max(ms, 1e-9)
        tliq_s, _ = slag_liquidus_C(fe_sio2, fe3o4_wt, oth)
        self.alg = dict(fb=fb, F=F, zA=zA, T_A=T_A, Q_shaft=Q_shaft, gas_after_burner=nB, r6b=r6b,
                        n_eq_cu2o=n_eq_cu2o, n_eq_mag=n_eq_mag, n_dis_target=n_dis_target,
                        entr=ent["frac_unsettled"], ent_diag=ent, tau_s=tau_s, T_liq_slag=U.c_to_k(tliq_s),
                        minors_settler=minors_settler, mu_s=mu_s)
        # precompute inflow vectors and their enthalpy (constant over the step)
        e = self.alg["entr"]
        infl_m = {"Cu2S": cond[I["Cu2S"]] * (1 - e), "FeS": cond[I["FeS"]] * (1 - e)}
        infl_s = {s: cond[I[s]] for s in ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O"]}
        infl_s["Cu2S_ent"] = cond[I["Cu2S"]] * e
        infl_s["FeS_ent"] = cond[I["FeS"]] * e
        infl_s["Cu2S_dis"] = 0.0
        self.alg["infl_m"] = infl_m
        self.alg["infl_s"] = infl_s
        # all condensed shaft products enter through the slag layer at T_A; matte droplets
        # then pass to the matte pool carrying enthalpy at the slag temperature (in the RHS)
        self.alg["Hin_cond"] = (sum(n * thermo.h(SLAG_CHEM.get(s, s), T_A, "liq") for s, n in infl_m.items())
                                + sum(n * thermo.h(SLAG_CHEM.get(s, s), T_A, "liq") for s, n in infl_s.items()))
        self.alg["H_gas_in"] = Stream("g", gas, T_A, "auto").enthalpy_W() + F["settler_burner"].enthalpy_W()

    # ------------------------------------------------------------------ ODE
    def _rhs(self, t, y, taps):
        P = self.P
        A = self.alg
        dy = np.zeros_like(y)
        T_m = self._T(y, "m")
        T_s = self._T(y, "s")
        T_g = T_s + P.dT_gas_above_slag_K
        pm = self._pool(y, "m")
        ps = self._pool(y, "s")
        h_m, h_s, rho_m, rho_s, grade = self._levels(y, T_m, T_s)
        sp = P.settler
        # --- reactions / transfers (kmol/s of extent) ---
        r9 = sp.k_cu2o_per_s * (ps["Cu2O"] - A["n_eq_cu2o"])
        if r9 > 0 and pm["FeS"] < 1e-6:
            r9 = 0.0
        if r9 < 0 and pm["Cu2S"] < 1e-6:
            r9 = 0.0
        r10 = sp.k_mag_per_s * (ps["Fe3O4"] - A["n_eq_mag"]) / 3.0
        if pm["FeS"] < 1e-6 and r10 > 0:
            r10 = 0.0
        r6b = A["r6b"] if pm["FeS"] > 1e-6 else 0.0
        rd = sp.k_cu2o_per_s * (A["n_dis_target"] - ps["Cu2S_dis"])
        if rd > 0 and pm["Cu2S"] < 1e-6:
            rd = 0.0
        # --- taps (kg/s) ---
        mq = sq = 0.0
        if taps.get("matte"):
            head = (h_m - self.geom.matte_taphole_m) + rho_s / rho_m * h_s
            if h_m > self.geom.matte_taphole_m:
                mq = tap_flow_kgps(rho_m, head, self.geom.matte_taphole_diameter_m, sp.tap_cd)
        if taps.get("slag"):
            head = (h_m + h_s) - self.geom.slag_taphole_m
            sq = tap_flow_kgps(rho_s, head, self.geom.slag_taphole_diameter_m, sp.tap_cd) if h_m < self.geom.slag_taphole_m else 0.0
        mm = self._mass(y, "m")
        ms = self._mass(y, "s")
        fm = mq / max(mm, 1e-9)
        fs = sq / max(ms, 1e-9)
        # --- species balances ---
        dm = {s: A["infl_m"][s] - fm * pm[s] for s in MATTE}
        ds = {s: A["infl_s"][s] - fs * ps[s] for s in SLAG}
        # R9: Cu2O(s) + FeS(m) -> Cu2S(m) + FeO(s)
        ds["Cu2O"] -= r9; dm["FeS"] -= r9; dm["Cu2S"] += r9; ds["FeO"] += r9
        # R10: 3Fe3O4(s) + FeS(m) -> 10FeO(s) + SO2(g)
        ds["Fe3O4"] -= 3 * r10; dm["FeS"] -= r10; ds["FeO"] += 10 * r10
        # R6 at bath surface: 2FeS(m) + 3O2(g) -> 2FeO(s) + 2SO2(g)
        dm["FeS"] -= 2 * r6b; ds["FeO"] += 2 * r6b
        # sulfidic dissolution: Cu2S(m) <-> Cu2S_dis(s)
        dm["Cu2S"] -= rd; ds["Cu2S_dis"] += rd
        so2_rate = r10 + 2 * r6b
        for s in MATTE:
            dy[self.idx["m:" + s]] = dm[s]
            dy[self.cum_tap["m:" + s]] = fm * pm[s]
        for s in SLAG:
            dy[self.idx["s:" + s]] = ds[s]
            dy[self.cum_tap["s:" + s]] = fs * ps[s]
        dy[self.idx["cum_SO2"]] = so2_rate
        # --- energy ---
        hm = {s: LIN[s][0] + LIN[s][1] * T_m for s in MATTE}
        hs = {s: LIN[s][0] + LIN[s][1] * T_s for s in SLAG}
        hs_pass = {s: LIN[s][0] + LIN[s][1] * T_s for s in MATTE}
        h_so2 = thermo.h("SO2", T_s)
        h_o2g = thermo.h("O2", T_g)
        # transfers matte -> slag reaction locus at T_m; products to matte at T_s
        e_m_out = (r9 + r10 + 2 * r6b) * hm["FeS"] + rd * hm["Cu2S"]
        e_r9_cu2s_back = r9 * hs["Cu2S_dis"]  # Cu2S formed in slag moves to matte at T_s
        # gas space: settler gas leaves at T_g; exchange with bath surface; wall losses via nodes
        gas_out = A["gas_after_burner"].copy()
        gas_out[I["O2"]] -= 3 * r6b
        gas_out[I["SO2"]] += so2_rate
        H_gas_out = Stream("g", gas_out, T_g, "auto").enthalpy_W()
        # gas-wall regions (inner flux to node 1)
        q_in = {}
        q_loss_amb = 0.0
        q_cool = 0.0
        amb = U.c_to_k(self.geom.ambient_C)
        T_inner = {"matte": T_m, "slag": T_s, "gas_settler": T_g}
        for r in NODE_REGIONS:
            par = self.node_par[r]
            nodes = self.node_map[r]
            Tn = y[nodes]
            R = par["R"]
            Ti = T_inner[par["inner"]]
            q0 = (Ti - Tn[0]) / (1.0 / par["h_in"] + R[0] / 2) * par["area"] * P.heat_loss_multiplier
            flows = [q0]
            for j in range(len(nodes) - 1):
                flows.append((Tn[j] - Tn[j + 1]) / (R[j] / 2 + R[j + 1] / 2) * par["area"] * P.heat_loss_multiplier)
            h_eff = par["h_out"] + 4 * par["eps"] * U.SIGMA_SB * ((Tn[-1] + amb) / 2) ** 3
            q_out = (Tn[-1] - amb) / (R[-1] / 2 + 1.0 / h_eff) * par["area"] * P.heat_loss_multiplier
            flows.append(q_out)
            for j, ni in enumerate(nodes):
                dy[ni] = (flows[j] - flows[j + 1]) / par["C"][j]
            q_in[r] = q0
            q_loss_amb += q_out
            # cooled part (quasi-steady copper elements)
            if par["area_cooled"] > 0:
                t_w = U.c_to_k(self.geom.cooling_water_in_C) + 5.0
                reg = self.geom.regions[r]
                t_rem = reg.layers[0]["thickness_m"] * CU_ELEMENT["remnant_frac"]
                r_rest = t_rem / reg.layers[0]["k_W_mK"] + CU_ELEMENT["t_cu_m"] / CU_ELEMENT["k_cu"] + 1 / CU_ELEMENT["h_water"]
                if par["inner"] == "slag" and Ti > A["T_liq_slag"]:
                    qf = par["h_in"] * (Ti - A["T_liq_slag"])
                    acc = CU_ELEMENT["k_accretion"] * ((A["T_liq_slag"] - t_w) / qf - r_rest)
                    qflux = qf if acc > 0 else (Ti - t_w) / (1 / par["h_in"] + r_rest)
                else:
                    qflux = (Ti - t_w) / (1 / par["h_in"] + r_rest)
                qc = qflux * par["area_cooled"] * P.heat_loss_multiplier
                q_in[r] += qc
                q_cool += qc
        q_gas_walls = q_in["settler_gas_walls"] + q_in["settler_roof"]
        Q_gs = (A["H_gas_in"] + so2_rate * h_so2 - 3 * r6b * h_o2g - H_gas_out - q_gas_walls)
        Q_sm = sp.h_matte_slag_W_m2K * self.geom.hearth_area_m2 * (T_s - T_m)
        q_matte_walls = q_in["hearth"] + q_in["matte_walls"]
        q_slag_walls = q_in["slag_line"]
        Hin_m = sum(A["infl_m"][s] * hs_pass[s] for s in MATTE)
        dHm = (Hin_m - fm * self._H(y, "m", T_m) + Q_sm - q_matte_walls
               - e_m_out + e_r9_cu2s_back)
        dHs = (A["Hin_cond"] - Hin_m - fs * self._H(y, "s", T_s) - Q_sm - q_slag_walls + Q_gs
               + e_m_out - e_r9_cu2s_back + 3 * r6b * h_o2g - so2_rate * h_so2)
        dy[self.idx["H_m"]] = dHm
        dy[self.idx["H_s"]] = dHs
        # cumulative energy across the pools+refractory boundary
        dy[self.idx["E_in"]] = (A["Hin_cond"] + Q_gs + q_gas_walls
                                + 3 * r6b * h_o2g - so2_rate * h_so2)
        dy[self.idx["E_out"]] = fm * self._H(y, "m", T_m) + fs * self._H(y, "s", T_s)
        dy[self.idx["E_loss"]] = q_loss_amb + q_cool
        self._last_rates = dict(r9=r9, r10=r10, r6b=r6b, rd=rd, matte_tap_kgps=mq, slag_tap_kgps=sq,
                                Q_gs_W=Q_gs, Q_sm_W=Q_sm, q_cool_W=q_cool, q_amb_W=q_loss_amb,
                                q_gas_walls_W=q_gas_walls, so2_rate=so2_rate, T_m=T_m, T_s=T_s, T_g=T_g,
                                h_m=h_m, h_s=h_s, grade=grade, gas_out=gas_out)
        return dy

    # ----------------------------------------------------------- tap logic
    def _decide_taps(self):
        T_m = self._T(self.y, "m")
        T_s = self._T(self.y, "s")
        h_m, h_s, *_ = self._levels(self.y, T_m, T_s)
        pol = self.tap_policy
        ev = []
        if self.tap_block.get("matte") and self.tap.matte_open:
            self.tap.matte_open = False
            ev.append({"t_s": self.t, "event": "matte_tap_close", "h_matte_m": h_m, "reason": "tapping blocked",
                       "tapped_t": self.tap.matte_tapped_this_event_kg / 1000})
        if self.tap_block.get("slag") and self.tap.slag_open:
            self.tap.slag_open = False
            ev.append({"t_s": self.t, "event": "slag_tap_close", "reason": "tapping blocked",
                       "tapped_t": self.tap.slag_tapped_this_event_kg / 1000})
        if not self.tap.matte_open and not self.tap_block.get("matte") and h_m > pol["matte_high_m"]:
            self.tap.matte_open = True; self.tap.matte_tapped_this_event_kg = 0.0
            ev.append({"t_s": self.t, "event": "matte_tap_open", "h_matte_m": h_m})
        elif self.tap.matte_open and h_m < pol["matte_low_m"]:
            self.tap.matte_open = False
            ladle = self.tap.matte_tapped_this_event_kg
            ev.append({"t_s": self.t, "event": "matte_tap_close", "h_matte_m": h_m, "tapped_t": ladle / 1000,
                       "weighed_t": ladle / 1000 * (1 + self.rng.normal(0, 0.01))})
        top = h_m + h_s
        if not self.tap.slag_open and not self.tap_block.get("slag") and top > pol["slag_high_m"]:
            self.tap.slag_open = True; self.tap.slag_tapped_this_event_kg = 0.0
            ev.append({"t_s": self.t, "event": "slag_tap_open", "bath_top_m": top})
        elif self.tap.slag_open and top < pol["slag_low_m"]:
            self.tap.slag_open = False
            ev.append({"t_s": self.t, "event": "slag_tap_close", "bath_top_m": top,
                       "tapped_t": self.tap.slag_tapped_this_event_kg / 1000})
        if h_m > self.geom.slag_taphole_m - 0.05:
            ev.append({"t_s": self.t, "event": "ALARM matte level near slag tap-hole", "h_matte_m": h_m})
        self.tap.events += ev
        return ev

    def set_param(self, field: str, value):
        """Change a (true-plant) model parameter at runtime, e.g. heat_loss_multiplier."""
        d = copy.deepcopy(self.inp.params or {})
        d[field] = value
        self.inp.params = d
        self.P = ModelParams.from_dict(d)
        self.shaft_cache.clear()

    def _recycle_vec(self):
        if self.inp.recycle_mode != "closed_loop":
            return None
        # draw recycle at configured rate from the dust bin inventory (bounded by inventory)
        inv = self.dust_bin["inventory_kmol"]
        mass = float(MW @ inv)
        rate_kgps = U.tph_to_kgps(self.inp.recycle_dry_tph)
        if mass <= 1e-9:
            return zeros()
        frac = min(rate_kgps * self.dt / mass, 1.0)
        return inv * frac / self.dt

    # ------------------------------------------------------------------ step
    def step(self, dt_s: Optional[float] = None) -> dict:
        dt = dt_s or self.dt
        t_wall0 = time.perf_counter()
        self._refresh_algebraic()
        events = self._decide_taps()
        y0 = self.y.copy()
        taps = {"matte": self.tap.matte_open, "slag": self.tap.slag_open}
        try:
            sol = solve_ivp(lambda t, y: self._rhs(t, y, taps), (0.0, dt), y0, method="BDF",
                            rtol=1e-6, atol=self._atol(), max_step=dt, first_step=min(5.0, dt))
            ok = sol.success
        except Exception as exc:  # pragma: no cover
            ok = False
            sol = None
        if not ok:
            self.solver_stats["failures"] += 1
            # retry with smaller steps (reported)
            sol = solve_ivp(lambda t, y: self._rhs(t, y, taps), (0.0, dt), y0, method="Radau",
                            rtol=1e-6, atol=self._atol(), max_step=dt / 10)
            self.solver_stats["rejected"] += 1
            if not sol.success:
                raise RuntimeError(f"dynamic integration failed at t={self.t}: {sol.message}")
        y1 = sol.y[:, -1]
        neg = {k: float(y1[v]) for k, v in self.idx.items() if (k.startswith("m:") or k.startswith("s:")) and y1[v] < -1e-6}
        if neg:
            raise RuntimeError(f"negative inventory beyond tolerance: {neg}")
        self.solver_stats["steps"] += 1
        self.solver_stats["nfev"] += int(sol.nfev)
        # tapped mass in this step
        mt = sum((y1[self.cum_tap["m:" + s]] - y0[self.cum_tap["m:" + s]]) * MW_POOL[s] for s in MATTE)
        st = sum((y1[self.cum_tap["s:" + s]] - y0[self.cum_tap["s:" + s]]) * MW_POOL[s] for s in SLAG)
        self.tap.matte_tapped_this_event_kg += mt
        self.tap.slag_tapped_this_event_kg += st
        self.y = y1
        self.t += dt
        self._rhs(0.0, self.y, taps)
        rates = self._last_rates
        # algebraic outputs: furnace gas, uptake, dust bin
        A = self.alg
        gas_furn = Stream("furnace gas", rates["gas_out"], rates["T_g"], "auto", "gas")
        for m in MINOR_POOLS:
            fmt, fsl, fd, fg = MINOR_PARTITION[m]
            den = fmt + fsl + fg
            gas_furn.n[I[m]] = A["minors_settler"][m] * (fg / den if den > 0 else 0.0)
        dust = Stream("dust", A["zA"]["dust_n"], A["T_A"], "auto")
        UZ = uptake_zone(gas_furn, dust, A["F"]["leakage_air"], self.geom, self.P)
        self._update_dust_bin(UZ["dust"].n, dt)
        bal = self._interval_balance(y0, y1, dt)
        rec = self.snapshot(UZ, rates, bal, events, sol, time.perf_counter() - t_wall0)
        self.history.append(rec)
        if len(self.history) > 5000:
            self.history = self.history[-5000:]
        return rec

    def _atol(self):
        a = np.full(self.ny, 1e-6)
        a[self.idx["H_m"]] = 1e3
        a[self.idx["H_s"]] = 1e3
        for r in NODE_REGIONS:
            a[self.node_map[r]] = 1e-3
        for k in ("E_in", "E_out", "E_loss"):
            a[self.idx[k]] = 1e3
        return a

    def _update_dust_bin(self, dust_kmolps, dt):
        """Conservative dust handling: ESP catch -> two-stage transport delay ->
        recycle bin; purge fraction leaves the boundary."""
        b = self.dust_bin
        caught = dust_kmolps * dt
        purge = caught * self.inp.purge_frac
        b["purged_kmol"] = b["purged_kmol"] + purge
        tau = 1800.0
        stage_in = caught - purge
        out0 = b["delay"][0] * min(dt / tau, 1.0)
        b["delay"][0] = b["delay"][0] + stage_in - out0
        out1 = b["delay"][1] * min(dt / tau, 1.0)
        b["delay"][1] = b["delay"][1] + out0 - out1
        b["inventory_kmol"] = b["inventory_kmol"] + out1
        rec = self._recycle_vec()
        if rec is not None:
            b["inventory_kmol"] = np.maximum(b["inventory_kmol"] - rec * dt, 0.0)

    def _interval_balance(self, y0, y1, dt):
        """Element and energy residual over the integrated interval (furnace pools)."""
        A = self.alg
        cond = A["zA"]["to_settler_cond"]
        r = self._last_rates
        inv0 = self._element_inventory(y0)
        inv1 = self._element_inventory(y1)
        # inflow of chemical species (excluding pass-through minors)
        infl = zeros()
        for i in COND_IDX:
            infl[i] = cond[i]
        e_in = A_MAT @ infl * dt
        tapped = zeros()
        for s in MATTE:
            tapped[I[s]] += y1[self.cum_tap["m:" + s]] - y0[self.cum_tap["m:" + s]]
        for s in SLAG:
            tapped[I[SLAG_CHEM.get(s, s)]] += y1[self.cum_tap["s:" + s]] - y0[self.cum_tap["s:" + s]]
        so2 = y1[self.idx["cum_SO2"]] - y0[self.idx["cum_SO2"]]
        # O2 consumed from gas by R6b (constant over step) enters the bath
        o2_in = 3 * A["r6b"] * dt
        gasx = zeros(); gasx[I["SO2"]] = so2
        o2v = zeros(); o2v[I["O2"]] = o2_in
        e_out = A_MAT @ (tapped + gasx)
        e_in = e_in + A_MAT @ o2v
        res = {}
        for e, i in EL_IDX.items():
            scale = max(abs(e_in[i]), abs(e_out[i]), abs(inv1[i] - inv0[i]), 1e-9) * ATOMIC_MASS[e]
            rr = (inv1[i] - inv0[i] - e_in[i] + e_out[i]) * ATOMIC_MASS[e]
            if abs(e_in[i]) + abs(e_out[i]) + abs(inv1[i]) > 1e-12:
                res[e] = dict(residual_kg=rr, residual_pct=100 * rr / max(scale, 1e-9))
        # energy: d(Hm+Hs+sum C T_nodes) = E_in - E_out - E_loss
        U0 = y0[self.idx["H_m"]] + y0[self.idx["H_s"]] + sum((self.node_par[rg]["C"] * y0[self.node_map[rg]]).sum() for rg in NODE_REGIONS)
        U1 = y1[self.idx["H_m"]] + y1[self.idx["H_s"]] + sum((self.node_par[rg]["C"] * y1[self.node_map[rg]]).sum() for rg in NODE_REGIONS)
        dE_in = y1[self.idx["E_in"]] - y0[self.idx["E_in"]]
        dE_out = y1[self.idx["E_out"]] - y0[self.idx["E_out"]]
        dE_loss = y1[self.idx["E_loss"]] - y0[self.idx["E_loss"]]
        # gas O2 in and SO2 out enthalpy terms are internal to E_in via Q_gs bookkeeping
        e_res = (U1 - U0) - (dE_in - dE_out - dE_loss)
        gross = abs(dE_in) + abs(dE_out) + abs(dE_loss) + 1.0
        return dict(elements=res, energy_residual_J=e_res, energy_residual_pct=100 * e_res / gross,
                    max_element_residual_pct=max((abs(v["residual_pct"]) for v in res.values()), default=0.0))

    def _element_inventory(self, y):
        v = zeros()
        for s in MATTE:
            v[I[s]] += y[self.idx["m:" + s]]
        for s in SLAG:
            v[I[SLAG_CHEM.get(s, s)]] += y[self.idx["s:" + s]]
        return A_MAT @ v

    # ------------------------------------------------------------ outputs
    def snapshot(self, UZ=None, rates=None, bal=None, events=None, sol=None, wall=None) -> dict:
        y = self.y
        r = rates or self._last_rates
        T_m, T_s = r["T_m"], r["T_s"]
        pm = self._pool(y, "m"); ps = self._pool(y, "s")
        mm = self._mass(y, "m"); ms = self._mass(y, "s")
        cu_m = pm["Cu2S"] * 2 * ATOMIC_MASS["Cu"]
        fe_m = pm["FeS"] * ATOMIC_MASS["Fe"]
        cu_s = (ps["Cu2O"] * 2 + ps["Cu2S_dis"] * 2 + ps["Cu2S_ent"] * 2) * ATOMIC_MASS["Cu"]
        fe_s = (ps["FeO"] + 3 * ps["Fe3O4"] + ps["FeS_ent"]) * ATOMIC_MASS["Fe"]
        sio2 = ps["SiO2"] * MW[I["SiO2"]]
        gas = UZ["gas"].gas_analysis() if UZ else {}
        nodes = {rg: (self.y[self.node_map[rg]]).tolist() for rg in NODE_REGIONS}
        cu2s_wt = 100 * pm["Cu2S"] * MW[I["Cu2S"]] / max(mm, 1e-9)
        tl_m, _ = matte_liquidus_C(cu2s_wt)
        rec = dict(
            t_s=self.t, t_h=self.t / 3600.0,
            matte_t=mm / 1000, slag_t=ms / 1000, h_matte_m=r["h_m"], h_slag_m=r["h_s"],
            bath_level_m=r["h_m"] + r["h_s"], matte_Cu_wt=100 * cu_m / max(mm, 1e-9),
            matte_Fe_wt=100 * fe_m / max(mm, 1e-9),
            slag_Cu_wt=100 * cu_s / max(ms, 1e-9),
            slag_Cu_entrained_wt=100 * ps["Cu2S_ent"] * 2 * ATOMIC_MASS["Cu"] / max(ms, 1e-9),
            slag_Fe3O4_wt=100 * ps["Fe3O4"] * MW[I["Fe3O4"]] / max(ms, 1e-9),
            slag_SiO2_wt=100 * sio2 / max(ms, 1e-9), slag_Fe_SiO2=fe_s / max(sio2, 1e-9),
            T_matte_C=U.k_to_c(T_m), T_slag_C=U.k_to_c(T_s), T_gas_settler_C=U.k_to_c(r["T_g"]),
            T_shaft_exit_C=U.k_to_c(self.alg["T_A"]), matte_liquidus_C=tl_m,
            slag_liquidus_C=U.k_to_c(self.alg["T_liq_slag"]),
            slag_superheat_K=T_s - self.alg["T_liq_slag"], matte_superheat_K=U.k_to_c(T_m) - tl_m,
            T_uptake_exit_C=U.k_to_c(UZ["T_exit_K"]) if UZ else None,
            SO2_dry_vol_pct=gas.get("vol_pct_dry", {}).get("SO2"), O2_dry_vol_pct=gas.get("vol_pct_dry", {}).get("O2", 0.0),
            offgas_wet_Nm3h=gas.get("wet_Nm3h"), offgas_actual_m3s=gas.get("actual_m3s"),
            matte_tap_tph=U.kgps_to_tph(r["matte_tap_kgps"]), slag_tap_tph=U.kgps_to_tph(r["slag_tap_kgps"]),
            matte_tap_open=self.tap.matte_open, slag_tap_open=self.tap.slag_open,
            Q_gas_to_bath_MW=r["Q_gs_W"] / 1e6, Q_cooling_MW=r["q_cool_W"] / 1e6, Q_shell_MW=r["q_amb_W"] / 1e6,
            Q_shaft_MW=self.alg["Q_shaft"] / 1e6, Q_uptake_MW=UZ["Q_loss_W"] / 1e6 if UZ else None,
            whb_recoverable_MW=UZ["whb_recoverable_W"] / 1e6 if UZ else None,
            r_magnetite_kmolps=r["r10"], r_cu2o_kmolps=r["r9"], entrainment_frac=self.alg["entr"],
            slag_viscosity_Pa_s=self.alg["mu_s"], slag_residence_h=self.alg["tau_s"] / 3600,
            dust_tph=U.kgps_to_tph(float(MW @ UZ["dust"].n)) if UZ else None,
            dust_bin_t=float(MW @ self.dust_bin["inventory_kmol"]) / 1000,
            dust_in_transit_t=float(MW @ (self.dust_bin["delay"][0] + self.dust_bin["delay"][1])) / 1000,
            shaft_eta_O2=self.alg["zA"]["shaft"]["eta_O2_shaft"],
            refractory_nodes_K=nodes,
            inputs=dict(dry_feed_tph=self.inp.dry_concentrate_tph, oxygen_Nm3h=self.inp.oxygen_stream_Nm3h,
                        air_Nm3h=self.inp.air_stream_Nm3h, flux_tph=self.inp.flux_tph,
                        fuel_kgph=self.inp.settler_burner_fuel_kgph, recycle_tph=self.inp.recycle_dry_tph,
                        purity=self.inp.oxygen_purity_mol_frac,
                        blend=self.inp.blend_lots),
            balance=bal, events=events or [],
            solver=dict(nfev=int(sol.nfev) if sol is not None else 0, wall_s=wall,
                        method="BDF", failures=self.solver_stats["failures"]),
        )
        return rec

    # ------------------------------------------------------- checkpointing
    def checkpoint(self) -> dict:
        state = dict(version=MODEL_VERSION, t=self.t, y=self.y.tolist(), inp=self.inp.to_dict(),
                     tap=dict(matte_open=self.tap.matte_open, slag_open=self.tap.slag_open,
                              m=self.tap.matte_tapped_this_event_kg, s=self.tap.slag_tapped_this_event_kg),
                     dust_bin={k: (v.tolist() if isinstance(v, np.ndarray) else [x.tolist() for x in v])
                               for k, v in self.dust_bin.items()},
                     rng=self.rng.bit_generator.state, dt=self.dt, seed=self.seed,
                     tap_policy=self.tap_policy)
        blob = json.dumps(state, sort_keys=True, default=str)
        state["hash"] = hashlib.sha256(blob.encode()).hexdigest()
        return state

    @classmethod
    def restore(cls, ck: dict) -> "DynamicFurnace":
        inp = SteadyInput(**ck["inp"])
        obj = cls(inp, dt_s=ck["dt"], seed=ck["seed"], tap_policy=ck.get("tap_policy"))
        obj.t = ck["t"]
        obj.y = np.array(ck["y"])
        obj.tap.matte_open = ck["tap"]["matte_open"]; obj.tap.slag_open = ck["tap"]["slag_open"]
        obj.tap.matte_tapped_this_event_kg = ck["tap"]["m"]; obj.tap.slag_tapped_this_event_kg = ck["tap"]["s"]
        db = ck["dust_bin"]
        obj.dust_bin = {"inventory_kmol": np.array(db["inventory_kmol"]),
                        "delay": [np.array(x) for x in db["delay"]], "purged_kmol": np.array(db["purged_kmol"])}
        obj.rng.bit_generator.state = ck["rng"]
        obj._refresh_algebraic()
        obj._rhs(0.0, obj.y, {"matte": obj.tap.matte_open, "slag": obj.tap.slag_open})
        return obj
