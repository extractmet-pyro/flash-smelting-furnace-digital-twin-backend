"""Background jobs (training, calibration, benchmarks, inverse batches) on a
bounded thread pool so the ASGI event loop is never blocked. Jobs expose
progress and cooperative cancellation; results are persisted.

Scaling note: in-process jobs are lost on restart and are not shared between
workers. For multi-instance deployments use an external queue (documented)."""
from __future__ import annotations

import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict

from app.config import get_settings
from app.db.models import JobRow, now
from app.db.session import SessionLocal

_pool = None
_jobs: Dict[str, dict] = {}
_lock = threading.Lock()


def _executor():
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=get_settings().job_workers, thread_name_prefix="job")
    return _pool


def submit(kind: str, fn: Callable, owner: str = "system", **kwargs) -> str:
    jid = f"{kind}-{uuid.uuid4().hex[:10]}"
    st = {"id": jid, "kind": kind, "status": "queued", "progress": 0.0, "cancel": False, "result": None,
          "error": None, "owner": owner}
    with _lock:
        _jobs[jid] = st
    with SessionLocal() as s:
        s.add(JobRow(id=jid, kind=kind, status="queued", owner=owner)); s.commit()

    def progress(f):
        st["progress"] = float(f)

    def cancelled():
        return st["cancel"]

    def run():
        st["status"] = "running"
        try:
            res = fn(progress=progress, cancel=cancelled, **kwargs)
            if st["cancel"]:
                st["status"] = "cancelled"
            else:
                st["result"] = res; st["status"] = "succeeded"; st["progress"] = 1.0
        except Exception as exc:
            st["status"] = "cancelled" if st["cancel"] else "failed"
            st["error"] = f"{type(exc).__name__}: {exc}"
            st["trace"] = traceback.format_exc(limit=5)
        try:
            with SessionLocal() as s:
                r = s.get(JobRow, jid)
                if r:
                    r.status = st["status"]; r.progress = st["progress"]; r.finished_at = now()
                    r.error = st["error"]
                    r.result = _jsonable(st["result"])
                    s.commit()
        except Exception:
            pass

    _executor().submit(run)
    return jid


def _jsonable(x):
    import json
    try:
        return json.loads(json.dumps(x, default=str))
    except Exception:
        return {"note": "result not serialisable"}


def get(jid: str) -> dict | None:
    st = _jobs.get(jid)
    if st:
        return {k: v for k, v in st.items() if k not in ("cancel", "trace")}
    with SessionLocal() as s:
        r = s.get(JobRow, jid)
        if r:
            return {"id": r.id, "kind": r.kind, "status": r.status, "progress": r.progress, "result": r.result,
                    "error": r.error, "owner": r.owner}
    return None


def cancel(jid: str) -> bool:
    st = _jobs.get(jid)
    if not st or st["status"] in ("succeeded", "failed", "cancelled"):
        return False
    st["cancel"] = True
    return True
