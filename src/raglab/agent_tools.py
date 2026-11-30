"""Strumenti locali e MCP HTTP, con connessioni private e chiamate limitate."""

import ast
import base64
import json
import operator
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator

from raglab.generation import GenerationError
from raglab.http_client import pooled_client
from raglab.secrets import SecretStore
from raglab.storage import write_json


def header_value(value):
    text = str(value).lower() if type(value) is bool else str(value)
    if (
        not text.isascii()
        or text != text.strip()
        or any(ord(c) < 32 or ord(c) == 127 for c in text)
        or (text.startswith("=?base64?") and text.endswith("?="))
    ):
        return "=?base64?" + base64.b64encode(text.encode()).decode() + "?="
    return text


def tool_headers(schema, arguments):
    fields, seen = [], set()
    allowed = "!#$%&'*+-.^_`|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

    def walk(value, path=(), reachable=True):
        if not isinstance(value, dict):
            return
        if "x-mcp-header" in value:
            name = value["x-mcp-header"]
            if (
                not reachable
                or not isinstance(name, str)
                or not name
                or any(c not in allowed for c in name)
                or name.casefold() in seen
                or value.get("type") not in {"string", "integer", "boolean"}
            ):
                raise ValueError("Annotazione header MCP non valida nello schema dello strumento")
            seen.add(name.casefold())
            fields.append((name, path, value["type"]))
        for key, child in value.items():
            if key == "properties" and isinstance(child, dict):
                for prop, definition in child.items():
                    walk(definition, (*path, prop), reachable)
            elif isinstance(child, dict):
                walk(child, path, False)
            elif isinstance(child, list):
                for definition in child:
                    walk(definition, path, False)

    walk(schema)
    result = {}
    for name, path, kind in fields:
        value = arguments
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        if value is None:
            continue
        if (
            (kind == "integer" and (type(value) is not int or abs(value) > 2**53 - 1))
            or (kind == "boolean" and type(value) is not bool)
            or (kind == "string" and not isinstance(value, str))
        ):
            raise ValueError("Tipo del parametro MCP non compatibile con l'header dichiarato")
        result["Mcp-Param-" + name] = header_value(value)
    return result


class Connection(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(max_length=2000)
    protocol: str = Field(default="2025-11-25", pattern=r"^(2025-03-26|2025-06-18|2025-11-25|2026-07-28)$")
    token: SecretStr = Field(default_factory=lambda: SecretStr(""))
    auth: Literal["bearer", "oauth"] = "bearer"
    provider: str = Field(default="custom", max_length=80)
    client_id: str = Field(default="", max_length=1000)
    client_secret: SecretStr = Field(default_factory=lambda: SecretStr(""))
    scope: str = Field(default="", max_length=2000)

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username
            or url.password
            or url.fragment
        ):
            raise ValueError("Inserisci un endpoint MCP HTTP/HTTPS senza credenziali nell’URL")
        return value


def _directory(store):
    directory = store.root / ".mcp-connections"
    directory.mkdir(exist_ok=True)
    return directory


def connection(store, identifier, *, private=False):
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError("Seleziona una connessione MCP")
    path = _directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError("Connessione MCP non presente in questo account")
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("url"), str)
        or value.get("id") not in {None, identifier}
    ):
        raise ValueError("Connessione MCP non valida")
    value.setdefault("id", identifier)
    value["authorized"] = bool(value.get("oauth_secret")) if value.get("auth") == "oauth" else True
    if private:
        value["token"] = (
            SecretStore(_directory(store) / "master.key").decrypt(value["secret"])
            if value.get("secret")
            else ""
        )
        if value.get("auth") == "oauth":
            from raglab.mcp_oauth import access_token

            value["token"] = access_token(store, value)
    return {
        key: item
        for key, item in value.items()
        if key not in {"secret", "oauth_secret", "client_secret_encrypted"}
    }


def list_connections(store):
    """List valid MCP connections for the workspace, skipping stray or malformed files."""
    items = []
    for path in sorted(_directory(store).glob("*.json")):
        if not path.is_file():
            continue
        try:
            items.append(connection(store, path.stem))
        except (ValueError, ValidationError, json.JSONDecodeError, OSError):
            continue
    return sorted(items, key=lambda item: (str(item.get("name", "")).casefold(), str(item.get("id", ""))))


def save_connection(store, config):
    directory = _directory(store)
    secret_store = SecretStore(directory / "master.key")
    identifier = uuid4().hex
    value = {
        "id": identifier,
        "name": config.name,
        "url": config.url,
        "protocol": config.protocol,
        "auth": config.auth,
        "provider": config.provider,
        "client_id": config.client_id,
        "scope": config.scope,
        "client_secret_encrypted": secret_store.encrypt(config.client_secret.get_secret_value()),
        "secret": secret_store.encrypt(config.token.get_secret_value()),
    }
    write_json(directory / f"{identifier}.json", value)
    return connection(store, identifier)


class MCPClient:
    def __init__(self, config, *, ledger=None, transport=None):
        self.config, self.ledger, self.transport = config, ledger, transport
        self.session, self.sequence = None, 0

    def rpc(self, method, params=None, *, notification=False, extra_headers=None):
        self.sequence += 1
        identifier = self.sequence
        version = self.config["protocol"]
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": version}
        if self.config.get("token"):
            headers["Authorization"] = "Bearer " + self.config["token"]
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        params = dict(params or {})
        if version == "2026-07-28":
            headers["Mcp-Method"] = method
            if "name" in params:
                name = params["name"]
                headers["Mcp-Name"] = header_value(name)
            params["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": version,
                "io.modelcontextprotocol/clientInfo": {"name": "AI Studio", "version": "0.3"},
                "io.modelcontextprotocol/clientCapabilities": {},
            }
        headers.update(extra_headers or {})
        payload = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            payload["id"] = identifier

        def perform():
            with pooled_client(
                timeout=httpx.Timeout(30), follow_redirects=False, transport=self.transport
            ) as client:
                with client.stream("POST", self.config["url"], headers=headers, json=payload) as response:
                    response.raise_for_status()
                    self.session = response.headers.get("Mcp-Session-Id", self.session)
                    if notification:
                        return {}, {"requests_attempted": 1, "cost": 0.0}
                    data, size = [], 0
                    if "text/event-stream" in response.headers.get("content-type", ""):
                        event = []
                        for line in response.iter_lines():
                            size += len(line)
                            if size > 1024 * 1024:
                                raise ValueError("Risposta MCP oltre il limite di 1 MiB")
                            if line.startswith("data:"):
                                event.append(line[5:].lstrip())
                            elif not line and event:
                                message = json.loads("\n".join(event))
                                event = []
                                if message.get("id") == identifier:
                                    data = message
                                    break
                    else:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > 1024 * 1024:
                                raise ValueError("Risposta MCP oltre il limite di 1 MiB")
                            data.append(chunk)
                        data = json.loads(b"".join(data))
                    if not isinstance(data, dict) or data.get("id") != identifier:
                        raise ValueError("Risposta MCP senza ID corrispondente")
                    if "error" in data:
                        raise ValueError("MCP: " + str(data["error"].get("message", "errore del server")))
                    return data.get("result", {}), {"requests_attempted": 1, "cost": 0.0}

        def tracked():
            try:
                return perform()
            except (httpx.HTTPError, ValueError) as error:
                failure = getattr(getattr(error, "response", None), "status_code", type(error).__name__)
                message = (
                    f"Server MCP non raggiungibile o richiesta rifiutata ({failure})"
                    if isinstance(error, httpx.HTTPError)
                    else str(error)[:1000]
                )
                raise GenerationError(message, {"requests_attempted": 1, "cost": 0.0}) from None

        return self.ledger.call("mcp", 0, tracked)[0] if self.ledger else tracked()[0]

    def discover(self):
        if self.config["protocol"] == "2026-07-28":
            self.rpc("server/discover")
        else:
            result = self.rpc(
                "initialize",
                {
                    "protocolVersion": self.config["protocol"],
                    "capabilities": {},
                    "clientInfo": {"name": "AI Studio", "version": "0.3"},
                },
            )
            if result.get("protocolVersion") not in {"2025-03-26", "2025-06-18", "2025-11-25"}:
                raise ValueError("Versione MCP non compatibile: cambia il protocollo della connessione")
            self.config = {**self.config, "protocol": result["protocolVersion"]}
            self.rpc("notifications/initialized", notification=True)
        result, cursor = [], None
        for _ in range(10):
            page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            result.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                return result
        raise ValueError("Catalogo MCP oltre il limite di pagine")


def calculator(expression):
    if not isinstance(expression, str) or len(expression) > 300:
        raise ValueError("Espressione non valida")
    operations = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
    }

    def evaluate(node):
        if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * evaluate(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            value = operations[type(node.op)](evaluate(node.left), evaluate(node.right))
            if abs(value) > 1e100:
                raise ValueError("Risultato oltre il limite")
            return value
        raise ValueError("Sono ammessi soltanto numeri e operazioni aritmetiche semplici")

    return evaluate(ast.parse(expression, mode="eval").body)


def install(app, store):
    from raglab.mcp_oauth import install as install_oauth

    install_oauth(app, store)

    @app.get("/api/mcp/connections")
    def connections():
        return list_connections(store)

    @app.post("/api/mcp/connections")
    def create(config: Connection):
        return save_connection(store, config)

    @app.delete("/api/mcp/connections/{identifier}")
    def remove(identifier: str):
        try:
            connection(store, identifier)
            (_directory(store) / f"{identifier}.json").unlink()
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/mcp/connections/{identifier}/inspect")
    def inspect(identifier: str):
        try:
            client = MCPClient(connection(store, identifier, private=True))
            return {"tools": client.discover()}
        except (ValueError, KeyError, GenerationError) as error:
            raise HTTPException(422, str(error)) from None
