import json

from fastapi.testclient import TestClient

from raglab.api import create_app


class PromptModel:
    def __init__(self):
        self.calls = []

    def complete_json(self, system, payload, max_output_tokens=768, **kwargs):
        self.calls.append((system, payload))
        return json.dumps(
            {"action": "final", "answer": "Prompt completed", "citations": [], "abstained": False}
        ), {"cost": 0.0, "cost_source": "local", "response_model": "mock"}


def test_prompt_only_agent_terminal_runs_without_index_or_question(tmp_path, counter):
    model = PromptModel()
    client = TestClient(create_app(tmp_path / "ws", counter=counter, task_generator=model))
    graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "agent",
        "nodes": [
            {
                "id": "agent",
                "type": "agent",
                "parameters": {"prompt": "Return a short greeting.", "max_steps": 1},
            }
        ],
        "edges": [],
    }

    result = client.post("/api/query", json={"graph": graph, "generate": True})

    assert result.status_code == 200, result.text
    payload = result.json()
    assert payload["status"] == "completed", payload.get("error")
    assert payload["answer"]["text"] == "Prompt completed"
    assert payload["index_id"] is None
    assert model.calls[0][1]["question"] in (None, ""), model.calls
    assert model.calls[0][1]["sources"] == ""


def test_default_query_still_requires_a_question_and_index(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))

    result = client.post("/api/query", json={})

    assert result.status_code == 422
