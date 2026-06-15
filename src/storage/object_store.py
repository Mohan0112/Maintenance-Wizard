"""
object_store.py
===============
Content-addressed object store for raw uploaded files. Local filesystem now,
S3/MinIO-ready interface. Files are stored under a sha256-derived path and deduped
automatically -- re-uploading the same bytes is a no-op.

Config:
    OBJECT_STORE_DIR   default "./object_store"
    ENV                default "dev"
"""
from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

OBJECT_STORE_DIR = Path(os.getenv("OBJECT_STORE_DIR", "./object_store"))
ENV = os.getenv("ENV", "dev")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def put_bytes(data: bytes, original_name: str) -> dict:
    """Store raw bytes content-addressed.
    Returns {path, sha256, size, deduped}."""
    digest = _sha256_bytes(data)
    now = datetime.utcnow()
    rel = Path(ENV) / "uploads" / f"{now:%Y}" / f"{now:%m}" / f"{digest}__{original_name}"
    dest = OBJECT_STORE_DIR / rel
    if dest.exists():
        return {"path": str(dest), "sha256": digest, "size": len(data), "deduped": True}
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return {"path": str(dest), "sha256": digest, "size": len(data), "deduped": False}


def put_file(src_path: str, original_name: Optional[str] = None) -> dict:
    """Store a file from disk; see put_bytes for the return shape."""
    p = Path(src_path)
    return put_bytes(p.read_bytes(), original_name or p.name)


def get_path(sha256: str) -> Optional[str]:
    """Return the stored path for a given content hash, or None if absent."""
    for p in OBJECT_STORE_DIR.rglob(f"{sha256}__*"):
        return str(p)
    return None
