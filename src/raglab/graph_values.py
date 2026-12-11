"""Safe value bindings and output validation shared by executable graph nodes."""

from __future__ import annotations

import json
from typing import Any

from jsonschema import Draft202012Validator, SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable


def bound_arguments(bindings: dict[str, dict[str, str]], inputs: dict[str, Any]) -> dict[str, Any]:
    from raglab.engine import serializable

    arguments = {}
    for name, binding in bindings.items():
        port = binding["port"]
        if port not in inputs or inputs[port] is None:
            raise ValueError(f"Binding '{name}': input non disponibile ({port})")
        value = serializable(inputs[port])
        if port == "query" and isinstance(value, dict):
            value["effective"] = inputs[port].effective
        for part in binding.get("path", "").split(".") if binding.get("path") else ():
            if not isinstance(value, dict) or part not in value:
                raise ValueError(f"Binding '{name}': campo non presente ({part})")
            value = value[part]
        arguments[name] = value
    json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    return arguments


def validate_json_output(
    schema: dict[str, Any], output_path: str, result: Any, *, secret: str | None = None
) -> Any:
    if secret:
        try:
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise ValueError("La risposta dell'endpoint non è JSON compatibile") from None
        if secret in encoded:
            raise ValueError("La risposta dell'endpoint conteneva una credenziale ed è stata bloccata")
    if not isinstance(schema, dict) or len(json.dumps(schema, allow_nan=False).encode()) > 16384:
        raise ValueError("Lo schema di uscita deve essere un oggetto JSON entro 16 KiB")

    def check_local_refs(value: Any, depth: int = 0) -> None:
        if depth > 40:
            raise ValueError("Schema di uscita troppo annidato")
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"$ref", "$dynamicRef"} and (
                    not isinstance(child, str) or not child.startswith("#")
                ):
                    raise ValueError("I riferimenti dello schema devono essere locali (#/$defs/...)")
                check_local_refs(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check_local_refs(child, depth + 1)

    check_local_refs(schema)
    try:
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema, registry=Registry()).iter_errors(result))
    except SchemaError as error:
        raise ValueError("Schema di uscita non valido: " + error.message[:300]) from None
    except Unresolvable:
        raise ValueError("Riferimento locale non risolto nello schema di uscita") from None
    if errors:
        location = ".".join(map(str, errors[0].absolute_path)) or "output"
        raise ValueError(f"Output non conforme allo schema: {location}")
    for part in output_path.split(".") if output_path else ():
        if not isinstance(result, dict) or part not in result:
            raise ValueError(f"output_path non trovato: {part}")
        result = result[part]
    try:
        return json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("L'output deve essere JSON compatibile") from None
