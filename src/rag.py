"""RAG knowledge layer: corpus with citation metadata + TF-IDF retriever (swap-in ready)."""
from __future__ import annotations
from pathlib import Path
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

STEM_TYPE = {  # map doc filename stem -> equipment_type (manuals + SOPs)
    "manual_ac_motor": "ac_motor", "manual_centrifugal_pump": "centrifugal_pump",
    "manual_blower": "blower", "manual_hydraulic_unit": "hydraulic_unit",
    "sop_motor_bearing": "ac_motor", "sop_motor_overcurrent": "ac_motor",
    "sop_hydraulic_pressure": "hydraulic_unit", "sop_pump_cavitation": "centrifugal_pump",
    "sop_gearbox_oil_analysis": "gearbox", "sop_lubrication": "blower",
}


def build_corpus(data_dir: Path) -> list[dict]:
    chunks = []

    def add(text, source, doc_type, title, equipment_type=""):
        if text and str(text).strip():
            chunks.append({"text": str(text), "source": source, "doc_type": doc_type,
                           "title": title, "equipment_type": equipment_type})

    for md in sorted((data_dir / "knowledge").glob("*.md")):
        text = md.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        dtype = "sop" if md.stem.startswith("sop") else "manual"
        add(text, md.stem, dtype, title, STEM_TYPE.get(md.stem, ""))
    for md in sorted((data_dir / "failure_reports").glob("*.md")):
        text = md.read_text(encoding="utf-8")
        add(text, md.stem, "failure_report", text.splitlines()[0].lstrip("# ").strip())

    mr = data_dir / "maintenance_records.csv"
    if mr.exists():
        for _, r in pd.read_csv(mr).iterrows():
            add(f"{r.get('Type','')}: {r['Findings']}. Parts: {r.get('Parts Replaced','')}.",
                f"WO {r['Work Order']}", "precedent", f"{r['Asset Tag']} - {r['Findings']}")
    inc = data_dir / "incident_records.csv"
    if inc.exists():
        for _, r in pd.read_csv(inc).iterrows():
            add(f"{r['Description']}. Resolution: {r['Resolution']}.",
                r["Incident ID"], "incident", f"{r['Asset Tag']} - {r['Description']}")
    return chunks


class Retriever:
    def __init__(self, chunks):
        self.chunks = chunks
        self.vec = TfidfVectorizer(stop_words="english")
        self.matrix = self.vec.fit_transform([c["text"] for c in chunks]) if chunks else None

    def search(self, query, k=4, doc_types=None, equipment_type=None):
        if self.matrix is None:
            return []
        scores = linear_kernel(self.vec.transform([query]), self.matrix).flatten()
        hits = []
        for i in scores.argsort()[::-1]:
            if scores[i] <= 0:
                continue
            c = self.chunks[i]
            if doc_types and c["doc_type"] not in doc_types:
                continue
            if equipment_type and c["equipment_type"] and c["equipment_type"] != equipment_type:
                continue
            hits.append({**c, "score": float(scores[i])})
            if len(hits) >= k:
                break
        return hits

    @staticmethod
    def citations(hits):
        seen, out = set(), []
        for h in hits:
            if h["title"] not in seen:
                seen.add(h["title"]); out.append(h["title"])
        return out
