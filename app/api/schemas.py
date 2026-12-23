"""Pydantic request schemas (responses are documented JSON dicts; see
docs/API_Reference.md and /docs OpenAPI)."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class LoginReq(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class BlendLot(BaseModel):
    lot_id: str
    fraction: float = Field(ge=0, le=1)


class SteadyReq(BaseModel):
    case_id: str = "DEMO-BASE"
    preset: Literal["FSF-S", "FSF-M", "FSF-L"] = "FSF-M"
    dry_concentrate_tph: float = Field(100.0, gt=0, le=400)
    blend_lots: List[BlendLot] = Field(default_factory=lambda: [BlendLot(lot_id="CONC-A", fraction=1.0)])
    flux_tph: float = Field(10.5, ge=0, le=100)
    flux_lot_id: str = "FLUX-SAND"
    limestone_tph: float = Field(0.0, ge=0, le=30)
    recycle_dry_tph: float = Field(6.0, ge=0, le=60)
    recycle_lot_id: str = "DUST-REC"
    recycle_mode: Literal["fixed", "closed_loop"] = "fixed"
    purge_frac: float = Field(0.0, ge=0, le=1)
    oxygen_stream_Nm3h: float = Field(14100.0, ge=0, le=80000)
    oxygen_purity_mol_frac: float = Field(0.95, ge=0.5, le=1.0)
    air_stream_Nm3h: float = Field(18000.0, ge=0, le=100000)
    distribution_air_Nm3h: float = Field(1500.0, ge=0, le=20000)
    leakage_air_Nm3h: float = Field(4500.0, ge=0, le=40000)
    shaft_fuel_kgph: float = Field(0.0, ge=0, le=3000)
    settler_burner_fuel_kgph: float = Field(60.0, ge=0, le=5000)
    settler_burner_lambda: float = Field(1.05, ge=0.8, le=2.0)
    feed_temp_C: float = Field(60.0, ge=0, le=99)
    gas_preheat_C: float = Field(25.0, ge=0, le=500)
    geometry: Dict[str, Any] = Field(default_factory=dict)
    params: Dict[str, Any] = Field(default_factory=dict)
    lots_override: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

    @field_validator("blend_lots")
    @classmethod
    def blend_sum(cls, v):
        s = sum(b.fraction for b in v)
        if abs(s - 1.0) > 1e-6:
            raise ValueError(f"blend fractions must sum to 1 (got {s:.6f})")
        return v

    def to_input_dict(self):
        d = self.model_dump()
        d["blend_lots"] = [b.model_dump() for b in self.blend_lots]
        return d


class InverseReq(BaseModel):
    base: SteadyReq = Field(default_factory=SteadyReq)
    targets: Dict[str, float] = Field(default_factory=lambda: {"matte_grade_Cu_wt": 62.0, "T_matte_C": 1255.0,
                                                              "slag_Fe_SiO2_elemental": 1.40})
    free_vars: Optional[List[str]] = None
    enrichment_pref_pct: float = Field(53.5, ge=21, le=100)
    n_starts: int = Field(3, ge=1, le=6)


class SweepReq(BaseModel):
    base: SteadyReq = Field(default_factory=SteadyReq)
    variable: str = "oxygen_stream_Nm3h"
    values: List[float] = Field(min_length=2, max_length=25)
    outputs: List[str] = Field(default_factory=lambda: ["matte_grade_Cu_wt", "T_matte_C", "slag_Cu_total_wt"])


class SimCreate(BaseModel):
    preset: Literal["FSF-S", "FSF-M", "FSF-L"] = "FSF-M"
    inputs: Dict[str, Any] = Field(default_factory=dict)
    dt_s: float = Field(60.0, ge=10, le=600)
    seed: int = 42
    mismatch: bool = True
    scenario: str = "baseline"
    mpc_enabled: bool = False
    mpc_auto_apply: bool = False


class StepReq(BaseModel):
    n: int = Field(1, ge=1, le=240)


class RunReq(BaseModel):
    speed: float = Field(2.0, ge=0.1, le=50)


class InputsReq(BaseModel):
    changes: Dict[str, float]


class FaultReq(BaseModel):
    tag: str
    kind: Literal["bias", "drift", "stuck", "dropout", "clear"]
    value: float = 0.0
    rate_per_h: float = 0.0


class DecisionReq(BaseModel):
    recommendation_id: str
    decision: Literal["accept", "reject"]
    note: str = Field("", max_length=500)


class MPCToggle(BaseModel):
    enabled: bool
    auto_apply: bool = False


class BlendReq(BaseModel):
    lot_ids: List[str] = Field(default_factory=lambda: ["CONC-A", "CONC-B", "CONC-C"])
    feed_tph: float = Field(100.0, gt=0)
    horizon_h: float = Field(168.0, gt=0)
    limits: Dict[str, List[Optional[float]]] = Field(default_factory=lambda: {
        "Cu": [27.0, None], "SiO2": [None, 8.0], "As": [None, 0.1], "Zn": [None, 0.5], "S_Cu_ratio": [None, 1.25]})
    objective: Literal["max_cu", "min_cost"] = "max_cu"


class ReconcileReq(BaseModel):
    measured: Optional[Dict[str, Any]] = None
    base: SteadyReq = Field(default_factory=SteadyReq)
    noise_seed: int = 3


class CalibrateReq(BaseModel):
    parameters: List[str] = Field(default_factory=lambda: ["heat_loss_multiplier", "overox_scale"])
    n_windows: int = Field(4, ge=1, le=12)
    max_nfev: int = Field(15, ge=3, le=60)


class TrainReq(BaseModel):
    targets: List[str] = Field(default_factory=lambda: ["matte_Cu_lab", "slag_Cu_lab", "slag_Fe3O4_lab", "T_matte_dip"])
    seed: int = 0


class ModelStatusReq(BaseModel):
    status: Literal["candidate", "approved", "retired"]
    note: str = ""


class PredictReq(BaseModel):
    target: str
    features: Dict[str, float]
    physics_prediction: float
    model_id: Optional[str] = None


class MPCRecommendReq(BaseModel):
    session_id: Optional[str] = None
    config: Optional[Dict[str, Any]] = None


class BenchmarkReq(BaseModel):
    hours: float = Field(4.0, ge=0.5, le=24)
    scenario: str = "blend_change"
    strategies: List[Literal["open_loop", "pi_baseline", "mpc"]] = Field(
        default_factory=lambda: ["open_loop", "pi_baseline", "mpc"])
    seed: int = 7


class TornadoReq(BaseModel):
    base: SteadyReq = Field(default_factory=SteadyReq)
    outputs: List[str] = Field(default_factory=lambda: ["matte_grade_Cu_wt", "T_matte_C", "slag_Cu_total_wt",
                                                        "slag_Fe3O4_wt"])
    rel_change: float = Field(0.05, gt=0, le=0.3)


class AlarmAction(BaseModel):
    code: str
    shelve_minutes: Optional[float] = Field(None, ge=1, le=480)


class MaterialReq(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.\-]+$")
    kind: Literal["concentrate", "flux", "dust", "secondary"]
    source: str = "USER"
    lot: str = ""
    timestamp_utc: str = ""
    moisture_wt_pct: float = Field(0.3, ge=0, lt=30)
    temperature_C: float = Field(25.0, ge=-20, le=300)
    psd_um: Dict[str, float] = Field(default_factory=lambda: {"D10": 8.0, "D50": 35.0, "D90": 110.0})
    assay_wt_pct: Dict[str, float]
    mineralogy_wt_pct: Optional[Dict[str, float]] = None
    cu_mineral_pref: Dict[str, float] = Field(default_factory=lambda: {"CuFeS2": 0.9, "Cu2S": 0.1})
    uncertainty_abs_wt_pct: Dict[str, float] = Field(default_factory=dict)
    cost_per_t: float = 0.0
    inventory_t: float = 1e9
    provenance: str = "user-entered"
