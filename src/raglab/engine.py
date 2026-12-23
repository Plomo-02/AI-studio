from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from raglab.graphs import Graph, node_ports
from raglab.i18n import tr
from raglab.observability import traced
from raglab.progress import ExecutionCancelledError
from raglab.storage import Store


def serializable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: serializable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [serializable(item) for item in value]
    return value


@traced("nodo", fields=("node_id", "node_type", "trace_params"), result_fields=("diagnostics", "answer"))
def invoke_node(handler, node_id, node_type, inputs, params, trace_params=None):
    return handler(inputs, params)


def execute_graph(
    graph: Graph,
    handlers: dict[str, Callable],
    store: Store,
    trace: list[dict],
    on_node: Callable | None = None,
    *,
    scope_path: tuple[str, ...] = (),
    configuration_scope: tuple[str, ...] | None = None,
    external_inputs: dict[str, dict[str, Any]] | None = None,
    external_input_types: dict[str, dict[str, str]] | None = None,
    external_input_ports: dict[str, dict[str, str]] | None = None,
) -> dict[str, dict]:
    """Esegue gli archi validati; lo stesso contratto potrà essere fornito dal canvas."""
    graph = graph.normalized()
    if configuration_scope is None:
        configuration_scope = scope_path
    order = graph.validate_graph(
        external_inputs=external_input_types, _allow_control=bool(scope_path)
    )
    nodes = {node.id: node for node in graph.nodes}
    outputs, events = {}, {}
    for node_id in order:
        from raglab.progress import checkpoint, emit

        checkpoint()
        node = nodes[node_id]
        node_path = [*scope_path, node_id]
        configuration_node_path = [*configuration_scope, node_id]
        emit(
            "node_started", node_id=node_id, node_type=node.type, node_path=node_path,
            configuration_node_path=configuration_node_path,
        )
        inputs = {
            edge.target_port: outputs[edge.source][edge.source_port]
            for edge in graph.edges
            if edge.target == node_id
        }
        for port, value in (external_inputs or {}).get(node_id, {}).items():
            if port in inputs:
                raise ValueError(f"Input {node_id}.{port} is both connected and externally bound")
            inputs[port] = value
        event = {
            "node_path": node_path,
            "configuration_node_path": configuration_node_path,
            "node_id": node_id,
            "node_type": node.type,
            "input_artifact": store.put_json(serializable(inputs)),
            "input_bindings": [
                {
                    **edge.model_dump(),
                    "available": inputs[edge.target_port] is not None,
                    "source_output_artifact": events[edge.source].get("output_artifact"),
                }
                for edge in graph.edges
                if edge.target == node_id
            ] + [
                {
                    "source": scope_path[-1] if scope_path else "$input",
                    "source_port": (external_input_ports or {}).get(node_id, {}).get(port, port),
                    "target": node_id,
                    "target_port": port,
                    "available": value is not None,
                    "external": True,
                }
                for port, value in (external_inputs or {}).get(node_id, {}).items()
            ],
        }
        started = time.perf_counter()
        try:
            if on_node:
                on_node(node.id, scope_path, node, graph, configuration_scope)
            inactive = [key for key, value in inputs.items() if value is None]
            merge = node.type in {"evidence_merge", "answer_merge", "tools_merge"}
            ports = node_ports(node, graph.kind, allow_control=bool(scope_path))[1]
            bypassed_parent = any(
                events[e.source]["status"] == "bypassed" for e in graph.edges if e.target == node_id
            )
            if (
                graph.kind == "query"
                and inactive
                and (not merge or (len(inactive) == len(inputs) and not bypassed_parent))
            ):
                outputs[node_id] = {
                    **dict.fromkeys(ports),
                    "diagnostics": {
                        "skipped": True,
                        "reason": tr("Input non attivo: ", "Inactive input: ") + ", ".join(inactive),
                    },
                }
            else:
                outputs[node_id] = invoke_node(
                    handlers[node.type],
                    node.id,
                    node.type,
                    inputs,
                    node.parameters,
                    trace_params=_trace_parameters(node),
                )
            if not isinstance(outputs[node_id], dict) or any(p not in outputs[node_id] for p in ports):
                raise ValueError(
                    tr(
                        f"Il nodo {node_id} non ha prodotto tutte le uscite dichiarate",
                        f"Node {node_id} did not produce all declared outputs",
                    )
                )
            if "diagnostics" in outputs[node_id]:
                event["diagnostics"] = serializable(outputs[node_id]["diagnostics"])
            details = event.get("diagnostics", {})
            status = (
                "skipped"
                if details.get("skipped")
                else "bypassed"
                if details.get("bypassed")
                else "completed"
            )
            event.update(status=status, output_artifact=store.put_json(serializable(outputs[node_id])))
        except ExecutionCancelledError as error:
            event.update(status="cancelled", error=str(error), error_type=type(error).__name__)
            raise
        except Exception as error:
            event.update(status="failed", error=str(error), error_type=type(error).__name__)
            raise
        finally:
            event["duration_ms"] = (time.perf_counter() - started) * 1000
            event["sequence"] = len(trace) + 1
            trace.append(event)
            events[node_id] = event
            emit(
                "node_finished",
                node_id=node_id,
                node_type=node.type,
                node_path=node_path,
                configuration_node_path=configuration_node_path,
                status=event["status"],
                duration_ms=event["duration_ms"],
                error=event.get("error"),
            )
    return outputs


def _trace_parameters(node):
    if node.type == "python":
        return None
    if node.type == "http" or any(key in node.parameters for key in ("strategy_graph", "body_graph")):
        from raglab.graph_revisions import safe_node_parameters

        return safe_node_parameters(node.parameters)
    return node.parameters


def flow_summary(graph: Graph, trace: list[dict]) -> dict:
    """Vista del flusso derivata dalle connessioni ricevute realmente dal motore."""
    graph = graph.normalized()
    from raglab.agent_models import output_node

    planned = graph.validate_graph()
    events = {
        event["node_id"]: event
        for event in trace
        if len(event.get("node_path", [event["node_id"]])) == 1
    }
    states = {
        n.id: events[n.id]["status"] if n.id in events else "not_reached" if n.id in planned else "excluded"
        for n in graph.nodes
    }
    edges = []
    for edge in graph.edges:
        event = events.get(edge.target, {})
        binding = next(
            (b for b in event.get("input_bindings", []) if b["target_port"] == edge.target_port), None
        )
        status = states[edge.target]
        if status in {"completed", "failed", "cancelled", "bypassed", "skipped"}:
            status = (
                "inactive" if status == "skipped" or not binding or not binding["available"] else "passed"
            )
            selected = event.get("diagnostics", {}).get("selected_input")
            if selected and selected != edge.target_port and status == "passed":
                status = "not_selected"
        edges.append(
            {
                **edge.model_dump(),
                "status": status,
                "source_output_artifact": (binding or {}).get("source_output_artifact"),
                "target_input_artifact": event.get("input_artifact"),
            }
        )
    return {
        "implementation": "edge-flow-v1",
        "result_node": output_node(graph).id,
        "planned_order": planned,
        "executed_order": [
            e["node_id"]
            for e in trace
            if len(e.get("node_path", [e["node_id"]])) == 1
            and e["status"] in {"completed", "failed", "cancelled", "bypassed"}
        ],
        "node_states": states,
        "index_refs": {
            n.id: events[n.id].get("diagnostics", {}).get("index_id")
            for n in graph.nodes
            if n.type == "index_ref" and n.id in events
        },
        "edges": edges,
    }
