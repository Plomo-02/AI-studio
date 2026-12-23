"""Custom Python tools registry and isolated subprocess runner (`python -I`)."""

from __future__ import annotations

import ast
import json
import keyword
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from jsonschema import Draft202012Validator, SchemaError, ValidationError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import ValidationError as PydanticValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from raglab.config import LocalExecutionDisabledError, is_local_execution_enabled, require_local_execution
from raglab.i18n import tr
from raglab.storage import ResourceNotFoundError, write_json

MAX_INPUT_BYTES = 64 * 1024
DEFAULT_MIN_OUTPUT_BYTES = 1024
DEFAULT_MAX_OUTPUT_BYTES = 65536
MAX_OUTPUT_BYTES_LIMIT = 262144
DEFAULT_PYTHON_CODE = (
    "def run(args: dict, context: dict):\n"
    '    return {"result": args}\n'
)
_RUNNER_PATH = Path(__file__).with_name("_python_tool_runner.py").resolve()


class PythonToolExecutionError(ValueError):
    """Raised when an isolated Python tool fails due to runtime error, timeout, or output limit."""

    def __init__(self, message: str, *, kind: str = "runtime", duration_ms: float = 0.0) -> None:
        super().__init__(message)
        self.kind = kind
        self.duration_ms = duration_ms


def _validate_draft2020_schema(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(tr("Lo schema deve essere un oggetto JSON", "Schema must be a JSON object"))
    if len(json.dumps(value, allow_nan=False).encode("utf-8")) > 16384 or value.get("type") != "object":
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

    def walk(item: Any, depth: int = 0) -> None:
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


class PythonToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z][a-zA-Z0-9_]*$")
    description: str = Field(min_length=1, max_length=2000)
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }
    )
    code: str = Field(min_length=1, max_length=100_000)
    timeout_seconds: float = Field(default=10, ge=1, le=30)
    max_output_bytes: int = Field(
        default=DEFAULT_MAX_OUTPUT_BYTES,
        ge=DEFAULT_MIN_OUTPUT_BYTES,
        le=MAX_OUTPUT_BYTES_LIMIT,
    )

    @field_validator("name")
    @classmethod
    def valid_name(cls, value: str) -> str:
        if (
            value in {"search", "read_document", "calculator", "load_skill"}
            or value.startswith("mcp_")
            or keyword.iskeyword(value)
        ):
            raise ValueError(
                tr(
                    "Nome riservato: scegli un nome diverso per lo script Python",
                    "Reserved name: choose a different Python script name",
                )
            )
        return value

    @field_validator("input_schema")
    @classmethod
    def valid_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validate_draft2020_schema(value)

    @field_validator("code")
    @classmethod
    def valid_python_code(cls, value: str) -> str:
        try:
            tree = ast.parse(value)
        except SyntaxError as error:
            raise ValueError(
                tr(
                    f"Errore di sintassi Python alla riga {error.lineno}: {error.msg}",
                    f"Python syntax error on line {error.lineno}: {error.msg}",
                )
            ) from None
        has_run = any(isinstance(node, ast.FunctionDef) and node.name == "run" for node in tree.body)
        if not has_run:
            raise ValueError(
                tr(
                    "Lo script Python deve definire a livello top-level "
                    "`def run(args: dict, context: dict):`",
                    "Python script must define top-level `def run(args: dict, context: dict):`",
                )
            )
        return value


class PythonToolTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    args: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)


class GraphPythonTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: Any
    args: dict[str, Any] = Field(default_factory=dict)


def validate_graph_python_result(config, result: Any) -> Any:
    from raglab.graph_values import validate_json_output

    schema = (
        config.get("output_schema", {"type": "object"})
        if isinstance(config, dict)
        else config.output_schema
    )
    output_path = config.get("output_path", "") if isinstance(config, dict) else config.output_path
    return validate_json_output(schema, output_path, result)


def directory(store) -> Path:
    path = store.root / ".python-tools"
    path.mkdir(exist_ok=True)
    return path


def get_python_tool(store, identifier: str) -> dict[str, Any]:
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ResourceNotFoundError(
            tr("Riferimento allo script Python non valido", "Invalid Python script reference")
        )
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ResourceNotFoundError(
            tr("Script Python non presente in questo account", "Python script not found in this workspace")
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("code"), str)
        or not isinstance(value.get("input_schema"), dict)
        or value.get("id") not in {None, identifier}
    ):
        raise ValueError(tr("Definizione script Python non valida", "Invalid Python script definition"))
    value.setdefault("id", identifier)
    value.setdefault("timeout_seconds", 10)
    value.setdefault("max_output_bytes", DEFAULT_MAX_OUTPUT_BYTES)
    return value


def list_python_tools(store) -> list[dict[str, Any]]:
    """List valid custom Python tools, skipping stray or malformed files."""
    items: list[dict[str, Any]] = []
    for path in sorted(directory(store).glob("*.json")):
        if not path.is_file():
            continue
        try:
            items.append(get_python_tool(store, path.stem))
        except (ValueError, ResourceNotFoundError, PydanticValidationError, json.JSONDecodeError, OSError):
            continue
    return sorted(items, key=lambda item: (str(item.get("name", "")).casefold(), str(item.get("id", ""))))


def save_python_tool(
    store,
    config: PythonToolDefinition,
    identifier: str | None = None,
) -> dict[str, Any]:
    previous = get_python_tool(store, identifier) if identifier is not None else None
    if any(item["name"] == config.name and item["id"] != identifier for item in list_python_tools(store)):
        raise ValueError(
            tr(
                "Esiste già uno script Python con questo nome",
                "A Python script with this name already exists",
            )
        )
    identifier = identifier or uuid4().hex
    now = datetime.now(UTC).isoformat()
    value = {
        "id": identifier,
        **config.model_dump(mode="json"),
        "created_at": previous.get("created_at", now) if previous else now,
        "updated_at": now,
    }
    write_json(directory(store) / f"{identifier}.json", value)
    return get_python_tool(store, identifier)


def delete_python_tool(store, identifier: str) -> None:
    get_python_tool(store, identifier)
    (directory(store) / f"{identifier}.json").unlink()


def _coerce_tool_dict(tool: PythonToolDefinition | dict[str, Any]) -> dict[str, Any]:
    if isinstance(tool, PythonToolDefinition):
        return tool.model_dump(mode="json")
    if isinstance(tool, dict):
        return tool
    raise TypeError(tr("Definizione script Python non valida", "Invalid Python script definition"))


def validate_python_tool_arguments(tool: dict[str, Any], args: Any) -> dict[str, Any]:
    if args is None:
        args = {}
    try:
        if (
            not isinstance(args, dict)
            or len(json.dumps(args, allow_nan=False).encode("utf-8")) > MAX_INPUT_BYTES
        ):
            raise ValueError(
                tr(
                    "I parametri devono essere un oggetto JSON entro 64 KiB",
                    "Parameters must be a JSON object within 64 KiB",
                )
            )
        Draft202012Validator(tool["input_schema"], registry=Registry()).validate(args)
    except ValidationError as error:
        location = ".".join(map(str, error.absolute_path)) or tr("parametri", "parameters")
        raise ValueError(f"{tool['name']}: {location}: {error.message[:500]}") from None
    except (ValueError, TypeError, RecursionError, Unresolvable) as error:
        raise ValueError(
            tr("Parametri dello script non validi: ", "Invalid script parameters: ") + str(error)[:500]
        ) from None
    return args


def execute_python_tool_with_meta(
    tool: PythonToolDefinition | dict[str, Any],
    args: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    *,
    allow_local_execution: bool | None = None,
) -> dict[str, Any]:
    """Execute a custom Python tool inside an isolated `python -I` subprocess."""
    require_local_execution("script Python custom", explicit=allow_local_execution)
    tool_data = _coerce_tool_dict(tool)
    validated_args = validate_python_tool_arguments(tool_data, args)
    safe_context = context if isinstance(context, dict) else {}
    timeout_seconds = float(tool_data.get("timeout_seconds", 10))
    max_output_bytes = int(tool_data.get("max_output_bytes", DEFAULT_MAX_OUTPUT_BYTES))
    max_output_bytes = max(DEFAULT_MIN_OUTPUT_BYTES, min(MAX_OUTPUT_BYTES_LIMIT, max_output_bytes))

    stdin_bytes = json.dumps(
        {
            "code": tool_data["code"],
            "args": validated_args,
            "context": safe_context,
            "max_output_bytes": max_output_bytes,
        },
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="raglab-pytool-") as tmpdir:
        clean_env = {
            "PATH": "",
            "PYTHONIOENCODING": "utf-8",
            "TMPDIR": tmpdir,
            "TEMP": tmpdir,
            "TMP": tmpdir,
        }
        proc = subprocess.Popen(
            [sys.executable, "-I", str(_RUNNER_PATH)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=tmpdir,
            env=clean_env,
        )
        try:
            stdout_bytes, stderr_bytes = proc.communicate(input=stdin_bytes, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            duration_ms = round((time.monotonic() - started) * 1000, 2)
            name = tool_data.get("name", "python_tool")
            raise PythonToolExecutionError(
                tr(
                    f"Script '{name}' interrotto per timeout dopo {timeout_seconds:g}s",
                    f"Script '{name}' exceeded timeout ({timeout_seconds:g}s)",
                ),
                kind="timeout",
                duration_ms=duration_ms,
            ) from None

    duration_ms = round((time.monotonic() - started) * 1000, 2)
    # Envelope includes JSON framing + optional stdout; raw fd-1 bypass is also bounded.
    if len(stdout_bytes) > max_output_bytes + 65536:
        raise PythonToolExecutionError(
            tr(
                f"Output dello script oltre il limite configurato ({max_output_bytes} byte)",
                f"Script output exceeded configured limit ({max_output_bytes} bytes)",
            ),
            kind="output_limit",
            duration_ms=duration_ms,
        )
    try:
        envelope = json.loads(stdout_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        err_text = stderr_bytes.decode("utf-8", errors="replace").strip()[:500]
        detail = err_text or stdout_bytes.decode("utf-8", errors="replace").strip()[:500]
        raise PythonToolExecutionError(
            tr(
                f"Errore di esecuzione sottoprocesso Python: {detail or f'exit code {proc.returncode}'}",
                f"Python subprocess execution error: {detail or f'exit code {proc.returncode}'}",
            ),
            kind="runtime",
            duration_ms=duration_ms,
        ) from None

    if not isinstance(envelope, dict) or not envelope.get("ok"):
        raise PythonToolExecutionError(
            str(
                envelope.get("error")
                or tr("Errore esecuzione script Python", "Python script execution error")
            ),
            kind=str(envelope.get("kind") or "runtime"),
            duration_ms=duration_ms,
        )

    return {
        "result": envelope.get("result"),
        "duration_ms": duration_ms,
        "stdout": envelope.get("stdout", ""),
    }


def execute_python_tool(
    tool: PythonToolDefinition | dict[str, Any],
    args: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    *,
    allow_local_execution: bool | None = None,
) -> Any:
    """Execute a custom Python tool in an isolated subprocess and return its JSON result."""
    return execute_python_tool_with_meta(
        tool,
        args,
        context,
        allow_local_execution=allow_local_execution,
    )["result"]


def install(app, store) -> None:
    @app.get("/api/tools/python")
    def catalog():
        return list_python_tools(store)

    @app.post("/api/tools/python")
    def create(config: PythonToolDefinition):
        try:
            return save_python_tool(store, config)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.put("/api/tools/python/{identifier}")
    def update(identifier: str, config: PythonToolDefinition):
        try:
            return save_python_tool(store, config, identifier)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.delete("/api/tools/python/{identifier}")
    def remove(identifier: str):
        try:
            delete_python_tool(store, identifier)
            return {"deleted": True}
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/tools/python/{identifier}/test")
    def test(identifier: str, body: PythonToolTestRequest, request: Request):
        try:
            tool = get_python_tool(store, identifier)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

        try:
            allowed = is_local_execution_enabled(app_state=request.app.state)
            return execute_python_tool_with_meta(
                tool,
                body.args,
                body.context,
                allow_local_execution=allowed,
            )
        except LocalExecutionDisabledError as error:
            raise HTTPException(403, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/tools/python/graph-test")
    def test_graph_node(body: GraphPythonTestRequest, request: Request):
        from raglab.agent_models import PythonNodeConfig

        try:
            config = PythonNodeConfig.model_validate(body.parameters)
            properties = {key: True for key in body.args}
            tool = PythonToolDefinition(
                name="graph_transform",
                description="FlowGraph Python transform",
                input_schema={
                    "type": "object",
                    "properties": properties,
                    "required": list(body.args),
                    "additionalProperties": False,
                },
                code=config.code,
                timeout_seconds=config.timeout_seconds,
                max_output_bytes=config.max_output_bytes,
            )
            meta = execute_python_tool_with_meta(
                tool,
                body.args,
                {},
                allow_local_execution=is_local_execution_enabled(app_state=request.app.state),
            )
            result = validate_graph_python_result(config, meta["result"])
            return {"result": result, "duration_ms": meta["duration_ms"]}
        except LocalExecutionDisabledError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, PydanticValidationError) as error:
            raise HTTPException(422, str(error)) from None
