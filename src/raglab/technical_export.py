"Portable technical handoff: executable graph, settings and contracts, without credentials."

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException
from pydantic import Field

from raglab.agent_models import AGENTS
from raglab.agent_tools import connection
from raglab.embeddings import EmbeddingConfig, resolve_embedding_config
from raglab.endpoint_tools import endpoint
from raglab.generation import DEFAULT_MODEL, ConfigurationError, LLMConfig
from raglab.graph_studio import node_catalog, node_model
from raglab.graphs import Graph
from raglab.models import Contract
from raglab.pipeline_models import split_provider_override
from raglab.providers import list_providers, load_roles, public_profile
from raglab.python_tools import get_python_tool
from raglab.runtime import option, settings
from raglab.skills_store import get_skill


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
    reports = []
    for doc in index.documents:
        meta = getattr(doc, "metadata", None) or {}
        source_url = meta.get("source_url")
        fetched_at = meta.get("fetched_at")
        if not doc.parse_report and not source_url and not fetched_at:
            continue
        item = {
            "document": doc.name,
            "parser": doc.parser,
            "format": doc.format,
            **(
                {
                    "version": doc.parse_report.get("version"),
                    "complete": doc.parse_report.get("complete"),
                    "config": doc.parse_report.get("config"),
                }
                if doc.parse_report
                else {}
            ),
            **(
                {"warnings": doc.parse_report["warnings"]}
                if (doc.parse_report or {}).get("warnings")
                else {}
            ),
            **({"source_url": public_url(source_url)} if source_url else {}),
            **({"fetched_at": fetched_at} if fetched_at else {}),
        }
        reports.append(item)
    return reports


def _sanitized_providers_section(store) -> dict:
    profiles = []
    for profile in list_providers(store):
        summary = public_profile(profile)
        header_keys = sorted(profile.custom_headers.keys())
        profiles.append(
            {
                "id": summary["id"],
                "name": summary["name"],
                "kind": summary["kind"],
                "base_url": public_url(summary["base_url"]) if summary.get("base_url") else "",
                "capabilities": summary.get("capabilities"),
                "chat_path": summary.get("chat_path"),
                "embeddings_path": summary.get("embeddings_path"),
                "rerank_path": summary.get("rerank_path"),
                "timeout_seconds": summary.get("timeout_seconds"),
                "default_temperature": summary.get("default_temperature"),
                "default_max_tokens": summary.get("default_max_tokens"),
                "has_api_key": bool(summary.get("has_api_key")),
                "has_custom_headers": bool(summary.get("has_custom_headers")),
                "custom_header_keys": header_keys,
            }
        )
    return {
        "roles": load_roles(store).model_dump(mode="json"),
        "profiles": profiles,
    }


def _sanitized_mcp_record(store, conn_id: str) -> dict:
    remote = connection(store, conn_id)
    env_keys: list[str] = []
    if remote.get("transport") == "stdio":
        try:
            private_conn = connection(store, conn_id, private=True)
            env_keys = sorted((private_conn.get("env") or {}).keys())
        except Exception:
            env_keys = []
    record = {
        "id": remote.get("id"),
        "name": remote.get("name"),
        "transport": remote.get("transport", "http"),
        "protocol": remote.get("protocol"),
        "has_token": bool(remote.get("has_token")),
        "has_env": bool(remote.get("has_env")),
    }
    if record["transport"] == "stdio":
        record.update(
            {
                "command": remote.get("command", ""),
                "args": list(remote.get("args") or []),
                "cwd": remote.get("cwd", ""),
                "env_keys": env_keys,
            }
        )
    else:
        record.update(
            {
                "url": public_url(remote["url"]) if remote.get("url") else "",
                "auth": remote.get("auth"),
                "provider": remote.get("provider"),
                "scope": remote.get("scope"),
            }
        )
    return record


def _collect_agent_tool_nodes(graph, agent_id: str):
    by_id = {n.id: n for n in graph.nodes}
    seen, pending = set(), [agent_id]
    while pending:
        target = pending.pop()
        ports = {"tools", "mcp"} if target == agent_id else {"a", "b"}
        for edge in graph.edges:
            if (
                edge.target == target
                and edge.target_port in ports
                and edge.source not in seen
                and edge.source in by_id
            ):
                seen.add(edge.source)
                if by_id[edge.source].type == "tools_merge":
                    pending.append(edge.source)
    return [by_id[node_id] for node_id in seen if by_id[node_id].type in {"tools", "mcp_tools"}]


def _agent_effective_inventory(graph, node, values: dict, store, active_node: bool, rows: list[str]) -> dict:
    skills_inventory = []
    seen_skills: set[str] = set()
    has_on_demand = False
    for raw_skill in values.get("skills") or ():
        skill_id = raw_skill.get("skill_id")
        if not skill_id or skill_id in seen_skills:
            continue
        seen_skills.add(skill_id)
        mode = raw_skill.get("mode", "on_demand")
        if mode == "on_demand":
            has_on_demand = True
        try:
            sk = get_skill(store, skill_id)
            skills_inventory.append(
                {
                    "id": sk["id"],
                    "name": sk["name"],
                    "description": sk["description"],
                    "mode": mode,
                }
            )
        except Exception as error:
            if active_node:
                raise
            rows.append(f"Avviso (nodo escluso): skill `{skill_id}` non disponibile ({error}).")

    builtin_tools: list[str] = []
    endpoint_ids: list[str] = []
    python_ids: list[str] = []
    mcp_entries: dict[tuple, dict] = {}

    def add_unique(target: list[str], items) -> None:
        for item in items or ():
            if item and item not in target:
                target.append(item)

    def add_mcp(conn_id: str, entry: dict, source: str) -> None:
        selection = "subset" if entry.get("tools_selection") in {"selected", "subset"} else "all"
        allowed = tuple(dict.fromkeys(entry.get("allowed_tools") or ()))
        allow_writes = bool(entry.get("allow_writes", False))
        key = (conn_id, selection, allowed, allow_writes)
        if key in mcp_entries:
            if source not in mcp_entries[key]["sources"]:
                mcp_entries[key]["sources"].append(source)
            return
        remote = _load_for_node(
            lambda s, cid: _sanitized_mcp_record(s, cid),
            store,
            conn_id,
            "servizio MCP",
            active_node,
            rows,
        )
        mcp_entries[key] = {
            **(remote or {"id": conn_id}),
            "tools_selection": selection,
            "allowed_tools": list(allowed),
            "allow_writes": allow_writes,
            "sources": [source],
        }

    for ext in _collect_agent_tool_nodes(graph, node.id):
        if ext.type == "tools":
            add_unique(builtin_tools, ext.parameters.get("enabled"))
            add_unique(endpoint_ids, ext.parameters.get("custom_tools"))
        elif ext.type == "mcp_tools" and ext.parameters.get("connection_id"):
            add_mcp(ext.parameters["connection_id"], ext.parameters, f"external:{ext.id}")

    inline_tools = values.get("inline_tools") or {}
    if isinstance(inline_tools, dict):
        add_unique(builtin_tools, inline_tools.get("enabled"))
        add_unique(endpoint_ids, inline_tools.get("custom_endpoint_tools"))
        add_unique(python_ids, inline_tools.get("custom_python_tools"))

    if has_on_demand and "load_skill" not in builtin_tools:
        builtin_tools.append("load_skill")

    for ref in values.get("inline_mcp_connections") or ():
        if isinstance(ref, dict) and ref.get("connection_id"):
            add_mcp(ref["connection_id"], ref, "inline")

    http_endpoints = []
    for eid in endpoint_ids:
        ep = _load_for_node(endpoint, store, eid, "tool HTTP personalizzato", active_node, rows)
        if ep is not None:
            http_endpoints.append(
                {
                    "id": ep["id"],
                    "name": ep["name"],
                    "description": ep["description"],
                    "url": public_url(ep["url"]),
                    "timeout_seconds": ep["timeout_seconds"],
                    "input_schema": ep["input_schema"],
                }
            )

    python_tools = []
    for pid in python_ids:
        py = _load_for_node(get_python_tool, store, pid, "script Python", active_node, rows)
        if py is not None:
            python_tools.append(
                {
                    "id": py["id"],
                    "name": py["name"],
                    "description": py["description"],
                    "timeout_seconds": py["timeout_seconds"],
                    "max_output_bytes": py["max_output_bytes"],
                    "input_schema": py["input_schema"],
                }
            )

    return {
        "skills": skills_inventory,
        "builtin_tools": builtin_tools,
        "python_tools": python_tools,
        "http_endpoints": http_endpoints,
        "mcp_connections": list(mcp_entries.values()),
    }


def _kg_vector_summary(store, kg_id, embedding_config):
    descriptor = store.load_vector_index(kg_id, embedding_config.semantic_hash())
    if descriptor is None:
        descriptor = store.find_any_vector_index(kg_id)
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
            rows += [
                "Configurazione del chunking (indice di base):",
                block(base.chunk_config.model_dump(mode="json")),
            ]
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

    try:
        embedding_config = resolve_embedding_config(store)
    except ConfigurationError:
        embedding_config = EmbeddingConfig.from_env()
    vision_model = option("vision_model", "").strip() or None
    providers_summary = _sanitized_providers_section(store)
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
        "## Profili AI e ruoli predefiniti",
        "",
        block(providers_summary),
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
            if node.type in {"generate", "multi_query", "graph_agent"}:
                node_provider_id, clean_values = split_provider_override(values)
                values = model.model_validate(clean_values).model_dump(mode="json")
                if node_provider_id is not None:
                    values["provider_id"] = node_provider_id
            else:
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
        if node.type in AGENTS:
            inventory = _agent_effective_inventory(graph, node, values, store, active_node, rows)
            rows += [
                "Inventario effettivo agente (inline + nodi esterni):",
                block(inventory),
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
            remote = _load_for_node(
                lambda s, cid: _sanitized_mcp_record(s, cid),
                store,
                conn_id,
                "servizio MCP",
                active_node,
                rows,
            )
            if remote is not None:
                rows += [
                    "Servizio MCP da riconnettere nel progetto di destinazione:",
                    block(remote),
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
