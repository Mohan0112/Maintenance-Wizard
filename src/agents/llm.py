"""
llm.py
======
LLM client for the Maintenance Wizard, routed through Portkey (Bain gateway).

DESIGN BOUNDARY: this client ONLY phrases the deterministic analysis produced by
the ML / RAG / risk layers. It must never invent facts, numbers, or sources. If the
gateway or key is unavailable, get_llm() returns None and the agent falls back to
the deterministic template path -- so the system still answers.

Config (environment variables -- never hardcode the key):
    PORTKEY_BASE_URL    default "https://portkey.bain.dev/v1"
    PORTKEY_API_KEY     your Portkey key
    PORTKEY_MODEL       default "@personal-openai/gpt-4.1"   (provider-config slug)
    PORTKEY_MAX_TOKENS  default 512
    LLM_TEMPERATURE     default 0.2
"""
from __future__ import annotations

import os

PORTKEY_BASE_URL = os.getenv("PORTKEY_BASE_URL", "https://portkey.bain.dev/v1")
PORTKEY_MODEL = os.getenv("PORTKEY_MODEL", "@personal-openai/gpt-4.1")
PORTKEY_MAX_TOKENS = int(os.getenv("PORTKEY_MAX_TOKENS", "512"))
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))


def get_llm():
    """Return a LangChain chat model routed through Portkey, or None if the LLM
    layer is unavailable (missing key, or langchain_openai not installed). The
    agent treats None as 'use the deterministic template'."""
    api_key = os.getenv("PORTKEY_API_KEY")
    if not api_key:
        return None

    try:
        from langchain_openai import ChatOpenAI
    except ImportError:
        return None

    try:
        return ChatOpenAI(
            base_url=PORTKEY_BASE_URL,
            api_key=api_key,              # sent as Bearer; the Portkey gateway accepts it
            model=PORTKEY_MODEL,          # the @provider-config/model slug drives routing
            temperature=LLM_TEMPERATURE,
            timeout=30,
            max_retries=1,                # Portkey can also do retries/fallback gateway-side
            # max_completion_tokens is the gpt-4.1 param (matches your Node example).
            # Passed via model_kwargs so it reaches the API verbatim across LangChain versions.
            model_kwargs={"max_completion_tokens": PORTKEY_MAX_TOKENS},
            # If Bearer auth is ever rejected by your gateway, switch to header auth:
            #   api_key="x",
            #   default_headers={"x-portkey-api-key": api_key},
        )
    except Exception:
        # Any construction error -> fall back to the deterministic template.
        return None
