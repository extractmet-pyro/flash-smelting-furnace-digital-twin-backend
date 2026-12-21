"""Append-only audit trail for configuration changes, recommendation decisions,
model promotions, imports and security-relevant events."""
from __future__ import annotations

import logging

from app.db.models import AuditRow
from app.db.session import SessionLocal

log = logging.getLogger("fsf.audit")


def audit(user: dict, action: str, target: str = "", detail: dict | None = None, request_id: str = ""):
    try:
        with SessionLocal() as s:
            s.add(AuditRow(user=user.get("user"), role=user.get("role"), action=action, target=target,
                           detail=detail or {}, request_id=request_id))
            s.commit()
    except Exception as exc:  # pragma: no cover
        log.error("audit write failed: %s", exc)
    log.info("audit user=%s action=%s target=%s", user.get("user"), action, target)


def recent(limit: int = 200):
    with SessionLocal() as s:
        rows = s.query(AuditRow).order_by(AuditRow.id.desc()).limit(limit).all()
        return [dict(id=r.id, at=r.at.isoformat() if r.at else None, user=r.user, role=r.role, action=r.action,
                     target=r.target, detail=r.detail) for r in rows]
