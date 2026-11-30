import json

import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from raglab.embeddings import (
    EmbeddingConfig,
    OpenRouterEmbedder,
    indexing_plan,
    normalized,
    prepare_vectors,
    query_vector,
)
from raglab.generation import ConfigurationError, GenerationError
from raglab.models import RetrievalConfig
from raglab.retrieval import BM25, dense_search, reciprocal_rank_fusion, retrieve


class TestOnlyEmbedder:
    __test__ = False

    def __init__(self, config=None):
        self.config = config or EmbeddingConfig(dimensions=4)
        self.calls = []

    def embed(self, texts):
        self.calls.append(texts)
        result = []
        for text in texts:
            result.append(
                [
                    float("HTTPException" in text or "eccezion" in text),
                    float("background" in text.lower()),
                    0.1,
                    0.1,
                ]
            )
        return normalized(np.array(result)), {
            "requests_attempted": 1,
            "cost": 0.0001,
            "usage": {"prompt_tokens": 50},
        }


def test_embedding_http_contract_order_normalization_and_usage():
    def respond(request):
        assert str(request.url) == "https://openrouter.ai/api/v1/embeddings"
        payload = json.loads(request.content)
        assert payload["encoding_format"] == "float"
        assert payload["provider"] == {"only": ["deepinfra/us"], "allow_fallbacks": False}
        return httpx.Response(
            200,
            json={
                "model": "Qwen/Qwen3-Embedding-8B",
                "data": [{"index": 1, "embedding": [0, 3, 0, 0]}, {"index": 0, "embedding": [2, 0, 0, 0]}],
                "usage": {"prompt_tokens": 5, "cost": 0.000001},
            },
        )

    embedder = OpenRouterEmbedder(
        EmbeddingConfig(dimensions=4),
        api_key=SecretStr("test-secret"),
        transport=httpx.MockTransport(respond),
    )
    vectors, diagnostic = embedder.embed(["one", "two"])
    np.testing.assert_allclose(vectors, [[1, 0, 0, 0], [0, 1, 0, 0]])
    assert diagnostic["cost"] == 0.000001
    assert "test-secret" not in json.dumps(diagnostic)


@pytest.mark.parametrize(
    "items",
    [
        [{"index": 0, "embedding": [0, 0, 0, 0]}],
        [{"index": 1, "embedding": [1, 0, 0, 0]}],
        [{"index": 0, "embedding": [1, 0]}],
        [{"index": 0, "embedding": [1, 0, 0, 0]}, {"index": 0, "embedding": [1, 0, 0, 0]}],
    ],
)
def test_invalid_embedding_response_keeps_reported_cost(items):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"data": items, "usage": {"cost": 0.0001}})
    )
    embedder = OpenRouterEmbedder(
        EmbeddingConfig(dimensions=4), api_key=SecretStr("test-only-key"), transport=transport
    )
    with pytest.raises(GenerationError) as error:
        embedder.embed(["one"])
    assert error.value.diagnostics["cost"] == 0.0001


def test_dense_ranking_cosine_filters_and_negative_scores(lab):
    index, _, _, _ = lab
    chunks = (index.chunks[0], index.chunks[-1])
    matrix = np.array([[1.0, 0], [-1.0, 0]], dtype=np.float32)
    hits = dense_search(chunks, matrix, np.array([1.0, 0]), RetrievalConfig(mode="dense"))
    assert [h.score for h in hits] == [1, -1]
    assert hits[0].components["cosine"] == 1
    filtered = dense_search(
        chunks,
        matrix,
        np.array([1.0, 0]),
        RetrievalConfig(mode="dense", filters={"name": chunks[-1].metadata["name"]}),
    )
    assert len(filtered) == 1 and filtered[0].score == -1
    with pytest.raises(ValueError, match="normalizzati"):
        dense_search(chunks, matrix * 2, np.array([1.0, 0]), RetrievalConfig())


def test_rrf_combines_ranks_and_is_independent_of_raw_score_scale(lab):
    index, _, _, config = lab
    hits = BM25(index.chunks).search("HTTPException background", config)
    assert len(hits) >= 2
    first, second = hits[0], hits[1]
    fused = reciprocal_rank_fusion([first, second], [second, first], top_k=2)
    assert all(h.score == pytest.approx(1 / 61 + 1 / 62) for h in fused)
    scaled = reciprocal_rank_fusion(
        [first.model_copy(update={"score": 1000000}), second], [second, first], top_k=2
    )
    assert [h.chunk.id for h in scaled] == [h.chunk.id for h in fused]
    assert scaled[0].score == fused[0].score
    assert all("bm25_rank" in h.components and "cosine_rank" in h.components for h in fused)


def test_embedding_index_and_query_cache_are_reused_across_search_modes(lab):
    index, store, _, _ = lab
    embedder = TestOnlyEmbedder()
    assert indexing_plan(index, store, embedder.config)["missing_chunks"] == len(index.chunks)
    first = prepare_vectors(index, store, embedder)
    count = len(embedder.calls)
    assert prepare_vectors(index, store, embedder)["reused"]
    assert len(embedder.calls) == count
    vector, diagnostic = query_vector("eccezioni", store, embedder)
    assert len(vector) == 4 and not diagnostic.get("cache_hit", False)
    dense, data = retrieve(index, store, "eccezioni", RetrievalConfig(mode="dense"), embedder)
    assert dense[0].chunk.metadata["name"] == "errors.md"
    assert data["embedding"]["cache_hit"]
    assert data["embedding"]["cost"] == 0
    fused, metadata = retrieve(index, store, "eccezioni", RetrievalConfig(mode="hybrid"), embedder)
    assert fused and metadata["score_type"] == "rrf"
    assert metadata["vector_index_id"] == first["id"]
    assert len(embedder.calls) == count + 1


def test_missing_or_changed_vector_index_never_falls_back_to_bm25(lab):
    index, store, _, _ = lab
    embedder = TestOnlyEmbedder()
    with pytest.raises(ConfigurationError, match="non pronto"):
        retrieve(index, store, "HTTPException", RetrievalConfig(mode="dense"), embedder)
    assert not embedder.calls
    prepare_vectors(index, store, embedder)
    changed = TestOnlyEmbedder(embedder.config.model_copy(update={"cache_revision": "new-version"}))
    with pytest.raises(ConfigurationError):
        retrieve(index, store, "HTTPException", RetrievalConfig(mode="hybrid"), changed)
    assert not changed.calls


def test_index_budget_is_checked_before_any_http(lab):
    index, store, _, _ = lab
    embedder = TestOnlyEmbedder(EmbeddingConfig(dimensions=4, batch_size=1, max_index_calls=1))
    with pytest.raises(ValueError, match="budget"):
        prepare_vectors(index, store, embedder)
    assert not embedder.calls


def test_api_semantic_modes_and_index_preparation(web_lab):
    from fastapi.testclient import TestClient

    from raglab.api import create_app

    _, store, counter, questions, _ = web_lab
    embedder = TestOnlyEmbedder()
    client = TestClient(create_app(store.root, questions_path=questions, counter=counter, embedder=embedder))
    assert not client.get("/api/status").json()["semantic"]["ready"]
    assert client.post("/api/semantic-index").json()["ready"]
    assert client.get("/api/status").json()["semantic"]["ready"]
    for mode in ("bm25", "dense", "hybrid"):
        run = client.post(
            "/api/query", json={"question": "HTTPException", "generate": False, "mode": mode}
        ).json()
        assert run["status"] == "retrieval_only"
        assert run["retrieval"]["mode"] == mode
    assert (
        client.post(
            "/api/query", json={"question": "q", "mode": "hybrid", "candidate_k": 1, "top_k": 5}
        ).status_code
        == 422
    )
