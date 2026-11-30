import hashlib
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from raglab.api import create_app as workspace_app
from raglab.embeddings import EmbeddingConfig
from raglab.generation import LLMConfig
from raglab.platform import create_app

PASSWORD = "test-password-12345"


def register(client, username, claim=False):
    response = client.post(
        "/api/auth/register", json={"username": username, "password": PASSWORD, "claim_existing": claim}
    )
    assert response.status_code == 200, response.text
    return response.json()


def platform(lab):
    _, store, counter, _ = lab

    def factory(root, tokenizer):
        app = workspace_app(root, tokenizer, counter=counter)

        @app.get("/api/runtime-probe")
        def probe():
            config = LLMConfig.from_env()
            return {
                "model": config.model,
                "key_hash": hashlib.sha256(config.api_key.get_secret_value().encode()).hexdigest(),
                "embedding": EmbeddingConfig.from_env().model,
            }

        return app

    return create_app(store.root, workspace_factory=factory)


def test_accounts_restrict_legacy_workspace_keys_and_sessions(lab, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-local-secret")
    app = platform(lab)
    alice, bob = TestClient(app), TestClient(app)
    assert alice.get("/api/status").status_code == 401
    owner = register(alice, "alice", True)
    assert owner["owner"] and owner["local_key_available"] and not owner["key_configured"]
    assert alice.get("/api/status").json()["index"]["id"] == lab[0].id
    assert not alice.get("/api/status").json()["llm_configured"]
    other = register(bob, "bob")
    assert not other["owner"] and not other["local_key_available"]
    assert bob.get("/api/status").json()["index"] is None
    assert bob.post("/api/account/import-local-key", json={}).status_code == 403
    imported = alice.post("/api/account/import-local-key", json={})
    assert imported.status_code == 200 and imported.json()["key_configured"]
    assert "test-local-secret" not in imported.text
    assert bob.get("/api/status").json()["llm_configured"] is False
    assert alice.post("/api/account/logout", json={}).status_code == 200
    assert alice.get("/api/status").status_code == 401
    assert alice.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}).status_code == 200


def test_parallel_accounts_use_their_own_models_and_encrypted_keys(lab):
    app = platform(lab)
    clients = [TestClient(app), TestClient(app)]
    for i, client in enumerate(clients):
        user = register(client, f"person{i}")
        config = user["settings"]
        config["model"] = f"vendor/model{i}"
        config["embedding"].update(
            model=f"vendor/embedding{i}", dimensions=128, provider="", query_template="{}"
        )
        result = client.post(
            "/api/account/settings",
            json={
                "settings": config,
                "key_action": "replace",
                "api_key": f"test-private-key-{i}",
                "persist_key": True,
            },
        )
        assert result.status_code == 200, result.text
        assert f"test-private-key-{i}" not in result.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda c: c.get("/api/runtime-probe").json(), clients))
    for i, result in enumerate(results):
        assert result["model"] == f"vendor/model{i}"
        assert result["embedding"] == f"vendor/embedding{i}"
        assert result["key_hash"] == hashlib.sha256(f"test-private-key-{i}".encode()).hexdigest()
    accounts = app.state.accounts
    user = accounts.login("person0", PASSWORD)
    assert b"test-private-key-0" not in user["encrypted_key"]
    assert accounts.key(user) == "test-private-key-0"
    deleted = clients[0].post(
        "/api/account/settings", json={"settings": user["settings"], "key_action": "remove"}
    )
    assert deleted.status_code == 200 and not deleted.json()["key_configured"]


def test_frontend_upload_plan_parse_index_query_and_tenant_isolation(lab):
    app = platform(lab)
    alice, bob = TestClient(app), TestClient(app)
    register(alice, "alice")
    register(bob, "bob")
    upload = alice.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "personale.md",
                    b"# Riservato\nIl codice del progetto personale e' ALFA2048.",
                    "text/markdown",
                ),
            )
        ],
    )
    assert upload.status_code == 200, upload.text
    identifier = upload.json()["id"]
    assert bob.get(f"/api/imports/{identifier}").status_code == 404
    config = {"max_calls": 0}
    plan = alice.post(f"/api/imports/{identifier}/plan", json=config)
    assert plan.status_code == 200 and plan.json()["max_api_calls"] == 0
    parsed = alice.post(f"/api/imports/{identifier}/parse", json=config)
    assert parsed.status_code == 200, parsed.text
    assert parsed.json()["documents"][0]["name"] == "personale.md"
    assert alice.post(f"/api/imports/{identifier}/parse", json=config).status_code == 200
    history = alice.get(f"/api/imports/{identifier}").json()["parsing_runs"]
    assert len(history) == 2 and history[0]["operation_id"] != history[1]["operation_id"]
    index = alice.post(f"/api/imports/{identifier}/index", json={})
    assert index.status_code == 200, index.text
    result = alice.post("/api/query", json={"question": "ALFA2048", "generate": False})
    assert result.status_code == 200 and result.json()["retrieved"]
    assert "ALFA2048" in result.json()["retrieved"][0]["chunk"]["text"]
    assert bob.get(f"/api/runs/{result.json()['run_id']}").status_code == 404
    assert bob.get("/api/indexes").json() == {"active_id": None, "versions": []}
    unknown = "0" * 32
    assert alice.post(f"/api/imports/{unknown}/parse", json={}).status_code == 404
    assert alice.post("/api/documents/upload", files={"files": ("other.md", b"New text")}).status_code == 200
    assert alice.post("/api/documents/upload", files={"files": ("evil.exe", b"bad")}).status_code == 422
    assert bob.get("/api/imports").json() == []


def test_auth_rejects_foreign_origins_wrong_password_and_invalid_template(lab):
    app = platform(lab)
    client = TestClient(app)
    assert (
        client.post(
            "/api/auth/register",
            headers={"Origin": "https://attacker.example"},
            json={"username": "alice", "password": PASSWORD},
        ).status_code
        == 403
    )
    user = register(client, "alice")
    client.post("/api/account/logout", json={})
    assert (
        client.post("/api/auth/login", json={"username": "alice", "password": "bad-password-123"}).status_code
        == 401
    )
    client.post("/api/auth/login", json={"username": "alice", "password": PASSWORD})
    user["settings"]["embedding"]["query_template"] = "{wrong}"
    assert client.post("/api/account/settings", json={"settings": user["settings"]}).status_code == 422
    secret = "private-do-not-reflect" * 200
    invalid = client.post("/api/account/settings", json={"settings": user["settings"], "api_key": secret})
    assert invalid.status_code == 422 and "private-do-not-reflect" not in invalid.text
