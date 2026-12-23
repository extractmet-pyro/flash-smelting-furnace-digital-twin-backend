"""Material library, assay representation and explicit reconciliation.

Rules implemented here:
* assays are never silently normalised; the closure sum, the unassayed remainder
  (tracked as the OTHER pool) and every adjustment are reported;
* elemental-plus-oxide assays are expanded into species inventories by a bounded
  normative mineral allocation (Cu/Fe/S), with the user's Cu-mineral preference
  as a soft target and any deviation reported;
* moisture is wet-basis wt% and is converted explicitly;
* minor elements are tracked as conserved elemental pools (speciation not
  modelled); their associated sulfur is NOT separated (documented limitation).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, Optional

import numpy as np
from scipy.optimize import lsq_linear

from app.physics.thermo_data import ATOMIC_MASS, molar_mass

OXIDES = ["SiO2", "Al2O3", "CaO", "MgO", "CaCO3", "FeO", "Fe3O4", "Cu2O"]
MINORS = ["Zn", "Pb", "As", "Ni", "Bi", "Sb"]
PRECIOUS_GPT = {"Ag_gpt": "Ag", "Au_gpt": "Au"}
CU_MINERALS = ["CuFeS2", "Cu5FeS4", "Cu2S", "CuS"]
ALLOC_MINERALS = ["CuFeS2", "Cu5FeS4", "Cu2S", "CuS", "FeS2", "FeS", "Fe3O4"]


@dataclass
class MaterialLot:
    id: str
    kind: str  # concentrate | flux | dust | secondary
    source: str = "DEMO"
    lot: str = ""
    timestamp_utc: str = ""
    moisture_wt_pct: float = 0.0  # wet basis
    temperature_C: float = 25.0
    psd_um: Dict[str, float] = field(default_factory=lambda: {"D10": 8.0, "D50": 35.0, "D90": 110.0})
    assay_wt_pct: Dict[str, float] = field(default_factory=dict)  # dry basis
    mineralogy_wt_pct: Optional[Dict[str, float]] = None  # dry basis, species ids
    cu_mineral_pref: Dict[str, float] = field(default_factory=lambda: {"CuFeS2": 0.9, "Cu2S": 0.1})
    uncertainty_abs_wt_pct: Dict[str, float] = field(default_factory=dict)
    cost_per_t: float = 0.0
    inventory_t: float = 1e9
    provenance: str = "synthetic-demo"
    version: int = 1

    def to_dict(self):
        return copy.deepcopy(self.__dict__)


def _assay_to_element_kg(assay: Dict[str, float]) -> Dict[str, float]:
    """kg element per kg dry material for Cu/Fe/S given wt% assay."""
    return {e: assay.get(e, 0.0) / 100.0 for e in ("Cu", "Fe", "S")}


def allocate_minerals(cu_kg: float, fe_kg: float, s_kg: float,
                      pref: Dict[str, float]) -> dict:
    """Bounded normative allocation of Cu, Fe, S (kg/kg) to minerals (kmol/kg).

    Solves  min ||W_e (A x - b)||^2 + ||W_p (x_cu - pref*Cu)||^2 + w_ox ||x_Fe3O4||^2
    s.t. x >= 0, by bounded linear least squares. Element rows dominate; if the
    element residual exceeds tolerance the allocation is reported infeasible.
    """
    b = np.array([cu_kg / ATOMIC_MASS["Cu"], fe_kg / ATOMIC_MASS["Fe"], s_kg / ATOMIC_MASS["S"]])
    comp = {"CuFeS2": (1, 1, 2), "Cu5FeS4": (5, 1, 4), "Cu2S": (2, 0, 1), "CuS": (1, 0, 1),
            "FeS2": (0, 1, 2), "FeS": (0, 1, 1), "Fe3O4": (0, 3, 0)}
    A = np.array([[comp[m][r] for m in ALLOC_MINERALS] for r in range(3)], dtype=float)
    w_e = 1.0e4
    rows = [w_e * A]
    rhs = [w_e * b]
    pref_n = {k: v for k, v in pref.items() if k in CU_MINERALS and v > 0}
    tot = sum(pref_n.values()) or 1.0
    for m in CU_MINERALS:
        frac = pref_n.get(m, 0.0) / tot
        row = np.zeros(len(ALLOC_MINERALS))
        row[ALLOC_MINERALS.index(m)] = comp[m][0]  # Cu atoms in mineral
        rows.append(row[None, :])
        rhs.append(np.array([frac * b[0]]))
    row = np.zeros(len(ALLOC_MINERALS)); row[ALLOC_MINERALS.index("Fe3O4")] = 30.0
    rows.append(row[None, :]); rhs.append(np.array([0.0]))
    M = np.vstack(rows)
    y = np.concatenate(rhs)
    sol = lsq_linear(M, y, bounds=(0, np.inf), lsmr_tol="auto", tol=1e-14, max_iter=5000)
    x = sol.x
    resid = A @ x - b
    rel = np.abs(resid) / np.maximum(b, 1e-9)
    cu_split = {m: float(comp[m][0] * x[ALLOC_MINERALS.index(m)] / max(b[0], 1e-12)) for m in CU_MINERALS}
    dev = {m: cu_split[m] - pref_n.get(m, 0.0) / tot for m in CU_MINERALS}
    feasible = bool(np.all(rel < 1e-4))
    return dict(kmol_per_kg={m: float(x[i]) for i, m in enumerate(ALLOC_MINERALS)},
                element_residual_rel={"Cu": float(rel[0]), "Fe": float(rel[1]), "S": float(rel[2])},
                cu_split=cu_split, preference_deviation=dev, feasible=feasible,
                fe3o4_added_O_kg_per_kg=float(x[-1] * 4 * ATOMIC_MASS["O"]))


_EXPAND_CACHE: dict = {}


def expand_lot(lot: MaterialLot) -> dict:
    """Return species kg per kg DRY material + reconciliation report (memoised
    on the full lot record, so any assay/version change re-expands)."""
    import json
    key = json.dumps(lot.to_dict(), sort_keys=True, default=str)
    hit = _EXPAND_CACHE.get(key)
    if hit is not None:
        return copy.deepcopy(hit)
    rep = _expand_lot(lot)
    if len(_EXPAND_CACHE) > 512:
        _EXPAND_CACHE.clear()
    _EXPAND_CACHE[key] = copy.deepcopy(rep)
    return rep


def _expand_lot(lot: MaterialLot) -> dict:
    a = dict(lot.assay_wt_pct)
    report = {"lot": lot.id, "warnings": [], "adjustments": [], "original_assay": dict(a)}
    species_kg: Dict[str, float] = {}
    known = 0.0
    if lot.mineralogy_wt_pct:
        for sid, w in lot.mineralogy_wt_pct.items():
            species_kg[sid] = species_kg.get(sid, 0.0) + w / 100.0
            known += w
        report["basis"] = "mineralogical assay (as supplied)"
        # cross-check with elemental assay where given
        cross = {}
        for el in ("Cu", "Fe", "S"):
            if el in a:
                implied = sum(species_kg[s] / molar_mass(s) * _el_count(s, el) * ATOMIC_MASS[el]
                              for s in species_kg) * 100.0
                cross[el] = {"elemental_wt_pct": a[el], "implied_by_mineralogy": round(implied, 4),
                             "difference": round(implied - a[el], 4)}
        report["mineralogy_vs_elemental"] = cross
    else:
        if lot.kind == "concentrate" and any(k in a for k in ("Cu", "Fe", "S")):
            el = _assay_to_element_kg(a)
            alloc = allocate_minerals(el["Cu"], el["Fe"], el["S"], lot.cu_mineral_pref)
            for m, n in alloc["kmol_per_kg"].items():
                if n > 0:
                    species_kg[m] = species_kg.get(m, 0.0) + n * molar_mass(m)
            known += 100.0 * (el["Cu"] + el["Fe"] + el["S"])
            report["mineral_allocation"] = alloc
            report["basis"] = "elemental+oxide assay expanded by bounded normative allocation"
            if not alloc["feasible"]:
                report["warnings"].append("mineral allocation infeasible within tolerance; "
                                          "choose another Cu-mineral preference or supply mineralogy")
            if alloc["fe3o4_added_O_kg_per_kg"] > 1e-6:
                report["adjustments"].append({"type": "excess Fe allocated as Fe3O4",
                                              "added_O_wt_pct": round(100 * alloc["fe3o4_added_O_kg_per_kg"], 4)})
            for m, d in alloc["preference_deviation"].items():
                if abs(d) > 0.02:
                    report["adjustments"].append({"type": "Cu-mineral split deviates from preference",
                                                  "mineral": m, "deviation_frac_of_Cu": round(d, 4)})
        else:
            for sp in ("Cu2S", "FeS", "CuSO4"):
                if sp in a:
                    species_kg[sp] = species_kg.get(sp, 0.0) + a[sp] / 100.0
                    known += a[sp]
        for ox in OXIDES:
            if ox in a:
                species_kg[ox] = species_kg.get(ox, 0.0) + a[ox] / 100.0
                known += a[ox]
    for el in MINORS:
        if el in a:
            species_kg[el] = species_kg.get(el, 0.0) + a[el] / 100.0
            known += a[el]
    for key, el in PRECIOUS_GPT.items():
        if key in a:
            w = a[key] / 1.0e6  # g/t -> kg/kg
            species_kg[el] = species_kg.get(el, 0.0) + w
            known += 100.0 * w
    if lot.mineralogy_wt_pct is None:
        pass
    closure = known + report.get("mineral_allocation", {}).get("fe3o4_added_O_kg_per_kg", 0.0) * 100.0
    report["closure_sum_wt_pct"] = round(closure, 4)
    rem = 100.0 - closure
    if rem > 1e-6:
        species_kg["OTHER"] = species_kg.get("OTHER", 0.0) + rem / 100.0
        report["adjustments"].append({"type": "unassayed remainder tracked as OTHER pool",
                                      "wt_pct": round(rem, 4)})
    elif rem < -0.5:
        report["warnings"].append(f"assay over-closes by {-rem:.3f} wt% (not normalised; reconcile)")
    unknown = [k for k in a if k not in ("Cu", "Fe", "S") + tuple(OXIDES) + tuple(MINORS)
               + tuple(PRECIOUS_GPT) + ("Cu2S", "FeS", "CuSO4")]
    if unknown:
        report["warnings"].append(f"unsupported assay keys kept in record only: {unknown}")
    report["species_kg_per_kg_dry"] = species_kg
    report["moisture_wt_pct_wet"] = lot.moisture_wt_pct
    return report


def _el_count(sid, el):
    from app.physics.thermo_data import SPECIES
    return SPECIES[sid]["elements"].get(el, 0)


def wet_to_dry(wet_kgps: float, moisture_wt_pct: float) -> float:
    return wet_kgps * (1.0 - moisture_wt_pct / 100.0)


def water_with_dry(dry_kgps: float, moisture_wt_pct: float) -> float:
    m = moisture_wt_pct / 100.0
    return dry_kgps * m / (1.0 - m) if m < 1 else float("inf")


def validate_lot(lot: MaterialLot) -> list[dict]:
    msgs = []
    for k, v in lot.assay_wt_pct.items():
        if not np.isfinite(v):
            msgs.append({"field": k, "level": "error", "msg": "non-finite assay value"})
        elif v < 0:
            msgs.append({"field": k, "level": "error", "msg": "negative assay value"})
        elif v > 100 and not k.endswith("_gpt"):
            msgs.append({"field": k, "level": "error", "msg": "assay above 100 wt%"})
    if not (0 <= lot.moisture_wt_pct < 30):
        msgs.append({"field": "moisture_wt_pct", "level": "error", "msg": "moisture outside 0-30 wt%"})
    d = lot.psd_um
    if not (0 < d.get("D10", 1) <= d.get("D50", 2) <= d.get("D90", 3)):
        msgs.append({"field": "psd_um", "level": "error", "msg": "PSD must satisfy 0 < D10 <= D50 <= D90"})
    s = sum(v for k, v in lot.assay_wt_pct.items() if not k.endswith("_gpt"))
    if s > 100.5:
        msgs.append({"field": "assay_wt_pct", "level": "warning", "msg": f"assay sums to {s:.2f} wt% (> 100)"})
    if lot.kind == "concentrate" and lot.mineralogy_wt_pct is None:
        rep = expand_lot(lot)
        if not rep.get("mineral_allocation", {}).get("feasible", True):
            msgs.append({"field": "assay_wt_pct", "level": "warning", "msg": "mineral allocation infeasible"})
    return msgs


# ---------------- demo library (SYNTHETIC) ----------------
def demo_library() -> Dict[str, MaterialLot]:
    """Synthetic demonstration materials. NOT plant data."""
    lots = [
        MaterialLot(id="CONC-A", kind="concentrate", lot="DEMO-A-001", moisture_wt_pct=0.25,
                    temperature_C=60.0, psd_um={"D10": 6.0, "D50": 32.0, "D90": 105.0},
                    assay_wt_pct={"Cu": 30.0, "Fe": 28.0, "S": 30.6, "SiO2": 6.2, "Al2O3": 2.6,
                                  "CaO": 1.4, "MgO": 1.2},
                    cu_mineral_pref={"CuFeS2": 0.9, "Cu2S": 0.1},
                    uncertainty_abs_wt_pct={"Cu": 0.3, "Fe": 0.4, "S": 0.4, "SiO2": 0.3},
                    cost_per_t=0.0, inventory_t=20000),
        MaterialLot(id="CONC-B", kind="concentrate", lot="DEMO-B-014", moisture_wt_pct=0.3,
                    temperature_C=60.0, psd_um={"D10": 5.0, "D50": 28.0, "D90": 95.0},
                    assay_wt_pct={"Cu": 24.0, "Fe": 30.5, "S": 32.85, "SiO2": 8.0, "Al2O3": 2.2,
                                  "CaO": 0.8, "MgO": 0.6, "Zn": 0.6, "Pb": 0.2, "As": 0.15,
                                  "Ni": 0.05, "Ag_gpt": 90.0, "Au_gpt": 3.0},
                    cu_mineral_pref={"CuFeS2": 0.95, "Cu5FeS4": 0.05},
                    uncertainty_abs_wt_pct={"Cu": 0.3, "Fe": 0.4, "S": 0.4},
                    inventory_t=15000),
        MaterialLot(id="CONC-C", kind="concentrate", lot="DEMO-C-007", moisture_wt_pct=0.2,
                    temperature_C=60.0, psd_um={"D10": 8.0, "D50": 40.0, "D90": 120.0},
                    assay_wt_pct={"Cu": 38.0, "Fe": 22.0, "S": 29.0, "SiO2": 6.0, "Al2O3": 1.5,
                                  "CaO": 0.8, "MgO": 0.7, "Ag_gpt": 60.0, "Au_gpt": 1.5},
                    cu_mineral_pref={"CuFeS2": 0.6, "Cu5FeS4": 0.25, "Cu2S": 0.15},
                    inventory_t=8000),
        MaterialLot(id="FLUX-SAND", kind="flux", lot="DEMO-SAND", moisture_wt_pct=1.5,
                    temperature_C=40.0, psd_um={"D10": 60.0, "D50": 250.0, "D90": 700.0},
                    assay_wt_pct={"SiO2": 92.0, "Al2O3": 4.0, "CaO": 1.0, "MgO": 0.5,
                                  "FeO": 1.5}),
        MaterialLot(id="FLUX-LIME", kind="flux", lot="DEMO-LIME", moisture_wt_pct=0.5,
                    temperature_C=30.0, psd_um={"D10": 40.0, "D50": 200.0, "D90": 600.0},
                    assay_wt_pct={"CaCO3": 95.0, "SiO2": 2.0, "MgO": 1.5, "Al2O3": 0.5}),
        MaterialLot(id="DUST-REC", kind="dust", lot="DEMO-DUST", moisture_wt_pct=0.0,
                    temperature_C=150.0, psd_um={"D10": 2.0, "D50": 10.0, "D90": 30.0},
                    assay_wt_pct={"Cu2S": 14.0, "Cu2O": 12.0, "CuSO4": 10.0, "FeS": 3.0,
                                  "Fe3O4": 42.0, "SiO2": 11.0, "Al2O3": 3.0, "CaO": 2.0,
                                  "MgO": 2.0, "Zn": 0.6, "Pb": 0.3, "As": 0.1}),
    ]
    return {l.id: l for l in lots}
