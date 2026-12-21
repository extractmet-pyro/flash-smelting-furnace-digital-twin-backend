"""Persistence model. Every record carries timestamps; raw measurements and
reconciled values are stored separately; checkpoints carry a content hash."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Integer, String, Text, Index
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def now():
    return dt.datetime.now(dt.timezone.utc)


class MaterialLotRow(Base):
    __tablename__ = "material_lots"
    id = Column(Integer, primary_key=True)
    lot_id = Column(String(64), index=True, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    kind = Column(String(32), nullable=False)
    record = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), default=now)
    created_by = Column(String(64))


class TagRow(Base):
    __tablename__ = "tags"
    tag = Column(String(80), primary_key=True)
    description = Column(Text)
    unit = Column(String(32))
    kind = Column(String(32))
    meta = Column(JSON)


class MeasurementRow(Base):
    __tablename__ = "measurements"
    id = Column(Integer, primary_key=True)
    session_id = Column(String(64), index=True)
    tag = Column(String(80), index=True)
    event_time = Column(Float)
    ingestion_time = Column(Float)
    sample_time = Column(Float)
    value = Column(Float)
    quality = Column(String(16))
    source = Column(String(32))
    reconciled_value = Column(Float, nullable=True)


class LabAssayRow(Base):
    __tablename__ = "lab_assays"
    id = Column(Integer, primary_key=True)
    session_id = Column(String(64), index=True)
    sample_id = Column(String(64))
    material = Column(String(32))
    sample_time = Column(Float)
    release_time = Column(Float)
    values = Column(JSON)
    quality = Column(String(16))


class SimulationRow(Base):
    __tablename__ = "simulations"
    id = Column(String(64), primary_key=True)
    created_at = Column(DateTime(timezone=True), default=now)
    updated_at = Column(DateTime(timezone=True), default=now)
    owner = Column(String(64))
    status = Column(String(32))
    config = Column(JSON)
    checkpoint = Column(JSON)
    checkpoint_hash = Column(String(80))
    version = Column(Integer, default=0)


class RunRow(Base):
    __tablename__ = "runs"
    id = Column(String(80), primary_key=True)
    kind = Column(String(32))
    created_at = Column(DateTime(timezone=True), default=now)
    owner = Column(String(64))
    config_hash = Column(String(64))
    model_version = Column(String(32))
    summary = Column(JSON)
    status = Column(String(32))


class RecommendationRow(Base):
    __tablename__ = "recommendations"
    id = Column(String(64), primary_key=True)
    session_id = Column(String(64), index=True)
    created_at = Column(DateTime(timezone=True), default=now)
    status = Column(String(32))
    payload = Column(JSON)
    decision = Column(String(16), nullable=True)
    decided_by = Column(String(64), nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)


class AlarmRow(Base):
    __tablename__ = "alarms"
    id = Column(Integer, primary_key=True)
    session_id = Column(String(64), index=True)
    code = Column(String(64))
    priority = Column(String(16))
    message = Column(Text)
    raised_t = Column(Float)
    cleared_t = Column(Float, nullable=True)
    acked_by = Column(String(64), nullable=True)
    shelved_until = Column(Float, nullable=True)


class AuditRow(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    at = Column(DateTime(timezone=True), default=now, index=True)
    user = Column(String(64))
    role = Column(String(16))
    action = Column(String(80))
    target = Column(String(160))
    detail = Column(JSON)
    request_id = Column(String(64))


class JobRow(Base):
    __tablename__ = "jobs"
    id = Column(String(64), primary_key=True)
    kind = Column(String(32))
    status = Column(String(16))
    progress = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), default=now)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    owner = Column(String(64))
    result = Column(JSON, nullable=True)
    error = Column(Text, nullable=True)


class ScenarioRow(Base):
    __tablename__ = "scenarios"
    id = Column(String(64), primary_key=True)
    name = Column(String(120))
    definition = Column(JSON)
    created_at = Column(DateTime(timezone=True), default=now)
    owner = Column(String(64))


Index("ix_meas_session_tag_time", MeasurementRow.session_id, MeasurementRow.tag, MeasurementRow.event_time)
