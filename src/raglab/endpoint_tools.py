"""Tool personalizzati POST JSON: registro privato e chiamate limitate e osservabili."""

import json
from uuid import uuid4

import httpx
from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic import ValidationError as PydanticValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from raglab.agent_tools import Connection
from raglab.generation import GenerationError
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.secrets import SecretStore
from raglab.storage import write_json
from raglab.url_credentials import public_url, restore_url_credentials, url_secrets

MAX_BODY = 64 * 1024
MAX_RESPONSE = 256 * 1024


class EndpointTool(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    description: str = Field(min_length=1, max_length=2000)
    url: str = Field(max_length=2000)
    input_schema: dict = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }
    )
    timeout_seconds: float = Field(default=15, ge=1, le=60)
    token: SecretStr | None = None

    @field_validator("name")
    @classmethod
    def unique_namespace(cls, value):
        if value in {"search", "read_document", "calculator"} or value.startswith("mcp_"):
            raise ValueError(
                tr(
                    "Nome riservato: scegli un nome diverso per il tool",
                    "Reserved name: choose a different tool name",
                )
            )
        return value

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        try:
            return Connection.valid_url(value)
        except ValueError:
            raise ValueError(
                tr(
                    "Inserisci un endpoint HTTP/HTTPS senza credenziali nell'URL",
                    "Enter an HTTP/HTTPS endpoint without credentials in the URL",
                )
            ) from None

    @field_validator("input_schema")
    @classmethod
    def valid_schema(cls, value):
        if len(json.dumps(value, allow_nan=False).encode()) > 16384 or value.get("type") != "object":
            raise ValueError(
                tr(
                    "Lo schema deve descrivere un oggetto JSON, entro 16 KiB",
                    "Schema must describe a JSON object within 16 KiB",
                )
            )
        if value.get("$schema", "https://json-schema.org/draft/2020-12/schema") != (
            "https://json-schema.org/draft/2020-12/schema"
        ):
            raise ValueError(tr("Usa JSON Schema draft 2020-12", "Use JSON Schema draft 2020-12"))

        def walk(item, depth=0):
            if depth > 40:
                raise ValueError(tr("Schema troppo annidato", "Schema is nested too deeply"))
            if isinstance(item, dict):
                for key, child in item.items():
                    if key in {"$ref", "$dynamicRef"} and (
                        not isinstance(child, str) or not child.startswith("#")
                    ):
                        raise ValueError(
                            tr(
                                "I riferimenti dello schema devono essere locali (#/$defs/...)",
                                "Schema references must be local (#/$defs/...)",
                            )
                        )
                    walk(child, depth + 1)
            elif isinstance(item, list):
                for child in item:
                    walk(child, depth + 1)

        walk(value)
        try:
            Draft202012Validator.check_schema(value)
        except SchemaError as error:
            raise ValueError(
                tr("Schema parametri non valido: ", "Invalid parameter schema: ") + error.message[:500]
            ) from None
        return value


def directory(store):
    path = store.root / ".endpoint-tools"
    path.mkdir(exist_ok=True)
    return path


def endpoint(store, identifier, *, private=False):
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError(
            tr("Riferimento al tool personalizzato non valido", "Invalid custom HTTP tool reference")
        )
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError(
            tr(
                "Tool personalizzato non presente in questo account",
                "Custom HTTP tool not found in this workspace",
            )
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("url"), str)
        or not isinstance(value.get("input_schema"), dict)
        or value.get("id") not in {None, identifier}
    ):
        raise ValueError(tr("Tool personalizzato non valido", "Invalid custom HTTP tool"))
    value.setdefault("id", identifier)
    secret = value.pop("secret", "")
    url_secret = value.pop("url_secret", "")
    value["has_token"] = bool(secret)
    if private:
        try:
            secrets = SecretStore(directory(store) / "master.key") if secret or url_secret else None
            value["token"] = secrets.decrypt(secret) if secret else ""
            if url_secret:
                value["url"] = secrets.decrypt(url_secret)
        except (InvalidToken, ValueError, UnicodeError):
            raise ValueError(
                tr(
                    "Credenziale del tool HTTP non leggibile in questo workspace",
                    "HTTP tool credential cannot be read in this workspace",
                )
            ) from None
    else:
        value["url"] = public_url(value["url"])
    return value


def list_endpoints(store):
    """List valid custom endpoint tools, skipping stray or malformed files."""
    items = []
    for path in sorted(directory(store).glob("*.json")):
        if not path.is_file():
            continue
        try:
            items.append(endpoint(store, path.stem))
        except (ValueError, PydanticValidationError, json.JSONDecodeError, OSError):
            continue
    return sorted(items, key=lambda item: (str(item.get("name", "")).casefold(), str(item.get("id", ""))))


def save_endpoint(store, config, identifier=None):
    previous = endpoint(store, identifier, private=True) if identifier else {}
    if any(t["name"] == config.name and t["id"] != identifier for t in list_endpoints(store)):
        raise ValueError(
            tr("Esiste già un tool con questo nome", "A tool with this name already exists")
        )
    identifier = identifier or uuid4().hex
    path = directory(store)
    secret_store = SecretStore(path / "master.key")
    previous_url = previous.get("url", "")
    same_origin = bool(previous_url and same_endpoint_origin(previous_url, config.url))
    url = restore_url_credentials(config.url, previous_url if same_origin else "")
    token = (
        config.token.get_secret_value()
        if config.token is not None
        else previous.get("token", "") if same_origin else ""
    )
    value = {
        "id": identifier,
        **config.model_dump(mode="json", exclude={"token"}),
        "url": public_url(url),
        "url_secret": secret_store.encrypt(url) if url_secrets(url) else "",
        "secret": secret_store.encrypt(token) if token else "",
    }
    write_json(path / f"{identifier}.json", value)
    return endpoint(store, identifier)


def validate_arguments(tool, arguments):
    try:
        if not isinstance(arguments, dict) or len(json.dumps(arguments, allow_nan=False).encode()) > MAX_BODY:
            raise ValueError(
                tr(
                    "I parametri devono essere un oggetto JSON entro 64 KiB",
                    "Parameters must be a JSON object within 64 KiB",
                )
            )
        Draft202012Validator(tool["input_schema"], registry=Registry()).validate(arguments)
    except ValidationError as error:
        location = ".".join(map(str, error.absolute_path)) or tr("parametri", "parameters")
        raise ValueError(f"{tool['name']}: {location}: {error.message[:500]}") from None
    except (ValueError, TypeError, RecursionError, Unresolvable) as error:
        raise ValueError(
            tr("Parametri del tool non validi: ", "Invalid tool parameters: ") + str(error)[:500]
        ) from None


def call_endpoint(tool, arguments, *, ledger=None, transport=None):
    validate_arguments(tool, arguments)

    def perform():
        headers = {"Accept": "application/json, text/plain"}
        if tool.get("token"):
            headers["Authorization"] = "Bearer " + tool["token"]
        try:
            with pooled_client(
                timeout=tool["timeout_seconds"], follow_redirects=False, transport=transport
            ) as client:
                with client.stream("POST", tool["url"], headers=headers, json=arguments) as response:
                    if not 200 <= response.status_code < 300:
                        raise ValueError(f"Endpoint {tool['name']}: HTTP {response.status_code}")
                    chunks, size = [], 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_RESPONSE:
                            raise ValueError(
                                tr(
                                    "Risposta del tool oltre il limite di 256 KiB",
                                    "Tool response exceeds 256 KiB limit",
                                )
                            )
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    result = (
                        json.loads(body)
                        if content_type == "application/json" or content_type.endswith("+json")
                        else body.decode("utf-8")
                    )
                    # JSON strictly serializable, including plain-text responses.
                    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
                    credentials = (tool.get("token"), *url_secrets(tool["url"]))
                    if any(
                        secret and json.dumps(secret, ensure_ascii=False)[1:-1] in encoded
                        for secret in credentials
                    ):
                        raise ValueError(
                            tr(
                                "La risposta dell'endpoint conteneva una credenziale ed è stata bloccata",
                                "Endpoint response contained a credential and was blocked",
                            )
                        )
                    return result, {"requests_attempted": 1, "cost": 0.0, "usage": {"total_tokens": 0}}
        except (httpx.HTTPError, ValueError, UnicodeError) as error:
            message = (
                tr(
                    f"Endpoint {tool['name']} non raggiungibile ({type(error).__name__})",
                    f"Endpoint {tool['name']} unreachable ({type(error).__name__})",
                )
                if isinstance(error, httpx.HTTPError)
                else str(error)[:1000]
            )
            raise GenerationError(message, {"requests_attempted": 1, "cost": 0.0}) from None

    return ledger.call("endpoint_tool", 0, perform)[0] if ledger else perform()[0]


def same_endpoint_origin(current_url: str, revision_url: str) -> bool:
    from urllib.parse import urlsplit

    current, revision = urlsplit(current_url), urlsplit(revision_url)
    current_port = current.port or (443 if current.scheme == "https" else 80)
    revision_port = revision.port or (443 if revision.scheme == "https" else 80)
    return (
        current.scheme.casefold(), (current.hostname or "").casefold(), current_port
    ) == (
        revision.scheme.casefold(), (revision.hostname or "").casefold(), revision_port
    )


def resolve_endpoint_revision(store, identifier, revision_id):
    from raglab.agent_models import HttpEndpointManifest

    tool = endpoint(store, identifier, private=True)
    if not revision_id:
        return tool
    revision = store.load_node_definition(revision_id)
    parameters = revision["parameters"]
    manifest = parameters.get("endpoint_manifest")
    if (
        revision["node_type"] != "http"
        or parameters.get("endpoint_id") != identifier
        or not isinstance(manifest, dict)
        or manifest.get("endpoint_id") != identifier
    ):
        raise ValueError(
            tr(
                "La revisione HTTP non corrisponde all'endpoint selezionato",
                "HTTP revision does not match the selected endpoint",
            )
        )
    try:
        pinned = HttpEndpointManifest.model_validate(manifest)
    except ValueError:
        raise ValueError(
            tr("Manifest della revisione HTTP non valido", "Invalid HTTP revision manifest")
        ) from None
    if not same_endpoint_origin(tool["url"], pinned.url):
        raise ValueError(
            tr(
                "Origine endpoint cambiata dalla revisione; aggiorna la revisione prima di "
                "inviare la credenziale",
                "Endpoint origin changed since the revision; update the revision before "
                "sending credentials",
            )
        )
    revision_url = restore_url_credentials(public_url(pinned.url), tool["url"])
    return {
        **tool,
        "url": revision_url,
        "name": pinned.name,
        "input_schema": pinned.input_schema,
        "timeout_seconds": pinned.timeout_seconds,
    }


class ToolTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict = Field(default_factory=dict)


class GraphEndpointTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict = Field(default_factory=dict)
    library_revision_id: str | None = Field(default=None, min_length=1, max_length=64)
    output_schema: dict = Field(default_factory=lambda: {"type": "object"})
    output_path: str = Field(
        default="",
        max_length=200,
        pattern=r"^(?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)?$",
    )

    @field_validator("output_schema")
    @classmethod
    def valid_output_schema(cls, value):
        from raglab.python_tools import _validate_draft2020_schema

        return _validate_draft2020_schema(value)


def install(app, store):
    @app.get("/api/tools/endpoints")
    def catalog():
        return list_endpoints(store)

    @app.post("/api/tools/endpoints")
    def create(config: EndpointTool):
        try:
            return save_endpoint(store, config)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/tools/endpoints/{identifier}")
    def update(identifier: str, config: EndpointTool):
        try:
            return save_endpoint(store, config, identifier)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.delete("/api/tools/endpoints/{identifier}")
    def remove(identifier: str):
        try:
            endpoint(store, identifier)
            (directory(store) / f"{identifier}.json").unlink()
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/tools/endpoints/{identifier}/delete")
    def delete(identifier: str):
        try:
            endpoint(store, identifier)
            (directory(store) / f"{identifier}.json").unlink()
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/tools/endpoints/{identifier}/test")
    def test(identifier: str, body: ToolTest):
        try:
            return {"result": call_endpoint(endpoint(store, identifier, private=True), body.arguments)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/tools/endpoints/{identifier}/graph-test")
    def test_graph_node(identifier: str, body: GraphEndpointTest):
        from raglab.graph_values import validate_json_output

        try:
            tool = resolve_endpoint_revision(store, identifier, body.library_revision_id)
            result = call_endpoint(tool, body.arguments)
            return {
                "result": validate_json_output(
                    body.output_schema,
                    body.output_path,
                    result,
                )
            }
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
