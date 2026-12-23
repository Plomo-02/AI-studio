import json
import re

import numpy as np
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig
from raglab.generation import GenerationResult
from raglab.graph_studio import node_catalog
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.knowledge.agent import GraphAgentConfig
from raglab.knowledge.building import build_knowledge
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.knowledge.vectors import prepare_vectors
from raglab.models import Answer, ChunkConfig, RetrievalConfig
from raglab.pdf_models import ParseConfig
from raglab.pipeline_models import ContextConfig
from raglab.storage import Store


def extract_node_config(markdown: str, node_id: str) -> dict:
    pattern = rf"### {re.escape(node_id)} — .*?\n\n.*?```+json\n(.*?)\n```+"
    match = re.search(pattern, markdown, flags=re.DOTALL)
    assert match, f"Missing JSON block for node {node_id}"
    return json.loads(match.group(1))


def test_draft_technical_export_succeeds_without_index(tmp_path):
    store = Store(tmp_path / "empty-workspace")
    client = TestClient(create_app(store.root))
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    response = client.post(
        "/api/graphs/technical-export",
        json={
            "name": "Pipeline bozza",
            "graph": graph.model_dump(mode="json"),
            "index_id": None,
            "locale": "it",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["filename"] == "pipeline-scheda-tecnica.md"
    assert "# Scheda tecnica — Pipeline bozza" in payload["markdown"]
    assert "Modalità bozza" in payload["markdown"]


def test_node_catalog_and_technical_export_match_engine_defaults(lab):
    index, store, _, _ = lab
    catalog = {entry["type"]: entry for entry in node_catalog()}
    assert catalog["retrieve"]["defaults"]["top_k"] == RetrievalConfig().top_k == 5

    graph = Graph(
        kind="query",
        result_node="gen",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(id="ret", type="retrieve"),
            Node(id="ga", type="graph_agent"),
            Node(id="gr", type="graph_retrieve"),
            Node(id="em", type="evidence_merge"),
            Node(id="ctx", type="context"),
            Node(id="gen", type="generate"),
        ),
        edges=(
            Edge(source="q", source_port="query", target="ret", target_port="query"),
            Edge(source="idx", source_port="index", target="ret", target_port="index"),
            Edge(source="ret", source_port="evidence", target="em", target_port="a"),
            Edge(source="gr", source_port="evidence", target="em", target_port="b"),
            Edge(source="em", source_port="evidence", target="ctx", target_port="evidence"),
            Edge(source="ctx", source_port="context", target="gen", target_port="context"),
            Edge(source="q", source_port="query", target="gen", target_port="query"),
            Edge(source="q", source_port="query", target="ga", target_port="query"),
            Edge(source="idx", source_port="index", target="ga", target_port="index"),
            Edge(source="ga", source_port="query", target="gr", target_port="query"),
            Edge(source="ga", source_port="plan", target="gr", target_port="plan"),
            Edge(source="idx", source_port="index", target="gr", target_port="index"),
        ),
    )
    client = TestClient(create_app(store.root))
    response = client.post(
        "/api/graphs/technical-export",
        json={"name": "Default fidelity", "graph": graph.model_dump(mode="json"), "index_id": index.id},
    )
    assert response.status_code == 200, response.text
    markdown = response.json()["markdown"]
    assert extract_node_config(markdown, "ret") == RetrievalConfig().model_dump(mode="json")
    assert extract_node_config(markdown, "ctx") == ContextConfig().model_dump(mode="json")
    assert extract_node_config(markdown, "gr") == GraphRetrievalConfig().model_dump(mode="json")
    assert extract_node_config(markdown, "ga") == GraphAgentConfig().model_dump(mode="json")


class DummyVectors:
    config = EmbeddingConfig(dimensions=2)

    def embed(self, texts):
        matrix = np.array([[1.0, 0.2] for _ in texts], dtype=np.float32)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix, {"requests_attempted": 1, "cost": 0.0, "usage": {"prompt_tokens": len(texts)}}


def test_export_includes_parsing_config_graphrag_config_and_vision_model(tmp_path, lab):
    index, _, counter, _ = lab
    # Save an index snapshot whose document carries a parse_report
    parsed_doc = index.documents[0].model_copy(
        update={
            "parse_report": {
                "version": "pdf-v2",
                "complete": True,
                "config": ParseConfig(mode="vision", table_strategy="plain").model_dump(),
            }
        }
    )
    parsed_index = index.model_copy(
        update={
            "id": "a" * 64,
            "documents": (parsed_doc, *index.documents[1:]),
        }
    )

    # Configure workspace with custom vision_model and parsing_defaults
    ws_root = tmp_path / "workspace"
    app = create_app(ws_root, counter=counter)
    client = TestClient(app)
    assert (
        client.put("/api/providers/roles", json={"vision_model": "openai/gpt-4o-mini"}).status_code == 200
    )
    parsing_defaults = client.get("/api/parsing-defaults").json()
    parsing_defaults["config"]["table_strategy"] = "key_value"
    assert client.post("/api/parsing-defaults", json=parsing_defaults).status_code == 200

    # Populate parsed_index, kg and vectors into the workspace
    owner_store = Store(ws_root)
    owner_store.save_index(parsed_index)
    owner_store.activate_index(parsed_index.id)
    owner_store.save_knowledge_job({"job_id": "a" * 32, "status": "queued"})
    owner_kg, _ = build_knowledge(
        parsed_index,
        BuildConfig(method="cooccurrence", community_method="louvain"),
        owner_store,
        job_id="a" * 32,
    )
    owner_vectors = prepare_vectors(owner_kg, owner_store, DummyVectors())

    graph = Graph(
        kind="query",
        result_node="gen",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref", parameters={"index_id": parsed_index.id}),
            Node(id="gr", type="graph_retrieve", parameters={"knowledge_graph_id": owner_kg.id}),
            Node(id="ctx", type="context"),
            Node(id="gen", type="generate"),
        ),
        edges=(
            Edge(source="q", source_port="query", target="gr", target_port="query"),
            Edge(source="idx", source_port="index", target="gr", target_port="index"),
            Edge(source="gr", source_port="evidence", target="ctx", target_port="evidence"),
            Edge(source="ctx", source_port="context", target="gen", target_port="context"),
            Edge(source="q", source_port="query", target="gen", target_port="query"),
        ),
    )
    response = client.post(
        "/api/graphs/technical-export",
        json={"name": "Full Config", "graph": graph.model_dump(mode="json"), "index_id": parsed_index.id},
    )
    assert response.status_code == 200, response.text
    md = response.json()["markdown"]
    assert "openai/gpt-4o-mini" in md
    assert '"table_strategy": "key_value"' in md
    assert '"table_strategy": "plain"' in md
    assert owner_kg.id in md
    assert '"community_method": "louvain"' in md
    assert owner_vectors["id"] in md
    assert '"dimensions": 2' in md


def test_excluded_nodes_with_deleted_connections_warn_instead_of_422(lab):
    index, store, _, _ = lab
    client = TestClient(create_app(store.root))
    missing_mcp = "b" * 32
    missing_decision = "c" * 32
    missing_laya = "d" * 32
    missing_tool = "e" * 32

    graph = Graph(
        kind="query",
        result_node="active_agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="active_agent", type="agent"),
            Node(id="excluded_mcp", type="mcp_tools", parameters={"connection_id": missing_mcp}),
            Node(
                id="excluded_decision",
                type="decision",
                parameters={"mode": "jev", "connection_id": missing_decision},
            ),
            Node(
                id="excluded_router",
                type="router",
                parameters={"mode": "laya", "connection_id": missing_laya},
            ),
            Node(id="excluded_tools", type="tools", parameters={"custom_tools": [missing_tool]}),
        ),
        edges=(Edge(source="q", source_port="query", target="active_agent", target_port="query"),),
    )
    response = client.post(
        "/api/graphs/technical-export",
        json={"name": "Resilient export", "graph": graph.model_dump(mode="json"), "index_id": index.id},
    )
    assert response.status_code == 200, response.text
    md = response.json()["markdown"]
    assert "### q —" in md
    assert "### active_agent —" in md
    for excluded_node_id in ("excluded_mcp", "excluded_decision", "excluded_router", "excluded_tools"):
        assert f"### {excluded_node_id} —" not in md

    # Active node referencing deleted MCP connection must still fail with 422
    broken_active = Graph(
        kind="query",
        result_node="active_agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="active_agent", type="agent"),
            Node(id="active_mcp", type="mcp_tools", parameters={"connection_id": missing_mcp}),
        ),
        edges=(
            Edge(source="q", source_port="query", target="active_agent", target_port="query"),
            Edge(source="active_mcp", source_port="tools", target="active_agent", target_port="mcp"),
        ),
    )
    bad_response = client.post(
        "/api/graphs/technical-export",
        json={"name": "Broken active", "graph": broken_active.model_dump(mode="json"), "index_id": index.id},
    )
    assert bad_response.status_code == 422


class CostedGenerator:
    def generate(self, question, context, citations):
        usage = {"prompt_tokens": 100, "completion_tokens": 25, "total_tokens": 125}
        return GenerationResult(
            answer=Answer(text="Usa HTTPException.", abstained=False, citations=(citations[0],)),
            usage=usage,
            response_model="openai/gpt-4.1-mini",
            diagnostics={"llm_requests_attempted": 1, "cost": 0.00042, "usage": usage},
        )


def test_export_includes_last_run_summary_when_requested(lab):
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter, generator=CostedGenerator()))
    graph = default_graphs(index.chunk_config, RetrievalConfig())[1]

    # Before any run exists, include_last_run=True still succeeds cleanly
    no_run = client.post(
        "/api/graphs/technical-export",
        json={
            "name": "No run yet",
            "graph": graph.model_dump(mode="json"),
            "index_id": index.id,
            "include_last_run": True,
            "locale": "it",
        },
    )
    assert no_run.status_code == 200, no_run.text
    assert "## Riepilogo ultima run" in no_run.json()["markdown"]
    assert "Nessuna run" in no_run.json()["markdown"]

    # Execute a real query run
    run = client.post(
        "/api/query",
        json={
            "question": "How to raise HTTPException?",
            "index_id": index.id,
            "graph": graph.model_dump(mode="json"),
        },
    ).json()
    run_id = run["run_id"]

    # Default include_last_run=False omits run summary
    without_run = client.post(
        "/api/graphs/technical-export",
        json={
            "name": "Without run",
            "graph": graph.model_dump(mode="json"),
            "index_id": index.id,
            "locale": "it",
        },
    )
    assert without_run.status_code == 200
    assert "## Riepilogo ultima run" not in without_run.json()["markdown"]

    # include_last_run=True (with and without explicit run_id) includes full run summary
    for explicit_run_id in (None, run_id):
        with_run = client.post(
            "/api/graphs/technical-export",
            json={
                "name": "With run",
                "graph": graph.model_dump(mode="json"),
                "index_id": index.id,
                "include_last_run": True,
                "run_id": explicit_run_id,
                "locale": "it",
            },
        )
        assert with_run.status_code == 200, with_run.text
        md = with_run.json()["markdown"]
        assert "## Riepilogo ultima run" in md
        assert run_id in md
        assert '"status": "completed"' in md
        assert "125" in md
        assert "0.00042" in md


def test_technical_export_v2_exports_all_new_configs_and_redacts_all_secrets(
    tmp_path, monkeypatch, counter
):
    from raglab.agent_models import InlineMCPConnectionRef, InlineSkillRef, InlineToolsSpec
    from raglab.agent_tools import Connection, save_connection
    from raglab.chunking import chunk_document
    from raglab.endpoint_tools import EndpointTool, save_endpoint
    from raglab.models import IndexSnapshot, digest
    from raglab.parsing import parse_bytes
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )
    from raglab.python_tools import PythonToolDefinition, save_python_tool
    from raglab.skills_store import save_skill
    from raglab.technical_export import ExportRequest, technical_document

    secret_provider_key = "sk-provider-secret-999"
    secret_header_val = "Bearer header-secret-abc"
    secret_mcp_token = "mcp-bearer-secret-42"
    secret_stdio_env_val = "stdio-secret-env-xyz"
    secret_endpoint_tok = "endpoint-bearer-777"
    secret_url_query = "url-secret-tok-123"

    store = Store(tmp_path / "ws")

    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Locale",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            api_key=secret_provider_key,
            custom_headers={"Authorization": secret_header_val, "X-Workspace": "lab"},
            capabilities=ProviderCapabilities(chat=True, embeddings=True, vision=True),
        ),
    )
    tei = save_provider(
        store,
        AIProviderProfile(
            name="TEI Late Embedder",
            kind="openai_compatible",
            base_url="http://127.0.0.1:8080/v1",
            capabilities=ProviderCapabilities(embeddings=True, rerank=True, late_chunking=True),
        ),
    )
    save_roles(
        store,
        RoleDefaults(
            generation_provider_id=ollama.id,
            generation_model="qwen2.5:14b",
            embedding_provider_id=tei.id,
            embedding_model="jinaai/jina-embeddings-v3",
            rerank_provider_id=ollama.id,
            rerank_model="llama3.2",
        ),
    )
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER_ID", tei.id)
    monkeypatch.setenv("RAG_EMBEDDING_MODEL", "jinaai/jina-embeddings-v3")
    monkeypatch.setenv("RAG_EMBEDDING_DIMENSIONS", "1024")
    monkeypatch.setenv("RAG_EMBEDDING_MAX_TOKENS", "2048")
    monkeypatch.setenv("RAG_LATE_CHUNKING_MODE", "http")

    skill_always = save_skill(
        store,
        {
            "name": "strict-citation",
            "description": "Cite every source chunk.",
            "instructions": "Always cite [S1], [S2].",
        },
    )
    skill_on_demand = save_skill(
        store,
        {
            "name": "legal-format",
            "description": "Format Italian legal memos.",
            "instructions": "Use numbered paragraphs.",
        },
    )
    py_tool = save_python_tool(
        store,
        PythonToolDefinition(
            name="calc_tax",
            description="Compute VAT amount",
            input_schema={
                "type": "object",
                "properties": {"amount": {"type": "number"}},
                "required": ["amount"],
                "additionalProperties": False,
            },
            code='def run(args: dict, context: dict):\n    return {"tax": args["amount"] * 0.22}\n',
            timeout_seconds=5,
            max_output_bytes=8192,
        ),
    )
    http_tool = save_endpoint(
        store,
        EndpointTool(
            name="erp_lookup",
            description="Lookup ERP invoice",
            url=f"https://api.example.com/erp?token={secret_url_query}&env=prod",
            token=secret_endpoint_tok,
        ),
    )
    mcp_http = save_connection(
        store,
        Connection(
            name="Docs MCP HTTP",
            transport="http",
            url=f"https://mcp.example.com/rpc?token={secret_url_query}",
            token=secret_mcp_token,
        ),
    )
    mcp_stdio = save_connection(
        store,
        Connection(
            name="Local FS MCP",
            transport="stdio",
            command="uvx",
            args=["mcp-server-filesystem", "/workspace"],
            cwd="/workspace",
            env={"FS_API_TOKEN": secret_stdio_env_val, "MODE": "ro"},
        ),
    )

    doc = parse_bytes("page.html", b"<html><body><h1>Normativa</h1><p>Testo di prova.</p></body></html>")
    doc = doc.model_copy(
        update={
            "metadata": {
                **doc.metadata,
                "source_url": f"https://docs.example.com/spec.html?api_key={secret_url_query}",
                "fetched_at": "2026-12-02T10:00:00Z",
            }
        }
    )

    chunk_cfg = ChunkConfig(
        strategy="structure",
        max_tokens=128,
        overlap=16,
        contextual_mode="structural",
        contextual_template="[Doc: {document} | {section}]",
        contextual_max_calls=25,
    )
    chunks = chunk_document(doc, chunk_cfg, counter)
    snap = IndexSnapshot(
        id=digest("idx-v2"),
        collection_id=digest("col-v2"),
        documents=(doc,),
        chunks=tuple(chunks),
        chunk_config=chunk_cfg,
        tokenizer_hash=counter.file_hash,
    )
    store.save_index(snap)
    store.activate_index(snap.id)

    graph = Graph(
        kind="query",
        result_node="agent_1",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref", parameters={"index_id": snap.id}),
            Node(id="mq", type="multi_query", parameters={"count": 2, "provider_id": ollama.id}),
            Node(
                id="ret",
                type="retrieve",
                parameters=RetrievalConfig(mode="hybrid", top_k=6).model_dump(mode="json"),
            ),
            Node(
                id="rr",
                type="rerank",
                parameters={
                    "mode": "llm_rerank",
                    "provider_id": ollama.id,
                    "model": "llama3.2",
                    "top_k": 4,
                    "score_threshold": 0.45,
                    "instruction": "Prioritizza requisiti vincolanti",
                    "text_field": "retrieval",
                    "blend_alpha": 0.75,
                },
            ),
            Node(
                id="ext_tools",
                type="tools",
                parameters={
                    "enabled": ["search"],
                    "custom_tools": [http_tool["id"]],
                },
            ),
            Node(
                id="ext_mcp",
                type="mcp_tools",
                parameters={
                    "connection_id": mcp_stdio["id"],
                    "tools_selection": "selected",
                    "allowed_tools": ["read_file"],
                    "allow_writes": False,
                },
            ),
            Node(id="merge", type="tools_merge"),
            Node(
                id="agent_1",
                type="agent",
                parameters={
                    "model": "qwen2.5:14b",
                    "provider_id": ollama.id,
                    "skills": [
                        InlineSkillRef(skill_id=skill_always["id"], mode="always_on").model_dump(),
                        InlineSkillRef(skill_id=skill_on_demand["id"], mode="on_demand").model_dump(),
                    ],
                    "inline_tools": InlineToolsSpec(
                        enabled=("search", "read_document"),
                        custom_endpoint_tools=(http_tool["id"],),
                        custom_python_tools=(py_tool["id"],),
                    ).model_dump(),
                    "inline_mcp_connections": [
                        InlineMCPConnectionRef(
                            connection_id=mcp_http["id"],
                            tools_selection="all",
                            allow_writes=True,
                        ).model_dump()
                    ],
                },
            ),
        ),
        edges=(
            Edge(source="q", source_port="query", target="mq", target_port="query"),
            Edge(source="mq", source_port="query", target="ret", target_port="query"),
            Edge(source="idx", source_port="index", target="ret", target_port="index"),
            Edge(source="q", source_port="query", target="rr", target_port="query"),
            Edge(source="ret", source_port="evidence", target="rr", target_port="evidence"),
            Edge(source="ext_tools", source_port="tools", target="merge", target_port="a"),
            Edge(source="ext_mcp", source_port="tools", target="merge", target_port="b"),
            Edge(source="merge", source_port="tools", target="agent_1", target_port="tools"),
            Edge(source="q", source_port="query", target="agent_1", target_port="query"),
            Edge(source="rr", source_port="evidence", target="agent_1", target_port="evidence"),
            Edge(source="idx", source_port="index", target="agent_1", target_port="index"),
        ),
    )

    body = ExportRequest(name="Scheda v2 Completa", graph=graph, index_id=snap.id)
    md = technical_document(body, store)

    assert "Ollama Locale" in md
    assert "TEI Late Embedder" in md
    assert "jinaai/jina-embeddings-v3" in md
    assert '"max_embedding_tokens": 2048' in md
    assert '"late_chunking_mode": "http"' in md
    assert '"contextual_mode": "structural"' in md
    assert "docs.example.com/spec.html" in md
    assert "2026-12-02T10:00:00Z" in md
    assert "Prioritizza requisiti vincolanti" in md
    assert '"mode": "llm_rerank"' in md
    assert '"score_threshold": 0.45' in md
    assert '"text_field": "retrieval"' in md
    assert '"blend_alpha": 0.75' in md
    assert "strict-citation" in md
    assert "legal-format" in md
    assert "calc_tax" in md
    assert "erp_lookup" in md
    assert "Local FS MCP" in md
    assert "Docs MCP HTTP" in md
    assert "uvx" in md
    assert "FS_API_TOKEN" in md

    for secret in (
        secret_provider_key,
        secret_header_val,
        secret_mcp_token,
        secret_stdio_env_val,
        secret_endpoint_tok,
        secret_url_query,
    ):
        assert secret not in md, f"Secret leaked in Technical Export v2: {secret}"


def test_technical_export_english_locale(tmp_path):
    store = Store(tmp_path / "en-workspace")
    client = TestClient(create_app(store.root))
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    response = client.post(
        "/api/graphs/technical-export",
        json={
            "name": "Draft Pipeline",
            "graph": graph.model_dump(mode="json"),
            "index_id": None,
            "locale": "en",
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["filename"] == "pipeline-technical-sheet.md"
    md = payload["markdown"]
    assert "# Technical Sheet — Draft Pipeline" in md
    assert "## Document goal" in md
    assert "## Execution contract" in md
    assert "## AI Profiles and used roles" in md
    assert "Rebuild this pipeline" in md


def test_technical_export_filters_to_only_used_components(tmp_path, counter):
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )

    ws = tmp_path / "filtered-ws"
    app = create_app(ws, counter=counter)
    client = TestClient(app)
    store = Store(ws)

    ollama_gen = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Active Gen",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True),
        ),
    )
    unused_embed = save_provider(
        store,
        AIProviderProfile(
            name="Unused Local Embedder",
            kind="ollama",
            base_url="http://127.0.0.1:11435/v1",
            capabilities=ProviderCapabilities(embeddings=True),
        ),
    )
    unused_rerank = save_provider(
        store,
        AIProviderProfile(
            name="Unused Reranker",
            kind="openai_compatible",
            base_url="http://127.0.0.1:9000/v1",
            capabilities=ProviderCapabilities(rerank=True),
        ),
    )
    save_roles(
        store,
        RoleDefaults(
            generation_provider_id=ollama_gen.id,
            generation_model="llama3.2",
            embedding_provider_id=unused_embed.id,
            embedding_model="nomic-embed-text",
            rerank_provider_id=unused_rerank.id,
            rerank_model="bge-reranker",
        ),
    )
    # Also save parsing defaults that shouldn't appear for a non-document graph
    client.post(
        "/api/parsing-defaults",
        json={"config": ParseConfig(table_strategy="json").model_dump(), "max_calls": 5, "max_tokens": 20000},
    )

    graph = Graph(
        kind="query",
        result_node="generate",
        nodes=(
            Node(id="query", type="query"),
            Node(id="generate", type="generate", parameters={"prompt": "Answer directly."}),
            Node(id="unused_ret", type="retrieve"),
        ),
        edges=(Edge(source="query", source_port="query", target="generate", target_port="query"),),
    )
    res = client.post(
        "/api/graphs/technical-export",
        json={"name": "Direct Filtered", "graph": graph.model_dump(mode="json")},
    )
    assert res.status_code == 200, res.text
    md = res.json()["markdown"]
    assert "Ollama Active Gen" in md
    assert "Unused Local Embedder" not in md
    assert "Unused Reranker" not in md
    assert "## Documents and index versions" not in md
    assert "## GraphRAG Configuration" not in md
    assert '"table_strategy": "json"' not in md
    assert '"embedding"' not in md.split("## Graph to rebuild")[0]
    assert "### unused_ret —" not in md
    assert "Self-RAG requires an index" not in md
    assert "Agentic Loop repeats" not in md
    assert "### query —" in md
    assert "### generate —" in md
    assert "## Graph to rebuild" in md
    assert "Verify both router branches" not in md
    assert "Preserve chunk provenance" not in md


def test_technical_export_local_only_parse_report_omits_vision_role(tmp_path, lab):
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )

    index, _, counter, _ = lab
    local_doc = index.documents[0].model_copy(
        update={
            "name": "local_layout.pdf",
            "format": "pdf",
            "parse_report": {
                "version": "pdf-v2",
                "complete": True,
                "config": ParseConfig(mode="layout", ocr="off", image_strategy="skip").model_dump(),
            },
        }
    )
    local_index = index.model_copy(update={"id": "b" * 64, "documents": (local_doc, *index.documents[1:])})

    ws = tmp_path / "local-parse-ws"
    client = TestClient(create_app(ws, counter=counter))
    store = Store(ws)
    store.save_index(local_index)
    store.activate_index(local_index.id)

    ollama_gen = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Gen",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True),
        ),
    )
    unused_vision = save_provider(
        store,
        AIProviderProfile(
            name="Unused Vision",
            kind="openai_compatible",
            base_url="http://127.0.0.1:9001/v1",
            capabilities=ProviderCapabilities(vision=True),
        ),
    )
    save_roles(
        store,
        RoleDefaults(
            generation_provider_id=ollama_gen.id,
            generation_model="llama3.2",
            vision_provider_id=unused_vision.id,
            vision_model="openai/gpt-4o",
        ),
    )

    graph = Graph(
        kind="query",
        result_node="gen",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref", parameters={"index_id": local_index.id}),
            Node(id="ret", type="retrieve", parameters={"mode": "bm25"}),
            Node(id="ctx", type="context"),
            Node(id="gen", type="generate"),
        ),
        edges=(
            Edge(source="q", source_port="query", target="ret", target_port="query"),
            Edge(source="idx", source_port="index", target="ret", target_port="index"),
            Edge(source="ret", source_port="evidence", target="ctx", target_port="evidence"),
            Edge(source="ctx", source_port="context", target="gen", target_port="context"),
            Edge(source="q", source_port="query", target="gen", target_port="query"),
        ),
    )
    res = client.post(
        "/api/graphs/technical-export",
        json={"name": "Local PDF", "graph": graph.model_dump(mode="json"), "index_id": local_index.id},
    )
    assert res.status_code == 200, res.text
    md = res.json()["markdown"]
    assert "Unused Vision" not in md
    assert '"vision_model"' not in md.split("## Graph to rebuild")[0]
    assert "Preserve chunk provenance" in md
    assert "Verify both router branches" not in md

