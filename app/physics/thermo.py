"""Pluggable thermodynamic service.

h_i(T) = dHf,i(298) + int_298^T Cp,i dT + sum(transition enthalpies passed)
on a single formation-enthalpy reference (elements in standard states at
298.15 K). All returned values are per kmol (J/kmol, J/kmol/K).

Phase-state argument:
  "auto" - stable state of the pure substance (melts at its fusion temperature)
  "liq"  - liquid / dissolved state; below the pure melting point the liquid is
           extrapolated with Cp_liq (supercooled-liquid reference used for
           components dissolved in matte or slag). This is a documented
           reduced-order convention, not a solution model.
  "sol"  - solid, extrapolating the last solid Cp segment.
The registry can be replaced by a licensed database through ThermoService.
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, Iterable

from app.domain.units import T_REF_K, R_J_PER_KMOL_K
from app.physics.thermo_data import SPECIES, molar_mass

# Dissolution-enthalpy scaling for refractory oxides dissolved in slag
# (fusion enthalpy of pure Al2O3/CaO/MgO overstates their enthalpy in a
# fayalitic melt). DEMO calibration parameter; uncertainty +/-50 %.
DISSOLUTION_FACTOR = {"Al2O3": 0.5, "CaO": 0.5, "MgO": 0.5}


def _int_cp(a, b, c, t1, t2):
    return a * (t2 - t1) + 0.5 * b * (t2 * t2 - t1 * t1) - c * (1.0 / t2 - 1.0 / t1)


def _int_cp_over_t(a, b, c, t1, t2):
    return a * math.log(t2 / t1) + b * (t2 - t1) - 0.5 * c * (1.0 / (t2 * t2) - 1.0 / (t1 * t1))


def _cp_seg(seg, t):
    _, _, a, b, c = seg
    return a + b * t + c / (t * t)


def _solid_h_s(sid: str, t: float):
    """Solid-branch enthalpy (J/mol, relative to 298 formation) and entropy (J/mol/K)."""
    sp = SPECIES[sid]
    h = sp["hf"]
    s = sp["s298"]
    tcur = T_REF_K
    segs = sp["segs"]
    trans = {round(tt, 3): dh for tt, dh in sp["transitions"]}
    if t <= tcur:
        a, b, c = segs[0][2:]
        return h + _int_cp(a, b, c, tcur, t), s + _int_cp_over_t(a, b, c, tcur, t)
    for i, seg in enumerate(segs):
        lo, hi, a, b, c = seg
        last = i == len(segs) - 1
        top = t if (t <= hi or last) else hi
        if top > tcur:
            h += _int_cp(a, b, c, tcur, top)
            s += _int_cp_over_t(a, b, c, tcur, top)
            tcur = top
        if t <= hi or last:
            break
        dh = trans.get(round(hi, 3))
        if dh:
            h += dh
            s += dh / hi
    return h, s


@lru_cache(maxsize=4096)
def _h_s_mol(sid: str, t: float, state: str):
    sp = SPECIES[sid]
    fus = sp.get("fusion")
    if sp["phase"] in ("g", "pool", "l") or fus is None:
        return _solid_h_s(sid, t)
    tm, dhm = fus
    if sid in DISSOLUTION_FACTOR and state == "liq":
        dhm = dhm * DISSOLUTION_FACTOR[sid]
    want_liq = (state == "liq") or (state == "auto" and t >= tm)
    if not want_liq:
        return _solid_h_s(sid, t)
    hm, sm = _solid_h_s(sid, tm)
    cpl = sp["cp_liq"]
    return hm + dhm + cpl * (t - tm), sm + dhm / tm + cpl * math.log(t / tm)


def h(sid: str, t: float, state: str = "auto") -> float:
    """Molar enthalpy, formation basis, J/kmol."""
    return _h_s_mol(sid, round(float(t), 4), state)[0] * 1000.0


def s(sid: str, t: float, state: str = "auto") -> float:
    """Molar entropy at 1 bar standard state, J/kmol/K."""
    return _h_s_mol(sid, round(float(t), 4), state)[1] * 1000.0


def g(sid: str, t: float, state: str = "auto") -> float:
    """Standard molar Gibbs energy G = H - TS (J/kmol), formation-H reference."""
    hh, ss = _h_s_mol(sid, round(float(t), 4), state)
    return (hh - t * ss) * 1000.0


def cp(sid: str, t: float, state: str = "auto") -> float:
    """Heat capacity J/kmol/K (numerical derivative of h, includes branch)."""
    dt = 0.5
    return (h(sid, t + dt, state) - h(sid, t - dt, state)) / (2 * dt)


def mixture_h(amounts_kmol: Dict[str, float], t: float, state_map: Dict[str, str] | None = None,
              default_state: str = "auto") -> float:
    """Total enthalpy (J) of a set of species at a common temperature."""
    tot = 0.0
    for sid, n in amounts_kmol.items():
        if n == 0.0:
            continue
        st = (state_map or {}).get(sid, default_state)
        tot += n * h(sid, t, st)
    return tot


def mixture_cp(amounts_kmol: Dict[str, float], t: float, default_state: str = "auto") -> float:
    return sum(n * cp(sid, t, default_state) for sid, n in amounts_kmol.items() if n)


def mass_of(amounts_kmol: Dict[str, float]) -> float:
    return sum(n * molar_mass(sid) for sid, n in amounts_kmol.items())


def delta_g_reaction(stoich: Dict[str, float], t: float, states: Dict[str, str] | None = None) -> float:
    """Standard Gibbs energy change of reaction, J per kmol of reaction extent."""
    return sum(nu * g(sid, t, (states or {}).get(sid, "auto")) for sid, nu in stoich.items())


def delta_h_reaction(stoich: Dict[str, float], t: float, states: Dict[str, str] | None = None) -> float:
    return sum(nu * h(sid, t, (states or {}).get(sid, "auto")) for sid, nu in stoich.items())


def equilibrium_constant(stoich: Dict[str, float], t: float, states: Dict[str, str] | None = None) -> float:
    dg = delta_g_reaction(stoich, t, states)
    x = -dg / (R_J_PER_KMOL_K * t)
    return math.exp(max(min(x, 700.0), -700.0))


def solve_temperature(amounts_kmol: Dict[str, float], h_target: float, state_map=None,
                      default_state: str = "auto", t_lo: float = 250.0, t_hi: float = 3500.0) -> float:
    """Invert H(T) = h_target by bisection/secant (monotone H)."""
    f_lo = mixture_h(amounts_kmol, t_lo, state_map, default_state) - h_target
    f_hi = mixture_h(amounts_kmol, t_hi, state_map, default_state) - h_target
    if f_lo > 0:
        return t_lo
    if f_hi < 0:
        return t_hi
    for _ in range(80):
        tm = 0.5 * (t_lo + t_hi)
        fm = mixture_h(amounts_kmol, tm, state_map, default_state) - h_target
        if fm > 0:
            t_hi = tm
        else:
            t_lo = tm
        if t_hi - t_lo < 1e-3:
            break
    return 0.5 * (t_lo + t_hi)


class ThermoService:
    """Facade so that a licensed database adapter can replace the demo registry.

    A replacement must implement h/s/g/cp/equilibrium_constant with the same
    signature and units and declare its provenance via `provenance()`.
    """

    name = "builtin-demo-registry"

    def h(self, sid, t, state="auto"):
        return h(sid, t, state)

    def s(self, sid, t, state="auto"):
        return s(sid, t, state)

    def g(self, sid, t, state="auto"):
        return g(sid, t, state)

    def cp(self, sid, t, state="auto"):
        return cp(sid, t, state)

    def equilibrium_constant(self, stoich, t, states=None):
        return equilibrium_constant(stoich, t, states)

    def provenance(self) -> list[dict]:
        return [dict(species=k, provenance=v["provenance"], note=v["note"],
                     hf_kJ_mol=v["hf"] / 1000.0, s298_J_molK=v["s298"],
                     fusion=v["fusion"], valid_to_K=v["segs"][-1][1])
                for k, v in SPECIES.items()]


class LicensedThermoConnector(ThermoService):  # pragma: no cover - interface only
    """Interface stub for FactSage/HSC/Thermo-Calc. Requires a user-provided valid
    licence and installation; no proprietary data are shipped. Disabled unless
    THERMO_CONNECTOR is configured and the vendor library imports successfully."""

    name = "licensed-connector"

    def __init__(self, *_, **__):
        raise RuntimeError("Licensed thermodynamic connector not configured in this deployment")
