"""Tests for AI Studio zero-dependency MCP server, cross-process locks, stdio, and HTTP /mcp."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raglab.agent_tools import StdioMCPClient
from raglab.api import create_app
from raglab.config import PlatformConfig
from raglab.datasets import DatasetRequest, Item
from raglab.datasets import save as save_dataset
from raglab.generation import GenerationResult
from raglab.graph_studio import template_graph
from raglab.ingestion_service import IngestionPipeline
from raglab.locks import ResourceBusyError, ResourceLockRegistry
from raglab.mcp_server import AIStudioMCPServer, resolve_allowed_paths
from raglab.models import Answer, ChunkConfig, RetrievalConfig
from raglab.providers import AIProviderProfile, save_provider
from raglab.service import ingest
from raglab.storage import Store


class FakeGenerator:
    def __init__(self, answer: str = "Risposta di test [S1]."):
        self.answer = answer
        self.calls: list[dict] = []

    def generate(self, question, context, citations):
        self.calls.append({"question": question, "context": context, "citations": list(citations)})
        cite = (citations[0],) if citations else ()
        return GenerationResult(
            answer=Answer(text=self.answer, abstained=False, citations=cite),
            diagnostics={
                "llm_requests_attempted": 1,
                "response_model": "fake/test-model",
                "upstream_provider": "fake",
                "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
                "cost": 0.0,
            },
        )


def _setup_workspace(tmp_path: Path, counter):
    workspace = tmp_path / "ws"
    corpus = tmp_path / "corpus"
    corpus.mkdir(parents=True)
    doc = corpus / "manuale.md"
    doc.write_text(
        "# Guida AI Studio\n\n"
        "AI Studio supporta esecuzione locale su FlowGraph, ricerca BM25 e citazioni esatte.\n\n"
        "# Configurazione MCP\n\n"
        "Il server MCP espone tool su stdio e Streamable HTTP per coding agent esterni.\n",
        encoding="utf-8",
    )
    store = Store(workspace)
    index = ingest(corpus, store, counter, ChunkConfig(strategy="tokens", max_tokens=64, overlap=8))
    store.activate_index(index.id)
    locks = ResourceLockRegistry(lock_dir=store.root / ".locks")
    return workspace, corpus, store, counter, index, locks


def _call_tool(
    server: AIStudioMCPServer,
    name: str,
    arguments: dict | None = None,
    *,
    protocol: str = "2025-11-25",
):
    resp, _ = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
        session_protocol=protocol,
    )
    assert resp is not None
    assert "result" in resp, resp
    result = resp["result"]
    payload = json.loads(result["content"][0]["text"])
    return result, payload


def test_cross_process_lock_contention(tmp_path: Path):
    lock_dir = tmp_path / ".locks"
    child_code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from raglab.locks import ResourceLockRegistry\n"
        "reg = ResourceLockRegistry(lock_dir=Path(sys.argv[1]))\n"
        "assert reg.try_acquire('experiment')\n"
        "assert reg.try_acquire('execution:abc123')\n"
        "print('LOCKED', flush=True)\n"
        "sys.stdin.readline()\n"
        "reg.release('execution:abc123')\n"
        "reg.release('experiment')\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", child_code, str(lock_dir)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdout.readline().strip() == "LOCKED"
        parent = ResourceLockRegistry(lock_dir=lock_dir)
        assert parent.is_locked("experiment") is True
        assert parent.has_prefix("execution:") is True
        assert parent.has_prefix("index_build") is False
        assert parent.try_acquire("experiment") is False
        with pytest.raises(ResourceBusyError):
            with parent.hold("experiment", "Busy", raise_http=False):
                pass
        assert proc.stdin is not None
        proc.stdin.write("release\n")
        proc.stdin.flush()
        proc.wait(timeout=5)
        assert parent.is_locked("experiment") is False
        assert parent.has_prefix("execution:") is False
        assert parent.try_acquire("experiment") is True
        parent.release("experiment")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_all_mcp_tools_end_to_end(tmp_path: Path, counter):
    workspace, corpus, store, counter, index, locks = _setup_workspace(tmp_path, counter)
    secret_key = "sk-super-secret-do-not-leak-12345"
    save_provider(
        store,
        AIProviderProfile(
            id="test-provider",
            name="Test Provider",
            kind="openai_compatible",
            base_url="http://127.0.0.1:11434/v1",
            api_key=secret_key,
            models_cache=[{"id": "test-model"}],
        ),
    )
    store.save_ingestion_pipeline(
        IngestionPipeline(
            id="11" * 16,
            name="Docs Tecniche",
            description="Pipeline per test",
            collection_mode="append",
            prepare_embeddings=False,
            created_at=1.0,
            updated_at=1.0,
        ).model_dump(mode="json")
    )
    doc = index.documents[0]
    quote = "Il server MCP espone tool su stdio e Streamable HTTP per coding agent esterni."
    start = doc.text.index(quote)
    dataset = save_dataset(
        store,
        DatasetRequest(
            name="Dataset MCP",
            index_id=index.id,
            questions=[
                Item(
                    id="q1",
                    question="Come espone i tool il server MCP?",
                    split="dev",
                    answerable=True,
                    evidence_sets=(
                        ({"document_id": doc.id, "start": start, "end": start + len(quote)},),
                    ),
                ),
                Item(
                    id="q2",
                    question="Cosa supporta AI Studio su FlowGraph?",
                    split="test",
                    answerable=True,
                    evidence_sets=(({"document_id": doc.id, "start": 0, "end": 40},),),
                ),
            ],
        ),
    )

    fake_gen = FakeGenerator()
    server = AIStudioMCPServer(
        store=store,
        locks=locks,
        counter=counter,
        allowed_paths=(workspace.resolve(), corpus.resolve()),
        generator=fake_gen,
    )

    # 1. list_workspace_resources — no secret leaks
    res, data = _call_tool(server, "list_workspace_resources", {"include_documents": True})
    assert res["isError"] is False
    assert secret_key not in json.dumps(data)
    assert data["active_index_id"] == index.id
    assert data["indexes"][0]["documents"] == ["manuale.md"]
    assert len(data["ingestion_pipelines"]) == 1
    assert len(data["datasets"]) == 1
    tp = next(p for p in data["providers"] if p["id"] == "test-provider")
    assert "models_cache" not in tp
    assert tp["models_count"] == 1

    # 2. get_flowgraph_catalog (with template)
    res, catalog = _call_tool(
        server,
        "get_flowgraph_catalog",
        {"locale": "it", "scope": "query", "template_name": "baseline"},
    )
    assert res["isError"] is False
    assert catalog["nodes"]
    assert catalog["templates"]
    baseline = catalog["template_graph"]
    baseline["layout"] = {"query": {"x": 100, "y": 200}}

    # 3. validate_flowgraph (valid & invalid)
    res, val = _call_tool(server, "validate_flowgraph", {"graph": baseline})
    assert res["isError"] is False
    assert val["can_run"] is True
    assert val["semantic_hash"]

    broken = {
        "schema_version": 1,
        "kind": "query",
        "nodes": [{"id": "n1", "type": "nonexistent"}],
        "edges": [],
    }
    res, val_bad = _call_tool(server, "validate_flowgraph", {"graph": broken})
    assert res["isError"] is True
    assert "error" in val_bad

    # 4. save_flowgraph + get_flowgraph (clears layout for auto-layout in frontend)
    res, saved = _call_tool(server, "save_flowgraph", {"name": "MCP Demo", "graph": baseline})
    assert res["isError"] is False
    assert saved["name"] == "MCP Demo"
    assert saved["can_run"] is True

    res, loaded_by_name = _call_tool(server, "get_flowgraph", {"name": "mcp demo"})
    assert res["isError"] is False
    assert loaded_by_name["id"] == saved["id"]
    assert loaded_by_name["graph"]["layout"] == {}

    res, loaded_by_id = _call_tool(server, "get_flowgraph", {"graph_id": saved["id"]})
    assert res["isError"] is False
    assert loaded_by_id["name"] == "MCP Demo"

    # Structurally invalid graph cannot be saved
    res, save_bad = _call_tool(server, "save_flowgraph", {"name": "Bad", "graph": broken})
    assert res["isError"] is True
    assert "error" in save_bad

    # 5. rag_search (BM25 + exact citations + filter)
    res, search_out = _call_tool(
        server,
        "rag_search",
        {"query": "server MCP stdio", "mode": "bm25", "top_k": 3, "document_name": "manuale.md"},
    )
    assert res["isError"] is False
    assert len(search_out["hits"]) >= 1
    first_hit = search_out["hits"][0]
    assert first_hit["name"] == "manuale.md"
    assert first_hit["start"] is not None and first_hit["end"] > first_hit["start"]
    assert "MCP" in first_hit["text"]

    # 6. run_flowgraph (persists run + web_run_metadata)
    res, run_out = _call_tool(
        server,
        "run_flowgraph",
        {"name": "MCP Demo", "question": "Come funziona il server MCP?", "generate": True},
    )
    assert res["isError"] is False
    assert run_out["status"] == "completed", run_out
    assert run_out["answer"]["text"] == "Risposta di test [S1]."
    assert store.load_web_metadata(run_out["run_id"])["metrics"] is not None

    # 7. evaluate_flowgraph (dev/test metrics on Golden Dataset)
    res, eval_out = _call_tool(
        server,
        "evaluate_flowgraph",
        {
            "name": "MCP Demo",
            "dataset_id": dataset["id"],
            "objective": "evidence_recall_at_5",
            "validate_test": True,
        },
    )
    assert res["isError"] is False, eval_out
    assert eval_out["status"] == "completed", eval_out
    assert eval_out["best"] is not None
    assert (store.root / "experiments" / f"{eval_out['experiment_id']}.json").is_file()

    # 8. ingest_sources (allowed local path + saved pipeline, and traversal rejection)
    extra_doc = corpus / "aggiunto.md"
    extra_doc.write_text("# Documento Aggiunto\n\nContenuto extra indicizzato via MCP.\n", encoding="utf-8")
    res, ing_out = _call_tool(
        server,
        "ingest_sources",
        {"paths": [str(extra_doc)], "pipeline": "docs tecniche", "index_name": "Indice MCP"},
    )
    assert res["isError"] is False
    assert ing_out["pipeline_used"] == "Docs Tecniche"
    assert ing_out["documents"] == 2  # append mode kept manuale.md + added aggiunto.md
    assert ing_out["name"] == "Indice MCP"

    outside = tmp_path / "outside.md"
    outside.write_text("# Fuori allowlist\n", encoding="utf-8")
    res, ing_bad = _call_tool(server, "ingest_sources", {"paths": [str(outside)]})
    assert res["isError"] is True
    assert "outside allowed" in ing_bad["error"].lower()

    # 9. --read-only disables mutating tools
    ro_server = AIStudioMCPServer(
        store=store,
        locks=locks,
        counter=counter,
        allowed_paths=(corpus.resolve(),),
        read_only=True,
    )
    list_resp, _ = ro_server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "ingest_sources" not in tool_names
    assert "save_flowgraph" not in tool_names
    assert "rag_search" in tool_names
    res, ro_err = _call_tool(ro_server, "save_flowgraph", {"name": "Blocked", "graph": baseline})
    assert res["isError"] is True
    assert "read-only" in ro_err["error"].lower()


def test_stdio_transport_e2e(tmp_path: Path, counter):
    workspace, _corpus, _store, _counter, _index, _locks = _setup_workspace(tmp_path, counter)
    config = {
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "raglab", "--workspace", str(workspace), "mcp"],
        "protocol": "2025-11-25",
    }
    with StdioMCPClient(config, allow_local_execution=True, timeout=15.0) as client:
        tools = client.discover()
        names = {t["name"] for t in tools}
        assert len(names) == 9
        assert {
            "list_workspace_resources",
            "rag_search",
            "ingest_sources",
            "get_flowgraph_catalog",
            "get_flowgraph",
            "validate_flowgraph",
            "save_flowgraph",
            "run_flowgraph",
            "evaluate_flowgraph",
        } == names

        cat_res = client.rpc(
            "tools/call",
            {"name": "get_flowgraph_catalog", "arguments": {"template_name": "baseline"}},
        )
        assert cat_res["isError"] is False
        cat_data = json.loads(cat_res["content"][0]["text"])

        save_res = client.rpc(
            "tools/call",
            {
                "name": "save_flowgraph",
                "arguments": {"name": "Stdio Flow", "graph": cat_data["template_graph"]},
            },
        )
        assert save_res["isError"] is False
        saved = json.loads(save_res["content"][0]["text"])

        get_res = client.rpc("tools/call", {"name": "get_flowgraph", "arguments": {"graph_id": saved["id"]}})
        assert get_res["isError"] is False
        loaded = json.loads(get_res["content"][0]["text"])
        assert loaded["name"] == "Stdio Flow"


def test_http_mcp_transport_security_and_sessions(tmp_path: Path, counter, monkeypatch):
    workspace, corpus, store, counter, index, _locks = _setup_workspace(tmp_path, counter)
    monkeypatch.delenv("RAGLAB_MCP_TOKEN", raising=False)
    monkeypatch.delenv("RAGLAB_MCP_ALLOWED_PATHS", raising=False)

    app = create_app(
        workspace=workspace,
        counter=counter,
        generator=FakeGenerator(),
        config=PlatformConfig(allowed_hosts=("localhost", "127.0.0.1", "testserver")),
    )
    client = TestClient(app)

    # GET /mcp -> 405
    get_resp = client.get("/mcp")
    assert get_resp.status_code == 405
    assert "POST" in get_resp.headers["allow"]

    # Untrusted Origin -> 403
    bad_origin = client.post(
        "/mcp",
        headers={"Origin": "https://evil.example.com"},
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
    )
    assert bad_origin.status_code == 403

    # Initialize + session header
    init_resp = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
    )
    assert init_resp.status_code == 200
    session_id = init_resp.headers["mcp-session-id"]
    assert init_resp.headers["mcp-protocol-version"] == "2025-11-25"
    assert init_resp.json()["result"]["protocolVersion"] == "2025-11-25"

    # Notification -> 202
    notif = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id},
        json={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    )
    assert notif.status_code == 202

    # tools/list -> 9 tools
    list_resp = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id},
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert list_resp.status_code == 200
    assert len(list_resp.json()["result"]["tools"]) == 9

    # HTTP ingest_sources rejects local paths by default
    ing_resp = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id},
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "ingest_sources", "arguments": {"paths": [str(corpus / "manuale.md")]}},
        },
    )
    assert ing_resp.status_code == 200
    assert ing_resp.json()["result"]["isError"] is True
    assert "is not enabled" in ing_resp.json()["result"]["content"][0]["text"]

    # RAG search works over HTTP
    search_resp = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id},
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "rag_search", "arguments": {"query": "citazioni esatte", "mode": "bm25"}},
        },
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["result"]["isError"] is False
    assert search_resp.json()["result"]["structuredContent"]["hits"]

    # Bearer token enforcement when RAGLAB_MCP_TOKEN is set
    monkeypatch.setenv("RAGLAB_MCP_TOKEN", "top-secret-token")
    unauth = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id},
        json={"jsonrpc": "2.0", "id": 5, "method": "ping", "params": {}},
    )
    assert unauth.status_code == 401
    authed = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id, "Authorization": "Bearer top-secret-token"},
        json={"jsonrpc": "2.0", "id": 6, "method": "ping", "params": {}},
    )
    assert authed.status_code == 200

    # DELETE /mcp closes session
    del_resp = client.delete(
        "/mcp",
        headers={"Mcp-Session-Id": session_id, "Authorization": "Bearer top-secret-token"},
    )
    assert del_resp.status_code == 204
    after_del = client.post(
        "/mcp",
        headers={"Mcp-Session-Id": session_id, "Authorization": "Bearer top-secret-token"},
        json={"jsonrpc": "2.0", "id": 7, "method": "ping", "params": {}},
    )
    assert after_del.status_code == 404


def test_resolve_allowed_paths(tmp_path: Path, monkeypatch):
    ws = tmp_path / "ws"
    extra = tmp_path / "extra"
    env_dir = tmp_path / "env_dir"
    for p in (ws, extra, env_dir):
        p.mkdir()
    monkeypatch.setenv("RAGLAB_MCP_ALLOWED_PATHS", str(env_dir))

    http_paths = resolve_allowed_paths(ws, include_defaults=False)
    assert env_dir.resolve() in http_paths
    assert ws.resolve() not in http_paths

    stdio_paths = resolve_allowed_paths(ws, cli_paths=[extra], include_defaults=True)
    assert ws.resolve() in stdio_paths
    assert extra.resolve() in stdio_paths
    assert env_dir.resolve() in stdio_paths


# Keep imported helpers referenced cleanly if extended later
_ = (RetrievalConfig, template_graph)
