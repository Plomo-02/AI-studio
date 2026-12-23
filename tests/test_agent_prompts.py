from __future__ import annotations

import json

from fastapi.testclient import TestClient

from raglab.agent_models import AgentConfig, LoopConfig
from raglab.api import create_app


class _CapturingGenerator:
    def __init__(self, responses: list[str] | None = None):
        self.calls: list[tuple[str, dict]] = []
        self._responses = list(
            responses or ['{"action":"final","answer":"ok","citations":[],"abstained":false}']
        )

    def complete_json(self, system: str, payload: dict, max_output_tokens=768, **kwargs):
        self.calls.append((system, payload))
        raw = (
            self._responses.pop(0)
            if self._responses
            else '{"action":"final","answer":"ok","citations":[],"abstained":false}'
        )
        return raw, {"cost": 0.0, "cost_source": "local", "cost_note": "Mock", "response_model": "mock"}


def test_extract_and_render_user_prompt_supports_top_level_and_nested_data():
    from raglab.agent_prompts import extract_prompt_variables, render_user_prompt

    template = (
        "Domanda: {{question}}\n"
        "Precedente: {{previous}}\n"
        "Score: {{data.score}} / Flag: {{data.meta.flag}}\n"
        "Ignoto: {{unknown_var}}"
    )
    assert extract_prompt_variables(template) == [
        "question",
        "previous",
        "data.score",
        "data.meta.flag",
        "unknown_var",
    ]
    rendered = render_user_prompt(
        template,
        {
            "question": "Qual è il budget?",
            "previous": None,
            "data": {"score": 42, "meta": {"flag": True}},
            "sources": "",
            "conversation_memory": [],
            "review_feedback": None,
        },
    )
    assert "Domanda: Qual è il budget?" in rendered
    assert "Precedente: \n" in rendered
    assert "Score: 42 / Flag: true" in rendered
    assert "{{unknown_var}}" in rendered


def test_build_agent_payload_filters_context_inputs_while_rendering_user_prompt():
    from raglab.agent_prompts import build_agent_payload

    values = {
        "question": "Riassumi",
        "previous": "Bozza precedente",
        "data": {"topic": "RAG"},
        "sources": "[S1] Testo",
        "conversation_memory": [{"role": "user", "content": "ciao"}],
        "review_feedback": None,
    }
    legacy = build_agent_payload(values, tools=[{"name": "calc"}], observations=[])
    assert set(legacy.keys()) >= {
        "question",
        "previous",
        "data",
        "sources",
        "tools",
        "observations",
        "conversation_memory",
        "review_feedback",
    }
    assert "user_prompt" not in legacy

    filtered = build_agent_payload(
        values,
        user_prompt="Tema {{data.topic}} per: {{question}} ({{previous}})",
        context_inputs=("question",),
        tools=[],
        observations=[],
    )
    assert filtered["user_prompt"] == "Tema RAG per: Riassumi (Bozza precedente)"
    assert filtered["question"] == "Riassumi"
    assert "previous" not in filtered
    assert "sources" not in filtered
    assert "data" not in filtered
    assert "tools" in filtered
    assert "observations" in filtered


def test_agent_config_deduplicates_context_inputs():
    cfg = AgentConfig(
        prompt="Sys",
        user_prompt="User {{question}}",
        context_inputs=("question", "sources", "question"),
    )
    assert cfg.context_inputs == ("question", "sources")
    loop_cfg = LoopConfig(user_prompt="Loop {{question}}", context_inputs=("question",))
    assert loop_cfg.user_prompt == "Loop {{question}}"


def test_query_passes_separated_system_prompt_user_prompt_and_context_filter(tmp_path, counter):
    gen = _CapturingGenerator(
        responses=[
            json.dumps(
                {
                    "action": "final",
                    "answer": "Prima risposta",
                    "citations": [],
                    "abstained": False,
                    "data": {"score": 9},
                }
            ),
            json.dumps(
                {
                    "action": "final",
                    "answer": "Seconda risposta",
                    "citations": [],
                    "abstained": False,
                }
            ),
        ]
    )
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=gen))
    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "second",
        "nodes": [
            {"id": "q", "type": "query", "parameters": {}},
            {
                "id": "first",
                "type": "agent",
                "parameters": {
                    "prompt": "Sei il primo agente.",
                    "output_fields": [{"name": "score", "type": "Integer"}],
                },
            },
            {
                "id": "second",
                "type": "agent",
                "parameters": {
                    "prompt": "SYSTEM_RULE_ONLY",
                    "user_prompt": "Analizza '{{question}}' con score={{data.score}} e bozza={{previous}}",
                    "context_inputs": ["question"],
                },
            },
        ],
        "edges": [
            {"source": "q", "source_port": "query", "target": "first", "target_port": "query"},
            {"source": "q", "source_port": "query", "target": "second", "target_port": "query"},
            {"source": "first", "source_port": "answer", "target": "second", "target_port": "previous"},
            {"source": "first", "source_port": "data", "target": "second", "target_port": "data"},
        ],
    }

    res = client.post("/api/query", json={"question": "Come funziona?", "generate": True, "graph": graph})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "completed"
    assert len(gen.calls) == 2

    system_second, payload_second = gen.calls[1]
    assert system_second.startswith("SYSTEM_RULE_ONLY")
    assert "user_prompt" in system_second
    assert payload_second["user_prompt"] == "Analizza 'Come funziona?' con score=9 e bozza=Prima risposta"
    assert payload_second["question"] == "Come funziona?"
    assert "previous" not in payload_second
    assert "data" not in payload_second
    assert "sources" not in payload_second


def test_validate_warns_when_user_prompt_references_unconnected_variable(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=_CapturingGenerator()))
    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "a1",
        "nodes": [
            {"id": "q", "type": "query", "parameters": {}},
            {
                "id": "a1",
                "type": "agent",
                "parameters": {
                    "prompt": "Rispondi",
                    "user_prompt": "Usa {{previous}} e {{sources}} per {{question}}",
                },
            },
        ],
        "edges": [{"source": "q", "source_port": "query", "target": "a1", "target_port": "query"}],
    }
    res = client.post("/api/graphs/validate", json={"graph": graph, "generate": True, "locale": "it"})
    assert res.status_code == 200, res.text
    plan = res.json()
    assert plan["can_run"] is True
    assert any("previous" in w and "sources" in w for w in plan["warnings"])
