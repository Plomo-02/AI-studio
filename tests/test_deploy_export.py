"""Tests for Docker Compose snapshot export and standalone Python code generation."""

from __future__ import annotations

import ast
import importlib.util
import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.agent_tools import Connection, save_connection
from raglab.api import create_app
from raglab.decisions import DecisionConnection
from raglab.decisions import save as save_decision
from raglab.endpoint_tools import EndpointTool, save_endpoint
from raglab.generation import GenerationResult
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.models import Answer, ChunkConfig, RetrievalConfig
from raglab.providers import (
    BUILTIN_OPENROUTER_ID,
    AIProviderProfile,
    AIProviderUpdate,
    ProviderCapabilities,
    RoleDefaults,
    save_provider,
    save_roles,
    update_provider,
)
from raglab.storage import Store


class FakeGenerator:
    def generate(self, question, context, citations):
        cite = (citations[0],) if citations else ()
        return GenerationResult(
            answer=Answer(text=f"Risposta: {question}", abstained=False, citations=cite),
            diagnostics={"llm_requests_attempted": 1, "cost": 0.0},
        )


def _upload_and_index(client: TestClient, name: str, content: bytes, index_name: str = "Test Index") -> str:
    up = client.post("/api/documents/upload", files=[("files", (name, content))])
    assert up.status_code == 200, up.text
    idx = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": index_name},
    )
    assert idx.status_code == 200, idx.text
    return idx.json()["index_id"]


def _bm25_graph() -> dict:
    return default_graphs(ChunkConfig(), RetrievalConfig())[1].model_dump(mode="json")


def _load_server_module(server_py: Path):
    spec = importlib.util.spec_from_file_location("deployed_server_test", server_py)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_deploy_preview_and_standalone_warnings(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)
    idx_id = _upload_and_index(client, "guide.md", b"# Guide\n\nAlpha beta gamma 42.\n")

    res = client.post(
        "/api/graphs/deploy/preview",
        json={
            "name": "My RAG Agent",
            "graph": _bm25_graph(),
            "index_id": idx_id,
            "include_corpus": True,
            "enable_ingest": True,
            "locale": "it",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["slug"] == "my-rag-agent"
    assert body["summary"]["total_documents"] == 1
    assert body["summary"]["total_chunks"] >= 1
    assert body["standalone_python"]["compatible"] is True
    assert body["standalone_python"]["warnings"] == []
    paths = [f["path"] for f in body["standalone_python"]["files"]]
    assert {"pipeline.py", "app.py", "requirements.txt", ".env.example", "README.md"} <= set(paths)

    # Graph with GraphRAG node should surface honest compatibility warning in standalone Python
    graph_rag = Graph(
        kind="query",
        nodes=(
            Node(id="q", type="query"),
            Node(id="i", type="index_ref", parameters={"index_id": idx_id}),
            Node(id="gr", type="graph_retrieve", parameters={"top_k": 5}),
            Node(id="c", type="context"),
            Node(id="g", type="generate"),
        ),
        edges=(
            Edge(source="q", source_port="query", target="gr", target_port="query"),
            Edge(source="i", source_port="index", target="gr", target_port="index"),
            Edge(source="gr", source_port="evidence", target="c", target_port="evidence"),
            Edge(source="c", source_port="context", target="g", target_port="context"),
            Edge(source="q", source_port="query", target="g", target_port="query"),
        ),
    ).model_dump(mode="json")

    res2 = client.post(
        "/api/graphs/deploy/preview",
        json={"name": "GraphRAG Agent", "graph": graph_rag, "index_id": idx_id, "locale": "en"},
    )
    assert res2.status_code == 200, res2.text
    py2 = res2.json()["standalone_python"]
    assert py2["compatible"] is False
    assert "graph_retrieve" in py2["unsupported_nodes"]
    assert any("Docker Snapshot" in w for w in py2["warnings"])

    # Invalid graph returns 422
    bad = client.post(
        "/api/graphs/deploy/preview",
        json={"name": "Bad", "graph": {"schema_version": 1, "kind": "ingestion", "nodes": [], "edges": []}},
    )
    assert bad.status_code == 422


def test_zero_secrets_leaked_in_docker_and_python_bundles(tmp_path):
    ws = tmp_path / "ws"
    app = create_app(ws)
    client = TestClient(app)
    store = Store(ws)

    sentinels = [
        "sk-secret-openrouter-DO-NOT-LEAK",
        "sk-custom-provider-SECRET-99",
        "tok-endpoint-SECRET-88",
        "tok-mcp-SECRET-77",
        "tok-decision-SECRET-66",
    ]

    # Configure secrets across OpenRouter, custom provider, endpoint tool, MCP, and decision connection
    update_provider(store, BUILTIN_OPENROUTER_ID, AIProviderUpdate(api_key=sentinels[0]))
    custom_prof = save_provider(
        store,
        AIProviderProfile(
            name="Custom Cloud",
            kind="openai_compatible",
            base_url="https://api.example.com/v1",
            api_key=sentinels[1],
            capabilities=ProviderCapabilities(chat=True, embeddings=True),
        ),
    )
    ep = save_endpoint(
        store,
        EndpointTool(
            name="secret_api",
            description="Calls API",
            url="https://example.com/hook?api_key=url-secret-do-not-leak",
            token=sentinels[2],
        ),
    )
    mcp = save_connection(
        store,
        Connection(
            name="secret_mcp",
            url="https://example.com/mcp",
            token=sentinels[3],
        ),
    )
    dec = save_decision(
        store,
        DecisionConnection(
            name="secret_dec",
            url="https://example.com/jev",
            provider="jev",
            token=sentinels[4],
        ),
    )
    idx_id = _upload_and_index(client, "doc.md", b"# Doc\n\nPublic knowledge.\n")
    # Also create a run and a dataset to verify pruning
    client.post("/api/query", json={"question": "knowledge?", "index_id": idx_id, "generate": False})

    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="i", type="index_ref", parameters={"index_id": idx_id}),
            Node(id="t", type="tools", parameters={"custom_tools": [ep["id"]]}),
            Node(id="m", type="mcp_tools", parameters={"connection_id": mcp["id"]}),
            Node(
                id="d",
                type="decision",
                parameters={"mode": "jev", "connection_id": dec["id"], "prompt": "Route"},
            ),
            Node(
                id="agent",
                type="agent",
                parameters={
                    "provider_id": custom_prof.id,
                    "prompt": "Use tools carefully.",
                },
            ),
        ),
        edges=(
            Edge(source="q", source_port="query", target="d", target_port="query"),
            Edge(source="d", source_port="route_a", target="agent", target_port="query"),
            Edge(source="i", source_port="index", target="agent", target_port="index"),
            Edge(source="t", source_port="tools", target="agent", target_port="tools"),
            Edge(source="m", source_port="tools", target="agent", target_port="mcp"),
        ),
    ).model_dump(mode="json")

    docker_res = client.post(
        "/api/graphs/deploy/docker-bundle",
        json={"name": "Secure Agent", "graph": graph, "index_id": idx_id, "include_corpus": True},
    )
    assert docker_res.status_code == 200, docker_res.text
    assert docker_res.headers["content-type"] == "application/zip"

    py_res = client.post(
        "/api/graphs/deploy/python-bundle",
        json={"name": "Secure Agent", "graph": graph, "index_id": idx_id},
    )
    assert py_res.status_code == 200, py_res.text

    for label, raw_zip in (("docker", docker_res.content), ("python", py_res.content)):
        with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
            names = zf.namelist()
            for name in names:
                assert not name.endswith("master.key"), f"master.key leaked in {label}: {name}"
                assert ".accounts/" not in name, f".accounts leaked in {label}: {name}"
                assert "/static/" not in name, f"static assets bundled in {label}: {name}"
                assert "__pycache__" not in name, f"__pycache__ bundled in {label}: {name}"
                if label == "docker":
                    assert "/runs/" not in name, f"runs leaked in {label}: {name}"
                    assert "/datasets/" not in name, f"datasets leaked in {label}: {name}"
                content_bytes = zf.read(name)
                for sentinel in [*sentinels, "url-secret-do-not-leak"]:
                    assert sentinel.encode() not in content_bytes, (
                        f"Secret {sentinel!r} leaked in {label} archive file {name}"
                    )


def test_docker_snapshot_server_boots_invokes_chats_auth_and_ingests(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    app = create_app(ws)
    client = TestClient(app)
    idx_id = _upload_and_index(client, "facts.md", b"# Facts\n\nApollo mission launched in 1969.\n")

    # Save an Ollama localhost profile and assign it to generation role to verify DOCKER_CONTAINER rewriting
    ollama_prof = save_provider(
        Store(ws),
        AIProviderProfile(
            name="Local Ollama",
            kind="ollama",
            base_url="http://127.0.0.1:11434",
            capabilities=ProviderCapabilities(chat=True, embeddings=True),
        ),
    )
    save_roles(Store(ws), RoleDefaults(generation_provider_id=ollama_prof.id))

    graph = _bm25_graph()
    # Export WITH corpus
    res_full = client.post(
        "/api/graphs/deploy/docker-bundle",
        json={
            "name": "Apollo Agent",
            "graph": graph,
            "index_id": idx_id,
            "include_corpus": True,
            "enable_ingest": True,
            "include_tokenizer": False,
        },
    )
    assert res_full.status_code == 200, res_full.text

    extracted = tmp_path / "deployed"
    with zipfile.ZipFile(io.BytesIO(res_full.content)) as zf:
        zf.extractall(extracted)

    assert (extracted / "Dockerfile").is_file()
    assert (extracted / "docker-compose.yml").is_file()
    assert (extracted / ".env.example").is_file()
    assert (extracted / "runtime" / "pyproject.toml").is_file()
    assert (extracted / "runtime" / "src" / "raglab" / "service.py").is_file()
    assert not (extracted / "runtime" / "src" / "raglab" / "static").exists()
    assert (extracted / "LICENSE").is_file()
    assert (extracted / "runtime" / "LICENSE").is_file()
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in (extracted / "LICENSE").read_text(encoding="utf-8")
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in (extracted / "runtime" / "LICENSE").read_text(
        encoding="utf-8"
    )
    assert 'license = "AGPL-3.0-only"' in (extracted / "runtime" / "pyproject.toml").read_text(
        encoding="utf-8"
    )

    monkeypatch.setenv("AGENT_AUTOSTART_APP", "0")
    monkeypatch.setenv("DOCKER_CONTAINER", "1")
    monkeypatch.delenv("AGENT_API_KEY", raising=False)
    monkeypatch.setenv("AGENT_TOKENIZER_DIR", str(Path(".cache/e5-tokenizer").resolve()))
    server_mod = _load_server_module(extracted / "server.py")
    dep_app = server_mod.create_deployed_app(extracted, generator=FakeGenerator())
    dep_client = TestClient(dep_app)

    # 1. Health check
    health = dep_client.get("/health")
    assert health.status_code == 200, health.text
    assert health.json()["status"] == "ok"
    assert health.json()["documents"] == 1
    assert health.json()["chunks"] >= 1
    assert health.json()["auth_enabled"] is False

    # 2. Stateless invoke
    inv = dep_client.post("/invoke", json={"question": "When did Apollo launch?"})
    assert inv.status_code == 200, inv.text
    assert inv.json()["status"] == "completed"
    assert "Risposta:" in inv.json()["answer"]
    assert inv.json()["retrieved_count"] >= 1

    # 3. Conversational chat persistence across turns
    c1 = dep_client.post("/chat", json={"question": "Tell me about Apollo"})
    assert c1.status_code == 200, c1.text
    cid = c1.json()["conversation_id"]
    assert c1.json()["turn_count"] == 1

    c2 = dep_client.post("/chat", json={"question": "And what year?", "conversation_id": cid})
    assert c2.status_code == 200, c2.text
    assert c2.json()["conversation_id"] == cid
    assert c2.json()["turn_count"] == 2

    # 4. Bearer auth enforcement when AGENT_API_KEY is set
    monkeypatch.setenv("AGENT_API_KEY", "super-secret-deploy-key")
    assert dep_client.get("/health").status_code == 200
    assert dep_client.post("/invoke", json={"question": "Hi"}).status_code == 401
    assert (
        dep_client.post(
            "/invoke",
            json={"question": "Hi"},
            headers={"Authorization": "Bearer wrong-key"},
        ).status_code
        == 401
    )
    ok_auth = dep_client.post(
        "/invoke",
        json={"question": "Hi"},
        headers={"Authorization": "Bearer super-secret-deploy-key"},
    )
    assert ok_auth.status_code == 200

    # 5. Live POST /ingest updates active index and rebinds index_ref automatically
    monkeypatch.delenv("AGENT_API_KEY", raising=False)
    ing = dep_client.post(
        "/ingest",
        files=[("files", ("mars.md", b"# Mars\n\nPerseverance landed on Mars in 2021.\n"))],
        data={"mode": "append"},
    )
    assert ing.status_code == 200, ing.text
    assert ing.json()["documents"] == 2

    inv2 = dep_client.post("/invoke", json={"question": "When did Perseverance land on Mars?"})
    assert inv2.status_code == 200, inv2.text
    assert any(c["name"] == "mars.md" for c in inv2.json()["citations"])

    # 6. Localhost provider URL rewritten to host.docker.internal inside Docker
    from raglab.providers import list_providers

    runtime_store = Store(extracted / "data" / "workspace")
    ollama_profs = [p for p in list_providers(runtime_store) if p.kind == "ollama"]
    assert ollama_profs and "host.docker.internal:11434" in ollama_profs[0].base_url


def test_docker_snapshot_without_corpus_starts_empty_and_accepts_ingest(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    app = create_app(ws)
    client = TestClient(app)
    idx_id = _upload_and_index(client, "seed.md", b"# Seed\n\nSeed text.\n")

    res_empty = client.post(
        "/api/graphs/deploy/docker-bundle",
        json={
            "name": "Empty Agent",
            "graph": _bm25_graph(),
            "index_id": idx_id,
            "include_corpus": False,
            "enable_ingest": True,
            "include_tokenizer": False,
        },
    )
    assert res_empty.status_code == 200, res_empty.text
    extracted = tmp_path / "empty_deployed"
    with zipfile.ZipFile(io.BytesIO(res_empty.content)) as zf:
        zf.extractall(extracted)

    monkeypatch.setenv("AGENT_AUTOSTART_APP", "0")
    monkeypatch.delenv("AGENT_API_KEY", raising=False)
    monkeypatch.setenv("AGENT_TOKENIZER_DIR", str(Path(".cache/e5-tokenizer").resolve()))
    server_mod = _load_server_module(extracted / "server.py")
    dep_app = server_mod.create_deployed_app(extracted, generator=FakeGenerator())
    dep_client = TestClient(dep_app)

    health = dep_client.get("/health")
    assert health.status_code == 200
    assert health.json()["has_index"] is False
    assert health.json()["documents"] == 0

    ing = dep_client.post(
        "/ingest",
        files=[("files", ("kb.md", b"# KB\n\nZephyr runs on port 9090.\n"))],
        data={"mode": "replace"},
    )
    assert ing.status_code == 200, ing.text
    assert ing.json()["documents"] == 1

    inv = dep_client.post("/invoke", json={"question": "What port does Zephyr use?"})
    assert inv.status_code == 200, inv.text
    assert any(c["name"] == "kb.md" for c in inv.json()["citations"])


def test_standalone_python_bundle_parses_cleanly_for_multiple_graphs(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)
    idx_id = _upload_and_index(client, "doc.md", b"# Doc\n\nSample text.\n")

    agent_graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="i", type="index_ref", parameters={"index_id": idx_id}),
            Node(
                id="agent",
                type="agent",
                parameters={
                    "prompt": "Line 1 with 'single' and \"double\" quotes\nLine 2 with '''triple'''!",
                    "max_steps": 4,
                },
            ),
        ),
        edges=(
            Edge(source="q", source_port="query", target="agent", target_port="query"),
            Edge(source="i", source_port="index", target="agent", target_port="index"),
        ),
    ).model_dump(mode="json")

    for graph_name, graph in (("bm25", _bm25_graph()), ("agent", agent_graph)):
        res = client.post(
            "/api/graphs/deploy/python-bundle",
            json={"name": f"Test {graph_name}", "graph": graph, "index_id": idx_id},
        )
        assert res.status_code == 200, res.text
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            for py_name in ("pipeline.py", "app.py"):
                code = zf.read(py_name).decode("utf-8")
                ast.parse(code, filename=py_name)
                assert "import raglab" not in code
                assert "from raglab" not in code
