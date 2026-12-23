"""Immutable references to saved node revisions used by runs and cache keys."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple

from raglab.graphs import Graph, Node
from raglab.models import digest
from raglab.url_credentials import public_url


class GraphDependencies(NamedTuple):
    endpoints: dict[tuple[str, ...], dict | str]
    skills: Mapping[str, Mapping[str, str] | None]
    snapshots: list[dict]


def _execution_config(value: Any) -> Any:
    """Remove editor/provenance metadata while preserving executable configuration."""
    if isinstance(value, dict):
        return {
            key: public_url(child) if key == "url" and isinstance(child, str) else _execution_config(child)
            for key, child in value.items()
            if key not in {"layout", "library_source_revision_id"}
        }
    if isinstance(value, list):
        return [_execution_config(child) for child in value]
    return value


def _configured_nodes(graph: Graph, scope: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Node]]:
    graph = graph.normalized()
    order, _ = graph.validate_detailed(_allow_control=bool(scope))
    active = set(order)
    for node in graph.nodes:
        if node.id not in active:
            continue
        path = (*scope, node.id)
        yield path, node
        nested = node.parameters.get("body_graph" if node.type == "repeat" else "strategy_graph")
        if isinstance(nested, dict):
            yield from _configured_nodes(Graph.model_validate(nested), path)


def resolve_graph_dependencies(graph: Graph, store) -> GraphDependencies:
    """Freeze reachable workspace resources, including unavailable conditional endpoints."""
    from raglab.endpoint_tools import resolve_endpoint_revision
    from raglab.skills_store import resolve_skills, skill_config_hash

    nodes = list(_configured_nodes(graph))
    skill_refs = [
        (path, item["skill_id"])
        for path, node in nodes
        if not node.parameters.get("strategy_graph")
        for item in node.parameters.get("skills", ())
    ]
    skills = resolve_skills(store, (identifier for _, identifier in skill_refs))
    endpoints: dict[tuple[str, ...], dict | str] = {}
    snapshots: list[dict] = []
    for path, node in nodes:
        if node.type != "http" or not (identifier := node.parameters.get("endpoint_id")):
            continue
        try:
            if node.library_revision_id:
                revision = store.load_node_definition(node.library_revision_id)
                if revision["definition_id"] != node.library_definition_id:
                    from raglab.i18n import tr

                    raise ValueError(
                        tr(
                            "La revisione HTTP non corrisponde alla definizione selezionata",
                            "The HTTP revision does not match the selected definition",
                        )
                    )
            tool = resolve_endpoint_revision(store, identifier, node.library_revision_id)
        except (ValueError, OSError) as error:
            endpoints[path] = str(error)
            snapshots.append({
                "node_path": list(path),
                "kind": "http_endpoint",
                "resource_id": identifier,
                "name": identifier,
                "config_hash": digest({"missing_http_endpoint": identifier}),
            })
            continue
        endpoints[path] = tool
        manifest = {key: tool.get(key) for key in ("id", "name", "url", "input_schema", "timeout_seconds")}
        manifest["url"] = public_url(tool["url"])
        snapshots.append({
            "node_path": list(path),
            "kind": "http_endpoint",
            "resource_id": identifier,
            "name": tool["name"],
            "config_hash": digest(manifest),
            "endpoint": manifest,
        })
    for path, identifier in set(skill_refs):
        skill = skills[identifier]
        snapshots.append({
            "node_path": list(path),
            "kind": "skill",
            "resource_id": identifier,
            "name": identifier,
            "config_hash": skill_config_hash(skill),
        })
    snapshots.sort(key=lambda item: (item["node_path"], item["kind"], item["resource_id"]))
    return GraphDependencies(endpoints, skills, snapshots)


def graph_dependency_snapshot(graph: Any, store) -> list[dict[str, Any]]:
    return resolve_graph_dependencies(Graph.model_validate(graph), store).snapshots


def safe_node_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    sanitized = dict(parameters)
    manifest = parameters.get("endpoint_manifest")
    if isinstance(manifest, dict) and isinstance(manifest.get("url"), str):
        sanitized["endpoint_manifest"] = {**manifest, "url": public_url(manifest["url"])}
    for key in ("strategy_graph", "body_graph"):
        if isinstance(parameters.get(key), dict):
            sanitized[key] = safe_graph_snapshot(parameters[key])
    return sanitized


def safe_graph_snapshot(graph: Any) -> dict[str, Any]:
    raw_graph = graph.model_dump(mode="json") if hasattr(graph, "model_dump") else graph
    if not isinstance(raw_graph, dict):
        return {}
    return {
        **raw_graph,
        "nodes": [
            {**node, "parameters": safe_node_parameters(node.get("parameters") or {})}
            if isinstance(node, dict) else node
            for node in raw_graph.get("nodes", ())
        ],
    }


def public_workspace_dependencies(snapshots: list[dict]) -> list[dict]:
    public = []
    for snapshot in snapshots:
        manifest = snapshot.get("endpoint")
        if isinstance(manifest, dict) and isinstance(manifest.get("url"), str):
            snapshot = {**snapshot, "endpoint": {**manifest, "url": public_url(manifest["url"])}}
        public.append(snapshot)
    return public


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


def effective_revision_signature(graph: Any, store, dependencies: GraphDependencies | None = None):
    """Return cache material for pinned nodes and resources captured for execution."""
    revisions = node_revision_snapshot(graph, store)
    snapshots = (
        dependencies.snapshots if dependencies is not None else graph_dependency_snapshot(graph, store)
    )
    if revisions or snapshots:
        return {"node_revisions": revisions, "workspace_dependencies": snapshots}
    return None
