"""Integration tests for backend platform foundation (SQLite WAL/lifecycle, config, secrets, HTTP pool)."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from raglab.accounts import Accounts, UserSettings
from raglab.api import create_app as create_workspace_app
from raglab.platform import create_app as create_platform_app
from raglab.storage import Store, write_json

PASSWORD = "test-password-12345"


def _platform_app(lab, **kwargs):
    _, store, counter, _ = lab
    return create_platform_app(
        store.root,
        workspace_factory=lambda root, tok: create_workspace_app(root, tok, counter=counter),
        **kwargs,
    )


def test_accounts_sqlite_connections_are_closed_without_leaks(lab, monkeypatch):
    opened: list[sqlite3.Connection] = []
    closed_ids: set[int] = set()
    real_connect = sqlite3.connect

    class TrackedConnection(sqlite3.Connection):
        def close(self):
            closed_ids.add(id(self))
            super().close()

    def tracking_connect(*args, **kwargs):
        kwargs.setdefault("factory", TrackedConnection)
        conn = real_connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr("raglab.accounts.sqlite3.connect", tracking_connect)
    app = _platform_app(lab)
    client = TestClient(app)
    res = client.post("/api/auth/register", json={"username": "alice", "password": PASSWORD})
    assert res.status_code == 200, res.text
    settings = res.json()["settings"]

    opened_before = len(opened)
    for i in range(60):
        assert client.get("/api/account").status_code == 200
        assert client.get("/api/auth/status").status_code == 200
        if i % 10 == 0:
            settings["output_tokens"] = 1024 + i
            assert (
                client.post(
                    "/api/account/settings",
                    json={"settings": settings, "key_action": "keep"},
                ).status_code
                == 200
            )

    accounts_conns = opened[opened_before:]
    assert len(accounts_conns) >= 60
    assert all(id(c) in closed_ids for c in opened), "Found unclosed SQLite connections"


def test_accounts_and_workspace_sqlite_enable_wal_pragmas_and_concurrency(tmp_path):
    accounts = Accounts(tmp_path)
    with accounts.db() as db:
        journal = db.execute("PRAGMA journal_mode").fetchone()[0]
        busy = db.execute("PRAGMA busy_timeout").fetchone()[0]
        fk = db.execute("PRAGMA foreign_keys").fetchone()[0]
    assert journal.lower() == "wal"
    assert busy >= 5000
    assert fk == 1

    store = Store(tmp_path / "ws")
    with store.connection() as db:
        journal = db.execute("PRAGMA journal_mode").fetchone()[0]
        busy = db.execute("PRAGMA busy_timeout").fetchone()[0]
        fk = db.execute("PRAGMA foreign_keys").fetchone()[0]
    assert journal.lower() == "wal"
    assert busy >= 5000
    assert fk == 1

    user = accounts.register("alice", PASSWORD, claim_existing=True)

    def account_worker(idx: int):
        cfg = UserSettings.model_validate(user["settings"]).model_copy(
            update={"output_tokens": 512 + idx}
        )
        accounts.save(user, cfg, action="replace", key=f"sk-transient-{idx}", persist=False)
        assert accounts.key(user)
        return accounts.user(user["id"])["id"]

    def store_worker(idx: int):
        run_id = store.start_run()
        store.finish_run(run_id, "completed", {"question": f"q{idx}"})
        return store.load_run(run_id)["question"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        acc_results = list(pool.map(account_worker, range(24)))
        store_results = list(pool.map(store_worker, range(24)))

    assert len(acc_results) == 24
    assert sorted(store_results) == sorted(f"q{i}" for i in range(24))

    target = tmp_path / "atomic.json"
    write_json(target, {"ok": True, "n": 42})
    assert '"n": 42' in target.read_text(encoding="utf-8")


def test_session_cookie_defaults_to_samesite_lax_and_httponly(lab):
    app = _platform_app(lab)
    client = TestClient(app)
    res = client.post("/api/auth/register", json={"username": "alice", "password": PASSWORD})
    assert res.status_code == 200
    cookie_header = res.headers.get("set-cookie", "")
    lowered = cookie_header.lower()
    assert "httponly" in lowered
    assert "samesite=lax" in lowered
    assert "secure" not in lowered


def test_platform_config_drives_hosts_origins_cookies_and_oauth_redirect(lab, monkeypatch):
    import httpx

    from raglab.config import PlatformConfig

    monkeypatch.setenv("RAGLAB_ALLOWED_HOSTS", "studio.example.com,testserver")
    monkeypatch.setenv("RAGLAB_ALLOWED_ORIGINS", "https://studio.example.com")
    monkeypatch.setenv("RAGLAB_PUBLIC_BASE_URL", "https://studio.example.com/")
    monkeypatch.setenv("RAGLAB_COOKIE_SAMESITE", "lax")
    monkeypatch.delenv("RAGLAB_COOKIE_SECURE", raising=False)

    cfg = PlatformConfig.from_env()
    assert cfg.allowed_hosts == ("studio.example.com", "testserver")
    assert cfg.allowed_origins == ("https://studio.example.com",)
    assert cfg.public_base_url == "https://studio.example.com"
    assert cfg.cookie_samesite == "lax"
    assert cfg.cookie_secure is True

    app = _platform_app(lab)
    client = TestClient(app, base_url="https://studio.example.com")

    # Unlisted host rejected by TrustedHostMiddleware
    bad_host = client.get("/api/auth/status", headers={"Host": "evil.example.com"})
    assert bad_host.status_code == 400

    # Disallowed origin rejected (including localhost when overridden!)
    bad_origin = client.post(
        "/api/auth/register",
        headers={"Origin": "http://localhost:5173"},
        json={"username": "alice", "password": PASSWORD},
    )
    assert bad_origin.status_code == 403

    # Allowed origin and host succeed; cookie has Secure + HttpOnly + SameSite=Lax
    ok = client.post(
        "/api/auth/register",
        headers={"Origin": "https://studio.example.com"},
        json={"username": "alice", "password": PASSWORD},
    )
    assert ok.status_code == 200, ok.text
    cookie_header = ok.headers.get("set-cookie", "").lower()
    assert "httponly" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "secure" in cookie_header

    # Mock OAuth discovery to verify public_base_url drives redirect_uri
    real_client = httpx.Client

    def handler(request):
        if ".well-known/oauth-protected-resource" in request.url.path:
            return httpx.Response(
                200,
                json={"resource": "https://mcp.test/mcp", "authorization_servers": ["https://auth.test"]},
            )
        if ".well-known/oauth-authorization-server" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "issuer": "https://auth.test",
                    "authorization_endpoint": "https://auth.test/authorize",
                    "token_endpoint": "https://auth.test/token",
                    "registration_endpoint": "https://auth.test/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if request.url.path == "/register":
            return httpx.Response(200, json={"client_id": "studio-client"})
        return httpx.Response(404)

    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    conn = client.post(
        "/api/mcp/connections",
        headers={"Origin": "https://studio.example.com"},
        json={"name": "MCP", "url": "https://mcp.test/mcp", "auth": "oauth"},
    )
    assert conn.status_code == 200, conn.text
    auth = client.post(
        f"/api/mcp/connections/{conn.json()['id']}/authorize",
        headers={"Origin": "https://studio.example.com"},
    )
    assert auth.status_code == 200, auth.text
    assert auth.json()["redirect_uri"] == "https://studio.example.com/api/mcp/oauth/callback"
    encoded_redirect = "https%3A%2F%2Fstudio.example.com%2Fapi%2Fmcp%2Foauth%2Fcallback"
    assert encoded_redirect in auth.json()["authorization_url"]


def test_workspace_api_honors_platform_config_without_hardcoded_localhost(lab, monkeypatch):
    _, store, counter, _ = lab
    monkeypatch.setenv("RAGLAB_ALLOWED_HOSTS", "api.example.com")
    monkeypatch.delenv("RAGLAB_ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("RAGLAB_PUBLIC_BASE_URL", "https://api.example.com")

    app = create_workspace_app(store.root, counter=counter)
    client = TestClient(app, base_url="https://api.example.com")
    assert client.get("/api/status").status_code == 200
    assert client.get("/api/status", headers={"Host": "localhost"}).status_code == 400
    assert (
        client.post(
            "/api/query",
            headers={"Origin": "https://attacker.example"},
            json={"question": "test", "generate": False},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/query",
            headers={"Origin": "https://api.example.com"},
            json={"question": "test", "generate": False},
        ).status_code
        == 200
    )


def test_secret_store_enforces_permissions_and_roundtrip_compat(tmp_path):
    import os
    import stat

    from cryptography.fernet import Fernet

    from raglab.secrets import SecretStore

    key_path = tmp_path / "nested" / "master.key"
    store = SecretStore(key_path)
    assert stat.S_IMODE(key_path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600

    token = store.encrypt("top-secret-value")
    assert "top-secret-value" not in token
    assert store.decrypt(token) == "top-secret-value"

    # Simulate legacy raw Fernet token + loosened file mode
    raw_key = key_path.read_bytes()
    legacy_token = Fernet(raw_key).encrypt(b"legacy-secret").decode()
    os.chmod(key_path, 0o644)

    reloaded = SecretStore(key_path)
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert reloaded.decrypt(legacy_token) == "legacy-secret"


def test_all_four_secret_stores_use_0600_key_files_and_roundtrip(lab):
    import stat

    from raglab.agent_tools import connection as load_mcp_connection
    from raglab.decisions import connection as load_decision_connection
    from raglab.endpoint_tools import endpoint as load_endpoint_tool

    _, store, _, _ = lab
    app = _platform_app(lab)
    client = TestClient(app)
    user = client.post(
        "/api/auth/register", json={"username": "alice", "password": PASSWORD, "claim_existing": True}
    ).json()

    # 1. Account OpenRouter API key
    res = client.post(
        "/api/account/settings",
        json={
            "settings": user["settings"],
            "key_action": "replace",
            "api_key": "sk-openrouter-secret",
            "persist_key": True,
        },
    )
    assert res.status_code == 200, res.text
    assert "sk-openrouter-secret" not in res.text

    # 2. MCP connection secret
    mcp_res = client.post(
        "/api/mcp/connections",
        json={
            "name": "GitHub",
            "url": "https://mcp.example/mcp",
            "auth": "bearer",
            "token": "mcp-bearer-secret",
        },
    )
    assert mcp_res.status_code == 200, mcp_res.text
    assert "mcp-bearer-secret" not in mcp_res.text

    # 3. Decision Model (Jev/Laya) token
    dec_res = client.post(
        "/api/decisions/connections",
        json={
            "name": "Jev",
            "url": "https://jev.example/v1",
            "provider": "jev",
            "token": "jev-token-secret",
        },
    )
    assert dec_res.status_code == 200, dec_res.text
    assert "jev-token-secret" not in dec_res.text

    # 4. Endpoint tool token
    tool_res = client.post(
        "/api/tools/endpoints",
        json={
            "name": "my_tool",
            "description": "Test tool",
            "url": "https://tool.example/run",
            "token": "endpoint-token-secret",
        },
    )
    assert tool_res.status_code == 200, tool_res.text
    assert "endpoint-token-secret" not in tool_res.text

    key_paths = [
        store.root / ".accounts" / "master.key",
        store.root / ".mcp-connections" / "master.key",
        store.root / ".decision-connections" / "master.key",
        store.root / ".endpoint-tools" / "master.key",
    ]
    for kp in key_paths:
        assert kp.is_file(), f"Missing key file {kp}"
        assert stat.S_IMODE(kp.stat().st_mode) == 0o600, f"Wrong mode on {kp}"
        assert stat.S_IMODE(kp.parent.stat().st_mode) == 0o700, f"Wrong dir mode on {kp.parent}"

    accounts = app.state.accounts
    assert accounts.key(accounts.login("alice", PASSWORD)) == "sk-openrouter-secret"
    assert load_mcp_connection(store, mcp_res.json()["id"], private=True)["token"] == "mcp-bearer-secret"
    assert load_decision_connection(store, dec_res.json()["id"], private=True)["token"] == "jev-token-secret"
    assert load_endpoint_tool(store, tool_res.json()["id"], private=True)["token"] == "endpoint-token-secret"


def test_http_client_pool_reuses_shared_client_and_closes_cleanly(lab):
    from raglab.http_client import close_http_clients, get_http_client, pooled_client

    close_http_clients()
    c1 = get_http_client()
    c2 = get_http_client()
    assert c1 is c2
    assert not c1.is_closed

    with pooled_client(timeout=15) as s1:
        assert s1 is not None
    with pooled_client(timeout=45) as s2:
        assert s2 is not None
    assert not c1.is_closed

    with ThreadPoolExecutor(max_workers=8) as pool:
        clients = list(pool.map(lambda _: get_http_client(), range(16)))
    assert all(client is c1 for client in clients)

    close_http_clients()
    assert c1.is_closed
    c3 = get_http_client()
    assert c3 is not c1 and not c3.is_closed
    close_http_clients()

    app = _platform_app(lab)
    with TestClient(app):
        active = get_http_client()
        assert not active.is_closed
    assert active.is_closed


def test_outbound_modules_reuse_shared_http_client_without_spawning_new_clients(lab, monkeypatch):
    import json

    import httpx
    from pydantic import SecretStr

    from raglab.agent_tools import MCPClient
    from raglab.decisions import DecisionConnection, decide
    from raglab.decisions import save as save_decision
    from raglab.embeddings import EmbeddingConfig, OpenRouterEmbedder
    from raglab.endpoint_tools import EndpointTool, call_endpoint
    from raglab.generation import LLMConfig, OpenRouterGenerator
    from raglab.http_client import close_http_clients, get_http_client
    from raglab.models import Hit
    from raglab.pdf_ai import OpenRouterParser
    from raglab.pdf_models import ParseConfig
    from raglab.pipeline import Ledger
    from raglab.pipeline_models import QueryBundle, RerankConfig, SearchInput
    from raglab.reranking import OpenRouterReranker

    close_http_clients()
    shared = get_http_client()
    seen_urls: list[str] = []
    seen_clients: list[httpx.Client] = []

    def fake_send(self, request, **kwargs):
        seen_clients.append(self)
        seen_urls.append(str(request.url))
        url = str(request.url)
        if url.endswith("/models") or url.endswith("/embeddings/models"):
            return httpx.Response(200, request=request, json={"data": [{"id": "qwen/qwen3.7-flash"}]})
        if url.endswith("/chat/completions"):
            content = json.dumps({"answer": "ok", "citations": [], "abstained": False})
            if "Extract document content" in request.content.decode():
                content = json.dumps({"elements": [{"kind": "text", "text": "parsed"}]})
            return httpx.Response(
                200,
                request=request,
                json={"choices": [{"finish_reason": "stop", "message": {"content": content}}]},
            )
        if url.endswith("/embeddings"):
            return httpx.Response(
                200,
                request=request,
                json={
                    "model": "qwen/qwen3-embedding-8b",
                    "data": [{"index": 0, "embedding": [1.0, 0.0]}],
                    "usage": {"prompt_tokens": 5},
                },
            )
        if url.endswith("/rerank"):
            return httpx.Response(
                200,
                request=request,
                json={"results": [{"index": 0, "relevance_score": 0.9}]},
            )
        if url == "https://mcp.test/mcp":
            payload = json.loads(request.content.decode())
            return httpx.Response(
                200, request=request, json={"jsonrpc": "2.0", "id": payload["id"], "result": {}}
            )
        if url.endswith("/decide"):
            return httpx.Response(
                200,
                request=request,
                json={
                    "model": "jev-1",
                    "answers": {"route": {"type": "choice", "choice": "a", "confidence": 0.9}},
                },
            )
        if url.endswith("/tool"):
            return httpx.Response(200, request=request, json={"ok": True})
        if ".well-known/oauth-protected-resource" in url:
            return httpx.Response(
                200,
                request=request,
                json={"resource": "https://mcp-oauth.test/mcp", "authorization_servers": ["https://auth.test"]},
            )
        if ".well-known/oauth-authorization-server" in url:
            return httpx.Response(
                200,
                request=request,
                json={
                    "issuer": "https://auth.test",
                    "authorization_endpoint": "https://auth.test/authorize",
                    "token_endpoint": "https://auth.test/token",
                    "registration_endpoint": "https://auth.test/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if url.endswith("/register"):
            return httpx.Response(200, request=request, json={"client_id": "studio-client"})
        return httpx.Response(404, request=request)

    monkeypatch.setattr(httpx.Client, "send", fake_send)

    _, store, _, _ = lab
    app = _platform_app(lab)
    client = TestClient(app)
    client.post(
        "/api/auth/register", json={"username": "alice", "password": PASSWORD, "claim_existing": True}
    )
    assert client.get("/api/models/catalog").status_code == 200
    mcp_conn = client.post(
        "/api/mcp/connections",
        json={"name": "OAuth", "url": "https://mcp-oauth.test/mcp", "auth": "oauth"},
    ).json()
    assert client.post(f"/api/mcp/connections/{mcp_conn['id']}/authorize").status_code == 200

    OpenRouterGenerator(LLMConfig(api_key=SecretStr("sk-test"))).complete_json("sys", {"q": "hi"})
    OpenRouterEmbedder(
        EmbeddingConfig(dimensions=2), api_key=SecretStr("sk-test")
    ).embed(["hello"])
    chunk = lab[0].chunks[0]
    OpenRouterReranker(api_key=SecretStr("sk-test")).rank(
        "q", [Hit(chunk=chunk, score=1.0)], RerankConfig(top_k=1)
    )
    ledger = Ledger(store, "r" * 32)
    from raglab.runtime import settings

    tok = settings.set({"OPENROUTER_API_KEY": "sk-test"})
    try:
        OpenRouterParser(ParseConfig(model="test/vision")).parse(b"img", "image/png", "task", "ctx", ledger)
    finally:
        settings.reset(tok)

    MCPClient({"protocol": "2025-11-25", "url": "https://mcp.test/mcp"}).rpc("tools/list")
    dec_id = save_decision(
        store, DecisionConnection(name="Jev", url="https://jev.test/decide", provider="jev")
    )["id"]

    decide(
        {"query": QueryBundle(original="hi", searches=(SearchInput(query="hi"),))},
        {"mode": "jev", "connection_id": dec_id, "decision_model": "jev-1", "prompt": "route"},
        store,
        ledger,
    )
    call_endpoint(
        EndpointTool(name="custom", description="d", url="https://tool.test/tool").model_dump(mode="json"),
        {},
    )

    assert len(seen_urls) >= 9
    assert all(c is shared for c in seen_clients)
    assert get_http_client() is shared
    close_http_clients()


def test_logout_preserves_platform_cookie_flags(lab):
    from raglab.config import PlatformConfig

    cfg = PlatformConfig(
        allowed_hosts=("127.0.0.1", "testserver"),
        allowed_origins=("https://testserver",),
        public_base_url="https://app.example.com",
        cookie_samesite="none",
        cookie_secure=True,
    )
    app = _platform_app(lab, config=cfg)
    client = TestClient(app, base_url="https://testserver")
    reg = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": PASSWORD, "claim_existing": True},
        headers={"Origin": "https://testserver"},
    )
    assert reg.status_code == 200
    resp = client.post("/api/account/logout", headers={"Origin": "https://testserver"})
    assert resp.status_code == 200
    cookie_header = resp.headers.get("set-cookie", "").lower()
    assert "httponly" in cookie_header
    assert "samesite=none" in cookie_header
    assert "secure" in cookie_header
