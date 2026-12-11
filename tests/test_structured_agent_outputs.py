import json

from fastapi.testclient import TestClient

from raglab.api import create_app


class StructuredAgentModel:
    def __init__(self, *, invalid=False):
        self.calls = []
        self.invalid = invalid

    def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
        self.calls.append((system, payload))
        citations = ["S1"] if payload.get("sources") else []
        if payload.get("data"):
            value = {"action": "final", "answer": "Approved", "citations": citations, "abstained": False}
        else:
            value = {
                "action": "final",
                "answer": "The request is valid.",
                "citations": citations,
                "abstained": False,
                "data": {"approved": "yes" if self.invalid else True, "reason": "valid request"},
            }
        return json.dumps(value), {"cost": 0.0, "cost_source": "local", "response_model": "mock"}


def _graph():
    return {
        "schema_version": 1,
        "kind": "query",
        "result_node": "reviewer",
        "nodes": [
            {
                "id": "classifier",
                "type": "agent",
                "parameters": {
                    "output_fields": [
                        {"name": "approved", "type": "Boolean"},
                        {"name": "reason", "type": "String"},
                    ]
                },
            },
            {"id": "reviewer", "type": "agent"},
        ],
        "edges": [
            {"source": "classifier", "source_port": "data", "target": "reviewer", "target_port": "data"}
        ],
    }


def test_agent_outputs_are_typed_and_pass_to_downstream_agent(tmp_path, counter):
    model = StructuredAgentModel()
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=model))
    graph = _graph()

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["valid"] is True, plan.get("errors")

    run = client.post(
        "/api/query",
        json={"question": "Check this request", "generate": True, "graph": graph},
    ).json()
    assert run["status"] == "completed", run.get("error")
    assert model.calls[1][1]["data"] == {"approved": True, "reason": "valid request"}
    assert run["answer"]["text"] == "Approved"
    artifacts = client.get(f"/api/runs/{run['run_id']}/nodes/classifier").json()
    assert artifacts["output"]["approved"] is True
    assert artifacts["output"]["reason"] == "valid request"


def test_structured_agent_chain_keeps_citation_provenance(lab):
    index, store, counter, _ = lab
    model = StructuredAgentModel()
    client = TestClient(create_app(store.root, counter=counter, task_generator=model))
    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "reviewer",
        "nodes": [
            {"id": "question", "type": "query"},
            {"id": "index", "type": "index_ref", "parameters": {"index_id": index.id}},
            {"id": "retrieve", "type": "retrieve"},
            {
                "id": "classifier",
                "type": "agent",
                "parameters": {
                    "output_fields": [
                        {"name": "approved", "type": "Boolean"},
                        {"name": "reason", "type": "String"},
                    ]
                },
            },
            {"id": "reviewer", "type": "agent"},
        ],
        "edges": [
            {"source": "question", "source_port": "query", "target": "retrieve", "target_port": "query"},
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "question", "source_port": "query", "target": "classifier", "target_port": "query"},
            {
                "source": "retrieve",
                "source_port": "evidence",
                "target": "classifier",
                "target_port": "evidence",
            },
            {
                "source": "classifier",
                "source_port": "answer",
                "target": "reviewer",
                "target_port": "previous",
            },
            {
                "source": "classifier",
                "source_port": "evidence",
                "target": "reviewer",
                "target_port": "evidence",
            },
            {"source": "classifier", "source_port": "data", "target": "reviewer", "target_port": "data"},
        ],
    }
    run = client.post(
        "/api/query",
        json={"question": "How does FastAPI handle errors?", "generate": True, "graph": graph},
    ).json()

    assert run["status"] == "completed", run.get("error")
    citations = run["answer"]["citations"]
    assert citations and citations[0]["chunk_id"]
    received = client.get(f"/api/runs/{run['run_id']}/nodes/reviewer").json()["input"]
    assert received["data"] == {"approved": True, "reason": "valid request"}
    assert received["evidence"]


def test_agent_rejects_output_field_type_mismatch_at_source_node(tmp_path, counter):
    model = StructuredAgentModel(invalid=True)
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=model))
    run = client.post(
        "/api/query",
        json={"question": "Check this request", "generate": True, "graph": _graph()},
    ).json()

    assert run["status"] == "failed"
    event = next(event for event in run["trace"] if event["node_id"] == "classifier")
    assert event["status"] == "failed"
    assert "classifier" in event["error"]
    assert "approved" in event["error"]


def test_agent_output_incompatible_edge_is_rejected_by_graph_validation(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    graph = _graph()
    graph["edges"] = [
        {"source": "classifier", "source_port": "approved", "target": "reviewer", "target_port": "previous"}
    ]
    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()

    assert plan["valid"] is False
    assert any(
        error["code"] == "incompatible_port_type" and error["node_id"] == "reviewer"
        for error in plan["errors"]
    )
