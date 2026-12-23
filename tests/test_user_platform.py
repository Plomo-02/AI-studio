import httpx
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import resolve_embedding_config
from raglab.models import digest
from raglab.pdf_models import Element, ParseConfig
from raglab.providers import builtin_openrouter_profile, resolve_client_config


def test_single_workspace_exposes_no_auth_routes_and_enforces_security_headers(lab):
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))

    assert client.get("/api/auth/status").status_code == 404
    assert client.post("/api/auth/login", json={}).status_code == 404
    assert client.get("/api/account").status_code == 404
    assert client.post("/api/account/settings", json={}).status_code == 404

    status_res = client.get("/api/status")
    assert status_res.status_code == 200
    assert status_res.json()["index"]["id"] == index.id
    assert status_res.headers["cache-control"] == "no-store"
    assert status_res.headers["x-content-type-options"] == "nosniff"
    assert status_res.headers["referrer-policy"] == "same-origin"

    forbidden = client.post(
        "/api/providers/settings",
        headers={"Origin": "https://attacker.example"},
        json={"reasoning": "true"},
    )
    assert forbidden.status_code == 403


def test_validation_422_strips_input_and_never_reflects_secrets(lab):
    _, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    secret = "sk-secret-do-not-reflect-1234567890"

    cases = [
        (
            "patch",
            "/api/providers/openrouter",
            {"api_key": secret, "timeout_seconds": -5},
        ),
        (
            "post",
            "/api/providers",
            {"name": "Local", "kind": "ollama", "base_url": "not-a-url", "api_key": secret},
        ),
        (
            "post",
            "/api/mcp/connections",
            {"name": "", "url": "not-a-url", "token": secret},
        ),
        (
            "put",
            "/api/providers/settings",
            {"reasoning": "invalid-mode", "openrouter_providers": secret},
        ),
    ]
    for method, url, payload in cases:
        res = getattr(client, method)(url, json=payload)
        assert res.status_code == 422, res.text
        assert secret not in res.text
        body = res.json()
        assert isinstance(body.get("detail"), list)
        assert all("input" not in item for item in body["detail"])


def test_openrouter_discovery_discovers_and_preserves_rerank_capability(tmp_path, lab, monkeypatch):
    _, store, counter, _ = lab
    app = create_app(store.root, counter=counter)

    def handler_with_rerank(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/rerank/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "qwen/qwen3-reranker-8b",
                            "name": "Qwen3 Reranker 8B",
                            "context_length": 32768,
                            "architecture": {"output_modalities": ["rerank"]},
                        },
                        {
                            "id": "baai/bge-reranker-v2-m3",
                            "name": "BGE Reranker v2 m3",
                            "context_length": 8192,
                        },
                    ]
                },
            )
        if request.url.path.endswith("/embeddings/models"):
            return httpx.Response(200, json={"data": []})
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "openai/gpt-4o-mini", "name": "GPT-4o Mini"}]},
            )
        return httpx.Response(404)

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(handler_with_rerank))
    client = TestClient(app)

    discovered = client.post("/api/providers/openrouter/test", json={})
    assert discovered.status_code == 200, discovered.text
    body = discovered.json()
    assert body["ok"] is True
    assert body["capabilities"]["rerank"] is True

    by_id = {m["id"]: m for m in body["models"]}
    for rerank_id in ("qwen/qwen3-reranker-8b", "baai/bge-reranker-v2-m3"):
        assert rerank_id in by_id
        assert by_id[rerank_id]["capabilities"]["rerank"] is True
        assert by_id[rerank_id]["capabilities"]["embeddings"] is False
        assert by_id[rerank_id]["capabilities"]["chat"] is False

    graph = {
        "schema_version": 1,
        "kind": "query",
        "nodes": [
            {"id": "query", "type": "query", "parameters": {}},
            {"id": "index", "type": "index_ref", "parameters": {}},
            {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25"}},
            {
                "id": "rerank",
                "type": "rerank",
                "parameters": {"mode": "api_rerank", "provider_id": None},
            },
            {"id": "context", "type": "context", "parameters": {}},
            {"id": "generate", "type": "generate", "parameters": {}},
        ],
        "edges": [
            {"source": "query", "source_port": "query", "target": "retrieve", "target_port": "query"},
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "retrieve", "source_port": "evidence", "target": "rerank", "target_port": "evidence"},
            {"source": "query", "source_port": "query", "target": "rerank", "target_port": "query"},
            {"source": "rerank", "source_port": "evidence", "target": "context", "target_port": "evidence"},
            {"source": "context", "source_port": "context", "target": "generate", "target_port": "context"},
            {"source": "query", "source_port": "query", "target": "generate", "target_port": "query"},
        ],
    }
    validated = client.post(
        "/api/graphs/validate",
        json={"graph": graph, "generate": False, "locale": "en"},
    )
    assert validated.status_code == 200, validated.text
    assert validated.json()["can_run"] is True
    assert "does not support /rerank" not in "\n".join(validated.json()["warnings"])

    def handler_without_rerank_endpoint(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "openai/gpt-4o-mini", "name": "GPT-4o Mini"}]},
            )
        return httpx.Response(404)

    monkeypatch.setattr(
        "raglab.providers._DEFAULT_TRANSPORT",
        httpx.MockTransport(handler_without_rerank_endpoint),
    )
    fallback = client.post("/api/providers/openrouter/test", json={})
    assert fallback.status_code == 200, fallback.text
    assert fallback.json()["capabilities"]["rerank"] is True
    assert builtin_openrouter_profile(store).capabilities.rerank is True


def test_workspace_ai_settings_openrouter_embedding_discovery_and_vision_role(tmp_path, lab, monkeypatch):
    _, store, counter, _ = lab
    app = create_app(store.root, counter=counter)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "google/gemini-embedding-2",
                            "name": "Gemini Embedding 2",
                            "context_length": 8192,
                            "architecture": {"input_modalities": ["text", "image"]},
                        }
                    ]
                },
            )
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "openai/gpt-4o-mini",
                            "name": "GPT-4o Mini",
                            "context_length": 128000,
                            "architecture": {"input_modalities": ["text", "image"]},
                        }
                    ]
                },
            )
        return httpx.Response(404)

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(handler))
    client = TestClient(app)

    # 1. Discover both /models and /embeddings/models for OpenRouter
    discovered = client.post("/api/providers/openrouter/test", json={}).json()
    assert discovered["ok"] is True
    by_id = {m["id"]: m for m in discovered["models"]}
    assert "google/gemini-embedding-2" in by_id
    assert by_id["google/gemini-embedding-2"]["capabilities"]["embeddings"] is True
    assert by_id["google/gemini-embedding-2"]["dimensions"] == 3072
    assert by_id["openai/gpt-4o-mini"]["capabilities"]["vision"] is True

    # 2. Invalid embedding query_template rejected with 422
    assert (
        client.put("/api/providers/settings", json={"embedding_query_template": "{wrong}"}).status_code
        == 422
    )

    # 3. Valid WorkspaceAISettings persist and drive resolve_client_config + resolve_embedding_config
    saved_settings = client.put(
        "/api/providers/settings",
        json={
            "reasoning": "true",
            "max_output_tokens": 2048,
            "max_total_tokens": 60000,
            "openrouter_providers": "deepinfra,together",
            "embedding_dimensions": 1536,
            "embedding_multimodal_mode": "joint",
            "embedding_query_template": "Search: {}",
            "embedding_send_dimensions": True,
        },
    )
    assert saved_settings.status_code == 200, saved_settings.text
    assert (
        client.patch(
            "/api/providers/openrouter",
            json={"api_key": "sk-openrouter-test-key"},
        ).status_code
        == 200
    )

    gen_cfg = resolve_client_config(store, role="generation")
    assert gen_cfg.reasoning_enabled is True
    assert gen_cfg.max_output_tokens == 2048
    assert gen_cfg.max_total_tokens == 60000
    assert gen_cfg.providers == ("deepinfra", "together")

    emb_cfg = resolve_embedding_config(store)
    assert emb_cfg.dimensions == 1536
    assert emb_cfg.multimodal_mode == "joint"
    assert emb_cfg.query_template == "Search: {}"
    assert emb_cfg.send_dimensions is True

    # 4. Vision-only local Ollama profile marks /api/status vision_configured without OpenRouter key
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    vision_ws = create_app(tmp_path / "vision_only", counter=counter)
    vision_client = TestClient(vision_ws)
    ollama = vision_client.post(
        "/api/providers",
        json={
            "name": "Local Vision",
            "kind": "ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "capabilities": {"chat": False, "embeddings": False, "vision": True, "rerank": False},
        },
    ).json()
    assert (
        vision_client.put(
            "/api/providers/roles",
            json={"vision_provider_id": ollama["id"], "vision_model": "llava:13b"},
        ).status_code
        == 200
    )
    st = vision_client.get("/api/status").json()
    assert st["llm_configured"] is False
    assert st["vision_configured"] is True
    assert st["vision_model"] == "llava:13b"


def test_parsing_cache_invalidates_when_vision_role_changes(tmp_path, lab):
    from test_pdf_pipeline import example_pdf

    from raglab.document_parsing import parse_document
    from raglab.pipeline import Ledger

    _, _, counter, _ = lab
    app = create_app(tmp_path / "ws_vision_cache", counter=counter)
    client = TestClient(app)
    store = app.state.store
    pdf_bytes = example_pdf()

    calls: list[str] = []

    class FakeParser:
        def parse(self, raw, mime, task, context, ledger):
            calls.append(client.put.__name__)
            return [Element(kind="text", text=f"Parsed call {len(calls)}")], None

    ledger = Ledger(store, digest(b"run"))
    client.put("/api/providers/roles", json={"vision_model": "vendor/vision-v1"})
    first = parse_document(
        "sample.pdf", pdf_bytes, ParseConfig(mode="vision", max_pages=5), store, ledger, FakeParser()
    )
    # Same vision model hits cache
    second = parse_document(
        "sample.pdf", pdf_bytes, ParseConfig(mode="vision", max_pages=5), store, ledger, FakeParser()
    )
    assert first.id == second.id
    calls_after_first = len(calls)

    # Changing workspace vision role model invalidates parsing cache cleanly
    client.put("/api/providers/roles", json={"vision_model": "vendor/vision-v2"})
    third = parse_document(
        "sample.pdf", pdf_bytes, ParseConfig(mode="vision", max_pages=5), store, ledger, FakeParser()
    )
    assert third.id != first.id
    assert len(calls) > calls_after_first


def test_single_workspace_upload_plan_parse_index_and_query(tmp_path, lab):
    _, _, counter, _ = lab
    client = TestClient(create_app(tmp_path / "isolated_ws", counter=counter))

    upload = client.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "personale.md",
                    b"# Riservato\nIl codice del progetto personale e' ALFA2048.",
                    "text/markdown",
                ),
            )
        ],
    )
    assert upload.status_code == 200, upload.text
    identifier = upload.json()["id"]
    config = {"max_calls": 0}
    plan = client.post(f"/api/imports/{identifier}/plan", json=config)
    assert plan.status_code == 200 and plan.json()["max_api_calls"] == 0
    parsed = client.post(f"/api/imports/{identifier}/parse", json=config)
    assert parsed.status_code == 200, parsed.text
    assert parsed.json()["documents"][0]["name"] == "personale.md"
    assert client.post(f"/api/imports/{identifier}/parse", json=config).status_code == 200
    history = client.get(f"/api/imports/{identifier}").json()["parsing_runs"]
    assert len(history) == 2 and history[0]["operation_id"] != history[1]["operation_id"]
    index = client.post(f"/api/imports/{identifier}/index", json={})
    assert index.status_code == 200, index.text
    result = client.post("/api/query", json={"question": "ALFA2048", "generate": False})
    assert result.status_code == 200 and result.json()["retrieved"]
    assert "ALFA2048" in result.json()["retrieved"][0]["chunk"]["text"]
    unknown = "0" * 32
    assert client.post(f"/api/imports/{unknown}/parse", json={}).status_code == 404
    assert client.post("/api/documents/upload", files={"files": ("evil.exe", b"bad")}).status_code == 422


def test_all_settings_and_flowgraph_persist_across_full_app_restart(tmp_path, lab):
    ws = tmp_path / "persistent_ws"
    _, _, counter, _ = lab
    app1 = create_app(ws, counter=counter)
    client1 = TestClient(app1)

    ollama = client1.post(
        "/api/providers",
        json={
            "name": "Ollama Restart Test",
            "kind": "ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "capabilities": {"chat": True, "embeddings": True, "vision": True, "rerank": False},
        },
    )
    assert ollama.status_code == 200, ollama.text
    ollama_id = ollama.json()["id"]
    assert (
        client1.patch("/api/providers/openrouter", json={"api_key": "sk-restart-secret"}).status_code == 200
    )
    assert (
        client1.put(
            "/api/providers/roles",
            json={
                "generation_provider_id": ollama_id,
                "generation_model": "custom-chat:7b",
                "vision_provider_id": ollama_id,
                "vision_model": "custom-vision:7b",
            },
        ).status_code
        == 200
    )
    assert (
        client1.put(
            "/api/providers/settings",
            json={
                "reasoning": "true",
                "max_output_tokens": 2048,
                "max_total_tokens": 55000,
                "openrouter_providers": "deepinfra",
                "embedding_dimensions": 1536,
                "embedding_multimodal_mode": "joint",
                "embedding_query_template": "Q: {}",
                "embedding_send_dimensions": True,
            },
        ).status_code
        == 200
    )
    parsing_defaults = client1.get("/api/parsing-defaults").json()
    parsing_defaults["config"]["table_strategy"] = "json"
    assert client1.post("/api/parsing-defaults", json=parsing_defaults).status_code == 200
    assert (
        client1.put(
            "/api/ui-preferences",
            json={"theme": "dark", "locale": "en", "advisor_beta": True},
        ).status_code
        == 200
    )

    graph = client1.get("/api/graphs/template/baseline").json()
    saved_ver = client1.post(
        "/api/graphs",
        json={"name": "Pipeline Salvata Restart", "graph": graph},
    )
    assert saved_ver.status_code == 200, saved_ver.text
    ver_id = saved_ver.json()["id"]

    modified_nodes = [
        {**n, "parameters": {**n["parameters"], "top_k": 9}} if n["id"] == "retrieve" else n
        for n in graph["nodes"]
    ]
    draft_res = client1.put(
        "/api/graphs/draft",
        json={
            "name": "Pipeline Draft Restart",
            "graph": {**graph, "nodes": modified_nodes},
            "selected_version_id": ver_id,
            "generate": False,
            "max_calls": 18,
            "max_tokens": 150000,
            "question": "Domanda persistita su disco",
            "example_id": "ex-1",
            "updated_at": 1700000000000,
        },
    )
    assert draft_res.status_code == 200, draft_res.text

    # Reopen app against the exact same workspace
    app2 = create_app(ws, counter=counter)
    client2 = TestClient(app2)

    provs = {p["name"]: p for p in client2.get("/api/providers").json()}
    assert provs["OpenRouter"]["has_api_key"] is True
    assert "Ollama Restart Test" in provs
    assert client2.get("/api/providers/roles").json()["generation_model"] == "custom-chat:7b"
    assert client2.get("/api/providers/settings").json()["embedding_query_template"] == "Q: {}"
    assert client2.get("/api/parsing-defaults").json()["config"]["table_strategy"] == "json"
    assert client2.get("/api/ui-preferences").json() == {
        "configured": True,
        "theme": "dark",
        "locale": "en",
        "advisor_beta": True,
    }
    versions = client2.get("/api/graphs").json()
    assert any(v["id"] == ver_id and v["name"] == "Pipeline Salvata Restart" for v in versions)
    draft_payload = client2.get("/api/graphs/draft").json()
    assert draft_payload["draft"]["name"] == "Pipeline Draft Restart"
    assert draft_payload["draft"]["selected_version_id"] == ver_id
    assert draft_payload["draft"]["question"] == "Domanda persistita su disco"
    assert draft_payload["draft"]["max_calls"] == 18
    retrieve_node = next(n for n in draft_payload["draft"]["graph"]["nodes"] if n["id"] == "retrieve")
    assert retrieve_node["parameters"]["top_k"] == 9

