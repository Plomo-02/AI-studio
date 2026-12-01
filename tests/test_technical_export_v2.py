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
from raglab.platform import create_app as platform_app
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
        json={"name": "Pipeline bozza", "graph": graph.model_dump(mode="json"), "index_id": None},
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
            Node(id="ctx", type="context"),
            Node(id="gen", type="generate"),
        ),
        edges=(
            Edge(source="q", source_port="query", target="ret", target_port="query"),
            Edge(source="idx", source_port="index", target="ret", target_port="index"),
            Edge(source="ret", source_port="evidence", target="ctx", target_port="evidence"),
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

    # Configure account with custom vision_model and parsing_defaults via platform app
    app = platform_app(
        tmp_path / "platform",
        workspace_factory=lambda root, tokens: create_app(root, counter=counter),
    )
    client = TestClient(app)
    assert (
        client.post(
            "/api/auth/register",
            json={"username": "exporter", "password": "local-test-password", "claim_existing": True},
        ).status_code
        == 200
    )
    settings_payload = client.get("/api/account").json()["settings"]
    settings_payload["vision_model"] = "openai/gpt-4o-mini"
    settings_payload["parsing"]["config"]["table_strategy"] = "key_value"
    assert (
        client.post("/api/account/settings", json={"settings": settings_payload}).status_code == 200
    )

    # Populate parsed_index, kg and vectors into the owner's workspace (tmp_path / "platform")
    owner_store = Store(tmp_path / "platform")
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
    for missing_id in (missing_mcp, missing_decision, missing_laya, missing_tool):
        assert missing_id in md
    assert "escluso" in md.lower()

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
        json={"name": "Without run", "graph": graph.model_dump(mode="json"), "index_id": index.id},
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
            },
        )
        assert with_run.status_code == 200, with_run.text
        md = with_run.json()["markdown"]
        assert "## Riepilogo ultima run" in md
        assert run_id in md
        assert '"status": "completed"' in md
        assert "125" in md
        assert "0.00042" in md
