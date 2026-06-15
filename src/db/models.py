"""
models.py
=========
SQLAlchemy models for the Maintenance Wizard persistence layer.
Tables: users, files, equipment, diagnoses, feedback, alerts.

Note: big-int primary keys use a portable variant -- BIGINT on PostgreSQL,
INTEGER on SQLite (SQLite only auto-increments INTEGER primary keys).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _big_pk():
    """A big-integer primary key that auto-increments on both Postgres and SQLite."""
    return mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True
    )


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="engineer")  # operator/engineer/supervisor/admin
    password_hash: Mapped[str] = mapped_column(String(255))


class File(Base):
    __tablename__ = "files"
    id: Mapped[int] = _big_pk()
    filename: Mapped[str] = mapped_column(String(255))
    mime: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    size: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    records: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)   # tabular row count
    chunks: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)    # RAG chunks indexed
    uploaded_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    uploader_email: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    origin: Mapped[str] = mapped_column(String(10), default="upload")  # demo | upload
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    status: Mapped[str] = mapped_column(String(20), default="received")  # received/parsed/indexed/failed


class Equipment(Base):
    __tablename__ = "equipment"
    id: Mapped[int] = mapped_column(primary_key=True)
    tag: Mapped[str] = mapped_column(String(60), unique=True)
    type: Mapped[str] = mapped_column(String(60))
    area: Mapped[str] = mapped_column(String(60))
    criticality: Mapped[str] = mapped_column(String(20), default="medium")


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id: Mapped[int] = _big_pk()
    equipment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id"), nullable=True)
    query: Mapped[str] = mapped_column(Text)
    diagnosis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    root_cause: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rul_days: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    risk_level: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    urgency: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    sources_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    model_version: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    thread_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = _big_pk()
    equipment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id"), nullable=True)
    diagnosis_id: Mapped[Optional[int]] = mapped_column(ForeignKey("diagnoses.id"), nullable=True)
    tag: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)  # asset the correction applies to
    correction: Mapped[str] = mapped_column(Text)
    outcome: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = _big_pk()
    equipment_id: Mapped[Optional[int]] = mapped_column(ForeignKey("equipment.id"), nullable=True)
    severity: Mapped[str] = mapped_column(String(20))
    message: Mapped[str] = mapped_column(Text)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
