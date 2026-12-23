from __future__ import annotations

from collections import deque
from typing import Any, Literal

from pydantic import Field, ValidationError, model_validator

from raglab.agent_models import (
    AGENTS,
    CONTROL_RECEIVERS,
    NEW_PARAMETERS,
    NEW_PORTS,
    OPTIONAL_INPUTS,
    agent_output_ports,
    is_composable,
    output_node,
)
from raglab.knowledge.agent import GraphAgentConfig
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.models import ChunkConfig, Contract, RetrievalConfig, digest
from raglab.pipeline_models import PARAMETERS, ContextConfig, split_provider_override

NODE_PARAMETER_MODELS = {
    "chunk": ChunkConfig,
    "context": ContextConfig,
    "retrieve": RetrievalConfig,
    "graph_retrieve": GraphRetrievalConfig,
    "graph_agent": GraphAgentConfig,
}


def node_parameter_model(kind: str):
    """Resolve the Pydantic parameter model class for any Flowgraph node type."""
    if kind in NODE_PARAMETER_MODELS:
        return NODE_PARAMETER_MODELS[kind]
    if kind in NEW_PARAMETERS:
        return NEW_PARAMETERS[kind]
    return PARAMETERS.get(kind)


def node_ports(node: Node, kind: str = "query", *, allow_control: bool = False):
    """Resolve static and configuration-declared ports for one node instance."""
    base = (INGESTION if kind == "ingestion" else QUERY).get(node.type)
    if base is None:
        return ({}, {})
    inputs, outputs = base
    if allow_control and kind == "query" and node.type in CONTROL_RECEIVERS:
        inputs = {**inputs, "control": "Control"}
    if node.type in AGENTS:
        outputs = {**outputs, **agent_output_ports(node.parameters)}
    return inputs, outputs


def compatible_port_types(source_type: str, target_type: str) -> bool:
    """A Data input accepts any JSON-compatible typed value; other ports are exact."""
    return source_type == target_type or target_type == "Data" and source_type in {
        "Boolean", "Integer", "Number", "String", "Object", "Array"
    }


def _msg(locale: str, it_text: str, en_text: str) -> str:
    return it_text if locale == "it" else en_text


class Node(Contract):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    type: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    library_definition_id: str | None = Field(default=None, min_length=1, max_length=64)
    library_revision_id: str | None = Field(default=None, min_length=1, max_length=64)
    library_source_revision_id: str | None = Field(default=None, min_length=1, max_length=64)


class Edge(Contract):
    source: str
    source_port: str
    target: str
    target_port: str


class ContextCompatibility(Contract):
    node_id: str
    ignored_parameters: dict[str, Any]


class Graph(Contract):
    schema_version: Literal[1] = 1
    kind: Literal["ingestion", "query"]
    nodes: tuple[Node, ...] = Field(max_length=64)
    edges: tuple[Edge, ...] = Field(max_length=192)
    layout: dict[str, Any] = Field(default_factory=dict)
    result_node: str | None = None
    context_compatibility: tuple[ContextCompatibility, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def legacy_context(cls, value):
        """Read v1 graphs without silently retaining ineffective retrieval controls."""
        if not isinstance(value, dict):
            return value
        if not isinstance(value.get("nodes", ()), (tuple, list)):
            return value
        nodes, notes = [], list(value.get("context_compatibility", ()))
        for item in value.get("nodes", ()):
            node = item.model_dump() if isinstance(item, Node) else item
            if isinstance(node, dict) and node.get("type") == "context":
                params = node.get("parameters", {})
                ignored = (
                    set(params) - ContextConfig.model_fields.keys() if isinstance(params, dict) else set()
                )
                if ignored:
                    # Validate against the old contract: unknown/invalid fields remain errors.
                    RetrievalConfig.model_validate(
                        {key: item for key, item in params.items() if key != "evidence_top_k"}
                    )
                    notes.append(
                        {
                            "node_id": node["id"],
                            "ignored_parameters": {key: params[key] for key in sorted(ignored)},
                        }
                    )
                    node = {
                        **node,
                        "parameters": ContextConfig(
                            context_tokens=params.get("context_tokens", 2400)
                        ).model_dump(),
                    }
            nodes.append(node)
        return {**value, "nodes": nodes, "context_compatibility": notes}

    def compatibility_warnings(self, locale: str = "en"):
        return [
            _msg(
                locale,
                f"{note.node_id}: compatibilita context v1; parametri senza effetto rimossi: ",
                f"{note.node_id}: context v1 compatibility; removed no-op parameters: ",
            )
            + ", ".join(note.ignored_parameters)
            for note in self.context_compatibility
        ]

    def normalized(self):
        """I vecchi grafi possono contenere l'ingresso query di MMR, mai usato dall'algoritmo."""
        mmr = {n.id for n in self.nodes if n.type == "mmr"}
        edges = tuple(e for e in self.edges if not (e.target in mmr and e.target_port == "query"))
        return self.model_copy(update={"edges": edges}) if edges != self.edges else self

    def semantic_hash(
        self,
        *,
        external_inputs: dict[str, dict[str, str]] | None = None,
        _allow_control: bool = False,
    ) -> str:
        normalized = self.normalized()
        if normalized is not self:
            return normalized.semantic_hash(
                external_inputs=external_inputs, _allow_control=_allow_control
            )
        self.validate_graph(external_inputs=external_inputs, _allow_control=_allow_control)
        return digest(
            {
                "schema_version": self.schema_version,
                "kind": self.kind,
                **({"result_node": self.result_node} if self.result_node else {}),
                "nodes": [
                    n.model_dump(exclude={
                        "library_definition_id",
                        "library_revision_id",
                        "library_source_revision_id",
                    })
                    for n in sorted(self.nodes, key=lambda n: n.id)
                ],
                "edges": sorted((e.model_dump() for e in self.edges), key=lambda e: tuple(e.values())),
            }
        )

    def validate_graph(
        self,
        *,
        locale: str = "en",
        external_inputs: dict[str, dict[str, str]] | None = None,
        _strategy_depth: int = 0,
        _allow_control: bool = False,
    ) -> list[str]:
        order, errors = self.validate_detailed(
            locale=locale,
            external_inputs=external_inputs,
            _strategy_depth=_strategy_depth,
            _allow_control=_allow_control,
        )
        if errors:
            raise ValueError(errors[0]["message"])
        return order

    def validate_detailed(
        self,
        *,
        locale: str = "en",
        external_inputs: dict[str, dict[str, str]] | None = None,
        _strategy_depth: int = 0,
        _allow_control: bool = False,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        normalized = self.normalized()
        if normalized is not self:
            return normalized.validate_detailed(
                locale=locale,
                external_inputs=external_inputs,
                _strategy_depth=_strategy_depth,
                _allow_control=_allow_control,
            )
        allowed = INGESTION if self.kind == "ingestion" else QUERY
        errors: list[dict[str, Any]] = []

        def add_error(
            code: str,
            message: str,
            node_id: str | None = None,
            node_path: list[str] | None = None,
        ) -> None:
            error = {"code": code, "message": message, "node_id": node_id}
            if node_path:
                error["node_path"] = node_path
            errors.append(error)

        if not self.nodes:
            add_error(
                "empty_graph",
                _msg(
                    locale,
                    "Grafo vuoto o ID dei nodi duplicati/vuoti",
                    "Empty graph or duplicate/empty node IDs",
                ),
                None,
            )
            return [], errors

        by_id: dict[str, Node] = {}
        seen_ids: set[str] = set()
        for node in self.nodes:
            if not node.id:
                add_error(
                    "empty_node_id",
                    _msg(
                        locale,
                        "Grafo vuoto o ID dei nodi duplicati/vuoti",
                        "Empty graph or duplicate/empty node IDs",
                    ),
                    None,
                )
            elif node.id in seen_ids:
                add_error(
                    "duplicate_node_id",
                    _msg(
                        locale,
                        f"Grafo vuoto o ID dei nodi duplicati/vuoti ({node.id})",
                        f"Duplicate or empty node ID ({node.id})",
                    ),
                    node.id,
                )
            else:
                seen_ids.add(node.id)
                by_id[node.id] = node

        def validate_node_params(node: Node) -> None:
            model = node_parameter_model(node.type)
            if model is None:
                if node.parameters:
                    message = (
                        _msg(
                            locale,
                            f"{node.id}: il nodo {node.type} non accetta parametri",
                            f"{node.id}: node type {node.type} accepts no parameters",
                        )
                        if node.type in NEW_PARAMETERS
                        else _msg(
                            locale,
                            f"{node.id}: il nodo {node.type} non accetta parametri in questa versione",
                            f"{node.id}: node type {node.type} accepts no parameters in this version",
                        )
                    )
                    add_error("invalid_parameters", message, node.id)
                return
            try:
                _, clean_params = (
                    split_provider_override(node.parameters)
                    if node.type in {"generate", "multi_query", "graph_agent"}
                    else (None, node.parameters)
                )
                model.model_validate(clean_params)
            except ValidationError as exc:
                parts = []
                for item in exc.errors():
                    loc = ".".join(str(part) for part in item.get("loc", ()))
                    msg = str(item.get("msg", _msg(locale, "valore non valido", "invalid value")))
                    parts.append(f"{loc}: {msg}" if loc else msg)
                add_error("invalid_parameters", f"{node.id}: {'; '.join(parts) or str(exc)}", node.id)

        for node in self.nodes:
            if node.type not in allowed:
                add_error(
                    "unknown_node_type",
                    _msg(
                        locale,
                        f"Tipo di nodo sconosciuto per {self.kind}: {node.type}",
                        f"Unknown node type for {self.kind}: {node.type}",
                    ),
                    node.id,
                )
            else:
                if node.type == "condition" and not _allow_control:
                    add_error(
                        "condition_scope_only",
                        _msg(
                            locale,
                            "I nodi Condition sono disponibili solo nei grafi di strategia",
                            "Condition nodes are only available inside strategy graphs",
                        ),
                        node.id,
                    )
                if node.type == "repeat" and not _allow_control:
                    add_error(
                        "repeat_scope_only",
                        _msg(
                            locale,
                            "I nodi Repeat sono disponibili solo nei grafi di strategia",
                            "Repeat nodes are only available inside strategy graphs",
                        ),
                        node.id,
                    )
                validate_node_params(node)

        for node in self.nodes:
            if node.type not in {"python", "http"}:
                continue
            config = node_parameter_model(node.type)
            try:
                configured = config.model_validate(node.parameters)
            except ValidationError:
                continue
            if node.type == "http" and not configured.endpoint_id:
                add_error(
                    "missing_endpoint",
                    _msg(
                        locale,
                        f"{node.id}: seleziona un endpoint HTTP",
                        f"{node.id}: select an HTTP endpoint",
                    ),
                    node.id,
                )
            connected = {e.target_port for e in self.edges if e.target == node.id}
            connected.update((external_inputs or {}).get(node.id, {}))
            for name, binding in configured.bindings.items():
                if binding.port not in connected:
                    add_error(
                        "missing_python_binding",
                        _msg(
                            locale,
                            f"{node.id}: il binding '{name}' richiede l'ingresso {binding.port} collegato",
                            f"{node.id}: binding '{name}' requires connected input {binding.port}",
                        ),
                        node.id,
                    )

        for node in self.nodes:
            if node.type not in AGENTS or not (node.parameters or {}).get("strategy_graph"):
                continue
            try:
                config = node_parameter_model(node.type).model_validate(node.parameters)
                strategy = Graph.model_validate(config.strategy_graph)
            except (ValidationError, ValueError) as error:
                add_error(
                    "invalid_strategy",
                    _msg(
                        locale,
                        f"{node.id}: strategia non valida ({error})",
                        f"{node.id}: invalid strategy ({error})",
                    ),
                    node.id,
                )
                continue
            if _strategy_depth >= 3:
                add_error(
                    "strategy_depth_limit",
                    _msg(
                        locale,
                        f"{node.id}: profondità massima delle strategie annidate raggiunta",
                        f"{node.id}: maximum nested strategy depth reached",
                    ),
                    node.id,
                )
                continue
            outer_inputs, outer_outputs = node_ports(node, self.kind, allow_control=_allow_control)
            inner_nodes = {item.id: item for item in strategy.nodes}
            inner_external: dict[str, dict[str, str]] = {}
            for outer_port, endpoint in config.strategy_inputs.items():
                if outer_port not in outer_inputs:
                    add_error(
                        "unknown_strategy_input",
                        _msg(
                            locale,
                            f"{node.id}: input esterno sconosciuto {outer_port}",
                            f"{node.id}: unknown external input {outer_port}",
                        ),
                        node.id,
                    )
                    continue
                target = inner_nodes.get(endpoint.node_id)
                if target is None:
                    add_error(
                        "missing_strategy_input_node",
                        _msg(
                            locale,
                            f"{node.id}: manca {endpoint.node_id}.{endpoint.port}",
                            f"{node.id}: missing {endpoint.node_id}.{endpoint.port}",
                        ),
                        node.id,
                    )
                    continue
                target_type = node_ports(target, strategy.kind, allow_control=True)[0].get(endpoint.port)
                if target_type is None:
                    add_error(
                        "unknown_strategy_input",
                        _msg(
                            locale,
                            f"{node.id}: input interno sconosciuto {endpoint.node_id}.{endpoint.port}",
                            f"{node.id}: unknown inner input {endpoint.node_id}.{endpoint.port}",
                        ),
                        node.id,
                    )
                    continue
                target_bindings = inner_external.setdefault(endpoint.node_id, {})
                if endpoint.port in target_bindings:
                    add_error(
                        "duplicate_strategy_input",
                        _msg(
                            locale,
                            f"{node.id}: più ingressi esterni puntano a "
                            f"{endpoint.node_id}.{endpoint.port}",
                            f"{node.id}: multiple external inputs target "
                            f"{endpoint.node_id}.{endpoint.port}",
                        ),
                        node.id,
                    )
                    continue
                target_bindings[endpoint.port] = outer_inputs[outer_port]
                if not compatible_port_types(outer_inputs[outer_port], target_type):
                    add_error(
                        "incompatible_strategy_input",
                        _msg(
                            locale,
                            f"{node.id}: {outer_port} ({outer_inputs[outer_port]}) non è compatibile "
                            f"con {endpoint.node_id}.{endpoint.port} ({target_type})",
                            f"{node.id}: {outer_port} ({outer_inputs[outer_port]}) is incompatible "
                            f"with {endpoint.node_id}.{endpoint.port} ({target_type})",
                        ),
                        node.id,
                    )
            for outer_port, endpoint in config.strategy_outputs.items():
                if outer_port not in outer_outputs:
                    add_error(
                        "unknown_strategy_output",
                        _msg(
                            locale,
                            f"{node.id}: uscita esterna sconosciuta {outer_port}",
                            f"{node.id}: unknown external output {outer_port}",
                        ),
                        node.id,
                    )
                    continue
                source = inner_nodes.get(endpoint.node_id)
                source_type = (
                    node_ports(source, strategy.kind, allow_control=True)[1].get(endpoint.port)
                    if source
                    else None
                )
                if source_type is None:
                    add_error(
                        "unknown_strategy_output",
                        _msg(
                            locale,
                            f"{node.id}: uscita interna sconosciuta {endpoint.node_id}.{endpoint.port}",
                            f"{node.id}: unknown inner output {endpoint.node_id}.{endpoint.port}",
                        ),
                        node.id,
                    )
                elif not compatible_port_types(source_type, outer_outputs[outer_port]):
                    add_error(
                        "incompatible_strategy_output",
                        _msg(
                            locale,
                            f"{node.id}: {endpoint.node_id}.{endpoint.port} ({source_type}) non è "
                            f"compatibile con {outer_port} ({outer_outputs[outer_port]})",
                            f"{node.id}: {endpoint.node_id}.{endpoint.port} ({source_type}) is "
                            f"incompatible with {outer_port} ({outer_outputs[outer_port]})",
                        ),
                        node.id,
                    )
            answer_binding = config.strategy_outputs.get("answer")
            if answer_binding and strategy.result_node != answer_binding.node_id:
                add_error(
                    "invalid_strategy_result",
                    _msg(
                        locale,
                        f"{node.id}: l'uscita answer deve provenire dal nodo risultato interno",
                        f"{node.id}: the answer output must come from the inner result node",
                    ),
                    node.id,
                )
            _, inner_errors = strategy.validate_detailed(
                locale=locale,
                external_inputs=inner_external,
                _strategy_depth=_strategy_depth + 1,
                _allow_control=True,
            )
            for inner_error in inner_errors:
                leaf = inner_error.get("node_id")
                inner_path = inner_error.get("node_path") or ([leaf] if leaf else [])
                add_error(
                    f"strategy_{inner_error['code']}",
                    f"{node.id}/{inner_error['message']}",
                    leaf or node.id,
                    [node.id, *inner_path],
                )

        for node in self.nodes:
            if node.type != "repeat" or not (node.parameters or {}).get("body_graph"):
                continue
            try:
                config = node_parameter_model("repeat").model_validate(node.parameters)
                body = Graph.model_validate(config.body_graph)
            except (ValidationError, ValueError) as error:
                add_error(
                    "invalid_repeat",
                    _msg(
                        locale,
                        f"{node.id}: il grafo body non è valido ({error})",
                        f"{node.id}: body graph is invalid ({error})",
                    ),
                    node.id,
                )
                continue
            if _strategy_depth >= 3:
                add_error(
                    "strategy_depth_limit",
                    _msg(
                        locale,
                        f"{node.id}: profondità massima delle strategie annidate raggiunta",
                        f"{node.id}: maximum nested strategy depth reached",
                    ),
                    node.id,
                )
                continue
            outer_inputs, outer_outputs = node_ports(node, self.kind, allow_control=_allow_control)
            body_nodes = {item.id: item for item in body.nodes}
            inner_external: dict[str, dict[str, str]] = {}

            def input_endpoint(
                label: str,
                endpoint,
                port_type: str,
                body_nodes=body_nodes,
                body_kind=body.kind,
                repeat_node=node,
                inner_external=inner_external,
            ) -> None:
                target = body_nodes.get(endpoint.node_id)
                accepted = node_ports(target, body_kind, allow_control=True)[0] if target else {}
                target_type = accepted.get(endpoint.port)
                if target_type is None:
                    add_error(
                        "invalid_repeat_input",
                        _msg(
                            locale,
                            f"{repeat_node.id}: input body sconosciuto "
                            f"{endpoint.node_id}.{endpoint.port}",
                            f"{repeat_node.id}: unknown body input {endpoint.node_id}.{endpoint.port}",
                        ),
                        repeat_node.id,
                    )
                    return
                target_bindings = inner_external.setdefault(endpoint.node_id, {})
                if endpoint.port in target_bindings:
                    add_error(
                        "duplicate_repeat_input",
                        _msg(
                            locale,
                            f"{repeat_node.id}: più ingressi puntano a "
                            f"{endpoint.node_id}.{endpoint.port}",
                            f"{repeat_node.id}: multiple inputs target "
                            f"{endpoint.node_id}.{endpoint.port}",
                        ),
                        repeat_node.id,
                    )
                    return
                target_bindings[endpoint.port] = port_type
                if not compatible_port_types(port_type, target_type):
                    add_error(
                        "incompatible_repeat_input",
                        _msg(
                            locale,
                            f"{repeat_node.id}: {label} ({port_type}) non è compatibile con "
                            f"{endpoint.node_id}.{endpoint.port} ({target_type})",
                            f"{repeat_node.id}: {label} ({port_type}) is incompatible with "
                            f"{endpoint.node_id}.{endpoint.port} ({target_type})",
                        ),
                        repeat_node.id,
                    )

            for outer_port, endpoint in config.inputs.items():
                source_type = outer_inputs.get(outer_port)
                if source_type is None:
                    add_error(
                        "unknown_repeat_input",
                        _msg(
                            locale,
                            f"{node.id}: input sconosciuto {outer_port}",
                            f"{node.id}: unknown input {outer_port}",
                        ),
                        node.id,
                    )
                    continue
                input_endpoint(outer_port, endpoint, source_type)
            input_endpoint("state", config.state_input, "Data")

            for outer_port, endpoint in config.outputs.items():
                target_type = outer_outputs.get(outer_port)
                source = body_nodes.get(endpoint.node_id)
                source_type = (
                    node_ports(source, body.kind, allow_control=True)[1].get(endpoint.port)
                    if source
                    else None
                )
                if target_type is None or source_type is None:
                    add_error(
                        "unknown_repeat_output",
                        _msg(
                            locale,
                            f"{node.id}: uscita sconosciuta "
                            f"{endpoint.node_id}.{endpoint.port} -> {outer_port}",
                            f"{node.id}: unknown output "
                            f"{endpoint.node_id}.{endpoint.port} -> {outer_port}",
                        ),
                        node.id,
                    )
                elif not compatible_port_types(source_type, target_type):
                    add_error(
                        "incompatible_repeat_output",
                        _msg(
                            locale,
                            f"{node.id}: {endpoint.node_id}.{endpoint.port} ({source_type}) non è "
                            f"compatibile con {outer_port} ({target_type})",
                            f"{node.id}: {endpoint.node_id}.{endpoint.port} ({source_type}) is "
                            f"incompatible with {outer_port} ({target_type})",
                        ),
                        node.id,
                    )
            state_node = body_nodes.get(config.state_output.node_id)
            state_type = (
                node_ports(state_node, body.kind, allow_control=True)[1].get(config.state_output.port)
                if state_node
                else None
            )
            if state_type is None or not compatible_port_types(state_type, "Data"):
                add_error(
                    "invalid_repeat_state",
                    _msg(
                        locale,
                        f"{node.id}: state_output deve essere compatibile con JSON",
                        f"{node.id}: state_output must be JSON-compatible",
                    ),
                    node.id,
                )
            continue_node = body_nodes.get(config.continue_output.node_id)
            continue_type = (
                node_ports(continue_node, body.kind, allow_control=True)[1].get(config.continue_output.port)
                if continue_node
                else None
            )
            if continue_type != "Boolean":
                add_error(
                    "invalid_repeat_condition",
                    _msg(
                        locale,
                        f"{node.id}: continue_output deve essere Boolean",
                        f"{node.id}: continue_output must be Boolean",
                    ),
                    node.id,
                )
            _, body_errors = body.validate_detailed(
                locale=locale,
                external_inputs=inner_external,
                _strategy_depth=_strategy_depth + 1,
                _allow_control=True,
            )
            for body_error in body_errors:
                leaf = body_error.get("node_id")
                child_path = body_error.get("node_path") or ([leaf] if leaf else [])
                add_error(
                    f"repeat_{body_error['code']}",
                    f"{node.id}/{body_error['message']}",
                    leaf or node.id,
                    [node.id, *child_path],
                )

        if _strategy_depth == 0:
            def embedded_node_count(graph: Graph, depth: int = 0) -> int:
                if depth > 3:
                    return 257
                count = len(graph.nodes)
                for item in graph.nodes:
                    raw = (item.parameters or {}).get("strategy_graph") or (
                        item.parameters or {}
                    ).get("body_graph")
                    if raw:
                        try:
                            count += embedded_node_count(Graph.model_validate(raw), depth + 1)
                        except ValidationError:
                            continue
                return count

            if embedded_node_count(self) > 256:
                add_error("strategy_node_limit", "Nested strategies may contain at most 256 nodes per run")

        for node_id, ports in (external_inputs or {}).items():
            node = by_id.get(node_id)
            if node is None:
                add_error(
                    "missing_strategy_input_node",
                    f"External input references missing node {node_id}",
                    node_id,
                )
                continue
            accepted = node_ports(node, self.kind, allow_control=_allow_control)[0]
            for port, source_type in ports.items():
                if port not in accepted:
                    add_error("unknown_strategy_input", f"Unknown external input {node_id}.{port}", node_id)
                elif not compatible_port_types(source_type, accepted[port]):
                    add_error(
                        "incompatible_strategy_input",
                        f"Incompatible external input type {source_type} for {node_id}.{port} "
                        f"({accepted[port]})",
                        node_id,
                    )

        incoming: dict[str, list[str]] = {n.id: [] for n in self.nodes if n.id}
        outgoing: dict[str, list[str]] = {n.id: [] for n in self.nodes if n.id}
        occupied: set[tuple[str, str]] = set()
        occupied.update(
            (node_id, port)
            for node_id, ports in (external_inputs or {}).items()
            for port in ports
        )
        for edge in self.edges:
            if edge.source not in by_id or edge.target not in by_id:
                existing = (
                    edge.target if edge.target in by_id else (edge.source if edge.source in by_id else None)
                )
                add_error(
                    "missing_edge_node",
                    _msg(locale, "Arco con riferimento a nodo mancante", "Edge references a missing node"),
                    existing,
                )
                continue
            source_node = by_id[edge.source]
            target_node = by_id[edge.target]
            if source_node.type not in allowed or target_node.type not in allowed:
                continue
            source_ports = node_ports(source_node, self.kind, allow_control=_allow_control)[1]
            target_ports = node_ports(target_node, self.kind, allow_control=_allow_control)[0]
            if edge.source_port not in source_ports or edge.target_port not in target_ports:
                offending = edge.source if edge.source_port not in source_ports else edge.target
                add_error(
                    "unknown_port",
                    _msg(
                        locale,
                        f"Porta sconosciuta nell'arco {edge.source}.{edge.source_port} "
                        f"verso {edge.target}.{edge.target_port}. "
                        f"Uscite {source_node.type}: {', '.join(source_ports)}; "
                        f"ingressi {target_node.type}: {', '.join(target_ports)}",
                        f"Unknown port in edge {edge.source}.{edge.source_port} "
                        f"to {edge.target}.{edge.target_port}. "
                        f"{source_node.type} outputs: {', '.join(source_ports)}; "
                        f"{target_node.type} inputs: {', '.join(target_ports)}",
                    ),
                    offending,
                )
                continue
            if not compatible_port_types(source_ports[edge.source_port], target_ports[edge.target_port]):
                add_error(
                    "incompatible_port_type",
                    _msg(
                        locale,
                        f"Porte di tipo incompatibile: {edge.source}.{edge.source_port} "
                        f"({source_ports[edge.source_port]}) verso {edge.target}.{edge.target_port} "
                        f"({target_ports[edge.target_port]})",
                        f"Incompatible port types: {edge.source}.{edge.source_port} "
                        f"({source_ports[edge.source_port]}) to {edge.target}.{edge.target_port} "
                        f"({target_ports[edge.target_port]})",
                    ),
                    edge.target,
                )
                continue
            key = (edge.target, edge.target_port)
            if key in occupied:
                add_error(
                    "duplicate_input_edge",
                    _msg(
                        locale,
                        f"Una porta di input può ricevere un solo arco ({edge.target}.{edge.target_port})",
                        f"An input port can only receive one connection ({edge.target}.{edge.target_port})",
                    ),
                    edge.target,
                )
                continue
            occupied.add(key)
            incoming[edge.target].append(edge.source)
            outgoing[edge.source].append(edge.target)

        indegree = {key: len(value) for key, value in incoming.items()}
        queue = deque(sorted(k for k, v in indegree.items() if not v))
        order: list[str] = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for target in outgoing[current]:
                indegree[target] -= 1
                if not indegree[target]:
                    queue.append(target)
        if len(order) != len(by_id):
            cycle_node = next((n.id for n in self.nodes if n.id and indegree.get(n.id, 0) > 0), None)
            add_error(
                "cycle",
                _msg(locale, "Ciclo non consentito nel grafo RAG", "Cycles are not allowed in the Flowgraph"),
                cycle_node,
            )

        terminals: list[str] = []
        if self.kind == "query" and is_composable(self):
            try:
                terminals = [output_node(self).id]
            except ValueError as error:
                selected_ref = self.result_node if self.result_node in by_id else None
                msg = str(error)
                if locale != "it":
                    if "Seleziona un nodo con uscita risposta" in msg:
                        msg = "Select a node with an Answer output as the pipeline result"
                    elif "Collega i risultati a una sola uscita finale" in msg:
                        msg = "Connect results to a single final output; use Select Answer to merge branches"
                add_error("missing_terminal", msg, selected_ref)
        else:
            terminal_type = "index" if self.kind == "ingestion" else "generate"
            terminals = [n.id for n in self.nodes if n.type == terminal_type]
            if len(terminals) != 1:
                add_error(
                    "missing_terminal",
                    _msg(
                        locale,
                        "Serve esattamente un nodo terminale",
                        "Exactly one terminal node is required",
                    ),
                    terminals[1] if len(terminals) > 1 else None,
                )

        reachable: set[str] = set()
        if len(terminals) == 1 and terminals[0] in incoming:

            def visit(node_id: str) -> None:
                if node_id not in reachable:
                    reachable.add(node_id)
                    for parent in incoming[node_id]:
                        visit(parent)

            visit(terminals[0])
            if not self.result_node and reachable != set(by_id):
                for node in self.nodes:
                    if node.id and node.id not in reachable:
                        add_error(
                            "disconnected_nodes",
                            _msg(
                                locale,
                                f"Sono presenti nodi scollegati dal risultato: {node.id}",
                                f"Nodes disconnected from the result node: {node.id}",
                            ),
                            node.id,
                        )
        elif not self.result_node:
            reachable = set(by_id)

        nodes_to_check = [n for n in self.nodes if n.id in reachable]
        for node in nodes_to_check:
            if node.type not in allowed:
                continue
            if node.type.endswith("_merge") and not incoming.get(node.id):
                add_error(
                    "missing_input",
                    _msg(
                        locale,
                        f"Collega almeno un ingresso al nodo {node.id}",
                        f"Connect at least one input to node {node.id}",
                    ),
                    node.id,
                )
            if node.type == "generate":
                has_data_input = any(
                    (node.id, p) in occupied for p in ("query", "context", "evidence", "previous", "data")
                )
                has_prompt = bool(str((node.parameters or {}).get("prompt") or "").strip())
                if not has_data_input and not has_prompt:
                    add_error(
                        "missing_input",
                        _msg(
                            locale,
                            f"Collega almeno un ingresso (domanda, contesto, evidenze o risposta precedente) "
                            f"oppure configura un prompt per {node.id}",
                            f"Connect at least one input (query, context, evidence, or previous answer) "
                            f"or configure a prompt for {node.id}",
                        ),
                        node.id,
                    )
            for port in node_ports(node, self.kind)[0]:
                if port not in OPTIONAL_INPUTS.get(node.type, set()) and (node.id, port) not in occupied:
                    add_error(
                        "missing_input",
                        _msg(
                            locale,
                            f"Input obbligatorio non collegato: {node.id}.{port}",
                            f"Required input not connected: {node.id}.{port}",
                        ),
                        node.id,
                    )

        if self.kind == "query" and not is_composable(self) and all(n.type in QUERY for n in self.nodes):
            for node_type in QUERY:
                matching = [n for n in self.nodes if n.type == node_type]
                count = len(matching)
                if count > 1 or (node_type in {"query", "index_ref", "context", "generate"} and count != 1):
                    add_error(
                        "invalid_node_count",
                        _msg(
                            locale,
                            f"La pipeline richiede un solo nodo {node_type}",
                            f"Pipeline requires exactly one {node_type} node",
                        ),
                        matching[1].id if count > 1 else None,
                    )
            retrievers = [n for n in self.nodes if n.type in {"retrieve", "graph_retrieve"}]
            if len(retrievers) != 1:
                add_error(
                    "invalid_retriever_count",
                    _msg(
                        locale,
                        "Serve un solo retrieval: classico oppure GraphRAG",
                        "Requires a single retriever: classic Retrieval or GraphRAG",
                    ),
                    retrievers[1].id if len(retrievers) > 1 else None,
                )
            else:
                retrieve_node = retrievers[0]
                rewrite = next((n for n in self.nodes if n.type == "rewrite"), None)
                if rewrite and not any(
                    e.target == rewrite.id
                    and e.target_port == "query"
                    and e.source in by_id
                    and by_id[e.source].type == "query"
                    for e in self.edges
                ):
                    add_error(
                        "invalid_rewrite_order",
                        _msg(
                            locale,
                            "Rewrite deve ricevere la domanda originale e precedere gli altri trasformatori",
                            "Rewrite must receive the original question and precede other query transformers",
                        ),
                        rewrite.id,
                    )
                agent = next((n for n in self.nodes if n.type == "graph_agent"), None)
                if agent:
                    if retrieve_node.type != "graph_retrieve":
                        add_error(
                            "invalid_graph_agent",
                            _msg(
                                locale,
                                "Agent Graph richiede un nodo GraphRAG",
                                "Agent Graph requires a GraphRAG node",
                            ),
                            agent.id,
                        )
                    for port in ("query", "plan"):
                        if not any(
                            e.source == agent.id
                            and e.source_port == port
                            and e.target == retrieve_node.id
                            and e.target_port == port
                            for e in self.edges
                        ):
                            add_error(
                                "invalid_graph_agent_edge",
                                _msg(
                                    locale,
                                    "Agent Graph deve collegare query e piano direttamente a GraphRAG",
                                    "Agent Graph must connect query and plan directly to GraphRAG",
                                ),
                                agent.id,
                            )
                try:
                    retrieval_config = (
                        GraphRetrievalConfig.model_validate(retrieve_node.parameters)
                        if retrieve_node.type == "graph_retrieve"
                        else RetrievalConfig.model_validate(retrieve_node.parameters)
                    )
                    incompatible_hyde = retrieval_config.mode == "bm25" or (
                        retrieval_config.mode == "graph" and retrieval_config.seed_mode == "lexical"
                    )
                    if agent:
                        _, agent_params = split_provider_override(agent.parameters)
                        policy = GraphAgentConfig.model_validate(agent_params)
                        incompatible_hyde = not any(m != "lexical" for m in policy.allowed_seed_modes) or (
                            policy.on_error == "manual" and retrieval_config.seed_mode == "lexical"
                        )
                    hyde_node = next((n for n in self.nodes if n.type == "hyde"), None)
                    if hyde_node and incompatible_hyde:
                        add_error(
                            "incompatible_hyde",
                            _msg(
                                locale,
                                "HyDE richiede retrieval denso/ibrido oppure seed GraphRAG densi/ibridi",
                                "HyDE requires dense/hybrid retrieval or dense/hybrid GraphRAG seeds",
                            ),
                            hyde_node.id,
                        )
                except ValidationError:
                    pass
                multi = next((n for n in self.nodes if n.type == "multi_query"), None)
                if multi:
                    ancestors: set[str] = set()

                    def collect(node_id: str) -> None:
                        for parent in incoming.get(node_id, []):
                            if parent not in ancestors:
                                ancestors.add(parent)
                                collect(parent)

                    collect(multi.id)
                    if any(by_id[a].type == "hyde" for a in ancestors if a in by_id):
                        add_error(
                            "invalid_query_order",
                            _msg(locale, "Multi-query deve precedere HyDE", "Multi-query must precede HyDE"),
                            multi.id,
                        )
                for edge in self.edges:
                    if (
                        edge.target in by_id
                        and edge.source in by_id
                        and by_id[edge.target].type in {"generate", "mmr", "rerank"}
                        and edge.target_port == "query"
                        and by_id[edge.source].type not in {"query", "rewrite"}
                    ):
                        add_error(
                            "invalid_query_input",
                            _msg(
                                locale,
                                "Generazione, MMR e reranking devono ricevere la domanda originale",
                                "Answer, MMR, and Reranking must receive the original question",
                            ),
                            edge.target,
                        )

        active_order = [identifier for identifier in order if identifier in reachable]
        return active_order, errors


_INDEX_TOOL_NAMES = {"search", "read_document"}


def _nested_subgraphs(node: Node) -> list[Graph]:
    """Return validated nested strategy/repeat graphs referenced by a node."""
    params = node.parameters or {}
    nested: list[Graph] = []
    for key in ("strategy_graph", "body_graph"):
        raw = params.get(key)
        if raw:
            try:
                nested.append(Graph.model_validate(raw))
            except (ValidationError, ValueError):
                continue
    return nested


def _tools_require_index(tools_node: Node) -> bool:
    """Return True if a tools node exposes workspace-index tools."""
    raw = (tools_node.parameters or {}).get("enabled")
    enabled = raw if isinstance(raw, (list, tuple, set)) else ["search", "read_document", "calculator"]
    return bool(set(enabled) & _INDEX_TOOL_NAMES)


def graph_requires_index(
    graph: Graph,
    active_ids: set[str] | None = None,
    _depth: int = 0,
) -> bool:
    """Return True iff executing the active slice of `graph` requires a workspace/node document index."""
    if active_ids is None:
        order, _ = graph.validate_detailed()
        active_ids = set(order) if order else {n.id for n in graph.nodes}
    index_node_types = {
        "index_ref",
        "retrieve",
        "graph_retrieve",
        "self_rag",
        "graph_agent",
        "mmr",
        "context",
    }
    by_id = {n.id: n for n in graph.nodes}
    for node in graph.nodes:
        if node.id not in active_ids:
            continue
        if node.type in index_node_types:
            return True
        if node.type in AGENTS:
            if any(e.target == node.id and e.target_port == "index" for e in graph.edges):
                return True
            for e in graph.edges:
                if e.target == node.id and e.target_port == "tools":
                    tools_node = by_id.get(e.source)
                    if (
                        tools_node is not None
                        and tools_node.type == "tools"
                        and _tools_require_index(tools_node)
                    ):
                        return True
            inline = (node.parameters or {}).get("inline_tools")
            if isinstance(inline, dict):
                inline_enabled = inline.get("enabled")
                if isinstance(inline_enabled, (list, tuple, set)) and (
                    set(inline_enabled) & _INDEX_TOOL_NAMES
                ):
                    return True
        if _depth < 4:
            for sub in _nested_subgraphs(node):
                if graph_requires_index(sub, _depth=_depth + 1):
                    return True
    return False


def graph_requires_question(
    graph: Graph,
    active_ids: set[str] | None = None,
    _depth: int = 0,
) -> bool:
    """Return True iff executing the active slice of `graph` consumes a user question node."""
    if active_ids is None:
        order, _ = graph.validate_detailed()
        active_ids = set(order) if order else {n.id for n in graph.nodes}
    for node in graph.nodes:
        if node.id not in active_ids:
            continue
        if node.type == "query":
            return True
        if _depth < 4:
            for sub in _nested_subgraphs(node):
                if graph_requires_question(sub, _depth=_depth + 1):
                    return True
    return False


def node_requires_llm(node: Node, *, generate: bool = True) -> bool:
    """Return True if evaluating this node requires a configured chat/LLM model."""
    if node.type == "generate":
        return bool(generate)
    if node.type in {*AGENTS, "multi_query", "hyde", "graph_agent", "rewrite"}:
        return True
    if node.type in {"router", "complexity_router"}:
        return (node.parameters or {}).get("mode", "llm") == "llm"
    if node.type == "rerank":
        return (node.parameters or {}).get("mode") == "llm_rerank"
    return False


def validate_provider_capabilities(
    graph: Graph,
    store,
    *,
    active_ids: set[str] | None = None,
    generate: bool = True,
    llm_injected: bool = False,
    check_credentials: bool = False,
    locale: str = "en",
) -> tuple[list[str], bool]:
    """Validate node AI provider capabilities and chat credentials against workspace profiles."""
    if store is None:
        return [], True
    from raglab.generation import ConfigurationError
    from raglab.pipeline_models import RerankConfig
    from raglab.providers import resolve_client_config, resolve_provider_profile

    by_id = {n.id: n for n in graph.nodes}
    warnings: list[str] = []
    ready = True
    for node in graph.nodes:
        if active_ids is not None and node.id not in active_ids:
            continue
        if node.type == "rerank":
            try:
                configured = RerankConfig.model_validate(node.parameters)
            except ValidationError:
                continue
            if configured.mode == "cross_encoder_local":
                from raglab.late_chunking import is_local_ml_available

                if not is_local_ml_available():
                    ready = False
                    warnings.append(
                        f"{node.id}: "
                        + _msg(
                            locale,
                            "La modalità cross_encoder_local richiede l'extra opzionale .[local-ml]; "
                            "usa api_rerank, llm_rerank o il nodo mmr.",
                            "Mode cross_encoder_local requires optional extra .[local-ml]; "
                            "use api_rerank, llm_rerank, or the mmr node.",
                        )
                    )
                continue
            try:
                profile = resolve_provider_profile(store, role="rerank", provider_id=configured.provider_id)
            except ValueError as err:
                ready = False
                warnings.append(f"{node.id}: {err}")
                continue
            if configured.mode == "api_rerank" and not profile.capabilities.rerank:
                ready = False
                warnings.append(
                    f"{node.id}: "
                    + _msg(
                        locale,
                        f"Il profilo AI «{profile.name}» non supporta l'endpoint /rerank; "
                        "usa la modalità locale llm_rerank oppure il nodo mmr.",
                        f"AI profile «{profile.name}» does not support /rerank; "
                        "use local llm_rerank mode or the mmr node.",
                    )
                )
            elif configured.mode == "llm_rerank":
                if not profile.capabilities.chat:
                    ready = False
                    warnings.append(
                        f"{node.id}: "
                        + _msg(
                            locale,
                            f"Il profilo AI «{profile.name}» non supporta la capacità Chat richiesta da "
                            "llm_rerank; seleziona un profilo chat oppure usa il nodo mmr.",
                            f"AI profile «{profile.name}» does not support Chat capability required by "
                            "llm_rerank; select a chat profile or use the mmr node.",
                        )
                    )
                elif check_credentials and not llm_injected:
                    try:
                        resolve_client_config(
                            store,
                            role="rerank",
                            provider_id=configured.provider_id,
                            model=configured.model,
                        )
                    except (ConfigurationError, ValueError) as err:
                        ready = False
                        warnings.append(f"{node.id}: {err}")
            continue

        if llm_injected or not check_credentials:
            continue

        try:
            node_provider_id, clean_params = split_provider_override(node.parameters)
        except ValidationError:
            continue

        if not node_requires_llm(node, generate=generate):
            continue

        node_model = clean_params.get("model") or clean_params.get("easy_model")
        if node.type == "generate" and node_provider_id is None:
            model_edge = next(
                (e for e in graph.edges if e.target == node.id and e.target_port == "model"),
                None,
            )
            if model_edge and model_edge.source in by_id:
                src_node = by_id[model_edge.source]
                if active_ids is None or src_node.id in active_ids:
                    try:
                        src_pid, src_params = split_provider_override(src_node.parameters)
                    except ValidationError:
                        src_pid, src_params = None, {}
                    if src_pid is not None:
                        node_provider_id = src_pid
                    if node_model is None:
                        node_model = src_params.get("easy_model") or src_params.get("model")

        try:
            resolve_client_config(
                store,
                role="generation",
                provider_id=node_provider_id,
                model=node_model if isinstance(node_model, str) and node_model.strip() else None,
            )
        except (ConfigurationError, ValueError) as err:
            ready = False
            warnings.append(f"{node.id}: {err}")
            continue

        if node.type == "agent_loop" and clean_params.get("reviewer_provider_id"):
            rev_model = clean_params.get("reviewer_model") or node_model
            try:
                resolve_client_config(
                    store,
                    role="generation",
                    provider_id=clean_params.get("reviewer_provider_id"),
                    model=rev_model if isinstance(rev_model, str) and rev_model.strip() else None,
                )
            except (ConfigurationError, ValueError) as err:
                ready = False
                warnings.append(f"{node.id}: {err}")

    return warnings, ready


INGESTION = {
    "documents": ({}, {"documents": "Documents"}),
    "parse": ({"documents": "Documents"}, {"text": "CanonicalDocuments"}),
    "chunk": ({"text": "CanonicalDocuments"}, {"chunks": "Chunks"}),
    "index": ({"chunks": "Chunks"}, {"index": "IndexRef"}),
}
QUERY = {
    "query": ({}, {"query": "Query"}),
    "rewrite": ({"query": "Query"}, {"query": "Query"}),
    "index_ref": ({}, {"index": "IndexRef"}),
    "multi_query": ({"query": "Query"}, {"query": "Query"}),
    "hyde": ({"query": "Query"}, {"query": "Query"}),
    "graph_agent": ({"query": "Query", "index": "IndexRef"}, {"query": "Query", "plan": "GraphSearchPlan"}),
    "retrieve": ({"query": "Query", "index": "IndexRef"}, {"evidence": "Evidence[]"}),
    "graph_retrieve": (
        {"query": "Query", "index": "IndexRef", "plan": "GraphSearchPlan"},
        {"evidence": "Evidence[]"},
    ),
    "mmr": ({"evidence": "Evidence[]"}, {"evidence": "Evidence[]"}),
    "rerank": ({"query": "Query", "evidence": "Evidence[]"}, {"evidence": "Evidence[]"}),
    "context": ({"evidence": "Evidence[]"}, {"context": "Context"}),
    "generate": (
        {
            "query": "Query",
            "context": "Context",
            "evidence": "Evidence[]",
            "previous": "Answer",
            "model": "ModelRef",
            "data": "Data",
        },
        {"answer": "Answer"},
    ),
}
QUERY.update(NEW_PORTS)


def default_graphs(chunk: ChunkConfig, retrieval: RetrievalConfig) -> tuple[Graph, Graph]:
    ingestion = Graph(
        kind="ingestion",
        nodes=(
            Node(id="documents", type="documents"),
            Node(id="parse", type="parse"),
            Node(id="chunk", type="chunk", parameters=chunk.effective_parameters()),
            Node(id="index", type="index"),
        ),
        edges=(
            Edge(source="documents", source_port="documents", target="parse", target_port="documents"),
            Edge(source="parse", source_port="text", target="chunk", target_port="text"),
            Edge(source="chunk", source_port="chunks", target="index", target_port="chunks"),
        ),
    )
    query = Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters=retrieval.model_dump()),
            Node(
                id="context",
                type="context",
                parameters=ContextConfig(context_tokens=retrieval.context_tokens).model_dump(),
            ),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    )
    return ingestion, query
