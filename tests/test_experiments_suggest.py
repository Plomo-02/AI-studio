import numpy as np
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.chunking_service import chunk_job
from raglab.datasets import DatasetRequest, Item
from raglab.datasets import save as save_dataset
from raglab.embeddings import EmbeddingConfig, prepare_vectors
from raglab.graphs import Edge, Graph, Node
from raglab.models import ChunkConfig


class _DummyEmbedder:
    def __init__(self):
        self.config = EmbeddingConfig(
            provider_id="ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="nomic-embed-text",
            dimensions=4,
        )

    def embed(self, texts, **kwargs):
        vecs = np.ones((len(texts), 4), dtype=np.float32)
        return vecs, {"requests_attempted": 1, "cost": 0.0, "usage": {}}


def _bm25_graph_with_rerank():
    return Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 5}),
            Node(id="rerank", type="rerank", parameters={"mode": "llm_rerank", "top_k": 3}),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="rerank", target_port="evidence"),
            Edge(source="query", source_port="query", target="rerank", target_port="query"),
            Edge(source="rerank", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    )


def _hybrid_mmr_graph():
    return Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters={"mode": "hybrid", "top_k": 5}),
            Node(id="mmr", type="mmr", parameters={"top_k": 5, "lambda_mult": 0.7}),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="mmr", target_port="evidence"),
            Edge(source="mmr", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    )


def _make_dataset(lab):
    index, store, _, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    return save_dataset(
        store,
        DatasetRequest(
            name="Suggest DS",
            index_id=index.id,
            questions=[
                Item(
                    id="q-1",
                    question="HTTPException",
                    expected_answer="Raise HTTPException.",
                    split="dev",
                    sources=[{"document_name": doc.name, "quote": quote}],
                )
            ],
        ),
    )


def test_suggest_presets_for_bm25_flowgraph_and_plan_validity(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab)
    graph = _bm25_graph_with_rerank()
    app = create_app(store.root, counter=counter, embedder=_DummyEmbedder())
    client = TestClient(app)

    fast = client.post(
        "/api/experiments/suggest",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "preset": "fast"},
    )
    assert fast.status_code == 200, fast.text
    fast_body = fast.json()
    assert fast_body["preset"] == "fast"
    assert fast_body["is_pure_bm25"] is True
    assert fast_body["limits"]["max_variants"] == 12
    assert fast_body["structural_toggles"] == []
    assert len(fast_body["axes"]) >= 1

    balanced = client.post(
        "/api/experiments/suggest",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "preset": "balanced"},
    ).json()
    assert balanced["limits"]["max_variants"] == 36
    assert balanced["limits"]["stage2_top_k"] == 5
    assert any(t["node_id"] == "rerank" for t in balanced["structural_toggles"])
    assert any(a["field"].startswith("chunking.") for a in balanced["axes"])

    thorough = client.post(
        "/api/experiments/suggest",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "preset": "thorough"},
    ).json()
    assert thorough["limits"]["max_variants"] == 96
    assert thorough["limits"]["stage2_top_k"] == 8

    # Verify fast suggestion plans cleanly against /api/experiments/plan
    plan_req = {
        "name": "Auto-Tune fast",
        "mode": "single_graph",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph.model_dump(mode="json"),
        "axes": [
            {"node_id": a["node_id"], "field": a["field"], "values": a["values"]}
            for a in fast_body["axes"]
        ],
        "structural_toggles": fast_body["structural_toggles"],
        "objective": "evidence_recall_at_5",
        **fast_body["limits"],
        "max_api_calls": 500,
        "max_runs": 500,
    }
    plan_resp = client.post("/api/experiments/plan", json=plan_req)
    assert plan_resp.status_code == 200, plan_resp.text


def test_suggest_dense_hybrid_avoids_chunking_and_suggests_compatible_indexes(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    emb = _DummyEmbedder()
    # Second compatible index snapshot on same corpus with dense vectors ready
    alt_cfg = ChunkConfig(
        strategy=index.chunk_config.strategy,
        max_tokens=max(8, index.chunk_config.max_tokens + 8),
        overlap=0,
    )
    alt_index, _ = chunk_job(index, alt_cfg, counter, store)
    for snap in (index, alt_index):
        prepare_vectors(snap, store, emb)

    store.activate_index(index.id)
    graph = _hybrid_mmr_graph()
    app = create_app(store.root, counter=counter, embedder=emb)
    client = TestClient(app)

    resp = client.post(
        "/api/experiments/suggest",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "preset": "balanced"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["is_pure_bm25"] is False
    assert not any(a["field"].startswith("chunking.") for a in body["axes"])
    index_axes = [a for a in body["axes"] if a["node_id"] == "index" and a["field"] == "index_id"]
    assert index_axes, body["axes"]
    assert set(index_axes[0]["values"]) == {index.id, alt_index.id}


def test_suggest_fast_never_prunes_even_with_large_dev_and_includes_mode_when_dense(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    emb = _DummyEmbedder()
    prepare_vectors(index, store, emb)
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    large_ds = save_dataset(
        store,
        DatasetRequest(
            name="Large DS 15",
            index_id=index.id,
            questions=[
                Item(
                    id=f"q-{i}",
                    question=f"HTTPException {i}",
                    expected_answer="Raise HTTPException.",
                    split="dev",
                    sources=[{"document_name": doc.name, "quote": quote}],
                )
                for i in range(15)
            ],
        ),
    )

    graph = _hybrid_mmr_graph()
    app = create_app(store.root, counter=counter, embedder=emb)
    client = TestClient(app)
    fast_body = client.post(
        "/api/experiments/suggest",
        json={"graph": graph.model_dump(mode="json"), "index_id": index.id, "preset": "fast"},
    ).json()
    assert fast_body["limits"]["exhaustive"] is True
    fields = {a["field"] for a in fast_body["axes"]}
    assert {"top_k", "mode", "context_tokens"}.issubset(fields), fields

    plan_resp = client.post(
        "/api/experiments/plan",
        json={
            "name": "Fast no pruning",
            "mode": "single_graph",
            "index_id": index.id,
            "dataset_id": large_ds["id"],
            "graph": graph.model_dump(mode="json"),
            "axes": [
                {"node_id": a["node_id"], "field": a["field"], "values": a["values"]}
                for a in fast_body["axes"]
            ],
            "structural_toggles": fast_body["structural_toggles"],
            "objective": "evidence_recall_at_5",
            **fast_body["limits"],
            "max_api_calls": 500,
            "max_runs": 500,
        },
    )
    assert plan_resp.status_code == 200, plan_resp.text
    assert plan_resp.json()["pruning"]["active"] is False
