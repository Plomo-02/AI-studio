from __future__ import annotations

from raglab.agent_models import CONTROL_RECEIVERS, OPTIONAL_INPUTS, is_composable
from raglab.graphs import (
    QUERY,
    Edge,
    Graph,
    Node,
    default_graphs,
    node_parameter_model,
    node_requires_llm,
    validate_provider_capabilities,
)
from raglab.i18n import tr
from raglab.knowledge.agent import GraphAgentConfig, capabilities
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.knowledge.retrieval import knowledge_requirements, validate_knowledge_query
from raglab.knowledge.vectors import descriptor_for
from raglab.models import RetrievalConfig
from raglab.pipeline import dense_descriptor
from raglab.pipeline_models import PARAMETERS, MultiQueryConfig, RewriteConfig, split_provider_override

DESCRIPTIONS = {
    "rewrite": ("Query Rewrite", "Makes the question standalone using conversation memory.", "llm"),
    "graph_agent": (
        "GraphRAG Agent",
        "Selects GraphRAG search strategy from the question and graph topology within the policy limits.",
        "llm",
    ),
    "graph_retrieve": (
        "GraphRAG Search",
        "Searches entities and communities, traverses relations, and retrieves source chunks.",
        "retrieval",
    ),
    "query": (
        "User Question",
        "Passes the user's question into the pipeline for retrieval, routing, or answering.",
        "local",
    ),
    "index_ref": (
        "Document Index",
        "Snapshot of workspace documents and selected chunking configuration.",
        "local",
    ),
    "multi_query": (
        "Multi-Query Expansion",
        "Generates query variants; retrieval searches each one and merges results with RRF.",
        "llm",
    ),
    "hyde": (
        "Hypothetical Answer (HyDE)",
        "Generates hypothetical passages for dense search without treating them as sources.",
        "llm",
    ),
    "retrieve": (
        "RAG Search (Retrieval)",
        "BM25, dense embeddings, or hybrid fusion with metadata filters and candidate selection.",
        "retrieval",
    ),
    "rerank": (
        "Rerank",
        "Re-orders retrieved candidates using a /rerank endpoint, LLM reranker, or local cross-encoder.",
        "rerank",
    ),
    "mmr": (
        "Diversity Filter (MMR)",
        "Balances relevance and diversity using stored candidate embeddings.",
        "local",
    ),
    "context": (
        "Build Context",
        "Deduplicates, expands parent/window context, and enforces token budgets.",
        "local",
    ),
    "generate": (
        "Generate Answer (LLM)",
        "Generates the response from an optional system prompt, question, upstream output, or context.",
        "llm",
    ),
    "python": ("Python Script", "Runs an isolated Python transform and validates its JSON output.", "local"),
    "http": (
        "HTTP / API Request",
        "Sends bound JSON to a saved POST endpoint and validates its JSON response.",
        "endpoint_tool",
    ),
    "agent": (
        "AI Agent",
        "Customizable system prompt with optional tools, skills, MCP servers, and memory.",
        "llm",
    ),
    "react_agent": (
        "ReAct Agent (Tools)",
        "Alternates reasoning, tool calls, and observations within configured step limits.",
        "llm",
    ),
    "self_rag": (
        "Self-RAG (Verified)",
        "Retrieves sources, drafts an answer, critiques factual support, and refines if needed.",
        "llm",
    ),
    "reflection_agent": (
        "Reflection Agent",
        "Generates and self-reviews answers using feedback, prompt rules, and connected tools.",
        "llm",
    ),
    "router": ("A / B Router", "Routes between path A or B using an LLM prompt or keyword matching.", "llm"),
    "complexity_router": (
        "Complexity Router",
        "Evaluates difficulty, selects a branch, and forwards a target model to downstream nodes.",
        "llm",
    ),
    "decision": (
        "AI Decision (Jev / Laya)",
        "Typed decisions (choice, yes/no probability, or score) via Jev or local Laya.",
        "llm",
    ),
    "agent_loop": (
        "Agent Loop",
        "Iterates between worker and reviewer, passing answers and feedback until accepted or capped.",
        "llm",
    ),
    "tools": (
        "Tools & Scripts",
        "Built-in workspace tools, custom Python scripts, and custom HTTP endpoints.",
        "local",
    ),
    "mcp_tools": (
        "MCP Server",
        "Connects tools from a private workspace MCP server configuration.",
        "local",
    ),
    "tools_merge": ("Merge Tools", "Combines two toolsets or MCP tool groups into one.", "local"),
    "evidence_merge": (
        "Merge Evidence",
        "Combines and deduplicates candidate chunks from two retrieval branches.",
        "local",
    ),
    "answer_merge": (
        "Merge Answer Branches",
        "Picks the first available answer from router branches (A, then B).",
        "local",
    ),
    "condition": (
        "Condition (If / Else)",
        "Routes execution using a strict Boolean value from an earlier step.",
        "local",
    ),
    "repeat": (
        "Repeat Loop",
        "Runs a bounded internal graph until its Boolean continuation output is false.",
        "local",
    ),
}

DESCRIPTIONS_IT = {
    "rewrite": (
        "Riscrittura query",
        "Rende autonoma la domanda usando la memoria della conversazione.",
        "llm",
    ),
    "graph_agent": (
        "Agente GraphRAG",
        "Sceglie la ricerca GraphRAG dalla domanda e dalla struttura, entro la politica impostata.",
        "llm",
    ),
    "graph_retrieve": (
        "Ricerca GraphRAG",
        "Cerca nodi e comunità, attraversa relazioni e recupera le fonti originali.",
        "retrieval",
    ),
    "query": (
        "Domanda utente",
        "Mette la domanda dell'utente a disposizione di retrieval, routing e risposta.",
        "local",
    ),
    "index_ref": (
        "Indice documenti",
        "Snapshot dei documenti del workspace e del chunking selezionato.",
        "local",
    ),
    "multi_query": (
        "Espansione Multi-query",
        "Genera varianti della domanda; il retrieval le cerca e fonde con RRF.",
        "llm",
    ),
    "hyde": (
        "Risposta ipotetica (HyDE)",
        "Genera passaggi ipotetici da usare come embedding di ricerca, senza trasformarli in fonti.",
        "llm",
    ),
    "retrieve": (
        "Ricerca RAG (Retrieval)",
        "BM25, embedding densi o fusione ibrida, con filtri e selezione dei candidati.",
        "retrieval",
    ),
    "rerank": (
        "Riordino (Rerank)",
        "Riordina i candidati con endpoint /rerank, LLM-as-a-Reranker o cross-encoder opzionale.",
        "rerank",
    ),
    "mmr": (
        "Diversificazione (MMR)",
        "Bilancia rilevanza e diversità usando i vettori salvati dei candidati.",
        "local",
    ),
    "context": (
        "Prepara contesto",
        "Deduplica, espande parent/window e applica il budget del prompt.",
        "local",
    ),
    "generate": (
        "Genera risposta (LLM)",
        "Genera la risposta usando prompt personalizzabile, domanda, output precedenti o contesto.",
        "llm",
    ),
    "python": ("Script Python", "Esegue una trasformazione Python isolata e valida l'output JSON.", "local"),
    "http": (
        "Chiamata HTTP / API",
        "Invia dati JSON a un endpoint POST salvato e valida la risposta JSON.",
        "endpoint_tool",
    ),
    "agent": (
        "Agente AI",
        "Prompt personalizzato, strumenti, skill, server MCP e memoria opzionali.",
        "llm",
    ),
    "react_agent": (
        "Agente ReAct (Tool)",
        "Alterna decisioni, chiamate strumenti e osservazioni entro il limite di passi.",
        "llm",
    ),
    "self_rag": (
        "Self-RAG (con verifica)",
        "Recupera fonti, genera una bozza, verifica il supporto e corregge la risposta.",
        "llm",
    ),
    "reflection_agent": (
        "Agente revisore (Reflection)",
        "Genera e verifica una risposta, usando feedback, prompt e strumenti collegati.",
        "llm",
    ),
    "router": ("Router A / B", "Sceglie il percorso A o B tramite prompt o parole chiave.", "llm"),
    "complexity_router": (
        "Router per complessità",
        (
            "Valuta la difficoltà, sceglie il ramo e passa il modello da usare agli agenti o "
            "al nodo Risposta."
        ),
        "llm",
    ),
    "decision": (
        "Decisione AI (Jev / Laya)",
        "Decisioni tipizzate: scelta, probabilità sì/no o punteggio tramite Jev o Laya locale.",
        "llm",
    ),
    "agent_loop": (
        "Ciclo agentico (Loop)",
        (
            "Ripete lavoro con strumenti e verifica, passando risposta e feedback al ciclo "
            "successivo fino all’accettazione o al limite."
        ),
        "llm",
    ),
    "tools": (
        "Strumenti & Script",
        "Tool integrati, script Python e funzioni personalizzate tramite endpoint HTTP.",
        "local",
    ),
    "mcp_tools": (
        "Server MCP",
        "Collega gli strumenti di una connessione MCP privata del workspace.",
        "local",
    ),
    "tools_merge": ("Unisci strumenti", "Unisce due gruppi di strumenti o server MCP.", "local"),
    "evidence_merge": (
        "Unisci fonti (Merge)",
        "Unisce e deduplica i chunk di due ricerche, anche su indici diversi.",
        "local",
    ),
    "answer_merge": (
        "Unisci rami risposta",
        "Usa la prima risposta disponibile dei rami del router (A, poi B).",
        "local",
    ),
    "condition": (
        "Condizione (If / Else)",
        "Instrada l'esecuzione usando un valore booleano rigoroso prodotto prima.",
        "local",
    ),
    "repeat": (
        "Ciclo (Ripeti)",
        "Esegue un grafo interno entro un limite finché l'uscita booleana continua è vera.",
        "local",
    ),
}

CATEGORIES = {
    "io": ("Input & Output", {"query", "index_ref", "generate", "answer_merge"}),
    "query": ("Query Optimization", {"rewrite", "multi_query", "hyde"}),
    "rag": ("Search & RAG", {"retrieve", "graph_retrieve", "self_rag"}),
    "results": ("Selection & Context", {"rerank", "mmr", "evidence_merge", "context"}),
    "agents": ("AI Agents", {"agent", "react_agent", "reflection_agent", "graph_agent", "agent_loop"}),
    "decisions": (
        "Routing & Flow Control",
        {"router", "complexity_router", "decision", "condition", "repeat"},
    ),
    "tools": ("Tools & Integrations", {"tools", "mcp_tools", "tools_merge", "python", "http"}),
}

CATEGORIES_IT = {
    "io": "Input & Output",
    "query": "Ottimizzazione Query",
    "rag": "Ricerca & RAG",
    "results": "Selezione & Contesto",
    "agents": "Agenti AI",
    "decisions": "Routing & Controllo flusso",
    "tools": "Strumenti & Integrazioni",
}

TEMPLATE_LABELS: dict[str, tuple[str, str]] = {
    "baseline": ("Baseline RAG", "RAG di base"),
    "direct_answer": ("Direct Answer · LLM / Prompt", "Risposta diretta · LLM / Prompt"),
    "diverse": ("Hybrid + MMR", "Ibrida + MMR"),
    "advanced": ("Multi-query + HyDE + Rerank + MMR", "Multi-query + HyDE + rerank + MMR"),
    "graphrag": ("GraphRAG · Knowledge Search", "GraphRAG · ricerca sul grafo"),
    "agent_graphrag": ("Agent Graph · Adaptive GraphRAG", "Agent Graph · GraphRAG adattivo"),
    "conversational": ("Conversational · Rewrite + Memory", "Conversazionale · rewrite + memoria"),
    "complexity": ("Easy / Hard Router · Model Selection", "Router facile / difficile · scelta modello"),
    "loop": ("Agentic Loop · Work & Review", "Loop agentico · lavoro e verifica"),
}


def template_catalog(locale: str = "en") -> list[dict[str, str]]:
    """Return Flowgraph starter templates localized for the requested UI locale."""
    is_it = locale == "it"
    return [
        {"id": tpl_id, "label": it_label if is_it else en_label}
        for tpl_id, (en_label, it_label) in TEMPLATE_LABELS.items()
    ]


def node_model(kind: str):
    return node_parameter_model(kind)


def node_catalog(locale: str = "en", *, include_control: bool = False):
    """Return Flowgraph node catalog localized for the requested UI locale ('en' or 'it')."""
    is_it = locale == "it"
    desc_map = DESCRIPTIONS_IT if is_it else DESCRIPTIONS
    result = []
    for kind, (inputs, outputs) in QUERY.items():
        inputs = dict(inputs)
        if kind in {"condition", "repeat"} and not include_control:
            continue
        if include_control and kind in CONTROL_RECEIVERS:
            inputs["control"] = "Control"
        model = node_model(kind)
        if kind == "repeat":
            defaults = {
                "body_graph": {
                    "schema_version": 1,
                    "kind": "query",
                    "result_node": "worker",
                    "nodes": [
                        {
                            "id": "worker",
                            "type": "agent",
                            "parameters": {
                                "output_fields": [{"name": "continue", "type": "Boolean"}]
                            },
                        }
                    ],
                    "edges": [],
                },
                "inputs": {"query": {"node_id": "worker", "port": "query"}},
                "outputs": {"answer": {"node_id": "worker", "port": "answer"}},
                "state_input": {"node_id": "worker", "port": "data"},
                "state_output": {"node_id": "worker", "port": "data"},
                "continue_output": {"node_id": "worker", "port": "continue"},
                "initial_state": {},
                "max_iterations": 3,
                "limit_outcome": "last_result",
            }
        else:
            defaults = model().model_dump(mode="json") if model else {}
        if kind == "self_rag":
            defaults["require_sources"] = True
        if kind == "context":
            defaults = {"context_tokens": 2400}
        label, description, cost = desc_map[kind]
        category = next(key for key, (_, kinds) in CATEGORIES.items() if kind in kinds)
        category_label = CATEGORIES_IT[category] if is_it else CATEGORIES[category][0]
        result.append(
            {
                "type": kind,
                "label": label,
                "description": description,
                "cost": cost,
                "category": category,
                "category_label": category_label,
                "inputs": inputs,
                "outputs": outputs,
                "defaults": defaults,
                "schema": model.model_json_schema() if model else {},
                "optional": kind not in {"query", "index_ref", "retrieve", "context", "generate"},
                "optional_inputs": sorted(OPTIONAL_INPUTS.get(kind, set())),
            }
        )
    return result


def template_graph(chunk_config, name="baseline"):
    if name == "direct_answer":
        graph = Graph(
            kind="query",
            result_node="generate",
            nodes=(
                Node(id="query", type="query"),
                Node(
                    id="generate",
                    type="generate",
                    parameters={
                        "prompt": "Answer clearly and accurately using the provided inputs.",
                        "require_sources": "auto",
                    },
                ),
            ),
            edges=(Edge(source="query", source_port="query", target="generate", target_port="query"),),
        )
        graph.validate_graph()
        return graph
    if name in {"complexity", "loop"}:
        worker = Node(id="agent", type="agent_loop" if name == "loop" else "react_agent")
        nodes = [Node(id="query", type="query"), worker]
        edges = []
        if name == "complexity":
            nodes.append(Node(id="router", type="complexity_router"))
            edges.extend(
                [
                    Edge(source="query", source_port="query", target="router", target_port="query"),
                    Edge(source="router", source_port="query", target="agent", target_port="query"),
                    Edge(source="router", source_port="model", target="agent", target_port="model"),
                ]
            )
        else:
            edges.append(Edge(source="query", source_port="query", target="agent", target_port="query"))
        return Graph(kind="query", result_node="agent", nodes=tuple(nodes), edges=tuple(edges))
    if name == "conversational":
        return add_rewrite(default_graphs(chunk_config, RetrievalConfig())[1], RewriteConfig())
    if name == "baseline":
        return default_graphs(chunk_config, RetrievalConfig())[1]
    if name in {"graphrag", "agent_graphrag"}:
        graph = default_graphs(chunk_config, RetrievalConfig())[1]
        graph = graph.model_copy(
            update={
                "nodes": tuple(
                    Node(
                        id=n.id,
                        type="graph_retrieve",
                        parameters=GraphRetrievalConfig().model_dump(mode="json"),
                    )
                    if n.type == "retrieve"
                    else n
                    for n in graph.nodes
                )
            }
        )
        if name == "agent_graphrag":
            graph = graph.model_copy(
                update={
                    "nodes": (*graph.nodes, Node(id="graph_agent", type="graph_agent")),
                    "edges": tuple(
                        e for e in graph.edges if not (e.target == "retrieve" and e.target_port == "query")
                    )
                    + (
                        Edge(source="query", source_port="query", target="graph_agent", target_port="query"),
                        Edge(source="index", source_port="index", target="graph_agent", target_port="index"),
                        Edge(
                            source="graph_agent", source_port="query", target="retrieve", target_port="query"
                        ),
                        Edge(source="graph_agent", source_port="plan", target="retrieve", target_port="plan"),
                    ),
                }
            )
        graph.validate_graph()
        return graph
    if name not in {"diverse", "advanced"}:
        raise ValueError(tr("Template non disponibile", "Template not available"))
    advanced = name == "advanced"
    nodes = [Node(id="query", type="query"), Node(id="index", type="index_ref")]
    if advanced:
        nodes += [
            Node(id="multi_query", type="multi_query", parameters={"count": 2, "language": "en"}),
            Node(id="hyde", type="hyde", parameters={"max_words": 120, "language": "en"}),
        ]
    nodes.append(Node(id="retrieve", type="retrieve", parameters={"mode": "hybrid", "top_k": 20}))
    if advanced:
        nodes.append(Node(id="rerank", type="rerank", parameters={"top_k": 10}))
    nodes += [
        Node(id="mmr", type="mmr", parameters={"top_k": 5, "lambda_mult": 0.7}),
        Node(id="context", type="context", parameters={"context_tokens": 2400}),
        Node(id="generate", type="generate"),
    ]
    query_path = ["query", "multi_query", "hyde", "retrieve"] if advanced else ["query", "retrieve"]
    evidence_path = ["retrieve", "rerank", "mmr", "context"] if advanced else ["retrieve", "mmr", "context"]
    edges = [
        Edge(source=a, source_port="query", target=b, target_port="query")
        for a, b in zip(query_path, query_path[1:], strict=False)
    ]
    edges += [
        Edge(source=a, source_port="evidence", target=b, target_port="evidence")
        for a, b in zip(evidence_path, evidence_path[1:], strict=False)
    ]
    edges += [
        Edge(source="index", source_port="index", target="retrieve", target_port="index"),
        Edge(source="context", source_port="context", target="generate", target_port="context"),
        Edge(source="query", source_port="query", target="generate", target_port="query"),
    ]
    if advanced:
        edges.append(Edge(source="query", source_port="query", target="rerank", target_port="query"))
    graph = Graph(kind="query", nodes=tuple(nodes), edges=tuple(edges))
    graph.validate_graph()
    return graph


def add_rewrite(graph, config):
    root = next(n for n in graph.nodes if n.type == "query")
    target = next(
        e
        for e in graph.edges
        if e.source == root.id
        and e.source_port == "query"
        and next(n.type for n in graph.nodes if n.id == e.target)
        in {"multi_query", "hyde", "graph_agent", "retrieve", "graph_retrieve"}
    )
    result = graph.model_copy(
        update={
            "nodes": (
                *graph.nodes,
                Node(id="rewrite", type="rewrite", parameters=config.model_dump(mode="json")),
            ),
            "edges": tuple(
                e.model_copy(update={"source": "rewrite"})
                if e.source == root.id
                and e.source_port == "query"
                and (
                    e == target
                    or next(n.type for n in graph.nodes if n.id == e.target) in {"generate", "rerank"}
                )
                else e
                for e in graph.edges
            )
            + (Edge(source=root.id, source_port="query", target="rewrite", target_port="query"),),
        }
    )
    result.validate_graph()
    return result


def execution_plan(
    graph,
    index,
    store,
    embedding_config,
    *,
    generate,
    max_api_calls=12,
    conversation_id=None,
    task_generator=None,
    generator=None,
    llm_injected: bool | None = None,
    check_credentials: bool = False,
    allow_invalid=False,
    locale: str = "en",
):
    def _tr_plan(it_text: str, en_text: str) -> str:
        return it_text if locale == "it" else en_text

    graph = graph.normalized()
    effective_llm_injected = (
        bool(task_generator is not None or generator is not None)
        if llm_injected is None
        else bool(llm_injected)
    )
    if is_composable(graph):
        from raglab.composable import execution_plan as plan_composable

        return plan_composable(
            graph,
            index,
            store,
            embedding_config,
            generate=generate,
            max_api_calls=max_api_calls,
            conversation_id=conversation_id,
            task_generator=task_generator,
            generator=generator,
            llm_injected=effective_llm_injected,
            check_credentials=check_credentials,
            allow_invalid=allow_invalid,
            locale=locale,
        )
    order, struct_errors = graph.validate_detailed(locale=locale)
    errors: list[dict[str, str | None]] = list(struct_errors)
    if graph.kind != "query":
        errors.append(
            {
                "code": "invalid_graph_kind",
                "message": _tr_plan(
                    "L'editor esegue pipeline query; il chunking si configura nella scheda dedicata",
                    "The editor runs query pipelines; configure chunking in the Documents tab",
                ),
                "node_id": None,
            }
        )
    if errors and not allow_invalid:
        raise ValueError(errors[0]["message"])

    if errors:
        return {
            "valid": False,
            "errors": errors,
            "draft": index is None,
            "graph_hash": None,
            "order": order,
            "index_id": index.id if index is not None else None,
            "requires_index": True,
            "requires_question": True,
            "requires_dense_index": False,
            "requires_llm": False,
            "dense_ready": False,
            "max_search_queries": 0,
            "max_api_calls_estimate": 0,
            "can_run": False,
            "knowledge_graph_id": None,
            "knowledge_ready": False,
            "knowledge_vectors_ready": False,
            "agent_choices": None,
            "conversation_memory": None,
            "warnings": (
                [
                    _tr_plan(
                        "Modalità bozza senza indice: indicizza almeno un documento per eseguire la "
                        "pipeline.",
                        "Draft mode without an index: index at least one document to run this pipeline.",
                    )
                ]
                if index is None
                else []
            ),
            "cache_note": _tr_plan(
                "Correggi gli errori strutturali o di configurazione per stimare le chiamate.",
                "Fix structural or configuration errors to estimate API calls.",
            ),
        }

    nodes = {n.type: n for n in graph.nodes}
    conversation_memory = None
    if "rewrite" in nodes and index is not None:
        from raglab.memory import memory_plan, validate_conversation

        session = validate_conversation(store, conversation_id, index.id)
        conversation_memory = memory_plan(
            store,
            session,
            RewriteConfig.model_validate(nodes["rewrite"].parameters),
            embedding_config,
            task_generator,
        )
    graph_config = (
        GraphRetrievalConfig.model_validate(nodes["graph_retrieve"].parameters)
        if "graph_retrieve" in nodes
        else None
    )
    retrieve_node = nodes.get("graph_retrieve") or nodes["retrieve"]
    config = graph_config or RetrievalConfig.model_validate(nodes["retrieve"].parameters)
    if (
        index is not None
        and config.filters.get("name")
        and config.filters["name"] not in {d.name for d in index.documents}
    ):
        errors.append(
            {
                "code": "missing_document_filter",
                "message": _tr_plan(
                    "Il filtro documento non è presente nella versione dell'indice selezionata",
                    "The document filter is not present in the selected index version",
                ),
                "node_id": retrieve_node.id,
            }
        )
        if not allow_invalid:
            raise ValueError(errors[-1]["message"])
    variants = 1
    if "multi_query" in nodes:
        multi = MultiQueryConfig.model_validate(split_provider_override(nodes["multi_query"].parameters)[1])
        variants = multi.count + int(multi.include_original)
    requirements = knowledge_requirements(graph_config) if graph_config else None
    agent = (
        GraphAgentConfig.model_validate(split_provider_override(nodes["graph_agent"].parameters)[1])
        if "graph_agent" in nodes
        else None
    )
    requires_dense = (
        requirements["chunk_vectors"] if requirements else config.mode != "bm25"
    ) or "mmr" in nodes
    dense_ready, warnings = True, graph.compatibility_warnings(locale=locale)
    if index is None:
        warnings.append(
            _tr_plan(
                "Modalità bozza senza indice: indicizza almeno un documento per eseguire la pipeline.",
                "Draft mode without an index: index at least one document to run this pipeline.",
            )
        )
    knowledge_ready, knowledge_vectors_ready, knowledge_id = True, True, None
    agent_choices = None
    if graph_config:
        if index is None:
            knowledge_ready = False
            knowledge_vectors_ready = False
            warnings.append(
                _tr_plan(
                    "Indicizza almeno un documento e prepara GraphRAG prima dell'esecuzione.",
                    "Index at least one document and prepare GraphRAG before running.",
                )
            )
        else:
            try:
                knowledge = store.load_knowledge_graph(graph_config.knowledge_graph_id, index_id=index.id)
            except ValueError as error:
                knowledge_ready = False
                warnings.append(str(error))
            else:
                knowledge_id = knowledge.id
                validate_knowledge_query(knowledge, index, graph_config)
                if agent:
                    agent_choices = capabilities(
                        knowledge,
                        index,
                        store,
                        embedding_config,
                        agent,
                        graph_config,
                        has_hyde="hyde" in nodes,
                    )
                    if any(
                        not agent_choices[key]
                        for key in ("search_modes", "seed_modes", "traversals", "chunk_modes")
                    ):
                        warnings.append(
                            _tr_plan(
                                "Nessuna scelta agente disponibile: modifica politica o prepara gli indici",
                                "No agent choice available: adjust policy or prepare the indexes",
                            )
                        )
                        knowledge_ready = False
                    else:
                        warnings.append(
                            _tr_plan(
                                "Agent Graph effettua una decisione tramite il provider AI configurato; "
                                "la scelta è registrata nella run",
                                "Graph Agent makes a routing decision via the configured AI provider; "
                                "the choice is recorded in the run",
                            )
                        )
                    if not agent_choices["graph_vectors_ready"]:
                        warnings.append(
                            _tr_plan(
                                "Seed densi/ibridi esclusi dall'agente: embedding del grafo non pronti",
                                "Dense/hybrid seeds excluded by agent: graph embeddings not ready",
                            )
                        )
                    if not agent_choices["chunk_vectors_ready"]:
                        warnings.append(
                            _tr_plan(
                                "Ricerca densa/ibrida sui chunk esclusa dall'agente: vettori non pronti",
                                "Dense/hybrid chunk search excluded by agent: vectors not ready",
                            )
                        )
                if requirements["graph_vectors"] and (not agent or agent.on_error == "manual"):
                    try:
                        descriptor_for(knowledge, store, embedding_config)
                    except ValueError as error:
                        knowledge_vectors_ready = False
                        warnings.append(str(error))
    if agent and agent.on_error == "stop":
        requires_dense = "mmr" in nodes
    if requires_dense:
        if index is None:
            dense_ready = False
        else:
            try:
                dense_descriptor(index, store, embedding_config)
            except ValueError as error:
                dense_ready = False
                warnings.append(str(error))
    calls = (
        int("multi_query" in nodes)
        + int("hyde" in nodes)
        + int("rerank" in nodes)
        + int(generate)
        + int(agent is not None)
    )
    if conversation_memory:
        calls += conversation_memory["max_api_calls_estimate"]
        if not conversation_memory["within_budget"]:
            warnings.append(
                _tr_plan(
                    "Memoria oltre il limite di chiamate embedding: riduci la storia o aumenta il limite",
                    "Memory exceeds the embedding call limit: shorten history or raise the limit",
                )
            )
            knowledge_ready = False
    query_embeddings = (
        (requirements["graph_vectors"] or requirements["chunk_vectors"])
        if requirements
        else config.mode != "bm25"
    )
    if agent_choices:
        adaptive_embeddings = any(m != "lexical" for m in agent_choices["seed_modes"]) or any(
            m in {"dense", "hybrid"} for m in agent_choices["chunk_modes"]
        )
        query_embeddings = adaptive_embeddings or (query_embeddings and agent.on_error == "manual")
    calls += variants if query_embeddings else 0
    if calls > max_api_calls:
        warnings.append(
            _tr_plan(
                "Il numero massimo di richieste previsto supera il budget scelto",
                "Estimated maximum API requests exceed the selected budget",
            )
        )
    if (
        "rerank" in nodes
        and "mmr" in nodes
        and order.index(nodes["rerank"].id) < order.index(nodes["mmr"].id)
    ):
        rerank_k = PARAMETERS["rerank"].model_validate(nodes["rerank"].parameters).top_k
        mmr_k = PARAMETERS["mmr"].model_validate(nodes["mmr"].parameters).top_k
        if rerank_k <= mmr_k:
            warnings.append(
                _tr_plan(
                    "Per diversificare dopo il reranking, conviene dare a MMR più candidati del suo top-k",
                    "To diversify after reranking, give MMR more candidates than its top-k",
                )
            )
    order_set = set(order)
    cap_warnings, provider_ready = validate_provider_capabilities(
        graph,
        store,
        active_ids=order_set,
        generate=generate,
        llm_injected=effective_llm_injected,
        check_credentials=check_credentials,
        locale=locale,
    )
    warnings.extend(cap_warnings)
    valid = len(errors) == 0
    return {
        "valid": valid,
        "errors": errors,
        "draft": index is None,
        "graph_hash": graph.semantic_hash(),
        "order": order,
        "index_id": index.id if index is not None else None,
        "requires_index": True,
        "requires_question": True,
        "requires_dense_index": requires_dense,
        "requires_llm": any(
            n.id in order_set and node_requires_llm(n, generate=generate) for n in graph.nodes
        ),
        "dense_ready": dense_ready,
        "max_search_queries": variants,
        "max_api_calls_estimate": calls,
        "can_run": (
            valid
            and index is not None
            and provider_ready
            and dense_ready
            and knowledge_ready
            and knowledge_vectors_ready
            and calls <= max_api_calls
        ),
        "knowledge_graph_id": knowledge_id,
        "knowledge_ready": knowledge_ready,
        "knowledge_vectors_ready": knowledge_vectors_ready,
        "agent_choices": agent_choices,
        "conversation_memory": conversation_memory,
        "warnings": warnings,
        "cache_note": _tr_plan(
            "Conteggio conservativo: cache, duplicati e contesto vuoto possono evitare richieste.",
            "Conservative upper-bound estimate: caching, deduplication, and empty context may skip calls.",
        ),
    }
