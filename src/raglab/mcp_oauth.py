"""MCP catalog and OAuth authorization-code + PKCE, scoped to the current workspace."""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from raglab.config import PlatformConfig
from raglab.http_client import pooled_client
from raglab.secrets import SecretStore
from raglab.storage import write_json

CATALOG = [
    {
        "id": "gmail",
        "name": "Gmail",
        "url": "https://gmailmcp.googleapis.com/mcp/v1",
        "description": (
            "Cerca email, leggi thread e gestisci bozze. Anteprima Google Workspace: abilita "
            "Gmail MCP API nel progetto Google."
        ),
        "docs": "https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server",
        "auth": "oauth",
        "needs_client": True,
        "scope": "https://www.googleapis.com/auth/gmail.readonly",
    },
    {
        "id": "notion",
        "name": "Notion",
        "url": "https://mcp.notion.com/mcp",
        "description": "Pagine, database e ricerca nel workspace.",
        "docs": "https://developers.notion.com/docs/mcp",
        "auth": "oauth",
        "needs_client": False,
        "scope": "",
    },
    {
        "id": "linear",
        "name": "Linear",
        "url": "https://mcp.linear.app/mcp/readonly",
        "description": "Issue, progetti e documenti. Endpoint iniziale di sola lettura.",
        "docs": "https://linear.app/docs/mcp",
        "auth": "oauth",
        "needs_client": False,
        "scope": "read",
    },
    {
        "id": "github",
        "name": "GitHub",
        "url": "https://api.githubcopilot.com/mcp/",
        "description": "Repository, issue e pull request. Usa un token GitHub con i permessi necessari.",
        "docs": "https://github.com/github/github-mcp-server",
        "auth": "bearer",
        "needs_client": False,
        "scope": "",
    },
]


def checked_url(value):
    parsed = urlsplit(value)
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or (
            parsed.scheme != "https"
            and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"})
        )
    ):
        raise ValueError("OAuth richiede URL HTTPS (HTTP è consentito per localhost)")
    return value


def fetch_json(client, url, **kwargs):
    checked_url(url)
    with client.stream("POST" if kwargs else "GET", url, **kwargs) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > 1024 * 1024:
                raise ValueError("Metadati OAuth oltre 1 MiB")
    return json.loads(data)


def raw_connection(store, identifier):
    from raglab.agent_tools import _directory, connection

    connection(store, identifier)
    path = _directory(store) / f"{identifier}.json"
    return (
        json.loads(path.read_text(encoding="utf-8")),
        path,
        SecretStore(_directory(store) / "master.key").fernet,
    )


def token_request(client, oauth, data):
    data = {**data, "client_id": oauth["client_id"]}
    if oauth.get("resource"):
        data["resource"] = oauth["resource"]
    if oauth.get("client_secret") and oauth.get("token_auth_method") == "client_secret_basic":
        return fetch_json(
            client,
            oauth["token_endpoint"],
            data=data,
            auth=httpx.BasicAuth(oauth["client_id"], oauth["client_secret"]),
        )
    if oauth.get("client_secret"):
        data["client_secret"] = oauth["client_secret"]
    return fetch_json(client, oauth["token_endpoint"], data=data)


def store_tokens(store, identifier, oauth, tokens):
    if (
        not isinstance(tokens.get("access_token"), str)
        or not tokens["access_token"]
        or tokens.get("token_type", "Bearer").lower() != "bearer"
    ):
        raise ValueError("Il provider non ha restituito un token Bearer valido")
    value, path, cipher = raw_connection(store, identifier)
    oauth = {**oauth, **tokens, "expires_at": time.time() + float(tokens.get("expires_in", 3600))}
    value["oauth_secret"] = cipher.encrypt(json.dumps(oauth).encode()).decode()
    write_json(path, value)
    return oauth


def access_token(store, value):
    if not value.get("oauth_secret"):
        raise ValueError("Autorizza questa connessione MCP con Accedi al servizio")
    _, _, cipher = raw_connection(store, value["id"])
    oauth = json.loads(cipher.decrypt(value["oauth_secret"].encode()))
    if oauth["expires_at"] <= time.time() + 30:
        if not oauth.get("refresh_token"):
            raise ValueError("Accesso MCP scaduto: accedi nuovamente al servizio")
        try:
            with pooled_client(timeout=20, follow_redirects=False, client_cls=httpx.Client) as client:
                tokens = token_request(
                    client, oauth, {"grant_type": "refresh_token", "refresh_token": oauth["refresh_token"]}
                )
            oauth = store_tokens(store, value["id"], oauth, tokens)
        except (httpx.HTTPError, ValueError, KeyError):
            raise ValueError("Non è stato possibile rinnovare l’accesso MCP: accedi nuovamente") from None
    return oauth["access_token"]


def discover(client, url):
    parsed = urlsplit(checked_url(url))
    origin = f"{parsed.scheme}://{parsed.netloc}"
    with client.stream("GET", url, headers={"Accept": "application/json, text/event-stream"}) as probe:
        challenge = probe.headers.get("www-authenticate", "")
    match = re.search(r'resource_metadata="([^"]+)"', challenge)
    scope = re.search(r'scope="([^"]+)"', challenge)
    paths = (
        [match[1]]
        if match
        else [
            origin + "/.well-known/oauth-protected-resource" + parsed.path,
            origin + "/.well-known/oauth-protected-resource",
        ]
    )
    metadata = None
    for path in dict.fromkeys(paths):
        try:
            metadata = fetch_json(client, path)
            break
        except (httpx.HTTPError, ValueError):
            continue
    if not metadata or not metadata.get("authorization_servers"):
        raise ValueError("Il server non pubblica i metadati OAuth MCP. Usa un token Bearer o verifica l’URL.")
    resource = metadata.get("resource", url)
    if resource.rstrip("/") != url.rstrip("/"):
        raise ValueError("La risorsa nei metadati OAuth non corrisponde al server selezionato")
    issuer = checked_url(metadata["authorization_servers"][0]).rstrip("/")
    issuer_parts = urlsplit(issuer)
    auth_origin = f"{issuer_parts.scheme}://{issuer_parts.netloc}"
    endpoints = [
        auth_origin + "/.well-known/oauth-authorization-server" + issuer_parts.path,
        auth_origin + "/.well-known/openid-configuration" + issuer_parts.path,
        issuer + "/.well-known/openid-configuration",
    ]
    for endpoint in dict.fromkeys(endpoints):
        try:
            auth = fetch_json(client, endpoint)
            if auth.get("issuer", "").rstrip("/") != issuer:
                continue
            if "S256" not in auth.get("code_challenge_methods_supported", []):
                raise ValueError("Il server OAuth non dichiara PKCE S256")
            checked_url(auth["authorization_endpoint"])
            checked_url(auth["token_endpoint"])
            return auth, resource, scope[1] if scope else " ".join(metadata.get("scopes_supported", []))
        except (httpx.HTTPError, KeyError):
            continue
    raise ValueError("Metadati del servizio di autorizzazione non disponibili")


def install(app, store, *, config: PlatformConfig | None = None):
    pending, pending_lock = {}, threading.Lock()

    @app.get("/api/mcp/catalog")
    def catalog():
        return CATALOG

    @app.post("/api/mcp/connections/{identifier}/authorize")
    def authorize(identifier: str, request: Request):
        try:
            value, _, cipher = raw_connection(store, identifier)
            if value.get("auth") != "oauth":
                raise ValueError("Questa connessione usa un token Bearer")
            platform_config = (
                getattr(request.app.state, "config", None) or config or PlatformConfig.from_env()
            )
            base_url = platform_config.public_base_url or str(request.base_url).rstrip("/")
            redirect = base_url.rstrip("/") + "/api/mcp/oauth/callback"
            with pooled_client(timeout=20, follow_redirects=False, client_cls=httpx.Client) as client:
                auth, resource, scope = discover(client, value["url"])
                client_id = value.get("client_id", "")
                client_secret = (
                    cipher.decrypt(value["client_secret_encrypted"].encode()).decode()
                    if value.get("client_secret_encrypted")
                    else ""
                )
                if not client_id:
                    if not auth.get("registration_endpoint"):
                        raise ValueError(
                            "Questo servizio richiede un Client ID OAuth: inseriscilo nella connessione"
                        )
                    registered = fetch_json(
                        client,
                        auth["registration_endpoint"],
                        json={
                            "client_name": "AI Studio",
                            "redirect_uris": [redirect],
                            "grant_types": ["authorization_code", "refresh_token"],
                            "response_types": ["code"],
                            "token_endpoint_auth_method": "none",
                        },
                    )
                    client_id = registered["client_id"]
                    client_secret = registered.get("client_secret", "")
            state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            )
            oauth = {
                "client_id": client_id,
                "client_secret": client_secret,
                "token_endpoint": auth["token_endpoint"],
                "resource": resource,
                "token_auth_method": "client_secret_basic"
                if client_secret
                and "client_secret_post" not in auth.get("token_endpoint_auth_methods_supported", [])
                else "client_secret_post",
            }
            with pending_lock:
                for key in list(pending):
                    if pending[key]["expires"] < time.time():
                        del pending[key]
                pending[state] = {
                    "id": identifier,
                    "verifier": verifier,
                    "redirect": redirect,
                    "expires": time.time() + 600,
                    "oauth": oauth,
                }
            query = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "resource": resource,
                "scope": value.get("scope") or scope,
            }
            if value.get("provider") == "gmail":
                query.update(access_type="offline", prompt="consent")
            return {
                "authorization_url": auth["authorization_endpoint"]
                + ("&" if "?" in auth["authorization_endpoint"] else "?")
                + urlencode(query),
                "redirect_uri": redirect,
            }
        except (ValueError, KeyError, httpx.HTTPError):
            raise HTTPException(
                422,
                (
                    "Accesso OAuth non avviato. Controlla URL, Client ID e metadati del servizio; "
                    "per Gmail abilita prima il server MCP nel progetto Google."
                ),
            ) from None

    @app.get("/api/mcp/oauth/callback")
    def callback(state: str = "", code: str = "", error: str = ""):
        with pending_lock:
            item = pending.pop(state, None)
        if not item or item["expires"] < time.time():
            raise HTTPException(400, "Autorizzazione scaduta o non appartenente a questo account")
        if error or not code:
            return HTMLResponse(
                (
                    "<h1>Accesso non autorizzato</h1><p>Puoi chiudere questa finestra e riprovare "
                    "dal nodo MCP.</p>"
                ),
                status_code=400,
            )
        try:
            with pooled_client(timeout=20, follow_redirects=False, client_cls=httpx.Client) as client:
                tokens = token_request(
                    client,
                    item["oauth"],
                    {
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": item["redirect"],
                        "code_verifier": item["verifier"],
                    },
                )
            store_tokens(store, item["id"], item["oauth"], tokens)
            return HTMLResponse(
                "<h1>Connessione autorizzata</h1><p>Torna ad AI Studio e premi Aggiorna "
                'connessioni.</p><a href="/">Apri AI Studio</a>'
            )
        except (httpx.HTTPError, ValueError, KeyError):
            raise HTTPException(
                422, "Il servizio non ha completato l’accesso. Riprova dalla connessione MCP."
            ) from None
