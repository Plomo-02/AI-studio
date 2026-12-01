"Portable technical handoff: executable graph, settings and contracts, without credentials."

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException
from pydantic import Field

from raglab.agent_tools import connection
from raglab.embeddings import EmbeddingConfig
from raglab.endpoint_tools import endpoint
from raglab.generation import DEFAULT_MODEL, ConfigurationError, LLMConfig
from raglab.graph_studio import node_catalog, node_model
from raglab.graphs import Graph
from raglab.models import Contract
from raglab.runtime import option, settings


class ExportRequest(Contract):
    name: str = Field(default="La mia pipeline", max_length=100)
    graph: Graph
    index_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    conversation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    generate: bool = True
    max_api_calls: int = Field(default=12, ge=1, le=30)
    max_estimated_tokens: int = Field(default=100000, ge=1000, le=500000)
    include_last_run: bool = False
    run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


def public_url(url):
    parts = urlsplit(url)
    sensitive = {
        "token",
        "api_key",
        "apikey",
        "key",
        "access_token",
        "auth",
        "authorization",
        "secret",
        "client_secret",
    }
    query = [
        (key, "REPLACE_WITH_SECRET" if key.lower() in sensitive else value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def block(value):
    # A longer fence also contains any user-authored Markdown fences inside prompts.
    text = json.dumps(value, ensure_ascii=False, indent=2)
    longest = max((len(part) for part in text.split("\n") if part and set(part) == {"`"}), default=3)
    fence = "`" * max(4, longest + 1)
    return f"{fence}json\n{text}\n{fence}"


def _document_parse_reports(index):
    return [
        {
            "document": doc.name,
            "parser": doc.parser,
            "format": doc.format,
            "version": doc.parse_report.get("version"),
            "complete": doc.parse_report.get("complete"),
            "config": doc.parse_report.get("config"),
            **({"warnings": doc.parse_report["warnings"]} if doc.parse_report.get("warnings") else {}),
        }
        for doc in index.documents
        if doc.parse_report
    ]


def _kg_vector_summary(store, kg_id, embedding_config):
    descriptor = store.load_vector_index(kg_id, embedding_config.semantic_hash())
    if descriptor is None:
        with store.connection() as db:
            row = db.execute(
                "SELECT artifact_hash FROM vector_indexes WHERE index_id=? LIMIT 1", (kg_id,)
            ).fetchone()
        if row is not None:
            descriptor = store.get_json(row[0])
    if descriptor is None:
        return {"ready": False, "embedding_config": embedding_config.model_dump(mode="json")}
    return {
        "ready": True,
        "vector_index_id": descriptor["id"],
        "dimensions": descriptor["dimensions"],
        "items": len(descriptor["item_ids"]),
        "config_hash": descriptor["config_hash"],
        "config": descriptor["config"],
    }


def _collect_knowledge_graphs(graph, order, base, store):
    by_id = {n.id: n for n in graph.nodes}
    kgs = {}
    warnings = []
    for node in graph.nodes:
        if node.type != "graph_retrieve":
            continue
        kg_id = node.parameters.get("knowledge_graph_id")
        index_edge = next((e for e in graph.edges if e.target == node.id and e.target_port == "index"), None)
        ref_index_id = (
            by_id[index_edge.source].parameters.get("index_id")
            if index_edge and index_edge.source in by_id
            else None
        )
        target_index_id = ref_index_id or (base.id if base is not None else None)
        if kg_id:
            try:
                kg = store.load_knowledge_graph(kg_id)
                kgs[kg.id] = kg
            except ValueError as error:
                if node.id not in order:
                    warnings.append(
                        f"Nota (nodo escluso `{node.id}`): "
                        f"grafo GraphRAG `{kg_id}` non disponibile ({error})."
                    )
                else:
                    raise
        elif target_index_id:
            try:
                kg = store.load_knowledge_graph(None, index_id=target_index_id)
                kgs[kg.id] = kg
            except ValueError:
                pass
    for item in store.list_knowledge_graphs():
        if item["id"] not in kgs:
            try:
                kgs[item["id"]] = store.load_knowledge_graph(item["id"])
            except ValueError:
                pass
    return list(kgs.values()), warnings


def _resolve_last_run(store, run_id: str | None):
    if run_id:
        try:
            return store.load_run(run_id)
        except ValueError:
            return None
    for item in store.recent_runs(limit=20):
        try:
            return store.load_run(item["id"])
        except ValueError:
            continue
    return None


def _last_run_rows(store, run_id: str | None):
    rows = ["", "## Riepilogo ultima run", ""]
    report = _resolve_last_run(store, run_id)
    if report is None:
        rows.append("Nessuna run completata disponibile nel workspace.")
        return rows
    metadata = store.load_web_metadata(report["run_id"])
    metrics = metadata.get("metrics")
    if metrics is None and report.get("index_id"):
        try:
            from raglab.metrics import run_metrics

            metrics = run_metrics(report, store.load_index(report["index_id"]))
        except ValueError:
            metrics = None
    usage = report.get("usage") or {}
    pipeline = report.get("pipeline") or {}
    summary = {
        "run_id": report.get("run_id"),
        "status": report.get("status"),
        "question": report.get("question"),
        "index_id": report.get("index_id"),
        "graph_hash": report.get("graph_hash"),
        "model": report.get("response_model") or report.get("generator_config", {}).get("model"),
        "latency_ms": (metrics or {}).get("total_ms", report.get("duration_ms")),
        "tokens": {
            "prompt_tokens": (metrics or {}).get("prompt_tokens", usage.get("prompt_tokens")),
            "completion_tokens": (metrics or {}).get("completion_tokens", usage.get("completion_tokens")),
            "total_tokens": (metrics or {}).get("total_tokens", usage.get("total_tokens")),
            "api_total_tokens": (metrics or {}).get("api_total_tokens"),
            "context_tokens_e5": (metrics or {}).get("context_tokens_e5", report.get("context_tokens_e5")),
            "embedding_tokens": (metrics or {}).get("embedding_tokens"),
        },
        "cost_usd": {
            "query_cost_usd": (metrics or {}).get("query_cost_usd", pipeline.get("cost_reported_usd")),
            "generation_cost_usd": (metrics or {}).get("cost_usd", report.get("cost")),
            "embedding_cost_usd": (metrics or {}).get("embedding_cost_usd"),
            "api_requests_attempted": (metrics or {}).get(
                "api_requests_attempted", pipeline.get("requests_attempted")
            ),
        },
        "metrics": (
            {
                key: metrics.get(key)
                for key in (
                    "retrieval_ms",
                    "context_ms",
                    "generation_ms",
                    "retrieved_chunks",
                    "retrieved_documents",
                    "context_chunks",
                    "citation_count",
                    "citation_validity",
                    "abstained",
                    "quality",
                )
            }
            if metrics
            else {
                "retrieved_chunks": len(report.get("retrieved", [])),
                "context_chunks": len(report.get("context_citations", [])),
            }
        ),
        **({"error": report["error"]} if report.get("error") else {}),
    }
    if judgment := store.load_judgment(report["run_id"]):
        summary["judgment"] = {
            "status": judgment.get("status"),
            "grades": judgment.get("grades"),
            "cost": judgment.get("cost"),
        }
    rows.append(
        f"Run `{summary['run_id']}` · stato `{summary['status']}` · "
        f"latenza `{summary['latency_ms']}` ms · "
        f"costo `{summary['cost_usd']['query_cost_usd']}` USD."
    )
    rows.append(block(summary))
    return rows


def _load_for_node(fn, store, identifier, label, active_node, rows):
    try:
        return fn(store, identifier)
    except ValueError as error:
        if active_node:
            raise
        rows.append(
            f"Avviso (nodo escluso dal risultato): {label} `{identifier}` non disponibile ({error})."
        )
        return None


def technical_document(body, store):
    graph = body.graph.normalized()
    order = graph.validate_graph()
    if body.index_id:
        base = store.load_index(body.index_id)
    else:
        try:
            base = store.load_index()
        except ValueError:
            base = None
    catalog = {n["type"]: n for n in node_catalog()}
    try:
        llm = LLMConfig.from_env().model_dump(mode="json")
    except ConfigurationError:
        llm = {"model": option("RAG_LLM_MODEL", DEFAULT_MODEL), "configuration": "Credenziali da configurare"}
    rows = [
        f"# Scheda tecnica — {body.name}",
        "",
        "## Obiettivo del documento",
        "",
        "Ricostruire questa pipeline conservando il comportamento e tutte le configurazioni. "
        "Il grafo JSON in fondo è la fonte dei collegamenti. I riferimenti agli indici e "
        "alle connessioni "
        "sono locali all’account: ricreare i servizi nel progetto di destinazione e rimapparne gli ID.",
        "",
        "## Contratto di esecuzione",
        "",
        f"- Hash del grafo: `{graph.semantic_hash()}`.",
        f"- Nodo risultato: `{graph.result_node or order[-1]}`.",
        "- Ordine dei predecessori del risultato: " + " → ".join(order) + ".",
        "- DAG esterno, massimo 64 nodi e 192 frecce; un solo collegamento per porta di ingresso.",
        "- I nodi scollegati dal risultato non vengono eseguiti. Una porta collegata che riceve null "
        "disattiva il ramo; una lista vuota di chunk resta invece un dato valido.",
        "- Seleziona risposta usa A se disponibile, poi B. Le unioni di evidenze deduplicano i chunk.",
        (
            "- La porta modello prevale sul modello locale. Gli agenti non ereditano tool "
            "attraverso domanda o risposta."
        ),
        (
            "- ReAct alterna azioni e osservazioni. Self-RAG richiede l’indice, recupera "
            "prima della bozza e applica la critica."
        ),
        "- Loop agentico ripete agente e revisore internamente: passa risposta, evidenze e feedback, "
        "si ferma all’accettazione o al limite configurato.",
        (
            "- L’arresto è cooperativo prima della prossima azione; le richieste già inviate "
            "terminano normalmente."
        ),
        "",
        "## Documenti e versioni di indice",
        "",
    ]
    references = [n for n in graph.nodes if n.type == "index_ref"]
    if not references:
        if base is not None:
            rows.append("Indice di base del workspace: `" + base.id + "`.")
            if parsed := _document_parse_reports(base):
                rows += ["Configurazione e stato del parsing dei documenti:", block(parsed)]
        else:
            rows.append("Modalità bozza: nessun indice creato nel workspace.")
    for node in references:
        target_id = node.parameters.get("index_id")
        try:
            index = store.load_index(target_id) if target_id else base
        except ValueError as error:
            if node.id not in order:
                rows += [
                    f"### {node.id}",
                    f"Avviso (nodo escluso dal risultato): indice `{target_id}` non disponibile ({error}).",
                ]
                continue
            raise
        if index is None:
            rows += [
                f"### {node.id}",
                "Modalità bozza: nessun indice associato (verrà usato l’indice attivo quando disponibile).",
            ]
            continue
        rows += [
            f"### {node.id}",
            f"Indice `{index.id}`; {len(index.documents)} documenti, {len(index.chunks)} chunk.",
            "Documenti: " + ", ".join(d.name for d in index.documents) + ".",
            "Configurazione del chunking:",
            block(index.chunk_config.model_dump(mode="json")),
        ]
        if parsed := _document_parse_reports(index):
            rows += ["Configurazione e stato del parsing dei documenti:", block(parsed)]
    current_settings = settings.get()
    if isinstance(current_settings, dict) and "parsing_defaults" in current_settings:
        from raglab.pdf_models import ParsingDefaults

        parsing_defaults = ParsingDefaults.model_validate(
            current_settings["parsing_defaults"]
        ).model_dump(mode="json")
        rows += ["Configurazione predefinita di parsing (account/workspace):", block(parsing_defaults)]

    embedding_config = EmbeddingConfig.from_env()
    vision_model = option("vision_model", "").strip() or None
    kgs, kg_warnings = _collect_knowledge_graphs(graph, order, base, store)
    has_graphrag_nodes = any(n.type in {"graph_retrieve", "graph_agent"} for n in graph.nodes)
    if kgs or has_graphrag_nodes:
        rows += ["", "## Configurazione GraphRAG", ""]
        rows.extend(kg_warnings)
        if not kgs:
            rows.append("Modalità bozza: nessun grafo GraphRAG costruito nel workspace.")
        for kg in kgs:
            rows += [
                f"### GraphRAG `{kg.id}`",
                f"Indice `{kg.index_id}` · implementazione `{kg.implementation}` · "
                f"{len(kg.nodes)} nodi, {len(kg.edges)} archi, {len(kg.communities)} comunità.",
                "Configurazione build GraphRAG:",
                block(kg.config.model_dump(mode="json")),
                "Configurazione vettori GraphRAG:",
                block(_kg_vector_summary(store, kg.id, embedding_config)),
            ]

    rows += [
        "",
        "## Modelli globali e limiti della run",
        "",
        block(
            {
                "generation": llm,
                "embedding": embedding_config.model_dump(mode="json"),
                **({"vision_model": vision_model} if vision_model else {}),
                "execute_generate_nodes": body.generate,
                "max_api_calls": body.max_api_calls,
                "max_estimated_tokens": body.max_estimated_tokens,
            }
        ),
        "Un modello nullo nel nodo usa il modello globale; una porta modello collegata ha precedenza.",
        "",
        "## Nodi e configurazioni effettive",
        "",
    ]
    active_nodes = set(order)
    for node in graph.nodes:
        active_node = node.id in active_nodes
        definition = catalog[node.type]
        values = {**definition["defaults"], **node.parameters}
        model = node_model(node.type)
        if model is not None:
            values = model.model_validate(values).model_dump(mode="json")
        rows += [
            f"### {node.id} — {definition['label']}",
            definition["description"],
            "Stato nel piano: "
            + ("raggiunge il risultato." if active_node else "escluso dal risultato."),
            "Ingressi: "
            + "; ".join(
                f"{p}: {t}" + (" (opzionale)" if p in definition["optional_inputs"] else " (obbligatorio)")
                for p, t in definition["inputs"].items()
            ),
            "Uscite: " + "; ".join(f"{p}: {t}" for p, t in definition["outputs"].items()),
            block(values),
        ]
        if node.type == "tools":
            for identifier in values.get("custom_tools", []):
                tool = _load_for_node(
                    endpoint,
                    store,
                    identifier,
                    "tool HTTP personalizzato",
                    active_node,
                    rows,
                )
                if tool is None:
                    continue
                tool["url"] = public_url(tool["url"])
                rows += [
                    "Tool HTTP personalizzato:",
                    block(
                        {
                            k: tool[k]
                            for k in ("id", "name", "description", "url", "input_schema", "timeout_seconds")
                        }
                    ),
                ]
        if node.type == "mcp_tools" and values.get("connection_id"):
            conn_id = values["connection_id"]
            remote = _load_for_node(connection, store, conn_id, "servizio MCP", active_node, rows)
            if remote is not None:
                remote["url"] = public_url(remote["url"])
                keys = ("id", "name", "url", "protocol", "auth", "provider", "scope")
                rows += [
                    "Servizio MCP da riconnettere nel progetto di destinazione:",
                    block({k: remote.get(k) for k in keys}),
                ]
        if (
            node.type in {"decision", "router", "complexity_router"}
            and values.get("mode") in {"jev", "laya"}
            and values.get("connection_id")
        ):
            from raglab.decisions import connection as decision_connection

            conn_id = values["connection_id"]
            remote = _load_for_node(
                decision_connection, store, conn_id, "decision model", active_node, rows
            )
            if remote is not None:
                remote["url"] = public_url(remote["url"])
                rows += [
                    "Decision model da riconnettere:",
                    block(remote),
                ]
    rows += ["", "## Collegamenti espliciti", ""]
    rows.extend(f"- `{e.source}.{e.source_port}` → `{e.target}.{e.target_port}`." for e in graph.edges)
    rows += ["", "## Memoria e servizi esterni", ""]
    if body.conversation_id:
        session = store.load_conversation(body.conversation_id)
        if base is not None and session["index_id"] != base.id:
            raise ValueError("La conversazione non appartiene all’indice di base")
        rows += [
            "Politica della chat selezionata; gli override dei singoli nodi hanno precedenza:",
            block(session["config"]),
        ]
    else:
        rows.append("Nessuna chat selezionata: non viene inclusa cronologia conversazionale.")
    rows += [
        (
            "I prompt completi sono nei parametri dei nodi. La memoria serve da contesto e "
            "non è una fonte citabile."
        ),
        "Configurare le credenziali esternamente: OpenRouter per generazione/embedding, "
        "TypeSafe per Jev, "
        "server locale per Laya, autorizzazioni OAuth/Bearer per MCP e token dei tool HTTP. "
        "Il documento non include token, chiavi API, client secret o contenuti della chat.",
        "",
        "## Verifiche da preservare nel codice di destinazione",
        "",
        "1. Validare porte, configurazioni e nodi obbligatori prima dell’esecuzione.",
        ("2. Verificare entrambi i rami dei router e l’esclusione degli agenti e tool sui rami inattivi."),
        (
            "3. Verificare limiti di passi, iterazioni, chiamate e token; non sostituire "
            "errori con risposte simulate."
        ),
        (
            "4. Conservare provenienza dei chunk e citazioni sul testo canonico, anche con "
            "parent/child e sentence window."
        ),
        (
            "5. Registrare input/output, modello effettivo, tool chiamati, consumi "
            "disponibili e motivo di arresto."
        ),
        (
            "6. Valutare su un dataset di domande: scegliere parametri sul dev e verificare "
            "il vincitore sul test separato."
        ),
        "",
        "## Grafo da ricostruire",
        "",
        block(graph.model_dump(mode="json")),
    ]
    if body.include_last_run:
        rows += _last_run_rows(store, body.run_id)
    return "\n\n".join(rows) + "\n"


def install(app, store):
    @app.post("/api/graphs/technical-export")
    def export(body: ExportRequest):
        try:
            return {"filename": "pipeline-scheda-tecnica.md", "markdown": technical_document(body, store)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
