from __future__ import annotations

import time
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from raglab.chunking import TokenCounter, chunk_document
from raglab.engine import execute_graph
from raglab.generation import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    ConfigurationError,
    GenerationError,
    Generator,
    OpenRouterGenerator,
)
from raglab.graph_revisions import GraphDependencies
from raglab.graphs import Graph, default_graphs
from raglab.i18n import tr
from raglab.models import (
    Answer,
    ChunkConfig,
    Citation,
    Hit,
    IndexSnapshot,
    RetrievalConfig,
    digest,
)
from raglab.observability import traced
from raglab.parsing import parse_file
from raglab.pipeline_models import ContextConfig
from raglab.preparation import E5_REVISION, load_manifest
from raglab.progress import ExecutionCancelledError
from raglab.reporting import export_html
from raglab.retrieval import retrieve
from raglab.storage import Store, write_json


def load_counter(tokenizer_dir: Path, revision: str = E5_REVISION) -> TokenCounter:
    import json

    manifest_path = tokenizer_dir / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("Manifesto tokenizer mancante: eseguire raglab prepare")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    counter = TokenCounter(tokenizer_dir / "tokenizer.json")
    if manifest["sha256"] != counter.file_hash or manifest["revision"] != revision:
        raise ValueError("Tokenizer non corrispondente alla revisione/hash richiesti")
    return counter


def build_context(
    hits: list[Hit],
    index: IndexSnapshot | None,
    counter: TokenCounter,
    budget: int,
    *,
    evidence_top_k: int | None = None,
) -> dict:
    if index is None:
        return {
            "text": "",
            "citations": [],
            "included_chunk_ids": [],
            "excluded": [{"chunk_id": hit.chunk.id, "reason": "missing_index"} for hit in hits],
            "tokens_e5": 0,
            "expansions": [],
        }
    documents = {d.id: d for d in index.documents}
    text, citations, included, excluded, expansions = "", [], [], [], []
    ranges: dict[str, list[tuple[int, int]]] = {}
    for hit in hits:
        chunk = hit.chunk
        if evidence_top_k is not None and len(citations) >= evidence_top_k:
            excluded.append({"chunk_id": chunk.id, "reason": "context_top_k"})
            continue
        source = chunk.context_source or chunk.source
        covered = ranges.setdefault(source.document_id, [])
        if any(start <= source.start and end >= source.end for start, end in covered):
            excluded.append({"chunk_id": chunk.id, "reason": "duplicate_range"})
            continue
        label = f"S{len(citations) + 1}"
        document = documents[source.document_id]
        content = document.text[source.start : source.end]
        origin = ""
        if chunk.metadata.get("evidence_type", "").startswith("model_"):
            origin = (
                f"Contenuto derivato da {chunk.metadata['evidence_type']} tramite "
                f"{chunk.metadata.get('model', 'modello')}; verificabile sull'originale.\n"
            )
        section = f"[{label}] {document.name}\n{origin}{content}\n\n"
        fallback = False
        if counter.count(text + section) > budget and chunk.context_source:
            source = chunk.source
            section = f"[{label}] {document.name}\n{origin}{chunk.text}\n\n"
            fallback = True
            if any(start <= source.start and end >= source.end for start, end in covered):
                excluded.append({"chunk_id": chunk.id, "reason": "duplicate_range"})
                continue
        if counter.count(text + section) > budget:
            excluded.append({"chunk_id": chunk.id, "reason": "context_budget"})
            continue
        text += section
        covered.append((source.start, source.end))
        citations.append(
            Citation(
                label=label,
                chunk_id=chunk.id,
                source=source,
                name=document.name,
                page=chunk.page,
                section=chunk.section,
                metadata=chunk.metadata,
            )
        )
        included.append(chunk.id)
        if chunk.context_source:
            expansions.append(
                {
                    "chunk_id": chunk.id,
                    "kind": chunk.context_kind,
                    "retrieval_source": chunk.source.model_dump(),
                    "context_source": source.model_dump(),
                    "fallback_to_child": fallback,
                }
            )
    return {
        "text": text,
        "citations": citations,
        "included_chunk_ids": included,
        "excluded": excluded,
        "tokens_e5": counter.count(text),
        "expansions": expansions,
    }


def ingest(
    root: Path,
    store: Store,
    counter: TokenCounter,
    chunk_config: ChunkConfig,
    graph: Graph | None = None,
    *,
    embedder=None,
    budget=None,
    generator=None,
) -> IndexSnapshot:
    graph = graph or default_graphs(chunk_config, RetrievalConfig())[0]
    if graph.kind != "ingestion":
        raise ValueError("Serve un grafo ingestion")
    manifest = load_manifest(root) if root.is_dir() else {}
    if manifest:
        paths = []
        for name, entry in sorted(manifest.items()):
            path = (root / name).resolve()
            if not path.is_relative_to(root.resolve()):
                raise ValueError("Percorso fuori dal corpus")
            if digest(path.read_bytes()) != entry["sha256"]:
                raise ValueError(f"Hash del corpus non valido: {name}")
            paths.append(
                (
                    path,
                    name,
                    {k: str(entry[k]) for k in ("url", "revision", "language", "license", "source_path")},
                )
            )
    elif root.is_file():
        paths = [(root, root.name, {})]
    elif root.is_dir():
        from raglab.parsing import DOCUMENT_SUFFIXES

        paths = [
            (p, p.relative_to(root).as_posix(), {})
            for p in sorted(root.rglob("*"))
            if p.is_file() and p.suffix.lower() in DOCUMENT_SUFFIXES
        ]
    else:
        raise ValueError("Percorso documenti inesistente")
    if not paths:
        raise ValueError("Nessun documento Markdown o PDF trovato")

    def parse_handler(inputs, params):
        documents = []
        for path, name, metadata in inputs["documents"]:
            document = parse_file(Path(path), name, metadata)
            store.put_bytes(Path(path).read_bytes())
            documents.append(document)
        return {"text": documents}

    chunk_audit = {"job_id": uuid4().hex, "calls": [], "evidence": [], "status": "running"}
    actual_embedder = None

    def chunk_handler(inputs, params):
        nonlocal actual_embedder
        from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config
        from raglab.semantic_chunking import prepare_semantics

        config = ChunkConfig.model_validate(params)
        if config.tokenizer_revision != chunk_config.tokenizer_revision:
            raise ValueError("Revisione tokenizer del grafo diversa da quella caricata")
        started = time.perf_counter()
        chunk_audit["config"] = config.effective_parameters()
        try:
            embed_limit = (
                embedder.config.max_embedding_tokens
                if embedder is not None
                else resolve_embedding_config(store).max_embedding_tokens
            )
            if config.strategy == "semantic":
                actual_embedder = embedder or OpenRouterEmbedder(store=store)
                embed_limit = actual_embedder.config.max_embedding_tokens
                prepare_semantics(
                    inputs["text"], config, counter, store, actual_embedder, audit=chunk_audit, budget=budget
                )
            chunks = [
                chunk
                for doc in inputs["text"]
                for chunk in chunk_document(
                    doc,
                    config,
                    counter,
                    store=store,
                    embedder=actual_embedder,
                    audit=chunk_audit,
                    budget=budget,
                    max_embedding_tokens=embed_limit,
                )
            ]
            if config.contextual_mode != "none":
                from raglab.contextual_chunking import contextualize_chunks

                chunks = contextualize_chunks(
                    inputs["text"],
                    chunks,
                    config,
                    store,
                    audit=chunk_audit,
                    budget=budget,
                    generator=generator,
                )
            chunk_audit["status"] = "completed"
            return {"chunks": chunks}
        except Exception as error:
            chunk_audit.update(status="failed", error=str(error))
            raise
        finally:
            chunk_audit["duration_ms"] = (time.perf_counter() - started) * 1000
            chunk_audit["cost_reported_usd"] = (
                sum(c["cost"] for c in chunk_audit["calls"])
                if all(c.get("cost") is not None for c in chunk_audit["calls"])
                else None
            )
            write_json(store.root / "chunking-preparations" / f"{chunk_audit['job_id']}.json", chunk_audit)

    parsed_documents = []

    def tracked_parse(inputs, params):
        result = parse_handler(inputs, params)
        parsed_documents.extend(result["text"])
        return result

    def index_handler(inputs, params):
        from raglab.chunking_service import make_snapshot

        actual_config = next(
            ChunkConfig.model_validate(n.parameters) for n in graph.nodes if n.type == "chunk"
        )
        index = make_snapshot(
            parsed_documents,
            inputs["chunks"],
            actual_config,
            counter,
            store,
            graph,
            chunk_audit,
            actual_embedder,
        )
        return {"index": index}

    trace = []
    # I path sono serializzati come stringhe, mai come handle o codice eseguibile.
    sources = [(str(p), name, metadata) for p, name, metadata in paths]
    outputs = execute_graph(
        graph,
        {
            "documents": lambda inputs, params: {"documents": sources},
            "parse": tracked_parse,
            "chunk": chunk_handler,
            "index": index_handler,
        },
        store,
        trace,
    )
    terminal = next(n.id for n in graph.nodes if n.type == "index")
    index = outputs[terminal]["index"]
    ingestion_report = {
        "ingestion_graph": graph.model_dump(mode="json"),
        "trace": trace,
        "index_id": index.id,
        "chunking_job_id": chunk_audit["job_id"],
    }
    store.put_json(ingestion_report)
    write_json(store.root / "ingestions" / f"{index.id}.json", ingestion_report)
    return index


@traced(
    "pipeline", fields=("question", "graph"), result_fields=("run_id", "status", "error", "answer", "agents")
)
def query(
    question: str,
    index: IndexSnapshot | None,
    store: Store,
    counter: TokenCounter,
    config: RetrievalConfig,
    *,
    generate: bool = False,
    generator: Generator | None = None,
    graph: Graph | None = None,
    embedder=None,
    task_generator=None,
    reranker=None,
    max_api_calls=12,
    max_estimated_tokens=100000,
    conversation_id=None,
    conversation_revision=None,
    dependencies: GraphDependencies | None = None,
) -> dict:
    from raglab.graphs import graph_requires_index, graph_requires_question

    if graph is not None:
        graph = graph.normalized()
        if graph.kind != "query":
            raise ValueError(tr("Serve un grafo query", "A query graph is required"))
        graph.validate_graph()
        requires_index = graph_requires_index(graph)
        requires_question = graph_requires_question(graph)
        if requires_question and not question.strip():
            raise ValueError(tr("Domanda vuota", "Question is empty"))
        if requires_index and index is None:
            raise ValueError(
                tr("Nessun indice attivo nel workspace", "No active index in this workspace")
            )
        if index is not None and counter.file_hash != index.tokenizer_hash:
            raise ValueError(
                tr(
                    "Tokenizer diverso da quello usato per l'indice",
                    "Tokenizer does not match the one used for the index",
                )
            )
    else:
        if not question.strip():
            raise ValueError(tr("Domanda vuota", "Question is empty"))
        if index is None:
            raise ValueError(
                tr("Nessun indice attivo nel workspace", "No active index in this workspace")
            )
        if counter.file_hash != index.tokenizer_hash:
            raise ValueError(
                tr(
                    "Tokenizer diverso da quello usato per l'indice",
                    "Tokenizer does not match the one used for the index",
                )
            )
        graph = default_graphs(index.chunk_config, config)[1].normalized()
        if graph.kind != "query":
            raise ValueError(tr("Serve un grafo query", "A query graph is required"))
        graph.validate_graph()
    from raglab.agent_models import is_composable

    if is_composable(graph):
        from raglab.composable import query as composable_query

        return composable_query(
            question,
            index,
            store,
            counter,
            config,
            graph=graph,
            generate=generate,
            generator=generator,
            embedder=embedder,
            task_generator=task_generator,
            reranker=reranker,
            max_api_calls=max_api_calls,
            max_estimated_tokens=max_estimated_tokens,
            conversation_id=conversation_id,
            conversation_revision=conversation_revision,
            dependencies=dependencies,
        )
    from raglab.memory import (
        ClarificationNeeded,
        build_memory,
        policy_for,
        rewrite_query,
        validate_conversation,
    )
    from raglab.pipeline_models import RewriteConfig

    session = validate_conversation(store, conversation_id, index.id, conversation_revision)
    rewrite_node = next((n for n in graph.nodes if n.type == "rewrite"), None)
    rewrite_config = RewriteConfig.model_validate(rewrite_node.parameters) if rewrite_node else None
    memory_config = policy_for(rewrite_config, session) if rewrite_config else None
    trace, retrieved, context, generation, retrieval = [], [], {}, {}, {}
    run_id = store.start_run()
    from raglab.graph_studio import execution_plan
    from raglab.knowledge.models import GraphRetrievalConfig
    from raglab.knowledge.retrieval import graph_retrieve, knowledge_requirements
    from raglab.pipeline import (
        Ledger,
        fuse_queries,
        hypothetical_documents,
        mmr,
        multi_query,
        tracked_embedder,
    )
    from raglab.pipeline_models import (
        GenerateConfig,
        MMRConfig,
        QueryBundle,
        RerankConfig,
        SearchInput,
        split_provider_override,
    )
    from raglab.reranking import OpenRouterReranker, rerank_estimate

    ledger = Ledger(store, run_id, max_api_calls, max_estimated_tokens)
    retrieval_node = next(n for n in graph.nodes if n.type in {"retrieve", "graph_retrieve"})
    configured_retrieval = (
        GraphRetrievalConfig.model_validate(retrieval_node.parameters)
        if retrieval_node.type == "graph_retrieve"
        else RetrievalConfig.model_validate(retrieval_node.parameters)
    )
    needs = knowledge_requirements(configured_retrieval) if retrieval_node.type == "graph_retrieve" else None
    requires_dense = (any(needs.values()) if needs else configured_retrieval.mode != "bm25") or any(
        n.type in {"mmr", "graph_agent"} for n in graph.nodes
    )
    requires_dense |= bool(
        memory_config
        and session
        and session["turns"]
        and memory_config.strategy in {"retrieval", "hybrid"}
        and memory_config.retrieval_mode != "bm25"
    )
    actual_embedder = None
    frozen_knowledge = None
    started = time.perf_counter()
    report = {
        "question": question,
        "conversation_id": conversation_id,
        "conversation_revision": session["revision"] if session else None,
        "index_id": index.id,
        "collection_id": index.collection_id,
        "graph": graph.model_dump(mode="json"),
        "graph_hash": graph.semantic_hash(),
        "prompt_version": PROMPT_VERSION,
        "pipeline_implementation": "query-ops-v2",
        "execution_mode": "live",
        "answer": None,
        "cost": None,
        "cost_note": tr("Generazione non eseguita", "Generation not executed"),
        "usage": None,
        "generation_enabled": generate,
        "runtime_versions": {
            name: version(name) for name in ("rag-agent-lab", "pydantic", "pypdf", "tokenizers", "httpx")
        },
    }

    def retrieve_handler(inputs, params):
        is_knowledge = retrieval_node.type == "graph_retrieve"
        configured = (
            GraphRetrievalConfig.model_validate(params)
            if is_knowledge
            else RetrievalConfig.model_validate(params)
        )
        if inputs.get("plan"):
            if inputs["plan"]["knowledge_graph_id"] != frozen_knowledge.id:
                raise ValueError(
                    tr(
                        "Il piano dell'agente appartiene a un altro grafo",
                        "The agent plan belongs to a different graph",
                    )
                )
            configured = GraphRetrievalConfig.model_validate(inputs["plan"]["configuration"])
        retrieval["configuration"] = configured.model_dump(mode="json")
        bundle = inputs["query"]
        rankings, details = [], []
        for item in bundle.searches:
            function = graph_retrieve if is_knowledge else retrieve
            extra = {"knowledge_graph": frozen_knowledge} if is_knowledge else {}
            hits, metadata = function(
                inputs["index"],
                store,
                item.query,
                configured,
                actual_embedder,
                embedding_text=item.embedding_text,
                **extra,
            )
            rankings.append(hits)
            details.append(metadata)
        hits = fuse_queries(rankings, configured)
        retrieval.update(details[0])
        if len(details) > 1:
            embeddings = [d["embedding"] for d in details if "embedding" in d]
            retrieval.update(score_type="query_rrf", query_fusion_k=configured.rrf_k)
            if embeddings:
                calls = [e for e in embeddings if e.get("requests_attempted", 0)]
                retrieval["embedding"] = {
                    "requests_attempted": sum(e.get("requests_attempted", 0) for e in calls),
                    "cost": sum(e["cost"] for e in calls)
                    if all(e.get("cost") is not None for e in calls)
                    else None,
                    "usage": {
                        "prompt_tokens": sum((e.get("usage") or {}).get("prompt_tokens", 0) for e in calls)
                    },
                    "cache_hit": all(e.get("cache_hit", False) for e in embeddings),
                    "duration_ms": sum(e.get("duration_ms", 0) for e in calls),
                }
        retrieval["search_queries"] = [q.model_dump(mode="json") for q in bundle.searches]
        retrieval["query_results"] = details
        if is_knowledge:
            retrieval["graph_searches"] = [d["graph"] for d in details]
            if len(details) > 1:
                combined = {**details[0]["graph"], "queries": len(details)}
                for key in ("visited_node_ids", "visited_edge_ids"):
                    combined[key] = list(
                        dict.fromkeys(value for d in details for value in d["graph"].get(key, []))
                    )
                for key in ("paths", "seeds", "communities"):
                    combined[key] = [value for d in details for value in d["graph"].get(key, [])]
                combined["truncated"] = any(d["graph"].get("truncated", False) for d in details)
                retrieval["graph"] = combined
        retrieved[:] = hits
        report["quality_k"] = configured.top_k
        return {
            "evidence": hits,
            "diagnostics": {
                "queries": len(details),
                "selected": len(hits),
                "mode": configured.mode,
                "score_type": retrieval["score_type"],
            },
        }

    def multi_query_handler(inputs, params):
        bundle, diagnostics = multi_query(inputs["query"], params, ledger, task_generator)
        return {"query": bundle, "diagnostics": diagnostics}

    def rewrite_handler(inputs, params):
        report["rewrite"] = {"status": "preparing_memory", "original": question, "query": question}
        configured = RewriteConfig.model_validate(params)
        try:
            memory = build_memory(
                question, session, memory_config, store, counter, ledger, actual_embedder, task_generator
            )
            report["memory"] = memory
            bundle, result = rewrite_query(
                inputs["query"], configured, memory, ledger, task_generator, audit=report["rewrite"]
            )
        except ClarificationNeeded:
            raise
        except GenerationError as error:
            if configured.on_error != "original":
                report["rewrite"].update(status="failed", error=str(error))
                raise
            result = {
                "status": "fallback_original",
                "original": question,
                "query": question,
                "reason": tr(
                    "Memoria o rewrite non disponibili: uso della domanda originale.",
                    "Memory or rewrite unavailable: using the original question.",
                ),
                "error": str(error),
            }
            report["rewrite"].update(result)
            bundle = inputs["query"]
        return {"query": bundle, "diagnostics": {"status": result["status"], "query": result["query"]}}

    def graph_agent_handler(inputs, params):
        from raglab.knowledge.agent import GraphAgentConfig, choose_search

        agent_provider_id, agent_params = split_provider_override(params)
        agent_policy = GraphAgentConfig.model_validate(agent_params)
        report["agent_decision"] = {
            "status": "planning",
            "knowledge_graph_id": frozen_knowledge.id,
            "policy": agent_policy.model_dump(mode="json"),
        }
        try:
            _, decision = choose_search(
                inputs["query"].effective,
                frozen_knowledge,
                inputs["index"],
                store,
                actual_embedder.config,
                configured_retrieval,
                agent_policy,
                ledger,
                task_generator,
                has_hyde=any(n.type == "hyde" for n in graph.nodes),
                audit=report["agent_decision"],
                provider_id=agent_provider_id,
            )
        except Exception as error:
            report["agent_decision"].update(status="failed", error=str(error))
            raise
        report["agent_decision"] = decision
        return {
            "query": inputs["query"],
            "plan": decision,
            "diagnostics": {
                "status": decision["status"],
                "reason": decision["reason"],
                "search_mode": decision["configuration"]["search_mode"],
                "traversal": decision["configuration"]["traversal"],
                "changed_parameters": decision["changed_parameters"],
            },
        }

    def hyde_handler(inputs, params):
        bundle, diagnostics = hypothetical_documents(inputs["query"], params, ledger, task_generator)
        return {"query": bundle, "diagnostics": diagnostics}

    def mmr_handler(inputs, params):
        hits, diagnostics = mmr(inputs["evidence"], index, store, params, actual_embedder.config)
        retrieval["score_type"] = "mmr"
        report["quality_k"] = MMRConfig.model_validate(params).top_k
        retrieved[:] = hits
        return {"evidence": hits, "diagnostics": diagnostics}

    def rerank_handler(inputs, params):
        configured = RerankConfig.model_validate(params)
        hits = inputs["evidence"]
        diagnostics = {"requests_attempted": 0, "cost": 0.0}
        if hits:
            ranking_question = inputs["query"].effective
            estimate = rerank_estimate(ranking_question, hits, text_field=configured.text_field)
            if len(hits) > configured.max_documents or estimate > configured.max_input_bytes:
                raise ConfigurationError(
                    tr(
                        "Reranking oltre il budget del nodo; riduci i candidati o modifica il limite",
                        "Reranking exceeds node budget; reduce candidates or raise the limit",
                    )
                )
            actual = reranker or OpenRouterReranker(store=store)
            hits, diagnostics = ledger.call(
                "rerank", estimate, lambda: actual.rank(ranking_question, hits, configured)
            )
        retrieval["score_type"] = "rerank"
        report["quality_k"] = configured.top_k
        retrieved[:] = hits
        return {"evidence": hits, "diagnostics": diagnostics}

    def context_handler(inputs, params):
        configured = ContextConfig.model_validate(params)
        retrieved[:] = inputs["evidence"]
        context.update(
            build_context(
                inputs["evidence"],
                index,
                counter,
                configured.context_tokens,
                evidence_top_k=configured.evidence_top_k,
            )
        )
        return {
            "context": context,
            "diagnostics": {
                "included": len(context["citations"]),
                "tokens_e5": context["tokens_e5"],
                "excluded": context["excluded"],
            },
        }

    def generate_handler(inputs, params):
        gen_provider_id, gen_params = split_provider_override(params)
        configured = GenerateConfig.model_validate(gen_params)
        answer_question = inputs["query"].effective
        if not generate:
            return {
                "answer": None,
                "diagnostics": {
                    "bypassed": True,
                    "reason": tr("Generazione disattivata", "Generation disabled"),
                },
            }
        # Un contesto vuoto porta ad astensione deterministica, senza chiamare il modello.
        if not inputs["context"]["citations"]:
            answer = Answer(
                text=tr(
                    "Non ho trovato evidenze sufficienti nei documenti selezionati.",
                    "I did not find sufficient evidence in the selected documents.",
                ),
                abstained=True,
            )
        else:
            actual_generator = generator
            if actual_generator is None:
                from raglab.providers import resolve_client_config

                llm_config = resolve_client_config(
                    store,
                    role="generation",
                    provider_id=gen_provider_id,
                    model=configured.model,
                    max_output_tokens=configured.max_output_tokens
                    if "max_output_tokens" in gen_params
                    else None,
                )
                report["generator_config"] = llm_config.model_dump(mode="json")
                actual_generator = OpenRouterGenerator(llm_config)

            def generate_answer():
                result = actual_generator.generate(
                    answer_question, inputs["context"]["text"], inputs["context"]["citations"]
                )
                return result, result.diagnostics

            output_budget = getattr(
                getattr(actual_generator, "config", None), "max_output_tokens", configured.max_output_tokens
            )
            estimate = (
                len(answer_question.encode("utf-8"))
                + len(inputs["context"]["text"].encode("utf-8"))
                + len(SYSTEM_PROMPT.encode("utf-8"))
                + 96
                + output_budget
            )
            result, _ = ledger.call("generation", estimate, generate_answer)
            answer = result.answer
            generation.update(
                {
                    **result.diagnostics,
                    "usage": result.usage or None,
                    "provider_id": result.provider_id,
                    "response_model": result.response_model,
                    "request": result.request,
                    "raw_content": result.raw_content,
                }
            )
        report["answer"] = answer.model_dump(mode="json")
        return {"answer": answer}

    status = "completed" if generate else "retrieval_only"
    try:
        from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config

        actual_embedder = (
            tracked_embedder(embedder or OpenRouterEmbedder(store=store), ledger) if requires_dense else None
        )
        plan = execution_plan(
            graph,
            index,
            store,
            actual_embedder.config if actual_embedder else resolve_embedding_config(store),
            generate=generate,
            max_api_calls=max_api_calls,
            conversation_id=conversation_id,
            task_generator=task_generator,
            generator=generator,
        )
        report["execution_plan"] = plan
        if not plan["can_run"]:
            raise ConfigurationError("; ".join(plan["warnings"]))
        if plan.get("knowledge_graph_id"):
            frozen_knowledge = store.load_knowledge_graph(plan["knowledge_graph_id"], index_id=index.id)
            report["knowledge_graph_id"] = frozen_knowledge.id
        execute_graph(
            graph,
            {
                "query": lambda inputs, params: {
                    "query": QueryBundle(original=question, searches=(SearchInput(query=question),))
                },
                "rewrite": rewrite_handler,
                "index_ref": lambda inputs, params: {"index": index, "diagnostics": {"index_id": index.id}},
                "retrieve": retrieve_handler,
                "graph_retrieve": retrieve_handler,
                "graph_agent": graph_agent_handler,
                "multi_query": multi_query_handler,
                "hyde": hyde_handler,
                "mmr": mmr_handler,
                "rerank": rerank_handler,
                "context": context_handler,
                "generate": generate_handler,
            },
            store,
            trace,
            on_node=ledger.begin,
        )
    except ExecutionCancelledError as error:
        status, report["error"] = "cancelled", str(error)
    except ClarificationNeeded as error:
        status, report["error"] = "needs_clarification", str(error)
    except ConfigurationError as error:
        status, report["error"] = "blocked_configuration", str(error)
    except GenerationError as error:
        status, report["error"] = "failed", str(error)
        if error.diagnostics.get("operation") == "query_embedding":
            retrieval["embedding"] = error.diagnostics
        elif next((n.type for n in graph.nodes if n.id == ledger.node_id), None) == "generate":
            generation.update(error.diagnostics)
        else:
            report["pipeline_error_diagnostics"] = error.diagnostics
    except Exception as error:
        status, report["error"] = "failed", str(error)
    report.update(generation)
    if session and status in {"completed", "retrieval_only", "needs_clarification"}:
        try:
            turn = store.append_conversation_turn(
                session["id"], session["revision"], {**report, "run_id": run_id, "status": status}
            )
            report["conversation_turn_id"] = turn["id"]
        except ValueError as error:
            report["conversation_save_error"] = str(error)
    report.update(
        {
            "trace": trace,
            "retrieval": retrieval,
            "retrieved": [h.model_dump(mode="json") for h in retrieved],
            "context_citations": [c.model_dump(mode="json") for c in context.get("citations", [])],
            "context": context.get("text", ""),
            "context_tokens_e5": context.get("tokens_e5", 0),
            "excluded_from_context": context.get("excluded", []),
            "context_expansions": context.get("expansions", []),
            "duration_ms": (time.perf_counter() - started) * 1000,
            "pipeline": ledger.summary(),
        }
    )
    report = store.finish_run(run_id, status, report)
    export_html(store, index, report)
    return report
