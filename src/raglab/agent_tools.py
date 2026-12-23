"""Strumenti locali e MCP (HTTP e stdio locale), con connessioni private e chiamate limitate."""

from __future__ import annotations

import ast
import base64
import json
import operator
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator

from raglab.config import LocalExecutionDisabledError, is_local_execution_enabled, require_local_execution
from raglab.generation import GenerationError
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.secrets import SecretStore
from raglab.storage import write_json

STDIO_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SYSTEMROOT",
    "WINDIR",
    "VIRTUAL_ENV",
)
MAX_STDIO_LINE_BYTES = 1024 * 1024
MAX_STDIO_STDERR_BYTES = 8 * 1024
SUPPORTED_HTTP_PROTOCOLS = {"2025-03-26", "2025-06-18", "2025-11-25"}
SUPPORTED_STDIO_PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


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
                raise ValueError(
                    tr(
                        "Annotazione header MCP non valida nello schema dello strumento",
                        "Invalid MCP header annotation in tool schema",
                    )
                )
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
            raise ValueError(
                tr(
                    "Tipo del parametro MCP non compatibile con l'header dichiarato",
                    "MCP parameter type is incompatible with the declared header",
                )
            )
        result["Mcp-Param-" + name] = header_value(value)
    return result


def _normalize_env_json(raw: Any) -> str:
    if raw is None:
        return "{}"
    if isinstance(raw, SecretStr):
        raw = raw.get_secret_value()
    if isinstance(raw, dict):
        parsed = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return "{}"
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(
                tr(
                    f"Variabili ambiente MCP non valide (JSON richiesto): {error.msg}",
                    f"Invalid MCP environment variables (JSON required): {error.msg}",
                )
            ) from None
    else:
        raise ValueError(
            tr(
                "Le variabili ambiente MCP devono essere un oggetto JSON chiave->valore",
                "MCP environment variables must be a key->value JSON object",
            )
        )

    if not isinstance(parsed, dict):
        raise ValueError(
            tr(
                "Le variabili ambiente MCP devono essere un oggetto JSON chiave->valore",
                "MCP environment variables must be a key->value JSON object",
            )
        )
    normalized: dict[str, str] = {}
    for key, val in parsed.items():
        if not isinstance(key, str) or not key.strip() or "=" in key or "\x00" in key:
            raise ValueError(
                tr(
                    f"Nome variabile ambiente MCP non valido: {key!r}",
                    f"Invalid MCP environment variable name: {key!r}",
                )
            )
        if not isinstance(val, str) or "\x00" in val:
            raise ValueError(
                tr(
                    f"Il valore della variabile ambiente {key!r} deve essere una stringa",
                    f"Environment variable value for {key!r} must be a string",
                )
            )
        normalized[key.strip()] = val
    encoded = json.dumps(normalized, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode("utf-8")) > 16384:
        raise ValueError(
            tr(
                "Variabili ambiente MCP oltre il limite di 16 KiB",
                "MCP environment variables exceed the 16 KiB limit",
            )
        )
    return encoded


class Connection(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    transport: Literal["http", "stdio"] = "http"
    url: str = Field(default="", max_length=2000)
    command: str = Field(default="", max_length=1000)
    args: list[str] = Field(default_factory=list, max_length=100)
    cwd: str = Field(default="", max_length=1000)
    env: SecretStr = Field(default_factory=lambda: SecretStr("{}"))
    protocol: str = Field(default="2025-11-25", pattern=r"^(2025-03-26|2025-06-18|2025-11-25|2026-07-28)$")
    token: SecretStr = Field(default_factory=lambda: SecretStr(""))
    auth: Literal["bearer", "oauth"] = "bearer"
    provider: str = Field(default="custom", max_length=80)
    client_id: str = Field(default="", max_length=1000)
    client_secret: SecretStr = Field(default_factory=lambda: SecretStr(""))
    scope: str = Field(default="", max_length=2000)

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
            raise ValueError(
                tr(
                    "Inserisci un endpoint MCP HTTP/HTTPS senza credenziali nell’URL",
                    "Enter an HTTP/HTTPS MCP endpoint without credentials in the URL",
                )
            )
        return value

    @field_validator("env", mode="before")
    @classmethod
    def valid_env(cls, value):
        return _normalize_env_json(value)

    @field_validator("args")
    @classmethod
    def valid_args(cls, value):
        cleaned: list[str] = []
        for item in value:
            if not isinstance(item, str) or len(item) > 1000 or "\x00" in item:
                raise ValueError(
                    tr("Argomento MCP stdio non valido", "Invalid MCP stdio argument")
                )
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def validate_transport_fields(self) -> Connection:
        if self.transport == "http":
            self.url = self.valid_url(self.url)
        else:
            self.command = self.command.strip()
            if not self.command or "\x00" in self.command:
                raise ValueError(
                    tr(
                        "Inserisci il comando da eseguire per la connessione MCP stdio",
                        "Enter the command to execute for the MCP stdio connection",
                    )
                )
            self.cwd = self.cwd.strip()
            if "\x00" in self.cwd:
                raise ValueError(
                    tr(
                        "Directory di lavoro MCP stdio non valida",
                        "Invalid MCP stdio working directory",
                    )
                )
            self.url = ""
            self.auth = "bearer"
        return self


def _directory(store):
    directory = store.root / ".mcp-connections"
    directory.mkdir(exist_ok=True)
    return directory


def connection(store, identifier, *, private=False):
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError(tr("Seleziona una connessione MCP", "Select an MCP connection"))
    path = _directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError(
            tr(
                "Connessione MCP non presente in questo account",
                "MCP connection not found in this workspace",
            )
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("name"), str) or value.get("id") not in {
        None,
        identifier,
    }:
        raise ValueError(tr("Connessione MCP non valida", "Invalid MCP connection"))
    transport = value.get("transport", "http")
    if transport not in {"http", "stdio"}:
        raise ValueError(tr("Trasporto MCP non valido", "Invalid MCP transport"))
    if transport == "http" and not isinstance(value.get("url"), str):
        raise ValueError(tr("Connessione MCP non valida", "Invalid MCP connection"))
    if transport == "stdio" and (
        not isinstance(value.get("command"), str) or not value["command"].strip()
    ):
        raise ValueError(tr("Connessione MCP stdio non valida", "Invalid MCP stdio connection"))

    value.setdefault("id", identifier)
    value.setdefault("transport", "http")
    value.setdefault("url", "")
    value.setdefault("command", "")
    value.setdefault("args", [])
    value.setdefault("cwd", "")
    value["has_env"] = bool(value.get("env_encrypted"))
    value["has_token"] = bool(value.get("secret"))
    value["authorized"] = (
        bool(value.get("oauth_secret"))
        if transport == "http" and value.get("auth") == "oauth"
        else True
    )
    if private:
        secret_store = SecretStore(_directory(store) / "master.key")
        value["token"] = secret_store.decrypt(value["secret"]) if value.get("secret") else ""
        if value.get("env_encrypted"):
            try:
                decrypted_env = json.loads(secret_store.decrypt(value["env_encrypted"]))
                value["env"] = decrypted_env if isinstance(decrypted_env, dict) else {}
            except (ValueError, json.JSONDecodeError):
                value["env"] = {}
        else:
            value["env"] = {}
        if transport == "http" and value.get("auth") == "oauth":
            from raglab.mcp_oauth import access_token

            value["token"] = access_token(store, value)
    return {
        key: item
        for key, item in value.items()
        if key not in {"secret", "oauth_secret", "client_secret_encrypted", "env_encrypted"}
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


def save_connection(store, config: Connection, identifier: str | None = None):
    directory = _directory(store)
    secret_store = SecretStore(directory / "master.key")
    previous_raw: dict[str, Any] = {}
    if identifier is not None:
        connection(store, identifier)
        previous_raw = json.loads((directory / f"{identifier}.json").read_text(encoding="utf-8"))
    identifier = identifier or uuid4().hex

    fields_set = config.model_fields_set
    if config.transport == "stdio":
        if "env" in fields_set:
            env_raw = config.env.get_secret_value()
            env_encrypted = (
                secret_store.encrypt(env_raw) if env_raw not in {"", "{}"} else ""
            )
        else:
            env_encrypted = previous_raw.get("env_encrypted", "")
    else:
        env_encrypted = ""

    token_encrypted = (
        secret_store.encrypt(config.token.get_secret_value())
        if "token" in fields_set or identifier not in previous_raw.get("id", "")
        else previous_raw.get("secret", "")
    )
    if identifier == previous_raw.get("id") and "token" not in fields_set:
        token_encrypted = previous_raw.get("secret", "")

    client_secret_encrypted = (
        secret_store.encrypt(config.client_secret.get_secret_value())
        if "client_secret" in fields_set or identifier != previous_raw.get("id")
        else previous_raw.get("client_secret_encrypted", "")
    )

    value = {
        "id": identifier,
        "name": config.name,
        "transport": config.transport,
        "url": config.url if config.transport == "http" else "",
        "command": config.command if config.transport == "stdio" else "",
        "args": list(config.args) if config.transport == "stdio" else [],
        "cwd": config.cwd if config.transport == "stdio" else "",
        "env_encrypted": env_encrypted,
        "protocol": config.protocol,
        "auth": config.auth if config.transport == "http" else "bearer",
        "provider": config.provider,
        "client_id": config.client_id,
        "scope": config.scope,
        "client_secret_encrypted": client_secret_encrypted,
        "secret": token_encrypted,
    }
    if previous_raw.get("oauth_secret") and config.transport == "http" and config.auth == "oauth":
        value["oauth_secret"] = previous_raw["oauth_secret"]
    write_json(directory / f"{identifier}.json", value)
    return connection(store, identifier)


class StdioMCPClient:
    """Newline-delimited JSON-RPC client over a managed local MCP stdio subprocess."""

    def __init__(
        self,
        config: dict[str, Any],
        *,
        ledger=None,
        timeout: float = 30.0,
        allow_local_execution: bool | None = None,
    ):
        self.config = config
        self.ledger = ledger
        self.timeout = timeout
        self.allow_local_execution = allow_local_execution
        self.sequence = 0
        self._proc: subprocess.Popen[bytes] | None = None
        self._line_queue: queue.Queue[bytes | None] = queue.Queue()
        self._stderr_chunks: list[bytes] = []
        self._stderr_bytes = 0
        self._stdout_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._managed = False
        self._initialized = False

    def __enter__(self) -> StdioMCPClient:
        self._managed = True
        self._ensure_started()
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()

    def _build_env(self) -> dict[str, str]:
        env: dict[str, str] = {}
        for key in STDIO_ENV_ALLOWLIST:
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        custom_env = self.config.get("env") or {}
        if isinstance(custom_env, dict):
            for key, val in custom_env.items():
                if isinstance(key, str) and isinstance(val, str) and key and "=" not in key:
                    env[key] = val
        return env

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        require_local_execution("connessioni MCP stdio", explicit=self.allow_local_execution)
        command = str(self.config.get("command") or "").strip()
        if not command:
            raise ValueError(tr("Comando MCP stdio mancante", "Missing MCP stdio command"))
        args = [str(item) for item in (self.config.get("args") or [])]
        cwd_raw = str(self.config.get("cwd") or "").strip()
        cwd: str | None = None
        if cwd_raw:
            cwd_path = Path(cwd_raw)
            if not cwd_path.is_dir():
                raise ValueError(
                    tr(
                        f"Directory di lavoro MCP stdio non trovata: {cwd_raw}",
                        f"MCP stdio working directory not found: {cwd_raw}",
                    )
                )
            cwd = str(cwd_path)

        self._line_queue = queue.Queue()
        self._stderr_chunks = []
        self._stderr_bytes = 0
        self._initialized = False
        try:
            self._proc = subprocess.Popen(
                [command, *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=self._build_env(),
                text=False,
                bufsize=0,
            )
        except OSError as error:
            raise ValueError(
                tr(
                    f"Impossibile avviare il server MCP stdio ({command}): {error}",
                    f"Could not start MCP stdio server ({command}): {error}",
                )
            ) from None

        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _read_stdout(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            self._line_queue.put(None)
            return
        try:
            while True:
                line = proc.stdout.readline(MAX_STDIO_LINE_BYTES + 1)
                if not line:
                    break
                self._line_queue.put(line)
        except OSError:
            pass
        finally:
            self._line_queue.put(None)

    def _read_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                chunk = proc.stderr.read(4096)
                if not chunk:
                    break
                if self._stderr_bytes < MAX_STDIO_STDERR_BYTES:
                    keep = chunk[: MAX_STDIO_STDERR_BYTES - self._stderr_bytes]
                    self._stderr_chunks.append(keep)
                    self._stderr_bytes += len(keep)
        except OSError:
            pass

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        self._initialized = False
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
        finally:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
            if self._stdout_thread is not None and self._stdout_thread.is_alive():
                self._stdout_thread.join(timeout=0.5)
            if self._stderr_thread is not None and self._stderr_thread.is_alive():
                self._stderr_thread.join(timeout=0.5)
            self._stdout_thread = None
            self._stderr_thread = None

    def _stderr_snippet(self) -> str:
        if not self._stderr_chunks:
            return ""
        return b"".join(self._stderr_chunks).decode("utf-8", errors="replace").strip()[:400]

    def _send_and_receive(self, method: str, params: dict | None = None, *, notification: bool = False):
        if self._proc is None or self._proc.stdin is None:
            raise ValueError(tr("Processo MCP stdio non avviato", "MCP stdio process not started"))
        self.sequence += 1
        identifier = self.sequence
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": dict(params or {})}
        if not notification:
            payload["id"] = identifier

        raw_line = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(raw_line)
            self._proc.stdin.flush()
        except OSError as error:
            stderr = self._stderr_snippet()
            suffix = f" ({stderr})" if stderr else ""
            raise ValueError(
                tr(
                    f"Errore scrittura verso server MCP stdio: {error}{suffix}",
                    f"Error writing to MCP stdio server: {error}{suffix}",
                )
            ) from None

        if notification:
            return {}, {"requests_attempted": 1, "cost": 0.0}

        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError(
                    tr(
                        f"Timeout risposta server MCP stdio per '{method}'",
                        f"MCP stdio server response timeout for '{method}'",
                    )
                )
            try:
                line = self._line_queue.get(timeout=remaining)
            except queue.Empty:
                raise ValueError(
                    tr(
                        f"Timeout risposta server MCP stdio per '{method}'",
                        f"MCP stdio server response timeout for '{method}'",
                    )
                ) from None
            if line is None:
                stderr = self._stderr_snippet()
                code = self._proc.poll()
                detail = f" (exit={code}: {stderr})" if stderr else f" (exit={code})"
                raise ValueError(
                    tr(
                        f"Server MCP stdio chiuso prima della risposta{detail}",
                        f"MCP stdio server closed before responding{detail}",
                    )
                )
            if len(line) > MAX_STDIO_LINE_BYTES:
                raise ValueError(
                    tr(
                        "Risposta MCP stdio oltre il limite di 1 MiB",
                        "MCP stdio response exceeds the 1 MiB limit",
                    )
                )
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError as error:
                raise ValueError(
                    tr(
                        f"Risposta JSON-RPC MCP stdio non valida: {error.msg}",
                        f"Invalid MCP stdio JSON-RPC response: {error.msg}",
                    )
                ) from None
            if not isinstance(message, dict):
                continue
            if "id" not in message:
                continue
            if message.get("id") != identifier:
                continue
            if "error" in message:
                err_obj = message["error"]
                err_msg = (
                    err_obj.get("message", tr("errore del server", "server error"))
                    if isinstance(err_obj, dict)
                    else str(err_obj)
                )
                raise ValueError("MCP: " + str(err_msg))
            return message.get("result", {}), {"requests_attempted": 1, "cost": 0.0}

    def _initialize_session(self) -> None:
        if self._initialized:
            return
        protocol = self.config.get("protocol") or "2025-11-25"
        result, _ = self._send_and_receive(
            "initialize",
            {
                "protocolVersion": protocol,
                "capabilities": {},
                "clientInfo": {"name": "AI Studio", "version": "0.3"},
            },
        )
        negotiated = result.get("protocolVersion") if isinstance(result, dict) else None
        if negotiated not in SUPPORTED_STDIO_PROTOCOLS:
            raise ValueError(
                tr(
                    "Versione MCP stdio non compatibile: cambia il protocollo della connessione",
                    "Incompatible MCP stdio version: change the connection protocol",
                )
            )
        self._send_and_receive("notifications/initialized", {}, notification=True)
        self._initialized = True

    def rpc(self, method: str, params: dict | None = None, *, notification: bool = False, extra_headers=None):
        del extra_headers

        def perform():
            started_here = False
            if self._proc is None or self._proc.poll() is not None:
                self._ensure_started()
                started_here = True
            try:
                if not self._initialized and method != "initialize":
                    self._initialize_session()
                result, meta = self._send_and_receive(method, params, notification=notification)
                if method == "initialize":
                    self._initialized = False
                return result, meta
            finally:
                if started_here and not self._managed:
                    self.close()

        def tracked():
            try:
                return perform()
            except LocalExecutionDisabledError:
                raise
            except (OSError, ValueError, TimeoutError) as error:
                raise GenerationError(str(error)[:1000], {"requests_attempted": 1, "cost": 0.0}) from None

        return self.ledger.call("mcp", 0, tracked)[0] if self.ledger else tracked()[0]

    def discover(self) -> list[dict[str, Any]]:
        started_here = False
        if self._proc is None or self._proc.poll() is not None:
            self._ensure_started()
            started_here = True
        try:
            self._initialize_session()
            result, cursor = [], None
            for _ in range(10):
                page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
                result.extend(page.get("tools", []))
                cursor = page.get("nextCursor")
                if not cursor:
                    return result
            raise ValueError(
                tr("Catalogo MCP oltre il limite di pagine", "MCP catalog exceeds the page limit")
            )
        except LocalExecutionDisabledError:
            raise
        except (OSError, ValueError, TimeoutError) as error:
            raise GenerationError(str(error)[:1000], {"requests_attempted": 1, "cost": 0.0}) from None
        finally:
            if started_here and not self._managed:
                self.close()


class MCPClient:
    def __init__(self, config, *, ledger=None, transport=None, allow_local_execution: bool | None = None):
        self.config, self.ledger, self.transport = config, ledger, transport
        self.session, self.sequence = None, 0
        self._stdio: StdioMCPClient | None = (
            StdioMCPClient(config, ledger=ledger, allow_local_execution=allow_local_execution)
            if config.get("transport") == "stdio"
            else None
        )

    def __enter__(self) -> MCPClient:
        if self._stdio is not None:
            self._stdio.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._stdio is not None:
            self._stdio.close()

    def rpc(self, method, params=None, *, notification=False, extra_headers=None):
        if self._stdio is not None:
            return self._stdio.rpc(
                method, params, notification=notification, extra_headers=extra_headers
            )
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
                                raise ValueError(
                                    tr(
                                        "Risposta MCP oltre il limite di 1 MiB",
                                        "MCP response exceeds the 1 MiB limit",
                                    )
                                )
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
                                raise ValueError(
                                    tr(
                                        "Risposta MCP oltre il limite di 1 MiB",
                                        "MCP response exceeds the 1 MiB limit",
                                    )
                                )
                            data.append(chunk)
                        data = json.loads(b"".join(data))
                    if not isinstance(data, dict) or data.get("id") != identifier:
                        raise ValueError(
                            tr(
                                "Risposta MCP senza ID corrispondente",
                                "MCP response is missing a matching ID",
                            )
                        )
                    if "error" in data:
                        err_text = str(data["error"].get("message", tr("errore del server", "server error")))
                        raise ValueError("MCP: " + err_text)
                    return data.get("result", {}), {"requests_attempted": 1, "cost": 0.0}

        def tracked():
            try:
                return perform()
            except (httpx.HTTPError, ValueError) as error:
                failure = getattr(getattr(error, "response", None), "status_code", type(error).__name__)
                message = (
                    tr(
                        f"Server MCP non raggiungibile o richiesta rifiutata ({failure})",
                        f"MCP server unreachable or request rejected ({failure})",
                    )
                    if isinstance(error, httpx.HTTPError)
                    else str(error)[:1000]
                )
                raise GenerationError(message, {"requests_attempted": 1, "cost": 0.0}) from None

        return self.ledger.call("mcp", 0, tracked)[0] if self.ledger else tracked()[0]

    def discover(self):
        if self._stdio is not None:
            return self._stdio.discover()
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
            if result.get("protocolVersion") not in SUPPORTED_HTTP_PROTOCOLS:
                raise ValueError(
                    tr(
                        "Versione MCP non compatibile: cambia il protocollo della connessione",
                        "Incompatible MCP version: change the connection protocol",
                    )
                )
            self.config = {**self.config, "protocol": result["protocolVersion"]}
            self.rpc("notifications/initialized", notification=True)
        result, cursor = [], None
        for _ in range(10):
            page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            result.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor:
                return result
        raise ValueError(
            tr("Catalogo MCP oltre il limite di pagine", "MCP catalog exceeds the page limit")
        )


def calculator(expression):
    if not isinstance(expression, str) or len(expression) > 300:
        raise ValueError(tr("Espressione non valida", "Invalid expression"))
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
                raise ValueError(tr("Risultato oltre il limite", "Result exceeds limit"))
            return value
        raise ValueError(
            tr(
                "Sono ammessi soltanto numeri e operazioni aritmetiche semplici",
                "Only numbers and basic arithmetic operations are allowed",
            )
        )

    return evaluate(ast.parse(expression, mode="eval").body)


def install(app, store):
    from raglab.mcp_oauth import install as install_oauth

    install_oauth(app, store)

    @app.get("/api/mcp/connections")
    def connections():
        return list_connections(store)

    @app.post("/api/mcp/connections")
    def create(config: Connection, request: Request):
        if config.transport == "stdio":
            try:
                require_local_execution("connessioni MCP stdio", app_state=request.app.state)
            except LocalExecutionDisabledError as error:
                raise HTTPException(403, str(error)) from None
        try:
            return save_connection(store, config)
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from None

    @app.put("/api/mcp/connections/{identifier}")
    def update(identifier: str, config: Connection, request: Request):
        if config.transport == "stdio":
            try:
                require_local_execution("connessioni MCP stdio", app_state=request.app.state)
            except LocalExecutionDisabledError as error:
                raise HTTPException(403, str(error)) from None
        try:
            return save_connection(store, config, identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.delete("/api/mcp/connections/{identifier}")
    def remove(identifier: str):
        try:
            connection(store, identifier)
            (_directory(store) / f"{identifier}.json").unlink()
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/mcp/connections/{identifier}/inspect")
    def inspect(identifier: str, request: Request):
        try:
            conn = connection(store, identifier, private=True)
            allowed = is_local_execution_enabled(app_state=request.app.state)
            if conn.get("transport") == "stdio" and not allowed:
                require_local_execution("connessioni MCP stdio", explicit=False)
            with MCPClient(conn, allow_local_execution=allowed) as client:
                return {"tools": client.discover()}
        except LocalExecutionDisabledError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, KeyError, GenerationError) as error:
            raise HTTPException(422, str(error)) from None
