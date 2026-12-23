import json

import httpx
import pytest
from pydantic import SecretStr

from raglab.generation import GenerationError, LLMConfig, OpenRouterGenerator, validate_answer
from raglab.models import Citation, SourceRange


@pytest.fixture
def clean_llm_env(monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith("RAG_LLM_") or key == "OPENROUTER_API_KEY":
            monkeypatch.delenv(key)
    return monkeypatch


@pytest.fixture
def citations():
    return [
        Citation(
            label="S1",
            chunk_id="chunk1",
            name="doc.md",
            source=SourceRange(document_id="doc", start=0, end=20),
        )
    ]


def config(**overrides):
    return LLMConfig(
        model="qwen/test-only-model",
        api_key=SecretStr("test-only-secret"),
        **overrides,
    )


def test_adapter_http_contract_usage_and_secret_exclusion(citations):
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-only-secret"
        assert payload["reasoning"] == {"enabled": False}
        assert "enable_thinking" not in payload
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["provider"] == {"require_parameters": True, "allow_fallbacks": False}
        assert payload["temperature"] == 0
        calls.append(payload)
        return httpx.Response(
            200,
            json={
                "id": "test-response",
                "model": "qwen/test-only-model",
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"answer": "Raise HTTPException", "abstained": False, "citations": ["S1"]}
                            )
                        },
                    }
                ],
            },
        )

    adapter = OpenRouterGenerator(config(reasoning_enabled=False), httpx.MockTransport(respond))
    result = adapter.generate("How?", "[S1] Raise HTTPException", citations)
    assert len(calls) == 1
    assert result.answer.citations == tuple(citations)
    assert result.usage["prompt_tokens"] == 100
    assert "test-only-secret" not in json.dumps(adapter.config.model_dump(mode="json"))
    assert "test-only-secret" not in repr(adapter.config)


@pytest.mark.parametrize(
    "raw",
    [
        {"answer": "Wrong ID", "abstained": False, "citations": ["S99"]},
        {"answer": "No citation", "abstained": False, "citations": []},
        {"answer": "Abstention with citation", "abstained": True, "citations": ["S1"]},
        {"answer": "Bad flag", "abstained": "false", "citations": ["S1"]},
        {"answer": "Duplicate", "abstained": False, "citations": ["S1", "S1"]},
        {"answer": "", "abstained": True, "citations": []},
    ],
)
def test_invalid_generation_is_not_accepted(raw, citations):
    with pytest.raises(GenerationError):
        validate_answer(json.dumps(raw), citations)


def test_budget_refuses_call_before_http(citations):
    def forbidden(request):
        pytest.fail("Il budget deve essere controllato prima della richiesta")

    adapter = OpenRouterGenerator(config(max_total_tokens=100), httpx.MockTransport(forbidden))
    with pytest.raises(GenerationError, match="budget"):
        adapter.generate("question", "context", citations)


def test_provider_errors_are_redacted_and_not_retried(citations):
    calls = []

    def fail(request):
        calls.append(request)
        return httpx.Response(429, text="test-only-secret echoed by provider")

    adapter = OpenRouterGenerator(config(), httpx.MockTransport(fail))
    with pytest.raises(GenerationError, match="429") as error:
        adapter.generate("question", "context", citations)
    assert "test-only-secret" not in str(error.value)
    assert len(calls) == 1


def test_truncated_response_is_rejected(citations):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"choices": [{"finish_reason": "length", "message": {"content": "truncated"}}]}
        )
    )
    with pytest.raises(GenerationError, match="incomplete"):
        OpenRouterGenerator(config(), transport).generate("q", "ctx", citations)


def test_failed_generation_preserves_usage_for_cost_audit(citations):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 31, "completion_tokens": 9},
                "choices": [{"finish_reason": "stop", "message": {"content": "invalid json"}}],
            },
        )
    )
    with pytest.raises(GenerationError) as error:
        OpenRouterGenerator(config(), transport).generate("q", "ctx", citations)
    assert error.value.diagnostics["usage"]["completion_tokens"] == 9
    assert error.value.diagnostics["llm_requests_attempted"] == 1
    assert "test-only-secret" not in json.dumps(error.value.diagnostics)


def test_openrouter_env_defaults_and_legacy_key_alias(clean_llm_env):
    from raglab.generation import ConfigurationError

    with pytest.raises(ConfigurationError, match="OPENROUTER_API_KEY"):
        LLMConfig.from_env()
    clean_llm_env.setenv("RAG_LLM_API_KEY", "legacy-test-secret")
    configured = LLMConfig.from_env()
    assert configured.base_url == "https://openrouter.ai/api/v1"
    assert configured.model == "qwen/qwen3.7-flash"
    assert configured.reasoning_enabled is False
    assert configured.api_key.get_secret_value() == "legacy-test-secret"
    clean_llm_env.setenv("OPENROUTER_API_KEY", "canonical-test-secret")
    assert LLMConfig.from_env().api_key.get_secret_value() == "canonical-test-secret"


@pytest.mark.parametrize(
    "setting, value",
    [
        ("RAG_LLM_BASE_URL", "https://another-provider.example/v1"),
        ("RAG_LLM_BASE_URL", "https://openrouter.ai.attacker.example/api/v1"),
        ("RAG_LLM_BASE_URL", "https://openrouter.ai/api/v1?token=secret"),
        ("RAG_LLM_REASONING_ENABLED", "sometimes"),
        ("RAG_LLM_MODEL", "not-a-model-slug"),
        ("RAG_LLM_TIMEOUT_SECONDS", "invalid"),
        ("RAG_LLM_ENABLE_THINKING", "false"),
    ],
)
def test_invalid_or_non_openrouter_settings_are_rejected(clean_llm_env, setting, value):
    from raglab.generation import ConfigurationError

    clean_llm_env.setenv("OPENROUTER_API_KEY", "test-only-secret")
    clean_llm_env.setenv(setting, value)
    with pytest.raises(ConfigurationError) as error:
        LLMConfig.from_env()
    assert "test-only-secret" not in str(error.value)


@pytest.mark.parametrize(
    "mode, expected", [(False, {"enabled": False}), (True, {"enabled": True}), (None, None)]
)
def test_reasoning_and_pinned_provider_payload(citations, mode, expected):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"answer": "Use source", "abstained": False, "citations": ["S1"]}
                            )
                        },
                    }
                ]
            },
        )

    generator = OpenRouterGenerator(
        config(reasoning_enabled=mode, providers=("test-upstream",)), httpx.MockTransport(respond)
    )
    generator.generate("q", "context", citations)
    assert calls[0].get("reasoning") == expected
    assert calls[0]["provider"]["only"] == ["test-upstream"]
    assert "enable_thinking" not in calls[0]


@pytest.mark.parametrize(
    "value, expected", [(0, 0), (0.00001, 0.00001), (None, None), (-1, None), (True, None), ("unknown", None)]
)
def test_openrouter_cost_is_reported_without_fabricating_missing_values(value, expected):
    from raglab.generation import response_diagnostics

    diagnostics = response_diagnostics({"usage": {"cost": value}})
    assert diagnostics["cost"] == expected
    assert diagnostics["cost_currency"] == ("USD" if expected is not None else None)


@pytest.mark.parametrize(
    "reason,expected", [("length", "length"), ("content_filter", "content_filter"), (["bad"], "unknown")]
)
def test_incomplete_response_records_finish_reason_and_configured_limit(reason, expected):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": reason, "message": {"content": "partial", "reasoning": "private"}}
                ],
                "usage": {"completion_tokens": 7},
                "id": "test-id",
                "model": "test/model",
            },
        )
    )
    with pytest.raises(GenerationError) as failure:
        OpenRouterGenerator(config(max_output_tokens=17), transport).complete_json("system", {})
    diagnostics = failure.value.diagnostics
    assert diagnostics["finish_reason"] == expected and diagnostics["output_token_limit"] == 17
    assert diagnostics["usage"]["completion_tokens"] == 7 and diagnostics["provider_id"] == "test-id"
    assert "private" not in json.dumps(diagnostics)
