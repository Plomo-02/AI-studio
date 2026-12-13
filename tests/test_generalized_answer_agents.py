from __future__ import annotations

import json

from fastapi.testclient import TestClient

from raglab.api import create_app


class _GeneralMockLLM:
    def __init__(self):
        self.calls = []

    def complete_json(self, system_prompt, payload, max_output_tokens=768, **kwargs):
        self.calls.append((system_prompt, payload))
        if "draft" in payload:
            return (
                json.dumps({"supported": True, "retrieve": False, "query": "", "feedback": "OK"}),
                {"cost": 0.0, "cost_source": "local", "cost_note": "Mock", "response_model": "mock"},
            )
        if isinstance(payload, dict) and "tools" in payload:
            return (
                json.dumps(
                    {
                        "action": "final",
                        "answer": f"ToolSummary: {payload.get('question') or 'no-q'}",
                        "citations": [],
                        "abstained": False,
                    }
                ),
                {"cost": 0.0, "cost_source": "local", "cost_note": "Mock", "response_model": "mock"},
            )
        prev = payload.get("previous_output") if isinstance(payload, dict) else None
        q = payload.get("question") if isinstance(payload, dict) else None
        return (
            json.dumps({"answer": f"Direct[{system_prompt.splitlines()[0]}] prev={prev} q={q}"}),
            {"cost": 0.0, "cost_source": "local", "cost_note": "Mock", "response_model": "mock"},
        )


def test_direct_answer_template_and_prompt_only_generate_without_index(tmp_path, counter):
    mock_llm = _GeneralMockLLM()
    app = create_app(tmp_path / "ws", counter=counter, task_generator=mock_llm)
    client = TestClient(app)

    tpl = client.get("/api/graphs/template/direct_answer")
    assert tpl.status_code == 200, tpl.text
    direct_graph = tpl.json()

    plan = client.post("/api/graphs/validate", json={"graph": direct_graph, "generate": True}).json()
    assert plan["valid"] is True
    assert plan["requires_index"] is False
    assert plan["requires_question"] is True
    assert plan["can_run"] is True

    run_res = client.post(
        "/api/query",
        json={"question": "Explain dependency injection simply.", "generate": True, "graph": direct_graph},
    )
    assert run_res.status_code == 200, run_res.text
    assert run_res.json()["answer"] is not None, run_res.json().get("error")
    assert "Direct[" in run_res.json()["answer"]["text"]
    assert "q=Explain dependency injection simply." in run_res.json()["answer"]["text"]

    # Standalone generate node with prompt only (no query, no context, no index)
    prompt_only = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "generate",
        "nodes": [
            {
                "id": "generate",
                "type": "generate",
                "parameters": {"prompt": "Produce daily operational status bullet.", "temperature": 0.2},
            }
        ],
        "edges": [],
    }
    p_plan = client.post("/api/graphs/validate", json={"graph": prompt_only, "generate": True}).json()
    assert p_plan["valid"] is True
    assert p_plan["requires_index"] is False
    assert p_plan["requires_question"] is False
    p_res = client.post("/api/query", json={"question": "", "generate": True, "graph": prompt_only})
    assert p_res.status_code == 200, p_res.text
    assert "Produce daily operational status bullet." in p_res.json()["answer"]["text"]


def test_generate_without_any_input_or_prompt_fails_validation(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    empty_gen = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "generate",
        "nodes": [{"id": "generate", "type": "generate", "parameters": {}}],
        "edges": [],
    }
    plan = client.post("/api/graphs/validate", json={"graph": empty_gen, "generate": True}).json()
    assert plan["valid"] is False
    assert any(err["code"] == "missing_input" and err["node_id"] == "generate" for err in plan["errors"])


def test_agent_previous_feeds_generalized_answer_node(tmp_path, counter):
    mock_llm = _GeneralMockLLM()
    app = create_app(tmp_path / "ws", counter=counter, task_generator=mock_llm)
    client = TestClient(app)

    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "generate",
        "nodes": [
            {"id": "agent", "type": "react_agent", "parameters": {"prompt": "Collect facts from tools."}},
            {
                "id": "generate",
                "type": "generate",
                "parameters": {"prompt": "Format previous agent output as executive summary."},
            },
        ],
        "edges": [
            {"source": "agent", "source_port": "answer", "target": "generate", "target_port": "previous"}
        ],
    }
    res = client.post("/api/query", json={"question": "", "generate": True, "graph": graph})
    assert res.status_code == 200, res.text
    answer_text = res.json()["answer"]["text"]
    assert "Format previous agent output" in answer_text
    assert "prev=ToolSummary: no-q" in answer_text


def test_grounded_answer_receives_previous_as_background(web_lab):
    from raglab.generation import GenerationResult
    from raglab.models import Answer

    _, store, counter, questions, _ = web_lab

    class GroundedGenerator:
        def generate(self, question, context, citations):
            assert "HTTPException" in context
            assert "Previous answer (background only" in context
            assert "ToolSummary: no-q" in context
            assert citations
            return GenerationResult(
                answer=Answer(text="Grounded", abstained=False, citations=(citations[0],)),
                diagnostics={"llm_requests_attempted": 1, "cost": 0.0},
            )

    client = TestClient(create_app(
        store.root, questions_path=questions, counter=counter,
        generator=GroundedGenerator(), task_generator=_GeneralMockLLM(),
    ))
    graph = client.get("/api/graphs/template/baseline").json()
    graph["result_node"] = "generate"
    graph["nodes"].append({"id": "previous", "type": "react_agent"})
    graph["edges"].append({
        "source": "previous", "source_port": "answer", "target": "generate", "target_port": "previous",
    })
    response = client.post("/api/query", json={"question": "How do I raise HTTPException?", "graph": graph})
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["status"] == "completed", run.get("error")
    assert run["answer"]["text"] == "Grounded"
    assert run["answer"]["citations"]


def test_critique_prompt_configurable_on_reflection_agent(tmp_path, counter):
    mock_llm = _GeneralMockLLM()
    app = create_app(tmp_path / "ws", counter=counter, task_generator=mock_llm)
    client = TestClient(app)

    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "reflect",
        "nodes": [
            {
                "id": "reflect",
                "type": "reflection_agent",
                "parameters": {
                    "prompt": "CUSTOM_ACTOR_PROMPT",
                    "critique_prompt": "CUSTOM_CRITIQUE_PROMPT",
                    "max_steps": 2,
                },
            }
        ],
        "edges": [],
    }
    res = client.post("/api/query", json={"question": "", "generate": True, "graph": graph})
    assert res.status_code == 200, res.text
    prompts_seen = [sys_p for sys_p, _ in mock_llm.calls]
    assert any("CUSTOM_ACTOR_PROMPT" in p for p in prompts_seen)
    assert any("CUSTOM_CRITIQUE_PROMPT" in p for p in prompts_seen)


def test_builtin_grounded_generator_separates_previous_from_citable_sources(monkeypatch):
    from pydantic import SecretStr

    from raglab.generation import LLMConfig, OpenRouterGenerator
    from raglab.models import Citation, SourceRange

    captured = {}
    generator = OpenRouterGenerator(LLMConfig(model="test/model", api_key=SecretStr("test")))

    def complete(system, payload, **kwargs):
        captured.update(system=system, payload=payload)
        return json.dumps({"answer": "Grounded", "abstained": False, "citations": ["S1"]}), {
            "usage": {}, "request": {},
        }

    monkeypatch.setattr(generator, "complete_json", complete)
    citation = Citation(
        label="S1", chunk_id="c1", name="source.md",
        source=SourceRange(document_id="d1", start=0, end=10),
    )
    generator.generate("Question", "[S1] Source fact", [citation], previous="Unsupported prior claim")
    assert captured["payload"] == {
        "domanda": "Question", "FONTI": "[S1] Source fact", "previous_output": "Unsupported prior claim",
    }
    assert "sfondo" in captured["system"]
    assert "esclusivamente sulle FONTI" in captured["system"]
