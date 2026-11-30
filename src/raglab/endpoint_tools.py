"""Tool personalizzati POST JSON: registro privato e chiamate limitate e osservabili."""

import json
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from fastapi import HTTPException
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from referencing import Registry
from referencing.exceptions import Unresolvable

from raglab.agent_tools import Connection
from raglab.generation import GenerationError
from raglab.storage import write_json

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
            raise ValueError("Nome riservato: scegli un nome diverso per il tool")
        return value

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        try:
            return Connection.valid_url(value)
        except ValueError:
            raise ValueError("Inserisci un endpoint HTTP/HTTPS senza credenziali nell'URL") from None

    @field_validator("input_schema")
    @classmethod
    def valid_schema(cls, value):
        if len(json.dumps(value, allow_nan=False).encode()) > 16384 or value.get("type") != "object":
            raise ValueError("Lo schema deve descrivere un oggetto JSON, entro 16 KiB")
        if value.get("$schema", "https://json-schema.org/draft/2020-12/schema") != (
            "https://json-schema.org/draft/2020-12/schema"
        ):
            raise ValueError("Usa JSON Schema draft 2020-12")

        def walk(item, depth=0):
            if depth > 40:
                raise ValueError("Schema troppo annidato")
            if isinstance(item, dict):
                for key, child in item.items():
                    if key in {"$ref", "$dynamicRef"} and (
                        not isinstance(child, str) or not child.startswith("#")
                    ):
                        raise ValueError("I riferimenti dello schema devono essere locali (#/$defs/...)")
                    walk(child, depth + 1)
            elif isinstance(item, list):
                for child in item:
                    walk(child, depth + 1)

        walk(value)
        try:
            Draft202012Validator.check_schema(value)
        except SchemaError as error:
            raise ValueError("Schema parametri non valido: " + error.message[:500]) from None
        return value


def directory(store):
    path = store.root / ".endpoint-tools"
    path.mkdir(exist_ok=True)
    return path


def endpoint(store, identifier, *, private=False):
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError("Riferimento al tool personalizzato non valido")
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError("Tool personalizzato non presente in questo account")
    value = json.loads(path.read_text(encoding="utf-8"))
    secret = value.pop("secret", "")
    value["has_token"] = bool(secret)
    if private:
        value["token"] = (
            Fernet((directory(store) / "master.key").read_bytes()).decrypt(secret.encode()).decode()
            if secret
            else ""
        )
    return value


def list_endpoints(store):
    return [endpoint(store, p.stem) for p in sorted(directory(store).glob("*.json"))]


def save_endpoint(store, config, identifier=None):
    previous = endpoint(store, identifier, private=True) if identifier else {}
    if any(t["name"] == config.name and t["id"] != identifier for t in list_endpoints(store)):
        raise ValueError("Esiste già un tool con questo nome")
    identifier = identifier or uuid4().hex
    path = directory(store)
    key = path / "master.key"
    try:
        with key.open("xb") as output:
            output.write(Fernet.generate_key())
    except FileExistsError:
        pass
    token = config.token.get_secret_value() if config.token is not None else previous.get("token", "")
    value = {
        "id": identifier,
        **config.model_dump(mode="json", exclude={"token"}),
        "secret": Fernet(key.read_bytes()).encrypt(token.encode()).decode() if token else "",
    }
    write_json(path / f"{identifier}.json", value)
    return endpoint(store, identifier)


def validate_arguments(tool, arguments):
    try:
        if not isinstance(arguments, dict) or len(json.dumps(arguments, allow_nan=False).encode()) > MAX_BODY:
            raise ValueError("I parametri devono essere un oggetto JSON entro 64 KiB")
        Draft202012Validator(tool["input_schema"], registry=Registry()).validate(arguments)
    except ValidationError as error:
        location = ".".join(map(str, error.absolute_path)) or "parametri"
        raise ValueError(f"{tool['name']}: {location}: {error.message[:500]}") from None
    except (ValueError, TypeError, RecursionError, Unresolvable) as error:
        raise ValueError("Parametri del tool non validi: " + str(error)[:500]) from None


def call_endpoint(tool, arguments, *, ledger=None, transport=None):
    validate_arguments(tool, arguments)

    def perform():
        headers = {"Accept": "application/json, text/plain"}
        if tool.get("token"):
            headers["Authorization"] = "Bearer " + tool["token"]
        try:
            with httpx.Client(
                timeout=tool["timeout_seconds"], follow_redirects=False, transport=transport
            ) as client:
                with client.stream("POST", tool["url"], headers=headers, json=arguments) as response:
                    if not 200 <= response.status_code < 300:
                        raise ValueError(f"Endpoint {tool['name']}: HTTP {response.status_code}")
                    chunks, size = [], 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_RESPONSE:
                            raise ValueError("Risposta del tool oltre il limite di 256 KiB")
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    result = (
                        json.loads(body)
                        if content_type == "application/json" or content_type.endswith("+json")
                        else body.decode("utf-8")
                    )
                    # JSON strictly serializable, including plain-text responses.
                    json.dumps(result, allow_nan=False)
                    return result, {"requests_attempted": 1, "cost": 0.0, "usage": {"total_tokens": 0}}
        except (httpx.HTTPError, ValueError, UnicodeError) as error:
            message = (
                f"Endpoint {tool['name']} non raggiungibile ({type(error).__name__})"
                if isinstance(error, httpx.HTTPError)
                else str(error)[:1000]
            )
            raise GenerationError(message, {"requests_attempted": 1, "cost": 0.0}) from None

    return ledger.call("endpoint_tool", 0, perform)[0] if ledger else perform()[0]


class ToolTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: dict = Field(default_factory=dict)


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
