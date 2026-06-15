"""Engine: assembles data + ML + RAG + rules. Exposes answer/fleet/equipment/alerts/feedback."""
from __future__ import annotations
import re
from pathlib import Path
import pandas as pd

import config
from src.ingest import normalize, map_columns, CANONICAL
from src.ml import MLLayer

SENSOR_FIELDS = [k for k in CANONICAL if k not in ("timestamp", "tag")]
from src.rag import build_corpus, Retriever
from src.agents import core
from src.agents.llm import get_llm

TRIAGE_CUES = ("which machine", "priority", "prioriti", "attention", "top risk", "rank", "worst")
SPARE_CUES = ("spare", "procure", "procurement", "order now", "parts to order",
              "which parts", "what parts", "to order")
GREETINGS = ("hello", "hi", "hey", "yo", "hiya", "greetings", "good morning",
             "good afternoon", "good evening", "thanks", "thank you")
HELP_CUES = ("what can you do", "who are you", "what do you do", "how do you work",
             "how can you help", "what do you know", "capabilit")

# Delay reasons that are planned/operational (not equipment faults). Anything else in the
# delay log is treated as unplanned downtime attributable to equipment condition.
PLANNED_DELAY = ("routine", "scheduled", "operator break", "material shortage", "changeover")


def _is_greeting(q):
    s = q.strip().lower().rstrip("!.?")
    if s in GREETINGS:
        return True
    return any(c in s for c in HELP_CUES) or s.startswith("help")


def _is_feedback(q):
    return ("actually" in q or "correction" in q or "note that" in q or
            "turned out" in q or "should have" in q or ("not " in q and " but " in q))


def _norm_tag(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def ensure_workspace():
    """Seed the live workspace from the bundled demo dataset on first run."""
    import shutil
    ws = config.WORKSPACE_DIR
    if not ws.exists():
        shutil.copytree(config.DATA_DIR, ws)
    return ws


class Engine:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir) if data_dir else config.WORKSPACE_DIR
        self.llm = get_llm()
        self._load()

    def _load(self):
        """(Re)build all in-memory state from the current data directory. Missing files are
        tolerated so the app stays functional with partial or no data (e.g. after demo clear)."""
        D = self.data_dir
        self.equipment = {}
        eqp = D / "equipment_master.csv"
        if eqp.exists():
            for _, r in pd.read_csv(eqp).iterrows():
                self.equipment[r["Asset Tag"]] = {"tag": r["Asset Tag"], "type": r["Equipment Type"],
                                                  "area": r["Area"], "criticality": r["Criticality"]}
        sp = D / "spare_parts.csv"
        self.spares = pd.read_csv(sp).to_dict("records") if sp.exists() else []
        sr = D / "sensor_readings.csv"
        sensor_df = normalize(pd.read_csv(sr)) if sr.exists() else None
        self.ml = MLLayer(sensor_df)
        self.retriever = Retriever(build_corpus(D))
        self._tag_index = {_norm_tag(t): t for t in self.equipment}
        self.delays = self._load_delays(D)

    def rebuild(self):
        self._load()
        return True

    def _load_delays(self, D):
        """Aggregate UNPLANNED downtime per asset from the delay logs -> delay severity."""
        path = D / "delay_logs.csv"
        out = {}
        if not path.exists():
            return out
        df = pd.read_csv(path)
        for _, r in df.iterrows():
            reason = str(r.get("Delay Reason", "")).lower()
            if any(p in reason for p in PLANNED_DELAY):
                continue
            tag = r.get("Asset Tag")
            mins = int(r.get("Delay Duration (min)", 0) or 0)
            d = out.setdefault(tag, {"unplanned_min": 0, "events": 0, "reasons": {}})
            d["unplanned_min"] += mins
            d["events"] += 1
            key = str(r.get("Delay Reason", "")).strip()
            d["reasons"][key] = d["reasons"].get(key, 0) + 1
        for tag, d in out.items():
            d["top_reason"] = max(d["reasons"], key=d["reasons"].get) if d["reasons"] else None
        return out

    def _delay_note(self, tag):
        d = self.delays.get(tag)
        if not d or d["events"] == 0:
            return None, 0
        note = (f"Operational impact: {d['unplanned_min']} min of unplanned downtime over "
                f"{d['events']} recent stop(s)"
                + (f" (mostly: {d['top_reason']})" if d.get("top_reason") else "") + ".")
        return note, d["unplanned_min"]

    def _find_spare(self, eq_type, part_kw):
        if not part_kw:
            return None
        for s in self.spares:
            if s["Compatible Equipment Type"] == eq_type and part_kw in s["Description"].lower():
                return {"part_no": s["Part No"], "desc": s["Description"],
                        "stock": int(s["Stock Qty"]), "lead": int(s["Lead Time (days)"])}
        return None

    def _resolve_tag(self, query, session):
        nq = _norm_tag(query)
        for nt, tag in self._tag_index.items():
            if nt in nq:
                return tag
        return (session or {}).get("focus")

    def diagnose(self, tag):
        eq = self.equipment[tag]
        a = self.ml.assess(tag)
        delay_note, delay_min = self._delay_note(tag)
        learned = self._learned_notes(tag)
        out = {"tag": tag, "name": eq["type"].replace("_", " ").title(), "type": eq["type"],
               "band": a["band"], "rul_days": a["rul_days"], "driver": a["driver"],
               "abnormal": a["abnormal"], "delay_note": delay_note, "learned": learned}
        if a["band"] in ("normal", "unknown"):
            out["band"] = "normal"
            out.update({"fault": None, "root_cause": None,
                        "risk": core.risk_assess("normal", a["rul_days"], eq["criticality"], None,
                                                 delay_min),
                        "recommendations": [], "sources": [], "spare_note": None, "spare": None})
            return out
        rule = core.diagnose_rule(eq["type"], {m["metric"] for m in a["abnormal"]})
        hits = self.retriever.search(rule["query"], k=4,
                                     doc_types=["manual", "failure_report", "precedent", "incident"],
                                     equipment_type=eq["type"])
        sop_hits = self.retriever.search(rule["query"], k=1, doc_types=["sop"],
                                         equipment_type=eq["type"])
        spare = self._find_spare(eq["type"], rule["part_kw"])
        risk = core.risk_assess(a["band"], a["rul_days"], eq["criticality"], spare, delay_min)
        spare_note = None
        if spare:
            if risk["procure_now"]:
                stock = "OUT OF STOCK" if spare["stock"] == 0 else f"{spare['stock']} in stock"
                spare_note = (f"Spare {spare['part_no']} ({spare['desc']}): {stock}, "
                              f"{spare['lead']}-day lead — ORDER NOW.")
            else:
                spare_note = f"Spare {spare['part_no']}: {spare['stock']} in stock, {spare['lead']}-day lead."
        sources = self.retriever.citations(hits + sop_hits)
        if learned:
            sources = ["Engineer feedback (logged correction)"] + sources
        out.update({"fault": rule["fault"], "root_cause": rule["root_cause"], "risk": risk,
                    "recommendations": rule["steps"],
                    "sources": sources, "spare_note": spare_note, "spare": spare})
        return out

    def answer(self, query, session=None):
        if session is None:
            session = {}
        q = query.lower()
        if _is_greeting(q):
            return {"intent": "help", "tag": None, "answer": self._help_text()}
        if any(c in q for c in TRIAGE_CUES):
            self._log(query, None, None, None, None, None, [])
            return {"intent": "triage", "answer": self._triage_text(), "triage": self._triage()}
        if _is_feedback(q):
            tag = self._resolve_tag(query, session)
            self.feedback(tag, query)
            return {"intent": "feedback", "tag": tag,
                    "answer": f"Noted. I've logged that correction{' for ' + tag if tag else ''}; "
                              f"it will inform future diagnoses for similar cases."}
        tag = self._resolve_tag(query, session)
        if not tag and any(c in q for c in SPARE_CUES):
            return {"intent": "procurement", "tag": None, "answer": self._spares_text()}
        if not tag:
            flagged = sorted(t for t in self.equipment if self.ml.assess(t)["band"] != "normal")
            hint = (" or ask me to prioritise the fleet" if flagged else "")
            return {"intent": "asset", "tag": None,
                    "answer": ("Tell me which machine you'd like me to look at" + hint + ".\n"
                               + ("Currently flagged: " + ", ".join(flagged) + "."
                                  if flagged else "Nothing is flagged right now."))}
        session["focus"] = tag
        a = self.diagnose(tag)
        self._log(query, a["fault"], a["root_cause"], a["rul_days"],
                  a["risk"]["level"], a["risk"]["urgency"], a["sources"])
        return {"intent": "asset", "tag": tag, "analysis": a,
                "answer": core.synthesize(a, self.llm), "session": session}

    def _help_text(self):
        flagged = sorted(t for t in self.equipment if self.ml.assess(t)["band"] != "normal")
        eg = flagged[0] if flagged else next(iter(self.equipment))
        return ("Hi — I'm the Maintenance Wizard. I can:\n"
                "  • Diagnose a machine and explain why (e.g. \"What's wrong with " + eg + "?\")\n"
                "  • Estimate remaining useful life and risk\n"
                "  • Prioritise the fleet (e.g. \"Which machines need attention this week?\")\n"
                "  • Tell you which spares to order now\n"
                "  • Learn from your corrections (e.g. \"On " + eg + " it was actually …\")\n"
                "Every answer cites the manual, SOP or record it's based on.")

    def _spares_text(self):
        items = [a for a in self.recommendations() if a["risk"]["procure_now"] and a.get("spare_note")]
        if not items:
            return "No spares need ordering right now — stock and lead times cover current risks."
        lines = ["Spares to order now (out of stock, or lead time exceeds remaining life):"]
        for a in items:
            lines.append(f"  • {a['tag']} — {a['spare_note']}")
        return "\n".join(lines)

    def _triage(self):
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        rows = []
        for tag, eq in self.equipment.items():
            a = self.diagnose(tag)
            if a["band"] == "normal":
                continue
            rows.append({"tag": tag, "type": eq["type"], "area": eq["area"], "band": a["band"],
                         "risk": a["risk"]["level"], "urgency": a["risk"]["urgency"],
                         "rul_days": a["rul_days"], "fault": a["fault"],
                         "procure_now": a["risk"]["procure_now"],
                         "delay_min": a["risk"].get("delay_min", 0)})
        # priority: risk, then sooner failure, then bigger operational (delay) impact
        rows.sort(key=lambda r: (order[r["risk"]], r["rul_days"] if r["rul_days"] else 999,
                                 -r["delay_min"]))
        return rows

    def _triage_text(self):
        rows = self._triage()
        if not rows:
            return "No machines currently require attention."
        out = ["Machines needing attention (priority order):"]
        for i, r in enumerate(rows, 1):
            tail = " — ORDER SPARE NOW" if r["procure_now"] else ""
            delay = f", {r['delay_min']}min lost" if r.get("delay_min") else ""
            out.append(f"  {i}. {r['tag']} ({r['fault']}) — risk {r['risk'].upper()}, "
                       f"{r['urgency']}, ~{r['rul_days']}d RUL{delay}{tail}")
        return "\n".join(out)

    def fleet(self):
        return [{"tag": tag, "type": eq["type"], "area": eq["area"], "criticality": eq["criticality"],
                 **{k: self.diagnose(tag)[k] for k in ("band", "rul_days", "fault")},
                 "risk": self.diagnose(tag)["risk"]["level"]} for tag, eq in self.equipment.items()]

    def equipment_detail(self, tag):
        if tag not in self.equipment:
            return None
        return {"equipment": self.equipment[tag], "analysis": self.diagnose(tag),
                "snapshot": self.ml.snapshot(tag), "series": self.ml.series(tag)}

    def alerts(self):
        out = []
        for tag in self.equipment:
            a = self.ml.assess(tag)
            if a["band"] in ("warning", "critical"):
                d = a["driver"]
                dx = self.diagnose(tag)
                spare = dx.get("spare")
                manual = next((s for s in dx.get("sources", [])
                               if "manual" in s.lower() or s.lower().startswith("sop")), None)
                out.append({"tag": tag, "severity": a["band"], "rul_days": a["rul_days"],
                            "message": (f"{d['metric'].replace('_',' ')} {d['value']} approaching limit "
                                        f"{d['limit']}") if d else "abnormal condition",
                            "fault": dx.get("fault"), "root_cause": dx.get("root_cause"),
                            "spare": ({"part_no": spare["part_no"], "desc": spare["desc"],
                                       "stock": spare["stock"], "lead": spare["lead"],
                                       "available": spare["stock"] > 0} if spare else None),
                            "spare_note": dx.get("spare_note"),
                            "procure_now": dx["risk"]["procure_now"],
                            "manual": manual, "sources": dx.get("sources", [])})
        out.sort(key=lambda x: 0 if x["severity"] == "critical" else 1)
        return out

    def stats(self):
        fleet = self.fleet()
        order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        risk = {"low": 0, "medium": 0, "high": 0, "critical": 0}
        areas = {}
        for m in fleet:
            risk[m["risk"]] += 1
            a = areas.setdefault(m["area"], {"area": m["area"], "count": 0, "severity": "low"})
            a["count"] += 1
            if order[m["risk"]] > order[a["severity"]]:
                a["severity"] = m["risk"]
        return {"equipment": len(self.equipment), "open_alerts": len(self.alerts()),
                "documents": len(self.retriever.chunks),
                "precedents": sum(1 for c in self.retriever.chunks if c["doc_type"] == "precedent"),
                "risk_distribution": risk,
                "areas": sorted(areas.values(), key=lambda x: -order[x["severity"]])}

    def recommendations(self):
        order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        items = [a for a in (self.diagnose(t) for t in self.equipment) if a["band"] != "normal"]
        items.sort(key=lambda a: (0 if a["risk"]["procure_now"] else 1,
                                  -order[a["risk"]["level"]],
                                  a["rul_days"] if a["rul_days"] else 999,
                                  -a["risk"].get("delay_min", 0)))
        return items

    # ---------------- file repository ----------------
    def _file_meta(self, name, read_path):
        """Classify a data file: (status, records, chunks, uploader, mime)."""
        if name.lower().endswith(".md"):
            return ("indexed", None, 1, "admin@plant.io", "text/markdown")
        rows = None
        try:
            rows = int(len(pd.read_csv(read_path)))
        except Exception:
            rows = None
        if name in ("maintenance_records.csv", "incident_records.csv"):
            return ("indexed", rows, rows, "supervisor@plant.io", "text/csv")
        if name in ("spare_parts.csv", "equipment_master.csv"):
            return ("parsed", rows, None, "supervisor@plant.io", "text/csv")
        return ("parsed", rows, None, "operator@plant.io", "text/csv")

    def seed_files(self, origin="demo"):
        """Register the workspace data files into the repository (object store + DB) once."""
        try:
            from datetime import datetime
            from src.db import init_db, SessionLocal, File as FileRow
            from src.storage import put_bytes
        except Exception:
            return
        init_db(); db = SessionLocal()
        try:
            D = self.data_dir
            paths = (sorted(D.glob("*.csv")) + sorted((D / "knowledge").glob("*.md"))
                     + sorted((D / "failure_reports").glob("*.md")))
            for p in paths:
                if db.query(FileRow).filter(FileRow.filename == p.name).first():
                    continue
                data = p.read_bytes()
                meta = put_bytes(data, p.name)
                if db.query(FileRow).filter(FileRow.sha256 == meta["sha256"]).first():
                    continue
                status, records, chunks, uploader, mime = self._file_meta(p.name, p)
                db.add(FileRow(filename=p.name, mime=mime, sha256=meta["sha256"], size=len(data),
                               records=records, chunks=chunks, uploader_email=uploader,
                               origin=origin, status=status,
                               uploaded_at=datetime.fromtimestamp(p.stat().st_mtime)))
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()

    # canonical workspace targets, detected from a file's headers
    INGEST_RULES = [
        ("equipment_master.csv", {"asset tag", "equipment type"}),
        ("spare_parts.csv",      {"part no", "compatible equipment type"}),
        ("maintenance_records.csv", {"work order", "findings"}),
        ("incident_records.csv", {"incident id"}),
        ("delay_logs.csv",       {"delay reason"}),
        ("fault_messages.csv",   {"fault code"}),
        ("anomaly_alerts.csv",   {"anomaly"}),
    ]

    def detect_kind(self, df):
        """Map an uploaded CSV to a canonical workspace filename by its headers."""
        cols = {str(c).strip().lower() for c in df.columns}
        for name, need in self.INGEST_RULES:
            if need <= cols:
                return name
        # sensor data: has an asset/tag column + at least one recognised sensor metric
        mapping = map_columns(df)
        vals = set(mapping.values())
        if "tag" in vals and len(vals & set(SENSOR_FIELDS)) >= 1:
            return "sensor_readings.csv"
        return None

    def ingest_upload(self, filename, data, uploader_email=None):
        """Write an uploaded CSV into the live workspace (if recognised), register it in the
        repository, and rebuild the analysis. Returns a result dict."""
        import io
        from datetime import datetime
        from src.db import init_db, SessionLocal, File as FileRow
        from src.storage import put_bytes
        result = {"filename": filename, "bytes": len(data), "ingested": False,
                  "kind": None, "records": None, "mapping": {}}
        df = None
        if filename.lower().endswith(".csv"):
            try:
                df = pd.read_csv(io.BytesIO(data))
                result["records"] = int(len(df))
                result["mapping"] = map_columns(df)
            except Exception as e:
                result["error"] = f"Could not parse CSV: {e}"
                return result
        kind = self.detect_kind(df) if df is not None else None
        target_name = kind or filename
        # if recognised, write into workspace so it drives the analysis
        if kind:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            (self.data_dir / kind).write_bytes(data)
            result["ingested"] = True
            result["kind"] = kind
        meta = put_bytes(data, target_name)
        init_db(); db = SessionLocal()
        try:
            status, records, chunks, _, mime = self._file_meta(
                target_name, io.BytesIO(data) if target_name.endswith(".csv") else None)
            row = db.query(FileRow).filter(FileRow.filename == target_name).first()
            if row:                                   # upsert canonical file
                row.sha256 = meta["sha256"]; row.size = len(data); row.records = records
                row.chunks = chunks; row.status = status; row.mime = mime
                row.uploader_email = uploader_email or row.uploader_email
                row.origin = "upload"; row.uploaded_at = datetime.utcnow()
            else:
                db.add(FileRow(filename=target_name, mime=mime, sha256=meta["sha256"],
                               size=len(data), records=records, chunks=chunks,
                               uploader_email=uploader_email, origin="upload", status=status))
            db.commit()
        except Exception as e:
            db.rollback(); result["error"] = str(e)
        finally:
            db.close()
        if kind:
            try:
                self.rebuild()
            except Exception as e:
                result["error"] = f"Ingested but rebuild failed: {e}"
        return result

    def clear_demo(self):
        """Remove all demo-origin files from the workspace and repository, then rebuild so the
        dashboards reflect only real (uploaded) data."""
        removed = 0
        try:
            from src.db import init_db, SessionLocal, File as FileRow
            init_db(); db = SessionLocal()
            rows = db.query(FileRow).filter(FileRow.origin == "demo").all()
            for r in rows:
                for sub in ("", "knowledge", "failure_reports"):
                    p = self.data_dir / sub / r.filename
                    if p.exists():
                        try: p.unlink()
                        except Exception: pass
                db.delete(r); removed += 1
            db.commit(); db.close()
        except Exception:
            pass
        self.rebuild()
        return {"removed": removed}

    def restore_demo(self):
        """Copy the bundled demo dataset back into the workspace, re-register and rebuild."""
        import shutil
        copied = 0
        try:
            src = config.DATA_DIR
            for p in (sorted(src.glob("*.csv")) + sorted((src / "knowledge").glob("*.md"))
                      + sorted((src / "failure_reports").glob("*.md"))):
                rel = p.relative_to(src)
                dest = self.data_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest); copied += 1
        except Exception:
            pass
        self.seed_files(origin="demo")
        self.rebuild()
        return {"restored": copied}

    def list_files(self):
        out = []
        try:
            from src.db import init_db, SessionLocal, File as FileRow
            init_db(); db = SessionLocal()
            for f in db.query(FileRow).order_by(FileRow.uploaded_at.desc()).all():
                out.append({"id": f.id, "filename": f.filename, "mime": f.mime or "",
                            "size": f.size or 0, "status": f.status, "records": f.records,
                            "chunks": f.chunks, "uploader": f.uploader_email or "—",
                            "origin": getattr(f, "origin", "upload"),
                            "uploaded_at": f.uploaded_at.isoformat() if f.uploaded_at else None})
            db.close()
        except Exception:
            pass
        return out

    def file_bytes(self, fid):
        try:
            from src.db import init_db, SessionLocal, File as FileRow
            from src.storage import get_path
            init_db(); db = SessionLocal()
            f = db.get(FileRow, fid)
            if not f:
                db.close(); return None
            name, mime, sha = f.filename, f.mime or "application/octet-stream", f.sha256
            db.close()
            path = get_path(sha)
            if not path:
                return None
            with open(path, "rb") as fh:
                return (name, mime, fh.read())
        except Exception:
            return None

    def file_preview(self, fid, max_rows=20):
        res = self.file_bytes(fid)
        if not res:
            return None
        import io
        name, mime, data = res
        out = {"filename": name, "mime": mime, "size": len(data)}
        if name.lower().endswith(".csv"):
            try:
                df = pd.read_csv(io.BytesIO(data))
                head = df.head(max_rows)
                out["columns"] = [str(c) for c in df.columns]
                out["rows"] = int(len(df))
                out["preview"] = head.where(pd.notna(head), None).astype(object).values.tolist()
                from src.ingest import map_columns
                out["column_mapping"] = map_columns(df)
            except Exception as e:
                out["text"] = data.decode("utf-8", errors="replace")[:8000]
        else:
            out["text"] = data.decode("utf-8", errors="replace")[:20000]
        return out

    def reingest_file(self, fid):
        try:
            from src.db import init_db, SessionLocal, File as FileRow
            from src.storage import get_path
            init_db(); db = SessionLocal()
            f = db.get(FileRow, fid)
            if not f:
                db.close(); return None
            path = get_path(f.sha256)
            if path:
                status, records, chunks, _, mime = self._file_meta(f.filename, path)
                f.status, f.records, f.chunks, f.mime = status, records, chunks, mime
                db.commit()
            row = {"id": f.id, "status": f.status, "records": f.records, "chunks": f.chunks}
            db.close()
            return row
        except Exception:
            return None

    def delete_file(self, fid):
        try:
            from src.db import init_db, SessionLocal, File as FileRow
            init_db(); db = SessionLocal()
            f = db.get(FileRow, fid)
            if not f:
                db.close(); return False
            db.delete(f); db.commit(); db.close()
            return True
        except Exception:
            return False

    def _log(self, query, fault, root, rul, risk, urgency, sources):
        try:
            import json as _j
            from src.db import init_db, SessionLocal, Diagnosis
            init_db(); db = SessionLocal()
            db.add(Diagnosis(query=query, diagnosis=fault, root_cause=root, rul_days=rul,
                             risk_level=risk, urgency=urgency,
                             sources_json=_j.dumps(sources or []),
                             model_version="mw-deterministic-1.0"))
            db.commit(); db.close()
        except Exception:
            pass

    def audit(self, limit=25):
        out = {"diagnoses": [], "feedback": []}
        try:
            import json as _j
            from src.db import init_db, SessionLocal, Diagnosis, Feedback
            init_db(); db = SessionLocal()
            for d in db.query(Diagnosis).order_by(Diagnosis.created_at.desc()).limit(limit):
                out["diagnoses"].append(
                    {"query": d.query, "diagnosis": d.diagnosis, "root_cause": d.root_cause,
                     "rul_days": d.rul_days, "risk": d.risk_level,
                     "sources": len(_j.loads(d.sources_json or "[]")), "model": d.model_version,
                     "at": d.created_at.strftime("%b %d, %H:%M") if d.created_at else ""})
            for f in db.query(Feedback).order_by(Feedback.created_at.desc()).limit(limit):
                out["feedback"].append(
                    {"tag": f.tag, "correction": f.correction, "outcome": f.outcome,
                     "at": f.created_at.strftime("%b %d, %H:%M") if f.created_at else ""})
            db.close()
        except Exception:
            pass
        out["counts"] = {"diagnoses": len(out["diagnoses"]), "feedback": len(out["feedback"])}
        return out

    def feedback(self, tag, text, outcome=None):
        try:
            from src.db import init_db, SessionLocal, Feedback
            init_db(); db = SessionLocal()
            db.add(Feedback(tag=tag or None, correction=text, outcome=outcome or None))
            db.commit(); db.close()
        except Exception:
            pass
        return True

    def _learned_notes(self, tag, limit=3):
        """Closed feedback loop: surface prior engineer corrections for THIS asset so they
        inform the current diagnosis. Returns a list of short, human-readable notes."""
        if not tag:
            return []
        notes = []
        try:
            from src.db import init_db, SessionLocal, Feedback
            init_db(); db = SessionLocal()
            rows = (db.query(Feedback)
                    .filter(Feedback.tag == tag)
                    .order_by(Feedback.created_at.desc())
                    .limit(limit).all())
            for f in rows:
                note = f.correction.strip()
                if f.outcome:
                    note += f" (outcome: {f.outcome.strip()})"
                notes.append(note)
            db.close()
        except Exception:
            return []
        return notes
