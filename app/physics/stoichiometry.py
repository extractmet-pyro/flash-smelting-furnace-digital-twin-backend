"""Element matrix A (elements x species), stoichiometric matrix N (species x
reactions), programmatic validation A.N = 0 and dependence diagnostics."""
from __future__ import annotations

from typing import Dict, Iterable

import numpy as np

from app.domain.reactions import REACTIONS, pathway_reactions
from app.physics.thermo_data import ELEMENTS, SPECIES, SPECIES_IDS, molar_mass

SP_INDEX = {s: i for i, s in enumerate(SPECIES_IDS)}
EL_INDEX = {e: i for i, e in enumerate(ELEMENTS)}
MW = np.array([molar_mass(s) for s in SPECIES_IDS])


def element_matrix() -> np.ndarray:
    A = np.zeros((len(ELEMENTS), len(SPECIES_IDS)))
    for j, sid in enumerate(SPECIES_IDS):
        for el, n in SPECIES[sid]["elements"].items():
            A[EL_INDEX[el], j] = n
    return A


A_MAT = element_matrix()


def stoich_matrix(reaction_ids: Iterable[str]) -> np.ndarray:
    rids = list(reaction_ids)
    N = np.zeros((len(SPECIES_IDS), len(rids)))
    for k, rid in enumerate(rids):
        for sid, nu in REACTIONS[rid]["eq"].items():
            N[SP_INDEX[sid], k] = nu
    return N


def validate_reactions(reaction_ids: Iterable[str] | None = None, tol: float = 1e-12) -> dict:
    rids = list(reaction_ids or REACTIONS.keys())
    N = stoich_matrix(rids)
    AN = A_MAT @ N
    bad = {rid: {ELEMENTS[i]: float(AN[i, k]) for i in range(len(ELEMENTS)) if abs(AN[i, k]) > tol}
           for k, rid in enumerate(rids) if np.any(np.abs(AN[:, k]) > tol)}
    mass = MW @ N
    rank = int(np.linalg.matrix_rank(N))
    return dict(reactions=rids, all_balanced=not bad, unbalanced=bad,
                max_mass_residual_kg_per_kmol=float(np.max(np.abs(mass))) if len(rids) else 0.0,
                rank=rank, n_reactions=len(rids),
                linearly_dependent=rank < len(rids))


def dependence_report(pathway: str) -> dict:
    """Detect parallel/duplicate reactions inside a selected pathway.
    Reverse pairs applied in different zones (R16f/R16d) and composite dust
    oxidation (R17 = 1.5 R6 + R7, uptake only) are documented exceptions."""
    rids = pathway_reactions(pathway)
    N = stoich_matrix(rids)
    rank = int(np.linalg.matrix_rank(N))
    documented = {"R16d": "reverse of R16f in shaft zone", "R17": "dust-only composite in uptake",
                  "R9": "= (R6 - R8)/2; settler exchange, extent set only by Cu2O activity closure",
                  "R10": "= 0.5 R6 - 3 R7; settler magnetite reduction, extent set only by kinetic closure"}
    core = [r for r in rids if r not in documented]
    core_rank = int(np.linalg.matrix_rank(stoich_matrix(core)))
    return dict(pathway=pathway, reactions=rids, rank=rank, core_reactions=core,
                core_rank=core_rank, core_independent=core_rank == len(core),
                documented_zone_exceptions=documented)


def vec(d: Dict[str, float]) -> np.ndarray:
    v = np.zeros(len(SPECIES_IDS))
    for k, x in d.items():
        v[SP_INDEX[k]] += x
    return v


def to_dict(v: np.ndarray, tol: float = 0.0) -> Dict[str, float]:
    return {s: float(v[i]) for i, s in enumerate(SPECIES_IDS) if abs(v[i]) > tol}


def elements_of(v: np.ndarray) -> np.ndarray:
    """kmol of each element"""
    return A_MAT @ v


def element_mass(v: np.ndarray) -> Dict[str, float]:
    from app.physics.thermo_data import ATOMIC_MASS
    e = A_MAT @ v
    return {el: float(e[i] * ATOMIC_MASS[el]) for i, el in enumerate(ELEMENTS)}


def mass(v: np.ndarray) -> float:
    return float(MW @ v)


def apply_extents(n_in: np.ndarray, extents: Dict[str, float]) -> np.ndarray:
    """n_out = n_in + N.xi"""
    if not extents:
        return n_in.copy()
    rids = list(extents)
    N = stoich_matrix(rids)
    xi = np.array([extents[r] for r in rids])
    return n_in + N @ xi
