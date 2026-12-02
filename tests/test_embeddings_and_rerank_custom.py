from __future__ import annotations

import json

import httpx
import pytest

from raglab.embeddings import EmbeddingConfig, OpenRouterEmbedder, prepare_vectors
from raglab.models import Chunk, ChunkConfig, Document, Hit, RetrievalConfig, SourceRange, TextUnit
from raglab.retrieval import retrieve


def test_embedding_config_supports_local_models_and_isolates_cache_keys():
    legacy = EmbeddingConfig()
    assert legacy.dimensions == 4096
    assert legacy.max_embedding_tokens == 512
    assert legacy.provider_id is None
    assert legacy.base_url is None

    # Default E5/Qwen3 config preserves exact legacy semantic hash stability
    explicit_legacy = EmbeddingConfig(
        model="qwen/qwen3-embedding-8b",
        provider="deepinfra/us",
        dimensions=4096,
        max_embedding_tokens=512,
    )
    assert legacy.semantic_hash() == explicit_legacy.semantic_hash()

    local_cfg = EmbeddingConfig(
        model="nomic-embed-text",
        provider="",
        provider_id="ollama-local",
        base_url="http://127.0.0.1:11434/v1",
        query_template="{}",
        max_embedding_tokens=2048,
    )
    assert local_cfg.dimensions is None
    assert local_cfg.max_embedding_tokens == 2048

    # Cache keys must be isolated across provider_id, base_url, model, dimensions, max_embedding_tokens
    hashes = {
        local_cfg.semantic_hash(),
        local_cfg.model_copy(update={"provider_id": "ollama-2"}).semantic_hash(),
        local_cfg.model_copy(update={"base_url": "http://127.0.0.1:8000/v1"}).semantic_hash(),
        local_cfg.model_copy(update={"model": "mxbai-embed-large"}).semantic_hash(),
        local_cfg.model_copy(update={"dimensions": 768}).semantic_hash(),
        local_cfg.model_copy(update={"max_embedding_tokens": 8192}).semantic_hash(),
    }
    assert len(hashes) == 6


def test_adaptive_local_embedder_auto_detects_dimensions_isolates_cache_and_records_local_zero_cost(
    lab, monkeypatch
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    index, store, _, _ = lab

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
            name="Ollama Embeddings",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=False, embeddings=True),
        ),
    )
    save_roles(store, RoleDefaults(embedding_provider_id=ollama.id, embedding_model="nomic-embed-text"))

    requests_seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests_seen.append((str(request.url), body))
        assert "provider" not in body
        assert body["model"] == "nomic-embed-text"
        inputs = body["input"]
        data = []
        for idx, text in enumerate(inputs):
            vec = [1.0, 0.5, 0.25] if "HTTPException" in text else [0.25, 1.0, 0.5]
            data.append({"index": idx, "embedding": vec})
        return httpx.Response(
            200,
            json={"model": "nomic-embed-text", "data": data, "usage": {"prompt_tokens": 12}},
        )

    transport = httpx.MockTransport(respond)
    embedder = OpenRouterEmbedder(store=store, transport=transport)
    assert embedder.config.provider_id == ollama.id
    assert embedder.config.model == "nomic-embed-text"
    assert embedder.config.dimensions is None

    manifest = prepare_vectors(index, store, embedder)
    assert manifest["dimensions"] == 3
    assert embedder.config.dimensions == 3
    assert manifest["reused"] is False
    assert requests_seen[0][0] == "http://127.0.0.1:11434/v1/embeddings"

    # Re-resolving from store hydrates detected dimensions & reuses vector index cache
    fresh_embedder = OpenRouterEmbedder(store=store, transport=transport)
    assert fresh_embedder.config.dimensions == 3
    reused = prepare_vectors(index, store, fresh_embedder)
    assert reused["reused"] is True
    assert reused["id"] == manifest["id"]

    # Query vector uses local profile, returns normalized 3D vector and $0.00 local cost
    hits, metadata = retrieve(
        index,
        store,
        "HTTPException",
        RetrievalConfig(mode="dense", top_k=2),
        embedder=fresh_embedder,
    )
    assert len(hits) == 2
    assert metadata["embedding"]["cost"] == 0.0
    assert metadata["embedding"]["cost_source"] == "local"
    assert metadata["embedding"]["cost_note"] == "Locale ($0.00)"


def test_chunking_and_splitters_respect_custom_max_embedding_tokens_beyond_512(tmp_path, counter):
    from raglab.chunking import chunk_document
    from raglab.embeddings import resolve_embedding_config
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )
    from raglab.splitters import fits, recursive
    from raglab.storage import Store

    # ~700 space-separated tokens
    long_text = " ".join(f"tok{i}" for i in range(700))
    doc = Document(
        id="doc-long",
        name="long.md",
        raw_hash="a" * 64,
        canonical_hash="b" * 64,
        parser="test",
        format="markdown",
        text=long_text,
        units=(TextUnit(start=0, end=len(long_text), section="Main"),),
    )

    # Profile with 2048 context_length propagates max_embedding_tokens=2048
    store = Store(tmp_path / "ws")
    profile = save_provider(
        store,
        AIProviderProfile(
            name="Long Context Embedder",
            kind="openai_compatible",
            base_url="http://127.0.0.1:8000/v1",
            capabilities=ProviderCapabilities(chat=False, embeddings=True),
            models_cache=[
                {
                    "id": "bge-m3-long",
                    "name": "bge-m3-long",
                    "capabilities": {"chat": False, "embeddings": True},
                    "context_length": 2048,
                    "dimensions": 1024,
                }
            ],
        ),
    )
    save_roles(store, RoleDefaults(embedding_provider_id=profile.id, embedding_model="bge-m3-long"))
    resolved = resolve_embedding_config(store)
    assert resolved.max_embedding_tokens == 2048
    assert resolved.dimensions == 1024

    # Splitter functions accept max_embedding_tokens > 512
    assert fits(long_text, (0, len(long_text)), counter, limit=1000, max_embedding_tokens=2048) is True
    assert fits(long_text, (0, len(long_text)), counter, limit=1000, max_embedding_tokens=512) is False
    spans_2048 = recursive(long_text, (0, len(long_text)), counter, limit=1000, max_embedding_tokens=2048)
    assert len(spans_2048) == 1

    # chunk_document splits > 512 when embedder / max_embedding_tokens permits
    embedder = OpenRouterEmbedder(resolved, store=store)
    long_cfg = ChunkConfig.model_construct(
        strategy="tokens",
        max_tokens=1000,
        overlap=0,
        tokenizer_revision=ChunkConfig().tokenizer_revision,
    )
    chunks_long = chunk_document(doc, long_cfg, counter, embedder=embedder)
    assert len(chunks_long) == 1
    assert chunks_long[0].embedding_input_tokens > 512

    # And caps tightly below 512 when max_embedding_tokens=128
    capped_cfg = ChunkConfig(strategy="recursive", max_tokens=384, overlap=0)
    chunks_capped = chunk_document(doc, capped_cfg, counter, max_embedding_tokens=128)
    assert len(chunks_capped) > 4
    assert all(c.embedding_input_tokens <= 128 for c in chunks_capped)


def _sample_hits() -> list[Hit]:
    c0 = Chunk(
        id="c0",
        source=SourceRange(document_id="d1", start=0, end=20),
        text="Canonical alpha text",
        token_count=3,
        embedding_input_tokens=6,
        metadata={"retrieval_text": "Context header: alpha keyword match"},
    )
    c1 = Chunk(
        id="c1",
        source=SourceRange(document_id="d1", start=20, end=40),
        text="Canonical beta text",
        token_count=3,
        embedding_input_tokens=6,
        metadata={"retrieval_text": "Context header: beta exact detail"},
    )
    c2 = Chunk(
        id="c2",
        source=SourceRange(document_id="d1", start=40, end=60),
        text="Canonical gamma text",
        token_count=3,
        embedding_input_tokens=6,
    )
    return [
        Hit(chunk=c0, score=0.9),
        Hit(chunk=c1, score=0.2),
        Hit(chunk=c2, score=0.5),
    ]


def test_api_rerank_custom_provider_instruction_text_field_threshold_and_blend(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from raglab.pipeline_models import RerankConfig
    from raglab.providers import AIProviderProfile, ProviderCapabilities, save_provider
    from raglab.reranking import OpenRouterReranker
    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    vllm = save_provider(
        store,
        AIProviderProfile(
            name="vLLM Reranker",
            kind="openai_compatible",
            base_url="http://127.0.0.1:8000/v1",
            rerank_path="/rerank",
            capabilities=ProviderCapabilities(chat=False, rerank=True),
        ),
    )
    seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((str(request.url), body))
        assert "provider" not in body
        assert body["instruction"] == "Prefer exact beta details"
        assert body["documents"][0] == "Context header: alpha keyword match"
        assert body["documents"][1] == "Context header: beta exact detail"
        assert body["documents"][2] == "Canonical gamma text"
        return httpx.Response(
            200,
            json={
                "model": "bge-reranker-v2-m3",
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.6},
                    {"index": 2, "relevance_score": 0.3},
                ],
                "usage": {"total_tokens": 25},
            },
        )

    reranker = OpenRouterReranker(store=store, transport=httpx.MockTransport(respond))
    cfg = RerankConfig(
        mode="api_rerank",
        provider_id=vllm.id,
        model="bge-reranker-v2-m3",
        top_k=3,
        score_threshold=0.5,
        instruction="Prefer exact beta details",
        text_field="retrieval",
        blend_alpha=0.5,
    )
    ranked, diagnostics = reranker.rank("What is beta?", _sample_hits(), cfg)
    assert seen[0][0] == "http://127.0.0.1:8000/v1/rerank"
    # c2 (0.3) filtered out by score_threshold=0.5
    # c0: 0.5*0.6 + 0.5*0.9 = 0.75; c1: 0.5*0.9 + 0.5*0.2 = 0.55
    assert [h.chunk.id for h in ranked] == ["c0", "c1"]
    assert ranked[0].score == pytest.approx(0.75)
    assert ranked[1].score == pytest.approx(0.55)
    assert ranked[0].components["rerank"] == pytest.approx(0.6)
    assert ranked[0].components["input_score"] == pytest.approx(0.9)
    assert diagnostics["cost"] == 0.0
    assert diagnostics["cost_source"] == "local"


def test_llm_rerank_with_local_ollama_strict_json_validation_and_zero_cost(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    from raglab.generation import GenerationError
    from raglab.pipeline_models import RerankConfig
    from raglab.providers import AIProviderProfile, ProviderCapabilities, save_provider
    from raglab.reranking import OpenRouterReranker
    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Chat",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, rerank=False),
        ),
    )

    def respond_valid(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert str(request.url) == "http://127.0.0.1:11434/v1/chat/completions"
        assert "provider" not in body
        assert "Prefer recent" in json.dumps(body)
        return httpx.Response(
            200,
            json={
                "model": "llama3.2",
                "usage": {"prompt_tokens": 30, "completion_tokens": 15, "total_tokens": 45},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {"index": 2, "score": 0.92},
                                        {"index": 0, "score": 0.41},
                                        {"index": 1, "score": 0.85},
                                    ]
                                }
                            )
                        },
                    }
                ],
            },
        )

    reranker = OpenRouterReranker(store=store, transport=httpx.MockTransport(respond_valid))
    cfg = RerankConfig(
        mode="llm_rerank",
        provider_id=ollama.id,
        model="llama3.2",
        top_k=2,
        instruction="Prefer recent",
    )
    ranked, diagnostics = reranker.rank("question", _sample_hits(), cfg)
    assert [h.chunk.id for h in ranked] == ["c2", "c1"]
    assert ranked[0].score == pytest.approx(0.92)
    assert diagnostics["cost"] == 0.0
    assert diagnostics["cost_source"] == "local"
    assert diagnostics["cost_note"] == "Locale ($0.00)"

    # Also supports {"ranking": [...]} schema and rejects duplicate/out-of-range/bad-score JSON
    for bad_payload in (
        {"results": [{"index": 0, "score": 0.8}, {"index": 0, "score": 0.7}]},
        {"results": [{"index": 99, "score": 0.8}]},
        {"results": [{"index": 0, "score": 1.5}]},
        {"results": [{"index": True, "score": 0.5}]},
        {"unexpected": []},
    ):
        bad_reranker = OpenRouterReranker(
            store=store,
            transport=httpx.MockTransport(
                lambda req, p=bad_payload: httpx.Response(
                    200,
                    json={
                        "model": "llama3.2",
                        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(p)}}],
                    },
                )
            ),
        )
        with pytest.raises(GenerationError):
            bad_reranker.rank("question", _sample_hits(), cfg)

    # ranking schema works
    ranking_reranker = OpenRouterReranker(
        store=store,
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "model": "llama3.2",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": json.dumps({"ranking": [{"index": 1, "score": 0.95}]})
                            },
                        }
                    ],
                },
            )
        ),
    )
    ranked_alt, _ = ranking_reranker.rank("question", _sample_hits(), cfg)
    assert [h.chunk.id for h in ranked_alt] == ["c1"]


def test_cross_encoder_local_raises_clear_placeholder_error():
    from raglab.generation import ConfigurationError
    from raglab.pipeline_models import RerankConfig
    from raglab.reranking import OpenRouterReranker

    with pytest.raises(ConfigurationError, match="local-ml|llm_rerank|mmr"):
        OpenRouterReranker().rank(
            "q", _sample_hits(), RerankConfig(mode="cross_encoder_local", model="bge-reranker")
        )


def test_flowgraph_validation_checks_rerank_profile_capability_and_suggests_alternatives(lab):
    index, store, counter, retrieval = lab
    from fastapi.testclient import TestClient

    from raglab.api import create_app
    from raglab.graph_studio import execution_plan
    from raglab.graphs import Edge, Node, default_graphs
    from raglab.providers import AIProviderProfile, ProviderCapabilities, save_provider
    from raglab.service import query

    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Chat Only",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, embeddings=False, rerank=False),
        ),
    )

    base = default_graphs(index.chunk_config, retrieval)[1]
    edges = tuple(e for e in base.edges if not (e.source == "retrieve" and e.target == "context")) + (
        Edge(source="retrieve", source_port="evidence", target="rerank", target_port="evidence"),
        Edge(source="query", source_port="query", target="rerank", target_port="query"),
        Edge(source="rerank", source_port="evidence", target="context", target_port="evidence"),
    )
    bad_graph = base.model_copy(
        update={
            "nodes": (
                *base.nodes,
                Node(
                    id="rerank",
                    type="rerank",
                    parameters={"mode": "api_rerank", "provider_id": ollama.id, "model": "bge-reranker"},
                ),
            ),
            "edges": edges,
        }
    )

    plan = execution_plan(bad_graph, index, store, EmbeddingConfig(), generate=False, allow_invalid=True)
    assert plan["can_run"] is False
    assert any("llm_rerank" in w and "mmr" in w for w in plan["warnings"])

    client = TestClient(create_app(store.root, counter=counter))
    resp = client.post(
        "/api/graphs/validate",
        json={"graph": bad_graph.model_dump(mode="json"), "generate": False},
    )
    assert resp.status_code == 200
    assert resp.json()["can_run"] is False
    assert any("llm_rerank" in w and "mmr" in w for w in resp.json()["warnings"])

    report = query("HTTPException", index, store, counter, retrieval, graph=bad_graph, generate=False)
    assert report["status"] == "blocked_configuration"
    assert "llm_rerank" in (report.get("error") or "")
    assert "mmr" in (report.get("error") or "")

    # Switching to llm_rerank makes the chat-capable profile valid
    ok_graph = bad_graph.model_copy(
        update={
            "nodes": tuple(
                n.model_copy(
                    update={
                        "parameters": {
                            "mode": "llm_rerank",
                            "provider_id": ollama.id,
                            "model": "llama3.2",
                        }
                    }
                )
                if n.id == "rerank"
                else n
                for n in bad_graph.nodes
            )
        }
    )
    ok_plan = execution_plan(ok_graph, index, store, EmbeddingConfig(), generate=False, allow_invalid=True)
    assert ok_plan["can_run"] is True
    assert not any("non supporta" in w for w in ok_plan["warnings"])


def test_end_to_end_local_ollama_embeddings_and_llm_rerank_zero_cost(lab, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    index, store, counter, _ = lab
    from raglab.graphs import Edge, Node, default_graphs
    from raglab.metrics import run_metrics
    from raglab.providers import (
        AIProviderProfile,
        ProviderCapabilities,
        RoleDefaults,
        save_provider,
        save_roles,
    )
    from raglab.service import query

    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Full Local",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, embeddings=True, rerank=False),
        ),
    )
    save_roles(
        store,
        RoleDefaults(
            generation_provider_id=ollama.id,
            generation_model="llama3.2",
            embedding_provider_id=ollama.id,
            embedding_model="nomic-embed-text",
        ),
    )

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content)
        assert "provider" not in body
        if url.endswith("/embeddings"):
            inputs = body["input"]
            data = [
                {
                    "index": idx,
                    "embedding": [1.0, 0.2, 0.1] if "HTTPException" in t else [0.1, 1.0, 0.2],
                }
                for idx, t in enumerate(inputs)
            ]
            return httpx.Response(
                200,
                json={"model": "nomic-embed-text", "data": data, "usage": {"prompt_tokens": 10}},
            )
        payload_text = json.dumps(body)
        if "precision passage reranker" in payload_text:
            candidates = json.loads(body["messages"][1]["content"])["candidates"]
            results = [
                {"index": item["index"], "score": 0.95 if "HTTPException" in item["text"] else 0.3}
                for item in candidates
            ]
            content = json.dumps({"results": results})
        else:
            content = json.dumps(
                {"answer": "Usa HTTPException [S1].", "abstained": False, "citations": ["S1"]}
            )
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
            },
        )

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)

    embedder = OpenRouterEmbedder(store=store)
    prepare_vectors(index, store, embedder)

    dense_retrieval = RetrievalConfig(mode="dense", top_k=3)
    base = default_graphs(index.chunk_config, dense_retrieval)[1]
    edges = tuple(e for e in base.edges if not (e.source == "retrieve" and e.target == "context")) + (
        Edge(source="retrieve", source_port="evidence", target="rerank", target_port="evidence"),
        Edge(source="query", source_port="query", target="rerank", target_port="query"),
        Edge(source="rerank", source_port="evidence", target="context", target_port="evidence"),
    )
    graph = base.model_copy(
        update={
            "nodes": (
                *base.nodes,
                Node(
                    id="rerank",
                    type="rerank",
                    parameters={
                        "mode": "llm_rerank",
                        "provider_id": ollama.id,
                        "model": "llama3.2",
                        "top_k": 2,
                    },
                ),
            ),
            "edges": edges,
        }
    )

    report = query(
        "How do I raise HTTPException?",
        index,
        store,
        counter,
        dense_retrieval,
        graph=graph,
        generate=True,
    )
    assert report["status"] == "completed", report.get("error")
    assert report["retrieval"]["score_type"] == "rerank"
    assert report["pipeline"]["cost_reported_usd"] == 0.0
    assert report["pipeline"]["cost_partial"] is False
    assert report["pipeline"]["has_unknown_cost"] is False
    assert report["pipeline"]["cost_source"] == "local"
    assert report["pipeline"]["cost_note"] == "Locale ($0.00)"
    metrics = run_metrics(report, index)
    assert metrics["query_cost_usd"] == 0.0
    assert metrics["cost_partial"] is False
    assert metrics["cost_source"] == "local"
    assert metrics["cost_note"] == "Locale ($0.00)"


def test_composable_graph_validates_rerank_capability_and_executes_llm_rerank(lab, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    index, store, counter, retrieval = lab
    from raglab.composable import execution_plan as composable_plan
    from raglab.graphs import Edge, Graph, Node
    from raglab.providers import AIProviderProfile, ProviderCapabilities, save_provider
    from raglab.service import query

    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Composable",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, embeddings=False, rerank=False),
        ),
    )

    def make_graph(mode: str, model: str) -> Graph:
        return Graph(
            kind="query",
            result_node="gen",
            nodes=(
                Node(id="q", type="query"),
                Node(id="idx", type="index_ref"),
                Node(id="ret", type="retrieve", parameters={"mode": "bm25", "top_k": 3}),
                Node(id="em", type="evidence_merge", parameters={"top_k": 2}),
                Node(
                    id="rr",
                    type="rerank",
                    parameters={"mode": mode, "provider_id": ollama.id, "model": model, "top_k": 2},
                ),
                Node(id="ctx", type="context", parameters={"context_tokens": 1200}),
                Node(id="gen", type="generate"),
            ),
            edges=(
                Edge(source="q", source_port="query", target="ret", target_port="query"),
                Edge(source="idx", source_port="index", target="ret", target_port="index"),
                Edge(source="ret", source_port="evidence", target="em", target_port="a"),
                Edge(source="em", source_port="evidence", target="rr", target_port="evidence"),
                Edge(source="q", source_port="query", target="rr", target_port="query"),
                Edge(source="rr", source_port="evidence", target="ctx", target_port="evidence"),
                Edge(source="ctx", source_port="context", target="gen", target_port="context"),
                Edge(source="q", source_port="query", target="gen", target_port="query"),
            ),
        )

    bad = make_graph("api_rerank", "bge-reranker")
    bad_plan = composable_plan(bad, index, store, EmbeddingConfig(), generate=False, allow_invalid=True)
    assert bad_plan["can_run"] is False
    assert any("llm_rerank" in w and "mmr" in w for w in bad_plan["warnings"])

    good = make_graph("llm_rerank", "llama3.2")
    good_plan = composable_plan(good, index, store, EmbeddingConfig(), generate=False, allow_invalid=True)
    assert good_plan["can_run"] is True

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        candidates = json.loads(body["messages"][1]["content"])["candidates"]
        return httpx.Response(
            200,
            json={
                "model": "llama3.2",
                "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "results": [
                                        {"index": item["index"], "score": 0.9 - idx * 0.2}
                                        for idx, item in enumerate(candidates)
                                    ]
                                }
                            )
                        },
                    }
                ],
            },
        )

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)
    report = query("HTTPException", index, store, counter, retrieval, graph=good, generate=False)
    assert report["status"] == "retrieval_only", report.get("error")
    assert report["pipeline"]["cost_reported_usd"] == 0.0
    assert report["pipeline"]["cost_partial"] is False
    assert report["pipeline"]["cost_source"] == "local"

