import json

import httpx
import pytest
from fastapi.testclient import TestClient

from raglab.agent_tools import Connection, MCPClient, calculator, connection, save_connection
from raglab.api import create_app
from raglab.chunking_service import chunk_job
from raglab.graphs import Edge, Graph, Node
from raglab.models import ChunkConfig
from raglab.service import query


def edge(source, port, target, inlet):
    return Edge(source=source, source_port=port, target=target, target_port=inlet)


class Model:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return json.dumps(next(self.responses)), {
            "llm_requests_attempted": 1,
            "cost": 0.0,
            "usage": {"total_tokens": 10},
        }


def final(text="Risposta", citations=None):
    return {"action": "final", "answer": text, "citations": citations or [], "abstained": False}


def test_multiple_indexes_retrieve_their_own_chunks_and_keep_sources_readable(lab):
    base, store, counter, _ = lab
    other, _ = chunk_job(base, ChunkConfig(max_tokens=8, overlap=2), counter, store)
    graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="q", type="query"),
            Node(id="a", type="index_ref", parameters={"index_id": base.id}),
            Node(id="b", type="index_ref", parameters={"index_id": other.id}),
            Node(id="first", type="retrieve", parameters={"top_k": 2}),
            Node(id="second", type="retrieve", parameters={"top_k": 3}),
            Node(id="merge", type="evidence_merge"),
            Node(id="ctx", type="context"),
            Node(id="answer", type="generate"),
        ),
        edges=(
            edge("q", "query", "first", "query"),
            edge("a", "index", "first", "index"),
            edge("q", "query", "second", "query"),
            edge("b", "index", "second", "index"),
            edge("first", "evidence", "merge", "a"),
            edge("second", "evidence", "merge", "b"),
            edge("merge", "evidence", "ctx", "evidence"),
            edge("ctx", "context", "answer", "context"),
            edge("q", "query", "answer", "query"),
        ),
    )
    client = TestClient(create_app(store.root, counter=counter))
    response = client.post(
        "/api/query",
        json={
            "question": "HTTPException",
            "index_id": base.id,
            "graph": graph.model_dump(),
            "generate": False,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "retrieval_only", result.get("error")
    assert result["index_id"] not in {base.id, other.id}
    assert set(result["source_index_ids"]) == {base.id, other.id}
    for node, identifier in [("first", base.id), ("second", other.id)]:
        artifact = client.get(f"/api/runs/{result['run_id']}/nodes/{node}").json()
        assert artifact["output"]["diagnostics"]["index_id"] == identifier
    citation = result["context_citations"][0]
    source = client.get(f"/api/runs/{result['run_id']}/source/{citation['label']}")
    assert source.status_code == 200
    assert result["index_id"] not in {i["id"] for i in store.list_indexes()}


def test_react_calls_only_connected_tools_and_records_observations(lab):
    base, store, counter, config = lab
    model = Model({"action": "tool", "tool": "calculator", "arguments": {"expression": "2 + 5"}}, final("7"))
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="t", type="tools", parameters={"enabled": ["calculator"]}),
            Node(id="agent", type="react_agent"),
        ),
        edges=(edge("q", "query", "agent", "query"), edge("t", "tools", "agent", "tools")),
    )
    result = query(
        "Quanto fa 2 + 5?", base, store, counter, config, graph=graph, generate=True, task_generator=model
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "7"
    assert len(model.calls) == 2
    assert model.calls[1][1]["observations"][0]["observation"] == "7"
    assert result["agents"]["agent"]["tool_calls"][0]["tool"] == "calculator"
    assert result["pipeline"]["requests_attempted"] == 2


def test_agent_cannot_call_a_tool_not_connected_to_it(lab):
    base, store, counter, config = lab
    model = Model({"action": "tool", "tool": "calculator", "arguments": {"expression": "2 + 5"}})
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(Node(id="q", type="query"), Node(id="agent", type="react_agent")),
        edges=(edge("q", "query", "agent", "query"),),
    )
    result = query("Calcola", base, store, counter, config, graph=graph, generate=True, task_generator=model)
    assert result["status"] == "failed"
    assert "non collegato" in result["error"]


def test_router_skips_unselected_branch_without_calling_its_agent(lab):
    base, store, counter, config = lab
    model = Model(final("Ramo A"))
    graph = Graph(
        kind="query",
        result_node="merge",
        nodes=(
            Node(id="q", type="query"),
            Node(id="router", type="router", parameters={"mode": "keywords", "keywords": ["error"]}),
            Node(id="a", type="agent"),
            Node(id="b", type="agent"),
            Node(id="merge", type="answer_merge"),
        ),
        edges=(
            edge("q", "query", "router", "query"),
            edge("router", "route_a", "a", "query"),
            edge("router", "route_b", "b", "query"),
            edge("a", "answer", "merge", "a"),
            edge("b", "answer", "merge", "b"),
        ),
    )
    result = query(
        "HTTP error", base, store, counter, config, graph=graph, generate=True, task_generator=model
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "Ramo A"
    assert len(model.calls) == 1
    assert "b" not in result["agents"]


def test_self_rag_retrieves_and_critiques_grounded_answer(lab):
    base, store, counter, config = lab
    model = Model(
        final("Usa HTTPException [S1]", ["S1"]),
        {"supported": True, "retrieve": False, "feedback": "Supportato"},
    )
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(id="agent", type="self_rag"),
        ),
        edges=(edge("q", "query", "agent", "query"), edge("idx", "index", "agent", "index")),
    )
    result = query(
        "HTTPException", base, store, counter, config, graph=graph, generate=True, task_generator=model
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["citations"][0]["label"] == "S1"
    assert len(model.calls) == 2
    assert result["agents"]["agent"]["steps"][-1]["action"] == "critique"


def test_inactive_nodes_do_not_execute_or_need_connections(lab):
    base, store, counter, config = lab
    from raglab.graphs import default_graphs

    original = default_graphs(base.chunk_config, config)[1]
    graph = original.model_copy(
        update={
            "result_node": "generate",
            "nodes": (
                *original.nodes,
                Node(id="unused", type="self_rag"),
                Node(id="no_server", type="mcp_tools"),
            ),
        }
    )
    result = query("HTTPException", base, store, counter, config, graph=graph)
    assert result["status"] == "retrieval_only", result.get("error")
    assert {e["node_id"] for e in result["trace"]} == {n.id for n in original.nodes}


def test_node_chunking_prepares_version_without_switching_active_index(lab):
    base, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    response = client.post(
        "/api/chunking/apply",
        json={
            "source_index_id": base.id,
            "activate": False,
            "config": ChunkConfig(max_tokens=8, overlap=2).model_dump(),
        },
    )
    assert response.status_code == 200
    identifier = response.json()["index_id"]
    assert identifier != base.id and store.load_index().id == base.id
    assert client.get(f"/api/indexes/{identifier}").json()["chunk_config"]["max_tokens"] == 8


@pytest.mark.parametrize("version", ["2025-11-25", "2026-07-28"])
def test_mcp_negotiates_lists_and_calls_tools_without_exposing_secret(lab, version):
    _, store, _, _ = lab
    public = save_connection(
        store, Connection(name="Test", url="http://localhost:3000/mcp", token="test-secret", protocol=version)
    )
    assert "token" not in public and "secret" not in public
    methods = []

    def server(request):
        payload = json.loads(request.content)
        methods.append(payload["method"])
        assert request.headers["authorization"] == "Bearer test-secret"
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        if payload["method"] == "initialize":
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "test", "version": "1"},
            }
        elif payload["method"] == "server/discover":
            assert request.headers["mcp-method"] == "server/discover"
            result = {"capabilities": {"tools": {}}}
        elif payload["method"] == "tools/list":
            result = {
                "tools": [
                    {"name": "echo", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}
                ]
            }
        else:
            assert payload["method"] == "tools/call"
            result = {"content": [{"type": "text", "text": payload["params"]["arguments"]["value"]}]}
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": payload["id"], "result": result},
            headers={"Mcp-Session-Id": "test-session"} if payload["method"] == "initialize" else {},
        )

    client = MCPClient(connection(store, public["id"], private=True), transport=httpx.MockTransport(server))
    assert client.discover()[0]["name"] == "echo"
    assert (
        client.rpc("tools/call", {"name": "echo", "arguments": {"value": "ok"}})["content"][0]["text"] == "ok"
    )
    assert methods[-2:] == ["tools/list", "tools/call"]


def test_calculator_rejects_code_execution():
    assert calculator("(2 + 5) * 3") == 21
    with pytest.raises(ValueError):
        calculator("__import__('os').system('anything')")


def test_agent_read_document_produces_citable_evidence_only_with_connected_index(lab):
    from raglab.agent_runtime import Toolset
    from raglab.pipeline import Ledger

    base, store, counter, _ = lab
    bundle = [[{"kind": "local", "enabled": ["search", "read_document", "calculator"]}]]
    tools = Toolset(bundle, None, store, counter, Ledger(store, store.start_run()), 5)
    assert set(tools.catalog) == {"calculator"}
    tools = Toolset(bundle, base, store, counter, Ledger(store, store.start_run()), 5)
    name = base.documents[0].name
    tools.call("read_document", {"name": name})
    assert tools.hits
    assert all(h.chunk.source.document_id == base.documents[0].id for h in tools.hits)


def test_self_rag_retries_unsupported_draft_then_abstains_at_its_limit(lab):
    base, store, counter, config = lab
    from raglab.graphs import default_graphs

    graph = default_graphs(base.chunk_config, config)[1]
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(*graph.nodes[:2], Node(id="agent", type="self_rag", parameters={"max_steps": 2})),
        edges=(edge("query", "query", "agent", "query"), edge("index", "index", "agent", "index")),
    )
    model = Model(
        final("Prima bozza", ["S1"]),
        {"supported": False, "retrieve": True, "query": "HTTPException", "feedback": "Rivedi"},
        final("Seconda bozza", ["S1"]),
        {"supported": False, "retrieve": False, "feedback": "Non supportata"},
    )
    result = query(
        "HTTPException", base, store, counter, config, graph=graph, generate=True, task_generator=model
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["abstained"] is True
    assert len(model.calls) == 4
    assert model.calls[2][1]["observations"][0]["feedback"] == "Rivedi"


def test_mcp_failure_is_counted_and_parameter_headers_are_encoded(lab):
    from raglab.agent_tools import tool_headers
    from raglab.generation import GenerationError
    from raglab.pipeline import Ledger

    _, store, _, _ = lab
    schema = {
        "type": "object",
        "properties": {
            "tenant": {"type": "string", "x-mcp-header": "Tenant"},
            "preview": {"type": "boolean", "x-mcp-header": "Preview"},
        },
    }
    headers = tool_headers(schema, {"tenant": "città\r\n", "preview": False})
    assert headers["Mcp-Param-Tenant"].startswith("=?base64?")
    assert headers["Mcp-Param-Preview"] == "false"
    with pytest.raises(ValueError):
        tool_headers({"anyOf": [{"type": "string", "x-mcp-header": "Invalid"}]}, {})
    ledger = Ledger(store, store.start_run())
    client = MCPClient(
        {"protocol": "2025-11-25", "url": "http://localhost/mcp"},
        ledger=ledger,
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    )
    with pytest.raises(GenerationError):
        client.discover()
    assert ledger.summary()["requests_attempted"] == 1
    assert ledger.summary()["calls"][0]["status"] == "failed"
