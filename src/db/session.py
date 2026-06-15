"""
session.py
==========
Engine + session factory. Defaults to SQLite for local dev; set DATABASE_URL to a
Postgres URL for production. `init_db()` creates the schema; `get_session()` is a
FastAPI-style dependency.
"""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .models import Base

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./maintenance.db")

_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, future=True, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def init_db() -> None:
    """Create all tables (dev convenience; use migrations in production)."""
    Base.metadata.create_all(engine)


def get_session():
    """FastAPI dependency: yields a session and closes it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
