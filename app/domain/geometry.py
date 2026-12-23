"""Furnace geometry, refractory linings and cooling configuration.

Presets are ILLUSTRATIVE demo geometries sized for nominal dry-feed capacities;
they are not OEM designs and must be replaced by site drawings.
Refractory conductivities are representative magnitudes at service temperature
(demo values, uncertainty ~ +/-30 %) and are constant per layer.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List

REFRACTORY_LIBRARY = {
    "magnesia-chrome brick": {"k": 3.0, "rho": 3100, "cp": 1100, "max_T_C": 1750},
    "chrome-magnesite brick": {"k": 2.2, "rho": 3200, "cp": 1050, "max_T_C": 1700},
    "fireclay brick": {"k": 1.2, "rho": 2200, "cp": 1000, "max_T_C": 1400},
    "insulating castable": {"k": 0.45, "rho": 1100, "cp": 1000, "max_T_C": 1200},
    "dense castable": {"k": 1.5, "rho": 2400, "cp": 1000, "max_T_C": 1500},
    "steel shell": {"k": 45.0, "rho": 7850, "cp": 500, "max_T_C": 450},
    "copper cooling element": {"k": 380.0, "rho": 8900, "cp": 385, "max_T_C": 250},
}


def _L(material, t):
    return {"material": material, "thickness_m": t, "k_W_mK": REFRACTORY_LIBRARY[material]["k"]}


@dataclass
class Region:
    name: str
    inner: str  # gas_shaft | gas_settler | slag | matte | gas_uptake
    layers: List[dict]
    cooled_fraction: float = 0.0  # area fraction with water-cooled copper elements
    h_out_W_m2K: float = 10.0  # shell-side convection
    emissivity: float = 0.85
    water_flow_kg_s: float = 0.0  # cooling water for this region's elements
    # Gas-side accretion on cooled elements: if set, a dust/slag accretion grows on
    # the cooled part until its hot face reaches this temperature (degC). Published
    # reaction-shaft wall hot face ~1200 degC, accretion at its melting-solidifying
    # temperature 1100-1200 degC (Taskinen & Jokilaakso 2021).
    accretion_hot_face_C: float | None = None


@dataclass
class FurnaceGeometry:
    preset: str = "FSF-M (100 t/h dry concentrate, illustrative)"
    design_dry_feed_tph: float = 100.0
    shaft_diameter_m: float = 6.4
    shaft_height_m: float = 7.0
    settler_length_m: float = 24.0
    settler_width_m: float = 7.5
    settler_height_m: float = 3.6
    uptake_diameter_m: float = 4.6
    uptake_height_m: float = 11.0
    matte_depth_m: float = 0.70   # design average level
    slag_depth_m: float = 0.50
    matte_taphole_m: float = 0.15
    slag_taphole_m: float = 0.95
    matte_taphole_diameter_m: float = 0.075
    slag_taphole_diameter_m: float = 0.11
    ambient_C: float = 30.0
    cooling_water_in_C: float = 35.0
    regions: Dict[str, Region] = field(default_factory=dict)

    def __post_init__(self):
        if not self.regions:
            self.regions = default_regions()
        else:
            self.regions = {k: (v if isinstance(v, Region) else Region(**v)) for k, v in self.regions.items()}

    # ---- derived quantities ----
    @property
    def hearth_area_m2(self):
        return self.settler_length_m * self.settler_width_m

    @property
    def settler_perimeter_m(self):
        return 2 * (self.settler_length_m + self.settler_width_m)

    @property
    def shaft_area_m2(self):
        return math.pi * self.shaft_diameter_m ** 2 / 4

    @property
    def uptake_area_m2(self):
        return math.pi * self.uptake_diameter_m ** 2 / 4

    def region_areas(self, h_matte=None, h_slag=None) -> Dict[str, float]:
        hm = self.matte_depth_m if h_matte is None else h_matte
        hs = self.slag_depth_m if h_slag is None else h_slag
        gas_h = max(self.settler_height_m - hm - hs, 0.1)
        return {
            "shaft_wall": math.pi * self.shaft_diameter_m * self.shaft_height_m,
            "shaft_roof": self.shaft_area_m2 * 0.85,
            "settler_roof": max(self.hearth_area_m2 - self.shaft_area_m2 - self.uptake_area_m2, 1.0),
            "settler_gas_walls": self.settler_perimeter_m * gas_h,
            "slag_line": self.settler_perimeter_m * hs,
            "matte_walls": self.settler_perimeter_m * hm,
            "hearth": self.hearth_area_m2,
            "uptake_wall": math.pi * self.uptake_diameter_m * self.uptake_height_m,
        }

    def to_dict(self):
        d = asdict(self)
        a = self.region_areas()
        d["derived"] = {"hearth_area_m2": self.hearth_area_m2, "shaft_area_m2": self.shaft_area_m2,
                        "uptake_area_m2": self.uptake_area_m2, "region_areas_m2": a,
                        "settler_volume_m3": self.hearth_area_m2 * self.settler_height_m,
                        "shaft_volume_m3": self.shaft_area_m2 * self.shaft_height_m}
        return d

    def validate(self) -> list[str]:
        e = []
        if self.slag_taphole_m <= self.matte_taphole_m:
            e.append("slag tap-hole must be above matte tap-hole")
        if self.matte_depth_m + self.slag_depth_m >= self.settler_height_m - 0.3:
            e.append("bath depth leaves < 0.3 m freeboard")
        if self.matte_depth_m >= self.slag_taphole_m:
            e.append("design matte level at/above slag tap-hole (matte would report to slag tap)")
        for name, r in self.regions.items():
            if not r.layers and r.cooled_fraction < 1.0:
                e.append(f"region {name} has no lining layers")
            for L in r.layers:
                if L["thickness_m"] <= 0 or L["k_W_mK"] <= 0:
                    e.append(f"region {name}: non-positive layer thickness/conductivity")
        for v, n in [(self.shaft_diameter_m, "shaft diameter"), (self.settler_length_m, "settler length"),
                     (self.settler_width_m, "settler width"), (self.uptake_diameter_m, "uptake diameter")]:
            if v <= 0:
                e.append(f"{n} must be positive")
        return e


def default_regions() -> Dict[str, Region]:
    return {
        "shaft_wall": Region("shaft_wall", "gas_shaft",
                             [_L("magnesia-chrome brick", 0.30), _L("steel shell", 0.03)],
                             cooled_fraction=0.80, h_out_W_m2K=10.0, water_flow_kg_s=60.0,
                             accretion_hot_face_C=1150.0),
        "shaft_roof": Region("shaft_roof", "gas_shaft",
                             [_L("chrome-magnesite brick", 0.30), _L("insulating castable", 0.10),
                              _L("steel shell", 0.02)], cooled_fraction=0.0),
        "settler_roof": Region("settler_roof", "gas_settler",
                               [_L("magnesia-chrome brick", 0.30), _L("insulating castable", 0.10),
                                _L("steel shell", 0.02)], cooled_fraction=0.25, water_flow_kg_s=25.0),
        "settler_gas_walls": Region("settler_gas_walls", "gas_settler",
                                    [_L("magnesia-chrome brick", 0.35), _L("fireclay brick", 0.115),
                                     _L("steel shell", 0.04)], cooled_fraction=0.30, water_flow_kg_s=20.0),
        "slag_line": Region("slag_line", "slag",
                            [_L("magnesia-chrome brick", 0.35), _L("steel shell", 0.04)],
                            cooled_fraction=0.85, water_flow_kg_s=55.0),
        "matte_walls": Region("matte_walls", "matte",
                              [_L("magnesia-chrome brick", 0.45), _L("fireclay brick", 0.115),
                               _L("steel shell", 0.04)], cooled_fraction=0.0, h_out_W_m2K=15.0),
        "hearth": Region("hearth", "matte",
                         [_L("magnesia-chrome brick", 0.45), _L("fireclay brick", 0.30),
                          _L("dense castable", 0.20), _L("steel shell", 0.04)],
                         cooled_fraction=0.0, h_out_W_m2K=30.0),  # fan-cooled bottom
        "uptake_wall": Region("uptake_wall", "gas_uptake",
                              [_L("magnesia-chrome brick", 0.30), _L("steel shell", 0.03)],
                              cooled_fraction=0.50, water_flow_kg_s=35.0, accretion_hot_face_C=1100.0),
    }


PRESETS = {
    "FSF-S": dict(preset="FSF-S (50 t/h dry concentrate, illustrative)", design_dry_feed_tph=50.0,
                  shaft_diameter_m=5.0, shaft_height_m=6.0, settler_length_m=18.0, settler_width_m=6.0,
                  settler_height_m=3.2, uptake_diameter_m=3.5, uptake_height_m=9.0, matte_depth_m=0.70,
                  slag_depth_m=0.45, matte_taphole_m=0.15, slag_taphole_m=0.92),
    "FSF-M": dict(preset="FSF-M (100 t/h dry concentrate, illustrative)", design_dry_feed_tph=100.0),
    "FSF-L": dict(preset="FSF-L (170 t/h dry concentrate, illustrative)", design_dry_feed_tph=170.0,
                  shaft_diameter_m=7.5, shaft_height_m=7.5, settler_length_m=32.0, settler_width_m=8.5,
                  settler_height_m=4.0, uptake_diameter_m=5.5, uptake_height_m=13.0, matte_depth_m=0.90,
                  slag_depth_m=0.55, matte_taphole_m=0.15, slag_taphole_m=1.15),
}


def geometry_from_preset(name: str = "FSF-M", **overrides) -> FurnaceGeometry:
    base = copy.deepcopy(PRESETS[name])
    base.update(overrides)
    return FurnaceGeometry(**base)
