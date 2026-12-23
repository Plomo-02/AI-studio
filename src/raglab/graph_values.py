"""Safe value bindings and output validation shared by executable graph nodes."""

from __future__ import annotations

import json
from typing import Any

from jsonschema import Draft202012Validator, SchemaError
from referencing import Registry
from referencing.exceptions import Unresolvable

from raglab.i18n import tr


def bound_arguments(bindings: dict[str, dict[str, str]], inputs: dict[str, Any]) -> dict[str, Any]:
    from raglab.engine import serializable

    arguments = {}
    for name, binding in bindings.items():
        port = binding["port"]
        if port not in inputs or inputs[port] is None:
            raise ValueError(
                tr(
                    f"Binding '{name}': input non disponibile ({port})",
                    f"Binding '{name}': input unavailable ({port})",
                )
            )
        value = serializable(inputs[port])
        if port == "query" and isinstance(value, dict):
            value["effective"] = inputs[port].effective
        for part in binding.get("path", "").split(".") if binding.get("path") else ():
            if not isinstance(value, dict) or part not in value:
                raise ValueError(
                    tr(
                        f"Binding '{name}': campo non presente ({part})",
                        f"Binding '{name}': field not found ({part})",
                    )
                )
            value = value[part]
        arguments[name] = value
    json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    return arguments


def validate_json_output(schema: dict[str, Any], output_path: str, result: Any) -> Any:
    if not isinstance(schema, dict) or len(json.dumps(schema, allow_nan=False).encode()) > 16384:
        raise ValueError(
            tr(
                "Lo schema di uscita deve essere un oggetto JSON entro 16 KiB",
                "Output schema must be a JSON object within 16 KiB",
            )
        )

    def check_local_refs(value: Any, depth: int = 0) -> None:
        if depth > 40:
            raise ValueError(tr("Schema di uscita troppo annidato", "Output schema is nested too deeply"))
        if isinstance(value, dict):
            for key, child in value.items():
                if key in {"$ref", "$dynamicRef"} and (
                    not isinstance(child, str) or not child.startswith("#")
                ):
                    raise ValueError(
                        tr(
                            "I riferimenti dello schema devono essere locali (#/$defs/...)",
                            "Schema references must be local (#/$defs/...)",
                        )
                    )
                check_local_refs(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check_local_refs(child, depth + 1)

    check_local_refs(schema)
    try:
        Draft202012Validator.check_schema(schema)
        errors = list(Draft202012Validator(schema, registry=Registry()).iter_errors(result))
    except SchemaError as error:
        raise ValueError(
            tr("Schema di uscita non valido: ", "Invalid output schema: ") + error.message[:300]
        ) from None
    except Unresolvable:
        raise ValueError(
            tr(
                "Riferimento locale non risolto nello schema di uscita",
                "Unresolved local reference in output schema",
            )
        ) from None
    if errors:
        location = ".".join(map(str, errors[0].absolute_path)) or "output"
        raise ValueError(
            tr(
                f"Output non conforme allo schema: {location}",
                f"Output does not match schema: {location}",
            )
        )
    for part in output_path.split(".") if output_path else ():
        if not isinstance(result, dict) or part not in result:
            raise ValueError(
                tr(f"output_path non trovato: {part}", f"output_path not found: {part}")
            )
        result = result[part]
    try:
        return json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        raise ValueError(
            tr("L'output deve essere JSON compatibile", "Output must be JSON-serializable")
        ) from None
