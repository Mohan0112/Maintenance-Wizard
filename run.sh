#!/usr/bin/env bash
# One-command start. Open http://localhost:8000 after it boots.
set -e
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt --break-system-packages -q
export PYTHONPATH=.
# Optional: enable LLM phrasing through Portkey
#   export PORTKEY_API_KEY=sk-...        # your key (never commit it)
#   pip install langchain-openai
uvicorn src.api:app --host 0.0.0.0 --port 8000
