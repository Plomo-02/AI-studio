from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.providers import AIProviderProfile, RoleDefaults, save_provider, save_roles


def test_quick_index_parses_chunks_and_activates_index_without_embeddings(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    upload = client.post(
        "/api/documents/upload",
        files={
            "files": (
                "notes.md",
                b"# Guide\n\nFast path ingestion builds an active index immediately.\n",
            )
        },
    )
    assert upload.status_code == 200, upload.text
    import_id = upload.json()["id"]

    res = client.post(f"/api/imports/{import_id}/quick-index", json={"prepare_embeddings": False})
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["active"] is True
    assert payload["documents"] == 1
    assert payload["chunks"] >= 1
    assert payload["embeddings_prepared"] is False
    assert payload["embedding_warning"] is None

    status = client.get("/api/status").json()
    assert status["index"]["id"] == payload["index_id"]
    assert status["index"]["chunks"] == payload["chunks"]


def test_quick_index_with_local_embeddings_succeeds_and_remote_warning_keeps_index(
    tmp_path, counter, monkeypatch
):
    ws = tmp_path / "ws"
    app = create_app(ws, counter=counter)
    client = TestClient(app)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    # 1. With OpenRouter unconfigured and prepare_embeddings=True, index stays active and warning is returned.
    upload1 = client.post(
        "/api/documents/upload",
        files={"files": ("doc1.md", b"# Doc 1\n\nContent without embedding key still indexes lexically.\n")},
    )
    res1 = client.post(
        f"/api/imports/{upload1.json()['id']}/quick-index",
        json={"prepare_embeddings": True},
    )
    assert res1.status_code == 200, res1.text
    body1 = res1.json()
    assert body1["active"] is True
    assert body1["embeddings_prepared"] is False
    assert body1["embedding_warning"]
    assert client.get("/api/status").json()["index"]["id"] == body1["index_id"]

    # 2. Configure local Ollama embedding profile -> prepare_embeddings=True builds vectors cleanly.
    from raglab.storage import Store

    store = Store(ws)
    local_embed = save_provider(
        store,
        AIProviderProfile(
            name="Ollama Embed",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities={"chat": False, "embeddings": True},
        ),
    )
    save_roles(store, RoleDefaults(embedding_provider_id=local_embed.id, embedding_model="local-embed-4d"))

    def embed_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings"):
            payload = request.read()
            import json as _json

            n = len(_json.loads(payload).get("input", []))
            return httpx.Response(
                200,
                json={"data": [{"index": idx, "embedding": [0.5, 0.5, 0.5, 0.5]} for idx in range(n)]},
            )
        return httpx.Response(404)

    monkeypatch.setattr(
        "raglab.providers._DEFAULT_TRANSPORT",
        httpx.MockTransport(embed_handler),
        raising=False,
    )
    upload2 = client.post(
        "/api/documents/upload",
        files={"files": ("doc2.md", b"# Doc 2\n\nVector indexing works in one click with local Ollama.\n")},
    )
    res2 = client.post(
        f"/api/imports/{upload2.json()['id']}/quick-index",
        json={"prepare_embeddings": True},
    )
    assert res2.status_code == 200, res2.text
    body2 = res2.json()
    assert body2["active"] is True
    assert body2["embeddings_prepared"] is True, body2.get("embedding_warning")
    assert body2["vector_index_id"]
    assert client.get("/api/status").json()["semantic"]["ready"] is True
