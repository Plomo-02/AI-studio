import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app


def _run_execution(client, graph, question="Summarize the source"):
    execution_id = client.post(
        "/api/executions",
        json={"question": question, "generate": True, "graph": graph},
    ).json()["id"]
    for _ in range(500):
        execution = client.get(f"/api/executions/{execution_id}").json()
        if execution["status"] != "running":
            return execution
        time.sleep(0.01)
    raise AssertionError("Execution did not finish in time")


class RepeatModel:
    def __init__(self, *, always_continue=False):
        self.calls = []
        self.always_continue = always_continue

    def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
        self.calls.append(payload)
        iteration = (payload.get("data") or {}).get("iteration", 0) + 1
        value = {
            "action": "final",
            "answer": "Approved after review" if iteration == 2 else "Needs revision",
            "citations": ["S1"] if payload.get("sources") else [],
            "abstained": False,
            "data": {
                "iteration": iteration,
                "feedback": "approved" if iteration == 2 else "revise the summary",
                "continue": self.always_continue or iteration < 2,
            },
        }
        return json.dumps(value), {"cost": 0.0, "cost_source": "local", "response_model": "mock"}


def _repeat_graph(index_id):
    body = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "worker",
        "nodes": [
            {
                "id": "worker",
                "type": "agent",
                "parameters": {
                    "max_steps": 1,
                    "output_fields": [
                        {"name": "iteration", "type": "Integer"},
                        {"name": "feedback", "type": "String"},
                        {"name": "continue", "type": "Boolean"},
                    ],
                },
            }
        ],
        "edges": [],
    }
    repeat = {
        "id": "retry",
        "type": "repeat",
        "parameters": {
            "body_graph": body,
            "inputs": {
                "query": {"node_id": "worker", "port": "query"},
                "evidence": {"node_id": "worker", "port": "evidence"},
            },
            "outputs": {
                "answer": {"node_id": "worker", "port": "answer"},
                "evidence": {"node_id": "worker", "port": "evidence"},
                "data": {"node_id": "worker", "port": "data"},
            },
            "state_input": {"node_id": "worker", "port": "data"},
            "state_output": {"node_id": "worker", "port": "data"},
            "continue_output": {"node_id": "worker", "port": "continue"},
            "initial_state": {},
            "max_iterations": 3,
            "limit_outcome": "error",
        },
    }
    return {
        "schema_version": 1,
        "kind": "query",
        "result_node": "strategy",
        "nodes": [
            {"id": "question", "type": "query"},
            {"id": "index", "type": "index_ref", "parameters": {"index_id": index_id}},
            {"id": "retrieve", "type": "retrieve"},
            {
                "id": "strategy",
                "type": "agent",
                "parameters": {
                    "strategy_graph": {
                        "schema_version": 1,
                        "kind": "query",
                        "result_node": "retry",
                        "nodes": [repeat],
                        "edges": [],
                    },
                    "strategy_inputs": {
                        "query": {"node_id": "retry", "port": "query"},
                        "evidence": {"node_id": "retry", "port": "evidence"},
                    },
                    "strategy_outputs": {
                        "answer": {"node_id": "retry", "port": "answer"},
                        "evidence": {"node_id": "retry", "port": "evidence"},
                        "data": {"node_id": "retry", "port": "data"},
                    },
                },
            },
        ],
        "edges": [
            {"source": "question", "source_port": "query", "target": "retrieve", "target_port": "query"},
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "question", "source_port": "query", "target": "strategy", "target_port": "query"},
            {
                "source": "retrieve",
                "source_port": "evidence",
                "target": "strategy",
                "target_port": "evidence",
            },
        ],
    }


def test_repeat_transfers_state_and_citations_with_scoped_trace(lab):
    index, store, counter, _ = lab
    model = RepeatModel()
    client = TestClient(create_app(store.root, counter=counter, task_generator=model))
    graph = _repeat_graph(index.id)

    plan = client.post("/api/graphs/validate", json={"graph": graph, "generate": True}).json()
    assert plan["valid"] is True, plan.get("errors")
    assert plan["max_api_calls_estimate"] >= 2
    execution = _run_execution(client, graph)
    result = execution["result"]

    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "Approved after review"
    assert result["answer"]["citations"] and result["answer"]["citations"][0]["chunk_id"]
    assert model.calls[1]["data"]["feedback"] == "revise the summary"
    assert model.calls[1]["sources"] == model.calls[0]["sources"]
    repeat_event = next(
        event for event in result["trace"] if event.get("node_path") == ["strategy", "retry"]
    )
    assert repeat_event["diagnostics"]["iterations"] == 2
    scopes = {tuple(event.get("node_path", [])) for event in result["trace"]}
    assert ("strategy", "retry", "iteration-1", "worker") in scopes
    assert ("strategy", "retry", "iteration-2", "worker") in scopes
    progress_events = [event for event in execution["events"] if event["kind"].startswith("node_")]
    assert progress_events and all(event.get("node_path") for event in progress_events)
    artifact = client.get(
        f"/api/runs/{result['run_id']}/nodes/worker?scope=strategy&scope=retry&scope=iteration-2"
    )
    assert artifact.status_code == 200
    assert artifact.json()["output"]["answer"]["text"] == "Approved after review"


@pytest.mark.parametrize("limit_outcome", ["last_result", "error"])
def test_repeat_applies_configured_outcome_at_iteration_limit(lab, limit_outcome):
    index, store, counter, _ = lab
    model = RepeatModel(always_continue=True)
    client = TestClient(create_app(store.root, counter=counter, task_generator=model))
    graph = _repeat_graph(index.id)
    repeat = graph["nodes"][3]["parameters"]["strategy_graph"]["nodes"][0]
    repeat["parameters"]["max_iterations"] = 2
    repeat["parameters"]["limit_outcome"] = limit_outcome
    execution = _run_execution(client, graph, "Summarize")
    result = execution["result"]

    if limit_outcome == "error":
        assert result["status"] == "failed"
        assert "limit of 2 iterations" in result["error"]
    else:
        assert result["status"] == "completed", result.get("error")
        repeat_event = next(event for event in result["trace"] if event["node_id"] == "retry")
        assert repeat_event["diagnostics"]["exit_reason"] == "limit_last_result"
    assert len(model.calls) == 2


def test_repeat_cancellation_before_next_iteration_prevents_invocation(lab):
    index, store, counter, _ = lab
    entered, release = threading.Event(), threading.Event()

    class BlockingRepeatModel(RepeatModel):
        def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
            entered.set()
            assert release.wait(5)
            return super().complete_json(system, payload, max_output_tokens, **kwargs)

    model = BlockingRepeatModel(always_continue=True)
    client = TestClient(create_app(store.root, counter=counter, task_generator=model))
    graph = _repeat_graph(index.id)

    execution_id = client.post(
        "/api/executions",
        json={"question": "Summarize", "generate": True, "graph": graph},
    ).json()["id"]
    assert entered.wait(5)
    assert client.post(f"/api/executions/{execution_id}/cancel").json()["cancel_requested"]
    release.set()
    for _ in range(500):
        execution = client.get(f"/api/executions/{execution_id}").json()
        if execution["status"] != "running":
            break
        time.sleep(0.01)
    assert execution["status"] == "cancelled"
    assert len(model.calls) == 1
    assert not any(
        event.get("kind") == "node_started"
        and event.get("node_path", [])[:3] == ["strategy", "retry", "iteration-2"]
        for event in execution["events"]
    )
