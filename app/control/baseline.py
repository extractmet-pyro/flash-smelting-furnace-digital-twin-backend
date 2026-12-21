"""Baseline supervisory strategies for MPC benchmarking (simulation only).

PI with feed-forward: O2 from production-grade error (+ feed-proportional
feed-forward), flux from slag Fe/SiO2 error (+ feed-forward), temperature by
split range (settler fuel up when cold; process air up when hot and fuel at
minimum). Velocity form with rate limits, bounds and anti-windup.
"""
from __future__ import annotations

import numpy as np

from app.physics.reduced import U_NAMES

UI = {n: i for i, n in enumerate(U_NAMES)}


class PIBaseline:
    def __init__(self, cfg, u0, targets, dt_s, gains=None):
        self.cfg = cfg
        self.dt = dt_s
        self.t = targets
        self.u = np.asarray(u0, float).copy()
        self.feed0 = u0[UI["dry_concentrate_tph"]]
        self.o2_per_t = u0[UI["oxygen_stream_Nm3h"]] / max(self.feed0, 1e-6)
        self.flux_per_t = u0[UI["flux_tph"]] / max(self.feed0, 1e-6)
        g = gains or {}
        self.kp_o2 = g.get("kp_o2", 120.0); self.ti_o2 = g.get("ti_o2", 2400.0)
        self.kp_fx = g.get("kp_flux", 8.0); self.ti_fx = g.get("ti_flux", 3600.0)
        self.kp_T = g.get("kp_T", 4.0); self.ti_T = g.get("ti_T", 3600.0)
        self.prev_e = {"g": 0.0, "fx": 0.0, "T": 0.0}
        self.bounds = {m["name"]: (m["lo"], m["hi"], m["rate"]) for m in cfg.mvs}

    def _vel(self, key, e, kp, ti):
        du = kp * (e - self.prev_e[key]) + kp * self.dt / ti * e
        self.prev_e[key] = e
        return du

    def step(self, y: dict, feed_tph: float) -> np.ndarray:
        u = self.u.copy()
        # O2: PI on production grade (higher O2 -> higher grade) + feed-forward
        du_o2 = self._vel("g", self.t["production_grade_wt"] - y["production_grade_wt"], self.kp_o2, self.ti_o2)
        du_o2 += self.o2_per_t * (feed_tph - u[UI["dry_concentrate_tph"]])
        u[UI["oxygen_stream_Nm3h"]] += du_o2
        # flux: PI on Fe/SiO2 (more flux -> lower Fe/SiO2) + feed-forward
        du_fx = -self._vel("fx", self.t["slag_Fe_SiO2"] - y["slag_Fe_SiO2"], self.kp_fx, self.ti_fx)
        du_fx += self.flux_per_t * (feed_tph - u[UI["dry_concentrate_tph"]])
        u[UI["flux_tph"]] += du_fx
        # temperature split range
        du_T = self._vel("T", self.t["T_matte_C"] - y["T_matte_C"], self.kp_T, self.ti_T)
        fuel = u[UI["settler_burner_fuel_kgph"]] + du_T * 10.0
        if fuel < 0:
            u[UI["air_stream_Nm3h"]] += -fuel * 8.0
            fuel = 0.0
        u[UI["settler_burner_fuel_kgph"]] = fuel
        u[UI["dry_concentrate_tph"]] = feed_tph
        for n, (lo, hi, rt) in self.bounds.items():
            i = UI[n]
            u[i] = np.clip(u[i], self.u[i] - rt, self.u[i] + rt)
            u[i] = np.clip(u[i], lo, hi)
        self.u = u
        return u
