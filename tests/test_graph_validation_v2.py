import threading
import time

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.models import ChunkConfig, RetrievalConfig


def _edge(source: str, source_port: str, target: str, target_port: str) -> Edge:
    return Edge(source=source, source_port=source_port, target=target, target_port=target_port)


def test_validate_endpoint_supports_draft_mode_without_index(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "empty-workspace", counter=counter))
    valid_draft = Graph(
        kind="query",
        result_node="generate",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve"),
            Node(id="context", type="context"),
            Node(id="generate", type="generate"),
        ),
        edges=(
            _edge("query", "query", "retrieve", "query"),
            _edge("index", "index", "retrieve", "index"),
            _edge("retrieve", "evidence", "context", "evidence"),
            _edge("context", "context", "generate", "context"),
            _edge("query", "query", "generate", "query"),
        ),
    )

    response = client.post(
        "/api/graphs/validate",
        json={"graph": valid_draft.model_dump(mode="json"), "generate": True},
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["valid"] is True
    assert plan["errors"] == []
    assert plan["draft"] is True
    assert plan["requires_index"] is True
    assert plan["index_id"] is None
    assert plan["can_run"] is False
    assert plan["order"] == ["context", "generate", "index", "query", "retrieve"] or set(plan["order"]) == {
        "query",
        "index",
        "retrieve",
        "context",
        "generate",
    }
    assert plan["graph_hash"]


def test_validate_endpoint_collects_multiple_errors_with_node_ids_in_draft_mode(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "empty-workspace", counter=counter))
    broken = Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref", parameters={"index_id": "a" * 64}),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 0}),
            Node(id="hyde", type="hyde"),
            Node(id="generate", type="generate"),
            Node(id="orphan", type="mmr", parameters={"top_k": 99}),
        ),
        edges=(
            _edge("query", "query", "hyde", "query"),
            _edge("hyde", "query", "retrieve", "query"),
            _edge("index", "index", "retrieve", "index"),
            # Deliberately omit context -> generate.context and query -> generate.query
            # and pass incompatible Evidence[] -> generate.context
            _edge("retrieve", "evidence", "generate", "context"),
        ),
    )

    response = client.post(
        "/api/graphs/validate",
        json={"graph": broken.model_dump(mode="json"), "generate": True},
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["valid"] is False
    assert plan["can_run"] is False
    errors = plan["errors"]
    assert len(errors) >= 4
    by_node = {err.get("node_id") for err in errors}
    assert {"retrieve", "generate", "orphan", "index"} <= by_node
    for err in errors:
        assert isinstance(err["code"], str) and err["code"]
        assert isinstance(err["message"], str) and err["message"]
        assert "node_id" in err


def test_validate_endpoint_collects_cycle_and_multiple_param_errors(lab):
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    cyclic = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="a", type="react_agent", parameters={"max_steps": 0}),
            Node(id="b", type="react_agent", parameters={"max_tool_calls": 999}),
        ),
        edges=(
            _edge("q", "query", "a", "query"),
            _edge("a", "answer", "b", "previous"),
            _edge("b", "answer", "a", "previous"),
        ),
    )

    response = client.post(
        "/api/graphs/validate",
        json={"graph": cyclic.model_dump(mode="json"), "index_id": index.id, "generate": True},
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["valid"] is False
    assert plan["can_run"] is False
    codes = {err["code"] for err in plan["errors"]}
    node_ids = {err["node_id"] for err in plan["errors"]}
    assert "cycle" in codes
    assert "invalid_parameters" in codes
    assert {"a", "b"} <= node_ids


def test_validate_endpoint_collects_composable_hyde_bm25_and_missing_document_filter(lab):
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    base_graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    graph = base_graph.model_copy(
        update={
            "result_node": "generate",
            "nodes": tuple(
                Node(
                    id="retrieve",
                    type="retrieve",
                    parameters={"mode": "bm25", "filters": {"name": "nonexistent.md"}},
                )
                if n.id == "retrieve"
                else n
                for n in base_graph.nodes
            )
            + (Node(id="hyde", type="hyde"),),
            "edges": tuple(
                e for e in base_graph.edges if not (e.target == "retrieve" and e.target_port == "query")
            )
            + (
                _edge("query", "query", "hyde", "query"),
                _edge("hyde", "query", "retrieve", "query"),
            ),
        }
    )

    response = client.post(
        "/api/graphs/validate",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "generate": False},
    )
    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["valid"] is False
    assert plan["can_run"] is False
    messages = " ".join(err["message"] for err in plan["errors"])
    assert "HyDE" in messages
    assert "nonexistent.md" in messages or "document" in messages or "documento" in messages


def test_active_execution_endpoint_exposes_running_id_and_clears_after_cancel(lab):
    index, store, counter, _ = lab
    entered, released = threading.Event(), threading.Event()

    class Blocking:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return '{"action": "final", "answer": "ok", "citations": [], "abstained": false}', {
                "requests_attempted": 1,
                "cost": 0,
            }

    client = TestClient(create_app(store.root, counter=counter, task_generator=Blocking()))
    assert client.get("/api/executions/active").json() == {"active_id": None}

    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(Node(id="q", type="query"), Node(id="a", type="agent", parameters={"max_steps": 1})),
        edges=(_edge("q", "query", "a", "query"),),
    )
    started = client.post(
        "/api/executions",
        json={"question": "Test", "index_id": index.id, "graph": graph.model_dump(mode="json")},
    )
    assert started.status_code == 200
    execution_id = started.json()["id"]
    assert entered.wait(5)
    assert client.get("/api/executions/active").json() == {"active_id": execution_id}

    client.post(f"/api/executions/{execution_id}/cancel")
    released.set()
    for _ in range(200):
        status = client.get(f"/api/executions/{execution_id}").json()["status"]
        if status != "running":
            break
        time.sleep(0.01)

    assert client.get("/api/executions/active").json() == {"active_id": None}


def test_graph_template_works_in_draft_mode_without_index(tmp_path):
    from raglab.storage import Store

    store = Store(tmp_path / "empty_ws")
    client = TestClient(create_app(store.root))
    resp = client.get("/api/graphs/template/baseline")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["kind"] == "query"
    assert len(payload["nodes"]) == 5
