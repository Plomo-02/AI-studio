"""Regression tests for pre-release audit fixes."""

from __future__ import annotations

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.datasets import inspect_dataset
from raglab.experiments import SearchRequest, plan
from raglab.graphs import default_graphs
from raglab.markdown_parsing import resolve_image
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.pdf_models import ParseConfig
from raglab.smart_search import build_search_space
from raglab.storage import Store


def test_markdown_resolve_image_supports_subfolder_paths(tmp_path):
    import io

    from PIL import Image

    store = Store(tmp_path / "ws")
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(100, 150, 200)).save(buf, format="PNG")
    raw_hash = store.put_bytes(buf.getvalue())

    attachments = {"sub/diagram.png": raw_hash}
    cfg = ParseConfig()
    resolved = resolve_image({"target": "sub/diagram.png"}, attachments, store, cfg)
    assert resolved is not None and len(resolved) > 0

    resolved_dot = resolve_image({"target": "./sub/diagram.png"}, attachments, store, cfg)
    assert resolved_dot is not None


def test_reparse_accepts_more_than_30_documents(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)

    files = [("files", (f"doc-{i}.md", f"# Doc {i}\n\nTesto {i}.\n".encode())) for i in range(35)]
    up = client.post("/api/documents/upload", files=files)
    assert up.status_code == 200, up.text
    idx_id = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Bulk 35"},
    ).json()["index_id"]

    names = [f"doc-{i}.md" for i in range(35)]
    rep = client.post("/api/documents/reparse", json={"index_id": idx_id, "document_names": names})
    assert rep.status_code == 200, rep.text


def test_force_delete_preserves_run_and_dataset_inspection(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)

    up1 = client.post("/api/documents/upload", files=[("files", ("a.md", b"# A\n\nAlpha fact 42.\n"))])
    idx1 = client.post(
        f"/api/imports/{up1.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "First"},
    ).json()["index_id"]

    ds = client.post(
        "/api/datasets",
        json={
            "name": "DS1",
            "index_id": idx1,
            "questions": [
                {
                    "id": "q1",
                    "question": "Alpha?",
                    "expected_answer": "42",
                    "split": "dev",
                    "answerable": True,
                    "sources": [{"document_name": "a.md", "quote": "Alpha fact 42."}],
                }
            ],
        },
    )
    assert ds.status_code == 200, ds.text
    ds_id = ds.json()["id"]

    run_res = client.post("/api/query", json={"question": "Alpha?", "index_id": idx1, "generate": False})
    assert run_res.status_code == 200, run_res.text
    run_id = run_res.json()["run_id"]

    # Create a second distinct index with slightly updated document content
    up2 = client.post(
        "/api/documents/upload",
        files=[("files", ("a.md", b"# A\n\nAlpha fact 42. Extra line.\n"))],
    )
    idx2 = client.post(
        f"/api/imports/{up2.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Second"},
    ).json()["index_id"]
    assert idx2 != idx1

    # Force-delete the first index
    deleted = client.delete(f"/api/indexes/{idx1}?force=true")
    assert deleted.status_code == 200, deleted.text

    # Historical run still opens with 200
    get_run = client.get(f"/api/runs/{run_id}")
    assert get_run.status_code == 200, get_run.text
    assert get_run.json()["run_id"] == run_id

    # Dataset inspect against second index still succeeds (no 404 on deleted source_index_id)
    store = Store(tmp_path / "ws")
    inspected = inspect_dataset(store, ds_id, index_id=idx2)
    assert inspected["summary"]["questions_count"] == 1
    assert inspected["same_corpus"] is False


def test_smart_search_never_pairs_dense_mode_with_dynamic_rechunking(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)

    up = client.post("/api/documents/upload", files=[("files", ("doc.md", b"# Doc\n\nSample text.\n"))])
    idx_id = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "TestIdx"},
    ).json()["index_id"]

    store = Store(tmp_path / "ws")
    index = store.load_index(idx_id)
    graph = default_graphs(ChunkConfig(), RetrievalConfig(top_k=5))[1]

    # Simulate dense embeddings already prepared by checking build_search_space with dense_ready patched
    from unittest.mock import patch

    with patch("raglab.smart_search.dense_descriptor", return_value={"id": "vec1"}):
        space = build_search_space(graph, index, store, object())
    dim_fields = {d.field for d in space["dimensions"]}
    assert "mode" in dim_fields
    assert "chunking.max_tokens" not in dim_fields

    # Without dense_ready, BM25 graph CAN tune chunking.max_tokens
    from raglab.embeddings import EmbeddingConfig

    space_bm25 = build_search_space(graph, index, store, EmbeddingConfig())
    bm25_fields = {d.field for d in space_bm25["dimensions"]}
    assert "chunking.max_tokens" in bm25_fields
    assert "mode" not in bm25_fields


def test_smart_search_plan_validates_readiness_and_pinned_mismatch(tmp_path):
    app = create_app(tmp_path / "ws")
    client = TestClient(app)

    up1 = client.post("/api/documents/upload", files=[("files", ("a.md", b"# A\n\nFact A.\n"))])
    idx1 = client.post(
        f"/api/imports/{up1.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Idx1"},
    ).json()["index_id"]

    up2 = client.post("/api/documents/upload", files=[("files", ("b.md", b"# B\n\nFact B.\n"))])
    idx2 = client.post(
        f"/api/imports/{up2.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Idx2"},
    ).json()["index_id"]

    ds = client.post(
        "/api/datasets",
        json={
            "name": "DS2",
            "index_id": idx2,
            "questions": [
                {
                    "id": "q1",
                    "question": "B?",
                    "expected_answer": "Fact B.",
                    "split": "dev",
                    "answerable": True,
                    "sources": [{"document_name": "b.md", "quote": "Fact B."}],
                }
            ],
        },
    ).json()

    graph = default_graphs(ChunkConfig(), RetrievalConfig(top_k=5))[1]
    raw = graph.model_dump(mode="json")
    for n in raw["nodes"]:
        if n["type"] == "index_ref":
            n["parameters"]["index_id"] = idx1

    store = Store(tmp_path / "ws")
    from raglab.graphs import Graph

    req = SearchRequest(
        name="Mismatch check",
        mode="smart_search",
        smart_budget="fast",
        index_id=idx2,
        dataset_id=ds["id"],
        graph=Graph.model_validate(raw),
        objective="evidence_recall_at_5",
        validate_test=False,
    )
    from raglab.embeddings import EmbeddingConfig

    overview, _, _, _ = plan(req, store, EmbeddingConfig())
    assert overview["smart_search"]["pinned_index_mismatch"] is True
    assert any(idx1[:8] in w for w in overview["warnings"])
