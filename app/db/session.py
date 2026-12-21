"""SQLAlchemy engine/session. SQLite by default (single instance demo);
PostgreSQL via DATABASE_URL (postgresql+psycopg://...) for deployments."""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings

_engine = None
_Session = None


def _url():
    u = get_settings().database_url
    if u.startswith("postgres://"):
        u = "postgresql+psycopg://" + u[len("postgres://"):]
    elif u.startswith("postgresql://"):
        u = "postgresql+psycopg://" + u[len("postgresql://"):]
    return u


def engine():
    global _engine, _Session
    if _engine is None:
        url = _url()
        kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
        _engine = create_engine(url, future=True, **kw)
        _Session = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def SessionLocal():
    engine()
    return _Session()


def reset_engine():
    global _engine, _Session
    _engine = None
    _Session = None
