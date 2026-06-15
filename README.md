# Maintenance Wizard — runnable reference implementation

An agentic maintenance decision-support system for steel-plant equipment. It ingests
operational and sensor data, detects abnormalities **against each machine's own baseline**,
estimates remaining useful life, diagnoses the fault **using equipment-type-aware rules**,
weighs risk **including spare-part availability**, recommends grounded actions, and answers
natural-language questions — **with every substantive claim traceable** to data or a cited document.

This is a self-contained build that runs immediately on the included sample data. It uses
lightweight, dependency-safe choices so there is nothing to download or configure; each maps
cleanly onto a heavier production stack (see *Mapping to the production stack*).

## Quick start

```bash
./run.sh                 # installs deps, starts the API + UI on :8000
# or manually:
pip install -r requirements.txt
PYTHONPATH=. uvicorn src.api:app --port 8000
```

Then open **http://localhost:8000**. The UI auto-signs-in as a demo engineer.

Demo accounts (email / password → role): `operator@plant.io`/`operator123`,
`engineer@plant.io`/`engineer123`, `supervisor@plant.io`/`supervisor123`,
`admin@plant.io`/`admin123`. Feedback requires engineer or above.

Validate the full pipeline without the server:

```bash
PYTHONPATH=. python3 scripts/validate_e2e.py
```

## What it does

- **Anomaly detection** with per-equipment baselines (each machine vs its own normal) plus an
  IsolationForest for multivariate corroboration. A small fan's problem is caught even if it
  looks unremarkable beside larger machines.
- **RUL** from a RandomForest driven by *physical proximity to failure thresholds* (e.g.
  vibration vs the ISO limit) and the recent trend — realistic and differentiated, not raw sigma.
- **Type-aware diagnosis**: a blower's low lube-oil pressure is a *lubrication* fault, not a
  hydraulic one; a pump's falling suction pressure is cavitation; etc.
- **Risk + procurement + delay severity**: severity, criticality, RUL, spare-part stock/lead-time
  **and recent unplanned downtime** (aggregated from `delay_logs.csv`) combine into a risk level, an
  urgency, and an explicit "order the spare now" when lead time exceeds RUL. Sustained unplanned
  downtime escalates the risk level for operationally important assets and reorders the worklist
  (the bottleneck factors named in the problem statement: criticality, delay severity, spares,
  lead time).
- **Grounded recommendations** with fault-specific steps and **citations** to manuals, SOPs,
  past work orders, incidents and RCAs.
- **Natural-language Q&A** with **multi-turn** focus ("how long before *it* fails?"), a
  plant-wide **triage** ("which machines need attention this week?"), and a **closed feedback loop**:
  an engineer correction logged for an asset is stored against that asset and **resurfaces in the
  next diagnosis** for it (cited as *Engineer feedback*), so confirmed history actually informs
  future recommendations.

## Architecture

```
data/                 sample dataset (see data/README.md for the expected-findings table)
src/
  ingest.py           fuzzy column mapping (messy headers -> canonical fields)
  ml.py               per-equipment baselines, z-scores, IsolationForest, RandomForest RUL
  rag.py              corpus builder (citation metadata) + TF-IDF retriever
  agents/
    llm.py            Portkey-routed LLM client (returns None -> template fallback)
    core.py           type-aware diagnosis rules, risk+procurement, fault steps, synthesis
  engine.py           assembles everything; answer / fleet / equipment / alerts;
                      aggregates delay-log severity and replays logged engineer feedback
  db/                 SQLAlchemy models + session (SQLite by default)
  storage/            content-addressed object store (dedup) for uploads
  api.py              FastAPI app + hmac-token auth (4 roles) + served UI + streaming WS
web/index.html        single-file UI (chat, fleet dashboard, alerts, upload)
scripts/validate_e2e.py   end-to-end smoke test (no server)
```

The agent runs a node sequence — **route → prognose → diagnose → risk → recommend → synthesize**,
with separate **triage** and **feedback** paths. Substance is deterministic (ML + rules + retrieved
evidence); the LLM only phrases the assembled result.

## Explainability guardrails

The LLM never invents substance. Diagnosis, numbers, RUL, risk and citations are computed
deterministically and passed to the synthesis step; the prompt instructs the model to use only the
provided analysis and to cite the provided sources. With no API key, a deterministic template
produces the same grounded answer — so the system is fully functional and auditable offline.

## Enabling the LLM (Portkey)

Phrasing is optional. To route through your gateway:

```bash
pip install langchain-openai
export PORTKEY_API_KEY=...        # your key; never commit it
# defaults already match your setup:
# PORTKEY_BASE_URL=https://portkey.bain.dev/v1
# PORTKEY_MODEL=@personal-openai/gpt-4.1   (max_completion_tokens used for gpt-4.1)
```

`src/agents/llm.py` returns `None` if the key or package is absent, so the system falls back to
the template automatically.

## Mapping to the production stack

| Here (runnable) | Production equivalent |
|---|---|
| TF-IDF retriever (`rag.py`) | ChromaDB + sentence-transformers, same `search()`/`citations()` interface |
| Plain-Python node orchestrator (`engine.py` + `agents/core.py`) | LangGraph graph with the same nodes/state |
| hmac bearer tokens (`api.py`) | JWT + bcrypt password hashing |
| Deterministic template synthesis | Portkey `gpt-4.1` (already wired in `llm.py`) |
| SQLite | Postgres (change `DATABASE_URL`) |

## API reference

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/auth/login` | — | email+password → bearer token + role |
| POST | `/query` | any | NL query (`thread_id` carries multi-turn focus) |
| GET | `/fleet` | any | every machine with band, risk, RUL, fault |
| GET | `/alerts` | any | escalation-only active alerts |
| GET | `/stats` | any | dashboard counts, risk distribution, plant areas (all computed from data) |
| GET | `/recommendations` | any | prioritised worklist (spare-blocked first) with steps + sources |
| GET | `/equipment/{tag}` | any | detail + recent readings |
| POST | `/upload` | any | multipart CSV → object store + fuzzy column-mapping preview |
| POST | `/feedback` | engineer+ | log a correction (learning loop) |
| WS | `/ws/chat` | — | streamed answer (line-by-line) |
| GET | `/` | — | served single-page UI |

## Notes

All data is synthetic. SQLite DB and the object store are created on first run; deleting
`maintenance.db` and `object_store/` resets state. This is a reference build — wire the same
interfaces into your existing LangGraph/ChromaDB/React project where you want the heavier versions.
