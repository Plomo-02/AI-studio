"""MCP catalog and OAuth authorization-code + PKCE, scoped to the current workspace."""

import base64
import hashlib
import html
import json
import math
import re
import secrets
import threading
import time
from typing import Literal
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from raglab.config import PlatformConfig
from raglab.http_client import pooled_client
from raglab.i18n import get_locale, tr
from raglab.secrets import SecretStore
from raglab.storage import write_json

_MCP_DESCRIPTIONS_EN = {
    "gmail": (
        "Search emails, read threads, and manage drafts. Google Workspace preview: "
        "enable Gmail MCP API in your Google project."
    ),
    "notion": "Pages, databases, and workspace search.",
    "linear": "Issues, projects, and documents. Read-only starter endpoint.",
    "github": "Repositories, issues, and pull requests. Uses a GitHub token with the required scopes.",
}


def mcp_catalog(locale: str | None = None) -> list[dict]:
    """Return MCP preset catalog localized for the requested or current UI locale."""
    resolved = locale if locale in {"en", "it"} else get_locale()
    if resolved == "it":
        return [dict(item) for item in CATALOG]
    return [
        {**item, "description": _MCP_DESCRIPTIONS_EN.get(item["id"], item["description"])}
        for item in CATALOG
    ]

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
        raise ValueError(
            tr(
                "OAuth richiede URL HTTPS (HTTP è consentito per localhost)",
                "OAuth requires an HTTPS URL (HTTP is allowed for localhost)",
            )
        )
    return value


def _format_http_error(error: httpx.HTTPError) -> str:
    """Format an httpx error preserving HTTP status and OAuth error/error_description details."""
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        status = response.status_code
        detail = ""
        try:
            body = response.content
            if body:
                try:
                    payload = json.loads(body)
                    if isinstance(payload, dict):
                        err = str(payload.get("error") or "").strip()
                        desc = str(payload.get("error_description") or "").strip()
                        msg = str(payload.get("detail") or payload.get("message") or "").strip()
                        if err and desc:
                            detail = f"{err}: {desc}"
                        else:
                            detail = desc or err or msg
                except (ValueError, UnicodeDecodeError):
                    text = body.decode("utf-8", errors="replace").strip()
                    if text:
                        detail = text[:200]
        except Exception:
            detail = ""
        return f"HTTP {status}: {detail}" if detail else f"HTTP {status}"
    detail = str(error).strip()
    return f"{type(error).__name__}: {detail}" if detail else type(error).__name__


def fetch_json(client, url, **kwargs):
    checked_url(url)
    with client.stream("POST" if kwargs else "GET", url, **kwargs) as response:
        if response.is_error:
            err_data = bytearray()
            for chunk in response.iter_bytes():
                err_data.extend(chunk)
                if len(err_data) >= 64 * 1024:
                    break
            httpx.Response(
                response.status_code,
                headers=response.headers,
                content=bytes(err_data),
                request=response.request,
            ).raise_for_status()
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


def _parse_expires_in(raw: object, default: float = 3600.0) -> float:
    """Parse OAuth `expires_in` seconds, falling back to `default` when missing or invalid."""
    if raw is None or isinstance(raw, bool):
        return default
    if not isinstance(raw, (int, float, str)):
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value <= 0:
        return default
    return value


def store_tokens(store, identifier, oauth, tokens):
    if tokens.get("error"):
        err = str(tokens.get("error"))
        desc = str(tokens.get("error_description") or "").strip()
        detail = f"{err}: {desc}" if desc else err
        raise ValueError(
            tr(
                f"Il provider OAuth ha restituito un errore: {detail}",
                f"OAuth provider returned an error: {detail}",
            )
        )
    if (
        not isinstance(tokens.get("access_token"), str)
        or not tokens["access_token"]
        or (tokens.get("token_type") or "Bearer").lower() != "bearer"
    ):
        raise ValueError(
            tr(
                "Il provider non ha restituito un token Bearer valido",
                "Provider did not return a valid Bearer token",
            )
        )
    value, path, cipher = raw_connection(store, identifier)
    ttl = _parse_expires_in(tokens.get("expires_in"), default=3600.0)
    oauth = {**oauth, **tokens, "expires_at": time.time() + ttl}
    value["oauth_secret"] = cipher.encrypt(json.dumps(oauth).encode()).decode()
    write_json(path, value)
    return oauth


def access_token(store, value):
    if not value.get("oauth_secret"):
        raise ValueError(
            tr(
                "Autorizza questa connessione MCP con Accedi al servizio",
                "Authorize this MCP connection via Sign in",
            )
        )
    _, _, cipher = raw_connection(store, value["id"])
    oauth = json.loads(cipher.decrypt(value["oauth_secret"].encode()))
    if oauth["expires_at"] <= time.time() + 30:
        if not oauth.get("refresh_token"):
            raise ValueError(
                tr(
                    "Accesso MCP scaduto: accedi nuovamente al servizio",
                    "MCP access expired: sign in again",
                )
            )
        try:
            with pooled_client(timeout=20, follow_redirects=False, client_cls=httpx.Client) as client:
                tokens = token_request(
                    client, oauth, {"grant_type": "refresh_token", "refresh_token": oauth["refresh_token"]}
                )
            oauth = store_tokens(store, value["id"], oauth, tokens)
        except ValueError as err:
            raise ValueError(
                tr(
                    f"Non è stato possibile rinnovare l’accesso MCP ({err}): accedi nuovamente",
                    f"Could not refresh MCP access ({err}): sign in again",
                )
            ) from None
        except KeyError as err:
            raise ValueError(
                tr(
                    f"Non è stato possibile rinnovare l’accesso MCP (campo mancante {err}): "
                    "accedi nuovamente",
                    f"Could not refresh MCP access (missing field {err}): sign in again",
                )
            ) from None
        except httpx.HTTPError as err:
            detail = _format_http_error(err)
            raise ValueError(
                tr(
                    f"Non è stato possibile rinnovare l’accesso MCP ({detail}): accedi nuovamente",
                    f"Could not refresh MCP access ({detail}): sign in again",
                )
            ) from None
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
    last_resource_error = ""
    for path in dict.fromkeys(paths):
        try:
            metadata = fetch_json(client, path)
            break
        except httpx.HTTPError as err:
            last_resource_error = _format_http_error(err)
            continue
        except ValueError as err:
            last_resource_error = str(err)
            continue
    if not metadata or not metadata.get("authorization_servers"):
        detail = f" ({last_resource_error})" if last_resource_error else ""
        raise ValueError(
            tr(
                f"Il server non pubblica i metadati OAuth MCP{detail}. Usa un token Bearer o verifica l’URL.",
                f"Server does not publish MCP OAuth metadata{detail}. Use a Bearer token or check the URL.",
            )
        )
    resource = metadata.get("resource") or url
    if resource.rstrip("/") != url.rstrip("/"):
        raise ValueError(
            tr(
                f"La risorsa nei metadati OAuth ({resource}) non corrisponde al server selezionato ({url})",
                f"OAuth metadata resource ({resource}) does not match the selected server ({url})",
            )
        )
    issuer = checked_url(metadata["authorization_servers"][0]).rstrip("/")
    issuer_parts = urlsplit(issuer)
    auth_origin = f"{issuer_parts.scheme}://{issuer_parts.netloc}"
    endpoints = [
        auth_origin + "/.well-known/oauth-authorization-server" + issuer_parts.path,
        auth_origin + "/.well-known/openid-configuration" + issuer_parts.path,
        issuer + "/.well-known/openid-configuration",
    ]
    last_auth_error = ""
    for endpoint in dict.fromkeys(endpoints):
        try:
            auth = fetch_json(client, endpoint)
            if not isinstance(auth, dict):
                last_auth_error = tr("metadati non JSON object", "metadata is not a JSON object")
                continue
            found_issuer = (auth.get("issuer") or "").rstrip("/")
            if found_issuer != issuer:
                last_auth_error = f"issuer mismatch ({found_issuer!r} != {issuer!r})"
                continue
            if "S256" not in (auth.get("code_challenge_methods_supported") or []):
                raise ValueError(
                    tr("Il server OAuth non dichiara PKCE S256", "OAuth server does not advertise PKCE S256")
                )
            checked_url(auth["authorization_endpoint"])
            checked_url(auth["token_endpoint"])
            return auth, resource, scope[1] if scope else " ".join(metadata.get("scopes_supported") or [])
        except httpx.HTTPError as err:
            last_auth_error = _format_http_error(err)
            continue
        except KeyError as err:
            last_auth_error = tr(f"campo mancante {err}", f"missing field {err}")
            continue
        except json.JSONDecodeError as err:
            last_auth_error = tr(f"JSON non valido ({err.msg})", f"invalid JSON ({err.msg})")
            continue
    detail = f" ({last_auth_error})" if last_auth_error else ""
    raise ValueError(
        tr(
            f"Metadati del servizio di autorizzazione non disponibili{detail}",
            f"Authorization server metadata unavailable{detail}",
        )
    )


def install(app, store, *, config: PlatformConfig | None = None):
    pending = {}
    pending_lock = threading.RLock()

    @app.get("/api/mcp/catalog")
    def catalog(locale: Literal["en", "it"] | None = None):
        return mcp_catalog(locale)

    @app.post("/api/mcp/connections/{identifier}/authorize")
    def authorize(identifier: str, request: Request):
        try:
            value, _, cipher = raw_connection(store, identifier)
            if value.get("auth") != "oauth":
                raise ValueError(
                    tr("Questa connessione usa un token Bearer", "This connection uses a Bearer token")
                )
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
                            tr(
                                "Questo servizio richiede un Client ID OAuth: inseriscilo nella connessione",
                                "This service requires an OAuth Client ID: enter it in the connection",
                            )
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
                and "client_secret_post" not in (auth.get("token_endpoint_auth_methods_supported") or [])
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
        except ValueError as err:
            raise HTTPException(422, str(err)) from None
        except KeyError as err:
            raise HTTPException(
                422,
                tr(
                    f"Metadati OAuth incompleti: campo mancante {err}",
                    f"Incomplete OAuth metadata: missing field {err}",
                ),
            ) from None
        except httpx.HTTPError as err:
            raise HTTPException(
                422,
                tr(
                    f"Accesso OAuth non avviato: {_format_http_error(err)}",
                    f"OAuth sign-in failed to start: {_format_http_error(err)}",
                ),
            ) from None

    @app.get("/api/mcp/oauth/callback")
    def callback(state: str = "", code: str = "", error: str = "", error_description: str = ""):
        with pending_lock:
            item = pending.pop(state, None)
        if not item or item["expires"] < time.time():
            raise HTTPException(
                400,
                tr(
                    "Autorizzazione scaduta o non appartenente a questo account",
                    "Authorization expired or does not belong to this workspace",
                ),
            )
        if error or not code:
            detail_parts = [part for part in (error.strip(), error_description.strip()) if part]
            detail_html = (
                f"<p>{tr('Dettaglio provider', 'Provider detail')}: "
                f"{html.escape(' — '.join(detail_parts))}</p>"
                if detail_parts
                else ""
            )
            denied_title = tr("Accesso non autorizzato", "Access denied")
            denied_body = tr(
                "Puoi chiudere questa finestra e riprovare dal nodo MCP.",
                "You can close this window and retry from the MCP node.",
            )
            return HTMLResponse(
                f"<h1>{denied_title}</h1>{detail_html}<p>{denied_body}</p>",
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
            ok_title = tr("Connessione autorizzata", "Connection authorized")
            ok_body = tr(
                "Torna ad AI Studio e premi Aggiorna connessioni.",
                "Return to AI Studio and click Refresh connections.",
            )
            ok_link = tr("Apri AI Studio", "Open AI Studio")
            return HTMLResponse(f'<h1>{ok_title}</h1><p>{ok_body}</p><a href="/">{ok_link}</a>')
        except ValueError as err:
            raise HTTPException(422, str(err)) from None
        except KeyError as err:
            raise HTTPException(
                422,
                tr(
                    f"Risposta token OAuth incompleta: campo mancante {err}",
                    f"Incomplete OAuth token response: missing field {err}",
                ),
            ) from None
        except httpx.HTTPError as err:
            raise HTTPException(
                422,
                tr(
                    f"Il servizio non ha completato l’accesso ({_format_http_error(err)}). "
                    "Riprova dalla connessione MCP.",
                    f"Service did not complete sign-in ({_format_http_error(err)}). "
                    "Retry from the MCP connection.",
                ),
            ) from None
