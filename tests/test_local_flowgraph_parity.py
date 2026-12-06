import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from raglab.api import create_app


@contextmanager
def local_openai_server():
    """Spin up a real loopback HTTP server implementing /v1/embeddings and /v1/chat/completions."""
    requests_seen: list[tuple[str, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b"{}"
            body = json.loads(raw.decode("utf-8"))
            requests_seen.append((self.path, body))

            if self.path.endswith("/embeddings"):
                inputs = body.get("input", [])
                if isinstance(inputs, str):
                    inputs = [inputs]
                data = []
                for idx, item in enumerate(inputs):
                    text = item if isinstance(item, str) else json.dumps(item)
                    if "HTTPException" in text or "status_code" in text:
                        vec = [1.0, 0.2, 0.1]
                    elif "BackgroundTasks" in text or "add_task" in text:
                        vec = [0.1, 1.0, 0.2]
                    else:
                        vec = [0.2, 0.3, 1.0]
                    data.append({"index": idx, "embedding": vec})
                payload = {
                    "model": body.get("model", "nomic-embed-text"),
                    "data": data,
                    "usage": {"prompt_tokens": 12, "total_tokens": 12},
                }
            elif self.path.endswith("/chat/completions"):
                # Local Ollama/OpenAI-compatible server rejects OpenRouter-only dialect fields
                for forbidden in (
                    "provider",
                    "reasoning",
                    "plugins",
                    "allow_fallbacks",
                    "require_parameters",
                ):
                    assert forbidden not in body, f"Unexpected OpenRouter field in local payload: {forbidden}"
                serialized = json.dumps(body)
                if "search_modes" in serialized and "seed_modes" in serialized:
                    content = json.dumps(
                        {
                            "reason": "Ricerca locale sul grafo con seed densi.",
                            "parameters": {
                                "search_mode": "local",
                                "seed_mode": "dense",
                                "traversal": "bfs",
                                "chunk_mode": "bm25",
                            },
                        }
                    )
                else:
                    content = json.dumps(
                        {
                            "answer": "Usa HTTPException con status_code per restituire errori HTTP [S1].",
                            "abstained": False,
                            "citations": ["S1"],
                        }
                    )
                payload = {
                    "id": "local-chat-1",
                    "model": body.get("model", "llama3.2"),
                    "usage": {"prompt_tokens": 20, "completion_tokens": 12, "total_tokens": 32},
                    "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                }
            else:
                self.send_response(404)
                self.end_headers()
                return

            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield f"http://127.0.0.1:{port}/v1", requests_seen
    finally:
        server.shutdown()
        server.server_close()


def _create_ollama_profile(
    client: TestClient, base_url: str, *, set_generation: bool, set_embedding: bool
) -> str:
    created = client.post(
        "/api/providers",
        json={
            "name": "Ollama Locale",
            "kind": "ollama",
            "base_url": base_url,
            "capabilities": {"chat": True, "embeddings": True, "vision": False, "rerank": False},
        },
    )
    assert created.status_code == 200, created.text
    pid = created.json()["id"]
    roles_payload = {}
    if set_generation:
        roles_payload["generation_provider_id"] = pid
        roles_payload["generation_model"] = "llama3.2"
    if set_embedding:
        roles_payload["embedding_provider_id"] = pid
        roles_payload["embedding_model"] = "nomic-embed-text"
    if roles_payload:
        roles = client.put("/api/providers/roles", json=roles_payload)
        assert roles.status_code == 200, roles.text
    return pid


def _ingest_docs_via_http(client: TestClient) -> dict:
    upload = client.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "errors.md",
                    (
                        b"# Errors\nRaise HTTPException to return an HTTP error.\n"
                        b"The status_code parameter sets the HTTP status code.\n"
                    ),
                ),
            ),
            (
                "files",
                (
                    "background.md",
                    (
                        b"# Background tasks\nUse BackgroundTasks to schedule background work.\n"
                        b"Call add_task after sending the response.\n"
                    ),
                ),
            ),
        ],
    )
    assert upload.status_code == 200, upload.text
    import_id = upload.json()["id"]

    parsed = client.post(f"/api/imports/{import_id}/parse", json={})
    assert parsed.status_code == 200, parsed.text

    indexed = client.post(
        f"/api/imports/{import_id}/index",
        json={"chunking": {"strategy": "tokens", "max_tokens": 24, "overlap": 4}},
    )
    assert indexed.status_code == 200, indexed.text
    return indexed.json()


def test_local_ollama_embedding_and_generation_flowgraph_e2e_without_openrouter_key(
    tmp_path, counter, monkeypatch
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_API_KEY", raising=False)

    with local_openai_server() as (base_url, requests_seen):
        client = TestClient(create_app(tmp_path / "ws", counter=counter))
        _create_ollama_profile(client, base_url, set_generation=True, set_embedding=True)
        _ingest_docs_via_http(client)

        sem = client.post("/api/semantic-index")
        assert sem.status_code == 200, sem.text
        assert sem.json()["ready"] is True

        graph = client.get("/api/graphs/template/diverse").json()
        for node in graph["nodes"]:
            if node["type"] == "retrieve":
                node["parameters"]["mode"] = "hybrid"

        validated = client.post(
            "/api/graphs/validate",
            json={"graph": graph, "generate": True},
        )
        assert validated.status_code == 200, validated.text
        plan = validated.json()
        assert plan["dense_ready"] is True, plan
        assert plan["can_run"] is True, plan
        assert plan["requires_llm"] is True, plan

        result = client.post(
            "/api/query",
            json={"question": "How do I raise HTTPException?", "graph": graph, "generate": True},
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["status"] == "completed", body
        assert body["answer"]["text"]
        assert body["pipeline"]["cost_source"] == "local"
        assert body["metrics"]["cost_source"] == "local"
        assert any(path.endswith("/embeddings") for path, _ in requests_seen)
        assert any(path.endswith("/chat/completions") for path, _ in requests_seen)


def test_semantic_chunking_preview_uses_workspace_local_embedding_profile_without_openrouter_key(
    tmp_path, counter, monkeypatch
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_API_KEY", raising=False)

    with local_openai_server() as (base_url, requests_seen):
        client = TestClient(create_app(tmp_path / "ws", counter=counter))
        _create_ollama_profile(client, base_url, set_generation=False, set_embedding=True)
        indexed = _ingest_docs_via_http(client)

        req_body = {
            "source_index_id": indexed["index_id"],
            "document_name": "errors.md",
            "config": {
                "strategy": "semantic",
                "max_tokens": 32,
                "overlap": 4,
                "semantic_min_tokens": 8,
            },
        }
        plan_resp = client.post("/api/chunking/plan", json=req_body)
        assert plan_resp.status_code == 200, plan_resp.text

        preview_resp = client.post("/api/chunking/preview", json=req_body)
        assert preview_resp.status_code == 200, preview_resp.text
        assert preview_resp.json()["chunks"]
        assert any(path.endswith("/embeddings") for path, _ in requests_seen)


def test_node_level_local_provider_override_and_missing_openrouter_key_validation(
    tmp_path, counter, monkeypatch
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_API_KEY", raising=False)

    with local_openai_server() as (base_url, _requests_seen):
        client = TestClient(create_app(tmp_path / "ws", counter=counter))
        # Keep workspace default generation as OpenRouter (no API key)
        ollama_id = _create_ollama_profile(client, base_url, set_generation=False, set_embedding=False)
        _ingest_docs_via_http(client)

        # 1) generate node overrides provider_id to local Ollama -> can_run is True
        base_graph = client.get("/api/graphs/template/baseline").json()
        for node in base_graph["nodes"]:
            if node["type"] == "retrieve":
                node["parameters"]["mode"] = "bm25"
            if node["type"] == "generate":
                node["parameters"] = {"provider_id": ollama_id, "model": "llama3.2"}

        ok_resp = client.post("/api/graphs/validate", json={"graph": base_graph, "generate": True})
        assert ok_resp.status_code == 200, ok_resp.text
        ok_plan = ok_resp.json()
        assert ok_plan["can_run"] is True, ok_plan
        assert ok_plan["requires_llm"] is True, ok_plan

        # 2) generate node uses OpenRouter default with no API key -> can_run is False with clear warning
        no_key_graph = client.get("/api/graphs/template/baseline").json()
        for node in no_key_graph["nodes"]:
            if node["type"] == "retrieve":
                node["parameters"]["mode"] = "bm25"

        blocked_resp = client.post("/api/graphs/validate", json={"graph": no_key_graph, "generate": True})
        assert blocked_resp.status_code == 200, blocked_resp.text
        blocked_plan = blocked_resp.json()
        assert blocked_plan["can_run"] is False, blocked_plan
        assert blocked_plan["requires_llm"] is True, blocked_plan
        assert blocked_plan["warnings"], "Expected credential warning when OpenRouter key is missing"
        assert any("OPENROUTER_API_KEY" in w or "OpenRouter" in w for w in blocked_plan["warnings"])

        # 3) composable agent node with OpenRouter default and no API key -> can_run is False
        agent_graph = {
            "schema_version": 1,
            "kind": "query",
            "result_node": "agent",
            "nodes": [
                {"id": "query", "type": "query", "parameters": {}},
                {"id": "agent", "type": "agent", "parameters": {"max_steps": 1}},
            ],
            "edges": [
                {"source": "query", "source_port": "query", "target": "agent", "target_port": "query"}
            ],
        }
        agent_blocked = client.post("/api/graphs/validate", json={"graph": agent_graph, "generate": True})
        assert agent_blocked.status_code == 200, agent_blocked.text
        assert agent_blocked.json()["can_run"] is False
        assert agent_blocked.json()["warnings"]

        # 4) same composable agent node with local provider override -> can_run is True
        agent_graph["nodes"][1]["parameters"]["provider_id"] = ollama_id
        agent_graph["nodes"][1]["parameters"]["model"] = "llama3.2"
        agent_ok = client.post("/api/graphs/validate", json={"graph": agent_graph, "generate": True})
        assert agent_ok.status_code == 200, agent_ok.text
        assert agent_ok.json()["can_run"] is True, agent_ok.json()


def test_graph_agent_validation_warning_does_not_hardcode_openrouter(
    tmp_path, counter, monkeypatch
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_API_KEY", raising=False)

    with local_openai_server() as (base_url, _requests_seen):
        client = TestClient(create_app(tmp_path / "ws", counter=counter))
        _create_ollama_profile(client, base_url, set_generation=True, set_embedding=True)
        indexed = _ingest_docs_via_http(client)

        job_resp = client.post(
            "/api/knowledge/jobs",
            json={"index_id": indexed["index_id"], "config": {"method": "cooccurrence"}},
        )
        assert job_resp.status_code == 200, job_resp.text
        job_id = job_resp.json()["job_id"]
        run_resp = client.post(f"/api/knowledge/jobs/{job_id}/run")
        assert run_resp.status_code == 200, run_resp.text
        kg_id = run_resp.json()["graph"]["id"]
        act_resp = client.post(f"/api/knowledge/{kg_id}/activate")
        assert act_resp.status_code == 200, act_resp.text

        vec_resp = client.post(f"/api/knowledge/{kg_id}/vectors", json={})
        assert vec_resp.status_code == 200, vec_resp.text

        graph = client.get("/api/graphs/template/agent_graphrag").json()
        for node in graph["nodes"]:
            if node["type"] == "graph_retrieve":
                node["parameters"]["knowledge_graph_id"] = kg_id

        validated = client.post("/api/graphs/validate", json={"graph": graph, "generate": True})
        assert validated.status_code == 200, validated.text
        plan = validated.json()
        assert plan["can_run"] is True, plan
        assert plan["requires_llm"] is True, plan
        joined_warnings = " ".join(plan["warnings"])
        assert "OpenRouter" not in joined_warnings

        # Also exercise composable graph_agent end-to-end via result_node="generate"
        composable_graph = {**graph, "result_node": "generate"}
        comp_val = client.post("/api/graphs/validate", json={"graph": composable_graph, "generate": True})
        assert comp_val.status_code == 200, comp_val.text
        assert comp_val.json()["can_run"] is True, comp_val.json()

        comp_query = client.post(
            "/api/query",
            json={"question": "How do I raise HTTPException?", "graph": composable_graph, "generate": True},
        )
        assert comp_query.status_code == 200, comp_query.text
        assert comp_query.json()["status"] == "completed", comp_query.json()
