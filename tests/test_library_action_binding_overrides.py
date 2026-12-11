import json

import httpx
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.graphs import Edge, Graph, Node


def test_two_python_instances_can_override_bindings_without_unpinning(web_lab):
    _, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    client.app.state.local_execution_override = True
    parameters = {
        "code": "def run(args, context):\n    return {'value': args['question'] + '!'}\n",
        "bindings": {"question": {"port": "query", "path": "effective"}},
        "output_schema": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    }
    saved = client.post(
        "/api/node-library",
        json={"name": "Mapped transform", "node_type": "python", "parameters": parameters},
    ).json()
    second_parameters = {
        **saved["parameters"],
        "bindings": {"question": {"port": "data", "path": "value"}},
    }
    graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="first",
                type="python",
                parameters=saved["parameters"],
                library_definition_id=saved["definition_id"],
                library_revision_id=saved["id"],
            ),
            Node(
                id="second",
                type="python",
                parameters=second_parameters,
                library_definition_id=saved["definition_id"],
                library_revision_id=saved["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="first", target_port="query"),
            Edge(source="first", source_port="data", target="second", target_port="data"),
            Edge(source="second", source_port="data", target="answer", target_port="data"),
        ),
    )

    response = client.post(
        "/api/query",
        json={"question": "from query", "generate": False, "graph": graph.model_dump(mode="json")},
    )
    assert response.status_code == 200, response.text
    run = response.json()
    assert client.get(f"/api/runs/{run['run_id']}/nodes/first").json()["output"]["data"] == {
        "value": "from query!"
    }
    assert client.get(f"/api/runs/{run['run_id']}/nodes/second").json()["output"]["data"] == {
        "value": "from query!!"
    }
    revision_rows = {row["node_id"]: row for row in run["node_revisions"]}
    assert revision_rows["first"]["revision_id"] == revision_rows["second"]["revision_id"] == saved["id"]
    assert revision_rows["first"]["config_hash"] != revision_rows["second"]["config_hash"]

    forged = graph.model_dump(mode="json")
    forged["nodes"][2]["parameters"]["code"] += "\n# forbidden per-instance edit\n"
    rejected = client.post(
        "/api/query", json={"question": "blocked", "generate": False, "graph": forged}
    )
    assert rejected.status_code == 422
    assert "revisione libreria" in rejected.text.lower() or "library revision" in rejected.text.lower()


def test_two_http_instances_can_override_bindings_against_pinned_manifest(web_lab, monkeypatch):
    from raglab import endpoint_tools

    _, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    endpoint_response = client.post(
        "/api/tools/endpoints",
        json={
            "name": "MappedHTTP",
            "description": "Returns an answer",
            "url": "http://127.0.0.1:9999/v1",
            "input_schema": {
                "type": "object",
                "properties": {"question": {"type": "string"}},
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    )
    assert endpoint_response.status_code == 200, endpoint_response.text
    endpoint = endpoint_response.json()
    parameters = {
        "endpoint_id": endpoint["id"],
        "bindings": {"question": {"port": "query", "path": "effective"}},
        "output_schema": {"type": "object", "properties": {"answer": {"type": "string"}}},
        "output_path": "answer",
    }
    saved = client.post(
        "/api/node-library",
        json={"name": "Mapped HTTP", "node_type": "http", "parameters": parameters},
    ).json()
    second_parameters = {
        **saved["parameters"],
        "bindings": {"question": {"port": "data", "path": ""}},
    }
    requests = []
    monkeypatch.setattr(
        endpoint_tools,
        "pooled_client",
        lambda **kwargs: httpx.Client(
            transport=httpx.MockTransport(
                lambda request: (
                    requests.append(json.loads(request.content))
                    or httpx.Response(200, json={"answer": "from HTTP"})
                )
            ),
            timeout=kwargs.get("timeout"),
        ),
    )
    graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="first",
                type="http",
                parameters=saved["parameters"],
                library_definition_id=saved["definition_id"],
                library_revision_id=saved["id"],
            ),
            Node(
                id="second",
                type="http",
                parameters=second_parameters,
                library_definition_id=saved["definition_id"],
                library_revision_id=saved["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="first", target_port="query"),
            Edge(source="first", source_port="data", target="second", target_port="data"),
            Edge(source="second", source_port="data", target="answer", target_port="data"),
        ),
    )

    response = client.post(
        "/api/query",
        json={"question": "from query", "generate": False, "graph": graph.model_dump(mode="json")},
    )
    assert response.status_code == 200, response.text
    run = response.json()
    assert requests == [{"question": "from query"}, {"question": "from HTTP"}]
    revision_rows = {row["node_id"]: row for row in run["node_revisions"]}
    assert revision_rows["first"]["revision_id"] == revision_rows["second"]["revision_id"] == saved["id"]
    assert revision_rows["first"]["config_hash"] != revision_rows["second"]["config_hash"]

    incompatible_schema = {
        **saved["parameters"],
        "output_schema": {
            "type": "object",
            "properties": {"answer": {"type": "number"}},
        },
    }
    forged = graph.model_dump(mode="json")
    forged["nodes"][2]["parameters"] = {**incompatible_schema, "bindings": second_parameters["bindings"]}
    rejected = client.post(
        "/api/query", json={"question": "blocked", "generate": False, "graph": forged}
    )
    assert rejected.status_code == 422
    assert "revisione libreria" in rejected.text.lower() or "library revision" in rejected.text.lower()
