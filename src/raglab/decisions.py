"""Typed System One decisions: TypeSafe Jev and a self-hosted Laya server."""

import json
import math
from uuid import uuid4

import httpx
from fastapi import HTTPException
from pydantic import Field, ValidationError

from raglab.agent_models import DecisionConfig
from raglab.agent_tools import Connection
from raglab.generation import GenerationError
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.secrets import SecretStore
from raglab.storage import write_json


class DecisionConnection(Connection):
    provider: str = Field(pattern=r"^(jev|laya)$")


def directory(store):
    path = store.root / ".decision-connections"
    path.mkdir(exist_ok=True)
    return path


def connection(store, identifier, private=False):
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError(
            tr(
                "Scegli una connessione Jev o Laya nelle impostazioni del nodo",
                "Select a Jev or Laya connection in node settings",
            )
        )
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError(
            tr(
                "Connessione decision model assente in questo account",
                "Decision model connection not found in this workspace",
            )
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("url"), str)
        or value.get("provider") not in {"jev", "laya"}
        or not isinstance(value.get("secret"), str)
        or value.get("id") not in {None, identifier}
    ):
        raise ValueError(
            tr("Connessione decision model non valida", "Invalid decision model connection")
        )
    value.setdefault("id", identifier)
    secret = value.pop("secret")
    if private:
        value["token"] = SecretStore(directory(store) / "master.key").decrypt(secret)
    return value


def list_connections(store):
    """List valid decision model connections, skipping stray or malformed files."""
    items = []
    for path in sorted(directory(store).glob("*.json")):
        if not path.is_file():
            continue
        try:
            items.append(connection(store, path.stem))
        except (ValueError, ValidationError, json.JSONDecodeError, OSError):
            continue
    return sorted(items, key=lambda item: (str(item.get("name", "")).casefold(), str(item.get("id", ""))))


def save(store, config):
    path = directory(store)
    secret_store = SecretStore(path / "master.key")
    identifier = uuid4().hex
    value = config.model_dump(include={"name", "url", "provider"})
    value.update(
        id=identifier,
        secret=secret_store.encrypt(config.token.get_secret_value()),
    )
    write_json(path / f"{identifier}.json", value)
    return connection(store, identifier)


def decide(inputs, params, store, ledger, *, transport=None):
    config = DecisionConfig.model_validate(params)
    remote = connection(store, config.connection_id, private=True)
    if remote["provider"] != config.mode:
        raise ValueError(
            tr(
                "La connessione selezionata appartiene a un altro decision model",
                "Selected connection belongs to a different decision model",
            )
        )
    question = {"type": config.question_type, "instructions": config.prompt}
    if config.question_type == "choice":
        question["criteria"] = {"a": config.route_a, "b": config.route_b}
    elif config.question_type == "noul":
        question["criteria"] = {"true": config.route_a, "false": config.route_b}
    else:
        question["criteria"] = [config.route_b, config.route_a]
    state = {"question": inputs["query"].effective}
    if inputs.get("previous"):
        state["previous_answer"] = inputs["previous"].text
    payload = {"model": config.decision_model, "state": state, "questions": {"route": question}}

    def perform():
        try:
            headers = {"Authorization": "Bearer " + remote["token"]} if remote["token"] else {}
            with pooled_client(
                timeout=30, follow_redirects=False, transport=transport, client_cls=httpx.Client
            ) as client:
                with client.stream("POST", remote["url"], json=payload, headers=headers) as response:
                    response.raise_for_status()
                    data = bytearray()
                    for chunk in response.iter_bytes():
                        data.extend(chunk)
                        if len(data) > 1024 * 1024:
                            raise ValueError(
            tr("Risposta decision model oltre 1 MiB", "Decision model response exceeds 1 MiB")
        )
            value = json.loads(data)
            answer = value["answers"]["route"]
            if answer.get("type", config.question_type) != config.question_type:
                raise ValueError(
            tr("Tipo di decisione diverso dalla domanda", "Decision type does not match the request")
        )
            if config.question_type == "choice":
                route = answer["choice"]
                confidence = answer["confidence"]
                if route not in {"a", "b"}:
                    raise ValueError(tr("Scelta fuori dalle opzioni A/B", "Choice outside A/B options"))
            else:
                probability = answer["noul" if config.question_type == "noul" else "score"]
                if (
                    type(probability) not in {int, float}
                    or not math.isfinite(probability)
                    or not 0 <= probability <= 1
                ):
                    raise ValueError(tr("Punteggio della decisione non valido", "Invalid decision score"))
                route = "a" if probability >= config.threshold else "b"
                confidence = (
                    max(probability, 1 - probability)
                    if config.question_type == "noul" or answer.get("confidence") is None
                    else answer["confidence"]
                )
            if (
                type(confidence) not in {int, float}
                or not math.isfinite(confidence)
                or not 0 <= confidence <= 1
            ):
                raise ValueError(tr("Confidenza non valida", "Invalid confidence value"))
            fallback = confidence < config.confidence_threshold
            result = {
                "provider": config.mode,
                "model": value.get("model", config.decision_model),
                "answer": answer,
                "route": config.fallback if fallback else route,
                "confidence": confidence,
                "fallback_used": fallback,
            }
            return result, {
                "model": result["model"],
                "usage": value.get("usage"),
                "requests_attempted": 1,
                "cost": None,
                "configuration": {
                    "provider": config.mode,
                    "connection_id": config.connection_id,
                    "question": question,
                },
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            message = (
                tr(
                    f"{config.mode.title()}: endpoint non raggiungibile o accesso rifiutato",
                    f"{config.mode.title()}: endpoint unreachable or access denied",
                )
                if isinstance(error, httpx.HTTPError)
                else tr(f"Decisione non valida: {error}", f"Invalid decision: {error}")
            )
            raise GenerationError(message, {"requests_attempted": 1, "cost": None}) from None

    result, _ = ledger.call(config.mode + "_decision", len(json.dumps(payload).encode()), perform)
    from raglab.progress import emit

    emit("decision", node_id=ledger.node_id, **result)
    route = result["route"]
    return {
        "route_a": inputs["query"] if route == "a" else None,
        "route_b": inputs["query"] if route == "b" else None,
        "decision": result,
        "diagnostics": {**result, "label": config.route_a if route == "a" else config.route_b},
    }


def install(app, store):
    @app.get("/api/decisions/connections")
    def connections():
        return list_connections(store)

    @app.post("/api/decisions/connections")
    def create(config: DecisionConnection):
        try:
            return save(store, config)
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from None

    @app.delete("/api/decisions/connections/{identifier}")
    def remove(identifier: str):
        try:
            connection(store, identifier)
            (directory(store) / f"{identifier}.json").unlink()
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(404, str(error)) from None
