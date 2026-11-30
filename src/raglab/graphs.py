from __future__ import annotations

from collections import deque
from typing import Any, Literal

from pydantic import Field, model_validator

from raglab.agent_models import NEW_PARAMETERS, NEW_PORTS, OPTIONAL_INPUTS, is_composable, output_node
from raglab.knowledge.agent import GraphAgentConfig
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.models import ChunkConfig, Contract, RetrievalConfig, digest
from raglab.pipeline_models import PARAMETERS, ContextConfig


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
        normalized = self.normalized()
        if normalized is not self:
            return normalized.validate_graph()
        allowed = INGESTION if self.kind == "ingestion" else QUERY
        by_id = {n.id: n for n in self.nodes}
        if not self.nodes or len(by_id) != len(self.nodes) or any(not n.id for n in self.nodes):
            raise ValueError("Grafo vuoto o ID dei nodi duplicati/vuoti")
        for node in self.nodes:
            if node.type not in allowed:
                raise ValueError(f"Tipo di nodo sconosciuto per {self.kind}: {node.type}")
            if node.type in NEW_PARAMETERS:
                model = NEW_PARAMETERS[node.type]
                if model:
                    model.model_validate(node.parameters)
                elif node.parameters:
                    raise ValueError(f"Il nodo {node.type} non accetta parametri")
            elif node.type == "chunk":
                ChunkConfig.model_validate(node.parameters)
            elif node.type == "context":
                ContextConfig.model_validate(node.parameters)
            elif node.type == "retrieve":
                RetrievalConfig.model_validate(node.parameters)
            elif node.type == "graph_retrieve":
                GraphRetrievalConfig.model_validate(node.parameters)
            elif node.type == "graph_agent":
                GraphAgentConfig.model_validate(node.parameters)
            elif node.type in PARAMETERS:
                PARAMETERS[node.type].model_validate(node.parameters)
            elif node.parameters:
                raise ValueError(f"Il nodo {node.type} non accetta parametri in questa versione")
        incoming = {n.id: [] for n in self.nodes}
        outgoing = {n.id: [] for n in self.nodes}
        occupied = set()
        for edge in self.edges:
            if edge.source not in by_id or edge.target not in by_id:
                raise ValueError("Arco con riferimento a nodo mancante")
            source_ports = allowed[by_id[edge.source].type][1]
            target_ports = allowed[by_id[edge.target].type][0]
            if edge.source_port not in source_ports or edge.target_port not in target_ports:
                raise ValueError(
                    f"Porta sconosciuta nell'arco {edge.source}.{edge.source_port} "
                    f"verso {edge.target}.{edge.target_port}. "
                    f"Uscite {by_id[edge.source].type}: {', '.join(source_ports)}; "
                    f"ingressi {by_id[edge.target].type}: {', '.join(target_ports)}"
                )
            if source_ports[edge.source_port] != target_ports[edge.target_port]:
                raise ValueError(
                    f"Porte di tipo incompatibile: {edge.source}.{edge.source_port} "
                    f"({source_ports[edge.source_port]}) verso {edge.target}.{edge.target_port} "
                    f"({target_ports[edge.target_port]})"
                )
            key = (edge.target, edge.target_port)
            if key in occupied:
                raise ValueError("Una porta di input può ricevere un solo arco")
            occupied.add(key)
            incoming[edge.target].append(edge.source)
            outgoing[edge.source].append(edge.target)
        indegree = {key: len(value) for key, value in incoming.items()}
        queue = deque(sorted(k for k, v in indegree.items() if not v))
        order = []
        while queue:
            current = queue.popleft()
            order.append(current)
            for target in outgoing[current]:
                indegree[target] -= 1
                if not indegree[target]:
                    queue.append(target)
        if len(order) != len(self.nodes):
            raise ValueError("Ciclo non consentito nel grafo RAG")
        if self.kind == "query" and is_composable(self):
            terminals = [output_node(self).id]
        else:
            terminal_type = "index" if self.kind == "ingestion" else "generate"
            terminals = [n.id for n in self.nodes if n.type == terminal_type]
            if len(terminals) != 1:
                raise ValueError("Serve esattamente un nodo terminale")
        reachable = set()

        def visit(node_id: str) -> None:
            if node_id not in reachable:
                reachable.add(node_id)
                for parent in incoming[node_id]:
                    visit(parent)

        visit(terminals[0])
        if not self.result_node and reachable != set(by_id):
            raise ValueError("Sono presenti nodi scollegati dal risultato")
        for node in self.nodes:
            if node.id not in reachable:
                continue
            if node.type.endswith("_merge") and not incoming[node.id]:
                raise ValueError(f"Collega almeno un ingresso al nodo {node.id}")
            if any(
                (node.id, p) not in occupied
                for p in allowed[node.type][0]
                if p not in OPTIONAL_INPUTS.get(node.type, set())
            ):
                raise ValueError(f"Input obbligatorio non collegato: {node.id}")
        if self.kind == "query" and not is_composable(self):
            for node_type in QUERY:
                count = sum(n.type == node_type for n in self.nodes)
                if count > 1 or (node_type in {"query", "index_ref", "context", "generate"} and count != 1):
                    raise ValueError(f"La pipeline richiede un solo nodo {node_type}")
            retrievers = [n for n in self.nodes if n.type in {"retrieve", "graph_retrieve"}]
            if len(retrievers) != 1:
                raise ValueError("Serve un solo retrieval: classico oppure GraphRAG")
            retrieve_node = retrievers[0]
            rewrite = next((n for n in self.nodes if n.type == "rewrite"), None)
            if rewrite and not any(
                e.target == rewrite.id and e.target_port == "query" and by_id[e.source].type == "query"
                for e in self.edges
            ):
                raise ValueError(
                    "Rewrite deve ricevere la domanda originale e precedere gli altri trasformatori"
                )
            agent = next((n for n in self.nodes if n.type == "graph_agent"), None)
            if agent:
                if retrieve_node.type != "graph_retrieve":
                    raise ValueError("Agent Graph richiede un nodo GraphRAG")
                for port in ("query", "plan"):
                    if not any(
                        e.source == agent.id
                        and e.source_port == port
                        and e.target == retrieve_node.id
                        and e.target_port == port
                        for e in self.edges
                    ):
                        raise ValueError("Agent Graph deve collegare query e piano direttamente a GraphRAG")
            retrieval_config = (
                GraphRetrievalConfig.model_validate(retrieve_node.parameters)
                if retrieve_node.type == "graph_retrieve"
                else RetrievalConfig.model_validate(retrieve_node.parameters)
            )
            incompatible_hyde = retrieval_config.mode == "bm25" or (
                retrieval_config.mode == "graph" and retrieval_config.seed_mode == "lexical"
            )
            if agent:
                policy = GraphAgentConfig.model_validate(agent.parameters)
                incompatible_hyde = not any(m != "lexical" for m in policy.allowed_seed_modes) or (
                    policy.on_error == "manual" and retrieval_config.seed_mode == "lexical"
                )
            if any(n.type == "hyde" for n in self.nodes) and incompatible_hyde:
                raise ValueError("HyDE richiede retrieval denso/ibrido oppure seed GraphRAG densi/ibridi")
            multi = next((n for n in self.nodes if n.type == "multi_query"), None)
            if multi:
                ancestors = set()

                def collect(node_id):
                    for parent in incoming[node_id]:
                        if parent not in ancestors:
                            ancestors.add(parent)
                            collect(parent)

                collect(multi.id)
                if any(by_id[a].type == "hyde" for a in ancestors):
                    raise ValueError("Multi-query deve precedere HyDE")
            for edge in self.edges:
                if (
                    by_id[edge.target].type in {"generate", "mmr", "rerank"}
                    and edge.target_port == "query"
                    and by_id[edge.source].type not in {"query", "rewrite"}
                ):
                    raise ValueError("Generazione, MMR e reranking devono ricevere la domanda originale")
        return [identifier for identifier in order if identifier in reachable]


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
