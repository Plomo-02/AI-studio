from __future__ import annotations

import json

from fastapi.testclient import TestClient

from raglab.api import create_app


class _EchoAgentGenerator:
    def complete_json(self, system_prompt, payload, max_output_tokens=768, **kwargs):
        question = payload.get("question")
        reply = f"Handled prompt={system_prompt[:40]} question={question or 'NONE'}"
        return (
            json.dumps({"action": "final", "answer": reply, "citations": [], "abstained": False}),
            {"cost": 0.0, "cost_source": "local", "cost_note": "Mock ($0.00)", "response_model": "mock"},
        )


def test_agent_only_graph_runs_without_index_or_question(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter, task_generator=_EchoAgentGenerator())
    client = TestClient(app)

    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "agent",
        "nodes": [
            {
                "id": "agent",
                "type": "agent",
                "parameters": {"prompt": "Summarize today's system checklist cleanly."},
            }
        ],
        "edges": [],
    }

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["valid"] is True
    assert plan["requires_index"] is False
    assert plan["requires_question"] is False
    assert plan["draft"] is False
    assert plan["can_run"] is True

    res = client.post("/api/query", json={"question": "", "generate": True, "graph": graph})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "completed", body.get("error")
    assert body["index_id"] is None
    assert "Handled" in body["answer"]["text"]
    assert "question=NONE" in body["answer"]["text"]

    # Saved run detail & run list work without an index_id
    run_id = body["run_id"]
    detail = client.get(f"/api/runs/{run_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["index_id"] is None
    assert client.get("/api/runs").json()[0]["id"] == run_id


def test_query_node_requires_question_even_without_index(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter, task_generator=_EchoAgentGenerator())
    client = TestClient(app)

    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "agent",
        "nodes": [
            {"id": "query", "type": "query", "parameters": {}},
            {"id": "agent", "type": "agent", "parameters": {"prompt": "Respond succinctly."}},
        ],
        "edges": [{"source": "query", "source_port": "query", "target": "agent", "target_port": "query"}],
    }

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["requires_index"] is False
    assert plan["requires_question"] is True
    assert plan["can_run"] is True

    empty_q = client.post("/api/query", json={"question": "   ", "generate": True, "graph": graph})
    assert empty_q.status_code == 422

    ok = client.post("/api/query", json={"question": "Hello!", "generate": True, "graph": graph})
    assert ok.status_code == 200, ok.text
    assert "question=Hello!" in ok.json()["answer"]["text"]


def test_rag_graph_still_requires_index_when_workspace_empty(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter, task_generator=_EchoAgentGenerator())
    client = TestClient(app)

    baseline = client.get("/api/graphs/template/baseline").json()
    plan = client.post("/api/graphs/validate", json={"graph": baseline, "generate": False}).json()
    assert plan["requires_index"] is True
    assert plan["requires_question"] is True
    assert plan["draft"] is True
    assert plan["can_run"] is False

    res = client.post("/api/query", json={"question": "Find docs", "generate": False, "graph": baseline})
    assert res.status_code == 503


def test_query_in_agent_strategy_requires_question_before_starting_run(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=_EchoAgentGenerator()))
    graph = {
        "kind": "query",
        "result_node": "outer",
        "edges": [],
        "nodes": [{
            "id": "outer",
            "type": "agent",
            "parameters": {
                "strategy_graph": {
                    "kind": "query",
                    "result_node": "worker",
                    "nodes": [{"id": "question", "type": "query"}, {"id": "worker", "type": "agent"}],
                    "edges": [
                        {
                            "source": "question", "source_port": "query",
                            "target": "worker", "target_port": "query",
                        }
                    ],
                },
                "strategy_outputs": {"answer": {"node_id": "worker", "port": "answer"}},
            },
        }],
    }
    plan = client.post("/api/graphs/validate", json={"graph": graph}).json()
    assert plan["can_run"] and plan["requires_question"], plan
    response = client.post("/api/query", json={"question": "   ", "graph": graph})
    assert response.status_code == 422 and response.json()["detail"] == "Inserisci una domanda"
    assert client.get("/api/runs").json() == []
    populated = client.post("/api/query", json={"question": "Hello!", "graph": graph}).json()
    assert "question=Hello!" in populated["answer"]["text"]


def test_graph_requires_helpers_detect_inline_tools_and_nested_graphs():
    from raglab.graphs import Graph, graph_requires_index, graph_requires_question

    calc_only = Graph.model_validate(
        {
            "kind": "query",
            "result_node": "agent",
            "nodes": [
                {
                    "id": "agent",
                    "type": "agent",
                    "parameters": {"inline_tools": {"enabled": ["calculator"]}},
                }
            ],
            "edges": [],
        }
    )
    assert graph_requires_index(calc_only) is False
    assert graph_requires_question(calc_only) is False

    search_inline = Graph.model_validate(
        {
            "kind": "query",
            "result_node": "agent",
            "nodes": [
                {
                    "id": "agent",
                    "type": "agent",
                    "parameters": {"inline_tools": {"enabled": ["search", "calculator"]}},
                }
            ],
            "edges": [],
        }
    )
    assert graph_requires_index(search_inline) is True
    assert graph_requires_question(search_inline) is False

    nested_retrieve_and_query = Graph.model_validate(
        {
            "kind": "query",
            "result_node": "outer",
            "nodes": [
                {
                    "id": "outer",
                    "type": "agent",
                    "parameters": {
                        "strategy_graph": {
                            "kind": "query",
                            "result_node": "worker",
                            "nodes": [
                                {"id": "q", "type": "query"},
                                {"id": "ret", "type": "retrieve", "parameters": {"mode": "bm25"}},
                                {"id": "worker", "type": "agent"},
                            ],
                            "edges": [
                                {
                                    "source": "q",
                                    "source_port": "query",
                                    "target": "ret",
                                    "target_port": "query",
                                },
                                {
                                    "source": "ret",
                                    "source_port": "evidence",
                                    "target": "worker",
                                    "target_port": "evidence",
                                },
                            ],
                        },
                        "strategy_outputs": {"answer": {"node_id": "worker", "port": "answer"}},
                    },
                }
            ],
            "edges": [],
        }
    )
    assert graph_requires_index(nested_retrieve_and_query) is True
    assert graph_requires_question(nested_retrieve_and_query) is True
