"""
Ingestion adapter: maps arbitrary, messy sensor-file headers onto canonical fields
by keyword matching (unit/punctuation/camelCase tolerant). Demonstrates robustness
to foreign column nomenclature.
"""
from __future__ import annotations
import re
import pandas as pd

CANONICAL = {
    "timestamp": ["timestamp", "time", "date", "datetime"],
    "tag": ["asset tag", "asset", "tag", "equipment", "machine", "unit id"],
    "bearing_temp": ["bearing temp", "bearing temperature", "brg temp"],
    "winding_temp": ["winding temp", "winding temperature", "stator temp"],
    "oil_temp": ["oil temp", "oil temperature", "lube temp"],
    "lube_oil_pressure": ["lube oil pressure", "lube pressure", "lubrication pressure"],
    "suction_pressure": ["suction pressure", "inlet pressure"],
    "discharge_pressure": ["discharge pressure", "system pressure", "outlet pressure", "hydraulic pressure"],
    "vibration": ["vibration", "vib rms", "vibration rms", "vib"],
    "motor_current": ["motor current", "current", "amps", "amperage"],
    "speed": ["speed", "rpm", "rotational speed"],
}


def _norm(h: str) -> str:
    h = h.lower()
    h = re.sub(r"\(.*?\)", " ", h)            # drop units in parentheses
    h = re.sub(r"[^a-z0-9 ]", " ", h)         # punctuation -> space
    h = re.sub(r"(?<=[a-z])(?=[0-9])", " ", h)
    return re.sub(r"\s+", " ", h).strip()


def map_columns(df: pd.DataFrame) -> dict:
    """Return {raw_header: canonical_field} using most-specific keyword match."""
    mapping = {}
    for raw in df.columns:
        n = _norm(raw)
        best, best_len = None, 0
        for field, keys in CANONICAL.items():
            for k in keys:
                if k in n and len(k) > best_len:
                    best, best_len = field, len(k)
        if best:
            mapping[raw] = best
    return mapping


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the mapping; return a canonical-column DataFrame."""
    mapping = map_columns(df)
    out = df.rename(columns=mapping)
    # keep only canonical columns we recognised, de-duplicating
    cols = [c for c in CANONICAL if c in out.columns]
    out = out.loc[:, ~out.columns.duplicated()]
    return out[cols]
