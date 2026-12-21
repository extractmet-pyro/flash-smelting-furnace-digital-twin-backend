"""FastAPI application: Flash Smelting Furnace Digital Twin (advisory only).

Security posture: no actuation/write path to any plant system exists in this
code base; all MPC output is advisory and SIMULATION-applied only."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router, train_all, _registry
from app.config import get_settings
from app.db.models import Base
from app.db.session import engine
from app.physics.steady_state import MODEL_VERSION

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(message)s")
log = logging.getLogger("fsf")

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    startup()
    yield


app = FastAPI(lifespan=lifespan, title="Flash Smelting Furnace Digital Twin API", version=MODEL_VERSION,
              description="Copper flash smelting furnace digital twin, process simulator and ADVISORY supervisory "
                          "control. SYNTHETIC DEMO DATA. No plant write path.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type",
                                                                                 "Last-Event-ID"])
_buckets = defaultdict(deque)
_bucket_lock = threading.Lock()


@app.middleware("http")
async def guard(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    request.state.rid = rid
    t0 = time.perf_counter()
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > settings.max_request_bytes:
        return JSONResponse(status_code=413, content={"error": {"code": "TOO_LARGE", "message": "request too large",
                                                                "details": {}, "request_id": rid}})
    ip = request.client.host if request.client else "unknown"
    if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/v1/stream"):
        now = time.time()
        with _bucket_lock:
            q = _buckets[ip]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= settings.rate_limit_per_min:
                return JSONResponse(status_code=429, content={"error": {"code": "RATE_LIMITED",
                                    "message": "too many requests", "details": {}, "request_id": rid}})
            q.append(now)
    resp = await call_next(request)
    resp.headers["X-Request-ID"] = rid
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    log.info(json.dumps({"rid": rid, "method": request.method, "path": request.url.path, "status": resp.status_code,
                         "ms": round(1000 * (time.perf_counter() - t0), 1)}))
    return resp


@app.exception_handler(HTTPException)
async def http_exc(request: Request, exc: HTTPException):
    d = exc.detail if isinstance(exc.detail, dict) else {"code": "HTTP_ERROR", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": {
        "code": d.get("code", "HTTP_ERROR"), "message": d.get("message", ""), "details": d.get("details", {}),
        "request_id": getattr(request.state, "rid", "")}})


@app.exception_handler(RequestValidationError)
async def val_exc(request: Request, exc: RequestValidationError):
    errs = [{"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"error": {"code": "VALIDATION", "message": "request validation failed",
                                                            "details": {"errors": errs},
                                                            "request_id": getattr(request.state, "rid", "")}})


@app.exception_handler(Exception)
async def any_exc(request: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse(status_code=500, content={"error": {"code": "INTERNAL", "message": "internal server error",
                                                            "details": {}, "request_id": getattr(request.state, "rid", "")}})


def startup():
    if os.getenv("AUTO_CREATE_TABLES", "true").lower() == "true":
        Base.metadata.create_all(engine())
    if os.getenv("BOOTSTRAP_ML", "true").lower() == "true":
        try:
            if not _registry().list():
                from app.services import jobs
                jobs.submit("ml_bootstrap", lambda progress, cancel: train_all(
                    ["matte_Cu_lab", "slag_Cu_lab", "slag_Fe3O4_lab", "T_matte_dip"], 0, "bootstrap", progress, cancel))
        except Exception as exc:  # pragma: no cover
            log.error("ML bootstrap failed: %s", exc)


@app.get("/")
def root():
    return {"service": "fsf-digital-twin", "version": MODEL_VERSION, "docs": "/docs", "health": "/api/v1/health",
            "advisory_only": True}


app.include_router(router)
