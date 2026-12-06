from __future__ import annotations

from collections import deque
from typing import Any, Literal

from pydantic import Field, ValidationError, model_validator

from raglab.agent_models import AGENTS, NEW_PARAMETERS, NEW_PORTS, OPTIONAL_INPUTS, is_composable, output_node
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


class Node(Contract):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    type: str
    parameters: dict[str, Any] = Field(default_factory=dict)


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

    def compatibility_warnings(self):
        return [
            f"{note.node_id}: compatibilita context v1; parametri senza effetto rimossi: "
            + ", ".join(note.ignored_parameters)
            for note in self.context_compatibility
        ]

    def normalized(self):
        """I vecchi grafi possono contenere l'ingresso query di MMR, mai usato dall'algoritmo."""
        mmr = {n.id for n in self.nodes if n.type == "mmr"}
        edges = tuple(e for e in self.edges if not (e.target in mmr and e.target_port == "query"))
        return self.model_copy(update={"edges": edges}) if edges != self.edges else self

    def semantic_hash(self) -> str:
        normalized = self.normalized()
        if normalized is not self:
            return normalized.semantic_hash()
        self.validate_graph()
        return digest(
            {
                "schema_version": self.schema_version,
                "kind": self.kind,
                **({"result_node": self.result_node} if self.result_node else {}),
                "nodes": [n.model_dump() for n in sorted(self.nodes, key=lambda n: n.id)],
                "edges": sorted((e.model_dump() for e in self.edges), key=lambda e: tuple(e.values())),
            }
        )

    def validate_graph(self) -> list[str]:
        order, errors = self.validate_detailed()
        if errors:
            raise ValueError(errors[0]["message"])
        return order

    def validate_detailed(self) -> tuple[list[str], list[dict[str, str | None]]]:
        normalized = self.normalized()
        if normalized is not self:
            return normalized.validate_detailed()
        allowed = INGESTION if self.kind == "ingestion" else QUERY
        errors: list[dict[str, str | None]] = []

        def add_error(code: str, message: str, node_id: str | None = None) -> None:
            errors.append({"code": code, "message": message, "node_id": node_id})

        if not self.nodes:
            add_error("empty_graph", "Grafo vuoto o ID dei nodi duplicati/vuoti", None)
            return [], errors

        by_id: dict[str, Node] = {}
        seen_ids: set[str] = set()
        for node in self.nodes:
            if not node.id:
                add_error("empty_node_id", "Grafo vuoto o ID dei nodi duplicati/vuoti", None)
            elif node.id in seen_ids:
                add_error(
                    "duplicate_node_id", f"Grafo vuoto o ID dei nodi duplicati/vuoti ({node.id})", node.id
                )
            else:
                seen_ids.add(node.id)
                by_id[node.id] = node

        def validate_node_params(node: Node) -> None:
            model = node_parameter_model(node.type)
            if model is None:
                if node.parameters:
                    message = (
                        f"{node.id}: il nodo {node.type} non accetta parametri"
                        if node.type in NEW_PARAMETERS
                        else f"{node.id}: il nodo {node.type} non accetta parametri in questa versione"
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
                    msg = str(item.get("msg", "valore non valido"))
                    parts.append(f"{loc}: {msg}" if loc else msg)
                add_error("invalid_parameters", f"{node.id}: {'; '.join(parts) or str(exc)}", node.id)

        for node in self.nodes:
            if node.type not in allowed:
                add_error(
                    "unknown_node_type", f"Tipo di nodo sconosciuto per {self.kind}: {node.type}", node.id
                )
            else:
                validate_node_params(node)

        incoming: dict[str, list[str]] = {n.id: [] for n in self.nodes if n.id}
        outgoing: dict[str, list[str]] = {n.id: [] for n in self.nodes if n.id}
        occupied: set[tuple[str, str]] = set()
        for edge in self.edges:
            if edge.source not in by_id or edge.target not in by_id:
                existing = (
                    edge.target if edge.target in by_id else (edge.source if edge.source in by_id else None)
                )
                add_error("missing_edge_node", "Arco con riferimento a nodo mancante", existing)
                continue
            source_node = by_id[edge.source]
            target_node = by_id[edge.target]
            if source_node.type not in allowed or target_node.type not in allowed:
                continue
            source_ports = allowed[source_node.type][1]
            target_ports = allowed[target_node.type][0]
            if edge.source_port not in source_ports or edge.target_port not in target_ports:
                offending = edge.source if edge.source_port not in source_ports else edge.target
                add_error(
                    "unknown_port",
                    f"Porta sconosciuta nell'arco {edge.source}.{edge.source_port} "
                    f"verso {edge.target}.{edge.target_port}. "
                    f"Uscite {source_node.type}: {', '.join(source_ports)}; "
                    f"ingressi {target_node.type}: {', '.join(target_ports)}",
                    offending,
                )
                continue
            if source_ports[edge.source_port] != target_ports[edge.target_port]:
                add_error(
                    "incompatible_port_type",
                    f"Porte di tipo incompatibile: {edge.source}.{edge.source_port} "
                    f"({source_ports[edge.source_port]}) verso {edge.target}.{edge.target_port} "
                    f"({target_ports[edge.target_port]})",
                    edge.target,
                )
                continue
            key = (edge.target, edge.target_port)
            if key in occupied:
                add_error(
                    "duplicate_input_edge",
                    f"Una porta di input può ricevere un solo arco ({edge.target}.{edge.target_port})",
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
            add_error("cycle", "Ciclo non consentito nel grafo RAG", cycle_node)

        terminals: list[str] = []
        if self.kind == "query" and is_composable(self):
            try:
                terminals = [output_node(self).id]
            except ValueError as error:
                selected_ref = self.result_node if self.result_node in by_id else None
                add_error("missing_terminal", str(error), selected_ref)
        else:
            terminal_type = "index" if self.kind == "ingestion" else "generate"
            terminals = [n.id for n in self.nodes if n.type == terminal_type]
            if len(terminals) != 1:
                add_error(
                    "missing_terminal",
                    "Serve esattamente un nodo terminale",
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
                            f"Sono presenti nodi scollegati dal risultato: {node.id}",
                            node.id,
                        )
        elif not self.result_node:
            reachable = set(by_id)

        nodes_to_check = [n for n in self.nodes if n.id in reachable]
        for node in nodes_to_check:
            if node.type not in allowed:
                continue
            if node.type.endswith("_merge") and not incoming.get(node.id):
                add_error("missing_input", f"Collega almeno un ingresso al nodo {node.id}", node.id)
            for port in allowed[node.type][0]:
                if port not in OPTIONAL_INPUTS.get(node.type, set()) and (node.id, port) not in occupied:
                    add_error("missing_input", f"Input obbligatorio non collegato: {node.id}.{port}", node.id)

        if self.kind == "query" and not is_composable(self) and all(n.type in QUERY for n in self.nodes):
            for node_type in QUERY:
                matching = [n for n in self.nodes if n.type == node_type]
                count = len(matching)
                if count > 1 or (node_type in {"query", "index_ref", "context", "generate"} and count != 1):
                    add_error(
                        "invalid_node_count",
                        f"La pipeline richiede un solo nodo {node_type}",
                        matching[1].id if count > 1 else None,
                    )
            retrievers = [n for n in self.nodes if n.type in {"retrieve", "graph_retrieve"}]
            if len(retrievers) != 1:
                add_error(
                    "invalid_retriever_count",
                    "Serve un solo retrieval: classico oppure GraphRAG",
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
                        "Rewrite deve ricevere la domanda originale e precedere gli altri trasformatori",
                        rewrite.id,
                    )
                agent = next((n for n in self.nodes if n.type == "graph_agent"), None)
                if agent:
                    if retrieve_node.type != "graph_retrieve":
                        add_error("invalid_graph_agent", "Agent Graph richiede un nodo GraphRAG", agent.id)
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
                                "Agent Graph deve collegare query e piano direttamente a GraphRAG",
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
                            "HyDE richiede retrieval denso/ibrido oppure seed GraphRAG densi/ibridi",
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
                        add_error("invalid_query_order", "Multi-query deve precedere HyDE", multi.id)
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
                            "Generazione, MMR e reranking devono ricevere la domanda originale",
                            edge.target,
                        )

        active_order = [identifier for identifier in order if identifier in reachable]
        return active_order, errors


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
                        f"{node.id}: La modalità cross_encoder_local richiede l'extra opzionale .[local-ml]; "
                        "usa api_rerank, llm_rerank o il nodo mmr."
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
                    f"{node.id}: Il profilo AI «{profile.name}» non supporta l'endpoint /rerank; "
                    "usa la modalità locale llm_rerank oppure il nodo mmr."
                )
            elif configured.mode == "llm_rerank":
                if not profile.capabilities.chat:
                    ready = False
                    warnings.append(
                        f"{node.id}: Il profilo AI «{profile.name}» non supporta la capacità Chat "
                        "richiesta da llm_rerank; seleziona un profilo chat oppure usa il nodo mmr."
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
    "generate": ({"query": "Query", "context": "Context", "model": "ModelRef"}, {"answer": "Answer"}),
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
