"""Immutable references to saved node revisions used by runs and cache keys."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from raglab.models import digest


def _execution_config(value: Any) -> Any:
    """Remove editor/provenance metadata while preserving executable configuration."""
    if isinstance(value, dict):
        return {
            key: _public_url(child) if key == "url" and isinstance(child, str) else _execution_config(child)
            for key, child in value.items()
            if key not in {"layout", "library_source_revision_id"}
        }
    if isinstance(value, list):
        return [_execution_config(child) for child in value]
    return value


def _public_url(url: str) -> str:
    sensitive = {
        "token", "api_key", "apikey", "key", "access_token", "auth",
        "authorization", "secret", "client_secret",
    }
    parts = urlsplit(url)
    query = [
        (key, "REPLACE_WITH_SECRET" if key.lower() in sensitive else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    safe_authority = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit((parts.scheme, safe_authority, parts.path, urlencode(query), ""))


def graph_dependency_snapshot(graph: Any, store, resolved_http: dict | None = None) -> list[dict[str, Any]]:
    """Capture mutable workspace resources that affect execution, without credentials."""
    raw_graph = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else graph
    dependencies: list[dict[str, Any]] = []

    def visit(current: dict[str, Any], parent_path: tuple[str, ...] = ()) -> None:
        for node in current.get("nodes", ()):
            if not isinstance(node, dict) or not isinstance(node.get("id"), str):
                continue
            node_id = node["id"]
            path = (*parent_path, node_id)
            params = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
            if node.get("type") == "http" and params.get("endpoint_id"):
                try:
                    saved = (resolved_http or {}).get(path)
                    if saved is None:
                        from raglab.endpoint_tools import endpoint

                        saved = endpoint(store, params["endpoint_id"])
                    manifest = {
                        key: saved.get(key)
                        for key in ("id", "name", "url", "input_schema", "timeout_seconds")
                    }
                    manifest["url"] = _public_url(manifest["url"])
                    full_hash = digest(manifest)
                    dependencies.append(
                        {
                            "node_path": list(path),
                            "kind": "http_endpoint",
                            "resource_id": params["endpoint_id"],
                            "name": saved.get("name"),
                            "config_hash": full_hash,
                            "endpoint": manifest,
                        }
                    )
                except (ValueError, OSError):
                    continue
            for nested_key in ("strategy_graph", "body_graph"):
                nested = params.get(nested_key)
                if isinstance(nested, dict) and isinstance(nested.get("nodes"), list):
                    visit(nested, path)

    if isinstance(raw_graph, dict):
        visit(raw_graph)
    return sorted(dependencies, key=lambda item: tuple(item["node_path"]))


def resolve_http_tools(graph: Any, store) -> dict[tuple[str, ...], dict[str, Any]]:
    """Freeze endpoint settings for this run; keep decrypted tokens only in memory."""
    raw_graph = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else graph
    resolved: dict[tuple[str, ...], dict[str, Any]] = {}

    def visit(current: dict[str, Any], parent_path: tuple[str, ...] = ()) -> None:
        for node in current.get("nodes", ()):
            if not isinstance(node, dict) or not isinstance(node.get("id"), str):
                continue
            node_id = node["id"]
            path = (*parent_path, node_id)
            params = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
            if node.get("type") == "http" and params.get("endpoint_id"):
                from raglab.endpoint_tools import endpoint, same_endpoint_origin

                tool = endpoint(store, params["endpoint_id"], private=True)
                revision_id = node.get("library_revision_id")
                if revision_id:
                    revision = store.load_node_definition(revision_id)
                    revision_params = revision.get("parameters", {})
                    manifest = revision_params.get("endpoint_manifest")
                    if (
                        revision.get("definition_id") != node.get("library_definition_id")
                        or revision_params.get("endpoint_id") != params["endpoint_id"]
                        or not isinstance(manifest, dict)
                        or manifest.get("endpoint_id") != params["endpoint_id"]
                    ):
                        raise ValueError("La revisione HTTP non corrisponde all'endpoint selezionato")
                    if not same_endpoint_origin(tool["url"], manifest["url"]):
                        raise ValueError(
                            "Origine endpoint cambiata dalla revisione; aggiorna la revisione prima di "
                            "inviare la credenziale"
                        )
                    tool.update({key: value for key, value in manifest.items() if key != "endpoint_id"})
                resolved[path] = tool
            for nested_key in ("strategy_graph", "body_graph"):
                nested = params.get(nested_key)
                if isinstance(nested, dict) and isinstance(nested.get("nodes"), list):
                    visit(nested, path)

    if isinstance(raw_graph, dict):
        visit(raw_graph)
    return resolved


def safe_graph_snapshot(graph: Any) -> dict[str, Any]:
    raw_graph = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else graph

    def visit(current: dict[str, Any]) -> None:
        for node in current.get("nodes", ()):
            if not isinstance(node, dict):
                continue
            params = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
            manifest = params.get("endpoint_manifest")
            if isinstance(manifest, dict) and isinstance(manifest.get("url"), str):
                manifest["url"] = _public_url(manifest["url"])
            for nested_key in ("strategy_graph", "body_graph"):
                nested = params.get(nested_key)
                if isinstance(nested, dict):
                    visit(nested)

    if isinstance(raw_graph, dict):
        visit(raw_graph)
        return raw_graph
    return {}


def node_revision_snapshot(graph: Any, store) -> list[dict[str, Any]]:
    """Describe pinned node revisions without copying executable params or secrets."""
    raw_graph = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else graph
    entries: list[dict[str, Any]] = []

    def visit(current: dict[str, Any], parent_path: tuple[str, ...] = ()) -> None:
        for node in current.get("nodes", ()):
            if not isinstance(node, dict):
                continue
            node_id = node.get("id")
            if not isinstance(node_id, str) or not node_id:
                continue
            path = (*parent_path, node_id)
            node_type = str(node.get("type", ""))
            parameters = node.get("parameters") if isinstance(node.get("parameters"), dict) else {}
            revision_id = node.get("library_revision_id")
            definition_id = node.get("library_definition_id")
            if isinstance(revision_id, str) and revision_id:
                try:
                    saved = store.load_node_definition(revision_id)
                except ValueError:
                    saved = None
                entries.append(
                    {
                        "node_path": list(path),
                        "node_id": node_id,
                        "node_type": node_type,
                        "definition_id": definition_id or (saved or {}).get("definition_id"),
                        "revision_id": revision_id,
                        "name": (saved or {}).get("name") or node_type,
                        "config_hash": digest(_execution_config(parameters)),
                        "dependencies": [],
                    }
                )
            for nested_key in ("strategy_graph", "body_graph"):
                nested = parameters.get(nested_key)
                if isinstance(nested, dict) and isinstance(nested.get("nodes"), list):
                    visit(nested, path)

    if isinstance(raw_graph, dict):
        visit(raw_graph)
    entries.sort(key=lambda item: tuple(item["node_path"]))
    for item in entries:
        prefix = item["node_path"]
        item["dependencies"] = [
            {
                key: dependency[key]
                for key in (
                    "node_path",
                    "node_id",
                    "node_type",
                    "definition_id",
                    "revision_id",
                    "name",
                    "config_hash",
                )
            }
            for dependency in entries
            if len(dependency["node_path"]) > len(prefix)
            and dependency["node_path"][: len(prefix)] == prefix
        ]
    return entries


def effective_revision_signature(graph: Any, store) -> dict[str, Any] | None:
    """Return revision-aware cache material only for graphs with pinned actions."""
    revisions = node_revision_snapshot(graph, store)
    resolved_http = resolve_http_tools(graph, store)
    dependencies = graph_dependency_snapshot(graph, store, resolved_http)
    signature = {"node_revisions": revisions, "workspace_dependencies": dependencies}
    return signature if revisions or dependencies else None
