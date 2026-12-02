import builtins
import json
import sys
import types

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.chunking import chunk_document
from raglab.embeddings import EmbeddingConfig, indexing_plan, prepare_vectors
from raglab.generation import ConfigurationError
from raglab.graphs import Graph, Node, validate_provider_capabilities
from raglab.models import ChunkConfig, Hit, RetrievalConfig, digest
from raglab.parsing import parse_bytes
from raglab.pipeline_models import RerankConfig
from raglab.providers import AIProviderProfile, ProviderCapabilities, RoleDefaults, save_provider, save_roles
from raglab.reranking import OpenRouterReranker
from raglab.storage import Store


def _build_two_chunk_index(store: Store, counter, *, chunk_size: int = 12):
    doc = parse_bytes(
        "guide.md",
        b"Alpha passage discusses FastAPI routers and dependency injection. "
        b"Beta passage covers Pydantic v2 validation and model settings.",
    )
    from raglab.models import IndexSnapshot

    cfg = ChunkConfig(strategy="tokens", max_tokens=chunk_size, overlap=0, contextual_mode="structural")
    chunks = chunk_document(doc, cfg, counter)
    enriched = [
        c.model_copy(update={"retrieval_text": f"[guide.md]\n\n{c.text}"})
        for c in chunks
    ]
    snap = IndexSnapshot(
        id=digest(f"snap-{chunk_size}-{len(enriched)}"),
        collection_id=digest("col-late-chunking"),
        documents=(doc,),
        chunks=tuple(enriched),
        chunk_config=cfg,
        tokenizer_hash=counter.file_hash,
    )
    store.save_index(snap)
    store.activate_index(snap.id)
    return doc, snap


def _install_fake_local_ml(monkeypatch, *, mps_available: bool = True):
    """Install minimal fake `torch` and `transformers` modules for CPU/MPS lazy-loading tests."""
    calls = {"device_used": None, "text_inputs": [], "pair_inputs": []}

    class _FakeArrayTensor:
        def __init__(self, data: np.ndarray):
            self._data = np.asarray(data, dtype=np.float32)

        def to(self, device):
            calls["device_used"] = str(device)
            return self

        def detach(self):
            return self

        def cpu(self):
            return self

        def numpy(self):
            return self._data

        def __getitem__(self, idx):
            return _FakeArrayTensor(self._data[idx])

        @property
        def shape(self):
            return self._data.shape

    class _FakeNoGrad:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_torch = types.ModuleType("torch")
    fake_torch.no_grad = lambda: _FakeNoGrad()
    fake_torch.device = lambda name: name
    fake_torch.backends = types.SimpleNamespace(
        mps=types.SimpleNamespace(is_available=lambda: mps_available)
    )
    fake_torch.cuda = types.SimpleNamespace(is_available=lambda: False)
    fake_torch.tensor = lambda arr, dtype=None: _FakeArrayTensor(arr)

    class _FakeTokenizer:
        @classmethod
        def from_pretrained(cls, model_name, **kwargs):
            return cls()

        def __call__(self, text, text_pair=None, **kwargs):
            if text_pair is not None or isinstance(text, list):
                pairs = list(zip(text, text_pair, strict=True)) if text_pair is not None else text
                calls["pair_inputs"].append(pairs)
                return {
                    "input_ids": _FakeArrayTensor(np.ones((len(pairs), 4), dtype=np.float32)),
                    "attention_mask": _FakeArrayTensor(np.ones((len(pairs), 4), dtype=np.float32)),
                }
            calls["text_inputs"].append(text)
            # Token offsets of ~10 chars across the full document
            offsets = []
            pos = 0
            while pos < len(text):
                end = min(len(text), pos + 10)
                offsets.append((pos, end))
                pos = end
            out = {
                "input_ids": _FakeArrayTensor(np.ones((1, len(offsets)), dtype=np.float32)),
                "attention_mask": _FakeArrayTensor(np.ones((1, len(offsets)), dtype=np.float32)),
            }
            if kwargs.get("return_offsets_mapping"):
                out["offset_mapping"] = [offsets]
            return out

    class _FakeEncoderModel:
        @classmethod
        def from_pretrained(cls, model_name, **kwargs):
            return cls()

        def to(self, device):
            calls["device_used"] = str(device)
            return self

        def eval(self):
            return self

        def __call__(self, **inputs):
            shape = inputs["input_ids"].shape
            seq_len = shape[1]
            hidden = np.zeros((1, seq_len, 4), dtype=np.float32)
            for idx in range(seq_len):
                hidden[0, idx] = np.array([float(idx + 1), 1.0, 0.5 * (idx + 1), 2.0], dtype=np.float32)
            return types.SimpleNamespace(last_hidden_state=_FakeArrayTensor(hidden))

    class _FakeCrossEncoderModel:
        @classmethod
        def from_pretrained(cls, model_name, **kwargs):
            return cls()

        def to(self, device):
            calls["device_used"] = str(device)
            return self

        def eval(self):
            return self

        def __call__(self, **inputs):
            batch = inputs["input_ids"].shape[0]
            # Score second item highest, then third, then first
            raw = np.array([[0.1], [3.5], [1.4], [-2.0]], dtype=np.float32)[:batch]
            return types.SimpleNamespace(logits=_FakeArrayTensor(raw))

    fake_transformers = types.ModuleType("transformers")
    fake_transformers.AutoTokenizer = _FakeTokenizer
    fake_transformers.AutoModel = _FakeEncoderModel
    fake_transformers.AutoModelForSequenceClassification = _FakeCrossEncoderModel

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "transformers", fake_transformers)
    return calls


def test_embedding_config_late_chunking_hash_isolation():
    legacy = EmbeddingConfig()
    assert legacy.late_chunking_mode == "off"
    assert EmbeddingConfig(late_chunking_mode="off").semantic_hash() == legacy.semantic_hash()

    http_cfg = EmbeddingConfig(
        provider_id="jina-local", model="jina-embeddings-v3", late_chunking_mode="http"
    )
    local_cfg = EmbeddingConfig(
        provider_id="jina-local", model="jina-embeddings-v3", late_chunking_mode="local"
    )
    off_cfg = EmbeddingConfig(provider_id="jina-local", model="jina-embeddings-v3", late_chunking_mode="off")
    assert len({http_cfg.semantic_hash(), local_cfg.semantic_hash(), off_cfg.semantic_hash()}) == 3


def test_late_chunking_rejects_unsupported_profile_upfront(tmp_path, counter):
    store = Store(tmp_path / "ws")
    _, snap = _build_two_chunk_index(store, counter)
    ollama = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Standard",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, embeddings=True, late_chunking=False),
        ),
    )
    save_roles(store, RoleDefaults(embedding_provider_id=ollama.id, embedding_model="nomic-embed-text"))
    cfg = EmbeddingConfig(provider_id=ollama.id, model="nomic-embed-text", late_chunking_mode="http")

    with pytest.raises(ConfigurationError, match="late_chunking"):
        indexing_plan(snap, store, cfg)


def test_http_late_chunking_end_to_end_via_api_and_mocked_transport(tmp_path, monkeypatch, counter):
    store = Store(tmp_path / "ws")
    _, snap = _build_two_chunk_index(store, counter)
    tei = save_provider(
        store,
        AIProviderProfile(
            name="TEI Late Chunking",
            kind="openai_compatible",
            base_url="http://127.0.0.1:8080/v1",
            capabilities=ProviderCapabilities(embeddings=True, late_chunking=True),
        ),
    )
    save_roles(store, RoleDefaults(embedding_provider_id=tei.id, embedding_model="jinaai/jina-embeddings-v3"))

    requests_seen = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests_seen.append((str(request.url), body))
        inputs = body["input"]
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "data": [
                    {"index": i, "embedding": [float(i + 1), 0.5, 0.25, 1.0]}
                    for i in range(len(inputs))
                ],
            },
        )

    monkeypatch.setattr("raglab.providers._DEFAULT_TRANSPORT", httpx.MockTransport(respond), raising=False)
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER_ID", tei.id)
    monkeypatch.setenv("RAG_EMBEDDING_MODEL", "jinaai/jina-embeddings-v3")

    app = create_app(workspace=tmp_path / "ws")
    client = TestClient(app)

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["semantic"]["late_chunking_supported"] is True

    resp = client.post("/api/semantic-index", json={"late_chunking_mode": "http"})
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["ready"] is True
    assert payload["dimensions"] == 4
    assert payload["chunks"] == len(snap.chunks)

    assert len(requests_seen) >= 1
    url, body = requests_seen[0]
    assert url == "http://127.0.0.1:8080/v1/embeddings"
    assert body["late_chunking"] is True
    assert len(body["input"]) == len(snap.chunks)
    from raglab.embeddings import resolve_embedding_config

    resolved_cfg = resolve_embedding_config(store, late_chunking_mode="http")
    manifest = store.load_vector_index(snap.id, resolved_cfg.semantic_hash())
    assert manifest is not None
    assert manifest["dimensions"] == 4
    assert manifest["late_chunking_mode"] == "http"


def test_missing_local_ml_extra_raises_install_hint(tmp_path, monkeypatch, counter):
    store = Store(tmp_path / "ws")
    _, snap = _build_two_chunk_index(store, counter)
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name in {"torch", "transformers"} or name.startswith(("torch.", "transformers.")):
            raise ImportError(f"No module named '{name}'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.delitem(sys.modules, "torch", raising=False)
    monkeypatch.delitem(sys.modules, "transformers", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    cfg = EmbeddingConfig(model="local-encoder", provider_id="ollama-local", late_chunking_mode="local")
    with pytest.raises(ConfigurationError, match=r"\.\[local-ml\]"):
        indexing_plan(snap, store, cfg)

    reranker = OpenRouterReranker(api_key="test-key", store=store)
    hit = Hit(chunk=snap.chunks[0], score=0.5)
    with pytest.raises(ConfigurationError, match=r"\.\[local-ml\]"):
        reranker.rank("router", [hit], RerankConfig(mode="cross_encoder_local", top_k=1))


def test_local_late_chunking_token_span_pooling_with_mocked_local_ml(tmp_path, monkeypatch, counter):
    calls = _install_fake_local_ml(monkeypatch, mps_available=True)
    store = Store(tmp_path / "ws")
    doc, snap = _build_two_chunk_index(store, counter, chunk_size=14)
    assert len(snap.chunks) >= 2

    from raglab.late_chunking import LocalLateChunkingEmbedder

    cfg = EmbeddingConfig(
        model="BAAI/bge-small-en-v1.5",
        provider_id="local-ml",
        max_embedding_tokens=1024,
        late_chunking_mode="local",
    )
    embedder = LocalLateChunkingEmbedder(cfg)
    result = prepare_vectors(snap, store, embedder)
    assert result["dimensions"] == 4
    assert result["late_chunking_mode"] == "local"
    assert calls["device_used"] == "mps"
    # Full document encoded once rather than each chunk independently
    assert calls["text_inputs"] == [doc.text]

    from raglab.embeddings import read_vectors

    vectors = read_vectors(store, result["vectors_artifact"])
    assert vectors.shape == (len(snap.chunks), 4)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-5)
    # Different chunk spans pool different hidden-state windows -> distinct vectors
    assert not np.allclose(vectors[0], vectors[1])


def test_cross_encoder_local_ranks_and_applies_threshold_and_blend(tmp_path, monkeypatch, counter):
    calls = _install_fake_local_ml(monkeypatch, mps_available=False)
    store = Store(tmp_path / "ws")
    _, snap = _build_two_chunk_index(store, counter, chunk_size=10)
    chunks = list(snap.chunks)
    if len(chunks) < 3:
        extra = chunks[0].model_copy(
            update={"id": digest("extra"), "text": "Third text.", "retrieval_text": "Third retrieval text."}
        )
        chunks.append(extra)
    hits = [
        Hit(chunk=chunks[0], score=0.9),
        Hit(chunk=chunks[1], score=0.4),
        Hit(chunk=chunks[2], score=0.6),
    ]

    reranker = OpenRouterReranker(api_key=None, store=store)
    ranked, diag = reranker.rank(
        "FastAPI Pydantic",
        hits,
        RerankConfig(
            mode="cross_encoder_local",
            model="cross-encoder/ms-marco-MiniLM-L-6-v2",
            top_k=3,
            text_field="retrieval",
            score_threshold=0.6,
            blend_alpha=0.8,
        ),
    )
    assert calls["device_used"] == "cpu"
    assert diag["cost"] == 0.0
    assert diag["cost_source"] == "local"
    assert diag["mode"] == "cross_encoder_local"
    # Pair #1 had logit 3.5 (~0.971) so it ranks first; pair #0 is blended above threshold 0.6
    assert ranked[0].chunk.id == chunks[1].id
    assert all(h.score >= 0.6 for h in ranked)
    # Used retrieval_text rather than raw text
    assert any("[" in pair[1] for pair in calls["pair_inputs"][0])

    # Flowgraph capability validation passes when local-ml is importable and warns when absent
    graph = Graph(
        kind="query",
        result_node="g",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index"),
            Node(id="ret", type="retrieve", parameters=RetrievalConfig().model_dump(mode="json")),
            Node(id="rr", type="rerank", parameters={"mode": "cross_encoder_local", "top_k": 3}),
            Node(id="ctx", type="context"),
            Node(id="g", type="generate"),
        ),
        edges=(
            {"source": "q", "source_port": "query", "target": "ret", "target_port": "query"},
            {"source": "idx", "source_port": "index", "target": "ret", "target_port": "index"},
            {"source": "q", "source_port": "query", "target": "rr", "target_port": "query"},
            {"source": "ret", "source_port": "evidence", "target": "rr", "target_port": "evidence"},
            {"source": "rr", "source_port": "evidence", "target": "ctx", "target_port": "evidence"},
            {"source": "q", "source_port": "query", "target": "g", "target_port": "query"},
            {"source": "ctx", "source_port": "context", "target": "g", "target_port": "context"},
        ),
    )
    warnings_ok, ready_ok = validate_provider_capabilities(graph, store)
    assert ready_ok is True
    assert warnings_ok == []


@pytest.mark.local_ml
def test_local_ml_late_chunking_real_opt_in(tmp_path):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    assert hasattr(torch, "no_grad") and hasattr(transformers, "AutoTokenizer")


@pytest.mark.local_ml
def test_local_ml_cross_encoder_real_opt_in(tmp_path):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    assert hasattr(torch, "tensor") and hasattr(transformers, "AutoModelForSequenceClassification")
