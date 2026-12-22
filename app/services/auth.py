"""Token authentication and role-based access control.

AUTH_MODE=open (default) disables login: every request gets OPEN_ACCESS_ROLE.
AUTH_MODE=login enables username/password (DEMO_USERS) and the checks below.

Tokens: HMAC-SHA256 signed, expiring (TOKEN_TTL_S). Bearer header, or a
short-lived `stream_token` query parameter for SSE (EventSource cannot set
headers). Roles: viewer < operator < engineer < admin.
No cookies are used, so CSRF does not apply; CORS uses an explicit allowlist.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Optional

from fastapi import Depends, Header, HTTPException, Query, Request

from app.config import get_settings

ROLE_RANK = {"anonymous": 0, "viewer": 1, "operator": 2, "engineer": 3, "admin": 4}


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue(user: str, role: str, ttl: Optional[int] = None, scope: str = "api") -> str:
    s = get_settings()
    body = {"u": user, "r": role, "exp": int(time.time()) + (ttl or s.token_ttl_s), "s": scope}
    p = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(s.secret_key.encode(), p.encode(), hashlib.sha256).digest())
    return f"{p}.{sig}"


def verify(token: str, scope: str = "api") -> dict:
    s = get_settings()
    try:
        p, sig = token.split(".")
        exp = _b64(hmac.new(s.secret_key.encode(), p.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(exp, sig):
            raise ValueError("bad signature")
        body = json.loads(_unb64(p))
        if body["exp"] < time.time():
            raise ValueError("expired")
        if body.get("s") != scope:
            raise ValueError("wrong scope")
        return body
    except Exception as exc:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": f"invalid token: {exc}"})


def open_mode() -> bool:
    return get_settings().auth_mode == "open"


def login(username: str, password: str) -> dict:
    if open_mode():  # password-free: any name, no password check
        r = get_settings().open_access_role
        name = (username or "open-access").strip() or "open-access"
        return {"access_token": issue(name, r), "token_type": "bearer", "role": r, "user": name,
                "expires_in_s": get_settings().token_ttl_s}
    users = get_settings().users()
    u = users.get(username)
    if not u or not hmac.compare_digest(u["password"], password):
        raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "invalid credentials"})
    return {"access_token": issue(username, u["role"]), "token_type": "bearer", "role": u["role"], "user": username,
            "expires_in_s": get_settings().token_ttl_s}


def current_user(request: Request, authorization: Optional[str] = Header(default=None),
                 stream_token: Optional[str] = Query(default=None)) -> dict:
    if open_mode():  # password-free mode: ignore any (possibly stale) token
        return {"user": "open-access", "role": get_settings().open_access_role}
    if authorization and authorization.lower().startswith("bearer "):
        b = verify(authorization[7:].strip())
        return {"user": b["u"], "role": b["r"]}
    if stream_token:
        b = verify(stream_token, scope="stream")
        return {"user": b["u"], "role": b["r"]}
    if get_settings().demo_open_access:
        return {"user": "anonymous", "role": "viewer"}
    return {"user": "anonymous", "role": "anonymous"}


def require(role: str):
    def dep(user: dict = Depends(current_user)) -> dict:
        if ROLE_RANK.get(user["role"], 0) < ROLE_RANK[role]:
            raise HTTPException(status_code=403 if user["role"] != "anonymous" else 401,
                                detail={"code": "FORBIDDEN", "message": f"requires role '{role}' (you: {user['role']})"})
        return user
    return dep
