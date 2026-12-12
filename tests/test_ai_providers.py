import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from raglab.agent_models import AgentConfig, ComplexityConfig, LoopConfig, RouterConfig
from raglab.api import create_app
from raglab.config import PlatformConfig
from raglab.document_parsing import parse_document
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.metrics import run_metrics
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.pdf_models import ParseConfig
from raglab.pipeline import Ledger
from raglab.pipeline_models import (
    GenerateConfig,
    HyDEConfig,
    MultiQueryConfig,
    RerankConfig,
    RewriteConfig,
    split_provider_override,
)
from raglab.service import query


def _edge(source: str, source_port: str, target: str, target_port: str) -> Edge:
    return Edge(source=source, source_port=source_port, target=target, target_port=target_port)


def _sample_pdf_bytes() -> bytes:
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_provider_crud_encrypts_secrets_and_masks_api_responses(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))

    initial = client.get("/api/providers")
    assert initial.status_code == 200
    providers = initial.json()
    assert any(p["id"] == "openrouter" and p["kind"] == "openrouter" for p in providers)

    created = client.post(
        "/api/providers",
        json={
            "name": "Ollama Locale",
            "kind": "ollama",
            "base_url": "http://127.0.0.1:11434/v1/",
            "api_key": "local-secret-key-999",
            "custom_headers": {
                "Authorization": "Bearer secret-header-val",
                "X-API-Key": "another-secret",
                "X-Workspace-Tag": "team-alpha",
            },
            "timeout_seconds": 45,
            "default_temperature": 0.2,
            "default_max_tokens": 1024,
            "capabilities": {"chat": True, "embeddings": True, "vision": False, "rerank": False},
        },
    )
    assert created.status_code == 200, created.text
    profile = created.json()
    pid = profile["id"]
    assert pid and pid != "openrouter"
    assert profile["base_url"] == "http://127.0.0.1:11434/v1"
    assert profile["has_api_key"] is True
    assert "api_key" not in profile
    assert profile["has_custom_headers"] is True
    assert profile["custom_headers"]["X-Workspace-Tag"] == "team-alpha"
    assert "secret-header-val" not in json.dumps(profile)
    assert "another-secret" not in json.dumps(profile)
    assert "local-secret-key-999" not in json.dumps(profile)

    # Verify secrets are encrypted on disk inside workspace .providers/
    raw_disk = Path(tmp_path / "ws" / ".providers" / f"{pid}.json").read_text(encoding="utf-8")
    assert "local-secret-key-999" not in raw_disk
    assert "secret-header-val" not in raw_disk
    assert "another-secret" not in raw_disk

    listed = client.get("/api/providers").json()
    saved = next(p for p in listed if p["id"] == pid)
    assert saved["has_api_key"] is True
    assert "local-secret-key-999" not in json.dumps(saved)
    assert "secret-header-val" not in json.dumps(saved)

    # PATCH preserving existing masked secret header and api_key
    patched = client.patch(
        f"/api/providers/{pid}",
        json={
            "name": "Ollama Aggiornato",
            "custom_headers": {
                "Authorization": saved["custom_headers"]["Authorization"],
                "X-Workspace-Tag": "team-beta",
            },
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Ollama Aggiornato"
    assert patched.json()["has_api_key"] is True
    assert patched.json()["custom_headers"]["X-Workspace-Tag"] == "team-beta"

    from raglab.providers import get_provider
    from raglab.storage import Store

    private_profile = get_provider(Store(tmp_path / "ws"), pid, private=True)
    assert private_profile.api_key.get_secret_value() == "local-secret-key-999"
    assert private_profile.custom_headers["Authorization"] == "Bearer secret-header-val"
    assert private_profile.custom_headers["X-Workspace-Tag"] == "team-beta"

    # Roles GET & PUT
    roles = client.get("/api/providers/roles")
    assert roles.status_code == 200
    assert roles.json()["generation_provider_id"] is None

    bad_roles = client.put("/api/providers/roles", json={"generation_provider_id": "missing-id"})
    assert bad_roles.status_code == 422

    updated_roles = client.put(
        "/api/providers/roles",
        json={
            "generation_provider_id": pid,
            "generation_model": "llama3.2",
            "vision_provider_id": pid,
            "vision_model": "llava:13b",
        },
    )
    assert updated_roles.status_code == 200
    assert updated_roles.json()["generation_provider_id"] == pid
    assert updated_roles.json()["generation_model"] == "llama3.2"

    # Built-in openrouter cannot be deleted
    del_builtin = client.delete("/api/providers/openrouter")
    assert del_builtin.status_code == 422

    # Deleting custom profile clears referencing role defaults
    deleted = client.delete(f"/api/providers/{pid}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    roles_after = client.get("/api/providers/roles").json()
    assert roles_after["generation_provider_id"] is None
    assert roles_after["vision_provider_id"] is None


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:11434/v1",
        "http://[::1]:11434/v1",
    ],
)
def test_ssrf_guard_allows_loopback_by_default(tmp_path, counter, url):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    resp = client.post(
        "/api/providers",
        json={"name": "Loopback", "kind": "ollama", "base_url": url},
    )
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize(
    "url",
    [
        "http://10.0.0.5:11434/v1",
        "http://192.168.1.50:8000/v1",
        "http://172.16.0.10:8000/v1",
        "http://mybox.local:11434/v1",
        "http://user:pass@127.0.0.1:11434/v1",
        "http://127.0.0.1:11434/v1#frag",
        "http://127.0.0.1:11434/v1?secret=1",
        "ftp://127.0.0.1:11434/v1",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0:11434/v1",
    ],
)
def test_ssrf_guard_blocks_private_lan_and_malformed_urls_by_default(tmp_path, counter, url):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    resp = client.post(
        "/api/providers",
        json={"name": "Blocked", "kind": "openai_compatible", "base_url": url},
    )
    assert resp.status_code == 422


def test_ssrf_guard_allows_lan_ip_with_platform_opt_in_but_still_blocks_credentials_and_metadata(
    tmp_path, counter, monkeypatch
):
    monkeypatch.setenv("RAG_ALLOW_PRIVATE_PROVIDER_HOSTS", "true")
    cfg = PlatformConfig.from_env()
    assert cfg.allow_private_provider_hosts is True
    client = TestClient(create_app(tmp_path / "ws", counter=counter, config=cfg))

    ok = client.post(
        "/api/providers",
        json={"name": "LAN vLLM", "kind": "openai_compatible", "base_url": "http://10.0.0.5:8000/v1"},
    )
    assert ok.status_code == 200, ok.text

    still_blocked = client.post(
        "/api/providers",
        json={"name": "Meta", "kind": "openai_compatible", "base_url": "http://169.254.169.254/v1"},
    )
    assert still_blocked.status_code == 422

    creds_blocked = client.post(
        "/api/providers",
        json={"name": "Creds", "kind": "openai_compatible", "base_url": "http://u:p@10.0.0.5:8000/v1"},
    )
    assert creds_blocked.status_code == 422


def test_model_discovery_v1_models_and_ollama_api_tags_fallback(tmp_path, counter):
    requests_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append(str(request.url))
        if str(request.url) == "http://127.0.0.1:8000/v1/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "Qwen/Qwen2.5-7B-Instruct"},
                        {"id": "BAAI/bge-reranker-v2-m3"},
                        {"id": "BAAI/bge-m3-embed"},
                    ]
                },
            )
        if str(request.url) == "http://127.0.0.1:11434/v1/models":
            return httpx.Response(404, json={"error": "not found"})
        if str(request.url) == "http://127.0.0.1:11434/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "llama3.2:latest", "details": {"families": ["llama"]}},
                        {"name": "llava:13b", "details": {"families": ["llama", "clip"]}},
                        {"name": "nomic-embed-text:latest", "details": {"families": ["nomic-bert"]}},
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    app = create_app(tmp_path / "ws", counter=counter)
    app.state.provider_transport = transport
    client = TestClient(app)

    vllm_id = client.post(
        "/api/providers",
        json={"name": "vLLM", "kind": "openai_compatible", "base_url": "http://127.0.0.1:8000/v1"},
    ).json()["id"]
    vllm_test = client.post(f"/api/providers/{vllm_id}/test")
    assert vllm_test.status_code == 200, vllm_test.text
    vllm_body = vllm_test.json()
    assert vllm_body["source"] == "/v1/models"
    assert vllm_body["capabilities"]["chat"] is True
    assert vllm_body["capabilities"]["rerank"] is True
    assert vllm_body["capabilities"]["embeddings"] is True

    ollama_id = client.post(
        "/api/providers",
        json={"name": "Ollama", "kind": "ollama", "base_url": "http://127.0.0.1:11434"},
    ).json()["id"]
    ollama_test = client.post(f"/api/providers/{ollama_id}/test")
    assert ollama_test.status_code == 200, ollama_test.text
    ollama_body = ollama_test.json()
    assert ollama_body["source"] == "/api/tags"
    assert [m["id"] for m in ollama_body["models"]] == [
        "llama3.2:latest",
        "llava:13b",
        "nomic-embed-text:latest",
    ]
    assert ollama_body["capabilities"]["chat"] is True
    assert ollama_body["capabilities"]["vision"] is True
    assert ollama_body["capabilities"]["embeddings"] is True
    assert "http://127.0.0.1:11434/v1/models" in requests_seen
    assert "http://127.0.0.1:11434/api/tags" in requests_seen


def test_local_model_validation_allows_local_slugs_and_rejects_whitespace():
    assert split_provider_override({"model": "llama3.2", "provider_id": "ollama-local"})[0] == "ollama-local"
    assert GenerateConfig(model="llama3.2").model == "llama3.2"
    assert AgentConfig(model="qwen2.5:14b", provider_id="ollama-local").model == "qwen2.5:14b"
    assert split_provider_override({"model": "mistral", "provider_id": "p1"}) == ("p1", {"model": "mistral"})
    assert MultiQueryConfig(model="mistral").model == "mistral"
    assert HyDEConfig(model="phi4", provider_id="p1").model == "phi4"
    assert RewriteConfig(model="llama3.2", provider_id="p1").model == "llama3.2"
    assert RerankConfig(model="bge-reranker-v2-m3", provider_id="p1").model == "bge-reranker-v2-m3"
    assert RouterConfig(model="llama3.2", provider_id="p1").model == "llama3.2"
    assert (
        ComplexityConfig(easy_model="llama3.2", hard_model="qwen2.5:32b", provider_id="p1").easy_model
        == "llama3.2"
    )
    assert (
        LoopConfig(model="llama3.2", reviewer_model="qwen2.5:14b", provider_id="p1").reviewer_model
        == "qwen2.5:14b"
    )

    for bad in ("", " ", " llama3.2", "llama3.2 ", "bad model"):
        with pytest.raises(ValueError):
            GenerateConfig(model=bad)
        with pytest.raises(ValueError):
            AgentConfig(model=bad)


def test_dialect_stripping_and_local_zero_cost_accounting_without_openrouter_key(lab, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_API_KEY", raising=False)
    index, store, counter, retrieval = lab

    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )

    saved = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Local",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            custom_headers={"X-Custom-Client": "studio-test"},
            default_temperature=0.3,
            default_max_tokens=512,
            capabilities=ProviderCapabilities(chat=True),
        ),
    )
    save_roles(store, RoleDefaults(generation_provider_id=saved.id, generation_model="llama3.2"))

    captured_requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured_requests.append((str(request.url), dict(request.headers), body))
        # Ollama rejects OpenRouter-specific fields with 400
        for forbidden in ("provider", "reasoning", "plugins", "allow_fallbacks", "require_parameters"):
            assert forbidden not in body
        if "multi_query" in json.dumps(body) or "alternative search queries" in json.dumps(body).lower():
            content = json.dumps({"queries": ["HTTPException status_code"]})
        else:
            content = json.dumps({"answer": "Usa HTTPException.", "abstained": False, "citations": ["S1"]})
        return httpx.Response(
            200,
            json={
                "id": "ollama-req-1",
                "model": body["model"],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            },
        )

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", transport, raising=False)

    graph = default_graphs(ChunkConfig(), RetrievalConfig(mode="bm25"))[1]
    graph = graph.model_copy(
        update={
            "nodes": tuple(
                Node(id="generate", type="generate", parameters={"model": "llama3.2"})
                if n.type == "generate"
                else n
                for n in graph.nodes
            )
        }
    )
    report = query(
        "How do I raise HTTPException?",
        index,
        store,
        counter,
        retrieval,
        generate=True,
        graph=graph,
    )

    assert report["status"] == "completed", report.get("error")
    assert len(captured_requests) == 1
    url, headers, body = captured_requests[0]
    assert url == "http://127.0.0.1:11434/v1/chat/completions"
    assert headers.get("x-custom-client") == "studio-test"
    assert "authorization" not in headers
    assert body["model"] == "llama3.2"
    assert body["temperature"] == 0.3

    assert report["cost"] == 0.0
    assert report["cost_source"] == "local"
    assert report["cost_note"] == "Locale ($0.00)"
    assert report["pipeline"]["cost_reported_usd"] == 0.0
    assert report["pipeline"]["cost_partial"] is False
    assert report["pipeline"]["has_unknown_cost"] is False
    assert report["pipeline"]["cost_source"] == "local"

    metrics = run_metrics(report, index)
    assert metrics["query_cost_usd"] == 0.0
    assert metrics["cost_partial"] is False
    assert metrics["has_unknown_cost"] is False
    assert metrics["cost_source"] == "local"

    recent = store.recent_runs(limit=10)
    assert recent[0]["id"] == report["run_id"]
    assert recent[0]["cost_reported_usd"] == 0.0
    assert recent[0]["cost_partial"] is False
    assert recent[0]["cost_source"] == "local"


def test_openrouter_pdf_switches_to_png_vision_for_non_openrouter_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )
    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    saved = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Vision",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, vision=True),
        ),
    )
    save_roles(store, RoleDefaults(vision_provider_id=saved.id, vision_model="llava:13b"))

    seen_payloads = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen_payloads.append(body)
        for forbidden in ("provider", "reasoning", "plugins", "allow_fallbacks"):
            assert forbidden not in body
        return httpx.Response(
            200,
            json={
                "id": "vis-1",
                "model": "llava:13b",
                "usage": {"prompt_tokens": 50, "completion_tokens": 12, "total_tokens": 62},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"elements": [{"kind": "text", "text": "Contenuto estratto da PNG."}]}
                            )
                        },
                    }
                ],
            },
        )

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)
    ledger = Ledger(store, "run123")
    doc = parse_document(
        "scan.pdf",
        _sample_pdf_bytes(),
        ParseConfig(mode="openrouter_pdf", model="llava:13b"),
        store,
        ledger,
    )
    assert "Contenuto estratto da PNG." in doc.text
    assert len(seen_payloads) == 1
    user_content = seen_payloads[0]["messages"][1]["content"]
    assert any(part.get("type") == "image_url" for part in user_content)
    assert not any(part.get("type") == "file" for part in user_content)
    assert doc.parse_report["pages"][0]["method"] == "vision"
    assert ledger.summary()["cost_reported_usd"] == 0.0
    assert ledger.summary()["cost_partial"] is False
    assert ledger.summary()["cost_source"] == "local"


def test_node_provider_id_overrides_role_default_and_openrouter_keeps_dialect(lab, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-secret-key")
    index, store, counter, retrieval = lab

    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )

    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Override",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True),
        ),
    )
    # Default role is openrouter, but agent node overrides to ollama
    save_roles(store, RoleDefaults(generation_provider_id="openrouter"))

    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((str(request.url), body))
        if "openrouter.ai" in str(request.url):
            assert "provider" in body
            assert "reasoning" in body
            content = json.dumps({"queries": ["HTTPException"]})
        else:
            assert "provider" not in body
            assert "reasoning" not in body
            content = json.dumps(
                {"action": "final", "answer": "Usa HTTPException [S1].", "citations": [], "abstained": False}
            )
        extra_usage = {"cost": 0.0001} if "openrouter.ai" in str(request.url) else {}
        return httpx.Response(
            200,
            json={
                "id": "r1",
                "model": body["model"],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, **extra_usage},
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            },
        )

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)

    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="mq", type="multi_query", parameters={"count": 1}),
            Node(
                id="a",
                type="agent",
                parameters={"model": "llama3.2", "provider_id": ollama.id, "max_steps": 1},
            ),
        ),
        edges=(
            _edge("q", "query", "mq", "query"),
            _edge("mq", "query", "a", "query"),
        ),
    )

    report = query(
        "How to raise HTTPException?", index, store, counter, retrieval, generate=True, graph=graph
    )
    assert report["status"] == "completed", report.get("error")
    assert any("openrouter.ai" in url for url, _ in calls)
    assert any("127.0.0.1:11434" in url for url, _ in calls)
    # OpenRouter cost (0.0001) + local Ollama cost (0.0) => known total 0.0001, NOT partial!
    assert report["pipeline"]["cost_reported_usd"] == pytest.approx(0.0001)
    assert report["pipeline"]["cost_partial"] is False
    assert report["pipeline"]["has_unknown_cost"] is False


def test_detect_ollama_one_click_creates_profile_and_assigns_roles(tmp_path, monkeypatch):
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"data": [{"id": "llama3.2"}, {"id": "custom-vec-v1:latest"}, {"id": "llava:7b"}]},
            )
        if request.url.path == "/api/show":
            body = json.loads(request.content.decode())
            if body.get("name") == "custom-vec-v1:latest":
                return httpx.Response(200, json={"capabilities": ["embedding"]})
            return httpx.Response(200, json={"capabilities": ["completion"]})
        return httpx.Response(404)

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)
    app = create_app(workspace=tmp_path / "ws")
    client = TestClient(app)

    res = client.post("/api/providers/detect-ollama")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["detected"] is True
    assert body["models_count"] == 3
    pid = body["profile"]["id"]
    assert body["roles"]["generation_provider_id"] == pid
    assert body["roles"]["generation_model"] == "llama3.2"
    assert body["roles"]["embedding_provider_id"] == pid
    assert body["roles"]["embedding_model"] == "custom-vec-v1:latest"
    assert body["roles"]["vision_provider_id"] == pid
    assert body["roles"]["vision_model"] == "llava:7b"
    assert body["roles"]["rerank_provider_id"] is None
    assert body["roles"]["rerank_model"] is None


def test_detect_ollama_returns_bilingual_503_when_unreachable(tmp_path, monkeypatch):
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(fail), raising=False)
    app = create_app(workspace=tmp_path / "ws")
    client = TestClient(app)

    res_en = client.post("/api/providers/detect-ollama")
    assert res_en.status_code == 503
    assert "Ollama was not detected at http://127.0.0.1:11434/v1" in res_en.json()["detail"]

    res_it = client.post("/api/providers/detect-ollama", json={"locale": "it"})
    assert res_it.status_code == 503
    assert "Ollama non rilevato su http://127.0.0.1:11434/v1" in res_it.json()["detail"]


def test_status_reports_embedding_configured_independently_of_openrouter_llm(lab, monkeypatch):
    from raglab.providers import AIProviderProfile, RoleDefaults, save_provider, save_roles

    _, store, counter, _ = lab
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    local_embed = save_provider(
        store,
        AIProviderProfile(
            name="Local Ollama Embed",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities={"chat": False, "embeddings": True},
        ),
        allow_private_hosts=False,
    )
    save_roles(
        store,
        RoleDefaults(
            embedding_provider_id=local_embed.id,
            embedding_model="nomic-embed-text",
        ),
    )
    app = create_app(store.root, counter=counter)
    client = TestClient(app)
    status = client.get("/api/status").json()
    assert status["llm_configured"] is False
    assert status["semantic"]["provider_id"] == local_embed.id
    assert status["semantic"]["provider_kind"] == "ollama"
    assert status["semantic"]["embedding_configured"] is True


