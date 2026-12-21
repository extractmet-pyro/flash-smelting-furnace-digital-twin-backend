"""Model registry with integrity checks.

* Models are serialised only by this application (joblib) into the registry
  directory; each file's SHA-256 is recorded in the metadata and verified
  before loading. Uploaded model files are never accepted (no untrusted pickle).
* Metadata: feature schema, training-data hash, hyper-parameters, seed,
  version, evaluation report, status (candidate | approved | retired) and the
  approval record. Promotion requires an engineer/admin role (enforced in API).
* The registry directory is configurable (MODEL_REGISTRY_DIR). On Render the
  local filesystem is ephemeral: use a persistent disk or object storage for
  durable registries (see Deployment_Guide.md).
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import time
from typing import Dict, List, Optional

import joblib

from app.ml.gates import OODGate


def _sha(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class Registry:
    def __init__(self, root: str):
        self.root = pathlib.Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _meta_path(self, model_id):
        return self.root / f"{model_id}.json"

    def save(self, result: dict, data_hash: str, created_by: str = "system") -> dict:
        ver = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        model_id = f"{result['target']}-{ver}-s{result['seed']}"
        path = self.root / f"{model_id}.joblib"
        joblib.dump({"models": result["models"], "gate": result["gate"].to_dict(), "features": result["features"],
                     "conformal_margin": result["conformal_margin"]}, path)
        meta = {k: v for k, v in result.items() if k not in ("models", "gate")}
        meta.update(model_id=model_id, file=path.name, sha256=_sha(path), training_data_sha256=data_hash,
                    created_utc=ver, created_by=created_by, status="candidate", approvals=[])
        self._meta_path(model_id).write_text(json.dumps(meta, indent=1, default=str))
        return meta

    def list(self) -> List[dict]:
        out = []
        for p in sorted(self.root.glob("*.json")):
            try:
                m = json.loads(p.read_text())
                out.append({k: m.get(k) for k in ("model_id", "target", "status", "created_utc", "seed",
                                                    "training_data_sha256", "sha256", "data_kind", "approvals")}
                           | {"test_metrics": m.get("metrics", {}).get("test_holdout_campaign", {})})
            except Exception:
                continue
        return out

    def meta(self, model_id: str) -> dict:
        p = self._meta_path(model_id)
        if not p.exists() or p.resolve().parent != self.root:
            raise KeyError(model_id)
        return json.loads(p.read_text())

    def load(self, model_id: str) -> dict:
        m = self.meta(model_id)
        path = (self.root / m["file"]).resolve()
        if path.parent != self.root:
            raise PermissionError("model path outside registry")
        if _sha(path) != m["sha256"]:
            raise PermissionError("model file hash mismatch - refusing to load")
        b = joblib.load(path)
        b["gate"] = OODGate.from_dict(b["gate"])
        b["meta"] = m
        return b

    def set_status(self, model_id: str, status: str, user: str, role: str, note: str = "") -> dict:
        if role not in ("engineer", "admin"):
            raise PermissionError("only engineer/admin may change model status")
        if status not in ("candidate", "approved", "retired"):
            raise ValueError("invalid status")
        m = self.meta(model_id)
        if status == "approved":
            for other in self.list():
                if other["target"] == m["target"] and other["status"] == "approved" and other["model_id"] != model_id:
                    om = self.meta(other["model_id"]); om["status"] = "retired"
                    om["approvals"].append(dict(user=user, action="auto-retired on new approval",
                                                utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
                    self._meta_path(other["model_id"]).write_text(json.dumps(om, indent=1, default=str))
        m["status"] = status
        m["approvals"].append(dict(user=user, role=role, action=status, note=note,
                                   utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
        self._meta_path(model_id).write_text(json.dumps(m, indent=1, default=str))
        return m

    def active(self, target: str) -> Optional[str]:
        c = [m for m in self.list() if m["target"] == target and m["status"] == "approved"]
        if not c:
            c = [m for m in self.list() if m["target"] == target and m["status"] == "candidate"]
        return sorted(c, key=lambda m: m["created_utc"])[-1]["model_id"] if c else None
