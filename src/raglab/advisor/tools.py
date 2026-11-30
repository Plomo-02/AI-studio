"""Role-specific capabilities: backend-enforced allowlists, validated arguments and bounded results."""

from uuid import uuid4

from pydantic import Field

from raglab.advisor.profiling import compact_catalog
from raglab.chunking_service import chunk_job
from raglab.document_parsing import parsing_plan
from raglab.graph_studio import node_catalog
from raglab.graphs import Node, default_graphs
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.models import ChunkConfig, Contract, RetrievalConfig
from raglab.pdf_models import ParseConfig
from raglab.pipeline import Ledger
from raglab.pipeline_models import MemoryConfig
from raglab.service import query


class Empty(Contract):
    pass


class Passage(Contract):
    document_id: str
    start: int = Field(default=0, ge=0)
    length: int = Field(default=1500, ge=1, le=4000)


class NodeInfo(Contract):
    type: str = Field(max_length=80)


class Preview(Contract):
    document_id: str
    config: ChunkConfig


class Parsing(Contract):
    document_id: str
    config: ParseConfig = Field(default_factory=ParseConfig)


class Probe(Contract):
    question: str = Field(min_length=1, max_length=2000)
    config: RetrievalConfig = Field(default_factory=RetrievalConfig)


class GraphProbe(Contract):
    question: str = Field(min_length=1, max_length=2000)
    config: GraphRetrievalConfig


class Pilot(Contract):
    config: BuildConfig


class MemoryProbe(Contract):
    config: MemoryConfig
    turns: list[dict[str, str]] = Field(min_length=1, max_length=8)
    question: str = Field(min_length=1, max_length=2000)
    expected_strings: list[str] = Field(default_factory=list, max_length=10)


TOOLS = {
    "project_summary": (Empty, "Obiettivi richiesti e riepilogo della pipeline"),
    "profile_corpus": (Empty, "Profilo documentale osservato e campione con intervalli fonte"),
    "read_passage": (Passage, "Leggi un passaggio del corpus selezionato, massimo 4000 caratteri"),
    "describe_node": (NodeInfo, "Contratto reale di un tipo di nodo disponibile"),
    "inspect_graph": (Empty, "Grafo corrente e regole effettive del motore"),
    "list_resources": (Empty, "Indici, vettori e knowledge graph effettivamente presenti"),
    "chunking_report": (Empty, "Report chunking della stessa versione del profilo"),
    "preview_chunking": (Preview, "Anteprima reale su un documento, senza attivare un indice"),
    "inspect_parsing": (Parsing, "Piano sul file originale: testo, immagini, tabelle e indizi OCR"),
    "retrieval_probe": (Probe, "Ricerca di prova classica, con fonti, senza generazione"),
    "inspect_knowledge": (Empty, "Entita, relazioni e provenienza dei grafi disponibili"),
    "graph_probe": (GraphProbe, "Interroga un knowledge graph disponibile senza generare una risposta"),
    "graph_pilot": (Pilot, "Costruzione sperimentale limitata, se la preparazione risorse e abilitata"),
    "list_tool_definitions": (Empty, "Definizioni pubbliche dei tool configurati, senza invocarli"),
    "memory_policies": (Empty, "Strategie di memoria supportate e relativi parametri"),
    "memory_probe": (MemoryProbe, "Prova funzionale di memoria su turni sintetici in una sessione isolata"),
    "describe_knowledge_schemas": (
        Empty,
        "Schemi completi, default e condizioni di costruzione, retrieval e planner GraphRAG; sola lettura",
    ),
}
ALLOW = {
    "analyst": {"project_summary"},
    "coordinator": {"project_summary", "list_resources"},
    "documents": {"profile_corpus", "read_passage", "inspect_parsing"},
    "chunking": {"profile_corpus", "read_passage", "preview_chunking"},
    "graph_rag": {
        "describe_node",
        "list_resources",
        "describe_knowledge_schemas",
        "profile_corpus",
        "chunking_report",
        "read_passage",
        "inspect_knowledge",
        "graph_probe",
        "graph_pilot",
    },
    "classic_rag": {
        "describe_node",
        "profile_corpus",
        "chunking_report",
        "read_passage",
        "list_resources",
        "retrieval_probe",
    },
    "rag_supervisor": {"list_resources", "chunking_report"},
    "query": {"describe_node", "retrieval_probe", "inspect_graph"},
    "context": {"describe_node", "retrieval_probe", "inspect_graph"},
    "architecture": {"describe_node", "inspect_graph", "list_tool_definitions"},
    "prompt": {"describe_node", "inspect_graph"},
    "tools": {"list_tool_definitions", "inspect_graph"},
    "memory": {"memory_policies", "memory_probe", "inspect_graph"},
    "assembler": {"describe_node", "inspect_graph", "list_resources", "list_tool_definitions"},
    "critic": {
        "describe_node",
        "inspect_graph",
        "list_resources",
        "read_passage",
        "describe_knowledge_schemas",
        "chunking_report",
    },
    "verifier": {"describe_node", "inspect_graph", "list_resources"},
}
NODE_DOMAINS = {
    "graph_rag": {"graph_retrieve", "graph_agent", "index_ref"},
    "classic_rag": {"retrieve", "index_ref"},
    "query": {"query", "rewrite", "multi_query", "hyde"},
    "context": {"context", "rerank", "mmr", "evidence_merge"},
    "prompt": {"generate", "agent", "react_agent", "self_rag", "reflection_agent", "agent_loop"},
    "architecture": {
        "agent",
        "react_agent",
        "self_rag",
        "reflection_agent",
        "agent_loop",
        "graph_agent",
        "router",
        "complexity_router",
        "decision",
        "answer_merge",
    },
}


DESIGN_READ_TOOLS = {
    "project_summary",
    "profile_corpus",
    "read_passage",
    "describe_node",
    "list_resources",
    "chunking_report",
    "inspect_knowledge",
    "describe_knowledge_schemas",
    "memory_policies",
    "list_tool_definitions",
}


def definitions(role, mode=None):
    return [
        {"name": name, "description": TOOLS[name][1], "arguments": TOOLS[name][0].model_json_schema()}
        for name in sorted(ALLOW[role])
        if mode != "design" or name in DESIGN_READ_TOOLS
    ]


def document(context, identifier):
    value = next((d for d in context.index.documents if d.id == identifier), None)
    if value is None:
        raise ValueError("Documento non presente nel corpus della consulenza")
    return value


def execute(context, role, name, arguments, state):
    if name not in ALLOW.get(role, set()):
        raise ValueError("Tool non consentito per questo ruolo")
    if context.body.mode == "design" and name not in DESIGN_READ_TOOLS:
        raise ValueError("Il progetto teorico ammette solo consultazione: prove e preparazioni vietate")
    args = TOOLS[name][0].model_validate(arguments)
    context.repo.reserve(context.identifier, tools=1)
    context.repo.event(context.identifier, "tool_started", role=role, tool=name)
    if name == "describe_knowledge_schemas":
        from raglab.advisor.specifications import knowledge_contracts

        return knowledge_contracts()
    if name == "project_summary":
        return {
            "goal": context.body.goal,
            "constraints": context.body.constraints,
            "mode": context.body.mode,
            "documents": len(context.index.documents),
            **(
                {"node_types": [n.type for n in context.baseline.nodes]}
                if context.body.mode != "design"
                else {}
            ),
        }
    if name == "profile_corpus":
        return state["profile"]
    if name == "inspect_graph":
        return state["assessment"]
    if name == "list_resources":
        from raglab.knowledge.vectors import descriptor_for
        from raglab.pipeline import dense_descriptor

        def readiness(action):
            try:
                descriptor = action()
                return {"ready": True, "configuration_hash": descriptor.get("config_hash")}
            except ValueError as error:
                return {"ready": False, "reason": str(error)}

        graphs = context.store.list_knowledge_graphs(context.index.id)[:10]
        for entry in graphs:
            knowledge = context.store.load_knowledge_graph(entry["id"], index_id=context.index.id)
            entry["vectors"] = readiness(
                lambda knowledge=knowledge: descriptor_for(knowledge, context.store, context.embedding_config)
            )
        return {
            "index_id": context.index.id,
            "indexes": context.store.list_indexes()[:20],
            "knowledge_graphs": graphs,
            "embedding": context.embedding_config.model_dump(mode="json"),
            "index_vectors": readiness(
                lambda: dense_descriptor(context.index, context.store, context.embedding_config)
            ),
            "scope": "KG limitati all'indice selezionato; prontezza vettori verificata senza inferenza",
        }
    if name == "read_passage":
        doc = document(context, args.document_id)
        end = min(len(doc.text), args.start + args.length)
        if args.start >= end:
            raise ValueError("Intervallo fuori dal documento")
        return {
            "document_id": doc.id,
            "name": doc.name,
            "start": args.start,
            "end": end,
            "text": doc.text[args.start : end],
            "ref": f"{doc.id}:{args.start}:{end}",
        }
    if name == "describe_node":
        if role in NODE_DOMAINS and args.type not in NODE_DOMAINS[role]:
            raise ValueError("Nodo fuori dalla competenza assegnata")
        node = next((n for n in node_catalog() if n["type"] == args.type), None)
        if node is None:
            raise ValueError("Nodo non disponibile")
        if args.type == "generate":
            from raglab.generation import grounded_generation_contract

            return {**node, "runtime_behaviour": grounded_generation_contract()}
        return node
    if name == "chunking_report":
        report = state.get("reports", {}).get("chunking")
        if not report or report["profile_hash"] != state["profile"]["hash"]:
            raise ValueError("Report chunking assente o non allineato al profilo")
        return report
    if name == "preview_chunking":
        doc = document(context, args.document_id)
        from raglab.embeddings import OpenRouterEmbedder
        from raglab.pipeline import TrackedEmbedder

        ledger = Ledger(
            context.store,
            context.identifier + "-preview-" + uuid4().hex[:8],
            context.body.max_query_calls,
            context.body.max_query_tokens,
        )
        ledger.begin("preview")
        embedder = TrackedEmbedder(context.embedder or OpenRouterEmbedder(context.embedding_config), ledger)
        index, _ = chunk_job(
            context.index,
            args.config,
            context.counter,
            context.store,
            preview=True,
            document_name=doc.name,
            embedder=embedder,
            budget={"max_calls": context.body.max_query_calls, "max_tokens": context.body.max_query_tokens},
        )
        return {
            "document_id": doc.id,
            "config": args.config.model_dump(),
            "chunks": len(index.chunks),
            "previews": [
                {
                    "text": c.text[:800],
                    "source": c.source.model_dump(),
                    "tokens": c.token_count,
                    "parent_id": c.parent_id,
                }
                for c in index.chunks[:6]
            ],
            "activated": False,
        }
    if name == "inspect_parsing":
        doc = document(context, args.document_id)
        return parsing_plan(
            doc.name,
            context.store.read_bytes(doc.raw_hash),
            args.config,
            context.store,
            attachments=doc.parse_report.get("attachments", {}),
        )
    if name in {"retrieval_probe", "graph_probe"}:
        retrieval = args.config
        if name == "graph_probe":
            # Context accepts the shared retrieval fields, not GraphRAG traversal parameters.
            retrieval = RetrievalConfig.model_validate(
                {
                    **{
                        k: v for k, v in args.config.model_dump().items() if k in RetrievalConfig.model_fields
                    },
                    "mode": "bm25",
                }
            )
        graph = default_graphs(context.index.chunk_config, retrieval)[1]
        if name == "graph_probe":
            context.store.load_knowledge_graph(args.config.knowledge_graph_id, index_id=context.index.id)
            graph = graph.model_copy(
                update={
                    "nodes": tuple(
                        Node(id=n.id, type="graph_retrieve", parameters=args.config.model_dump())
                        if n.type == "retrieve"
                        else n
                        for n in graph.nodes
                    )
                }
            )
        result = query(
            args.question,
            context.index,
            context.store,
            context.counter,
            RetrievalConfig(),
            graph=graph,
            generate=False,
            task_generator=context.task_generator,
            embedder=context.embedder,
            max_api_calls=context.body.max_query_calls,
            max_estimated_tokens=context.body.max_query_tokens,
        )
        return {
            "status": result["status"],
            "run_id": result["run_id"],
            "hits": [
                {"source": h["chunk"]["source"], "text": h["chunk"]["text"][:800], "score": h["score"]}
                for h in result.get("retrieved", [])[:8]
            ],
            "context_tokens": result.get("context_tokens_e5"),
            "duration_ms": result["duration_ms"],
        }
    if name == "inspect_knowledge":
        values = []
        for entry in context.store.list_knowledge_graphs(context.index.id)[:3]:
            graph = context.store.load_knowledge_graph(entry["id"], index_id=context.index.id)
            values.append(
                {
                    "id": graph.id,
                    "nodes": len(graph.nodes),
                    "edges": len(graph.edges),
                    "communities": len(graph.communities),
                    "config": graph.config.model_dump(),
                    "sample_nodes": [n.model_dump(mode="json") for n in graph.nodes[:5]],
                }
            )
        return {"graphs": values}
    if name == "graph_pilot":
        from raglab.advisor.compiler import materialize

        config = args.config.model_copy(
            update={"max_chunks": min(args.config.max_chunks or 8, 8), "max_nodes": 500, "max_edges": 2000}
        )
        candidate = {
            "id": "pilot",
            "name": "Prova GraphRAG",
            "rationale": ["Analisi campione"],
            "graph": context.baseline.model_dump(mode="json"),
            "resources": [{"key": "pilot", "kind": "knowledge", "knowledge": config.model_dump()}],
        }
        _, resources, _ = materialize(candidate, context, prepare=context.body.prepare_resources)
        graph = context.store.load_knowledge_graph(resources["pilot"]["id"])
        return {
            "id": graph.id,
            "nodes": len(graph.nodes),
            "edges": len(graph.edges),
            "sample_chunks": len(graph.chunk_ids),
            "full_corpus_chunks": len(context.index.chunks),
            "quality_measured": False,
            "activated": False,
        }
    if name == "list_tool_definitions":
        from raglab.agent_tools import _directory, connection
        from raglab.endpoint_tools import list_endpoints

        return {
            "builtin": ["search", "read_document", "calculator"],
            "endpoints": [
                {k: v for k, v in t.items() if k in {"id", "name", "description", "parameters"}}
                for t in list_endpoints(context.store)
            ],
            "mcp": [
                {
                    k: v
                    for k, v in connection(context.store, p.stem).items()
                    if k in {"id", "name", "provider", "authorized"}
                }
                for p in _directory(context.store).glob("*.json")
            ],
        }
    if name == "memory_policies":
        return {
            "schema": MemoryConfig.model_json_schema(),
            "scope": "conversazioni per indice, override per nodo; profili globali non implementati",
        }
    if name == "memory_probe":
        from raglab.memory import build_memory
        from raglab.storage import Store

        sandbox = Store(context.store.root / "advisor-sandboxes" / context.identifier / uuid4().hex)
        session = sandbox.create_conversation(
            context.index.id, "Prova memoria isolata", args.config.model_dump()
        )
        for turn in args.turns:
            if set(turn) - {"question", "answer"} or len(str(turn)) > 4000:
                raise ValueError("Turno di prova non valido")
            sandbox.append_conversation_turn(
                session["id"],
                session["revision"],
                {
                    "run_id": uuid4().hex,
                    "question": turn.get("question", ""),
                    "answer": {"text": turn.get("answer", ""), "abstained": False},
                    "status": "completed",
                },
            )
            session = sandbox.load_conversation(session["id"])
        ledger = Ledger(sandbox, uuid4().hex, context.body.max_query_calls, context.body.max_query_tokens)
        ledger.begin("memory_probe")
        memory = build_memory(
            args.question,
            session,
            args.config,
            sandbox,
            context.counter,
            ledger,
            embedder=context.embedder,
            generator=context.task_generator,
        )
        text = str(memory["entries"])
        return {
            "entries": memory["entries"],
            "tokens": memory["tokens_e5"],
            "expected_strings_present": {s: s in text for s in args.expected_strings},
            "synthetic_self_test": True,
            "quality_measured_on_golden": False,
            "real_conversations_modified": False,
        }
    raise ValueError("Tool non implementato")


def catalog_for_role(role):
    values = compact_catalog()
    if role in NODE_DOMAINS:
        values = [n for n in values if n["type"] in NODE_DOMAINS[role]]
    elif role not in {"assembler", "critic", "verifier", "architecture"}:
        return []
    return values
