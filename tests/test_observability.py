import json
from contextlib import contextmanager

import pytest

from raglab import observability
from raglab.generation import GenerationError
from raglab.runtime import settings


def test_trace_redacts_credentials_and_reasoning_recursively():
    token = settings.set({"OPENROUTER_API_KEY": "sensitive-test-key"})
    try:
        result = observability.redact(
            {
                "nested": {"Authorization": "Bearer sensitive-test-key", "reasoning": "private"},
                "output": "key sensitive-test-key and sk-lf-test-secret",
                "usage": {"total_tokens": 3},
            }
        )
    finally:
        settings.reset(token)
    encoded = json.dumps(result)
    assert "sensitive-test-key" not in encoded and "private" not in encoded
    assert "sk-lf-test-secret" not in encoded
    assert result["usage"]["total_tokens"] == 3


def test_exporter_failure_never_repeats_inference_or_hides_application_error(monkeypatch):
    calls = []

    class Span:
        def update(self, **kwargs):
            raise RuntimeError("export unavailable")

    class Observer:
        @contextmanager
        def start_as_current_observation(self, **kwargs):
            yield Span()

    monkeypatch.setattr(observability, "_client", Observer())

    @observability.traced("test")
    def operation():
        calls.append(1)
        raise GenerationError("original validation error")

    with pytest.raises(GenerationError, match="original validation error"):
        operation()
    assert calls == [1]


def test_observability_is_disabled_without_explicit_configuration(monkeypatch):
    monkeypatch.setattr(observability, "_client", None)
    monkeypatch.delenv("RAG_TRACE_ENV_FILE", raising=False)
    monkeypatch.delenv("RAG_TRACE_ENABLED", raising=False)
    assert observability.client() is None
