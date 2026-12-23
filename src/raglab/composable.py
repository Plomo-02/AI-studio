"""Runtime DAG per più ricerche, versioni di indice e nodi agente."""

import json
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
from raglab.agent_prompts import extract_prompt_variables
from raglab.agent_tools import connection
from raglab.embeddings import read_vectors
from raglab.endpoint_tools import call_endpoint, endpoint, resolve_endpoint_revision
from raglab.engine import execute_graph
from raglab.generation import ConfigurationError, GenerationError, OpenRouterGenerator
from raglab.graph_revisions import GraphDependencies, resolve_graph_dependencies, safe_node_parameters
from raglab.graphs import Graph, node_ports
from raglab.i18n import tr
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
from raglab.python_tools import (
    PythonToolDefinition,
    execute_python_tool_with_meta,
    get_python_tool,
    validate_graph_python_result,
)
from raglab.skills_store import get_skill


def selected_indexes(graph, base, store):
    return {
        n.id: store.load_index(p.index_id)
        if (p := IndexRefConfig.model_validate(n.parameters)).index_id
        else base
        for n in graph.nodes
        if n.type == "index_ref" and n.id in graph.validate_graph()
        and ((p := IndexRefConfig.model_validate(n.parameters)).index_id or base is not None)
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
    values = {i.id: i for i in references.values() if i is not None}
    if not values:
        return base
    if len(values) == 1:
        return next(iter(values.values()))
    documents, chunks = {}, {}
    ordered = [values[key] for key in sorted(values)]
    ref_tok_hash = base.tokenizer_hash if base is not None else ordered[0].tokenizer_hash
    for index in ordered:
        if index.tokenizer_hash != ref_tok_hash:
            raise ValueError(
                tr(
                    "Gli indici collegati devono usare lo stesso tokenizer",
                    "Connected indexes must use the same tokenizer",
                )
            )
        documents.update((d.id, d) for d in index.documents)
        chunks.update((c.id, c) for c in index.chunks)
    result = IndexSnapshot(
        id=digest({"source_indexes": sorted(values), "version": "composite-v3"}),
        collection_id=digest(sorted(documents)),
        documents=tuple(documents[key] for key in sorted(documents)),
        chunks=tuple(chunks[key] for key in sorted(chunks)),
        chunk_config=ordered[0].chunk_config,
        tokenizer_hash=ref_tok_hash,
        implementation="composite-runtime-v1",
    )
    active = store.active_index_id()
    store.save_index(result)
    if active:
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
    locale: str = "en",
    external_input_types: dict[str, dict[str, str]] | None = None,
    strategy_scope: bool = False,
    dependencies: GraphDependencies | None = None,
    dependency_scope: tuple[str, ...] = (),
    conditional_scope: bool = False,
):
    from pydantic import ValidationError

    from raglab.graphs import Graph, node_ports
    from raglab.knowledge.agent import GraphAgentConfig, capabilities
    from raglab.knowledge.models import GraphRetrievalConfig
    from raglab.knowledge.retrieval import knowledge_requirements, validate_knowledge_query
    from raglab.knowledge.vectors import descriptor_for
    from raglab.pipeline_models import MultiQueryConfig

    def _tr_plan(it_text: str, en_text: str) -> str:
        return it_text if locale == "it" else en_text

    graph = graph.normalized()
    order, struct_errors = graph.validate_detailed(
        locale=locale,
        external_inputs=external_input_types,
        _allow_control=strategy_scope,
    )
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

    error_nodes = {err["node_id"] for err in struct_errors if err.get("node_id")}
    by_id = {n.id: n for n in graph.nodes if n.id}
    order_set = set(order)
    check_nodes = [
        n
        for n in graph.nodes
        if n.id and (n.id in order_set or (allow_invalid and not order_set and n.id not in error_nodes))
    ]
    conditional_nodes = set()
    incoming_edges = {}
    for edge in graph.edges:
        incoming_edges.setdefault(edge.target, []).append(edge)
    for identifier in order:
        branches = [
            edge.source in conditional_nodes
            or (
                by_id[edge.source].type in {"router", "complexity_router"}
                and edge.source_port in {"route_a", "route_b"}
            )
            or (by_id[edge.source].type == "condition" and edge.source_port in {"true", "false"})
            for edge in incoming_edges.get(identifier, ())
            if edge.source in order_set
        ]
        merge = by_id[identifier].type in {"answer_merge", "evidence_merge", "tools_merge"}
        if branches and (all(branches) if merge else any(branches)):
            conditional_nodes.add(identifier)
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

    from raglab.graphs import graph_requires_index, graph_requires_question, validate_provider_capabilities

    order_set = set(order)
    requires_index = graph_requires_index(graph, order_set)
    requires_question = graph_requires_question(graph, order_set)
    warnings, calls, searches, ready, dense_ready, graph_ready = (
        graph.compatibility_warnings(locale=locale),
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
    if base is None and requires_index:
        warnings.append(
            _tr_plan(
                "Modalità bozza senza indice: indicizza almeno un documento per eseguire la pipeline.",
                "Draft mode without an index: index at least one document to run this pipeline.",
            )
        )

    def check_memory_budget(node_id, memory):
        nonlocal ready
        if not memory["within_budget"]:
            ready = False
            warnings.append(
                f"{node_id}: "
                + _tr_plan(
                    f"memoria oltre il limite di chiamate embedding ({memory['embedding_calls']} previste): "
                    "riduci la storia o aumenta il limite",
                    f"memory exceeds embedding call budget ({memory['embedding_calls']} estimated): "
                    "shorten history or raise the limit",
                )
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
        if node.library_definition_id or node.library_revision_id:
            try:
                if not node.library_definition_id or not node.library_revision_id:
                    raise ValueError(
                        tr(
                            "Metadati della revisione libreria incompleti",
                            "Library revision metadata is incomplete",
                        )
                    )
                saved_revision = store.load_node_definition(node.library_revision_id)
                saved_parameters = safe_node_parameters(saved_revision.get("parameters", {}))
                effective_parameters = safe_node_parameters(node.parameters)
                if node.type in {"python", "http"}:
                    saved_parameters = {
                        key: value for key, value in saved_parameters.items() if key != "bindings"
                    }
                    effective_parameters = {
                        key: value for key, value in effective_parameters.items() if key != "bindings"
                    }
                if (
                    saved_revision["definition_id"] != node.library_definition_id
                    or saved_revision["node_type"] != node.type
                    or saved_parameters != effective_parameters
                ):
                    raise ValueError(
                        tr(
                            "La revisione libreria non corrisponde alla configurazione del nodo",
                            "Library revision does not match the node configuration",
                        )
                    )
            except ValueError as error:
                ready = False
                warnings.append(f"{node.id}: {error}")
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
            tok_msg = _tr_plan(f"{node.id}: tokenizer incompatibile", f"{node.id}: incompatible tokenizer")
            errors.append(
                {
                    "code": "incompatible_tokenizer",
                    "message": tok_msg,
                    "node_id": node.id,
                }
            )
            if not allow_invalid:
                raise ValueError(tok_msg)
        if node.type == "mcp_tools":
            try:
                remote = connection(store, MCPToolsConfig.model_validate(node.parameters).connection_id)
                if remote.get("auth") == "oauth" and not remote.get("authorized"):
                    raise ValueError(
                        _tr_plan(
                            "Completa l’accesso al servizio nelle impostazioni MCP",
                            "Complete service sign-in in MCP settings",
                        )
                    )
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
        if node.type == "http":
            calls += 1
            try:
                configured = NEW_PARAMETERS["http"].model_validate(node.parameters)
                if dependencies is None:
                    tool = resolve_endpoint_revision(store, configured.endpoint_id, node.library_revision_id)
                else:
                    tool = dependencies.endpoints.get((*dependency_scope, node.id))
                    if not isinstance(tool, dict):
                        raise ValueError(
                            tool
                            or tr(
                                "Configurazione endpoint HTTP non disponibile all'avvio della run",
                                "HTTP endpoint configuration unavailable at run start",
                            )
                        )
                schema = tool["input_schema"]
                properties = schema.get("properties", {})
                missing = set(schema.get("required", ())) - configured.bindings.keys()
                unknown = set(configured.bindings) - properties.keys()
                if missing or (unknown and schema.get("additionalProperties") is False):
                    raise ValueError(
                        tr(
                            "Binding argomenti non compatibili con endpoint: ",
                            "Argument bindings incompatible with endpoint: ",
                        )
                        + ", ".join(sorted(missing | unknown))
                    )
            except (ValueError, OSError) as error:
                if not conditional_scope and node.id not in conditional_nodes:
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
                    f"{node.id}: "
                    + _tr_plan(
                        "collega il piano a GraphRAG; per configurazioni diverse duplica Agent Graph",
                        "connect plan to GraphRAG; duplicate Agent Graph for different configurations",
                    )
                )
        if node.type in AGENTS:
            config = NEW_PARAMETERS[node.type].model_validate(node.parameters)
            if config.strategy_graph is not None:
                # The nested plan below accounts for its real nodes and shared run budget.
                continue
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
                    warnings.append(
                        f"{target_node_id}: "
                        + _tr_plan(
                            f"Due tool collegati usano lo stesso nome: {name}",
                            f"Two connected tools share the same name: {name}",
                        )
                    )
                else:
                    seen_map[name] = (kind_tag, identifier)

            for ref in config.skills:
                try:
                    if dependencies is None:
                        get_skill(store, ref.skill_id)
                    elif dependencies.skills.get(ref.skill_id) is None:
                        raise ValueError(
                            tr(
                                f"Skill non trovata: {ref.skill_id}",
                                f"Skill not found: {ref.skill_id}",
                            )
                        )
                except ValueError as error:
                    if not conditional_scope and node.id not in conditional_nodes:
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
                        raise ValueError(
                            _tr_plan(
                                "Completa l’accesso al servizio nelle impostazioni MCP",
                                "Complete service sign-in in MCP settings",
                            )
                        )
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
            if config.user_prompt.strip():
                has_query = any(e.target == node.id and e.target_port == "query" for e in graph.edges)
                has_previous = any(e.target == node.id and e.target_port == "previous" for e in graph.edges)
                has_evidence = any(e.target == node.id and e.target_port == "evidence" for e in graph.edges)
                data_edges = [e for e in graph.edges if e.target == node.id and e.target_port == "data"]
                has_sources = has_evidence or has_index or (node.type == "self_rag") or has_search
                has_memory = bool(config.memory or conversation_id)
                has_feedback = node.type == "agent_loop"
                unconnected_vars: list[str] = []
                for token in extract_prompt_variables(config.user_prompt):
                    root = token.split(".", 1)[0]
                    if root == "question" and not has_query:
                        unconnected_vars.append(token)
                    elif root == "previous" and not has_previous:
                        unconnected_vars.append(token)
                    elif root == "sources" and not has_sources:
                        unconnected_vars.append(token)
                    elif root == "conversation_memory" and not has_memory:
                        unconnected_vars.append(token)
                    elif root == "review_feedback" and not has_feedback:
                        unconnected_vars.append(token)
                    elif root == "data":
                        if not data_edges:
                            unconnected_vars.append(token)
                        elif "." in token:
                            field_name = token.split(".", 2)[1]
                            declared: set[str] = set()
                            has_explicit_schema = False
                            for edge in data_edges:
                                upstream = by_id.get(edge.source)
                                if upstream is None:
                                    continue
                                if upstream.type in AGENTS and edge.source_port == "data":
                                    fields = (upstream.parameters or {}).get("output_fields") or []
                                    if fields:
                                        has_explicit_schema = True
                                        declared.update(
                                            str(f.get("name", ""))
                                            for f in fields
                                            if isinstance(f, dict)
                                        )
                                elif upstream.type in {"python", "http"}:
                                    schema = (upstream.parameters or {}).get("output_schema") or {}
                                    props = schema.get("properties") if isinstance(schema, dict) else None
                                    if isinstance(props, dict) and props:
                                        has_explicit_schema = True
                                        declared.update(str(k) for k in props)
                            if has_explicit_schema and field_name not in declared:
                                unconnected_vars.append(token)
                if unconnected_vars:
                    joined = ", ".join(f"{{{{{v}}}}}" for v in unconnected_vars)
                    warnings.append(
                        f"{node.id}: "
                        + _tr_plan(
                            f"Il user prompt usa variabili senza ingresso collegato: {joined}",
                            f"User prompt references variables without a connected input: {joined}",
                        )
                    )
        elif node.type in {"router", "complexity_router", "decision"}:
            config = NEW_PARAMETERS[node.type].model_validate(node.parameters)
            calls += int(config.mode != "keywords")
            if config.mode in {"jev", "laya"}:
                from raglab.decisions import connection as decision_connection

                try:
                    remote = decision_connection(store, config.connection_id)
                    if remote["provider"] != config.mode:
                        raise ValueError(
                            _tr_plan(
                                "Connessione di un altro decision model",
                                "Connection belongs to a different decision model",
                            )
                        )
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
                        f"{node.id}: "
                        + _tr_plan(
                            "indicizza i documenti e prepara GraphRAG prima dell'esecuzione",
                            "index documents and prepare GraphRAG before running",
                        )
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
                            raise ValueError(
                                _tr_plan(
                                    "Il piano GraphRAG deve arrivare da Agent Graph",
                                    "GraphRAG plan must come from Agent Graph",
                                )
                            )
                        if policy:
                            planner_index = input_index(graph, planner, references, base)
                            if planner_index is None or planner_index.id != selected.id:
                                raise ValueError(
                                    _tr_plan(
                                        "Agent Graph e GraphRAG devono usare la stessa versione indice",
                                        "Agent Graph and GraphRAG must use the same index version",
                                    )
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
                                    _tr_plan(
                                        "Nessuna scelta Agent Graph disponibile: modifica politica o prepara "
                                        "vettori",
                                        "No Agent Graph choices available: adjust policy or prepare vectors",
                                    )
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
                            raise ValueError(
                                _tr_plan(
                                    "HyDE richiede seed GraphRAG densi o ibridi",
                                    "HyDE requires dense or hybrid GraphRAG seeds",
                                )
                            )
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
                            "message": _tr_plan(
                                "HyDE richiede retrieval denso o ibrido",
                                "HyDE requires dense or hybrid retrieval",
                            ),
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
                        "message": f"{node.id}: "
                        + _tr_plan(
                            "documento non presente nell'indice collegato",
                            "document not present in connected index",
                        ),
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

    nested_plans = []
    for node in check_nodes:
        if node.type == "repeat":
            config = NEW_PARAMETERS["repeat"].model_validate(node.parameters)
            body = Graph.model_validate(config.body_graph)
            repeat_types = node_ports(node, graph.kind)[0]
            body_external: dict[str, dict[str, str]] = {}
            for outer_port, binding in config.inputs.items():
                if outer_port in repeat_types:
                    body_external.setdefault(binding.node_id, {})[binding.port] = repeat_types[outer_port]
            body_external.setdefault(config.state_input.node_id, {})[config.state_input.port] = "Data"
            nested_plan = execution_plan(
                body,
                input_index(graph, node, references, base),
                store,
                embedding_config,
                generate=generate,
                max_api_calls=max_api_calls,
                conversation_id=conversation_id,
                task_generator=task_generator,
                generator=generator,
                llm_injected=llm_injected,
                check_credentials=check_credentials,
                allow_invalid=allow_invalid,
                locale=locale,
                external_input_types=body_external,
                strategy_scope=True,
                dependencies=dependencies,
                dependency_scope=(*dependency_scope, node.id),
                conditional_scope=conditional_scope or node.id in conditional_nodes,
            )
            nested_plans.append((node, nested_plan))
            index_ids.update(
                {
                    f"{node.id}/{identifier}": index_id
                    for identifier, index_id in nested_plan.get("index_refs", {}).items()
                }
            )
            knowledge_graphs.update(
                {
                    f"{node.id}/{identifier}": identifier_value
                    for identifier, identifier_value in nested_plan.get("knowledge_graphs", {}).items()
                }
            )
            graph_ready &= nested_plan.get("knowledge_ready", True)
            calls += config.max_iterations * nested_plan.get("max_api_calls_estimate", 0)
            searches += config.max_iterations * nested_plan.get("max_search_queries", 0)
            requires_index |= nested_plan.get("requires_index", False)
            requires_question |= nested_plan.get("requires_question", False)
            needs_dense |= nested_plan.get("requires_dense_index", False)
            requires_embedder |= nested_plan.get("requires_embedder", False)
            dense_ready &= nested_plan.get("dense_ready", True)
            ready &= nested_plan.get("can_run", False)
            for warning in nested_plan.get("warnings", []):
                warnings.append(f"{node.id}/{warning}")
            for error in nested_plan.get("errors", []):
                leaf = error.get("node_id")
                child_path = error.get("node_path") or ([leaf] if leaf else [])
                errors.append(
                    {
                        **error,
                        "message": f"{node.id}/{error['message']}",
                        "node_path": [node.id, *child_path],
                    }
                )
            continue
        if node.type not in AGENTS:
            continue
        config = NEW_PARAMETERS[node.type].model_validate(node.parameters)
        if config.strategy_graph is None:
            continue
        strategy = Graph.model_validate(config.strategy_graph)
        strategy_index = input_index(graph, node, references, base)
        strategy_external: dict[str, dict[str, str]] = {}
        available_outer_ports = node_ports(node, graph.kind)[0]
        for outer_port, binding in config.strategy_inputs.items():
            if outer_port in available_outer_ports:
                strategy_external.setdefault(binding.node_id, {})[binding.port] = (
                    available_outer_ports[outer_port]
                )
        nested_plan = execution_plan(
            strategy,
            strategy_index,
            store,
            embedding_config,
            generate=generate,
            max_api_calls=max_api_calls,
            conversation_id=conversation_id,
            task_generator=task_generator,
            generator=generator,
            llm_injected=llm_injected,
            check_credentials=check_credentials,
            allow_invalid=allow_invalid,
            locale=locale,
            external_input_types=strategy_external,
            strategy_scope=True,
            dependencies=dependencies,
            dependency_scope=(*dependency_scope, node.id),
            conditional_scope=conditional_scope or node.id in conditional_nodes,
        )
        nested_plans.append((node, nested_plan))
        index_ids.update(
            {
                f"{node.id}/{identifier}": index_id
                for identifier, index_id in nested_plan.get("index_refs", {}).items()
            }
        )
        knowledge_graphs.update(
            {
                f"{node.id}/{identifier}": identifier_value
                for identifier, identifier_value in nested_plan.get("knowledge_graphs", {}).items()
            }
        )
        graph_ready &= nested_plan.get("knowledge_ready", True)
        calls += nested_plan.get("max_api_calls_estimate", 0)
        searches += nested_plan.get("max_search_queries", 0)
        requires_index |= nested_plan.get("requires_index", False)
        requires_question |= nested_plan.get("requires_question", False)
        requires_index |= "index" in config.strategy_inputs
        requires_question |= "query" in config.strategy_inputs
        needs_dense |= nested_plan.get("requires_dense_index", False)
        requires_embedder |= nested_plan.get("requires_embedder", False)
        dense_ready &= nested_plan.get("dense_ready", True)
        ready &= nested_plan.get("can_run", False)
        for warning in nested_plan.get("warnings", []):
            warnings.append(f"{node.id}/{warning}")
        for error in nested_plan.get("errors", []):
            leaf = error.get("node_id")
            child_path = error.get("node_path") or ([leaf] if leaf else [])
            errors.append(
                {
                    **error,
                    "message": f"{node.id}/{error['message']}",
                    "node_path": [node.id, *child_path],
                }
            )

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
        locale=locale,
    )
    warnings.extend(cap_warnings)
    if not cap_ready:
        ready = False
    if errors and not allow_invalid:
        raise ValueError(errors[0]["message"])

    inactive = [n.id for n in graph.nodes if n.id and n.id not in order_set]
    if inactive and not struct_errors:
        warnings.append(
            _tr_plan(
                "Nodi esclusi dal risultato selezionato: ",
                "Nodes excluded from the selected result path: ",
            )
            + ", ".join(inactive)
        )
    if calls > max_api_calls:
        warnings.append(
            _tr_plan(
                f"Sono previste fino a {calls} richieste: aumenta il budget o riduci i passi degli agenti",
                f"Up to {calls} API calls estimated: increase the budget or reduce agent steps",
            )
        )
    valid = len(errors) == 0
    return {
        "valid": valid,
        "errors": errors,
        "draft": requires_index and base is None,
        "graph_hash": (
            graph.semantic_hash(
                external_inputs=external_input_types,
                _allow_control=strategy_scope,
            )
            if not struct_errors
            else None
        ),
        "order": order,
        "index_id": base.id if base is not None else None,
        "index_refs": index_ids,
        "requires_index": requires_index,
        "requires_question": requires_question,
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
        and (not requires_index or base is not None)
        and ready
        and dense_ready
        and graph_ready
        and calls <= max_api_calls,
        "knowledge_graph_id": next(iter(knowledge_graphs.values()), None),
        "knowledge_graphs": knowledge_graphs,
        "knowledge_ready": graph_ready,
        "knowledge_vectors_ready": graph_ready,
        "warnings": warnings,
        "cache_note": _tr_plan(
            "Limiti conservativi per nodo; i rami non scelti dal router non eseguono il modello.",
            "Conservative per-node limits; unselected router branches skip model execution.",
        ),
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
    dependencies: GraphDependencies | None = None,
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

    session = validate_conversation(
        store, conversation_id, base.id if base is not None else None, conversation_revision
    )
    references = selected_indexes(graph, base, store)
    snapshot = combined_index(references, base, store)
    from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config

    if dependencies is None:
        dependencies = resolve_graph_dependencies(graph, store)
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
        dependencies=dependencies,
    )
    run_id, trace, retrieved, context, retrieval = store.start_run(), [], [], {}, {"nodes": {}}
    ledger = Ledger(store, run_id, max_api_calls, max_estimated_tokens)
    from raglab.graph_revisions import node_revision_snapshot, safe_graph_snapshot

    node_revisions = node_revision_snapshot(graph, store)
    resolved_http_tools, resolved_skills, graph_dependencies = dependencies
    graph_hash = graph.semantic_hash()
    effective_graph_hash = (
        digest(
            {
                "graph_hash": graph_hash,
                "node_revisions": node_revisions,
                "workspace_dependencies": graph_dependencies,
            }
        )
        if node_revisions or graph_dependencies
        else None
    )
    started = time.perf_counter()
    report = {
        "question": question,
        "index_id": snapshot.id if snapshot is not None else None,
        "collection_id": snapshot.collection_id if snapshot is not None else None,
        "source_index_ids": sorted({i.id for i in references.values()}),
        "graph": safe_graph_snapshot(graph),
        "graph_hash": graph_hash,
        "effective_graph_hash": effective_graph_hash,
        "node_revisions": node_revisions,
        "workspace_dependencies": graph_dependencies,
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

    def active_node():
        return ledger.current_node or by_id[ledger.node_id]

    def active_graph():
        return ledger.current_graph or graph

    def active_key(node_id=None):
        identifier = node_id or ledger.node_id
        path = (*ledger.node_path[:-1], identifier)
        return identifier if len(path) == 1 else path

    def node_index(inputs):
        return inputs.get("index") or base

    def input_view(port):
        current_graph = active_graph()
        edge = next(
            (e for e in current_graph.edges if e.target == ledger.node_id and e.target_port == port),
            None,
        )
        return node_views.get(active_key(edge.source)) if edge else None

    def references_for(active):
        if active is graph:
            return references
        return {
            item.id: (
                store.load_index(item.parameters["index_id"])
                if item.parameters.get("index_id")
                else base
            )
            for item in active.nodes
            if item.type == "index_ref" and item.id
        }

    def retrieve_node(inputs, params):
        node = active_node()
        selected = node_index(inputs)
        is_graph = node.type == "graph_retrieve"
        configured = (
            GraphRetrievalConfig.model_validate(params)
            if is_graph
            else RetrievalConfig.model_validate(params)
        )
        if inputs.get("plan"):
            configured = GraphRetrievalConfig.model_validate(inputs["plan"]["configuration"])
            path_key = "/".join(ledger.configuration_node_path)
            expected_graph_id = plan["knowledge_graphs"].get(
                path_key, plan["knowledge_graphs"].get(node.id)
            )
            if inputs["plan"]["knowledge_graph_id"] != expected_graph_id:
                raise ValueError(
                    tr(
                        "Il piano appartiene a un altro grafo di conoscenza",
                        "Plan belongs to a different knowledge graph",
                    )
                )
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
        retrieval["nodes"]["/".join(ledger.node_path)] = metadata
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

    def run_strategy_node(node_id, node, inputs, params):
        configured = NEW_PARAMETERS[node.type].model_validate(params)
        strategy = Graph.model_validate(configured.strategy_graph).normalized()
        inner_inputs: dict[str, dict[str, object]] = {}
        inner_types: dict[str, dict[str, str]] = {}
        inner_ports: dict[str, dict[str, str]] = {}
        outer_types = node_ports(node, graph.kind)[0]
        for outer_port, binding in configured.strategy_inputs.items():
            inner_inputs.setdefault(binding.node_id, {})[binding.port] = inputs.get(outer_port)
            inner_types.setdefault(binding.node_id, {})[binding.port] = outer_types[outer_port]
            inner_ports.setdefault(binding.node_id, {})[binding.port] = outer_port
        parent_path = ledger.node_path[:-1]
        parent_configuration = ledger.configuration_node_path[:-1]
        parent_node, parent_graph = ledger.current_node, ledger.current_graph
        trace_start = len(trace)
        try:
            inner_outputs = execute_graph(
                strategy,
                handlers,
                store,
                trace,
                on_node=ledger.begin,
                scope_path=ledger.node_path,
                configuration_scope=ledger.configuration_node_path,
                external_inputs=inner_inputs,
                external_input_types=inner_types,
                external_input_ports=inner_ports,
            )
        finally:
            ledger.begin(node_id, parent_path, parent_node, parent_graph, parent_configuration)
        values = {
            name: inner_outputs[endpoint.node_id][endpoint.port]
            for name, endpoint in configured.strategy_outputs.items()
        }
        result = {
            "answer": values["answer"],
            "query": values.get("query", inputs.get("query")),
            "evidence": values.get("evidence", inputs.get("evidence") or []),
        }
        fields = [field.name for field in configured.output_fields]
        if fields or "data" in values:
            data = values.get("data", {name: values[name] for name in fields})
            result["data"] = data
            result.update({name: values[name] for name in fields})
        result["diagnostics"] = {
            "strategy": True,
            "executed_nodes": [event["node_path"] for event in trace[trace_start:]],
        }
        return result

    def repeat_node(inputs, params):
        from raglab.agent_models import RepeatConfig
        from raglab.progress import checkpoint

        node_id, node = ledger.node_id, active_node()
        configured = RepeatConfig.model_validate(params)
        body = Graph.model_validate(configured.body_graph).normalized()
        body_types = {}
        outer_types = node_ports(node, graph.kind)[0]
        for outer_port, binding in configured.inputs.items():
            body_types.setdefault(binding.node_id, {})[binding.port] = outer_types[outer_port]
        body_types.setdefault(configured.state_input.node_id, {})[configured.state_input.port] = "Data"

        state = inputs.get("state")
        if state is None:
            state = configured.initial_state
        parent_path = ledger.node_path[:-1]
        parent_configuration = ledger.configuration_node_path[:-1]
        parent_node, parent_graph = ledger.current_node, ledger.current_graph
        latest_outputs = None
        iteration_inputs = dict(inputs)
        stopped = False
        for iteration in range(1, configured.max_iterations + 1):
            checkpoint()
            external_inputs: dict[str, dict[str, object]] = {}
            for outer_port, binding in configured.inputs.items():
                external_inputs.setdefault(binding.node_id, {})[binding.port] = iteration_inputs.get(
                    outer_port
                )
            external_inputs.setdefault(configured.state_input.node_id, {})[
                configured.state_input.port
            ] = state
            try:
                inner_outputs = execute_graph(
                    body,
                    handlers,
                    store,
                    trace,
                    on_node=ledger.begin,
                    scope_path=(*ledger.node_path, f"iteration-{iteration}"),
                    configuration_scope=ledger.configuration_node_path,
                    external_inputs=external_inputs,
                    external_input_types=body_types,
                    external_input_ports={
                        target_node_id: {
                            endpoint.port: outer_port
                            for outer_port, endpoint in configured.inputs.items()
                            if endpoint.node_id == target_node_id
                        }
                        for target_node_id in {endpoint.node_id for endpoint in configured.inputs.values()}
                    },
                )
            finally:
                ledger.begin(node_id, parent_path, parent_node, parent_graph, parent_configuration)
            state = inner_outputs[configured.state_output.node_id][configured.state_output.port]
            should_continue = inner_outputs[configured.continue_output.node_id][
                configured.continue_output.port
            ]
            if type(should_continue) is not bool:
                raise ValueError("Repeat continue output must be a Boolean")
            latest_outputs = {
                name: inner_outputs[endpoint.node_id][endpoint.port]
                for name, endpoint in configured.outputs.items()
            }
            if "evidence" in latest_outputs:
                iteration_inputs["evidence"] = latest_outputs["evidence"]
            if not should_continue:
                stopped = True
                break

        if not stopped and configured.limit_outcome == "error":
            raise ValueError(f"Repeat reached its limit of {configured.max_iterations} iterations")
        if latest_outputs is None:
            raise ValueError("Repeat body did not execute")
        answer = latest_outputs.get("answer")
        if answer is None:
            from raglab.agent_models import output_node

            result_node = output_node(body).id
            answer = inner_outputs[result_node]["answer"]
        result = {
            "answer": answer,
            "query": inputs.get("query"),
            "evidence": latest_outputs.get("evidence", inputs.get("evidence") or []),
            "data": latest_outputs.get("data", state),
            "diagnostics": {
                "repeat": True,
                "iterations": iteration,
                "exit_reason": "condition" if stopped else "limit_last_result",
                "limit_outcome": configured.limit_outcome,
            },
        }
        return result

    def agent(inputs, params):
        from raglab.agent_models import attach_validated_agent_outputs

        node_id, node = ledger.node_id, active_node()
        configured = NEW_PARAMETERS[node.type].model_validate(params)
        if configured.strategy_graph is not None:
            result = run_strategy_node(node_id, node, inputs, params)
            meta = evidence_meta.get(id(inputs.get("evidence")), {"quality_k": len(result["evidence"])})
            node_views[node_id] = (
                build_context(result["evidence"], snapshot, counter, configured.context_tokens),
                result["evidence"],
                meta,
            )
            report.setdefault("agents", {})[node_id] = result["diagnostics"]
            return result
        policy = configured.memory or policy_for(RewriteConfig(), session)
        query_text = inputs["query"].effective if inputs.get("query") is not None else ""
        memory = build_memory(
            query_text,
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
        audit = report.setdefault("agents", {}).setdefault(node_id, {})
        result = run_agent(
            node.type,
            inputs,
            params,
            inputs.get("index"),
            store,
            counter,
            ledger,
            task_generator,
            context_index=snapshot,
            audit=audit,
            resolved_skills=resolved_skills,
            memory=memory,
            embedder=actual_embedder,
        )
        result = attach_validated_agent_outputs(node_id, params, result)
        meta = evidence_meta.get(id(inputs.get("evidence")), {"quality_k": len(result["evidence"])})
        node_views[active_key(node_id)] = (
            build_context(result["evidence"], snapshot, counter, configured.context_tokens),
            result["evidence"],
            meta,
        )
        evidence_meta[id(result["evidence"])] = meta
        report.setdefault("agents", {})["/".join(ledger.node_path)] = result["diagnostics"]
        return result

    def graph_agent(inputs, params):
        current_graph = active_graph()
        current_nodes = {item.id: item for item in current_graph.nodes}
        target = next(
            (
                current_nodes[e.target]
                for e in current_graph.edges
                if e.source == ledger.node_id
                and e.target_port == "plan"
                and e.target in current_nodes
                and current_nodes[e.target].type == "graph_retrieve"
            ),
            None,
        )
        if target is None or target.type != "graph_retrieve":
            raise ValueError("Collega il piano di Agent Graph a GraphRAG")
        selected = node_index(inputs)
        configured = GraphRetrievalConfig.model_validate(target.parameters)
        knowledge_id = plan.get("knowledge_graphs", {}).get(
            "/".join(ledger.configuration_node_path)
        )
        knowledge = store.load_knowledge_graph(
            knowledge_id or configured.knowledge_graph_id, index_id=selected.id
        )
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
        fn = multi_query if active_node().type == "multi_query" else hypothetical_documents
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
                "reason": tr(
                    "Memoria o rewrite non disponibili: uso della domanda originale.",
                    "Memory or rewrite unavailable: using original question.",
                ),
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
        node_views[active_key()] = (ctx, inputs["evidence"], ctx["evidence_meta"])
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
        query_bundle = inputs.get("query")
        question_text = query_bundle.effective if query_bundle is not None else ""
        ctx = inputs.get("context")
        raw_evidence = inputs.get("evidence")
        structured_data = inputs.get("data")
        previous = inputs.get("previous")
        if ctx is not None:
            ctx = dict(ctx)
        has_context_input = ctx is not None or raw_evidence is not None
        if ctx is None:
            if raw_evidence and snapshot is not None:
                ctx = build_context(raw_evidence, snapshot, counter, 2400)
                ctx["evidence"] = raw_evidence
                ctx["evidence_meta"] = evidence_meta.get(
                    id(raw_evidence), {"quality_k": len(raw_evidence)}
                )
            else:
                ctx = {
                    "text": "",
                    "citations": [],
                    "included_chunk_ids": [],
                    "excluded": [],
                    "tokens_e5": 0,
                    "expansions": [],
                }
        if structured_data is not None:
            data_text = json.dumps(structured_data, ensure_ascii=False, allow_nan=False, sort_keys=True)
            ctx["text"] = (ctx.get("text", "") + "\n\nStructured input:\n" + data_text).strip()
        node_views[active_key()] = (ctx, ctx.get("evidence", []), ctx.get("evidence_meta", {}))
        if not generate:
            return {
                "answer": None,
                "diagnostics": {
                    "bypassed": True,
                    "reason": tr("Generazione disattivata", "Generation disabled"),
                },
            }

        effective_require_sources = (
            True
            if configured.require_sources == "true"
            else (False if configured.require_sources == "false" else has_context_input)
        )

        def _resolve_actual(fallback_to_task: bool = False):
            if generator is not None:
                return generator
            from raglab.providers import resolve_client_config

            try:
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
                return OpenRouterGenerator(resolved)
            except ConfigurationError:
                if fallback_to_task and task_generator is not None:
                    return task_generator
                raise

        if effective_require_sources and not ctx["citations"]:
            answer = Answer(
                text=tr(
                    "Non ho trovato evidenze sufficienti nei documenti selezionati.",
                    "I could not find sufficient evidence in the selected documents.",
                ),
                abstained=True,
            )
            model_called = False
            reason = tr("Astensione locale: nessuna evidenza", "Local abstention: no evidence")
        elif effective_require_sources:
            actual = _resolve_actual(fallback_to_task=False)
            grounded_context = ctx["text"]
            if previous is not None and not isinstance(actual, OpenRouterGenerator):
                grounded_context += (
                    "\n\nPrevious answer (background only; cite the supplied source passages):\n"
                    + previous.text
                )

            def _call_grounded():
                if isinstance(actual, OpenRouterGenerator):
                    res = actual.generate(
                        question_text,
                        grounded_context,
                        ctx["citations"],
                        prompt=configured.prompt or None,
                        temperature=configured.temperature,
                        previous=previous.text if previous is not None else None,
                    )
                else:
                    res = actual.generate(question_text, grounded_context, ctx["citations"])
                return res, res.diagnostics

            result, _ = ledger.call(
                "generation",
                len(grounded_context.encode()) + configured.max_output_tokens + 1500,
                _call_grounded,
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
            model_called = True
            reason = tr("Risposta generata", "Answer generated")
        else:
            actual = _resolve_actual(fallback_to_task=True)
            prev_text = previous.text if previous is not None else None
            est_bytes = (
                len((configured.prompt + question_text + (prev_text or "") + ctx["text"]).encode("utf-8"))
                + configured.max_output_tokens
                + 1500
            )

            def _call_direct():
                if isinstance(actual, OpenRouterGenerator):
                    res = actual.generate_direct(
                        question_text,
                        prompt=configured.prompt,
                        previous=prev_text,
                        context_text=ctx["text"],
                        temperature=configured.temperature,
                    )
                    return res, res.diagnostics
                if hasattr(actual, "complete_json"):
                    base_prompt = (
                        configured.prompt.strip()
                        if configured.prompt and configured.prompt.strip()
                        else "Answer clearly and accurately using the provided inputs."
                    )
                    sys_prompt = base_prompt + '\nReturn JSON {"answer": "..."}.'
                    payload_data = {
                        **({"question": question_text} if question_text else {}),
                        **({"previous_output": prev_text} if prev_text is not None else {}),
                        **({"context": ctx["text"]} if ctx["text"] else {}),
                    }
                    content, diag = actual.complete_json(sys_prompt, payload_data)
                    parsed = json.loads(content)
                    ans_text = (
                        parsed.get("answer")
                        if isinstance(parsed, dict)
                        else None
                    )
                    if not isinstance(ans_text, str) or not ans_text.strip():
                        raise GenerationError("Invalid JSON answer from model", diag)
                    from raglab.generation import GenerationResult

                    res = GenerationResult(
                        answer=Answer(text=ans_text.strip(), abstained=False, citations=()),
                        usage=diag.get("usage") or {},
                        provider_id=diag.get("provider_id"),
                        response_model=diag.get("response_model"),
                        request=diag.get("request", {}),
                        raw_content=content,
                        diagnostics=diag,
                    )
                    return res, diag
                res = actual.generate(question_text or configured.prompt, ctx["text"], ctx["citations"])
                return res, res.diagnostics

            result, _ = ledger.call("generation", est_bytes, _call_direct)
            answer = result.answer
            answer_details[id(answer)] = {
                **result.diagnostics,
                "usage": result.usage or None,
                "provider_id": result.provider_id,
                "response_model": result.response_model,
                "request": result.request,
                "raw_content": result.raw_content,
            }
            model_called = True
            reason = tr("Risposta diretta generata", "Direct answer generated")

        context.clear()
        context.update(ctx)
        return {
            "answer": answer,
            "diagnostics": {
                "question": question_text or None,
                "configuration": configured.model_dump(mode="json"),
                "model_called": model_called,
                "require_sources_effective": effective_require_sources,
                "reason": reason,
            },
        }

    def merge(inputs, params):
        kind = active_node().type
        if kind == "answer_merge":
            selected_port = next((p for p in ("a", "b") if inputs.get(p)), None)
            if selected_port is None:
                selected_port = next((p for p in ("a", "b") if input_view(p)), None)
            if selected_port and input_view(selected_port):
                node_views[active_key()] = input_view(selected_port)
            answer = inputs.get(selected_port) if selected_port else None
            return {
                "answer": answer,
                "diagnostics": {
                    "selected_input": selected_port,
                    "bypassed": bool(not answer and selected_port),
                    "reason": tr("Selezione risposta disponibile", "Selected available answer"),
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
                raise ConfigurationError(
                    tr(
                        "Reranking oltre il limite di documenti o byte del nodo",
                        "Reranking exceeds node document or byte limit",
                    )
                )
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
        for selected in evidence_indexes(
            active_graph(), ledger.node_id, references_for(active_graph()), base
        ):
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
            report.setdefault("decisions", {})["/".join(ledger.node_path)] = out["decision"]
        return out

    def python_node(inputs, params):
        from raglab.graph_values import bound_arguments

        args = bound_arguments(params.get("bindings") or {}, inputs)
        tool = PythonToolDefinition(
            name="graph_transform",
            description="FlowGraph Python transform",
            input_schema={
                "type": "object",
                "properties": {key: True for key in args},
                "required": list(args),
                "additionalProperties": False,
            },
            code=params["code"],
            timeout_seconds=params.get("timeout_seconds", 10),
            max_output_bytes=params.get("max_output_bytes", 65536),
        )
        meta = execute_python_tool_with_meta(tool, args, {})
        result = validate_graph_python_result(params, meta["result"])
        return {"data": result, "diagnostics": {"duration_ms": meta["duration_ms"]}}

    def http_node(inputs, params):
        from raglab.graph_values import bound_arguments, validate_json_output

        tool = resolved_http_tools.get(tuple(ledger.configuration_node_path))
        if not isinstance(tool, dict):
            raise ValueError(
                tool
                or tr(
                    "Configurazione endpoint HTTP non disponibile all'avvio della run",
                    "HTTP endpoint configuration unavailable at run start",
                )
            )
        arguments = bound_arguments(params.get("bindings") or {}, inputs)
        result = call_endpoint(tool, arguments, ledger=ledger)
        data = validate_json_output(
            params.get("output_schema", {"type": "object"}),
            params.get("output_path", ""),
            result,
        )
        return {"data": data, "diagnostics": {"endpoint_id": params["endpoint_id"]}}

    def condition_node(inputs, params):
        value = inputs.get("value")
        if type(value) is not bool:
            raise ValueError("Condition input must be a Boolean")
        route = "true" if value else "false"
        return {
            "true": True if value else None,
            "false": None if value else True,
            "diagnostics": {"selected_route": route, "operation": params.get("operation", "is_true")},
        }

    handlers = {
        "condition": condition_node,
        "repeat": repeat_node,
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
        "python": python_node,
        "http": http_node,
        "router": lambda i, p: decision_node(i, p, router=True),
        "complexity_router": lambda i, p: decision_node(i, p, router=True, complexity=True),
        "decision": lambda i, p: decision_node(i, p),
        **dict.fromkeys(AGENTS, agent),
        "tools": lambda i, p: {
            "tools": [{"kind": "local", **ToolsConfig.model_validate(p).model_dump()}],
            "diagnostics": {
                "reason": tr(
                    "Elenco strumenti pronto; le chiamate avvengono nel nodo agente",
                    "Tool list ready; calls execute in the agent node",
                )
            },
        },
        "mcp_tools": lambda i, p: {
            "tools": [{"kind": "mcp", **MCPToolsConfig.model_validate(p).model_dump()}],
            "diagnostics": {
                "reason": tr(
                    "Riferimento MCP pronto; connessione e chiamate avvengono nell’agente",
                    "MCP reference ready; connection and calls execute in the agent node",
                )
            },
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
            status, report["error"] = (
                "no_result",
                tr(
                    "Il nodo risultato non è stato raggiunto dal ramo attivo.",
                    "Result node was not reached by the active branch.",
                ),
            )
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
    revisions_by_path = {tuple(item["node_path"]): item for item in node_revisions}
    for event in trace:
        config_path = tuple(event["configuration_node_path"])
        revision = revisions_by_path.get(config_path)
        if revision is not None:
            event["node_revision"] = {
                key: revision[key]
                for key in (
                    "definition_id",
                    "revision_id",
                    "name",
                    "config_hash",
                )
            }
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
