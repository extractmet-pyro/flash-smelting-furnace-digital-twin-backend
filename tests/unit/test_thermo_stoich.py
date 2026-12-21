import math

import numpy as np
import pytest

from app.physics import thermo
from app.physics.stoichiometry import validate_reactions, dependence_report, A_MAT, stoich_matrix, MW
from app.domain.reactions import REACTIONS


def test_all_reactions_balanced_programmatically():
    r = validate_reactions()
    assert r["all_balanced"], r["unbalanced"]
    assert r["max_mass_residual_kg_per_kmol"] < 1e-9


def test_each_reaction_element_matrix_zero():
    N = stoich_matrix(list(REACTIONS))
    assert np.max(np.abs(A_MAT @ N)) < 1e-12


@pytest.mark.parametrize("pathway", ["detailed", "net"])
def test_core_reactions_independent(pathway):
    rep = dependence_report(pathway)
    assert rep["core_independent"], rep


def test_formation_reference_and_continuity():
    assert abs(thermo.h("O2", 298.15)) < 1e-6
    assert abs(thermo.h("SO2", 298.15) / 1e6 - (-296.84)) < 1e-3  # J/kmol -> kJ/mol
    for sid in ["Cu2S", "FeS", "FeO", "SiO2"]:
        tm = 1200.0
        assert abs(thermo.h(sid, tm + 0.01) - thermo.h(sid, tm - 0.01)) / 0.02 < 2e5  # finite Cp


def test_enthalpy_increases_with_T():
    for sid in ["SO2", "N2", "FeO", "Cu2S", "SiO2"]:
        assert thermo.h(sid, 1500, "liq" if sid not in ("SO2", "N2") else "auto") > thermo.h(sid, 1000, "auto")


def test_fes_oxidation_exothermic_magnitude():
    dh = thermo.delta_h_reaction({"FeS": -2, "O2": -3, "FeO": 2, "SO2": 2}, 298.15) / 1e6  # kJ per 2 mol FeS
    assert -950 < dh < -920


def test_equilibrium_constant_consistency():
    st = {"SO2": -1, "O2": -0.5, "SO3": 1}
    T = 1100.0
    K = thermo.equilibrium_constant(st, T)
    dg = thermo.delta_g_reaction(st, T)
    assert math.isclose(K, math.exp(-dg / (8314.462618 * T)), rel_tol=1e-9)
    assert thermo.equilibrium_constant(st, 1500) < K  # exothermic: K falls with T


def test_slag_and_matte_heat_content_plausible():
    from app.physics.thermo_data import molar_mass
    feo = (thermo.h("FeO", 1523, "liq") - thermo.h("FeO", 298.15, "sol")) / molar_mass("FeO") / 1e3
    cu2s = (thermo.h("Cu2S", 1473, "liq") - thermo.h("Cu2S", 298.15, "sol")) / molar_mass("Cu2S") / 1e3
    assert 900 < feo < 1500  # kJ/kg
    assert 500 < cu2s < 1000
