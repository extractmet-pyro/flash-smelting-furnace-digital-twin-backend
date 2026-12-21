"""Alarm management: prioritised rules with deadband/hysteresis, acknowledge,
shelving with expiry and flood suppression. Process alarms here are ADVISORY
twin alarms; they do not replace DCS alarms or protection systems."""
from __future__ import annotations

from typing import Callable, Dict, List

PRIORITIES = ["urgent", "high", "medium", "low", "diagnostic"]


def rules(geom, targets: dict) -> List[dict]:
    st = geom.slag_taphole_m
    return [
        dict(code="MATTE_LEVEL_NEAR_SLAG_TAP", priority="urgent", on=lambda s: s["h_matte_m"] > st - 0.05,
             off=lambda s: s["h_matte_m"] < st - 0.10, msg="Matte level near slag tap-hole - matte may report to slag tap"),
        dict(code="MATTE_LEVEL_HIGH", priority="high", on=lambda s: s["h_matte_m"] > st - 0.12,
             off=lambda s: s["h_matte_m"] < st - 0.17, msg="Matte level high - schedule matte tapping"),
        dict(code="BATH_LEVEL_HIGH", priority="high", on=lambda s: s["bath_level_m"] > geom.settler_height_m - 1.9,
             off=lambda s: s["bath_level_m"] < geom.settler_height_m - 2.0, msg="Total bath level high"),
        dict(code="SLAG_SUPERHEAT_LOW", priority="high", on=lambda s: s["slag_superheat_K"] < 25,
             off=lambda s: s["slag_superheat_K"] > 35, msg="Slag superheat low - accretion / viscous slag risk"),
        dict(code="SLAG_SUPERHEAT_MARGINAL", priority="medium", on=lambda s: s["slag_superheat_K"] < 45,
             off=lambda s: s["slag_superheat_K"] > 55, msg="Slag superheat marginal"),
        dict(code="MATTE_T_LOW", priority="medium", on=lambda s: s["T_matte_C"] < 1180,
             off=lambda s: s["T_matte_C"] > 1190, msg="Matte temperature low"),
        dict(code="MATTE_T_HIGH", priority="medium", on=lambda s: s["T_matte_C"] > 1290,
             off=lambda s: s["T_matte_C"] < 1280, msg="Matte temperature high - refractory wear risk"),
        dict(code="SLAG_FE3O4_HIGH", priority="medium", on=lambda s: s["slag_Fe3O4_wt"] > 12,
             off=lambda s: s["slag_Fe3O4_wt"] < 11, msg="Slag magnetite high"),
        dict(code="SLAG_CU_HIGH", priority="medium", on=lambda s: s["slag_Cu_wt"] > 1.8,
             off=lambda s: s["slag_Cu_wt"] < 1.6, msg="Slag Cu high (losses)"),
        dict(code="SO2_LOW_FOR_ACID_PLANT", priority="low", on=lambda s: (s.get("SO2_dry_vol_pct") or 99) < 25,
             off=lambda s: (s.get("SO2_dry_vol_pct") or 99) > 27, msg="Off-gas SO2 below acid-plant minimum (demo)"),
        dict(code="OFFGAS_FLOW_HIGH", priority="high", on=lambda s: (s.get("offgas_wet_Nm3h") or 0) > 45000,
             off=lambda s: (s.get("offgas_wet_Nm3h") or 0) < 43500, msg="Off-gas flow above gas-handling capacity (illustrative)"),
        dict(code="O2_BREAKTHROUGH", priority="medium", on=lambda s: (s.get("O2_dry_vol_pct") or 0) > 3.0,
             off=lambda s: (s.get("O2_dry_vol_pct") or 0) < 2.5, msg="High off-gas O2 - oxygen utilisation poor"),
        dict(code="GRADE_DEVIATION", priority="low",
             on=lambda s: abs(s["matte_Cu_wt"] - targets.get("grade", 62.0)) > 3.0,
             off=lambda s: abs(s["matte_Cu_wt"] - targets.get("grade", 62.0)) < 2.5, msg="Matte grade off target"),
        dict(code="BALANCE_RESIDUAL", priority="diagnostic",
             on=lambda s: (s.get("balance") or {}).get("max_element_residual_pct", 0) > 0.1,
             off=lambda s: (s.get("balance") or {}).get("max_element_residual_pct", 0) < 0.05,
             msg="Model element-balance residual above criterion"),
    ]


class AlarmManager:
    def __init__(self, geom, targets=None, flood_limit=10):
        self.rules = rules(geom, targets or {})
        self.active: Dict[str, dict] = {}
        self.journal: List[dict] = []
        self.shelved: Dict[str, float] = {}
        self.flood_limit = flood_limit

    def evaluate(self, t: float, snap: dict, extra: List[dict] | None = None) -> List[dict]:
        changes = []
        for r in self.rules:
            c = r["code"]
            try:
                on, off = r["on"](snap), r["off"](snap)
            except Exception:
                continue
            if c in self.active:
                if off:
                    a = self.active.pop(c); a["cleared_t"] = t; self.journal.append(dict(a, event="cleared"))
                    changes.append(dict(a, event="cleared"))
            elif on:
                a = dict(code=c, priority=r["priority"], message=r["msg"], raised_t=t, acked_by=None,
                         shelved=self.shelved.get(c, -1) > t)
                self.active[c] = a
                self.journal.append(dict(a, event="raised")); changes.append(dict(a, event="raised"))
        for e in extra or []:
            c = e["code"]
            if c not in self.active:
                a = dict(code=c, priority=e.get("priority", "low"), message=e["message"], raised_t=t, acked_by=None,
                         shelved=False)
                self.active[c] = a; self.journal.append(dict(a, event="raised")); changes.append(dict(a, event="raised"))
        for c, until in list(self.shelved.items()):
            if until <= t:
                self.shelved.pop(c)
                if c in self.active:
                    self.active[c]["shelved"] = False
        self.journal = self.journal[-2000:]
        return changes

    def ack(self, code: str, user: str) -> bool:
        if code in self.active:
            self.active[code]["acked_by"] = user
            self.journal.append(dict(self.active[code], event="acknowledged"))
            return True
        return False

    def shelve(self, code: str, until_t: float, user: str) -> bool:
        self.shelved[code] = until_t
        if code in self.active:
            self.active[code]["shelved"] = True
        self.journal.append(dict(code=code, event="shelved", until_t=until_t, user=user))
        return True

    def view(self) -> dict:
        order = {p: i for i, p in enumerate(PRIORITIES)}
        act = sorted(self.active.values(), key=lambda a: (order[a["priority"]], -a["raised_t"]))
        visible = [a for a in act if not a["shelved"]]
        return dict(active=visible[:self.flood_limit], suppressed_count=max(len(visible) - self.flood_limit, 0),
                    shelved=[a for a in act if a["shelved"]], journal=self.journal[-100:],
                    counts={p: sum(1 for a in visible if a["priority"] == p) for p in PRIORITIES})
