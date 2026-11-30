"""Integration tests for MCP OAuth real-browser callback, error reporting, and connection CRUD resilience."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from raglab.agent_tools import Connection, save_connection
from raglab.agent_tools import connection as load_mcp_connection
from raglab.api import create_app as create_workspace_app
from raglab.mcp_oauth import raw_connection, store_tokens
from raglab.platform import create_app as create_platform_app
from raglab.storage import write_json

PASSWORD = "test-password-12345"


def _register(client: TestClient, username: str = "alice") -> dict:
    res = client.post("/api/auth/register", json={"username": username, "password": PASSWORD})
    assert res.status_code == 200, res.text
    return res


def _authorize_state(client: TestClient, conn_id: str) -> str:
    res = client.post(f"/api/mcp/connections/{conn_id}/authorize")
    assert res.status_code == 200, res.text
    return parse_qs(urlsplit(res.json()["authorization_url"]).query)["state"][0]


def _platform_app(lab, **kwargs):
    _, store, counter, _ = lab
    return create_platform_app(
        store.root,
        workspace_factory=lambda root, tok: create_workspace_app(root, tok, counter=counter),
        **kwargs,
    )


def _mock_oauth_transport(
    *,
    protected_resource: dict | None = None,
    auth_server: dict | None = None,
    register_payload: dict | None = None,
    token_handler=None,
):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if ".well-known/oauth-protected-resource" in path:
            body = (
                protected_resource
                if protected_resource is not None
                else {
                    "resource": "https://mcp.test/mcp",
                    "authorization_servers": ["https://auth.test"],
                    "scopes_supported": ["read"],
                }
            )
            return httpx.Response(200, json=body)
        if ".well-known/oauth-authorization-server" in path:
            body = (
                auth_server
                if auth_server is not None
                else {
                    "issuer": "https://auth.test",
                    "authorization_endpoint": "https://auth.test/authorize",
                    "token_endpoint": "https://auth.test/token",
                    "registration_endpoint": "https://auth.test/register",
                    "code_challenge_methods_supported": ["S256"],
                }
            )
            return httpx.Response(200, json=body)
        if path == "/register":
            return httpx.Response(
                200,
                json=register_payload if register_payload is not None else {"client_id": "studio-client"},
            )
        if path == "/token" and token_handler is not None:
            return token_handler(request)
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handler)


def test_cross_site_oauth_callback_preserves_samesite_lax_session_and_completes_pkce(lab, monkeypatch):
    real_client = httpx.Client
    token_requests: list[dict[str, list[str]]] = []

    def on_token(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        token_requests.append(form)
        return httpx.Response(
            200,
            json={"access_token": "secret-access-1", "refresh_token": "secret-refresh-1", "expires_in": 3600},
        )

    transport = _mock_oauth_transport(token_handler=on_token)
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )

    app = _platform_app(lab)
    client = TestClient(app)
    reg = client.post("/api/auth/register", json={"username": "alice", "password": PASSWORD})
    assert reg.status_code == 200
    cookie_header = reg.headers.get("set-cookie", "").lower()
    assert "samesite=lax" in cookie_header
    assert "samesite=strict" not in cookie_header

    created = client.post(
        "/api/mcp/connections",
        json={"name": "Linear", "url": "https://mcp.test/mcp", "auth": "oauth", "provider": "linear"},
    )
    assert created.status_code == 200, created.text
    conn_id = created.json()["id"]
    assert created.json()["authorized"] is False

    started = client.post(f"/api/mcp/connections/{conn_id}/authorize")
    assert started.status_code == 200, started.text
    query_params = parse_qs(urlsplit(started.json()["authorization_url"]).query)
    assert query_params["code_challenge_method"] == ["S256"]
    challenge = query_params["code_challenge"][0]
    state = query_params["state"][0]

    # Simulate cross-site top-level GET redirect back from external OAuth provider
    callback = client.get(
        f"/api/mcp/oauth/callback?state={state}&code=auth-code-123",
        headers={"Referer": "https://auth.test/", "Sec-Fetch-Site": "cross-site"},
    )
    assert callback.status_code == 200, callback.text
    assert "Connessione autorizzata" in callback.text

    # State is strictly one-time
    replay = client.get(f"/api/mcp/oauth/callback?state={state}&code=auth-code-123")
    assert replay.status_code == 400

    # PKCE verifier sent to /token matches the S256 challenge sent in /authorize
    assert len(token_requests) == 1
    verifier = token_requests[0]["code_verifier"][0]
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    assert expected_challenge == challenge

    listed = client.get("/api/mcp/connections")
    assert listed.status_code == 200
    assert listed.json()[0]["authorized"] is True
    assert "secret-access-1" not in listed.text


@pytest.mark.parametrize("expires_in", [None, "", "invalid", -10, True])
def test_oauth_callback_and_store_tokens_handle_null_missing_and_invalid_expires_in(
    lab, monkeypatch, expires_in
):
    _, store, _, _ = lab
    real_client = httpx.Client

    def on_token(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "tok-null-exp", "expires_in": expires_in})

    transport = _mock_oauth_transport(token_handler=on_token)
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )

    app = _platform_app(lab)
    client = TestClient(app)
    _register(client)
    conn = client.post(
        "/api/mcp/connections",
        json={"name": "Notion", "url": "https://mcp.test/mcp", "auth": "oauth", "provider": "notion"},
    ).json()
    state = _authorize_state(client, conn["id"])

    callback = client.get(f"/api/mcp/oauth/callback?state={state}&code=ok")
    assert callback.status_code == 200, callback.text
    assert client.get("/api/mcp/connections").json()[0]["authorized"] is True

    # Also verify direct store_tokens fallback when expires_in is omitted entirely
    direct_id = save_connection(store, Connection(name="Direct", url="https://mcp.test/mcp", auth="oauth"))[
        "id"
    ]
    before = time.time()
    stored = store_tokens(
        store,
        direct_id,
        {"client_id": "c", "token_endpoint": "https://auth.test/token"},
        {"access_token": "tok-missing-exp"},
    )
    assert stored["expires_at"] >= before + 3500
    assert stored["expires_at"] <= before + 3660


def test_oauth_authorize_preserves_specific_configuration_and_provider_errors(lab, monkeypatch):
    real_client = httpx.Client
    app = _platform_app(lab)
    client = TestClient(app)
    _register(client)

    # 1. Missing Client ID when provider has no registration_endpoint
    transport = _mock_oauth_transport(
        auth_server={
            "issuer": "https://auth.test",
            "authorization_endpoint": "https://auth.test/authorize",
            "token_endpoint": "https://auth.test/token",
            "code_challenge_methods_supported": ["S256"],
        }
    )
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )
    gmail = client.post(
        "/api/mcp/connections",
        json={"name": "Gmail", "url": "https://mcp.test/mcp", "auth": "oauth", "provider": "gmail"},
    ).json()
    res = client.post(f"/api/mcp/connections/{gmail['id']}/authorize")
    assert res.status_code == 422
    assert "Client ID" in res.json()["detail"]
    assert "inseriscilo" in res.json()["detail"]

    # 2. Missing PKCE S256
    transport_no_pkce = _mock_oauth_transport(
        auth_server={
            "issuer": "https://auth.test",
            "authorization_endpoint": "https://auth.test/authorize",
            "token_endpoint": "https://auth.test/token",
            "code_challenge_methods_supported": ["plain"],
        }
    )
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport_no_pkce, **kwargs),
    )
    res = client.post(f"/api/mcp/connections/{gmail['id']}/authorize")
    assert res.status_code == 422
    assert "PKCE S256" in res.json()["detail"]

    # 3. Resource mismatch
    transport_mismatch = _mock_oauth_transport(
        protected_resource={
            "resource": "https://other.test/mcp",
            "authorization_servers": ["https://auth.test"],
        }
    )
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport_mismatch, **kwargs),
    )
    res = client.post(f"/api/mcp/connections/{gmail['id']}/authorize")
    assert res.status_code == 422
    assert "risorsa" in res.json()["detail"].lower()

    # 4. Non-HTTPS metadata URL
    transport_http = _mock_oauth_transport(
        protected_resource={
            "resource": "https://mcp.test/mcp",
            "authorization_servers": ["http://auth.insecure.test"],
        }
    )
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport_http, **kwargs),
    )
    res = client.post(f"/api/mcp/connections/{gmail['id']}/authorize")
    assert res.status_code == 422
    assert "HTTPS" in res.json()["detail"]

    # 5. Dynamic client registration HTTP error detail preserved
    def reg_error_handler(request: httpx.Request) -> httpx.Response:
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
        return httpx.Response(
            400,
            json={"error": "invalid_redirect_uri", "error_description": "Redirect URI rejected"},
        )

    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(reg_error_handler), **kwargs),
    )
    res = client.post(f"/api/mcp/connections/{gmail['id']}/authorize")
    assert res.status_code == 422
    detail = res.json()["detail"]
    assert "400" in detail
    assert "invalid_redirect_uri" in detail
    assert "Redirect URI rejected" in detail


def test_oauth_callback_and_refresh_preserve_provider_error_and_status(lab, monkeypatch):
    _, store, _, _ = lab
    real_client = httpx.Client

    def on_token(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        if form.get("code") == ["expired-code"]:
            return httpx.Response(
                400,
                json={"error": "invalid_grant", "error_description": "Authorization code expired"},
            )
        if form.get("grant_type") == ["refresh_token"]:
            return httpx.Response(
                401,
                json={"error": "invalid_grant", "error_description": "Refresh token revoked"},
            )
        return httpx.Response(
            200,
            json={"access_token": "initial-tok", "refresh_token": "ref-tok", "expires_in": 3600},
        )

    transport = _mock_oauth_transport(token_handler=on_token)
    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=transport, **kwargs),
    )

    app = _platform_app(lab)
    client = TestClient(app)
    _register(client)
    conn = client.post(
        "/api/mcp/connections",
        json={"name": "Notion", "url": "https://mcp.test/mcp", "auth": "oauth"},
    ).json()

    # 1. Callback query error + error_description preserved (and HTML-escaped)
    s1 = _authorize_state(client, conn["id"])
    denied = client.get(
        f"/api/mcp/oauth/callback?state={s1}&error=access_denied&error_description=User+%3Cdenied%3E+consent"
    )
    assert denied.status_code == 400
    assert "access_denied" in denied.text
    assert "User &lt;denied&gt; consent" in denied.text

    # 2. Token exchange HTTP error preserves status + error + error_description
    s2 = _authorize_state(client, conn["id"])
    failed_exchange = client.get(f"/api/mcp/oauth/callback?state={s2}&code=expired-code")
    assert failed_exchange.status_code == 422
    detail = failed_exchange.json()["detail"]
    assert "400" in detail
    assert "invalid_grant" in detail
    assert "Authorization code expired" in detail

    # 3. Complete valid flow, force expiry, verify refresh error preserves status + provider detail
    s3 = _authorize_state(client, conn["id"])
    assert client.get(f"/api/mcp/oauth/callback?state={s3}&code=valid-code").status_code == 200

    # Expire the token in the user's workspace store and verify refresh error details
    from raglab.storage import Store

    user = app.state.accounts.login("alice", PASSWORD)
    user_store = Store(app.state.accounts.workspace(user))
    value, path, cipher = raw_connection(user_store, conn["id"])
    oauth = json.loads(cipher.decrypt(value["oauth_secret"].encode()))
    oauth["expires_at"] = 0
    value["oauth_secret"] = cipher.encrypt(json.dumps(oauth).encode()).decode()
    write_json(path, value)

    with pytest.raises(ValueError) as exc_info:
        load_mcp_connection(user_store, conn["id"], private=True)
    msg = str(exc_info.value)
    assert "401" in msg
    assert "invalid_grant" in msg
    assert "Refresh token revoked" in msg


def test_connection_and_endpoint_listing_skip_stray_files_and_sort_deterministically(lab):
    _, store, _, _ = lab
    app = _platform_app(lab)
    client = TestClient(app)
    _register(client)
    user = app.state.accounts.login("alice", PASSWORD)
    ws_root = app.state.accounts.workspace(user)

    # Create 2 valid items per registry (in reverse alphabetical order to test deterministic sorting)
    mcp_b = client.post(
        "/api/mcp/connections",
        json={"name": "Zeta MCP", "url": "https://zeta.test/mcp", "auth": "bearer"},
    ).json()
    mcp_a = client.post(
        "/api/mcp/connections",
        json={"name": "Alpha MCP", "url": "https://alpha.test/mcp", "auth": "bearer"},
    ).json()

    dec_b = client.post(
        "/api/decisions/connections",
        json={"name": "Zeta Jev", "url": "https://api.typesafe.ai/v1/systemone", "provider": "jev"},
    ).json()
    dec_a = client.post(
        "/api/decisions/connections",
        json={"name": "Alpha Laya", "url": "http://127.0.0.1:8001/v1/systemone", "provider": "laya"},
    ).json()

    ep_b = client.post(
        "/api/tools/endpoints",
        json={"name": "zeta_tool", "description": "Zeta", "url": "http://127.0.0.1:8766/zeta"},
    ).json()
    ep_a = client.post(
        "/api/tools/endpoints",
        json={"name": "alpha_tool", "description": "Alpha", "url": "http://127.0.0.1:8766/alpha"},
    ).json()

    # Drop stray, malformed, wrong-shape, and directory ".json" artifacts into all three folders
    for folder in (".mcp-connections", ".decision-connections", ".endpoint-tools"):
        target = ws_root / folder
        (target / "notes.json").write_text('{"note": "stray"}', encoding="utf-8")
        (target / ("a" * 32 + ".json")).write_text("{not valid json", encoding="utf-8")
        (target / ("b" * 32 + ".json")).write_text("[]", encoding="utf-8")
        (target / ("c" * 32 + ".json")).write_text("{}", encoding="utf-8")
        (target / ("d" * 32 + ".json")).mkdir(exist_ok=True)

    mcp_list = client.get("/api/mcp/connections")
    assert mcp_list.status_code == 200, mcp_list.text
    assert [c["id"] for c in mcp_list.json()] == [mcp_a["id"], mcp_b["id"]]

    dec_list = client.get("/api/decisions/connections")
    assert dec_list.status_code == 200, dec_list.text
    assert [c["id"] for c in dec_list.json()] == [dec_a["id"], dec_b["id"]]

    ep_list = client.get("/api/tools/endpoints")
    assert ep_list.status_code == 200, ep_list.text
    assert [t["id"] for t in ep_list.json()] == [ep_a["id"], ep_b["id"]]


def test_delete_endpoints_for_mcp_decisions_and_endpoint_tools(lab):
    app = _platform_app(lab)
    client = TestClient(app)
    _register(client)

    mcp = client.post(
        "/api/mcp/connections",
        json={"name": "ToDelete", "url": "https://mcp.test/mcp", "auth": "bearer"},
    ).json()
    assert client.delete(f"/api/mcp/connections/{mcp['id']}").json() == {"deleted": True}
    assert client.delete(f"/api/mcp/connections/{mcp['id']}").status_code == 404
    assert client.get("/api/mcp/connections").json() == []

    dec = client.post(
        "/api/decisions/connections",
        json={"name": "ToDeleteJev", "url": "https://api.typesafe.ai/v1/systemone", "provider": "jev"},
    ).json()
    assert client.delete(f"/api/decisions/connections/{dec['id']}").json() == {"deleted": True}
    assert client.delete(f"/api/decisions/connections/{dec['id']}").status_code == 404
    assert client.get("/api/decisions/connections").json() == []

    ep = client.post(
        "/api/tools/endpoints",
        json={"name": "to_delete", "description": "Temp", "url": "http://127.0.0.1:8766/temp"},
    ).json()
    assert client.delete(f"/api/tools/endpoints/{ep['id']}").json() == {"deleted": True}
    assert client.delete(f"/api/tools/endpoints/{ep['id']}").status_code == 404
    assert client.get("/api/tools/endpoints").json() == []
