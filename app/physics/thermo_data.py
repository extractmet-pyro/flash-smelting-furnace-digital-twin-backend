"""Thermochemical species registry (demo, self-contained).

Each record holds: element composition, standard formation enthalpy and entropy
at 298.15 K, Kelley-form heat-capacity segments Cp = a + b*T + c/T^2 (J/mol/K),
solid-state transitions, fusion data and a liquid Cp used for dissolved
(supercooled) liquid states in matte/slag.

PROVENANCE AND STATUS - READ BEFORE USE
* "std-tab": values of the magnitude reported in standard compilations
  (NIST-JANAF tables; Barin, Thermochemical Data of Pure Substances; Kubaschewski
  et al., Materials Thermochemistry). They were entered for this demo from those
  compilations' commonly quoted magnitudes and have NOT been re-verified line by
  line against a licensed copy. Verify before engineering use.
* "fit-approx": heat-capacity coefficients approximated so that Cp(298 K) and the
  high-temperature level are close to compiled values; the shape between is
  approximate.
* "synthetic": placeholder for inert pools; not a property of a real substance.
No coefficient here is proprietary database content. A licensed FactSage/HSC/
Thermo-Calc connector can replace this registry through
app.physics.thermo.ThermoService (see docs/Model_Theory_and_Validation.md).
"""
from __future__ import annotations

ATOMIC_MASS = {
    "Cu": 63.546, "Fe": 55.845, "S": 32.06, "O": 15.999, "Si": 28.085,
    "Al": 26.982, "Ca": 40.078, "Mg": 24.305, "C": 12.011, "H": 1.008,
    "N": 14.007, "Zn": 65.38, "Pb": 207.2, "As": 74.922, "Ni": 58.693,
    "Ag": 107.868, "Au": 196.967, "Bi": 208.98, "Sb": 121.76, "X": 100.0,
}
ELEMENTS = list(ATOMIC_MASS.keys())

# helper: segment = (T_low, T_high, a, b, c)
S = {}


def _sp(sid, elements, phase, hf_kj, s298, segs, transitions=(), fusion=None,
        cp_liq=None, prov="std-tab", note=""):
    S[sid] = dict(id=sid, elements=elements, phase=phase, hf=hf_kj * 1000.0,
                  s298=s298, segs=list(segs), transitions=list(transitions),
                  fusion=fusion, cp_liq=cp_liq, provenance=prov, note=note)


# ---- feed sulfides -------------------------------------------------------
_sp("CuFeS2", {"Cu": 1, "Fe": 1, "S": 2}, "s", -194.9, 124.9,
    [(298.15, 830.0, 81.0, 0.050, -2.0e5)], prov="fit-approx",
    note="chalcopyrite; decomposes above ~830 K; Cp shape approximate")
_sp("Cu5FeS4", {"Cu": 5, "Fe": 1, "S": 4}, "s", -371.6, 361.0,
    [(298.15, 1000.0, 241.0, 0.080, -7.0e5)], prov="fit-approx",
    note="bornite; Hf/S298 magnitude per compilations, Cp approximate")
_sp("CuS", {"Cu": 1, "S": 1}, "s", -53.1, 66.5,
    [(298.15, 780.0, 44.35, 0.0110, 0.0)], note="covellite")
_sp("FeS2", {"Fe": 1, "S": 2}, "s", -171.5, 52.9,
    [(298.15, 1000.0, 68.95, 0.0141, -9.87e5)], note="pyrite")
_sp("Cu2S", {"Cu": 2, "S": 1}, "s", -79.5, 120.9,
    [(298.15, 376.0, 81.6, 0.0, 0.0), (376.0, 708.0, 97.3, 0.0, 0.0),
     (708.0, 1400.0, 85.0, 0.0, 0.0)],
    transitions=[(376.0, 3850.0), (708.0, 1170.0)], fusion=(1400.0, 10900.0),
    cp_liq=89.7, note="chalcocite / matte component")
_sp("FeS", {"Fe": 1, "S": 1}, "s", -100.0, 60.3,
    [(298.15, 411.0, 21.7, 0.1105, 0.0), (411.0, 598.0, 72.8, 0.0, 0.0),
     (598.0, 1463.0, 51.0, 0.00995, 0.0)],
    transitions=[(411.0, 2390.0), (598.0, 500.0)], fusion=(1463.0, 32300.0),
    cp_liq=62.55, note="pyrrhotite approximated as stoichiometric FeS")

# ---- oxides / slag ---------------------------------------------------------
_sp("FeO", {"Fe": 1, "O": 1}, "s", -272.0, 60.75,
    [(298.15, 1650.0, 50.80, 0.008614, -3.309e5)], fusion=(1650.0, 24100.0),
    cp_liq=68.2, note="wustite approximated as FeO")
_sp("Fe3O4", {"Fe": 3, "O": 4}, "s", -1118.4, 146.4,
    [(298.15, 848.0, 91.55, 0.2017, 0.0), (848.0, 1870.0, 213.4, 0.0, 0.0)],
    fusion=(1870.0, 138100.0), cp_liq=213.4, note="magnetite; Curie lambda smoothed")
_sp("SiO2", {"Si": 1, "O": 2}, "s", -910.9, 41.5,
    [(298.15, 847.0, 46.94, 0.03431, -11.30e5), (847.0, 1996.0, 60.29, 0.00812, 0.0)],
    transitions=[(847.0, 730.0)], fusion=(1996.0, 9600.0), cp_liq=85.8, note="quartz")
_sp("Al2O3", {"Al": 2, "O": 3}, "s", -1675.7, 50.9,
    [(298.15, 2327.0, 117.49, 0.01038, -37.11e5)], fusion=(2327.0, 111100.0), cp_liq=192.5)
_sp("CaO", {"Ca": 1, "O": 1}, "s", -635.1, 38.1,
    [(298.15, 2845.0, 49.62, 0.00452, -6.95e5)], fusion=(2845.0, 79500.0), cp_liq=62.8)
_sp("MgO", {"Mg": 1, "O": 1}, "s", -601.6, 26.9,
    [(298.15, 3098.0, 42.59, 0.00728, -6.19e5)], fusion=(3098.0, 77400.0), cp_liq=66.9)
_sp("CaCO3", {"Ca": 1, "C": 1, "O": 3}, "s", -1207.6, 91.7,
    [(298.15, 1200.0, 104.52, 0.02192, -25.94e5)], note="calcite (optional flux)")
_sp("Cu2O", {"Cu": 2, "O": 1}, "s", -168.6, 93.1,
    [(298.15, 1517.0, 56.6, 0.0240, 0.0)], fusion=(1517.0, 64800.0), cp_liq=100.0,
    prov="fit-approx")
_sp("CuSO4", {"Cu": 1, "S": 1, "O": 4}, "s", -771.4, 109.2,
    [(298.15, 1000.0, 107.6, 0.018, -1.0e6)], prov="fit-approx",
    note="dust sulfate; decomposes in the shaft")
_sp("Fe2SiO4", {"Fe": 2, "Si": 1, "O": 4}, "s", -1479.9, 145.2,
    [(298.15, 1490.0, 152.8, 0.0392, -28.0e5)], fusion=(1490.0, 92200.0), cp_liq=240.6,
    note="fayalite - REPORTING/BOOKKEEPING ONLY, not a balance species")

# ---- water ------------------------------------------------------------------
_sp("H2O_l", {"H": 2, "O": 1}, "l", -285.83, 69.95,
    [(298.15, 373.15, 75.3, 0.0, 0.0)], note="feed moisture (liquid)")

# ---- gases ------------------------------------------------------------------
_sp("O2", {"O": 2}, "g", 0.0, 205.15, [(298.15, 3000.0, 29.96, 0.004184, -1.674e5)])
_sp("N2", {"N": 2}, "g", 0.0, 191.6, [(298.15, 3000.0, 27.87, 0.004268, 0.0)],
    note="argon lumped with N2 in demo")
_sp("SO2", {"S": 1, "O": 2}, "g", -296.84, 248.2, [(298.15, 2000.0, 43.43, 0.01063, -5.94e5)])
_sp("SO3", {"S": 1, "O": 3}, "g", -395.72, 256.8, [(298.15, 1200.0, 57.15, 0.02735, -12.91e5),
                                                 (1200.0, 2000.0, 82.0, 0.0, 0.0)])
_sp("S2", {"S": 2}, "g", 128.6, 228.2, [(298.15, 2000.0, 36.48, 0.00067, -3.77e5)])
_sp("CO2", {"C": 1, "O": 2}, "g", -393.51, 213.8, [(298.15, 2500.0, 44.14, 0.00904, -8.54e5)])
_sp("H2O_g", {"H": 2, "O": 1}, "g", -241.83, 188.8, [(298.15, 2500.0, 30.00, 0.01071, 0.33e5)])
_sp("CH4", {"C": 1, "H": 4}, "g", -74.6, 186.3, [(298.15, 1500.0, 23.64, 0.04786, -1.92e5)],
    note="example fuel; replace with site fuel assay")

# ---- minor element pools (no speciation; tracked, conserved) --------------------
for _el in ["Zn", "Pb", "As", "Ni", "Ag", "Au", "Bi", "Sb"]:
    _sp(_el, {_el: 1}, "pool", 0.0, 40.0, [(298.15, 3000.0, 25.0, 0.0, 0.0)], prov="synthetic",
        note="minor-element pool: element reference state, speciation NOT modelled")
_sp("OTHER", {"X": 1}, "pool", 0.0, 100.0, [(298.15, 3000.0, 100.0, 0.0, 0.0)], prov="synthetic",
    note="unknown/inert assay remainder tracked as a 100 g/mol pseudo-species")

SPECIES = S
SPECIES_IDS = [k for k in S.keys() if k != "Fe2SiO4"]  # balance species
GAS_SPECIES = ["O2", "N2", "SO2", "SO3", "S2", "CO2", "H2O_g", "CH4"]
MINOR_POOLS = ["Zn", "Pb", "As", "Ni", "Ag", "Au", "Bi", "Sb", "OTHER"]


def molar_mass(sid: str) -> float:
    """kg/kmol"""
    return sum(ATOMIC_MASS[e] * n for e, n in S[sid]["elements"].items())
