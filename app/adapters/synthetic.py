"""Synthetic instrumentation for the simulated plant: noise, dead time,
sampling period, laboratory sampling with release delay, quality flags and
injectable faults (bias, drift, stuck, dropout). Seeded per session.

Every record: tag, event_time (when the process value occurred), sample_time,
ingestion_time (when it became available to the twin), value, unit, quality.
"""
from __future__ import annotations

from collections import deque
from typing import Dict, List

import numpy as np

from app.domain import units as U
from app.services.tags import TAGS, LAB_RELEASE_DELAY_S, LAB_SAMPLE_PERIOD_S

TAGMAP = {t[0]: t for t in TAGS}


def _true_value(tag: str, snap: dict, inputs: dict):
    s = snap
    m = {
        "FSF.FEED.CONC_DRY_TPH": inputs["dry_feed_tph"], "FSF.O2.FLOW_NM3H": inputs["oxygen_Nm3h"],
        "FSF.O2.PURITY_PCT": 100 * inputs["purity"], "FSF.AIR.FLOW_NM3H": inputs["air_Nm3h"],
        "FSF.FLUX.TPH": inputs["flux_tph"], "FSF.FUEL.SETTLER_KGPH": inputs["fuel_kgph"],
        "FSF.RECYCLE.TPH": inputs["recycle_tph"], "FSF.OFFGAS.SO2_DRY_PCT": s.get("SO2_dry_vol_pct"),
        "FSF.OFFGAS.O2_DRY_PCT": s.get("O2_dry_vol_pct"), "FSF.OFFGAS.FLOW_NM3H": s.get("offgas_wet_Nm3h"),
        "FSF.UPTAKE.T_EXIT_C": s.get("T_uptake_exit_C"), "FSF.SETTLER.GAS_T_C": s.get("T_gas_settler_C"),
        "FSF.SHAFT.T_EXIT_C": s.get("T_shaft_exit_C"), "FSF.BATH.LEVEL_M": s.get("bath_level_m"),
        "FSF.MATTE.T_DIP_C": s.get("T_matte_C"), "FSF.SLAG.T_DIP_C": s.get("T_slag_C"),
        "FSF.COOL.TOTAL_DT_K": (s.get("Q_cooling_MW", 0) * 1e6) / (230.0 * 4180.0),
        "FSF.DRAFT_KPAG": -0.05,
        "LAB.MATTE.CU_PCT": s.get("matte_Cu_wt"), "LAB.MATTE.FE_PCT": s.get("matte_Fe_wt"),
        "LAB.SLAG.CU_PCT": s.get("slag_Cu_wt"), "LAB.SLAG.FE3O4_PCT": s.get("slag_Fe3O4_wt"),
        "LAB.SLAG.SIO2_PCT": s.get("slag_SiO2_wt"),
    }
    return m.get(tag)


class SyntheticInstruments:
    def __init__(self, seed: int = 1, dt_s: float = 60.0):
        self.rng = np.random.default_rng(seed + 1000)
        self.dt = dt_s
        self.buf: deque = deque(maxlen=600)  # (t, snapshot) for dead time / lab sampling
        self.pending_lab: List[dict] = []
        self.faults: Dict[str, dict] = {}
        self.last_emit: Dict[str, float] = {}
        self.stuck_val: Dict[str, float] = {}
        self.sample_counter = 0
        self.last_lab_sample = {"matte": -1e9, "slag": -1e9}

    def inject_fault(self, tag: str, kind: str, value: float = 0.0, t_start: float = 0.0, rate_per_h: float = 0.0):
        if tag not in TAGMAP:
            raise ValueError(f"unknown tag {tag}")
        if kind not in ("bias", "drift", "stuck", "dropout", "clear"):
            raise ValueError("fault kind must be bias|drift|stuck|dropout|clear")
        if kind == "clear":
            self.faults.pop(tag, None); self.stuck_val.pop(tag, None); return
        self.faults[tag] = dict(kind=kind, value=value, t_start=t_start, rate_per_h=rate_per_h)

    def _at(self, t: float):
        for tt, sn in reversed(self.buf):
            if tt <= t + 1e-6:
                return sn
        return self.buf[0][1] if self.buf else None

    def measure(self, t: float, snap: dict, tap_events: List[dict]) -> List[dict]:
        self.buf.append((t, snap))
        out = []
        for tag, desc, unit, kind, est, sd, dead, period, lo, hi in TAGS:
            if kind == "lab":
                continue
            if kind == "sporadic":
                if tag in ("FSF.MATTE.T_DIP_C", "FSF.SLAG.T_DIP_C"):
                    phase = "matte" if "MATTE" in tag else "slag"
                    if not any(e["event"] == f"{phase}_tap_open" for e in tap_events):
                        continue
                elif t - self.last_emit.get(tag, -1e9) < period - 1e-6:
                    continue
            src = self._at(t - dead) if dead > 0 else snap
            if src is None:
                continue
            v = _true_value(tag, src, src["inputs"])
            if v is None:
                continue
            v = float(v) + self.rng.normal(0, sd)
            q = "good"
            f = self.faults.get(tag)
            if f and t >= f["t_start"]:
                if f["kind"] == "bias":
                    v += f["value"]
                elif f["kind"] == "drift":
                    v += f["rate_per_h"] * (t - f["t_start"]) / 3600
                elif f["kind"] == "stuck":
                    v = self.stuck_val.setdefault(tag, v)
                elif f["kind"] == "dropout":
                    v, q = None, "bad"
            if v is not None and not (lo <= v <= hi):
                q = "uncertain"
            self.last_emit[tag] = t
            out.append(dict(tag=tag, value=v, unit=unit, quality=q, event_time=t - dead, sample_time=t - dead,
                            ingestion_time=t, estimator_name=est, kind=kind))
        # laboratory: sample at each tap opening and at least every LAB_SAMPLE_PERIOD_S
        # (hourly matte sampling at Chagres, Bergh et al. 2012); release after the
        # configured 1-2 h assay delay
        opened = {e["event"] for e in tap_events}
        for phase, prefix in (("matte", "LAB.MATTE"), ("slag", "LAB.SLAG")):
            if f"{phase}_tap_open" in opened or t - self.last_lab_sample[phase] >= LAB_SAMPLE_PERIOD_S - 1e-6:
                self.last_lab_sample[phase] = t
                self.sample_counter += 1
                vals = {}
                for tag, *_rest in TAGS:
                    if tag.startswith(prefix):
                        tv = _true_value(tag, snap, snap["inputs"])
                        vals[tag] = None if tv is None else float(tv) + self.rng.normal(0, TAGMAP[tag][5])
                self.pending_lab.append(dict(sample_id=f"S{self.sample_counter:05d}-{phase}", material=phase,
                                             sample_time=t, release_time=t + LAB_RELEASE_DELAY_S[prefix],
                                             values=vals))
        rel = [p for p in self.pending_lab if p["release_time"] <= t + 1e-6]
        self.pending_lab = [p for p in self.pending_lab if p["release_time"] > t + 1e-6]
        for p in rel:
            for tag, v in p["values"].items():
                f = self.faults.get(tag)
                q = "good"
                if f and f["kind"] == "bias" and t >= f["t_start"]:
                    v = v + f["value"]
                out.append(dict(tag=tag, value=v, unit=TAGMAP[tag][2], quality=q, event_time=p["sample_time"],
                                sample_time=p["sample_time"], ingestion_time=t, estimator_name=TAGMAP[tag][4],
                                kind="lab", sample_id=p["sample_id"], release_time=p["release_time"]))
        return out
