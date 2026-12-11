import json

from fastapi.testclient import TestClient

from raglab.api import create_app


class StrategyModel:
    def __init__(self):
        self.calls = []

    def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
        self.calls.append((system, payload))
        return (
            json.dumps({"action": "final", "answer": "Reviewed", "citations": [], "abstained": False}),
            {"cost": 0.0, "cost_source": "local", "response_model": "mock"},
        )


def _strategy_graph():
    return {
        "schema_version": 1,
        "kind": "query",
        "result_node": "worker",
        "nodes": [
            {
                "id": "transform",
                "type": "python",
                "parameters": {
                    "code": 'def run(args, context):\n    return {"normalized": args["question"]}\n',
                    "bindings": {"question": {"port": "query", "path": "effective"}},
                },
            },
            {"id": "worker", "type": "agent", "parameters": {"max_steps": 1}},
        ],
        "edges": [
            {"source": "transform", "source_port": "data", "target": "worker", "target_port": "data"}
        ],
    }


def _graph():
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
                    "strategy_graph": _strategy_graph(),
                    "strategy_inputs": {"query": {"node_id": "transform", "port": "query"}},
                    "strategy_outputs": {"answer": {"node_id": "worker", "port": "answer"}},
                },
            },
        ],
        "edges": [
            {"source": "question", "source_port": "query", "target": "strategy", "target_port": "query"}
        ],
    }


def test_nested_strategy_uses_shared_run_and_scoped_artifact_path(tmp_path, counter):
    model = StrategyModel()
    client = TestClient(
        create_app(tmp_path / "ws", counter=counter, task_generator=model, allow_local_execution=True)
    )
    graph = _graph()

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["valid"] is True, plan.get("errors")
    assert plan["max_api_calls_estimate"] == 1

    run = client.post(
        "/api/query", json={"question": "Normalize this question", "generate": True, "graph": graph}
    ).json()
    assert run["status"] == "completed", run.get("error")
    assert model.calls[0][1]["data"] == {"normalized": "Normalize this question"}
    assert run["answer"]["text"] == "Reviewed"
    assert [event["sequence"] for event in run["trace"]] == list(range(1, len(run["trace"]) + 1))
    event = next(
        (event for event in run["trace"] if event.get("node_path") == ["strategy", "transform"]),
        None,
    )
    assert event is not None, run["trace"]
    assert event["status"] == "completed"
    artifact = client.get(f"/api/runs/{run['run_id']}/nodes/transform?scope=strategy").json()
    assert artifact["output"]["data"] == {"normalized": "Normalize this question"}
    assert run["pipeline"]["calls"][0]["node_path"] == ["strategy", "worker"]


def test_nested_strategy_preflight_rejects_missing_external_binding(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    graph = _graph()
    graph["nodes"][1]["parameters"]["strategy_inputs"] = {}
    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()

    assert plan["valid"] is False
    assert any(
        "strategy" in error["message"] and "input" in error["message"]
        for error in plan["errors"]
    ), plan["errors"]
    error = next(error for error in plan["errors"] if error.get("node_path"))
    assert error["node_path"] == ["strategy", "transform"]


def test_nested_strategy_preflight_rejects_two_bindings_to_same_input(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    graph = _graph()
    graph["nodes"][1]["parameters"]["strategy_inputs"]["data"] = {
        "node_id": "transform",
        "port": "query",
    }
    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()

    assert plan["valid"] is False
    assert any(error["code"] == "duplicate_strategy_input" for error in plan["errors"]), plan["errors"]


def test_saved_strategy_revision_reuses_as_single_terminal_without_question(tmp_path, counter):
    model = StrategyModel()
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=model))
    parameters = {
        "strategy_graph": {
            "schema_version": 1,
            "kind": "query",
            "result_node": "worker",
            "nodes": [{"id": "worker", "type": "agent", "parameters": {"prompt": "Produce a status."}}],
            "edges": [],
        },
        "strategy_outputs": {"answer": {"node_id": "worker", "port": "answer"}},
    }
    saved = client.post(
        "/api/node-library",
        json={"name": "Status strategy", "node_type": "agent", "parameters": parameters},
    ).json()
    definition = client.get(f"/api/node-library/{saved['id']}").json()

    for node_id in ("first", "second"):
        graph = {
            "schema_version": 1,
            "kind": "query",
            "result_node": node_id,
            "nodes": [
                {
                    "id": node_id,
                    "type": "agent",
                    "parameters": definition["parameters"],
                    "library_definition_id": saved["definition_id"],
                    "library_revision_id": saved["id"],
                }
            ],
            "edges": [],
        }
        plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
        assert plan["valid"] is True, plan.get("errors")
        assert plan["requires_question"] is False
        run = client.post("/api/query", json={"question": "", "generate": True, "graph": graph}).json()
        assert run["status"] == "completed", run.get("error")
        assert run["answer"]["text"] == "Reviewed"
        assert run["graph"]["nodes"][0]["library_revision_id"] == saved["id"]
