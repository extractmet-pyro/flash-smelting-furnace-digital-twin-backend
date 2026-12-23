"""First-principles steady-state zone model of a suspension copper flash
smelting furnace (reaction shaft + settler + uptake), forward and inverse.

Conservation: every zone applies n_out = n_in + N.xi with reaction extents xi
set by explicit closures, then distributes species to phases by explicit
split/entrainment streams. Element, mass and energy residuals are computed
independently from the final streams (never forced to zero).

Energy convention: formation-enthalpy basis. Furnace (shaft + settler)
residual: sum H_in - sum H_out - Q_loss = 0 (no separate reaction heat term).
The uptake is a separate energy boundary; the waste-heat boiler (WHB) is a
third boundary that only reports recoverable heat (no double credit).

Distinct from flash converting, direct-to-blister smelting, bath smelting and
electric slag cleaning: the product is Cu-Fe sulfide matte, matte grade is an
output of the oxygen balance, and over-oxidation beyond white metal is flagged
as outside this model's validity rather than modelled as blister production.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

import numpy as np
from scipy.optimize import brentq, least_squares

from app.domain import units as U
from app.domain.geometry import FurnaceGeometry, geometry_from_preset
from app.domain.materials import MaterialLot, demo_library, expand_lot, water_with_dry
from app.domain.streams import Stream, zeros, from_species_kg, gas_vec
from app.physics import thermo
from app.physics.energy import furnace_losses, summarize_losses, region_loss
from app.physics.equilibrium import (EqParams, matte_activities, oxidic_cu2o_kmol, sulfidic_cu_wt,
                                     magnetite_equilibrium_kmol, slag_mole_fractions, a_feo, potentials,
                                     so3_equilibrium_ratio)
from app.physics.properties import (matte_density, slag_density, slag_viscosity, matte_liquidus_C,
                                    slag_liquidus_C, magnetite_solubility_wt, property_table)
from app.physics.settler import SettlerParams, entrainment
from app.physics.shaft import ShaftParams, run_shaft
from app.physics.uptake import uptake_zone
from app.physics.stoichiometry import (SPECIES_IDS, SP_INDEX as I, MW, A_MAT, stoich_matrix, validate_reactions)
from app.physics.thermo_data import ELEMENTS, ATOMIC_MASS, GAS_SPECIES, MINOR_POOLS, molar_mass, SPECIES

MODEL_VERSION = "fsf-twin-1.1.0"
GAS_IDX = [I[g] for g in GAS_SPECIES]
MINOR_IDX = [I[m] for m in MINOR_POOLS]
COND_IDX = [i for i in range(len(SPECIES_IDS)) if i not in GAS_IDX and i not in MINOR_IDX]
MATTE_SP = ["Cu2S", "FeS"]
SLAG_SP = ["FeO", "Fe3O4", "SiO2", "Al2O3", "CaO", "MgO", "Cu2O"]

# minor element partition (matte, slag, dust, gas) - DEMO values, site data required
MINOR_PARTITION = {
    "Zn": (0.08, 0.62, 0.18, 0.12), "Pb": (0.25, 0.25, 0.30, 0.20), "As": (0.10, 0.10, 0.20, 0.60),
    "Ni": (0.60, 0.40, 0.00, 0.00), "Ag": (0.97, 0.03, 0.00, 0.00), "Au": (0.99, 0.01, 0.00, 0.00),
    "Bi": (0.20, 0.10, 0.30, 0.40), "Sb": (0.30, 0.30, 0.20, 0.20), "OTHER": (0.0, 1.0, 0.0, 0.0),
}


@dataclass
class ModelParams:
    pathway: str = "detailed"
    dT_gas_above_slag_K: float = 40.0
    eta_settler_O2: float = 0.5
    magnetite_share_of_overox: float = 0.85
    overox_scale: float = 1.0           # calibration multiplier on shaft over-oxidation share
    sulfation_frac_dust_Cu2O: float = 0.30
    dust_FeS_oxid_frac: float = 0.80
    heat_loss_multiplier: float = 1.0
    whb_exit_C: float = 350.0
    whb_efficiency: float = 0.85
    furnace_pressure_kPag: float = -0.05
    max_iterations: int = 40
    tol_T_K: float = 0.05
    shaft: ShaftParams = field(default_factory=ShaftParams)
    settler: SettlerParams = field(default_factory=SettlerParams)
    eq: EqParams = field(default_factory=EqParams)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d: dict | None) -> "ModelParams":
        d = copy.deepcopy(d or {})
        sh = ShaftParams(**d.pop("shaft", {}) or {})
        se = SettlerParams(**d.pop("settler", {}) or {})
        eq = EqParams(**d.pop("eq", {}) or {})
        return ModelParams(**d, shaft=sh, settler=se, eq=eq)


@dataclass
class SteadyInput:
    case_id: str = "DEMO-BASE"
    config_version: str = "demo-1"
    dry_concentrate_tph: float = 100.0
    blend_lots: List[dict] = field(default_factory=lambda: [{"lot_id": "CONC-A", "fraction": 1.0}])
    flux_tph: float = 10.5           # gives ~31 wt% slag SiO2, Fe/SiO2 1.40 (plant band 27-32 %)
    flux_lot_id: str = "FLUX-SAND"
    limestone_tph: float = 0.0
    recycle_dry_tph: float = 6.0
    recycle_lot_id: str = "DUST-REC"
    recycle_mode: str = "fixed"  # fixed | closed_loop
    purge_frac: float = 0.0
    oxygen_stream_Nm3h: float = 14100.0
    oxygen_purity_mol_frac: float = 0.95
    air_stream_Nm3h: float = 18000.0  # ~53.5 % enrichment (Huelva log 50.1-53.8 %)
    distribution_air_Nm3h: float = 1500.0
    leakage_air_Nm3h: float = 4500.0  # infiltration; brings exit SO2 into the 30-40 % dry band
    shaft_fuel_kgph: float = 0.0
    settler_burner_fuel_kgph: float = 60.0
    settler_burner_lambda: float = 1.05
    feed_temp_C: float = 60.0
    gas_preheat_C: float = 25.0
    geometry: dict = field(default_factory=dict)
    preset: str = "FSF-M"
    params: dict = field(default_factory=dict)
    lots_override: Dict[str, dict] = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)


def _lots(inp: SteadyInput) -> Dict[str, MaterialLot]:
    lib = demo_library()
    for k, v in (inp.lots_override or {}).items():
        lib[k] = MaterialLot(**v)
    return lib


def config_hash(inp: SteadyInput) -> str:
    return hashlib.sha256(json.dumps(inp.to_dict(), sort_keys=True, default=str).encode()).hexdigest()[:16]


def build_feeds(inp: SteadyInput, recycle_override: Optional[np.ndarray] = None) -> dict:
    lib = _lots(inp)
    feeds = {}
    recon = []
    conc_dry = U.tph_to_kgps(inp.dry_concentrate_tph)
    tot_frac = sum(b["fraction"] for b in inp.blend_lots)
    if abs(tot_frac - 1.0) > 1e-6:
        recon.append({"type": "blend fractions do not sum to 1", "sum": tot_frac,
                      "action": "rejected - fractions used as given; fix blend"})
    conc = zeros()
    h2o = 0.0
    psd_mix = {"D10": 0.0, "D50": 0.0, "D90": 0.0}
    for b in inp.blend_lots:
        lot = lib[b["lot_id"]]
        rep = expand_lot(lot)
        recon.append({"lot": lot.id, "closure_sum_wt_pct": rep["closure_sum_wt_pct"],
                      "adjustments": rep["adjustments"], "warnings": rep["warnings"]})
        m = conc_dry * b["fraction"]
        conc += from_species_kg({k: v * m for k, v in rep["species_kg_per_kg_dry"].items()})
        h2o += water_with_dry(m, lot.moisture_wt_pct)
        for k in psd_mix:
            psd_mix[k] += b["fraction"] * lot.psd_um[k]
    conc[I["H2O_l"]] += h2o / MW[I["H2O_l"]]
    feeds["concentrate"] = Stream("dry concentrate blend (+moisture)", conc, U.c_to_k(inp.feed_temp_C), "sol")
    flux = zeros()
    for lot_id, tph in [(inp.flux_lot_id, inp.flux_tph), ("FLUX-LIME", inp.limestone_tph)]:
        if tph <= 0:
            continue
        lot = lib[lot_id]
        rep = expand_lot(lot)
        m = U.tph_to_kgps(tph)
        flux += from_species_kg({k: v * m for k, v in rep["species_kg_per_kg_dry"].items()})
        flux[I["H2O_l"]] += water_with_dry(m, lot.moisture_wt_pct) / MW[I["H2O_l"]]
    feeds["flux"] = Stream("flux", flux, U.c_to_k(inp.feed_temp_C), "sol")
    if recycle_override is not None:
        rec = recycle_override.copy()
    else:
        rec = zeros()
        if inp.recycle_dry_tph > 0:
            rep = expand_lot(lib[inp.recycle_lot_id])
            m = U.tph_to_kgps(inp.recycle_dry_tph)
            rec = from_species_kg({k: v * m for k, v in rep["species_kg_per_kg_dry"].items()})
    feeds["recycle"] = Stream("recycled dust", rec, U.c_to_k(inp.feed_temp_C), "sol")
    o2s = U.nm3h_to_kmolps(inp.oxygen_stream_Nm3h)
    air = U.nm3h_to_kmolps(inp.air_stream_Nm3h)
    dist = U.nm3h_to_kmolps(inp.distribution_air_Nm3h)
    feeds["oxygen"] = Stream("oxygen stream", gas_vec(o2=o2s * inp.oxygen_purity_mol_frac,
                                                      n2=o2s * (1 - inp.oxygen_purity_mol_frac)),
                             U.c_to_k(inp.gas_preheat_C), "auto", "gas")
    feeds["process_air"] = Stream("process air", gas_vec(o2=air * U.O2_IN_AIR_MOL_FRAC,
                                                         n2=air * (1 - U.O2_IN_AIR_MOL_FRAC)),
                                  U.c_to_k(inp.gas_preheat_C), "auto", "gas")
    feeds["distribution_air"] = Stream("distribution air", gas_vec(o2=dist * U.O2_IN_AIR_MOL_FRAC,
                                                                   n2=dist * (1 - U.O2_IN_AIR_MOL_FRAC)),
                                       U.c_to_k(inp.gas_preheat_C), "auto", "gas")
    ch4_shaft = U.kgph_to_kgps(inp.shaft_fuel_kgph) / molar_mass("CH4")
    feeds["shaft_fuel"] = Stream("concentrate-burner fuel (CH4)", gas_vec(CH4=ch4_shaft),
                                 U.c_to_k(25.0), "auto", "gas")
    ch4_set = U.kgph_to_kgps(inp.settler_burner_fuel_kgph) / molar_mass("CH4")
    burner_air = 2.0 * ch4_set * inp.settler_burner_lambda / U.O2_IN_AIR_MOL_FRAC
    feeds["settler_burner"] = Stream("settler burners (CH4 + air)",
                                     gas_vec(CH4=ch4_set, o2=burner_air * U.O2_IN_AIR_MOL_FRAC,
                                             n2=burner_air * (1 - U.O2_IN_AIR_MOL_FRAC)),
                                     U.c_to_k(25.0), "auto", "gas")
    leak = U.nm3h_to_kmolps(inp.leakage_air_Nm3h)
    feeds["leakage_air"] = Stream("leakage air (uptake)", gas_vec(o2=leak * U.O2_IN_AIR_MOL_FRAC,
                                                                  n2=leak * (1 - U.O2_IN_AIR_MOL_FRAC)),
                                  U.c_to_k(_geom(inp).ambient_C), "auto", "gas")
    return dict(feeds=feeds, reconciliation=recon, psd=psd_mix)


def _geom(inp: SteadyInput) -> FurnaceGeometry:
    if inp.geometry:
        g = copy.deepcopy(inp.geometry)
        g.pop("derived", None)
        return FurnaceGeometry(**g)
    return geometry_from_preset(inp.preset)


def _apply(n: np.ndarray, ext: Dict[str, float]) -> np.ndarray:
    if not ext:
        return n.copy()
    rids = list(ext)
    return n + stoich_matrix(rids) @ np.array([ext[r] for r in rids])


def _add_ext(total: Dict[str, float], ext: Dict[str, float]):
    for k, v in ext.items():
        total[k] = total.get(k, 0.0) + v


def _phase_mass(n, species):
    return sum(n[I[s]] * MW[I[s]] for s in species)


def matte_temperature(t_slag: float, matte_n: np.ndarray, geom: FurnaceGeometry, P: "ModelParams") -> float:
    """Matte-zone energy balance: matte droplets leave the slag at T_slag, the
    matte layer exchanges heat with the slag (h_ms A (T_s - T_m)) and loses heat
    through hearth and lower walls. Liquid enthalpies are linear in T, so
        (T_s - T_m) (sum n_i B_i + h_ms A) = Q_matte_loss(T_m)."""
    nb = sum(matte_n[I[s]] * (thermo.h(s, 1600.0, "liq") - thermo.h(s, 1400.0, "liq")) / 200.0 for s in MATTE_SP)
    ha = P.settler.h_matte_slag_W_m2K * geom.hearth_area_m2
    areas = geom.region_areas()
    amb = U.c_to_k(geom.ambient_C)
    tw = U.c_to_k(geom.cooling_water_in_C)
    tm = t_slag - 20.0
    for _ in range(6):
        q = sum(region_loss(geom.regions[r], areas[r], tm, amb, tw, loss_multiplier=P.heat_loss_multiplier)["q_total_W"]
                for r in ("hearth", "matte_walls"))
        tm_new = t_slag - q / max(nb + ha, 1e-9)
        if abs(tm_new - tm) < 0.01:
            tm = tm_new
            break
        tm = tm_new
    return tm


def _t_matte_estimate(t_slag, P):
    return t_slag - 20.0


class InfeasibleError(Exception):
    pass


def zone_a(inp: SteadyInput, P: "ModelParams", geom: FurnaceGeometry, fb: dict, T_g: float,
           shaft_cache: Optional[dict] = None) -> dict:
    """Reaction-shaft zone: decomposition, fuel, kinetic oxidation closure and dust
    split. Returns species vectors (kmol/s) and extents. Used by the steady
    solver and, quasi-steadily, by the dynamic model."""
    F = fb["feeds"]
    solids_in = F["concentrate"].n + F["flux"].n + F["recycle"].n
    gas_shaft_in = F["oxygen"].n + F["process_air"].n + F["distribution_air"].n + F["shaft_fuel"].n
    nA = solids_in + gas_shaft_in
    ext_dec: Dict[str, float] = {}
    if P.pathway == "detailed":
        dec = {"R1": nA[I["CuFeS2"]] / 2, "R2": nA[I["Cu5FeS4"]], "R3": nA[I["CuS"]] / 2,
               "R4": nA[I["FeS2"]], "R13": nA[I["CaCO3"]], "R15": nA[I["H2O_l"]],
               "R16d": nA[I["CuSO4"]] / 2}
    else:
        dec = {"N1": nA[I["CuFeS2"]] / 2, "N2": nA[I["Cu5FeS4"]], "N3": nA[I["CuS"]] / 2,
               "R4": nA[I["FeS2"]], "R13": nA[I["CaCO3"]], "R15": nA[I["H2O_l"]],
               "R16d": nA[I["CuSO4"]] / 2}
    nA = _apply(nA, dec)
    _add_ext(ext_dec, dec)
    if nA[I["O2"]] < -1e-12:
        raise InfeasibleError("insufficient oxygen for decomposition-pathway reactions")
    fuelA = {"R14": nA[I["CH4"]]}
    nA = _apply(nA, fuelA)
    _add_ext(ext_dec, fuelA)
    if nA[I["O2"]] < 0:
        raise InfeasibleError("insufficient oxygen to burn concentrate-burner fuel")
    s2_lab = nA[I["S2"]]
    o2_avail = nA[I["O2"]]
    solids_kgps = float(MW[COND_IDX] @ solids_in[COND_IDX] + MW[MINOR_IDX] @ solids_in[MINOR_IDX])
    fes_avail = nA[I["FeS"]]
    feo_avail = nA[I["FeO"]]
    cu2s_avail = nA[I["Cu2S"]]
    omega1 = 1.5 * fes_avail / max(solids_kgps, 1e-12)
    omega2 = (feo_avail + fes_avail) / 6.0 / max(solids_kgps, 1e-12) + 0.15 * cu2s_avail / max(solids_kgps, 1e-12)
    key = None
    shaft = None
    if shaft_cache is not None:
        key = (round(solids_kgps, 3), round(o2_avail, 5), round(T_g / 25.0), round(omega1, 6),
               round(s2_lab, 6), json.dumps(fb["psd"], sort_keys=True), json.dumps(P.shaft.to_dict(), sort_keys=True),
               geom.shaft_diameter_m, geom.shaft_height_m, geom.uptake_diameter_m)
        shaft = shaft_cache.get(key)
    if shaft is None:
        shaft = run_shaft(solids_kgps=solids_kgps, omega1=omega1, omega2=omega2,
                          s_labile_kmolS2_per_kg=s2_lab / max(solids_kgps, 1e-12),
                          gas_in_kmolps={g: nA[I[g]] for g in GAS_SPECIES if nA[I[g]] > 0},
                          t_gas_in=U.c_to_k(inp.gas_preheat_C), t_feed=U.c_to_k(inp.feed_temp_C),
                          t_wall=T_g - 60.0, t_hot_estimate=T_g, shaft_d=geom.shaft_diameter_m,
                          shaft_h=geom.shaft_height_m, uptake_d=geom.uptake_diameter_m,
                          psd_um=fb["psd"], params=P.shaft, q_wall_W=3.0e6)
        if shaft_cache is not None and key is not None:
            if len(shaft_cache) > 256:
                shaft_cache.clear()
            shaft_cache[key] = shaft
    eta_sh = min(max(shaft["eta_O2_shaft"], 0.0), 1.0)
    s2_slip_frac = shaft["S2_unburnt_kmolps"] / max(s2_lab, 1e-12) if s2_lab > 0 else 0.0
    s2_slip_frac = min(max(s2_slip_frac, 0.0), 1.0)
    R5A = s2_lab * (1.0 - s2_slip_frac)
    o2_cons = eta_sh * o2_avail
    if o2_cons - 2 * R5A < 0:
        R5A = o2_cons / 2.0
    o2_het = max(o2_cons - 2 * R5A, 0.0)
    share = min(max(shaft["overox_share_of_hetero_O2"] * P.overox_scale, 0.0), 0.9)
    st2 = share * o2_het
    st1 = o2_het - st2
    xi6 = st1 / 3.0  # R6 consumes 3 O2 per unit extent
    over_flag = False
    if 2 * xi6 > fes_avail * 0.999:
        over_flag = True
        xi6 = fes_avail * 0.999 / 2
        st2 = o2_het - 3.0 * xi6
    xi7 = P.magnetite_share_of_overox * st2 / 0.5
    xi8 = (1 - P.magnetite_share_of_overox) * st2 / 3.0
    feo_after = feo_avail + 2 * xi6
    if 3 * xi7 > feo_after:
        xi7 = feo_after / 3.0
    if 2 * xi8 > cu2s_avail:
        xi8 = cu2s_avail / 2.0
    ext_ox = {"R5": R5A, "R6": xi6, "R7": xi7, "R8": xi8}
    nA2 = _apply(nA, ext_ox)
    dust_frac = shaft["dust_frac"]
    dust_n = zeros()
    dust_n[COND_IDX] = dust_frac * nA2[COND_IDX]
    for m in MINOR_POOLS:
        dust_n[I[m]] = MINOR_PARTITION[m][2] * nA2[I[m]]
    to_settler_cond = zeros()
    to_settler_cond[COND_IDX] = nA2[COND_IDX] - dust_n[COND_IDX]
    to_settler_cond[MINOR_IDX] = nA2[MINOR_IDX] - dust_n[MINOR_IDX]
    gasA = zeros()
    gasA[GAS_IDX] = nA2[GAS_IDX]
    return dict(ext_dec=ext_dec, ext_ox=ext_ox, nA2=nA2, dust_n=dust_n, to_settler_cond=to_settler_cond,
                gasA=gasA, shaft=shaft, over_flag=over_flag, solids_kgps=solids_kgps, T_g_used=T_g,
                solids_in=solids_in, gas_in=gas_shaft_in)


def solve_forward(inp: SteadyInput, recycle_override: Optional[np.ndarray] = None,
                  t_guess_K: float = 1530.0, shaft_cache: Optional[dict] = None,
                  fixed_T_slag_K: Optional[float] = None) -> dict:
    """Forward steady-state solve. If fixed_T_slag_K is given, temperatures are
    imposed and the energy residual is reported (used by the reduced model)."""
    t0 = time.perf_counter()
    P = ModelParams.from_dict(inp.params)
    geom = _geom(inp)
    gerr = geom.validate()
    warnings: List[str] = []
    if gerr:
        warnings += [f"geometry: {e}" for e in gerr]
    fb = build_feeds(inp, recycle_override)
    F = fb["feeds"]
    solids_in = F["concentrate"].n + F["flux"].n + F["recycle"].n
    gas_shaft_in = F["oxygen"].n + F["process_air"].n + F["distribution_air"].n + F["shaft_fuel"].n
    status = "converged"
    diag = {}

    T_s = t_guess_K if fixed_T_slag_K is None else fixed_T_slag_K
    loss_mult = P.heat_loss_multiplier
    hist = []
    it = 0
    entr_frac = 0.01
    tau_slag = 6 * 3600.0
    zA = None
    for it in range(1, P.max_iterations + 1):
        T_m = _t_matte_estimate(T_s, P)
        T_g = T_s + P.dT_gas_above_slag_K
        if zA is None or abs(T_g - zA["T_g_used"]) > 15.0:
            zA = zone_a(inp, P, geom, fb, T_g, shaft_cache)
        shaft = zA["shaft"]; extA = zA["ext_dec"]; extA_ox = zA["ext_ox"]
        dust_n = zA["dust_n"]; to_settler_cond = zA["to_settler_cond"]; gasA = zA["gasA"]
        over_flag = zA["over_flag"]; solids_kgps = zA["solids_kgps"]

        # ------------------ Zone B: settler ------------------
        nB = to_settler_cond + gasA + F["settler_burner"].n
        extB: Dict[str, float] = {}
        fuelB = {"R14": nB[I["CH4"]]}
        nB = _apply(nB, fuelB)
        _add_ext(extB, fuelB)
        o2_res = max(nB[I["O2"]], 0.0)
        s2b = min(nB[I["S2"]], o2_res / 2.0)
        nB = _apply(nB, {"R5": s2b}); _add_ext(extB, {"R5": s2b})
        o2_res = max(nB[I["O2"]], 0.0)
        xi6b = min(P.eta_settler_O2 * o2_res / 3.0, max(nB[I["FeS"]] * 0.5 - 1e-9, 0.0))
        nB = _apply(nB, {"R6": xi6b}); _add_ext(extB, {"R6": xi6b})
        # closures on current composition estimate
        matte_est = {"Cu2S": nB[I["Cu2S"]], "FeS": nB[I["FeS"]]}
        mact = matte_activities(matte_est["Cu2S"], matte_est["FeS"], T_m, P.eq)
        slag_est = {k: nB[I[k]] for k in SLAG_SP}
        gas_now = nB[GAS_IDX].sum()
        p_so2 = nB[I["SO2"]] / max(gas_now, 1e-12) * (1 + P.furnace_pressure_kPag * 1000 / U.P_NORMAL_PA)
        n_eq_cu2o, cu2o_diag = oxidic_cu2o_kmol(slag_est, mact, T_s, P.eq)
        xi9 = nB[I["Cu2O"]] - n_eq_cu2o
        nB = _apply(nB, {"R9": xi9}); _add_ext(extB, {"R9": xi9})
        slag_est = {k: nB[I[k]] for k in SLAG_SP}
        mact = matte_activities(nB[I["Cu2S"]], nB[I["FeS"]], T_m, P.eq)
        n_eq_m, mag_diag = magnetite_equilibrium_kmol(slag_est, mact, p_so2, T_s, P.eq)
        k_tau = P.settler.k_mag_per_s * tau_slag
        n_m_in = nB[I["Fe3O4"]]
        n_m_out = (n_m_in + k_tau * n_eq_m) / (1.0 + k_tau)
        xi10 = (n_m_in - n_m_out) / 3.0
        if nB[I["FeS"]] - xi10 < 0:
            over_flag = True
            xi10 = max(nB[I["FeS"]] - 1e-9, 0.0)
        nB = _apply(nB, {"R10": xi10}); _add_ext(extB, {"R10": xi10})
        if min(nB[COND_IDX]) < -1e-12 or nB[I["FeS"]] < 0:
            neg = {SPECIES_IDS[i]: float(nB[i]) for i in COND_IDX if nB[i] < -1e-12}
            warnings.append(f"negative inventories: {neg}")
            raise InfeasibleError(f"negative condensed inventory in settler {neg} - over-oxidised beyond white metal")
        # phase split
        matte_n = zeros(); slag_n = zeros(); gasB = zeros()
        for s in MATTE_SP:
            matte_n[I[s]] = nB[I[s]]
        for s in SLAG_SP:
            slag_n[I[s]] = nB[I[s]]
        gasB[GAS_IDX] = nB[GAS_IDX]
        for m in MINOR_POOLS:
            fm, fs, fd, fg = MINOR_PARTITION[m]
            tot_after_dust = nB[I[m]]
            denom = fm + fs + fg
            if denom > 0:
                matte_n[I[m]] = tot_after_dust * fm / denom
                slag_n[I[m]] = tot_after_dust * fs / denom
                gasB[I[m]] = tot_after_dust * fg / denom
        m_matte0 = float(MW @ matte_n)
        grade0 = 100.0 * matte_n[I["Cu2S"]] * 2 * ATOMIC_MASS["Cu"] / max(m_matte0, 1e-12)
        # sulfidic dissolution (Cu2S transferred to slag, no reaction)
        m_slag_pre = float(MW @ slag_n)
        cu_sulf = sulfidic_cu_wt(grade0, P.eq) / 100.0 * m_slag_pre
        n_cu2s_diss = min(cu_sulf / (2 * ATOMIC_MASS["Cu"]), matte_n[I["Cu2S"]] * 0.2)
        # mechanical entrainment
        rho_m, vrm = matte_density(grade0, T_m)
        feo_t = 100.0 * (slag_n[I["FeO"]] * MW[I["FeO"]] + slag_n[I["Fe3O4"]] * 3 * MW[I["FeO"]]) / max(m_slag_pre, 1e-12)
        rho_s, vrs = slag_density(feo_t, T_s)
        sio2_wt = 100.0 * slag_n[I["SiO2"]] * MW[I["SiO2"]] / max(m_slag_pre, 1e-12)
        fe_slag = (slag_n[I["FeO"]] + 3 * slag_n[I["Fe3O4"]]) * ATOMIC_MASS["Fe"]
        fe_sio2 = fe_slag / max(slag_n[I["SiO2"]] * MW[I["SiO2"]], 1e-12)
        fe3o4_wt = 100.0 * slag_n[I["Fe3O4"]] * MW[I["Fe3O4"]] / max(m_slag_pre, 1e-12)
        sat, vsat = magnetite_solubility_wt(T_s, fe_sio2)
        solid_mag_wt = max(fe3o4_wt - sat, 0.0)
        solids_vol = solid_mag_wt / 100.0 * rho_s / 5100.0
        mu_s, vmu = slag_viscosity(sio2_wt, T_s, solids_vol)
        m_slag_kgps = m_slag_pre
        slag_inv = rho_s * geom.hearth_area_m2 * geom.slag_depth_m
        tau_slag = slag_inv / max(m_slag_kgps, 1e-9)
        ent = entrainment(geom.slag_depth_m, tau_slag, rho_m, rho_s, mu_s, P.settler)
        entr_frac = ent["frac_unsettled"]
        ent_cu2s = entr_frac * (matte_n[I["Cu2S"]] - n_cu2s_diss)
        ent_fes = entr_frac * matte_n[I["FeS"]]
        matte_n[I["Cu2S"]] -= n_cu2s_diss + ent_cu2s
        matte_n[I["FeS"]] -= ent_fes
        slag_n[I["Cu2S"]] += n_cu2s_diss + ent_cu2s
        slag_n[I["FeS"]] += ent_fes
        # minors carried with entrained matte
        ent_minors = {}
        for m in MINOR_POOLS:
            x = entr_frac * matte_n[I[m]]
            matte_n[I[m]] -= x
            slag_n[I[m]] += x
            ent_minors[m] = x

        # ------------------ energy: furnace boundary (shaft + settler) ------------------
        H_in = sum(F[k].enthalpy_W() for k in ("concentrate", "flux", "recycle", "oxygen", "process_air",
                                               "distribution_air", "shaft_fuel", "settler_burner"))
        t_liq_slag_C, vliq = slag_liquidus_C(fe_sio2, fe3o4_wt,
                                             100 * (slag_n[I["CaO"]] * MW[I["CaO"]] + slag_n[I["MgO"]] * MW[I["MgO"]]
                                                    + slag_n[I["Al2O3"]] * MW[I["Al2O3"]]) / max(m_slag_pre, 1e-12))

        def tm_of(ts):
            return matte_temperature(ts, matte_n, geom, P)

        def h_out(ts):
            tm = tm_of(ts)
            tg = ts + P.dT_gas_above_slag_K
            hm = Stream("m", matte_n, tm, "liq").enthalpy_W()
            hs = Stream("s", slag_n, ts, "liq").enthalpy_W()
            hg = Stream("g", gasB, tg, "auto").enthalpy_W()
            hd = Stream("d", dust_n, tg, "auto").enthalpy_W()
            return hm + hs + hg + hd

        def q_loss(ts):
            L = furnace_losses(geom, ts + P.dT_gas_above_slag_K, ts + P.dT_gas_above_slag_K, ts,
                               tm_of(ts), ts + P.dT_gas_above_slag_K - 150.0,
                               U.c_to_k(t_liq_slag_C), loss_multiplier=loss_mult)
            return summarize_losses(L)["furnace_total_W"], L

        def resid(ts):
            return H_in - h_out(ts) - q_loss(ts)[0]

        if fixed_T_slag_K is None:
            try:
                T_new = brentq(resid, 1100.0, 2300.0, xtol=1e-3)
            except ValueError:
                r_lo, r_hi = resid(1100.0), resid(2300.0)
                raise InfeasibleError(f"no furnace temperature satisfies the energy balance "
                                      f"(residual {r_lo/1e6:.1f} MW at 1100 K, {r_hi/1e6:.1f} MW at 2300 K)")
            dT = T_new - T_s
            T_s = T_s + (0.7 if it > 3 else 1.0) * dT
        else:
            dT = 0.0
        hist.append(dict(iteration=it, T_slag_K=T_s, grade=grade0, entr=entr_frac, tau_slag_h=tau_slag / 3600))
        if abs(dT) < P.tol_T_K and it > 2:
            break
    else:
        status = "not_converged"
        warnings.append("outer closure iteration did not converge within max_iterations")

    T_m = tm_of(T_s)
    T_g = T_s + P.dT_gas_above_slag_K
    Q_furn, L_furn = q_loss(T_s)
    H_out_f = h_out(T_s)
    E_res_f = H_in - H_out_f - Q_furn

    matte = Stream("matte", matte_n, T_m, "liq")
    slag = Stream("slag", slag_n, T_s, "liq")
    gas_furn = Stream("furnace off-gas (to uptake)", gasB, T_g, "auto", "gas")
    dust_furn = Stream("dust (shaft carry-over)", dust_n, T_g, "auto")

    # ------------------ Zone C: uptake (separate boundary) ------------------
    UZ = uptake_zone(gas_furn, dust_furn, F["leakage_air"], geom, P)
    gas_up, dust_up, extC = UZ["gas"], UZ["dust"], UZ["extents"]
    Qup, Lup, H_in_C, E_res_C, q_whb, T_ex = (UZ["Q_loss_W"], UZ["loss"], UZ["H_in_W"], UZ["residual_W"],
                                               UZ["whb_recoverable_W"], UZ["T_exit_K"])
    gC = gas_up.n

    # ------------------ balances (independent recomputation) ------------------
    streams_in = {k: F[k] for k in ("concentrate", "flux", "recycle", "oxygen", "process_air",
                                    "distribution_air", "shaft_fuel", "settler_burner", "leakage_air")}
    streams_out = {"matte": matte, "slag": slag, "gas": gas_up, "dust": dust_up}
    ext_all: Dict[str, float] = {}
    for e in (extA, extA_ox, extB, extC):
        _add_ext(ext_all, e)
    balances = balance_report(streams_in, streams_out, ext_all,
                              energy=dict(furnace=dict(H_in_W=H_in, H_out_W=H_out_f, Q_loss_W=Q_furn,
                                                       residual_W=E_res_f),
                                          uptake=dict(H_in_W=H_in_C, H_out_W=gas_up.enthalpy_W() + dust_up.enthalpy_W(),
                                                      Q_loss_W=Qup, residual_W=E_res_C)))
    # ------------------ thermochemistry / KPIs ------------------
    m_matte = matte.mass
    m_slag = slag.mass
    grade = 100.0 * matte.element_kgps().get("Cu", 0.0) / max(m_matte, 1e-12)
    cu_feed_ext = F["concentrate"].element_kgps().get("Cu", 0) + F["flux"].element_kgps().get("Cu", 0)
    cu_rec = F["recycle"].element_kgps().get("Cu", 0)
    cu_matte = matte.element_kgps().get("Cu", 0)
    slag_el = slag.element_kgps()
    cu_dissolved = (slag_n[I["Cu2O"]] * 2 + n_cu2s_diss * 2) * ATOMIC_MASS["Cu"]
    cu_entrained = ent_cu2s * 2 * ATOMIC_MASS["Cu"]
    fe_slag = slag_el.get("Fe", 0.0)
    sio2_slag = slag_n[I["SiO2"]] * MW[I["SiO2"]]
    fe_as_feo = fe_slag / ATOMIC_MASS["Fe"] * MW[I["FeO"]]
    mact_f = matte_activities(matte_n[I["Cu2S"]], matte_n[I["FeS"]], T_m, P.eq)
    xs, _ = slag_mole_fractions({k: slag_n[I[k]] for k in SLAG_SP})
    afeo_f, g_feo = a_feo(xs, T_s, P.eq)
    pots = potentials(mact_f, afeo_f, max(p_so2, 1e-6), T_s)
    fe3o4_wt_f = 100 * slag_n[I["Fe3O4"]] * MW[I["Fe3O4"]] / max(m_slag, 1e-12)
    fe_sio2_f = fe_slag / max(sio2_slag, 1e-12)
    sat_f, _ = magnetite_solubility_wt(T_s, fe_sio2_f)
    cao_etc = 100 * (slag_n[I["CaO"]] * MW[I["CaO"]] + slag_n[I["MgO"]] * MW[I["MgO"]]
                     + slag_n[I["Al2O3"]] * MW[I["Al2O3"]]) / max(m_slag, 1e-12)
    tliq_s, vls = slag_liquidus_C(fe_sio2_f, fe3o4_wt_f, cao_etc)
    cu2s_wt_m = 100 * matte_n[I["Cu2S"]] * MW[I["Cu2S"]] / max(m_matte, 1e-12)
    tliq_m, _ = matte_liquidus_C(cu2s_wt_m)
    o2_supplied = (F["oxygen"].n[I["O2"]] + F["process_air"].n[I["O2"]] + F["distribution_air"].n[I["O2"]])
    o2_total_in = sum(F[k].n[I["O2"]] for k in streams_in)
    o2_out = gas_up.n[I["O2"]]
    o2_cons_reactions = o2_total_in - o2_out
    process_gas = (U.nm3h_to_kmolps(inp.oxygen_stream_Nm3h) + U.nm3h_to_kmolps(inp.air_stream_Nm3h))
    enrich = 100 * (F["oxygen"].n[I["O2"]] + F["process_air"].n[I["O2"]]) / max(process_gas, 1e-12)
    conc_dry_t = inp.dry_concentrate_tph
    o2_coef = U.kmolps_to_nm3h(o2_supplied) / max(conc_dry_t, 1e-12)
    ga = gas_up.gas_analysis()
    s_in = sum(F[k].element_kgps().get("S", 0) for k in streams_in)
    s_dist = {k: 100 * v.element_kgps().get("S", 0) / max(s_in, 1e-12) for k, v in streams_out.items()}
    lhv_ch4 = -thermo.delta_h_reaction({"CH4": -1, "O2": -2, "CO2": 1, "H2O_g": 2}, 298.15) / molar_mass("CH4")
    fuel_W = (U.kgph_to_kgps(inp.shaft_fuel_kgph) + U.kgph_to_kgps(inp.settler_burner_fuel_kgph)) * lhv_ch4
    fe_tot_in = sum(F[k].element_kgps().get("Fe", 0) for k in streams_in)
    kpis = {
        "matte_tph": U.kgps_to_tph(m_matte), "matte_grade_Cu_wt": grade,
        "matte_Fe_wt": 100 * matte.element_kgps().get("Fe", 0) / max(m_matte, 1e-12),
        "matte_S_wt": 100 * matte.element_kgps().get("S", 0) / max(m_matte, 1e-12),
        "slag_tph": U.kgps_to_tph(m_slag),
        "slag_Cu_total_wt": 100 * slag_el.get("Cu", 0) / max(m_slag, 1e-12),
        "slag_Cu_dissolved_wt": 100 * cu_dissolved / max(m_slag, 1e-12),
        "slag_Cu_entrained_wt": 100 * cu_entrained / max(m_slag, 1e-12),
        "slag_Fe_SiO2_elemental": fe_sio2_f, "slag_FeOeq_SiO2": fe_as_feo / max(sio2_slag, 1e-12),
        "slag_SiO2_wt": 100 * sio2_slag / max(m_slag, 1e-12), "slag_Fe3O4_wt": fe3o4_wt_f,
        "slag_Fe3O4_saturation_wt": sat_f, "slag_solid_magnetite_wt": max(fe3o4_wt_f - sat_f, 0.0),
        "slag_Fe3_Fe2_ratio": 2 * slag_n[I["Fe3O4"]] / max(slag_n[I["Fe3O4"]] + slag_n[I["FeO"]], 1e-12),
        "T_matte_C": U.k_to_c(T_m), "T_slag_C": U.k_to_c(T_s), "T_gas_furnace_C": U.k_to_c(T_g),
        "T_uptake_exit_C": U.k_to_c(T_ex), "slag_liquidus_C": tliq_s, "matte_liquidus_C": tliq_m,
        "slag_superheat_K": U.k_to_c(T_s) - tliq_s, "matte_superheat_K": U.k_to_c(T_m) - tliq_m,
        "slag_matte_ratio": m_slag / max(m_matte, 1e-12),
        "oxygen_coefficient_Nm3_per_t": o2_coef,
        "oxygen_coefficient_basis": "pure-O2 equivalent of process gas + distribution air per tonne DRY concentrate "
                                    "(flux and recycle excluded from denominator; burner and leakage air excluded)",
        "enrichment_O2_mol_pct": enrich,
        "oxygen_utilization_pct": 100 * (o2_total_in - o2_out) / max(o2_total_in, 1e-12),
        "oxygen_utilization_furnace_pct": 100 * (1.0 - gas_furn.n[I["O2"]] / max(o2_total_in - F["leakage_air"].n[I["O2"]], 1e-12)),
        "oxygen_utilization_basis": "overall: all O2 in (incl. uptake leakage) vs O2 at uptake exit; furnace: O2 fed to the furnace vs free O2 leaving the settler",
        "oxygen_consumed_by_reactions_Nm3h": U.kmolps_to_nm3h(o2_cons_reactions),
        "oxygen_supplied_process_Nm3h": U.kmolps_to_nm3h(o2_supplied),
        "dry_feed_tph": conc_dry_t, "flux_tph": inp.flux_tph, "recycle_tph": U.kgps_to_tph(F["recycle"].mass),
        "offgas_wet_Nm3h": ga["wet_Nm3h"], "offgas_dry_Nm3h": ga["dry_Nm3h"],
        "offgas_actual_m3s": ga["actual_m3s"],
        "SO2_dry_vol_pct": ga["vol_pct_dry"].get("SO2", 0.0), "SO2_wet_vol_pct": ga["vol_pct_wet"].get("SO2", 0.0),
        "O2_dry_vol_pct": ga["vol_pct_dry"].get("O2", 0.0), "SO3_ppmv_wet": 1e4 * ga["vol_pct_wet"].get("SO3", 0.0),
        "SO2_tph": U.kgps_to_tph(gas_up.n[I["SO2"]] * MW[I["SO2"]]),
        "acid_plant_S_load_tph": U.kgps_to_tph((gas_up.n[I["SO2"]] + gas_up.n[I["SO3"]]) * ATOMIC_MASS["S"]),
        "dust_tph": U.kgps_to_tph(dust_up.mass), "dust_pct_of_feed": 100 * dust_up.mass / max(solids_kgps, 1e-12),
        "Cu_recovery_direct_pct": 100 * cu_matte / max(cu_feed_ext, 1e-12),
        "Cu_recovery_direct_basis": "Cu in matte / Cu in external feed (concentrate + flux); recycle Cu excluded",
        "Cu_recovery_furnace_only_pct": 100 * cu_matte / max(cu_feed_ext + cu_rec, 1e-12),
        "Cu_recovery_furnace_only_basis": "Cu in matte / (external + recycle Cu) - furnace boundary",
        "heat_loss_furnace_MW": U.w_to_mw(Q_furn), "heat_loss_uptake_MW": U.w_to_mw(Qup),
        "aux_fuel_MW_LHV": U.w_to_mw(fuel_W),
        "specific_aux_energy_GJ_per_t": fuel_W * 3600 / 1e9 / max(conc_dry_t, 1e-12),
        "specific_heat_loss_GJ_per_t": Q_furn * 3600 / 1e9 / max(conc_dry_t, 1e-12),
        "whb_recoverable_MW": U.w_to_mw(q_whb),
        "heat_balance_residual_furnace_MW": U.w_to_mw(E_res_f),
        "heat_balance_residual_pct_of_gross": balances["energy"]["furnace"]["residual_pct_of_scale"],
        "S_distribution_pct": s_dist,
        "Fe_to_slag_pct": 100 * fe_slag / max(fe_tot_in, 1e-12),
        "log10_pO2_atm": pots["log10_pO2_atm"], "log10_pS2_atm": pots["log10_pS2_atm"],
        "a_FeO": afeo_f, "a_FeS": mact_f["a_FeS"], "a_Cu2S": mact_f["a_Cu2S"],
        "slag_viscosity_Pa_s": mu_s, "matte_density_kg_m3": rho_m, "slag_density_kg_m3": rho_s,
        "slag_residence_h": tau_slag / 3600,
        "matte_residence_h": rho_m * geom.hearth_area_m2 * geom.matte_depth_m / max(m_matte, 1e-12) / 3600,
    }
    # autogenous margin: aux heat that could be removed while keeping T (approx.)
    thermo_detail = {
        "reaction_extents_kmolps": {"shaft": {**extA, **extA_ox}, "settler": extB, "uptake": extC},
        "reaction_heat_MW_at_298": {r: U.w_to_mw(-thermo.delta_h_reaction(_eq(r), 298.15) * x)
                                    for r, x in ext_all.items() if abs(x) > 1e-12},
        "matte_activities": mact_f, "slag_mole_fractions": xs, "gamma_FeO": g_feo,
        "cu2o_closure": cu2o_diag, "magnetite_closure": {**mag_diag, "k_tau": k_tau},
        "potentials": pots, "p_SO2_settler_atm": p_so2,
        "settling": {k: v for k, v in ent.items()},
        "properties": property_table(grade, T_m, feo_t, sio2_wt, T_s, solids_vol),
        "fayalite_equivalent_kgps": min(slag_n[I["FeO"]] / 2, slag_n[I["SiO2"]]) * molar_mass("Fe2SiO4"),
        "validity_flags": {"matte_density": vrm, "slag_density": vrs, "slag_viscosity": vmu,
                           "slag_liquidus": vls, "magnetite_solubility": vsat,
                           "stokes_at_d50": ent["stokes_valid_at_d50"]},
    }
    if over_flag:
        warnings.append("oxygen supply drives matte to/near white metal: outside FSF matte-smelting validity "
                        "(flash converting / direct-to-blister NOT modelled)")
    if kpis["slag_superheat_K"] < 30:
        warnings.append(f"low slag superheat ({kpis['slag_superheat_K']:.0f} K) - accretion/viscosity risk")
    if kpis["slag_solid_magnetite_wt"] > 0:
        warnings.append("slag above magnetite saturation estimate - solid magnetite predicted")
    if not all(thermo_detail["validity_flags"].values()):
        warnings.append("one or more property correlations used outside stated validity (limited fidelity)")
    if balances["status"] != "accepted":
        status = "balance_not_accepted"
    return dict(
        run_id=f"ss-{config_hash(inp)}", status=status, case_id=inp.case_id,
        model_version=MODEL_VERSION, config_hash=config_hash(inp), units=U.UNITS_DECLARATION,
        streams_in={k: v.summary() for k, v in streams_in.items()},
        streams_out={k: v.summary() for k, v in streams_out.items()},
        internal_streams={"furnace_gas": gas_furn.summary(), "furnace_dust": dust_furn.summary()},
        kpis=kpis, balances=balances, thermochemistry=thermo_detail,
        heat_losses={k: v for k, v in L_furn.items()} | {"uptake_wall": Lup},
        heat_loss_summary=summarize_losses({**L_furn, "uptake_wall": Lup}),
        shaft=shaft, geometry=geom.to_dict(), reconciliation=fb["reconciliation"],
        iterations=hist, solver_iterations=len(hist), warnings=warnings,
        provenance=dict(thermo="builtin demo registry (see /api/v1/meta)", closures="demo-calibrated",
                        data="SYNTHETIC DEMO - not plant data", gas_basis="process gas = oxygen stream + process "
                        "air; distribution air reported separately in O2 supplied; leakage air enters at uptake; "
                        "settler burner air separate"),
        timing_s=time.perf_counter() - t0, params=P.to_dict(), input=inp.to_dict(),
    )


def _eq(rid):
    from app.domain.reactions import REACTIONS
    return REACTIONS[rid]["eq"]


def balance_report(streams_in: Dict[str, Stream], streams_out: Dict[str, Stream], extents: Dict[str, float],
                   energy: dict, floor_kgps: float = 1e-3) -> dict:
    nin = sum(s.n for s in streams_in.values())
    nout = sum(s.n for s in streams_out.values())
    ein = A_MAT @ nin
    eout = A_MAT @ nout
    per_el = {}
    ok = True
    for i, el in enumerate(ELEMENTS):
        mi, mo = ein[i] * ATOMIC_MASS[el], eout[i] * ATOMIC_MASS[el]
        scale = max(abs(mi), abs(mo), floor_kgps)
        res = mo - mi
        rel = 100 * res / scale
        if abs(mi) < 1e-12 and abs(mo) < 1e-12:
            continue
        per_el[el] = dict(in_kgps=mi, out_kgps=mo, residual_kgps=res, residual_pct=rel)
        if abs(rel) > 0.1:
            ok = False
    m_in = float(MW @ nin)
    m_out = float(MW @ nout)
    mass_res = 100 * (m_out - m_in) / max(m_in, 1e-12)
    # stoichiometric consistency: out - in == N.xi
    rids = [r for r in extents if abs(extents[r]) > 0]
    pred = nin + (stoich_matrix(rids) @ np.array([extents[r] for r in rids]) if rids else 0)
    stoich_res = float(np.max(np.abs(pred - nout)))
    en = {}
    for k, e in energy.items():
        scale = max(abs(e["H_in_W"]), abs(e["H_out_W"]), 1.0)
        # positive gross scale: total sensible + reaction throughput is approximated by the larger of
        # |H_in| and |H_out| (formation basis) plus losses - documented in the validation report
        gross = scale + abs(e["Q_loss_W"])
        en[k] = dict(**e, gross_scale_W=gross, residual_pct_of_scale=100 * e["residual_W"] / gross)
        if abs(en[k]["residual_pct_of_scale"]) > 0.5:
            ok = False
    if abs(mass_res) > 0.1 or stoich_res > 1e-9:
        ok = False
    return dict(status="accepted" if ok else "not_accepted", elements=per_el,
                mass=dict(in_kgps=m_in, out_kgps=m_out, residual_pct=mass_res),
                stoichiometric_consistency_max_abs_kmolps=stoich_res, energy=en,
                criteria={"element_pct": 0.1, "mass_pct": 0.1, "energy_pct_of_gross": 0.5})


# ---------------------------------------------------------------------------
# closed recycle loop (plant-wide dust loop view)
# ---------------------------------------------------------------------------
def solve_with_recycle_loop(inp: SteadyInput, max_iter: int = 25, tol: float = 1e-6) -> dict:
    if inp.recycle_mode != "closed_loop":
        return solve_forward(inp)
    rec = zeros()
    cache = {}
    res = None
    hist = []
    for k in range(max_iter):
        res = solve_forward(inp, recycle_override=rec, shaft_cache=cache)
        dust = np.zeros(len(SPECIES_IDS))
        for sid, v in res["streams_out"]["dust"]["species_kmolps"].items():
            dust[I[sid]] = v
        new = dust * (1 - inp.purge_frac)
        err = float(np.max(np.abs(new - rec)))
        hist.append(dict(iteration=k + 1, recycle_tph=U.kgps_to_tph(float(MW @ new)), max_change_kmolps=err))
        rec = new
        if err < tol:
            break
    res = solve_forward(inp, recycle_override=rec, shaft_cache=cache)
    res["recycle_loop"] = dict(mode="closed_loop", purge_frac=inp.purge_frac, iterations=hist,
                               converged=hist[-1]["max_change_kmolps"] < tol if hist else False,
                               purge_tph=U.kgps_to_tph(float(MW @ rec)) * inp.purge_frac / max(1 - inp.purge_frac, 1e-9))
    # net recovery over the loop at steady state: Cu out via matte / Cu external (recycle internal)
    k = res["kpis"]
    k["Cu_recovery_loop_net_pct"] = k["Cu_recovery_direct_pct"]
    k["Cu_recovery_loop_basis"] = ("closed dust loop at steady state (zero inventory change); purge Cu leaves "
                                   "the boundary")
    return res


# ---------------------------------------------------------------------------
# inverse: setpoints / charge for targets
# ---------------------------------------------------------------------------
INVERSE_VARS = {
    "oxygen_stream_Nm3h": (5000.0, 40000.0, 1000.0),
    "air_stream_Nm3h": (0.0, 40000.0, 1000.0),
    "flux_tph": (0.0, 40.0, 1.0),
    "settler_burner_fuel_kgph": (0.0, 2500.0, 100.0),
}


def solve_inverse(inp: SteadyInput, targets: dict, free_vars: Optional[List[str]] = None,
                  enrichment_pref_pct: float = 70.0, n_starts: int = 3, max_nfev: int = 60) -> dict:
    """Constrained nonlinear least squares for setpoints achieving targets.

    targets keys (any subset): matte_grade_Cu_wt, T_matte_C, slag_Fe_SiO2_elemental,
    slag_SiO2_wt, enrichment_O2_mol_pct. Degrees of freedom beyond the number of
    targets are resolved by weak regularisation (minimum auxiliary fuel,
    enrichment near preference) and reported.
    """
    t0 = time.perf_counter()
    fv = free_vars or list(INVERSE_VARS.keys())
    scales = {"matte_grade_Cu_wt": 0.5, "T_matte_C": 5.0, "slag_Fe_SiO2_elemental": 0.02,
              "slag_SiO2_wt": 0.5, "enrichment_O2_mol_pct": 1.0}
    tkeys = [k for k in targets if k in scales]
    lb = np.array([INVERSE_VARS[v][0] for v in fv])
    ub = np.array([INVERSE_VARS[v][1] for v in fv])
    sc = np.array([INVERSE_VARS[v][2] for v in fv])
    cache: dict = {}
    evals = {"n": 0, "infeasible": 0}

    def make(x):
        d = inp.to_dict()
        for v, xi in zip(fv, x):
            d[v] = float(xi)
        return SteadyInput(**d)

    def resid(z):
        x = z * sc
        evals["n"] += 1
        try:
            r = solve_forward(make(x), shaft_cache=cache)
        except InfeasibleError:
            evals["infeasible"] += 1
            return np.full(len(tkeys) + 2, 1e3)
        k = r["kpis"]
        res = [(k[t] - targets[t]) / scales[t] for t in tkeys]
        reg = []
        if "settler_burner_fuel_kgph" in fv:
            reg.append(0.02 * x[fv.index("settler_burner_fuel_kgph")] / 100.0)
        else:
            reg.append(0.0)
        if "enrichment_O2_mol_pct" not in targets:
            reg.append(0.05 * (k["enrichment_O2_mol_pct"] - enrichment_pref_pct))
        else:
            reg.append(0.0)
        return np.array(res + reg)

    x_base = np.array([getattr(inp, v) for v in fv], dtype=float)
    starts = [x_base]
    rng = np.random.default_rng(7)
    for _ in range(n_starts - 1):
        starts.append(np.clip(x_base * rng.uniform(0.85, 1.15, len(fv)), lb, ub))
    sols = []
    for s0 in starts:
        try:
            sol = least_squares(resid, np.clip(s0, lb, ub) / sc, bounds=(lb / sc, ub / sc), x_scale=1.0,
                                diff_step=1e-3, max_nfev=max_nfev, xtol=1e-6, ftol=1e-8)
            sols.append(sol)
        except Exception as exc:  # pragma: no cover
            sols.append(None)
    valid = [s for s in sols if s is not None]
    best = min(valid, key=lambda s: s.cost)
    x_best = best.x * sc
    final = solve_forward(make(x_best))
    J = best.jac[:len(tkeys)] if best.jac is not None else np.zeros((len(tkeys), len(fv)))
    sv = np.linalg.svd(J, compute_uv=False) if J.size else np.array([])
    rank = int(np.sum(sv > 1e-6 * (sv[0] if sv.size else 1))) if sv.size else 0
    achieved = {t: final["kpis"][t] for t in tkeys}
    misfit = {t: achieved[t] - targets[t] for t in tkeys}
    feasible = all(abs(misfit[t]) <= 3 * scales[t] for t in tkeys)
    at_bounds = [v for v, x, l, u in zip(fv, x_best, lb, ub) if x <= l + 1e-6 * (u - l) or x >= u - 1e-6 * (u - l)]
    starts_report = [dict(start=(s0).tolist(), cost=float(s.cost) if s is not None else None,
                          solution=(s.x * sc).tolist() if s is not None else None) for s0, s in zip(starts, sols)]
    dof = len(fv) - len(tkeys)
    return dict(
        status="feasible" if feasible else "infeasible_or_conflicting_targets",
        targets=targets, achieved=achieved, misfit=misfit, setpoints=dict(zip(fv, x_best.tolist())),
        degrees_of_freedom=dof,
        identifiability=dict(jacobian_singular_values=sv.tolist(), rank=rank, n_targets=len(tkeys),
                             n_free=len(fv), note=("DOF > 0 resolved by regularisation: minimise auxiliary fuel "
                                                   f"and keep enrichment near {enrichment_pref_pct}%" if dof > 0 else
                                                   "square or over-determined system")),
        active_bounds=at_bounds, sensitivity=dict(
            variables=fv, targets=tkeys,
            d_target_d_var=[[float(J[i, j] * scales[tkeys[i]] / sc[j]) for j in range(len(fv))] for i in range(len(tkeys))]),
        multistart=starts_report, evaluations=evals, solver_cost=float(best.cost),
        convergence=dict(status=int(best.status), message=best.message, nfev=int(best.nfev)),
        forward=final, timing_s=time.perf_counter() - t0,
    )


def sensitivity_sweep(inp: SteadyInput, var: str, values: List[float], outputs: List[str]) -> dict:
    cache = {}
    rows = []
    for v in values:
        d = inp.to_dict()
        d[var] = v
        try:
            r = solve_forward(SteadyInput(**d), shaft_cache=cache)
            rows.append({"x": v, **{o: r["kpis"].get(o) for o in outputs}, "status": r["status"]})
        except InfeasibleError as e:
            rows.append({"x": v, **{o: None for o in outputs}, "status": f"infeasible: {e}"})
    return dict(variable=var, outputs=outputs, rows=rows)
