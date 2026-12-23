"""Tests for vLLM 1-click auto-detection and local embedding improvements (mock transport)."""

from __future__ import annotations

import json

import httpx
import numpy as np
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig, OpenRouterEmbedder, indexing_plan
from raglab.providers import WorkspaceAISettings, save_ai_settings
from raglab.storage import Store


def _mock_vllm_transport(port_hit: int = 8001, *, with_embedding: bool = True) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == port_hit and request.url.path == "/v1/models":
            models = [
                {"id": "Qwen/Qwen2.5-7B-Instruct", "max_model_len": 32768},
            ]
            if with_embedding:
                models.append({"id": "BAAI/bge-m3", "task": "embed", "max_model_len": 8192})
            return httpx.Response(200, json={"object": "list", "data": models})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


def test_detect_vllm_auto_probes_and_assigns_roles(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(tmp_path / "ws")
    app.state.provider_transport = _mock_vllm_transport(port_hit=8001, with_embedding=True)
    client = TestClient(app)

    res = client.post("/api/providers/detect-vllm", json={"locale": "it"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["detected"] is True
    assert body["base_url"] == "http://127.0.0.1:8001/v1"
    assert body["models_count"] == 2
    assert body["missing_embedding_model"] is False
    assert "generation_provider_id" in body["assigned_roles"]
    assert "embedding_provider_id" in body["assigned_roles"]
    assert body["roles"]["generation_model"] == "Qwen/Qwen2.5-7B-Instruct"
    assert body["roles"]["embedding_model"] == "BAAI/bge-m3"
    # vLLM max_model_len should populate context_length
    gen_model = next(m for m in body["profile"]["models_cache"] if m["id"] == "Qwen/Qwen2.5-7B-Instruct")
    assert gen_model["context_length"] == 32768


def test_detect_vllm_reports_missing_embedding_model(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(tmp_path / "ws")
    app.state.provider_transport = _mock_vllm_transport(port_hit=8080, with_embedding=False)
    client = TestClient(app)

    res = client.post("/api/providers/detect-vllm", json={"locale": "en"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["base_url"] == "http://127.0.0.1:8080/v1"
    assert body["missing_embedding_model"] is True


def test_detect_vllm_custom_base_url_and_503_when_absent(tmp_path):
    app = create_app(tmp_path / "ws")
    app.state.provider_transport = _mock_vllm_transport(port_hit=8005, with_embedding=True)
    client = TestClient(app)

    fail = client.post("/api/providers/detect-vllm", json={"locale": "en"})
    assert fail.status_code == 503

    ok = client.post(
        "/api/providers/detect-vllm",
        json={"locale": "en", "base_url": "http://127.0.0.1:8005/v1"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["base_url"] == "http://127.0.0.1:8005/v1"


def test_local_embedding_model_alias_matching_and_raised_budget_cap(tmp_path):
    def transport_handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode())
        # Simulate Ollama returning `:latest` tag when requested without tag
        returned = "nomic-embed-text:latest" if "nomic" in payload["model"] else "bge-m3"
        data = [
            {"index": i, "embedding": [0.1, 0.2, 0.3, 0.4]}
            for i in range(len(payload["input"]))
        ]
        return httpx.Response(200, json={"model": returned, "data": data})

    transport = httpx.MockTransport(transport_handler)
    store = Store(tmp_path / "ws")

    cfg_ollama = EmbeddingConfig(
        model="nomic-embed-text",
        provider="",
        provider_id="ollama-local",
        base_url="http://127.0.0.1:11434/v1",
        dimensions=4,
    )
    embedder = OpenRouterEmbedder(cfg_ollama, transport=transport, store=None)
    vecs, _ = embedder.embed(["hello world"])
    assert isinstance(vecs, np.ndarray) and vecs.shape == (1, 4)

    cfg_vllm = EmbeddingConfig(
        model="BAAI/bge-m3",
        provider="",
        provider_id="vllm-local",
        base_url="http://127.0.0.1:8001/v1",
        dimensions=4,
    )
    embedder_vllm = OpenRouterEmbedder(cfg_vllm, transport=transport, store=None)
    vecs2, _ = embedder_vllm.embed(["ciao mondo"])
    assert vecs2.shape == (1, 4)

    # Raised default cap allows >50 calls without blocking large corpora
    assert EmbeddingConfig().max_index_calls == 500
    assert EmbeddingConfig().max_index_token_estimate == 5_000_000

    # WorkspaceAISettings override persists cleanly
    save_ai_settings(store, WorkspaceAISettings(embedding_max_calls=1200, embedding_max_tokens=9_000_000))
    from raglab.embeddings import resolve_embedding_config

    resolved = resolve_embedding_config(store)
    assert resolved.max_index_calls == 1200
    assert resolved.max_index_token_estimate == 9_000_000
    assert indexing_plan is not None
