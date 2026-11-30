"""Deterministic resource preparation and exact compilation of a verified DesignBundle."""

from copy import deepcopy

from raglab.advisor.models import Candidate
from raglab.agent_tools import connection
from raglab.chunking_service import chunk_job, make_snapshot
from raglab.document_parsing import parse_document
from raglab.embeddings import OpenRouterEmbedder, prepare_vectors
from raglab.endpoint_tools import endpoint
from raglab.graph_studio import execution_plan
from raglab.graphs import Graph, default_graphs
from raglab.knowledge.building import build_knowledge
from raglab.models import RetrievalConfig, digest
from raglab.pipeline import Ledger, TrackedEmbedder


def verify_snapshot(snapshot, body, store):
    index = store.load_index(body.index_id)
    if digest([d.model_dump(mode="json") for d in index.documents]) != snapshot["documents_hash"]:
        raise ValueError("Documenti modificati: avvia una nuova consulenza")
    from raglab.advisor.profiling import catalog_fingerprint_matches

    if not catalog_fingerprint_matches(snapshot["catalog_hash"]):
        raise ValueError("Catalogo modificato: avvia una nuova consulenza")
    if body.dataset_id:
        from raglab.datasets import load

        if digest(load(store, body.dataset_id)) != snapshot["dataset_hash"]:
            raise ValueError("Golden dataset modificato: avvia una nuova consulenza")


def inspect_candidate(candidate, base, store):
    candidate = Candidate.model_validate(candidate)
    if candidate.specialist_decisions:
        verify_specialist_preservation(candidate)
    graph = candidate.graph.normalized()
    if graph.kind != "query":
        raise ValueError("Il consulente produce grafi query di AI Studio")
    graph.validate_graph()
    keys = {"base"}
    resources = {}
    for resource in candidate.resources:
        if resource.key in keys:
            raise ValueError("Risorsa duplicata: " + resource.key)
        if resource.source not in keys:
            # All external IDs must be resolved in this account, never arbitrary paths or URLs.
            store.load_index(resource.source)
        elif resource.source != "base" and resources[resource.source] != "index":
            raise ValueError("La sorgente di una risorsa deve essere un indice")
        if resource.kind == "index" and not (resource.chunking or resource.parsing):
            raise ValueError("Una nuova versione indice richiede chunking o parsing")
        if resource.kind == "knowledge" and resource.knowledge is None:
            raise ValueError("Manca la configurazione di costruzione GraphRAG")
        keys.add(resource.key)
        resources[resource.key] = resource.kind
    nodes = {n.id: n for n in graph.nodes}
    for identifier, resource_key in candidate.bindings.items():
        node = nodes.get(identifier)
        if node is None or resource_key not in keys:
            raise ValueError("Binding a nodo o risorsa sconosciuti")
        expected = {"index_ref": "index", "graph_retrieve": "knowledge"}.get(node.type)
        if ("index" if resource_key == "base" else resources[resource_key]) != expected:
            raise ValueError("Tipo di binding incompatibile con il nodo")
    for node in graph.nodes:
        params = node.parameters
        if node.type == "index_ref" and node.id not in candidate.bindings:
            store.load_index(params.get("index_id") or base.id)
        if node.type == "graph_retrieve":
            if params.get("knowledge_graph_id"):
                store.load_knowledge_graph(params["knowledge_graph_id"])
            elif node.id not in candidate.bindings:
                raise ValueError(
                    f"{node.id}: specifica un knowledge_graph_id o un binding knowledge esplicito"
                )
        if node.type == "mcp_tools":
            if not params.get("connection_id"):
                raise ValueError("Seleziona una connessione MCP disponibile")
            connection(store, params["connection_id"])
        if node.type == "tools":
            for tool in params.get("custom_tools", []):
                endpoint(store, tool)
    return {
        "structural": True,
        "pending_resources": [r.key for r in candidate.resources],
        "capability_gaps": candidate.capability_gaps,
        "resources_ready": not candidate.resources,
        "graph_hash": graph.semantic_hash(),
    }


def materialize(candidate, context, *, prepare=False):
    """No model chooses or changes any parameter here. Returns graph and actual resource bindings."""
    candidate = Candidate.model_validate(candidate)
    inspect_candidate(candidate, context.index, context.store)
    if candidate.capability_gaps:
        raise ValueError("Capacita mancanti: " + "; ".join(candidate.capability_gaps))
    if candidate.resources and not prepare:
        raise ValueError("Preparazione delle risorse non abilitata")
    if candidate.resources:
        # Legacy workspaces infer the active index from the latest row. Freeze that selection
        # before adding experimental snapshots; preparation must not change the active corpus.
        previous_active = context.store.load_index().id
        with context.store.connection() as db:
            db.execute("INSERT OR IGNORE INTO settings VALUES ('active_index',?)", (previous_active,))
    resolved = {"base": {"kind": "index", "id": context.index.id}}
    for resource in candidate.resources:
        context.check()
        source_id = resolved.get(resource.source, {}).get("id", resource.source)
        source = context.store.load_index(source_id)
        key = [
            "resource",
            resource.model_dump(mode="json"),
            source.id,
            context.embedding_config.semantic_hash(),
        ]

        def perform(resource=resource, source=source):
            ledger = Ledger(
                context.store,
                context.identifier + "-" + resource.key,
                context.body.max_api_calls,
                context.body.max_estimated_tokens,
            )
            ledger.begin(resource.key)
            embedder = TrackedEmbedder(
                context.embedder or OpenRouterEmbedder(context.embedding_config), ledger
            )
            if resource.kind == "index":
                config = resource.chunking or source.chunk_config
                if resource.parsing:
                    docs = [
                        parse_document(
                            d.name,
                            context.store.read_bytes(d.raw_hash),
                            resource.parsing,
                            context.store,
                            ledger,
                            parser=context.parser,
                            attachments=d.parse_report.get("attachments", {}),
                        )
                        for d in source.documents
                    ]
                    from raglab.chunking import chunk_document
                    from raglab.semantic_chunking import prepare_semantics

                    budget = {
                        "max_calls": context.body.max_api_calls,
                        "max_tokens": context.body.max_estimated_tokens,
                    }
                    if config.strategy == "semantic":
                        prepare_semantics(
                            docs,
                            config,
                            context.counter,
                            context.store,
                            embedder,
                            audit={"calls": [], "evidence": []},
                            budget=budget,
                        )
                    chunks = [
                        c
                        for d in docs
                        for c in chunk_document(
                            d,
                            config,
                            context.counter,
                            store=context.store,
                            embedder=embedder,
                            audit={"calls": [], "evidence": []},
                            budget=budget,
                        )
                    ]
                    ingestion, _ = default_graphs(config, RetrievalConfig())
                    index = make_snapshot(
                        docs,
                        chunks,
                        config,
                        context.counter,
                        context.store,
                        ingestion,
                        {"evidence": []},
                        embedder,
                    )
                else:
                    index, _ = chunk_job(
                        source,
                        config,
                        context.counter,
                        context.store,
                        embedder=embedder,
                        budget={
                            "max_calls": context.body.max_api_calls,
                            "max_tokens": context.body.max_estimated_tokens,
                        },
                    )
                return {"kind": "index", "id": index.id}
            if resource.kind == "dense":
                prepare_vectors(source, context.store, embedder)
                return {"kind": "dense", "id": source.id}
            job_id = digest([context.identifier, resource.model_dump(mode="json"), source.id])[:32]
            context.store.save_knowledge_job(
                {
                    "job_id": job_id,
                    "status": "pending",
                    "phase": "pending",
                    "created_at": "advisor",
                    "ledger": {"calls": []},
                }
            )
            _, report = build_knowledge(
                source,
                resource.knowledge,
                context.store,
                job_id=job_id,
                generator=context.task_generator,
                activate=False,
                max_calls=context.body.max_api_calls,
                max_tokens=context.body.max_estimated_tokens,
            )
            if report["status"] != "completed":
                raise ValueError(report.get("error") or "Preparazione GraphRAG incompleta")
            graph_id = report.get("graph_id") or report.get("knowledge_graph_id")
            if not graph_id:
                raise ValueError("Costruzione GraphRAG senza identificativo")
            return {"kind": "knowledge", "id": graph_id}

        resolved[resource.key] = context.repo.operation(context.identifier, key, perform)
        if candidate.specialist_decisions and resource.kind == "index":
            # Also check cached preparation results, before downstream KG construction.
            prepared = context.store.load_index(resolved[resource.key]["id"])
            if prepared.chunk_config != (resource.chunking or source.chunk_config):
                raise ValueError("Indice preparato con chunking diverso dalla decisione dello specialista")
            if resource.parsing and any(
                d.format == "pdf" and d.parse_report.get("config") != resource.parsing.model_dump(mode="json")
                for d in prepared.documents
            ):
                raise ValueError("Indice preparato con parsing diverso dalla decisione dello specialista")
        context.repo.event(
            context.identifier, "resource_prepared", resource=resource.key, result=resolved[resource.key]
        )
    raw = deepcopy(candidate.graph.model_dump(mode="json"))
    for node in raw["nodes"]:
        if node["type"] == "index_ref" and not node["parameters"].get("index_id"):
            node["parameters"]["index_id"] = context.index.id
        if node["id"] in candidate.bindings:
            resource = resolved[candidate.bindings[node["id"]]]
            field = "index_id" if node["type"] == "index_ref" else "knowledge_graph_id"
            node["parameters"][field] = resource["id"]
    graph = Graph.model_validate(raw).normalized()
    graph.validate_graph()
    if candidate.specialist_decisions:
        verify_specialist_preservation(candidate, graph=graph, resolved=resolved)
    planned = execution_plan(
        graph,
        context.index,
        context.store,
        embedding_config=context.embedding_config,
        generate=False,
        max_api_calls=context.body.max_query_calls,
        task_generator=context.task_generator,
    )
    return graph, resolved, planned


def save_verified(candidate, context, snapshot):
    verify_snapshot(snapshot, context.body, context.store)
    if snapshot.get("embedding_hash") != context.embedding_config.semantic_hash():
        raise ValueError("Configurazione embedding modificata: avvia una nuova consulenza")
    graph, resources, plan = materialize(candidate, context, prepare=context.body.prepare_resources)
    if plan.get("can_run") is False:
        raise ValueError("Risorse del grafo non pronte: " + "; ".join(plan.get("warnings", [])))
    # A stable layout is derived from the execution order, never by a model.
    order = graph.validate_graph()
    layout = {identifier: {"x": i * 330, "y": (i % 2) * 60} for i, identifier in enumerate(order)}
    graph = graph.model_copy(update={"layout": layout})
    key = [
        "save_draft",
        graph.semantic_hash(),
        candidate["name"] if isinstance(candidate, dict) else candidate.name,
    ]
    name = candidate["name"] if isinstance(candidate, dict) else candidate.name
    saved = context.repo.operation(
        context.identifier, key, lambda: context.store.save_graph(name, graph.model_dump(mode="json"))
    )
    actual = context.store.load_graph(saved["id"])
    loaded = Graph.model_validate(actual["graph"])
    if loaded.model_dump(mode="json") != graph.model_dump(mode="json"):
        raise ValueError("La bozza riletta non coincide con la specifica compilata")
    from raglab.advisor.benchmarks import benchmark_allowed

    functional = {"status": "not_run_external_tools", "quality_measured": False}
    if benchmark_allowed(graph):
        from raglab.service import query

        probe_question = "Quali argomenti sono presenti nei documenti?"
        if context.body.dataset_id:
            from raglab.datasets import load

            dataset = load(context.store, context.body.dataset_id, context.index)
            probe_question = next(
                (q["question"] for q in dataset["questions"] if q["split"] == "dev" and q["answerable"]),
                probe_question,
            )

        def probe():
            result = query(
                probe_question,
                context.index,
                context.store,
                context.counter,
                RetrievalConfig(),
                graph=graph,
                generate=False,
                generator=context.generator,
                task_generator=context.task_generator,
                embedder=context.embedder,
                reranker=context.reranker,
                max_api_calls=context.body.max_query_calls,
                max_estimated_tokens=context.body.max_query_tokens,
            )
            if result["status"] not in {"completed", "retrieval_only"}:
                raise ValueError(result.get("error") or "Prova funzionale non superata")
            return {"status": "passed", "run_id": result["run_id"], "quality_measured": False}

        functional = context.repo.operation(
            context.identifier, ["functional", graph.semantic_hash(), probe_question], probe
        )
    return {
        "id": saved["id"],
        "name": name,
        "graph": graph.model_dump(mode="json"),
        "resources": resources,
        "plan": plan,
        "post_validation": "passed",
        "functional_check": functional,
    }


def compilation_structure(decisions):
    """Canonical execution graph and preparation dependencies for the selected contracts."""
    from raglab.advisor.specifications import GraphRAGSpecification
    from raglab.graph_studio import template_graph
    from raglab.models import ChunkConfig

    if decisions.schema_version != 2 or decisions.index is None:
        raise ValueError("Prova storica parziale: ricompila da una ricetta v2 revisionata")
    graph_mode = isinstance(decisions.retrieval, GraphRAGSpecification)
    spec = decisions.retrieval
    template = "agent_graphrag" if graph_mode and spec.planner else "graphrag" if graph_mode else "baseline"
    raw = template_graph(ChunkConfig(), template).model_dump(mode="json")
    parameters = {
        "index": {"index_id": decisions.base_index_id},
        "retrieve": (spec.retrieval if graph_mode else spec.config).model_dump(mode="json"),
        "context": decisions.context.config.model_dump(mode="json"),
        "generate": decisions.generation.config.model_dump(mode="json"),
    }
    if graph_mode and spec.planner:
        parameters["graph_agent"] = spec.planner.model_dump(mode="json")
    for node in raw["nodes"]:
        if node["id"] in parameters:
            node["parameters"] = parameters[node["id"]]
    if decisions.query:
        raw["nodes"].append(
            {
                "id": "multi_query",
                "type": "multi_query",
                "parameters": decisions.query.config.model_dump(mode="json"),
            }
        )
        # Generation keeps the original question; retrieval receives every search variant.
        destination = "graph_agent" if graph_mode and spec.planner else "retrieve"
        for edge in raw["edges"]:
            if edge["source"] == "query" and edge["target"] == destination:
                edge["source"] = "multi_query"
        raw["edges"].append(
            {
                "source": "query",
                "source_port": "query",
                "target": "multi_query",
                "target_port": "query",
            }
        )
    resources, bindings = [], {"index": "base"}
    index = decisions.index
    if index.selection.mode == "rebuild":
        resources.append(
            {
                "key": "prepared_index",
                "kind": "index",
                "source": "base",
                "chunking": index.chunking.model_dump(mode="json") if index.chunking else None,
                "parsing": index.parsing.model_dump(mode="json") if index.parsing else None,
            }
        )
        bindings["index"] = "prepared_index"
    if graph_mode and spec.build:
        resources.append(
            {
                "key": "knowledge",
                "kind": "knowledge",
                "source": bindings["index"],
                "knowledge": spec.build.model_dump(mode="json"),
            }
        )
        bindings["retrieve"] = "knowledge"
    return Graph.model_validate(raw), resources, bindings


def verify_specialist_preservation(candidate, *, graph=None, resolved=None):
    """Prove typed recipe preservation, not semantic equivalence of arbitrary design prose."""
    from raglab.advisor.models import Resource

    candidate = Candidate.model_validate(candidate)
    decisions = candidate.specialist_decisions
    if decisions is None:
        return {"status": "not_available", "reason": "Candidato precedente senza specifiche tipizzate"}
    topology, resources, bindings = compilation_structure(decisions)
    expected_resources = [Resource.model_validate(r) for r in resources]
    if candidate.resources != expected_resources or candidate.bindings != bindings:
        raise ValueError("Risorse, dipendenze o binding alterati rispetto alle scelte degli specialisti")
    expected = {n.id: (n.type, deepcopy(n.parameters)) for n in topology.nodes}
    if resolved is not None:
        for identifier, key in bindings.items():
            value = resolved.get(key, {})
            kind = "index" if identifier == "index" else "knowledge"
            if value.get("kind") != kind or not value.get("id"):
                raise ValueError(f"Risorsa risolta mancante o incompatibile: {key}")
            expected[identifier][1]["index_id" if kind == "index" else "knowledge_graph_id"] = value["id"]
        if resolved["base"]["id"] != decisions.base_index_id:
            raise ValueError("Indice base alterato durante la preparazione")
    graph = graph or candidate.graph
    nodes = {n.id: n for n in graph.nodes}
    if set(nodes) != set(expected):
        raise ValueError("Topologia alterata rispetto al template compilato")
    checked = []
    for identifier, (kind, parameters) in expected.items():
        node = nodes[identifier]
        if node.type != kind or node.parameters != parameters:
            raise ValueError(f"Scelte dello specialista perse o alterate nel nodo {identifier}")
        checked.append({"node": identifier, "fields": len(parameters), "hash": digest(parameters)})
    if graph.result_node != topology.result_node or sorted(
        e.model_dump_json() for e in graph.edges
    ) != sorted(e.model_dump_json() for e in topology.edges):
        raise ValueError("Collegamenti o risultato alterati rispetto al template compilato")
    graph.validate_graph()
    return {
        "status": "passed",
        "scope": "typed_execution_recipe_v2",
        "nodes": checked,
        "topology": "passed",
        "index_build": "passed" if decisions.index.selection.mode == "rebuild" else "not_requested",
        "knowledge_build": "passed" if "retrieve" in bindings else "not_requested",
        "quality_measured": False,
    }


def compile_pipeline_design(design, reports, context, profile_hash):
    """Pure translation: no resource creation, inference, query, draft or activation."""
    from raglab.advisor.design import PipelineDesign
    from raglab.advisor.specifications import CompilationDecisions, recipe_specifications

    approved_hash = digest(design if isinstance(design, dict) else design.model_dump(mode="json"))
    design = PipelineDesign.model_validate(design)
    specs = recipe_specifications(design, reports, profile_hash)
    recipe = design.flowgraph_recipe
    owners = ["graph_rag" if recipe.template != "baseline" else "classic_rag", "context", "prompt"]
    if recipe.query_spec:
        owners.append("query")
    if recipe.index_selection.chunking_candidate is not None:
        owners.append("chunking")
    if recipe.index_selection.parsing_candidate is not None:
        owners.append("documents")
    decisions = CompilationDecisions.model_validate(
        {
            **specs,
            "schema_version": 2,
            "profile_hash": profile_hash,
            "base_index_id": context.index.id,
            "report_hashes": {role: reports[role]["hash"] for role in owners},
        }
    )
    graph, resources, bindings = compilation_structure(decisions)
    candidate = Candidate.model_validate(
        {
            "id": "compiled",
            "name": design.title[:100],
            "rationale": [design.summary[:1500]],
            "requirements_coverage": [r.requirement for r in design.requirements_coverage],
            "graph": graph.model_dump(mode="json"),
            "resources": resources,
            "bindings": bindings,
            "specialist_decisions": decisions.model_dump(mode="json"),
        }
    )
    proof = verify_specialist_preservation(candidate)
    validation = inspect_candidate(candidate, context.index, context.store)
    # Plan against explicit resources only. Never resolve a null KG ID to the active KG.
    plan = {"can_run": False, "warnings": ["Preparazione delle risorse richiesta"]}
    if not resources:
        plan = execution_plan(
            candidate.graph,
            context.index,
            context.store,
            embedding_config=context.embedding_config,
            generate=True,
            max_api_calls=context.body.max_query_calls,
            task_generator=context.task_generator,
        )
    validation.update(
        resources_ready=not resources and plan.get("can_run", False),
        can_run=plan.get("can_run", False),
    )
    return {
        "schema_version": 2,
        "design_hash": approved_hash,
        "candidate": candidate.model_dump(mode="json"),
        "preservation": proof,
        "validation": validation,
        "plan": plan,
        "quality_measured": False,
        "coverage": [m.model_dump(mode="json") for m in recipe.component_mapping],
    }
