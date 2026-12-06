"""Runtime DAG per più ricerche, versioni di indice e nodi agente."""

import time

import numpy as np

from raglab.agent_models import (
    AGENTS,
    NEW_PARAMETERS,
    IndexRefConfig,
    MCPToolsConfig,
    MergeConfig,
    ToolsConfig,
    output_node,
)
from raglab.agent_tools import connection
from raglab.embeddings import read_vectors
from raglab.endpoint_tools import endpoint
from raglab.engine import execute_graph
from raglab.generation import ConfigurationError, GenerationError, OpenRouterGenerator
from raglab.models import Answer, IndexSnapshot, RetrievalConfig, digest
from raglab.pipeline import (
    Ledger,
    dense_descriptor,
    fuse_queries,
    hypothetical_documents,
    mmr,
    multi_query,
    tracked_embedder,
)
from raglab.pipeline_models import (
    ContextConfig,
    GenerateConfig,
    MemoryConfig,
    QueryBundle,
    RewriteConfig,
    SearchInput,
    split_provider_override,
)
from raglab.progress import ExecutionCancelledError
from raglab.python_tools import get_python_tool
from raglab.skills_store import get_skill


def selected_indexes(graph, base, store):
    return {
        n.id: store.load_index(p.index_id)
        if (p := IndexRefConfig.model_validate(n.parameters)).index_id
        else base
        for n in graph.nodes
        if n.type == "index_ref" and n.id in graph.validate_graph()
    }


def input_index(graph, node, references, base):
    edge = next((e for e in graph.edges if e.target == node.id and e.target_port == "index"), None)
    return references.get(edge.source, base) if edge else base


def evidence_indexes(graph, node_id, references, base):
    """Segue soltanto le frecce delle evidenze che alimentano questo nodo."""
    by_id = {n.id: n for n in graph.nodes}
    found, seen = {}, set()

    def visit(identifier):
        if identifier in seen:
            return
        seen.add(identifier)
        node = by_id[identifier]
        if node.type in {"retrieve", "graph_retrieve", *AGENTS}:
            if any(e.target == identifier and e.target_port == "index" for e in graph.edges):
                index = input_index(graph, node, references, base)
                if index is not None:
                    found[index.id] = index
        for edge in graph.edges:
            if edge.target == identifier and edge.target_port in {"evidence", "a", "b"}:
                visit(edge.source)

    visit(node_id)
    return found.values()


def combined_index(references, base, store):
    values = {i.id: i for i in references.values()}
    if not values:
        return base
    if len(values) == 1:
        return next(iter(values.values()))
    documents, chunks = {}, {}
    ordered = [values[key] for key in sorted(values)]
    for index in ordered:
        if index.tokenizer_hash != base.tokenizer_hash:
            raise ValueError("Gli indici collegati devono usare lo stesso tokenizer")
        documents.update((d.id, d) for d in index.documents)
        chunks.update((c.id, c) for c in index.chunks)
    result = IndexSnapshot(
        id=digest({"source_indexes": sorted(values), "version": "composite-v3"}),
        collection_id=digest(sorted(documents)),
        documents=tuple(documents[key] for key in sorted(documents)),
        chunks=tuple(chunks[key] for key in sorted(chunks)),
        chunk_config=ordered[0].chunk_config,
        tokenizer_hash=base.tokenizer_hash,
        implementation="composite-runtime-v1",
    )
    active = store.load_index().id
    store.save_index(result)
    store.activate_index(active)
    return result


def execution_plan(
    graph,
    base,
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
):
    from pydantic import ValidationError

    from raglab.knowledge.agent import GraphAgentConfig, capabilities
    from raglab.knowledge.models import GraphRetrievalConfig
    from raglab.knowledge.retrieval import knowledge_requirements, validate_knowledge_query
    from raglab.knowledge.vectors import descriptor_for
    from raglab.pipeline_models import MultiQueryConfig

    graph = graph.normalized()
    order, struct_errors = graph.validate_detailed()
    errors: list[dict[str, str | None]] = list(struct_errors)
    if graph.kind != "query":
        errors.append(
            {
                "code": "invalid_graph_kind",
                "message": "L'editor esegue pipeline query; il chunking si configura nella scheda dedicata",
                "node_id": None,
            }
        )
    if errors and not allow_invalid:
        raise ValueError(errors[0]["message"])

    error_nodes = {err["node_id"] for err in struct_errors if err.get("node_id")}
    by_id = {n.id: n for n in graph.nodes if n.id}
    order_set = set(order)
    check_nodes = [
        n
        for n in graph.nodes
        if n.id and (n.id in order_set or (allow_invalid and not order_set and n.id not in error_nodes))
    ]
    references = {}
    for n in graph.nodes:
        if (
            n.type == "index_ref"
            and n.id
            and n.id not in error_nodes
            and (n.id in order_set or allow_invalid)
        ):
            try:
                p = IndexRefConfig.model_validate(n.parameters)
                if p.index_id:
                    try:
                        references[n.id] = store.load_index(p.index_id)
                    except ValueError as error:
                        errors.append(
                            {"code": "missing_index", "message": f"{n.id}: {error}", "node_id": n.id}
                        )
                        references[n.id] = None
                else:
                    references[n.id] = base
            except ValidationError:
                references[n.id] = base

    warnings, calls, searches, ready, dense_ready, graph_ready = (
        graph.compatibility_warnings(),
        0,
        0,
        True,
        True,
        True,
    )
    knowledge_graphs = {}
    index_ids = {k: v.id for k, v in references.items() if v is not None}
    needs_dense = False
    requires_embedder = False
    if base is None:
        warnings.append(
            "Modalità bozza senza indice: indicizza almeno un documento per eseguire la pipeline."
        )

    def check_memory_budget(node_id, memory):
        nonlocal ready
        if not memory["within_budget"]:
            ready = False
            warnings.append(
                f"{node_id}: memoria oltre il limite di chiamate embedding "
                f"({memory['embedding_calls']} previste): riduci la storia o aumenta il limite"
            )

    def tool_sources(identifier):
        seen, pending = set(), [identifier]
        while pending:
            target = pending.pop()
            for e in graph.edges:
                ports = {"tools", "mcp"} if target == identifier else {"a", "b"}
                if (
                    e.target == target
                    and e.target_port in ports
                    and e.source not in seen
                    and e.source in by_id
                ):
                    seen.add(e.source)
                    if by_id[e.source].type == "tools_merge":
                        pending.append(e.source)
        return [by_id[n] for n in seen]

    for node in check_nodes:
        if node.id in error_nodes:
            continue
        node_provider_id = (node.parameters or {}).get("provider_id")
        if isinstance(node_provider_id, str) and node_provider_id:
            from raglab.providers import get_provider

            try:
                get_provider(store, node_provider_id)
            except ValueError as error:
                ready = False
                warnings.append(f"{node.id}: {error}")
        selected = input_index(graph, node, references, base)
        if selected is not None and base is not None and selected.tokenizer_hash != base.tokenizer_hash:
            errors.append(
                {
                    "code": "incompatible_tokenizer",
                    "message": f"{node.id}: tokenizer incompatibile",
                    "node_id": node.id,
                }
            )
            if not allow_invalid:
                raise ValueError(f"{node.id}: tokenizer incompatibile")
        if node.type == "mcp_tools":
            try:
                remote = connection(store, MCPToolsConfig.model_validate(node.parameters).connection_id)
                if remote.get("auth") == "oauth" and not remote.get("authorized"):
                    raise ValueError("Completa l’accesso al servizio nelle impostazioni MCP")
            except ValueError as error:
                ready = False
                warnings.append(f"{node.id}: {error}")
        if node.type == "tools":
            for identifier in ToolsConfig.model_validate(node.parameters).custom_tools:
                try:
                    endpoint(store, identifier)
                except ValueError as error:
                    ready = False
                    warnings.append(f"{node.id}: {error}")
        if node.type == "graph_agent":
            targets = [
                by_id[e.target]
                for e in graph.edges
                if e.source == node.id
                and e.source_port == "plan"
                and e.target in order_set
                and e.target in by_id
            ]
            if not targets or len({digest(n.parameters) for n in targets}) > 1:
                ready = False
                warnings.append(
                    f"{node.id}: collega il piano a GraphRAG; per configurazioni diverse duplica Agent Graph"
                )
        if node.type in AGENTS:
            config = NEW_PARAMETERS[node.type].model_validate(node.parameters)
            iterations = getattr(config, "max_iterations", 1)
            calls += iterations * (
                config.max_steps * (2 if node.type in {"self_rag", "reflection_agent"} else 1)
                + int(node.type == "agent_loop")
            )
            sources = tool_sources(node.id)
            seen_tool_names: dict[str, tuple[str, str]] = {}

            def register_tool_name(
                kind_tag: str,
                identifier: str,
                name: str,
                *,
                target_node_id: str = node.id,
                seen_map: dict[str, tuple[str, str]] = seen_tool_names,
            ) -> None:
                nonlocal ready
                existing = seen_map.get(name)
                if existing is not None and existing != (kind_tag, identifier):
                    ready = False
                    warnings.append(f"{target_node_id}: Due tool collegati usano lo stesso nome: {name}")
                else:
                    seen_map[name] = (kind_tag, identifier)

            for ref in config.skills:
                try:
                    get_skill(store, ref.skill_id)
                except ValueError as error:
                    ready = False
                    warnings.append(f"{node.id}: {error}")

            for src in sources:
                if src.type == "tools" and src.id not in error_nodes:
                    for identifier in ToolsConfig.model_validate(src.parameters).custom_tools:
                        try:
                            ep = endpoint(store, identifier)
                            register_tool_name("endpoint", identifier, ep["name"])
                        except ValueError:
                            pass

            inline_tools = config.inline_tools
            if inline_tools is not None:
                for identifier in inline_tools.custom_endpoint_tools:
                    try:
                        ep = endpoint(store, identifier)
                        register_tool_name("endpoint", identifier, ep["name"])
                    except ValueError as error:
                        ready = False
                        warnings.append(f"{node.id}: {error}")
                for identifier in inline_tools.custom_python_tools:
                    try:
                        py = get_python_tool(store, identifier)
                        register_tool_name("python", identifier, py["name"])
                    except ValueError as error:
                        ready = False
                        warnings.append(f"{node.id}: {error}")

            for ref in config.inline_mcp_connections:
                try:
                    remote = connection(store, ref.connection_id)
                    if remote.get("auth") == "oauth" and not remote.get("authorized"):
                        raise ValueError("Completa l’accesso al servizio nelle impostazioni MCP")
                except ValueError as error:
                    ready = False
                    warnings.append(f"{node.id}: {error}")

            mcp_ids = {
                MCPToolsConfig.model_validate(n.parameters).connection_id
                for n in sources
                if n.type == "mcp_tools" and n.id not in error_nodes
            } | {ref.connection_id for ref in config.inline_mcp_connections}
            mcp_ids.discard(None)
            mcp_count = len(mcp_ids)
            has_endpoints = any(
                n.type == "tools" and ToolsConfig.model_validate(n.parameters).custom_tools
                for n in sources
                if n.id not in error_nodes
            ) or bool(inline_tools and inline_tools.custom_endpoint_tools)
            if mcp_count or has_endpoints:
                calls += iterations * (config.max_tool_calls + 3 * mcp_count)
            has_index = any(e.target == node.id and e.target_port == "index" for e in graph.edges)
            has_search = any(
                n.type == "tools" and "search" in ToolsConfig.model_validate(n.parameters).enabled
                for n in sources
                if n.id not in error_nodes
            ) or bool(inline_tools and "search" in inline_tools.enabled)
            uses_retrieval = node.type == "self_rag" or (
                has_index and (node.type == "reflection_agent" or has_search)
            )
            if uses_retrieval and config.retrieval_mode != "bm25":
                needs_dense = True
                requires_embedder = True
                if node.type == "self_rag":
                    calls += config.max_steps
                elif node.type == "reflection_agent":
                    calls += max(0, config.max_steps - 1)
                else:
                    calls += iterations * min(config.max_steps, config.max_tool_calls)
                if selected is None:
                    dense_ready = False
                else:
                    try:
                        dense_descriptor(selected, store, embedding_config)
                    except ValueError as error:
                        dense_ready = False
                        warnings.append(f"{node.id}: {error}")
            if base is not None and (config.memory or (conversation_id and node.type in AGENTS)):
                from raglab.memory import memory_plan, validate_conversation

                session = validate_conversation(store, conversation_id, base.id)
                memory = memory_plan(
                    store, session, RewriteConfig(memory=config.memory), embedding_config, task_generator
                )
                calls += memory["summary_calls"] + memory["embedding_calls"]
                check_memory_budget(node.id, memory)
                policy = config.memory or (
                    MemoryConfig.model_validate(session["config"]) if session else MemoryConfig()
                )
                requires_embedder |= bool(
                    session
                    and session["turns"]
                    and policy.strategy in {"retrieval", "hybrid"}
                    and policy.retrieval_mode != "bm25"
                )
        elif node.type in {"router", "complexity_router", "decision"}:
            config = NEW_PARAMETERS[node.type].model_validate(node.parameters)
            calls += int(config.mode != "keywords")
            if config.mode in {"jev", "laya"}:
                from raglab.decisions import connection as decision_connection

                try:
                    remote = decision_connection(store, config.connection_id)
                    if remote["provider"] != config.mode:
                        raise ValueError("Connessione di un altro decision model")
                except ValueError as error:
                    ready = False
                    warnings.append(f"{node.id}: {error}")
        elif node.type in {"multi_query", "hyde", "rerank", "graph_agent"}:
            calls += 1
        elif node.type == "generate":
            calls += int(generate)
        if node.type == "rewrite" and base is not None:
            from raglab.memory import memory_plan, policy_for, validate_conversation

            session = validate_conversation(store, conversation_id, base.id)
            rewrite_config = RewriteConfig.model_validate(node.parameters)
            memory = memory_plan(
                store,
                session,
                rewrite_config,
                embedding_config,
                task_generator,
            )
            calls += memory["max_api_calls_estimate"]
            check_memory_budget(node.id, memory)
            policy = policy_for(rewrite_config, session)
            requires_embedder |= bool(
                session
                and session["turns"]
                and policy.strategy in {"retrieval", "hybrid"}
                and policy.retrieval_mode != "bm25"
            )
        if node.type in {"retrieve", "graph_retrieve"}:
            ancestors, current, seen = [], node.id, set()
            while current not in seen:
                seen.add(current)
                query_edge = next(
                    (e for e in graph.edges if e.target == current and e.target_port == "query"), None
                )
                if not query_edge or query_edge.source not in by_id:
                    break
                current = query_edge.source
                ancestors.append(by_id[current])
            variants = max(
                (
                    p.count + int(p.include_original)
                    for n in ancestors
                    if n.type == "multi_query" and n.id not in error_nodes
                    for p in [MultiQueryConfig.model_validate(split_provider_override(n.parameters)[1])]
                ),
                default=1,
            )
            last_query_writer = next(
                (n for n in ancestors if n.type in {"hyde", "multi_query", "rewrite"}), None
            )
            has_hyde = bool(last_query_writer and last_query_writer.type == "hyde")
            searches += variants
            if node.type == "graph_retrieve":
                config = GraphRetrievalConfig.model_validate(node.parameters)
                if selected is None:
                    graph_ready = False
                    dense = False
                    warnings.append(
                        f"{node.id}: indicizza i documenti e prepara GraphRAG prima dell'esecuzione"
                    )
                else:
                    try:
                        knowledge = store.load_knowledge_graph(
                            config.knowledge_graph_id, index_id=selected.id
                        )
                        validate_knowledge_query(knowledge, selected, config)
                        knowledge_graphs[node.id] = knowledge.id
                        requirements = knowledge_requirements(config)
                        planner = next(
                            (
                                by_id[e.source]
                                for e in graph.edges
                                if e.target == node.id and e.target_port == "plan" and e.source in by_id
                            ),
                            None,
                        )
                        policy = (
                            GraphAgentConfig.model_validate(split_provider_override(planner.parameters)[1])
                            if planner and planner.id not in error_nodes
                            else None
                        )
                        query_embeddings = any(requirements.values())
                        if planner and planner.type != "graph_agent":
                            raise ValueError("Il piano GraphRAG deve arrivare da Agent Graph")
                        if policy:
                            planner_index = input_index(graph, planner, references, base)
                            if planner_index is None or planner_index.id != selected.id:
                                raise ValueError(
                                    "Agent Graph e GraphRAG devono usare la stessa versione indice"
                                )
                            choices = capabilities(
                                knowledge,
                                selected,
                                store,
                                embedding_config,
                                policy,
                                config,
                                has_hyde=has_hyde,
                            )
                            if any(
                                not choices[key]
                                for key in ("search_modes", "seed_modes", "traversals", "chunk_modes")
                            ):
                                raise ValueError(
                                    "Nessuna scelta Agent Graph disponibile: "
                                    "modifica politica o prepara vettori"
                                )
                            query_embeddings = (
                                any(m != "lexical" for m in choices["seed_modes"])
                                or any(m in {"dense", "hybrid"} for m in choices["chunk_modes"])
                                or (query_embeddings and policy.on_error == "manual")
                            )
                        if requirements["graph_vectors"] and (not policy or policy.on_error == "manual"):
                            descriptor_for(knowledge, store, embedding_config)
                        dense = requirements["chunk_vectors"] and (not policy or policy.on_error == "manual")
                        if has_hyde and not policy and config.seed_mode == "lexical":
                            raise ValueError("HyDE richiede seed GraphRAG densi o ibridi")
                        calls += variants if query_embeddings else 0
                        requires_embedder |= query_embeddings
                    except ValueError as error:
                        graph_ready = False
                        warnings.append(f"{node.id}: {error}")
                        dense = False
            else:
                config = RetrievalConfig.model_validate(node.parameters)
                dense = config.mode != "bm25"
                if has_hyde and not dense:
                    errors.append(
                        {
                            "code": "incompatible_hyde",
                            "message": "HyDE richiede retrieval denso o ibrido",
                            "node_id": last_query_writer.id,
                        }
                    )
                calls += variants if dense else 0
            if (
                selected is not None
                and config.filters.get("name")
                and config.filters["name"] not in {d.name for d in selected.documents}
            ):
                errors.append(
                    {
                        "code": "missing_document_filter",
                        "message": f"{node.id}: documento non presente nell'indice collegato",
                        "node_id": node.id,
                    }
                )
            if dense:
                needs_dense = True
                if selected is None:
                    dense_ready = False
                else:
                    try:
                        dense_descriptor(selected, store, embedding_config)
                    except ValueError as error:
                        dense_ready = False
                        warnings.append(f"{node.id}: {error}")
        if node.type == "mmr":
            needs_dense = True
            ev_indexes = list(evidence_indexes(graph, node.id, references, base))
            if base is None and not ev_indexes:
                dense_ready = False
            for index in ev_indexes:
                try:
                    dense_descriptor(index, store, embedding_config)
                except ValueError as error:
                    dense_ready = False
                    warnings.append(f"{node.id}: {error}")
    from raglab.graphs import validate_provider_capabilities

    effective_llm_injected = (
        bool(task_generator is not None or generator is not None)
        if llm_injected is None
        else bool(llm_injected)
    )
    cap_warnings, cap_ready = validate_provider_capabilities(
        graph,
        store,
        active_ids={n.id for n in check_nodes},
        generate=generate,
        llm_injected=effective_llm_injected,
        check_credentials=check_credentials,
    )
    warnings.extend(cap_warnings)
    if not cap_ready:
        ready = False
    if errors and not allow_invalid:
        raise ValueError(errors[0]["message"])

    inactive = [n.id for n in graph.nodes if n.id and n.id not in order_set]
    if inactive and not struct_errors:
        warnings.append("Nodi esclusi dal risultato selezionato: " + ", ".join(inactive))
    if calls > max_api_calls:
        warnings.append(
            f"Sono previste fino a {calls} richieste: aumenta il budget o riduci i passi degli agenti"
        )
    valid = len(errors) == 0
    return {
        "valid": valid,
        "errors": errors,
        "draft": base is None,
        "graph_hash": graph.semantic_hash() if not struct_errors else None,
        "order": order,
        "index_id": base.id if base is not None else None,
        "index_refs": index_ids,
        "requires_dense_index": needs_dense,
        "requires_embedder": requires_embedder or needs_dense,
        "dense_ready": dense_ready,
        "max_search_queries": searches,
        "max_api_calls_estimate": calls,
        "requires_llm": any(
            n.id in order_set
            and (
                n.type in {*AGENTS, "multi_query", "hyde", "rerank", "graph_agent", "rewrite"}
                or (n.type == "generate" and generate)
                or (n.type in {"router", "complexity_router"} and n.parameters.get("mode", "llm") == "llm")
            )
            for n in graph.nodes
        ),
        "can_run": valid
        and base is not None
        and ready
        and dense_ready
        and graph_ready
        and calls <= max_api_calls,
        "knowledge_graph_id": next(iter(knowledge_graphs.values()), None),
        "knowledge_graphs": knowledge_graphs,
        "knowledge_ready": graph_ready,
        "knowledge_vectors_ready": graph_ready,
        "warnings": warnings,
        "cache_note": "Limiti conservativi per nodo; i rami non scelti dal router non eseguono il modello.",
    }


def query(
    question,
    base,
    store,
    counter,
    config,
    *,
    graph,
    generate=False,
    generator=None,
    embedder=None,
    task_generator=None,
    reranker=None,
    max_api_calls=12,
    max_estimated_tokens=100000,
    conversation_id=None,
    conversation_revision=None,
):
    from raglab.agent_runtime import run_agent, run_router, unique_hits
    from raglab.decisions import decide
    from raglab.knowledge.agent import GraphAgentConfig, choose_search
    from raglab.knowledge.models import GraphRetrievalConfig
    from raglab.knowledge.retrieval import graph_retrieve
    from raglab.memory import (
        ClarificationNeeded,
        build_memory,
        policy_for,
        rewrite_query,
        validate_conversation,
    )
    from raglab.reporting import export_html
    from raglab.reranking import OpenRouterReranker, rerank_estimate
    from raglab.retrieval import retrieve
    from raglab.service import build_context

    session = validate_conversation(store, conversation_id, base.id, conversation_revision)
    references = selected_indexes(graph, base, store)
    snapshot = combined_index(references, base, store)
    run_id, trace, retrieved, context, retrieval = store.start_run(), [], [], {}, {"nodes": {}}
    ledger = Ledger(store, run_id, max_api_calls, max_estimated_tokens)
    from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config

    plan = execution_plan(
        graph,
        base,
        store,
        embedder.config if embedder else resolve_embedding_config(store),
        generate=generate,
        max_api_calls=max_api_calls,
        conversation_id=conversation_id,
        task_generator=task_generator,
        generator=generator,
    )
    started = time.perf_counter()
    report = {
        "question": question,
        "index_id": snapshot.id,
        "collection_id": snapshot.collection_id,
        "source_index_ids": sorted({i.id for i in references.values()}),
        "graph": graph.model_dump(mode="json"),
        "graph_hash": graph.semantic_hash(),
        "pipeline_implementation": "composable-v2",
        "execution_plan": plan,
        "answer": None,
        "cost": None,
        "usage": None,
        "generation_enabled": generate,
        "conversation_id": conversation_id,
        "conversation_revision": session["revision"] if session else None,
    }
    actual_embedder = None
    node_views, evidence_meta = {}, {}
    answer_details = {}
    by_id = {n.id: n for n in graph.nodes}

    def node_index(inputs):
        return inputs.get("index") or base

    def input_view(port):
        edge = next((e for e in graph.edges if e.target == ledger.node_id and e.target_port == port), None)
        return node_views.get(edge.source) if edge else None

    def retrieve_node(inputs, params):
        node = by_id[ledger.node_id]
        selected = node_index(inputs)
        is_graph = node.type == "graph_retrieve"
        configured = (
            GraphRetrievalConfig.model_validate(params)
            if is_graph
            else RetrievalConfig.model_validate(params)
        )
        if inputs.get("plan"):
            configured = GraphRetrievalConfig.model_validate(inputs["plan"]["configuration"])
            if inputs["plan"]["knowledge_graph_id"] != plan["knowledge_graphs"].get(node.id):
                raise ValueError("Il piano appartiene a un altro grafo di conoscenza")
        rankings, details = [], []
        for item in inputs["query"].searches:
            extra = (
                {
                    "knowledge_graph": store.load_knowledge_graph(
                        configured.knowledge_graph_id or plan["knowledge_graphs"].get(node.id),
                        index_id=selected.id,
                    )
                }
                if is_graph
                else {}
            )
            hits, detail = (graph_retrieve if is_graph else retrieve)(
                selected,
                store,
                item.query,
                configured,
                actual_embedder,
                embedding_text=item.embedding_text,
                **extra,
            )
            rankings.append(hits)
            details.append(detail)
        hits = fuse_queries(rankings, configured)
        metadata = {
            **details[0],
            "query_results": details,
            "index_id": selected.id,
            "search_queries": [s.model_dump(mode="json") for s in inputs["query"].searches],
            "configuration": configured.model_dump(mode="json"),
        }
        retrieval.update(metadata)
        retrieval["nodes"][node.id] = metadata
        retrieved[:] = hits
        report["quality_k"] = configured.top_k
        evidence_meta[id(hits)] = {"retrieval": metadata, "quality_k": configured.top_k}
        return {
            "evidence": hits,
            "diagnostics": {
                "index_id": selected.id,
                "selected": len(hits),
                "mode": configured.mode,
                "configuration": configured.model_dump(mode="json"),
                "queries": [s.query for s in inputs["query"].searches],
            },
        }

    def agent(inputs, params):
        configured = NEW_PARAMETERS[by_id[ledger.node_id].type].model_validate(params)
        policy = configured.memory or policy_for(RewriteConfig(), session)
        memory = build_memory(
            inputs["query"].effective,
            session,
            policy,
            store,
            counter,
            ledger,
            actual_embedder,
            task_generator,
        )
        if memory["conversation_id"] is not None and (
            "memory" not in report or memory["entries"] or memory["candidate_turns"]
        ):
            report["memory"] = memory
        audit = report.setdefault("agents", {}).setdefault(ledger.node_id, {})
        result = run_agent(
            by_id[ledger.node_id].type,
            inputs,
            params,
            inputs.get("index"),
            store,
            counter,
            ledger,
            task_generator,
            context_index=snapshot,
            audit=audit,
            memory=memory,
            embedder=actual_embedder,
        )
        meta = evidence_meta.get(id(inputs.get("evidence")), {"quality_k": len(result["evidence"])})
        node_views[ledger.node_id] = (
            build_context(result["evidence"], snapshot, counter, configured.context_tokens),
            result["evidence"],
            meta,
        )
        evidence_meta[id(result["evidence"])] = meta
        report.setdefault("agents", {})[ledger.node_id] = result["diagnostics"]
        return result

    def graph_agent(inputs, params):
        target = next(
            (
                by_id[e.target]
                for e in graph.edges
                if e.source == ledger.node_id and e.target_port == "plan" and e.target in plan["order"]
            ),
            None,
        )
        if target is None or target.type != "graph_retrieve":
            raise ValueError("Collega il piano di Agent Graph a GraphRAG")
        selected = node_index(inputs)
        configured = GraphRetrievalConfig.model_validate(target.parameters)
        knowledge = store.load_knowledge_graph(configured.knowledge_graph_id, index_id=selected.id)
        report["agent_decision"] = {"status": "planning", "knowledge_graph_id": knowledge.id}
        agent_provider_id, agent_params = split_provider_override(params)
        try:
            _, decision = choose_search(
                inputs["query"].effective,
                knowledge,
                selected,
                store,
                embedder.config if embedder else resolve_embedding_config(store),
                configured,
                GraphAgentConfig.model_validate(agent_params),
                ledger,
                task_generator,
                has_hyde=any(s.embedding_text is not None for s in inputs["query"].searches),
                audit=report["agent_decision"],
                provider_id=agent_provider_id,
            )
        except Exception as error:
            report["agent_decision"].update(status="failed", error=str(error))
            raise
        report["agent_decision"] = decision
        return {"query": inputs["query"], "plan": decision, "diagnostics": decision}

    def transform(inputs, params):
        fn = multi_query if by_id[ledger.node_id].type == "multi_query" else hypothetical_documents
        bundle, diagnostics = fn(inputs["query"], params, ledger, task_generator)
        return {"query": bundle, "diagnostics": diagnostics}

    def rewrite(inputs, params):
        configured = RewriteConfig.model_validate(params)
        incoming = inputs["query"]
        current_question = incoming.effective
        report["rewrite"] = {
            "status": "preparing_memory",
            "original": current_question,
            "query": current_question,
        }
        try:
            memory = build_memory(
                current_question,
                session,
                policy_for(configured, session),
                store,
                counter,
                ledger,
                actual_embedder,
                task_generator,
            )
            report["memory"] = memory
            bundle, value = rewrite_query(
                incoming.model_copy(update={"original": current_question}),
                configured,
                memory,
                ledger,
                task_generator,
                audit=report["rewrite"],
            )
            bundle = bundle.model_copy(update={"original": incoming.original})
        except ClarificationNeeded:
            raise
        except GenerationError as error:
            if configured.on_error != "original":
                report["rewrite"].update(status="failed", error=str(error))
                raise
            value = {
                "status": "fallback_original",
                "original": current_question,
                "query": current_question,
                "error": str(error),
                "reason": "Memoria o rewrite non disponibili: uso della domanda originale.",
            }
            report["rewrite"].update(value)
            bundle = inputs["query"]
        return {"query": bundle, "diagnostics": value}

    def context_node(inputs, params):
        configured = ContextConfig.model_validate(params)
        ctx = build_context(
            inputs["evidence"],
            snapshot,
            counter,
            configured.context_tokens,
            evidence_top_k=configured.evidence_top_k,
        )
        ctx["evidence"] = inputs["evidence"]
        ctx["evidence_meta"] = evidence_meta.get(
            id(inputs["evidence"]), {"quality_k": len(inputs["evidence"])}
        )
        node_views[ledger.node_id] = (ctx, inputs["evidence"], ctx["evidence_meta"])
        context.clear()
        context.update(ctx)
        retrieved[:] = inputs["evidence"]
        return {
            "context": ctx,
            "diagnostics": {"included": len(ctx["citations"]), "tokens_e5": ctx["tokens_e5"]},
        }

    def generate_node(inputs, params):
        model_input = inputs.get("model") or {}
        gen_provider_id, gen_params = split_provider_override(params)
        if model_input.get("model"):
            gen_params["model"] = model_input["model"]
        configured = GenerateConfig.model_validate(gen_params)
        effective_provider_id = gen_provider_id or model_input.get("provider_id")
        ctx = inputs["context"]
        node_views[ledger.node_id] = (ctx, ctx.get("evidence", []), ctx.get("evidence_meta", {}))
        if not generate:
            return {"answer": None, "diagnostics": {"bypassed": True, "reason": "Generazione disattivata"}}
        if not ctx["citations"]:
            answer = Answer(
                text="Non ho trovato evidenze sufficienti nei documenti selezionati.", abstained=True
            )
        else:
            if generator is not None:
                actual = generator
            else:
                from raglab.providers import resolve_client_config

                resolved = resolve_client_config(
                    store,
                    role="generation",
                    provider_id=effective_provider_id,
                    model=configured.model,
                    max_output_tokens=configured.max_output_tokens
                    if "max_output_tokens" in gen_params
                    else None,
                )
                report["generator_config"] = resolved.model_dump(mode="json")
                actual = OpenRouterGenerator(resolved)
            result, _ = ledger.call(
                "generation",
                len(ctx["text"].encode()) + configured.max_output_tokens + 1500,
                lambda: (
                    (
                        result := actual.generate(
                            inputs["query"].effective,
                            ctx["text"],
                            ctx["citations"],
                        )
                    ),
                    result.diagnostics,
                ),
            )
            answer = result.answer
            answer_details[id(answer)] = {
                **result.diagnostics,
                "usage": result.usage or None,
                "provider_id": result.provider_id,
                "response_model": result.response_model,
                "request": result.request,
                "raw_content": result.raw_content,
            }
        context.clear()
        context.update(ctx)
        return {
            "answer": answer,
            "diagnostics": {
                "question": inputs["query"].effective,
                "configuration": configured.model_dump(mode="json"),
                "model_called": bool(ctx["citations"]),
                "reason": "Risposta generata" if ctx["citations"] else "Astensione locale: nessuna evidenza",
            },
        }

    def merge(inputs, params):
        kind = by_id[ledger.node_id].type
        if kind == "answer_merge":
            selected_port = next((p for p in ("a", "b") if inputs.get(p)), None)
            if selected_port is None:
                selected_port = next((p for p in ("a", "b") if input_view(p)), None)
            if selected_port and input_view(selected_port):
                node_views[ledger.node_id] = input_view(selected_port)
            answer = inputs.get(selected_port) if selected_port else None
            return {
                "answer": answer,
                "diagnostics": {
                    "selected_input": selected_port,
                    "bypassed": bool(not answer and selected_port),
                    "reason": "Selezione risposta disponibile",
                },
            }
        if kind == "tools_merge":
            return {"tools": (inputs.get("a") or []) + (inputs.get("b") or [])}
        hits = unique_hits((inputs.get("a") or []) + (inputs.get("b") or []))
        retrieved[:] = hits[: MergeConfig.model_validate(params).top_k]
        result = retrieved.copy()
        meta = next(
            (evidence_meta[id(inputs[p])] for p in ("a", "b") if id(inputs.get(p)) in evidence_meta), {}
        )
        evidence_meta[id(result)] = {
            **meta,
            "quality_k": MergeConfig.model_validate(params).top_k,
            "retrieval": {**meta.get("retrieval", {}), "score_type": "evidence_merge"},
        }
        return {"evidence": result}

    def rerank_node(inputs, params):
        from raglab.pipeline_models import RerankConfig

        configured = RerankConfig.model_validate(params)
        hits = inputs["evidence"]
        if hits:
            question_text = inputs["query"].effective
            estimate = rerank_estimate(question_text, hits, text_field=configured.text_field)
            if len(hits) > configured.max_documents or estimate > configured.max_input_bytes:
                raise ConfigurationError("Reranking oltre il limite di documenti o byte del nodo")
            hits, _ = ledger.call(
                "rerank",
                estimate,
                lambda: (reranker or OpenRouterReranker(store=store)).rank(question_text, hits, configured),
            )
        retrieval["score_type"] = "rerank"
        report["quality_k"] = configured.top_k
        retrieved[:] = hits
        meta = evidence_meta.get(id(inputs["evidence"]), {})
        evidence_meta[id(hits)] = {
            **meta,
            "quality_k": configured.top_k,
            "retrieval": {**meta.get("retrieval", {}), "score_type": "rerank"},
        }
        return {
            "evidence": hits,
            "diagnostics": {
                "question": inputs["query"].effective,
                "configuration": configured.model_dump(mode="json"),
            },
        }

    def mmr_node(inputs, params):
        hits = inputs["evidence"]
        if not hits:
            return {"evidence": []}
        vectors, vector_ids = {}, []
        for selected in evidence_indexes(graph, ledger.node_id, references, base):
            descriptor = dense_descriptor(selected, store, actual_embedder.config)
            vector_ids.append(descriptor["id"])
            matrix = read_vectors(store, descriptor["vectors_artifact"])
            vectors.update(zip(descriptor["chunk_ids"], matrix, strict=True))
        hits, diagnostics = mmr(
            hits,
            snapshot,
            store,
            params,
            actual_embedder.config,
            matrix=np.array([vectors[h.chunk.id] for h in hits]),
            vector_index_ids=vector_ids,
        )
        retrieval["score_type"] = "mmr"
        report["quality_k"] = len(hits)
        retrieved[:] = hits
        meta = evidence_meta.get(id(inputs["evidence"]), {})
        evidence_meta[id(hits)] = {
            **meta,
            "quality_k": len(hits),
            "retrieval": {**meta.get("retrieval", {}), "score_type": "mmr"},
        }
        return {"evidence": hits, "diagnostics": diagnostics}

    def decision_node(inputs, params, *, router=False, complexity=False):
        out = (
            run_router(inputs, params, ledger, task_generator, store=store, complexity=complexity)
            if router
            else decide(inputs, params, store, ledger)
        )
        if "decision" in out:
            report.setdefault("decisions", {})[ledger.node_id] = out["decision"]
        return out

    handlers = {
        "query": lambda i, p: {
            "query": QueryBundle(original=question, searches=(SearchInput(query=question),))
        },
        "index_ref": lambda i, p: {
            "index": (selected := store.load_index(p["index_id"]) if p.get("index_id") else base),
            "diagnostics": {
                "index_id": selected.id,
                "documents": len(selected.documents),
                "chunks": len(selected.chunks),
            },
        },
        "retrieve": retrieve_node,
        "graph_retrieve": retrieve_node,
        "graph_agent": graph_agent,
        "multi_query": transform,
        "hyde": transform,
        "rewrite": rewrite,
        "context": context_node,
        "generate": generate_node,
        "router": lambda i, p: decision_node(i, p, router=True),
        "complexity_router": lambda i, p: decision_node(i, p, router=True, complexity=True),
        "decision": lambda i, p: decision_node(i, p),
        **dict.fromkeys(AGENTS, agent),
        "tools": lambda i, p: {
            "tools": [{"kind": "local", **ToolsConfig.model_validate(p).model_dump()}],
            "diagnostics": {"reason": "Elenco strumenti pronto; le chiamate avvengono nel nodo agente"},
        },
        "mcp_tools": lambda i, p: {
            "tools": [{"kind": "mcp", **MCPToolsConfig.model_validate(p).model_dump()}],
            "diagnostics": {"reason": "Riferimento MCP pronto; connessione e chiamate avvengono nell’agente"},
        },
        "tools_merge": merge,
        "evidence_merge": merge,
        "answer_merge": merge,
        "rerank": rerank_node,
        "mmr": mmr_node,
    }

    status = "completed" if generate else "retrieval_only"
    try:
        if not plan["can_run"]:
            raise ConfigurationError("; ".join(plan["warnings"]))
        actual_embedder = (
            tracked_embedder(embedder or OpenRouterEmbedder(store=store), ledger)
            if plan["requires_embedder"]
            or any(n.type == "graph_agent" and n.id in plan["order"] for n in graph.nodes)
            else None
        )
        outputs = execute_graph(graph, handlers, store, trace, on_node=ledger.begin)
        terminal = output_node(graph)
        answer = outputs[terminal.id].get("answer")
        if answer:
            status = "completed"
            report["answer"] = answer.model_dump(mode="json")
            report.update(answer_details.get(id(answer), {}))
        if terminal.id in node_views:
            chosen_context, chosen_hits, meta = node_views[terminal.id]
            context.clear()
            context.update(chosen_context)
            retrieved[:] = chosen_hits
            report["quality_k"] = meta.get("quality_k", len(chosen_hits))
            retrieval.update(meta.get("retrieval", {}))
        elif not answer:
            status, report["error"] = "no_result", "Il nodo risultato non è stato raggiunto dal ramo attivo."
            context.clear()
            retrieved.clear()
    except ExecutionCancelledError as error:
        status, report["error"] = "cancelled", str(error)
    except ClarificationNeeded as error:
        status, report["error"] = "needs_clarification", str(error)
    except ConfigurationError as error:
        status, report["error"] = "blocked_configuration", str(error)
    except GenerationError as error:
        status, report["error"] = "failed", str(error)
        report["generation_failure"] = {
            key: error.diagnostics[key]
            for key in ("raw_content", "request", "usage", "cost", "response_model", "provider_id")
            if key in error.diagnostics
        }
    except Exception as error:
        status, report["error"] = "failed", str(error)
    report.update(
        trace=trace,
        retrieval=retrieval,
        retrieved=[h.model_dump(mode="json") for h in retrieved],
        context_citations=[c.model_dump(mode="json") for c in context.get("citations", [])],
        context=context.get("text", ""),
        context_tokens_e5=context.get("tokens_e5", 0),
        context_expansions=context.get("expansions", []),
        excluded_from_context=context.get("excluded", []),
        duration_ms=(time.perf_counter() - started) * 1000,
        pipeline=ledger.summary(),
    )
    if session and status in {"completed", "retrieval_only", "needs_clarification"}:
        try:
            turn = store.append_conversation_turn(
                session["id"], session["revision"], {**report, "run_id": run_id, "status": status}
            )
            report["conversation_turn_id"] = turn["id"]
        except ValueError as error:
            report["conversation_save_error"] = str(error)
    report = store.finish_run(run_id, status, report)
    export_html(store, snapshot, report)
    return report
