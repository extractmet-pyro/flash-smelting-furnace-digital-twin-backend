"""Documented reaction library.

Every entry: id, equation (stoichiometry, negative = consumed), zone(s) where it
is applied, phase labels, closure type, validity and reference basis.
Two selectable pathways share one thermochemical reference (formation
enthalpies in app.physics.thermo_data):

  "detailed" - labile-sulfur decomposition then oxidation (R1-R5, R6, ...)
  "net"      - textbook net reactions (N1, N2, R6, ...) - never mixed with the
               detailed decomposition reactions in the same pathway (avoids
               double counting of parallel net/intermediate reactions).

References motivating the reaction set (architecture only, not coefficients):
  Reaction sequences in flash smelting and converting furnaces: an in-depth
  view, Metall. Mater. Trans. B (2021), doi:10.1007/s11663-021-02283-7.
  Copper flash smelting process balance modeling, Metals 10 (2020) 1229,
  doi:10.3390/met10091229.
"""
from __future__ import annotations

REACTIONS = {
    # ---- decomposition of higher sulfides (shaft) ----
    "R1": dict(eq={"CuFeS2": -2, "Cu2S": 1, "FeS": 2, "S2": 0.5}, zone="shaft",
               closure="complete (labile S release above ~830 K)",
               phases="s -> s/l + g", pathway="detailed"),
    "R2": dict(eq={"Cu5FeS4": -1, "Cu2S": 2.5, "FeS": 1, "S2": 0.25}, zone="shaft",
               closure="complete", phases="s -> l + g", pathway="detailed"),
    "R3": dict(eq={"CuS": -2, "Cu2S": 1, "S2": 0.5}, zone="shaft", closure="complete",
               phases="s -> s + g", pathway="detailed"),
    "R4": dict(eq={"FeS2": -1, "FeS": 1, "S2": 0.5}, zone="shaft", closure="complete",
               phases="s -> s + g", pathway="both"),
    "R5": dict(eq={"S2": -1, "O2": -2, "SO2": 2}, zone="shaft/uptake",
               closure="complete in shaft unless O2-limited; residual S2 burns in uptake",
               phases="g", pathway="both"),
    # ---- net alternatives (net pathway only) ----
    "N1": dict(eq={"CuFeS2": -2, "O2": -1, "Cu2S": 1, "FeS": 2, "SO2": 1}, zone="shaft",
               closure="complete", phases="s+g -> l+g", pathway="net",
               note="= R1 + 0.5 R5"),
    "N2": dict(eq={"Cu5FeS4": -1, "O2": -0.5, "Cu2S": 2.5, "FeS": 1, "SO2": 0.5}, zone="shaft",
               closure="complete", phases="s+g -> l+g", pathway="net", note="= R2 + 0.25 R5"),
    "N3": dict(eq={"CuS": -2, "O2": -1, "Cu2S": 1, "SO2": 1}, zone="shaft", closure="complete",
               phases="s+g -> l+g", pathway="net", note="= R3 + 0.5 R5"),
    # ---- oxidation ----
    "R6": dict(eq={"FeS": -2, "O2": -3, "FeO": 2, "SO2": 2}, zone="shaft/settler",
               closure="kinetic (shaft particle model) + oxygen balance",
               phases="l+g -> slag+g", pathway="both"),
    "R7": dict(eq={"FeO": -3, "O2": -0.5, "Fe3O4": 1}, zone="shaft",
               closure="kinetic over-oxidation of fine particles", phases="slag+g -> slag/s",
               pathway="both"),
    "R8": dict(eq={"Cu2S": -2, "O2": -3, "Cu2O": 2, "SO2": 2}, zone="shaft",
               closure="kinetic over-oxidation of fine particles", phases="l+g -> slag+g",
               pathway="both"),
    "R9": dict(eq={"Cu2O": -1, "FeS": -1, "Cu2S": 1, "FeO": 1}, zone="settler",
               closure="equilibrium (reversible) - dissolved Cu2O set by activity closure",
               phases="slag+matte", pathway="both"),
    "R10": dict(eq={"Fe3O4": -3, "FeS": -1, "FeO": 10, "SO2": 1}, zone="settler",
                closure="kinetic approach to equilibrium (CSTR, k_mag)", phases="slag+matte -> slag+g",
                pathway="both"),
    "R12": dict(eq={"SO2": -1, "O2": -0.5, "SO3": 1}, zone="uptake",
                closure="fraction of equilibrium at uptake exit (kinetically limited)",
                phases="g", pathway="both"),
    "R13": dict(eq={"CaCO3": -1, "CaO": 1, "CO2": 1}, zone="shaft", closure="complete",
                phases="s -> s+g", pathway="both"),
    "R14": dict(eq={"CH4": -1, "O2": -2, "CO2": 1, "H2O_g": 2}, zone="shaft/settler burners",
                closure="complete (excess-O2 burners)", phases="g", pathway="both",
                note="example fuel; use the actual fuel assay"),
    "R15": dict(eq={"H2O_l": -1, "H2O_g": 1}, zone="shaft", closure="complete evaporation",
                phases="l -> g", pathway="both"),
    "R16f": dict(eq={"Cu2O": -1, "SO2": -2, "O2": -1.5, "CuSO4": 2}, zone="uptake/WHB",
                 closure="fractional sulfation of dust (demo parameter)", phases="s+g -> s",
                 pathway="both"),
    "R16d": dict(eq={"CuSO4": -2, "Cu2O": 1, "SO2": 2, "O2": 1.5}, zone="shaft",
                 closure="complete decomposition of recycled sulfate", phases="s -> s+g",
                 pathway="both", note="reverse of R16f applied in another zone"),
    "R17": dict(eq={"FeS": -3, "O2": -5, "Fe3O4": 1, "SO2": 3}, zone="uptake",
                closure="oxidation of residual FeS in dust (fraction)", phases="s+g -> s+g",
                pathway="both", note="= 1.5 R6 + R7 (dust only)"),
}

# Reporting-only bookkeeping relation (NOT a balance reaction):
BOOKKEEPING = {"FAY": dict(eq={"FeO": -2, "SiO2": -1, "Fe2SiO4": 1},
                           note="fayalite equivalent for reporting; liquid slag is not pure fayalite")}


def pathway_reactions(pathway: str) -> list[str]:
    if pathway not in ("detailed", "net"):
        raise ValueError("pathway must be 'detailed' or 'net'")
    return [rid for rid, r in REACTIONS.items() if r["pathway"] in (pathway, "both")]
