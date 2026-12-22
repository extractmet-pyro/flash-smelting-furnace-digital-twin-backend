"""Runtime configuration from environment variables (see .env.example)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from typing import List

DEFAULT_DEMO_USERS = "viewer:viewer-demo:viewer,operator:operator-demo:operator,engineer:engineer-demo:engineer,admin:admin-demo:admin"


@dataclass
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./fsf_twin.db"))
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", ""))
    cors_origins: List[str] = field(default_factory=lambda: [o.strip() for o in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173").split(",") if o.strip()])
    demo_users: str = field(default_factory=lambda: os.getenv("DEMO_USERS", ""))
    # AUTH_MODE=open  -> no login: every request gets OPEN_ACCESS_ROLE (password-free demo desk)
    # AUTH_MODE=login -> username/password from DEMO_USERS, role-based access
    auth_mode: str = field(default_factory=lambda: os.getenv("AUTH_MODE", "open").strip().lower())
    open_access_role: str = field(default_factory=lambda: os.getenv("OPEN_ACCESS_ROLE", "admin").strip().lower())
    demo_open_access: bool = field(default_factory=lambda: os.getenv("DEMO_OPEN_ACCESS", "true").lower() == "true")
    model_registry_dir: str = field(default_factory=lambda: os.getenv("MODEL_REGISTRY_DIR", "./model_registry"))
    max_sessions: int = field(default_factory=lambda: int(os.getenv("MAX_SESSIONS", "8")))
    max_request_bytes: int = field(default_factory=lambda: int(os.getenv("MAX_REQUEST_BYTES", str(5 * 1024 * 1024))))
    rate_limit_per_min: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MIN", "240")))
    token_ttl_s: int = field(default_factory=lambda: int(os.getenv("TOKEN_TTL_S", "28800")))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    solve_timeout_s: float = field(default_factory=lambda: float(os.getenv("SOLVE_TIMEOUT_S", "60")))
    job_workers: int = field(default_factory=lambda: int(os.getenv("JOB_WORKERS", "2")))

    def __post_init__(self):
        if self.auth_mode not in ("open", "login"):
            raise RuntimeError("AUTH_MODE must be 'open' or 'login'")
        if self.open_access_role not in ("viewer", "operator", "engineer", "admin"):
            raise RuntimeError("OPEN_ACCESS_ROLE must be viewer, operator, engineer or admin")
        if self.auth_mode == "open":
            # No passwords: tokens are only used internally (SSE), so a random key per start is enough.
            if not self.secret_key:
                self.secret_key = "open-" + secrets.token_hex(32)
            if self.app_env == "production" and any(o == "*" for o in self.cors_origins):
                raise RuntimeError("wildcard CORS origin not allowed in production")
            return
        if not self.secret_key:
            if self.app_env == "production":
                raise RuntimeError("SECRET_KEY must be set in production")
            self.secret_key = "dev-only-" + secrets.token_hex(16)
        if not self.demo_users:
            if self.app_env == "production":
                raise RuntimeError("DEMO_USERS must be set explicitly in production (no default passwords)")
            self.demo_users = DEFAULT_DEMO_USERS
        if self.app_env == "production" and any(o == "*" for o in self.cors_origins):
            raise RuntimeError("wildcard CORS origin not allowed in production")

    def users(self) -> dict:
        out = {}
        for item in self.demo_users.split(","):
            parts = item.strip().split(":")
            if len(parts) == 3:
                out[parts[0]] = {"password": parts[1], "role": parts[2]}
        return out


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
