"""Stream objects: species molar flows (kmol/s) at a temperature and phase state."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict

import numpy as np

from app.domain import units as U
from app.physics import thermo
from app.physics.stoichiometry import SPECIES_IDS, SP_INDEX, MW, A_MAT
from app.physics.thermo_data import ELEMENTS, ATOMIC_MASS, GAS_SPECIES, SPECIES

ATOM_MASS_VEC = np.array([ATOMIC_MASS[e] for e in ELEMENTS])


@dataclass
class Stream:
    name: str
    n: np.ndarray  # kmol/s by SPECIES_IDS
    T: float = 298.15
    state: str = "auto"  # auto | liq | sol
    kind: str = "condensed"  # condensed | gas | mixed
    meta: dict = field(default_factory=dict)

    @property
    def mass(self) -> float:
        return float(MW @ self.n)

    def species_mass(self) -> Dict[str, float]:
        m = MW * self.n
        return {s: float(m[i]) for i, s in enumerate(SPECIES_IDS) if self.n[i] > 1e-15}

    def wt_pct(self) -> Dict[str, float]:
        tot = self.mass
        return {k: 100.0 * v / tot for k, v in self.species_mass().items()} if tot > 0 else {}

    def element_kgps(self) -> Dict[str, float]:
        e = A_MAT @ self.n
        return {el: float(e[i] * ATOMIC_MASS[el]) for i, el in enumerate(ELEMENTS) if abs(e[i]) > 1e-15}

    def element_wt_pct(self) -> Dict[str, float]:
        tot = self.mass
        return {k: 100.0 * v / tot for k, v in self.element_kgps().items()} if tot > 0 else {}

    def enthalpy_W(self) -> float:
        tot = 0.0
        for i, sid in enumerate(SPECIES_IDS):
            ni = self.n[i]
            if ni == 0.0:
                continue
            st = self.state
            if SPECIES[sid]["phase"] in ("g", "pool"):
                st = "auto"
            tot += ni * thermo.h(sid, self.T, st)
        return tot

    def gas_analysis(self) -> dict:
        idx = [SP_INDEX[g] for g in GAS_SPECIES]
        n_g = self.n[idx]
        wet = float(n_g.sum())
        h2o = float(self.n[SP_INDEX["H2O_g"]])
        dry = wet - h2o
        res = {"wet_kmolps": wet, "dry_kmolps": dry,
               "wet_Nm3h": U.kmolps_to_nm3h(wet), "dry_Nm3h": U.kmolps_to_nm3h(dry),
               "actual_m3s": U.actual_m3s_from_kmolps(wet, self.T),
               "vol_pct_wet": {}, "vol_pct_dry": {}}
        for g, v in zip(GAS_SPECIES, n_g):
            if v > 1e-12:
                res["vol_pct_wet"][g] = 100.0 * float(v) / wet if wet > 0 else 0.0
                if g != "H2O_g":
                    res["vol_pct_dry"][g] = 100.0 * float(v) / dry if dry > 0 else 0.0
        return res

    def summary(self) -> dict:
        d = {"name": self.name, "T_K": self.T, "T_C": U.k_to_c(self.T), "state": self.state,
             "mass_kgps": self.mass, "mass_tph": U.kgps_to_tph(self.mass),
             "species_kmolps": {s: float(self.n[i]) for i, s in enumerate(SPECIES_IDS) if self.n[i] > 1e-15},
             "species_wt_pct": self.wt_pct(), "element_kgps": self.element_kgps(),
             "element_wt_pct": self.element_wt_pct(), "enthalpy_W": self.enthalpy_W(), "meta": self.meta}
        if self.kind in ("gas", "mixed"):
            d["gas"] = self.gas_analysis()
        return d


def zeros() -> np.ndarray:
    return np.zeros(len(SPECIES_IDS))


def from_species_kg(species_kgps: Dict[str, float]) -> np.ndarray:
    v = zeros()
    for s, m in species_kgps.items():
        v[SP_INDEX[s]] += m / MW[SP_INDEX[s]]
    return v


def gas_vec(o2=0.0, n2=0.0, **others) -> np.ndarray:
    v = zeros()
    v[SP_INDEX["O2"]] += o2
    v[SP_INDEX["N2"]] += n2
    for k, x in others.items():
        v[SP_INDEX[k]] += x
    return v
