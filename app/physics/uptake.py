"""Uptake zone (separate energy boundary) and WHB interface.

Gas + dust from the settler and leakage air react (residual S2 combustion,
fractional oxidation of dust FeS, fractional dust sulfation, SO3 at a fraction
of equilibrium), lose heat through the uptake wall (conduction/convection/
radiation + cooled panels) and leave at T_exit to the WHB. The WHB is reported
as recoverable heat with an assumed efficiency - no boiler chemistry, no
double credit. Draft is treated as a measured disturbance (no pressure model).
"""
from __future__ import annotations

from typing import Dict

import numpy as np
from scipy.optimize import brentq

from app.domain import units as U
from app.domain.geometry import FurnaceGeometry
from app.domain.streams import Stream, zeros
from app.physics.energy import region_loss
from app.physics.equilibrium import so3_equilibrium_ratio
from app.physics.stoichiometry import SP_INDEX as I, stoich_matrix, SPECIES_IDS
from app.physics.thermo_data import GAS_SPECIES, MINOR_POOLS

GAS_IDX = [I[g] for g in GAS_SPECIES]
MINOR_IDX = [I[m] for m in MINOR_POOLS]
COND_IDX = [i for i in range(len(SPECIES_IDS)) if i not in GAS_IDX and i not in MINOR_IDX]


def _apply(n, ext):
    rids = list(ext)
    return n + stoich_matrix(rids) @ np.array([ext[r] for r in rids])


def uptake_zone(gas_in: Stream, dust_in: Stream, leak: Stream, geom: FurnaceGeometry, P) -> dict:
    ext: Dict[str, float] = {}
    nC = gas_in.n + dust_in.n + leak.n
    s2c = min(nC[I["S2"]], max(nC[I["O2"]], 0) / 2.0)
    nC = _apply(nC, {"R5": s2c}); ext["R5"] = s2c
    x17 = min(P.dust_FeS_oxid_frac * nC[I["FeS"]] / 3.0, max(nC[I["O2"]], 0) / 5.0)
    nC = _apply(nC, {"R17": x17}); ext["R17"] = x17
    x16 = min(P.sulfation_frac_dust_Cu2O * nC[I["Cu2O"]], nC[I["SO2"]] / 2.0, max(nC[I["O2"]], 0) / 1.5)
    nC = _apply(nC, {"R16f": x16}); ext["R16f"] = x16
    gas_tot = nC[GAS_IDX].sum()
    p_o2 = max(nC[I["O2"]], 0) / max(gas_tot, 1e-12)
    n_gas = zeros(); n_gas[GAS_IDX] = nC[GAS_IDX]
    n_dust = zeros(); n_dust[COND_IDX] = nC[COND_IDX]
    for m in MINOR_POOLS:
        n_gas[I[m]] = gas_in.n[I[m]] + leak.n[I[m]]
        n_dust[I[m]] = dust_in.n[I[m]]
    reg = geom.regions["uptake_wall"]
    area = geom.region_areas()["uptake_wall"]
    H_in = gas_in.enthalpy_W() + dust_in.enthalpy_W() + leak.enthalpy_W()
    t_in = gas_in.T
    T_ex = t_in - 150.0
    x12 = 0.0
    L = None
    Q = 0.0
    gC = n_gas
    for _ in range(40):
        ratio = so3_equilibrium_ratio(p_o2, T_ex) * P.eq.so3_eq_fraction
        x12 = min(ratio / (1 + ratio) * n_gas[I["SO2"]] if ratio > 0 else 0.0, 2.0 * max(n_gas[I["O2"]], 0))
        gC = _apply(n_gas, {"R12": x12})
        L = region_loss(reg, area, 0.5 * (t_in + T_ex), U.c_to_k(geom.ambient_C),
                        U.c_to_k(geom.cooling_water_in_C), loss_multiplier=P.heat_loss_multiplier)
        Q = L["q_total_W"]

        def fz(tx):
            return Stream("g", gC, tx, "auto", "gas").enthalpy_W() + Stream("d", n_dust, tx, "auto").enthalpy_W() - (H_in - Q)
        try:
            T_new = brentq(fz, 400.0, 2500.0, xtol=1e-3)
        except ValueError:
            T_new = T_ex
        done = abs(T_new - T_ex) < 0.05
        T_ex = T_new
        if done:
            break
    ext["R12"] = x12
    gas_up = Stream("uptake exit gas (to WHB)", gC, T_ex, "auto", "gas")
    dust_up = Stream("uptake exit dust (to WHB/ESP)", n_dust, T_ex, "auto")
    E_res = H_in - Q - gas_up.enthalpy_W() - dust_up.enthalpy_W()
    T_whb = U.c_to_k(P.whb_exit_C)
    q_whb = P.whb_efficiency * (gas_up.enthalpy_W() + dust_up.enthalpy_W()
                                - Stream("g", gC, T_whb, "auto").enthalpy_W()
                                - Stream("d", n_dust, T_whb, "auto").enthalpy_W())
    return dict(gas=gas_up, dust=dust_up, extents=ext, Q_loss_W=Q, loss=L, H_in_W=H_in,
                residual_W=E_res, whb_recoverable_W=q_whb, T_exit_K=T_ex)
