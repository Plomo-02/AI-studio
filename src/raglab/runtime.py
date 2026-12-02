"""Configurazione del singolo account, propagata senza modificare os.environ."""

import os
from contextvars import ContextVar

settings: ContextVar[dict | None] = ContextVar("raglab_user_settings", default=None)
local_execution: ContextVar[bool | None] = ContextVar("raglab_local_execution", default=None)


def option(name, default=""):
    current = settings.get()
    if current is None:
        return os.environ.get(name, default)
    return current.get(name, default)


def api_key():
    return option("OPENROUTER_API_KEY", "").strip() or option("RAG_LLM_API_KEY", "").strip()
