"""MPC configuration: MVs, CVs, horizons, economic terms and limits.

All limits below are ILLUSTRATIVE DEMO values. Safety-related limits come from
site engineering and hazard review, never from this demo. An MPC constraint is
an advisory guardrail and NOT a substitute for a safety instrumented function.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field, asdict
from typing import Dict, List

from app.physics.reduced import U_NAMES, Y_NAMES

DEFAULT_MVS = [
    dict(name="dry_concentrate_tph", lo=80.0, hi=115.0, rate=2.0, R=1.0, S=0.5, scale=10.0, enabled=False, ss_weight=1.0,
         dcs_loop="feeder weight controller WIC-101 (setpoint)"),
    dict(name="oxygen_stream_Nm3h", lo=8000.0, hi=21000.0, rate=300.0, R=1.0, S=0.0, scale=1000.0, enabled=True,
         dcs_loop="oxygen flow controller FIC-201 (setpoint)"),
    dict(name="air_stream_Nm3h", lo=4000.0, hi=30000.0, rate=600.0, R=1.0, S=0.0, scale=2000.0, enabled=True,
         dcs_loop="process air flow controller FIC-202 (setpoint)"),
    dict(name="flux_tph", lo=4.0, hi=25.0, rate=0.5, R=1.0, S=0.0, scale=2.0, enabled=True,
         dcs_loop="flux feeder WIC-102 (setpoint)"),
    dict(name="settler_burner_fuel_kgph", lo=0.0, hi=800.0, rate=40.0, R=1.0, S=0.2, scale=100.0, enabled=True,
         dcs_loop="burner management system fuel demand (BMS retains authority)"),
    dict(name="recycle_dry_tph", lo=0.0, hi=12.0, rate=0.5, R=2.0, S=0.5, scale=2.0, enabled=False,
         dcs_loop="dust recycle feeder WIC-103 (setpoint)"),
]
DEFAULT_CVS = [
    dict(name="production_grade_wt", target=62.0, lo=58.0, hi=66.0, Q=4.0, scale=1.0, kind="soft",
         note="soft-sensor of the matte being produced; bath grade lags by hours"),
    dict(name="T_matte_C", target=1255.0, lo=1220.0, hi=1285.0, Q=2.0, scale=10.0, kind="soft",
         note="Chagres target 1255 degC (1230-1280), Bergh et al. 2012"),
    dict(name="slag_Fe_SiO2", target=1.40, lo=1.20, hi=1.50, Q=2.0, scale=0.05, kind="soft",
         note="slag SiO2 29-31 wt%; plant Fe/SiO2 1.0-1.43 (Chagres), orthosilicate limit ~1.7"),
    dict(name="slag_Fe3O4_wt", target=None, lo=None, hi=12.0, Q=0.0, scale=1.0, kind="soft",
         note="poorly observable between assays - bounded soft objective only"),
    dict(name="SO2_dry_vol_pct", target=None, lo=25.0, hi=None, Q=0.0, scale=2.0, kind="soft",
         note="acid-plant minimum strength (demo)"),
    dict(name="offgas_wet_Nm3h", target=None, lo=None, hi=45000.0, Q=0.0, scale=2000.0, kind="hard",
         backoff_frac=0.05,
         note="gas-handling capacity (illustrative) - never softened; MPC plans to 95 % of it (mismatch back-off)"),
    dict(name="bath_level_m", target=None, lo=None, hi=1.45, Q=0.0, scale=0.05, kind="monitor"),
    dict(name="slag_Cu_wt", target=None, lo=None, hi=None, Q=0.0, scale=0.1, kind="economic"),
]


@dataclass
class MPCConfig:
    dt_s: float = 120.0
    prediction_horizon: int = 45     # 90 min at 120 s
    control_moves: int = 8           # move blocks
    terminal_weight: float = 5.0
    slack_quadratic: float = 1.0e3
    slack_linear: float = 1.0e2
    enrichment_min_pct: float = 35.0
    enrichment_max_pct: float = 80.0
    oxygen_purity: float = 0.95
    economic_weight: float = 0.05
    prices: Dict[str, float] = field(default_factory=lambda: {
        "oxygen_per_Nm3": 0.06, "fuel_per_kg": 0.55, "flux_per_t": 25.0, "air_per_Nm3": 0.004,
        "cu_in_slag_per_t": 9000.0, "concentrate_throughput_per_t": 0.0})
    time_budget_s: float = 8.0
    max_data_age_s: float = 600.0
    recommendation_ttl_s: float = 300.0
    relinearize_every: int = 3
    mvs: List[dict] = field(default_factory=lambda: copy.deepcopy(DEFAULT_MVS))
    cvs: List[dict] = field(default_factory=lambda: copy.deepcopy(DEFAULT_CVS))

    def to_dict(self):
        return asdict(self)

    def hash(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()[:12]

    @staticmethod
    def from_dict(d: dict | None) -> "MPCConfig":
        if not d:
            return MPCConfig()
        base = MPCConfig().to_dict()
        base.update(copy.deepcopy(d))
        return MPCConfig(**base)


def validate_config(cfg: MPCConfig) -> List[dict]:
    msgs = []
    names = [m["name"] for m in cfg.mvs]
    if set(names) - set(U_NAMES):
        msgs.append(dict(level="error", field="mvs", msg=f"unknown MV {set(names) - set(U_NAMES)}"))
    for m in cfg.mvs:
        if m["lo"] >= m["hi"]:
            msgs.append(dict(level="error", field=m["name"], msg="lo must be < hi"))
        if m["rate"] <= 0:
            msgs.append(dict(level="error", field=m["name"], msg="rate limit must be positive"))
        if m["R"] < 0 or m.get("S", 0) < 0:
            msgs.append(dict(level="error", field=m["name"], msg="weights must be non-negative"))
    for c in cfg.cvs:
        if c["name"] not in Y_NAMES:
            msgs.append(dict(level="error", field=c["name"], msg="unknown CV"))
        if c.get("lo") is not None and c.get("hi") is not None and c["lo"] >= c["hi"]:
            msgs.append(dict(level="error", field=c["name"], msg="lo must be < hi"))
        if c["kind"] not in ("soft", "hard", "monitor", "economic"):
            msgs.append(dict(level="error", field=c["name"], msg="kind must be soft|hard|monitor|economic"))
        if c["kind"] == "hard" and c.get("Q", 0) > 0:
            msgs.append(dict(level="warning", field=c["name"], msg="hard limit also has tracking weight"))
    if cfg.prediction_horizon < cfg.control_moves:
        msgs.append(dict(level="error", field="horizons", msg="prediction horizon must be >= control moves"))
    if not (10 <= cfg.dt_s <= 900):
        msgs.append(dict(level="error", field="dt_s", msg="sample interval outside 10-900 s"))
    if cfg.prediction_horizon * cfg.dt_s < 1800:
        msgs.append(dict(level="warning", field="horizons", msg="prediction horizon < 30 min (illustrative guidance)"))
    if not (0 < cfg.enrichment_min_pct < cfg.enrichment_max_pct <= 100):
        msgs.append(dict(level="error", field="enrichment", msg="invalid enrichment range"))
    return msgs
