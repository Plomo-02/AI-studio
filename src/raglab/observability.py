"""Optional local Langfuse tracing. Inference never depends on the trace exporter."""

import atexit
import functools
import inspect
import logging
import os
import re
import threading
from urllib.parse import urlsplit

from dotenv import dotenv_values

log = logging.getLogger(__name__)
_client = None
_client_lock = threading.Lock()


def redact(value):
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        return {
            str(key): "[redacted]"
            if re.search(
                r"api.?key|authorization|password|secret|access.?token|refresh.?token|reasoning|thought",
                str(key),
                re.I,
            )
            else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        from raglab.runtime import api_key

        key = api_key()
        if key:
            value = value.replace(key, "[redacted]")
        return re.sub(r"\b(?:sk-or-v1-|sk-lf-|pk-lf-)[A-Za-z0-9_-]+", "[redacted]", value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def client():
    global _client
    if _client is not None:
        return _client
    with _client_lock:
        if _client is not None:
            return _client
        path = os.environ.get("RAG_TRACE_ENV_FILE")
        if not path and os.environ.get("RAG_TRACE_ENABLED", "").lower() != "true":
            return None
        env = {**(dotenv_values(path) if path else {}), **os.environ}
        if env.get("RAG_TRACE_ENABLED", "").lower() != "true":
            return None
        endpoint = env.get("LANGFUSE_BASE_URL", "http://localhost:3000")
        if urlsplit(endpoint).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Questa integrazione invia trace soltanto a Langfuse locale")
        from langfuse import Langfuse

        _client = Langfuse(
            public_key=env.get("LANGFUSE_PUBLIC_KEY"),
            secret_key=env.get("LANGFUSE_SECRET_KEY"),
            base_url=endpoint,
            environment="ai-studio-local",
            timeout=5,
            mask=lambda data, **kwargs: redact(data),
        )
        return _client


def flush():
    with _client_lock:
        observer = _client
    if observer is not None:
        try:
            observer.flush()
        except Exception:
            log.warning("Impossibile scaricare le trace locali alla chiusura")


atexit.register(flush)


def traced(name, *, kind="span", fields=(), result_fields=None):
    """Capture explicit public inputs and outputs, excluding all runtime credentials."""

    def decorate(function):
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapped(*args, **kwargs):
            try:
                observer = client()
            except Exception as error:
                log.warning("Trace locale non disponibile (%s)", type(error).__name__)
                observer = None
            if observer is None:
                return function(*args, **kwargs)
            bound = signature.bind(*args, **kwargs).arguments
            payload = {key: redact(bound[key]) for key in fields if key in bound}
            # Set-up failures must not run or repeat the actual operation.
            try:
                manager = observer.start_as_current_observation(name=name, as_type=kind, input=payload)
                span = manager.__enter__()
            except Exception:
                log.warning("Impossibile avviare la trace locale")
                return function(*args, **kwargs)
            try:
                result = function(*args, **kwargs)
            except Exception as error:
                try:
                    span.update(
                        level="ERROR",
                        status_message=str(redact(str(error)))[:2000],
                        output=redact(getattr(error, "diagnostics", {})),
                    )
                except Exception:
                    log.warning("Impossibile aggiornare la trace locale fallita")
                raise
            else:
                try:
                    output = result
                    if result_fields is not None and isinstance(result, dict):
                        output = {key: result[key] for key in result_fields if key in result}
                    details = {}
                    if kind == "generation" and isinstance(result, tuple) and len(result) == 2:
                        output, diagnostics = result
                        usage = diagnostics.get("usage") or {}
                        details = {
                            "model": diagnostics.get("response_model"),
                            "usage_details": {
                                key: usage[field]
                                for key, field in (
                                    ("input", "prompt_tokens"),
                                    ("output", "completion_tokens"),
                                )
                                if type(usage.get(field)) is int
                            },
                            "cost_details": {"total": diagnostics["cost"]}
                            if diagnostics.get("cost") is not None
                            else None,
                        }
                    span.update(output=redact(output), **details)
                    if isinstance(result, dict) and result.get("status") in {
                        "failed",
                        "blocked_configuration",
                    }:
                        span.update(level="ERROR", status_message=redact(result.get("error", "")))
                except Exception:
                    log.warning("Impossibile aggiornare la trace locale")
                return result
            finally:
                try:
                    manager.__exit__(None, None, None)
                except Exception:
                    log.warning("Impossibile chiudere la trace locale")

        return wrapped

    return decorate
