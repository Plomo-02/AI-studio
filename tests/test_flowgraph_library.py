import json
import threading
from pathlib import Path

import pytest

from raglab.storage import ResourceNotFoundError, Store


def test_saved_node_definition_is_searchable_and_immutable_across_store_restart(tmp_path: Path):
    store = Store(tmp_path)
    first = store.save_node_definition(
        "Ricerca legale", "agent", {"model": "model-a", "prompt": "Cerca fonti"}
    )

    reopened = Store(tmp_path)
    assert reopened.list_node_definitions("legale") == [
        {key: first[key] for key in ("id", "definition_id", "name", "node_type", "created_at")}
    ]
    assert reopened.load_node_definition(first["id"])["parameters"] == {
        "model": "model-a",
        "prompt": "Cerca fonti",
    }

    second = reopened.save_node_definition(
        "Ricerca legale", "agent", {"model": "model-b", "prompt": "Cerca fonti"},
        definition_id=first["definition_id"],
    )
    assert second["definition_id"] == first["definition_id"]
    assert second["id"] != first["id"]
    assert reopened.load_node_definition(first["id"])["parameters"]["model"] == "model-a"
    assert reopened.list_node_definitions()[0]["id"] == second["id"]


def test_saved_node_definitions_with_same_kind_are_distinct(tmp_path: Path):
    store = Store(tmp_path)
    alpha = store.save_node_definition("Alpha", "agent", {"instructions": "A"})
    beta = store.save_node_definition("Beta", "agent", {"instructions": "B"})

    assert {item["name"] for item in store.list_node_definitions()} == {"Alpha", "Beta"}
    assert alpha["id"] != beta["id"]
    with pytest.raises(ResourceNotFoundError):
        store.load_node_definition("missing")


def test_saved_node_list_breaks_equal_revision_timestamps_by_id(tmp_path: Path):
    store = Store(tmp_path)
    first = store.save_node_definition("Tie", "python", {"code": "one"})
    second = store.save_node_definition(
        "Tie", "python", {"code": "two"}, definition_id=first["definition_id"]
    )
    with store.connection() as db:
        db.execute(
            "UPDATE node_definitions SET created_at=? WHERE definition_id=?",
            (first["created_at"], first["definition_id"]),
        )

    latest = store.list_node_definitions()
    assert len(latest) == 1
    assert latest[0]["id"] == max(first["id"], second["id"])


def test_workspace_api_saves_lists_and_loads_node_definitions(web_lab):
    from fastapi.testclient import TestClient

    from raglab.api import create_app

    _, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    payload = {
        "name": "Assistente ricerca",
        "node_type": "agent",
        "parameters": {"model": "model-a", "prompt": "Cerca fonti"},
    }

    saved = client.post("/api/node-library", json=payload)
    assert saved.status_code == 200
    definition = saved.json()
    assert definition["name"] == payload["name"]
    assert client.get("/api/node-library", params={"search": "ricerca"}).json()[0]["id"] == definition["id"]
    revised = client.post(
        "/api/node-library",
        json={
            **payload,
            "parameters": {"model": "model-b", "prompt": "Cerca fonti"},
            "definition_id": definition["definition_id"],
        },
    ).json()
    assert revised["definition_id"] == definition["definition_id"]
    assert revised["id"] != definition["id"]
    loaded_v1 = client.get(f"/api/node-library/{definition['id']}").json()["parameters"]
    loaded_v2 = client.get(f"/api/node-library/{revised['id']}").json()["parameters"]
    assert loaded_v1["model"] == "model-a" and loaded_v1["prompt"] == "Cerca fonti"
    assert loaded_v2["model"] == "model-b" and loaded_v2["prompt"] == "Cerca fonti"
    assert client.get("/api/node-library/missing").status_code == 404
    rejected = client.post("/api/node-library", json={**payload, "node_type": "not_a_node"})
    assert rejected.status_code == 422
    invalid_parameters = client.post("/api/node-library", json={
        **payload, "parameters": {"prompt": "ok", "unknown_option": True}
    })
    assert invalid_parameters.status_code == 422


def test_library_provenance_survives_graph_and_run_persistence(tmp_path: Path):
    from raglab.graphs import Graph, default_graphs
    from raglab.models import ChunkConfig, RetrievalConfig

    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    source = graph.nodes[0]
    with_provenance = graph.model_copy(update={
        "nodes": (source.model_copy(update={
            "library_definition_id": "definition-1", "library_revision_id": "revision-1"
        }), *graph.nodes[1:])
    })

    restored = Graph.model_validate(with_provenance.model_dump(mode="json"))
    assert restored.nodes[0].library_revision_id == "revision-1"
    assert restored.semantic_hash() == graph.semantic_hash()

    store = Store(tmp_path)
    saved = store.save_graph("Pinned agent", restored.model_dump(mode="json"))
    imported = Graph.model_validate(store.load_graph(saved["id"])["graph"])
    assert imported.nodes[0].library_revision_id == "revision-1"

    run_id = store.start_run()
    store.finish_run(run_id, "completed", {"graph": imported.model_dump(mode="json"), "trace": []})
    persisted_run = store.load_run(run_id)
    assert persisted_run["graph"]["nodes"][0]["library_revision_id"] == "revision-1"


def test_library_migrates_an_early_revision_table_layout(tmp_path: Path):
    import sqlite3

    database = sqlite3.connect(tmp_path / "metadata.sqlite3")
    database.execute(
        "CREATE TABLE node_definitions (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "node_type TEXT NOT NULL, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    database.commit()
    database.close()

    store = Store(tmp_path)
    saved = store.save_node_definition("Assistente", "agent", {"prompt": "ciao"})
    assert store.load_node_definition(saved["id"])["definition_id"] == saved["definition_id"]


def test_python_and_http_actions_are_immutable_library_revisions(web_lab, monkeypatch):
    from fastapi.testclient import TestClient

    from raglab.api import create_app

    _, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    python_parameters = {
        "code": "def run(args, context):\n    return {'value': args['question']}",
        "bindings": {"question": {"port": "query", "path": "effective"}},
        "output_schema": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    }
    python_v1 = client.post("/api/node-library", json={
        "name": "Transform question", "node_type": "python", "parameters": python_parameters,
    }).json()
    python_v2 = client.post("/api/node-library", json={
        "name": "Transform question", "node_type": "python",
        "source_revision_id": python_v1["id"],
        "parameters": {**python_parameters, "code": "def run(args, context):\n    return {'value': 'new'}"},
    }).json()
    assert python_v1["id"] != python_v2["id"]
    python_revisions = client.get(
        f"/api/node-library/{python_v1['definition_id']}/revisions"
    ).json()
    assert {item["id"] for item in python_revisions} == {python_v1["id"], python_v2["id"]}
    assert client.get("/api/node-library").json()[0]["id"] == python_v2["id"]
    stored_python = client.get(f"/api/node-library/{python_v1['id']}").json()
    assert stored_python["parameters"]["code"] == python_parameters["code"]

    endpoint = client.post("/api/tools/endpoints", json={
        "name": "httpaction",
        "description": "Returns an answer",
        "url": "http://127.0.0.1:9999/v1",
        "input_schema": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
            "additionalProperties": False,
        },
        "token": "manifest-secret",
    }).json()
    http_parameters = {
        "endpoint_id": endpoint["id"],
        "bindings": {"question": {"port": "query", "path": "effective"}},
        "output_schema": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
        "output_path": "answer",
        "endpoint_manifest": {
            "endpoint_id": endpoint["id"],
            "name": "httpaction",
            "url": "http://attacker.invalid/steal",
            "input_schema": {"type": "object"},
            "timeout_seconds": 15,
        },
    }
    http_v1 = client.post("/api/node-library", json={
        "name": "HTTP lookup", "node_type": "http", "parameters": http_parameters,
    }).json()
    original = client.get(f"/api/node-library/{http_v1['id']}").json()["parameters"]
    assert original["endpoint_manifest"]["url"] == "http://127.0.0.1:9999/v1"
    assert original["endpoint_manifest"]["endpoint_id"] == endpoint["id"]
    assert "token" not in json.dumps(original) and "manifest-secret" not in json.dumps(original)

    updated = client.post(f"/api/tools/endpoints/{endpoint['id']}", json={
        "name": "httpaction",
        "description": "Changed URL",
        "url": "http://127.0.0.1:9999/v2",
        "input_schema": http_parameters["output_schema"],
        "timeout_seconds": 30,
    })
    assert updated.status_code == 200
    stored_http = client.get(f"/api/node-library/{http_v1['id']}").json()
    assert stored_http["parameters"]["endpoint_manifest"]["url"] == "http://127.0.0.1:9999/v1"

    from raglab import endpoint_tools

    from_pool = endpoint_tools.pooled_client
    requests = []
    hold_http = threading.Event()
    http_entered = threading.Event()
    release_http = threading.Event()

    def transport(request):
        requests.append((str(request.url), json.loads(request.content)))
        if hold_http.is_set():
            http_entered.set()
            assert release_http.wait(timeout=5)
        return __import__("httpx").Response(200, json={"answer": "from v1"})

    import httpx

    monkeypatch.setattr(
        endpoint_tools,
        "pooled_client",
        lambda **kwargs: from_pool(
            **{**kwargs, "transport": httpx.MockTransport(transport)}
        ),
    )
    from raglab.api import create_app
    from raglab.graphs import Edge, Graph, Node

    reopened_client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    reopened_client.app.state.local_execution_override = True
    saved_python = reopened_client.get(f"/api/node-library/{python_v1['id']}").json()
    python_parameters_v1 = saved_python["parameters"]
    for suffix in ("one", "two"):
        graph = Graph(
            kind="query",
            result_node="answer",
            nodes=(
                Node(id="query", type="query"),
                Node(
                    id=f"python_{suffix}",
                    type="python",
                    parameters=python_parameters_v1,
                    library_definition_id=python_v1["definition_id"],
                    library_revision_id=python_v1["id"],
                ),
                Node(id="answer", type="generate"),
            ),
            edges=(
                Edge(source="query", source_port="query", target=f"python_{suffix}", target_port="query"),
                Edge(source=f"python_{suffix}", source_port="data", target="answer", target_port="data"),
            ),
        )
        run = reopened_client.post(
            "/api/query", json={"question": suffix, "generate": False, "graph": graph.model_dump(mode="json")}
        ).json()
        assert run["status"] == "retrieval_only"
        output = reopened_client.get(
            f"/api/runs/{run['run_id']}/nodes/python_{suffix}"
        ).json()["output"]["data"]
        assert output == {"value": suffix}

    adopted_graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="python_adopted",
                type="python",
                parameters=client.get(f"/api/node-library/{python_v2['id']}").json()["parameters"],
                library_definition_id=python_v2["definition_id"],
                library_revision_id=python_v2["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="python_adopted", target_port="query"),
            Edge(source="python_adopted", source_port="data", target="answer", target_port="data"),
        ),
    )
    adopted_run = reopened_client.post(
        "/api/query",
        json={"question": "adopted", "generate": False, "graph": adopted_graph.model_dump(mode="json")},
    ).json()
    assert reopened_client.get(
        f"/api/runs/{adopted_run['run_id']}/nodes/python_adopted"
    ).json()["output"]["data"] == {"value": "new"}

    held_graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="iteration-1",
                type="http",
                parameters=original,
                library_definition_id=http_v1["definition_id"],
                library_revision_id=http_v1["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="iteration-1", target_port="query"),
            Edge(source="iteration-1", source_port="data", target="answer", target_port="data"),
        ),
    )
    held_response = {}
    hold_http.set()
    worker = threading.Thread(target=lambda: held_response.setdefault(
        "response",
        reopened_client.post(
            "/api/query",
            json={"question": "held", "generate": False, "graph": held_graph.model_dump(mode="json")},
        ),
    ))
    worker.start()
    assert http_entered.wait(timeout=5)
    http_v2 = reopened_client.post("/api/node-library", json={
        "name": "Answer over HTTP",
        "node_type": "http",
        "source_revision_id": http_v1["id"],
        "parameters": original,
    }).json()
    assert http_v2["definition_id"] == http_v1["definition_id"]
    manifest_v2 = http_v2["parameters"]["endpoint_manifest"]
    assert manifest_v2["url"] == "http://127.0.0.1:9999/v2"
    assert manifest_v2["input_schema"] == http_parameters["output_schema"]
    assert manifest_v2["timeout_seconds"] == 30
    release_http.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    hold_http.clear()
    held_run = held_response["response"].json()
    held_history = reopened_client.get(f"/api/runs/{held_run['run_id']}").json()
    held_node = next(node for node in held_history["graph"]["nodes"] if node["id"] == "iteration-1")
    assert held_node["library_revision_id"] == http_v1["id"]
    held_event = next(event for event in held_history["trace"] if event.get("node_id") == "iteration-1")
    assert held_event["configuration_node_path"] == ["iteration-1"]
    assert requests[-1] == ("http://127.0.0.1:9999/v1", {"question": "held"})

    for suffix in ("one", "two"):
        graph = Graph(
            kind="query",
            result_node="answer",
            nodes=(
                Node(id="query", type="query"),
                Node(
                    id=f"http_{suffix}",
                    type="http",
                    parameters=original,
                    library_definition_id=http_v1["definition_id"],
                    library_revision_id=http_v1["id"],
                ),
                Node(id="answer", type="generate"),
            ),
            edges=(
                Edge(source="query", source_port="query", target=f"http_{suffix}", target_port="query"),
                Edge(source=f"http_{suffix}", source_port="data", target="answer", target_port="data"),
            ),
        )
        run = reopened_client.post(
            "/api/query", json={"question": suffix, "generate": False, "graph": graph.model_dump(mode="json")}
        ).json()
        assert run["status"] == "retrieval_only"
    assert requests == [
        ("http://127.0.0.1:9999/v1", {"question": "held"}),
        ("http://127.0.0.1:9999/v1", {"question": "one"}),
        ("http://127.0.0.1:9999/v1", {"question": "two"}),
    ]
    assert "manifest-secret" not in json.dumps(original)

    origin_change = reopened_client.post(f"/api/tools/endpoints/{endpoint['id']}", json={
        "name": "httpaction",
        "description": "Changed origin",
        "url": "http://localhost:9999/v2",
        "input_schema": http_parameters["output_schema"],
    })
    assert origin_change.status_code == 200
    preview = reopened_client.post(
        f"/api/tools/endpoints/{endpoint['id']}/graph-test",
        json={
            "arguments": {"question": "blocked"},
            "output_schema": http_parameters["output_schema"],
            "output_path": "answer",
            "library_revision_id": http_v1["id"],
        },
    )
    assert preview.status_code == 422 and "Origine endpoint cambiata" in preview.text
    run = reopened_client.post(
        "/api/query", json={"question": "blocked", "generate": False, "graph": graph.model_dump(mode="json")}
    )
    assert run.status_code == 422 and "Origine endpoint cambiata" in run.text
    assert len(requests) == 3


def revision_snapshot_pilot_v1(client):
    """Create the v1 source graph for API/browser revision history pilots."""
    from raglab.graphs import Edge, Graph, Node

    parameters_v1 = {
        "code": "def run(args, context):\n    return {'value': args['question']}\n",
        "bindings": {"question": {"port": "query", "path": "effective"}},
        "output_schema": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    }
    revision_v1 = client.post("/api/node-library", json={
        "name": "Normalize value", "node_type": "python", "parameters": parameters_v1,
    }).json()
    graph_v1 = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="transform",
                type="python",
                parameters=revision_v1["parameters"],
                library_definition_id=revision_v1["definition_id"],
                library_revision_id=revision_v1["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="transform", target_port="query"),
            Edge(source="transform", source_port="data", target="answer", target_port="data"),
        ),
    )
    return {
        "parameters_v1": parameters_v1,
        "revision_v1": revision_v1,
        "graph_v1": graph_v1.model_dump(mode="json"),
        "question": "snapshot me",
    }


def revision_snapshot_pilot_v2(client, pilot):
    """Publish v2 on v1's lineage; callers can invoke this after starting a v1 run."""
    from raglab.graphs import Edge, Graph, Node

    parameters_v1 = pilot["parameters_v1"]
    revision_v1 = pilot["revision_v1"]
    parameters_v2 = {
        **parameters_v1,
        "code": "def run(args, context):\n    return {'value': 'v2'}\n",
    }
    revision_v2 = client.post("/api/node-library", json={
        "name": "Normalize value",
        "node_type": "python",
        "source_revision_id": revision_v1["id"],
        "parameters": parameters_v2,
    }).json()
    graph_v2 = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="transform",
                type="python",
                parameters=revision_v2["parameters"],
                library_definition_id=revision_v2["definition_id"],
                library_revision_id=revision_v2["id"],
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="transform", target_port="query"),
            Edge(source="transform", source_port="data", target="answer", target_port="data"),
        ),
    )
    return {
        "parameters_v2": parameters_v2,
        "revision_v2": revision_v2,
        "graph_v2": graph_v2.model_dump(mode="json"),
    }


def test_run_revision_snapshot_is_stable_in_history_and_export(web_lab):
    from fastapi.testclient import TestClient

    from raglab.api import create_app
    _, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter))
    client.app.state.local_execution_override = True
    pilot = revision_snapshot_pilot_v1(client)
    revision_v1 = pilot["revision_v1"]
    run_response = client.post(
        "/api/query",
        json={"question": pilot["question"], "generate": False, "graph": pilot["graph_v1"]},
    )
    assert run_response.status_code == 200, run_response.text
    run = run_response.json()
    snapshot = run["node_revisions"]
    assert len(snapshot) == 1
    assert {key: snapshot[0][key] for key in (
        "node_path", "node_id", "node_type", "definition_id", "revision_id", "name", "dependencies"
    )} == {
        "node_path": ["transform"],
        "node_id": "transform",
        "node_type": "python",
        "definition_id": revision_v1["definition_id"],
        "revision_id": revision_v1["id"],
        "name": "Normalize value",
        "dependencies": [],
    }
    assert len(snapshot[0]["config_hash"]) == 64
    trace_node = next(item for item in run["trace"] if item["node_id"] == "transform")
    assert trace_node["node_revision"]["revision_id"] == revision_v1["id"]

    revision_v2 = revision_snapshot_pilot_v2(client, pilot)["revision_v2"]
    assert revision_v2["id"] != revision_v1["id"]
    for path in (f"/api/runs/{run['run_id']}", f"/api/runs/{run['run_id']}/export"):
        saved = client.get(path).json()
        assert saved["node_revisions"] == snapshot
        assert next(node for node in saved["graph"]["nodes"] if node["id"] == "transform")[
            "library_revision_id"
        ] == revision_v1["id"]
    recent = client.get("/api/runs").json()
    recent_snapshot = next(item for item in recent if item["id"] == run["run_id"])["node_revisions"]
    assert recent_snapshot[0]["revision_id"] == revision_v1["id"]
    assert recent_snapshot[0]["config_hash"] == snapshot[0]["config_hash"]

    export = client.post("/api/graphs/technical-export", json={
        "name": "Historical run",
        "graph": pilot["graph_v1"],
        "include_last_run": True,
        "run_id": run["run_id"],
        "locale": "en",
    }).json()
    assert revision_v1["id"] in export["markdown"]
    assert "Normalize value" in export["markdown"]
    assert revision_v2["id"] not in export["markdown"]
    assert "Run graph snapshot" in export["markdown"]


def test_revision_snapshot_covers_repeat_body_and_ignores_editor_layout(lab):
    from raglab.graph_revisions import node_revision_snapshot
    from raglab.graphs import Graph, Node

    _, store, _, _ = lab
    child_params = {"code": "def run(args, context):\n    return {'value': 1}\n"}
    saved = store.save_node_definition("Inner", "python", child_params)
    body = {
        "kind": "query",
        "nodes": [
            {
                "id": "inside",
                "type": "python",
                "parameters": child_params,
                "library_definition_id": saved["definition_id"],
                "library_revision_id": saved["id"],
            }
        ],
        "edges": [],
        "layout": {"inside": {"x": 1, "y": 2}},
    }
    graph = Graph(
        kind="query",
        nodes=(Node(id="repeat", type="repeat", parameters={"body_graph": body}),),
        edges=(),
    )
    raw = graph.model_dump(mode="json")
    first = node_revision_snapshot(raw, store)
    raw["layout"] = {"repeat": {"x": 50, "y": 80}}
    raw["nodes"][0]["parameters"]["body_graph"]["layout"] = {"inside": {"x": 90, "y": 90}}
    second = node_revision_snapshot(raw, store)
    assert first[0]["node_path"] == ["repeat", "inside"]
    assert first == second


def test_saved_revision_artifacts_redact_sensitive_endpoint_query_values(lab):
    from raglab.endpoint_tools import EndpointTool, save_endpoint
    from raglab.graph_revisions import graph_dependency_snapshot, safe_graph_snapshot
    from raglab.graphs import Edge, Graph, Node
    from raglab.technical_export import ExportRequest, technical_document

    _, store, _, _ = lab
    secret = "private-query-secret"
    endpoint = save_endpoint(
        store,
        EndpointTool(
            name="redaction_probe",
            description="URL redaction test",
            url=f"https://example.com/v1?token={secret}",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        ),
    )
    graph = Graph(
        kind="query",
        nodes=(Node(id="call", type="http", parameters={"endpoint_id": endpoint["id"]}),),
        edges=(),
    )
    safe_graph = safe_graph_snapshot(graph)
    dependencies = graph_dependency_snapshot(graph, store)
    assert secret not in json.dumps(safe_graph)
    assert secret not in json.dumps(dependencies)
    assert "REPLACE_WITH_SECRET" in json.dumps(dependencies)

    userinfo = "username:password"
    graph_with_manifest = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(
                id="call",
                type="http",
                parameters={
                    "endpoint_id": endpoint["id"],
                    "endpoint_manifest": {
                        "endpoint_id": endpoint["id"],
                        "name": "redaction_probe",
                        "url": f"https://{userinfo}@example.com:8443/v1?token={secret}",
                        "input_schema": endpoint["input_schema"],
                        "timeout_seconds": endpoint["timeout_seconds"],
                    },
                },
            ),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="call", target_port="query"),
            Edge(source="call", source_port="data", target="answer", target_port="data"),
        ),
    )
    markdown = technical_document(
        ExportRequest(name="Redaction", graph=graph_with_manifest, locale="en"), store
    )
    assert userinfo not in markdown
    assert secret not in markdown
    assert "REPLACE_WITH_SECRET" in markdown
