import json

import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app


class ConditionModel:
    def __init__(self, value):
        self.value = value
        self.calls = []

    def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
        self.calls.append(payload)
        if payload.get("data") is None:
            value = {
                "action": "final",
                "answer": "Classified",
                "citations": [],
                "abstained": False,
                "data": {"approved": self.value},
            }
        else:
            value = {
                "action": "final",
                "answer": f"Reached {payload['data']['branch']}",
                "citations": [],
                "abstained": False,
            }
        return json.dumps(value), {"cost": 0.0, "cost_source": "local", "response_model": "mock"}


def _conditional_graph(value=True):
    strategy = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "answers",
        "nodes": [
            {
                "id": "check",
                "type": "agent",
                "parameters": {
                    "max_steps": 1,
                    "output_fields": [{"name": "approved", "type": "Boolean"}],
                },
            },
            {"id": "condition", "type": "condition"},
            {
                "id": "then_python",
                "type": "python",
                "parameters": {
                    "code": 'def run(args, context):\n    return {"branch": "then"}\n',
                    "bindings": {"approved": {"port": "data", "path": "approved"}},
                },
            },
            {
                "id": "else_python",
                "type": "python",
                "parameters": {
                    "code": 'def run(args, context):\n    return {"branch": "else"}\n',
                    "bindings": {"approved": {"port": "data", "path": "approved"}},
                },
            },
            {"id": "then_agent", "type": "agent", "parameters": {"max_steps": 1}},
            {"id": "else_agent", "type": "agent", "parameters": {"max_steps": 1}},
            {"id": "answers", "type": "answer_merge"},
        ],
        "edges": [
            {"source": "check", "source_port": "approved", "target": "condition", "target_port": "value"},
            {"source": "check", "source_port": "data", "target": "then_python", "target_port": "data"},
            {"source": "check", "source_port": "data", "target": "else_python", "target_port": "data"},
            {"source": "condition", "source_port": "true", "target": "then_python", "target_port": "control"},
            {
                "source": "condition",
                "source_port": "false",
                "target": "else_python",
                "target_port": "control",
            },
            {"source": "then_python", "source_port": "data", "target": "then_agent", "target_port": "data"},
            {"source": "else_python", "source_port": "data", "target": "else_agent", "target_port": "data"},
            {"source": "then_agent", "source_port": "answer", "target": "answers", "target_port": "a"},
            {"source": "else_agent", "source_port": "answer", "target": "answers", "target_port": "b"},
        ],
    }
    return {
        "schema_version": 1,
        "kind": "query",
        "result_node": "strategy",
        "nodes": [
            {"id": "question", "type": "query"},
            {
                "id": "strategy",
                "type": "agent",
                "parameters": {
                    "strategy_graph": strategy,
                    "strategy_inputs": {
                        "query": {"node_id": "check", "port": "query"},
                    },
                    "strategy_outputs": {"answer": {"node_id": "answers", "port": "answer"}},
                },
            },
        ],
        "edges": [
            {"source": "question", "source_port": "query", "target": "strategy", "target_port": "query"}
        ],
    }


@pytest.mark.parametrize(
    ("value", "route", "selected", "skipped", "branch"),
    [(True, "true", "then", "else", "then"), (False, "false", "else", "then", "else")],
)
def test_boolean_condition_runs_one_branch_and_skips_the_other(
    tmp_path, counter, monkeypatch, value, route, selected, skipped, branch
):
    import raglab.composable as composable

    calls = []
    original = composable.execute_python_tool_with_meta

    def spy(tool, arguments, context):
        calls.append(tool.code)
        return original(tool, arguments, context)

    monkeypatch.setattr(composable, "execute_python_tool_with_meta", spy)
    model = ConditionModel(value)
    client = TestClient(
        create_app(tmp_path / "ws", counter=counter, task_generator=model, allow_local_execution=True)
    )
    graph = _conditional_graph()

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["valid"] is True, plan.get("errors")
    result = client.post(
        "/api/query", json={"question": "Choose a branch", "generate": True, "graph": graph}
    ).json()

    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == f"Reached {branch}"
    condition = next(event for event in result["trace"] if event["node_id"] == "condition")
    assert condition["diagnostics"]["selected_route"] == route
    by_id = {event["node_id"]: event for event in result["trace"]}
    assert by_id[f"{selected}_python"]["status"] == "completed"
    assert by_id[f"{skipped}_python"]["status"] == "skipped"
    assert len(calls) == 1 and branch in calls[0]
    assert len(model.calls) == 2


@pytest.mark.parametrize("take_else_branch", [False, True])
def test_missing_skill_fails_only_the_branch_that_uses_it(tmp_path, counter, take_else_branch):
    model = ConditionModel(not take_else_branch)
    client = TestClient(
        create_app(tmp_path / "ws", counter=counter, task_generator=model, allow_local_execution=True)
    )
    graph = _conditional_graph()
    strategy = graph["nodes"][1]["parameters"]["strategy_graph"]
    else_agent = next(node for node in strategy["nodes"] if node["id"] == "else_agent")
    else_agent["parameters"]["skills"] = [{"skill_id": "f" * 32}]

    response = client.post(
        "/api/query", json={"question": "Choose a branch", "generate": True, "graph": graph}
    )
    assert response.status_code == 200, response.json()
    result = response.json()
    event = next(event for event in result["trace"] if event["node_id"] == "else_agent")
    if take_else_branch:
        assert result["status"] == "failed"
        assert event["status"] == "failed"
        assert "Skill non presente" in event["error"]
    else:
        assert result["status"] == "completed", result.get("error")
        assert event["status"] == "skipped"
        assert result["answer"]["text"] == "Reached then"


def test_condition_preflight_rejects_non_boolean_source(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    graph = _conditional_graph()
    strategy_nodes = graph["nodes"][1]["parameters"]["strategy_graph"]["nodes"]
    output_field = strategy_nodes[0]["parameters"]["output_fields"][0]
    output_field["type"] = "String"
    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()

    assert plan["valid"] is False
    assert any(error["code"] == "strategy_incompatible_port_type" for error in plan["errors"])


def test_condition_node_is_restricted_to_internal_strategy_canvas(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "condition",
        "nodes": [{"id": "condition", "type": "condition"}],
        "edges": [],
    }
    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()

    assert plan["valid"] is False
    assert any(error["code"] == "condition_scope_only" for error in plan["errors"])
