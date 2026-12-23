"Portable technical handoff: executable graph, settings and contracts, without credentials."

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from raglab.agent_models import AGENTS
from raglab.agent_tools import connection
from raglab.embeddings import EmbeddingConfig, resolve_embedding_config
from raglab.endpoint_tools import endpoint
from raglab.generation import DEFAULT_MODEL, ConfigurationError
from raglab.graph_revisions import public_workspace_dependencies, safe_graph_snapshot, safe_node_parameters
from raglab.graph_studio import node_catalog, node_model
from raglab.graphs import Graph, graph_requires_index, node_requires_llm
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.models import Contract
from raglab.pipeline_models import split_provider_override
from raglab.providers import (
    BUILTIN_OPENROUTER_ID,
    list_providers,
    load_roles,
    public_profile,
    resolve_client_config,
)
from raglab.python_tools import get_python_tool
from raglab.runtime import option, settings
from raglab.skills_store import get_skill
from raglab.url_credentials import public_url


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
    locale: Literal["it", "en"] = "en"


def _tr(locale: str, it_text: str, en_text: str) -> str:
    return en_text if locale == "en" else it_text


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


def _sanitized_providers_section(
    store,
    *,
    used_roles: set[str],
    used_provider_ids: set[str],
) -> dict:
    profiles = []
    for profile in list_providers(store):
        if profile.id not in used_provider_ids:
            continue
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
    all_roles = load_roles(store).model_dump(mode="json")
    filtered_roles: dict = {}
    for role_name in ("generation", "embedding", "vision", "rerank"):
        if role_name not in used_roles:
            continue
        filtered_roles[f"{role_name}_provider_id"] = all_roles.get(f"{role_name}_provider_id")
        filtered_roles[f"{role_name}_model"] = all_roles.get(f"{role_name}_model")
    return {
        "roles": filtered_roles,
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


def _agent_effective_inventory(
    graph,
    node,
    values: dict,
    store,
    active_node: bool,
    rows: list[str],
    locale: str = "it",
) -> dict:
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
            rows.append(
                _tr(
                    locale,
                    f"Avviso (nodo escluso): skill `{skill_id}` non disponibile ({error}).",
                    f"Warning (excluded node): skill `{skill_id}` unavailable ({error}).",
                )
            )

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
            _tr(locale, "servizio MCP", "MCP service"),
            active_node,
            rows,
            locale=locale,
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
        ep = _load_for_node(
            endpoint,
            store,
            eid,
            _tr(locale, "tool HTTP personalizzato", "custom HTTP tool"),
            active_node,
            rows,
            locale=locale,
        )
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
        py = _load_for_node(
            get_python_tool,
            store,
            pid,
            _tr(locale, "script Python", "Python script"),
            active_node,
            rows,
            locale=locale,
        )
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


def _collect_knowledge_graphs(graph, order, base, store, locale: str = "it"):
    order_set = set(order)
    by_id = {n.id: n for n in graph.nodes}
    kgs = {}
    for node in graph.nodes:
        if node.id not in order_set or node.type != "graph_retrieve":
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
            kg = store.load_knowledge_graph(kg_id)
            kgs[kg.id] = kg
        elif target_index_id:
            try:
                kg = store.load_knowledge_graph(None, index_id=target_index_id)
                kgs[kg.id] = kg
            except ValueError:
                pass
    return list(kgs.values()), []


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


def _last_run_rows(store, run_id: str | None, locale: str = "it"):
    rows = ["", _tr(locale, "## Riepilogo ultima run", "## Last run summary"), ""]
    report = _resolve_last_run(store, run_id)
    if report is None:
        rows.append(
            _tr(
                locale,
                "Nessuna run completata disponibile nel workspace.",
                "No completed runs available in the workspace.",
            )
        )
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
        _tr(
            locale,
            f"Run `{summary['run_id']}` · stato `{summary['status']}` · "
            f"latenza `{summary['latency_ms']}` ms · "
            f"costo `{summary['cost_usd']['query_cost_usd']}` USD.",
            f"Run `{summary['run_id']}` · status `{summary['status']}` · "
            f"latency `{summary['latency_ms']}` ms · "
            f"cost `{summary['cost_usd']['query_cost_usd']}` USD.",
        )
    )
    rows.append(block(summary))
    if report.get("node_revisions") or report.get("workspace_dependencies"):
        rows.extend(
            [
                "",
                _tr(locale, "### Revisioni e dipendenze salvate", "### Saved revisions and dependencies"),
                "",
                block(
                    {
                        "effective_graph_hash": report.get("effective_graph_hash"),
                        "node_revisions": report.get("node_revisions", []),
                        "workspace_dependencies": public_workspace_dependencies(
                            report.get("workspace_dependencies") or []
                        ),
                    }
                ),
            ]
        )
    if isinstance(report.get("graph"), dict):
        rows.extend(
            [
                "",
                _tr(locale, "### Snapshot grafo della run", "### Run graph snapshot"),
                "",
                block(safe_graph_snapshot(report["graph"])),
            ]
        )
    return rows


def _load_for_node(fn, store, identifier, label, active_node, rows, locale: str = "it"):
    try:
        return fn(store, identifier)
    except ValueError as error:
        if active_node:
            raise
        rows.append(
            _tr(
                locale,
                f"Avviso (nodo escluso dal risultato): {label} `{identifier}` non disponibile ({error}).",
                f"Warning (excluded from result): {label} `{identifier}` unavailable ({error}).",
            )
        )
        return None


def _used_roles_and_providers(
    active_nodes,
    active_edges,
    used_indexes,
    uses_index: bool,
    roles,
    body,
    kgs,
    store,
) -> tuple[set[str], set[str]]:
    """Determine strictly which AI roles and provider IDs are actually used by the active result path."""
    active_types = {n.type for n in active_nodes}
    used_roles: set[str] = set()
    used_provider_ids: set[str] = set()

    if any(node_requires_llm(n, generate=body.generate) for n in active_nodes):
        used_roles.add("generation")

    if "rerank" in active_types:
        used_roles.add("rerank")

    uses_embeddings = False
    for node in active_nodes:
        params = node.parameters or {}
        if node.type == "retrieve":
            mode = params.get("mode", "bm25")
            if mode in {"dense", "hybrid"}:
                uses_embeddings = True
        elif node.type == "mmr":
            uses_embeddings = True
        elif node.type == "graph_retrieve":
            gr_cfg = GraphRetrievalConfig.model_validate(params)
            if gr_cfg.seed_mode != "lexical" or gr_cfg.chunk_mode in {"dense", "hybrid"}:
                uses_embeddings = True
        elif node.type == "graph_agent":
            uses_embeddings = True
        elif node.type in AGENTS:
            has_idx = any(e.target == node.id and e.target_port == "index" for e in active_edges)
            if (node.type == "self_rag" or has_idx) and params.get("retrieval_mode", "bm25") != "bm25":
                uses_embeddings = True
        mem = params.get("memory")
        if isinstance(mem, dict) and mem.get("strategy") in {"retrieval", "hybrid"}:
            if mem.get("retrieval_mode", "bm25") != "bm25":
                uses_embeddings = True

    if kgs:
        for kg in kgs:
            if store.find_any_vector_index(kg.id) is not None:
                uses_embeddings = True

    if uses_embeddings:
        used_roles.add("embedding")

    if uses_index:
        for idx in used_indexes:
            for doc in idx.documents:
                rep = getattr(doc, "parse_report", None) or {}
                cfg = rep.get("config") or {}
                if cfg.get("mode") in {"vision", "openrouter_pdf"} or cfg.get("image_strategy") in {
                    "caption",
                    "ocr_and_caption",
                }:
                    used_roles.add("vision")
                    pid = cfg.get("provider_id")
                    if isinstance(pid, str) and pid:
                        used_provider_ids.add(pid)

    for role_name in used_roles:
        role_pid = getattr(roles, f"{role_name}_provider_id", None)
        used_provider_ids.add(role_pid or BUILTIN_OPENROUTER_ID)

    for node in active_nodes:
        params = node.parameters or {}
        for key in ("provider_id", "reviewer_provider_id"):
            pid = params.get(key)
            if isinstance(pid, str) and pid:
                used_provider_ids.add(pid)
        mem = params.get("memory")
        if isinstance(mem, dict) and isinstance(mem.get("provider_id"), str) and mem["provider_id"]:
            used_provider_ids.add(mem["provider_id"])

    return used_roles, used_provider_ids


def technical_document(body, store):

    locale = getattr(body, "locale", "en")
    graph = body.graph.normalized()
    order = graph.validate_graph()
    active_ids = set(order)
    active_nodes = [n for n in graph.nodes if n.id in active_ids]
    active_types = {n.type for n in active_nodes}
    active_edges = [e for e in graph.edges if e.source in active_ids and e.target in active_ids]
    uses_index = graph_requires_index(graph, active_ids)

    if body.index_id:
        base = store.load_index(body.index_id)
    else:
        try:
            base = store.load_index()
        except ValueError:
            base = None
    catalog = {n["type"]: n for n in node_catalog(locale)}
    roles = load_roles(store)
    try:
        llm = resolve_client_config(store, role="generation").model_dump(
            mode="json", exclude={"api_key", "custom_headers"}
        )
    except ConfigurationError:
        llm = {
            "model": roles.generation_model or option("RAG_LLM_MODEL", DEFAULT_MODEL),
            "configuration": _tr(locale, "Credenziali da configurare", "Credentials to be configured"),
        }

    rows = [
        _tr(locale, f"# Scheda tecnica — {body.name}", f"# Technical Sheet — {body.name}"),
        "",
        _tr(locale, "## Obiettivo del documento", "## Document goal"),
        "",
        _tr(
            locale,
            "Ricostruire questa pipeline conservando il comportamento e tutte le configurazioni. "
            "Il grafo JSON in fondo è la fonte dei collegamenti.",
            "Rebuild this pipeline while preserving its exact behavior and active configuration. "
            "The JSON graph at the bottom is the source of truth for connections.",
        ),
        "",
        _tr(locale, "## Contratto di esecuzione", "## Execution contract"),
        "",
        _tr(
            locale,
            f"- Hash del grafo: `{graph.semantic_hash()}`.",
            f"- Graph hash: `{graph.semantic_hash()}`.",
        ),
        _tr(
            locale,
            f"- Nodo risultato: `{graph.result_node or order[-1]}`.",
            f"- Result node: `{graph.result_node or order[-1]}`.",
        ),
        _tr(
            locale,
            "- Ordine topologico dei nodi attivi: " + " → ".join(order) + ".",
            "- Active nodes topological order: " + " → ".join(order) + ".",
        ),
        _tr(
            locale,
            "- DAG esterno, massimo 64 nodi e 192 frecce; un solo collegamento per porta di ingresso.",
            "- Outer DAG, up to 64 nodes and 192 edges; at most one connection per input port.",
        ),
    ]
    if "answer_merge" in active_types:
        rows.append(
            _tr(
                locale,
                "- Seleziona risposta usa A se disponibile, poi B.",
                "- Answer selector picks A when available, otherwise B.",
            )
        )
    if "evidence_merge" in active_types:
        rows.append(
            _tr(
                locale,
                "- Le unioni di evidenze deduplicano i chunk.",
                "- Evidence unions deduplicate chunks.",
            )
        )
    if any(e.target_port == "model" for e in active_edges):
        rows.append(
            _tr(
                locale,
                "- La porta modello prevale sul modello locale.",
                "- The model input port overrides the local node model.",
            )
        )
    if "react_agent" in active_types:
        rows.append(
            _tr(
                locale,
                "- ReAct alterna azioni e osservazioni entro il limite di passi e chiamate strumenti.",
                "- ReAct alternates actions and observations within configured step and tool-call limits.",
            )
        )
    if "self_rag" in active_types:
        rows.append(
            _tr(
                locale,
                "- Self-RAG richiede l’indice, recupera prima della bozza e applica la critica.",
                "- Self-RAG requires an index, retrieves before drafting, and applies self-critique.",
            )
        )
    if "agent_loop" in active_types:
        rows.append(
            _tr(
                locale,
                "- Loop agentico ripete agente e revisore internamente: passa risposta, evidenze e feedback, "
                "si ferma all’accettazione o al limite configurato.",
                "- Agentic Loop repeats agent and reviewer internally: passes answer, evidence, "
                "and feedback, stopping on acceptance or configured iteration cap.",
            )
        )
    rows.append(
        _tr(
            locale,
            "- L’arresto è cooperativo prima della prossima azione; le richieste già inviate terminano "
            "normalmente.",
            "- Cancellation is cooperative before the next action; in-flight requests finish normally.",
        )
    )

    used_indexes = []
    references = [n for n in active_nodes if n.type == "index_ref"]
    if uses_index:
        rows += ["", _tr(locale, "## Documenti e versioni di indice", "## Documents and index versions"), ""]
        if not references:
            if base is not None:
                used_indexes.append(base)
                rows.append(
                    _tr(
                        locale,
                        "Indice di base del workspace: `" + base.id + "`.",
                        "Default workspace index: `" + base.id + "`.",
                    )
                )
                rows += [
                    _tr(
                        locale,
                        "Configurazione del chunking (indice di base):",
                        "Chunking configuration (default index):",
                    ),
                    block(base.chunk_config.model_dump(mode="json")),
                ]
                if parsed := _document_parse_reports(base):
                    rows += [
                        _tr(
                            locale,
                            "Configurazione e stato del parsing dei documenti:",
                            "Document parsing configuration and status:",
                        ),
                        block(parsed),
                    ]
            else:
                rows.append(
                    _tr(
                        locale,
                        "Modalità bozza: nessun indice creato nel workspace.",
                        "Draft mode: no index created in this workspace yet.",
                    )
                )
        for node in references:
            target_id = node.parameters.get("index_id")
            index = store.load_index(target_id) if target_id else base
            if index is None:
                rows += [
                    f"### {node.id}",
                    _tr(
                        locale,
                        "Modalità bozza: nessun indice associato (verrà usato l’indice attivo quando "
                        "disponibile).",
                        "Draft mode: no index attached (the active index will be used once available).",
                    ),
                ]
                continue
            used_indexes.append(index)
            rows += [
                f"### {node.id}",
                _tr(
                    locale,
                    f"Indice `{index.id}`; {len(index.documents)} documenti, {len(index.chunks)} chunk.",
                    f"Index `{index.id}`; {len(index.documents)} documents, {len(index.chunks)} chunks.",
                ),
                _tr(locale, "Documenti: ", "Documents: ") + ", ".join(d.name for d in index.documents) + ".",
                _tr(locale, "Configurazione del chunking:", "Chunking configuration:"),
                block(index.chunk_config.model_dump(mode="json")),
            ]
            if parsed := _document_parse_reports(index):
                rows += [
                    _tr(
                        locale,
                        "Configurazione e stato del parsing dei documenti:",
                        "Document parsing configuration and status:",
                    ),
                    block(parsed),
                ]
        current_settings = settings.get()
        if (store.root / "parsing-defaults.json").is_file() or (
            isinstance(current_settings, dict) and "parsing_defaults" in current_settings
        ):
            from raglab.pdf_models import current_parsing_defaults

            parsing_defaults = current_parsing_defaults(store).model_dump(mode="json")
            rows += [
                _tr(
                    locale,
                    "Configurazione predefinita di parsing (workspace):",
                    "Default parsing configuration (workspace):",
                ),
                block(parsing_defaults),
            ]

    try:
        embedding_config = resolve_embedding_config(store)
    except ConfigurationError:
        embedding_config = EmbeddingConfig.from_env()
    vision_model = roles.vision_model or (option("vision_model", "").strip() or None)

    has_graphrag_nodes = bool({"graph_retrieve", "graph_agent"} & active_types)
    kgs, kg_warnings = (
        _collect_knowledge_graphs(graph, order, base, store, locale=locale)
        if has_graphrag_nodes
        else ([], [])
    )
    if has_graphrag_nodes:
        rows += ["", _tr(locale, "## Configurazione GraphRAG", "## GraphRAG Configuration"), ""]
        rows.extend(kg_warnings)
        if not kgs:
            rows.append(
                _tr(
                    locale,
                    "Modalità bozza: nessun grafo GraphRAG costruito nel workspace.",
                    "Draft mode: no GraphRAG knowledge graph built in this workspace yet.",
                )
            )
        for kg in kgs:
            rows += [
                f"### GraphRAG `{kg.id}`",
                _tr(
                    locale,
                    f"Indice `{kg.index_id}` · implementazione `{kg.implementation}` · "
                    f"{len(kg.nodes)} nodi, {len(kg.edges)} archi, {len(kg.communities)} comunità.",
                    f"Index `{kg.index_id}` · implementation `{kg.implementation}` · "
                    f"{len(kg.nodes)} nodes, {len(kg.edges)} edges, {len(kg.communities)} communities.",
                ),
                _tr(locale, "Configurazione build GraphRAG:", "GraphRAG build configuration:"),
                block(kg.config.model_dump(mode="json")),
                _tr(locale, "Configurazione vettori GraphRAG:", "GraphRAG vector configuration:"),
                block(_kg_vector_summary(store, kg.id, embedding_config)),
            ]

    used_roles, used_provider_ids = _used_roles_and_providers(
        active_nodes, active_edges, used_indexes, uses_index, roles, body, kgs, store
    )
    providers_summary = _sanitized_providers_section(
        store, used_roles=used_roles, used_provider_ids=used_provider_ids
    )
    if providers_summary["profiles"] or providers_summary["roles"]:
        rows += [
            "",
            _tr(locale, "## Profili AI e ruoli utilizzati", "## AI Profiles and used roles"),
            "",
            block(providers_summary),
        ]

    global_summary = {
        **({"generation": llm} if "generation" in used_roles else {}),
        **({"embedding": embedding_config.model_dump(mode="json")} if "embedding" in used_roles else {}),
        **({"vision_model": vision_model} if "vision" in used_roles and vision_model else {}),
        **(
            {"execute_generate_nodes": body.generate}
            if "generate" in active_types
            else {}
        ),
        "max_api_calls": body.max_api_calls,
        "max_estimated_tokens": body.max_estimated_tokens,
    }
    rows += [
        "",
        _tr(locale, "## Modelli globali e limiti della run", "## Global models and run limits"),
        "",
        block(global_summary),
        "",
        _tr(locale, "## Nodi e configurazioni effettive", "## Nodes and effective configurations"),
        "",
    ]
    for node in active_nodes:
        active_node = True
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
        values = safe_node_parameters(values)
        rows += [
            f"### {node.id} — {definition['label']}",
            definition["description"],
            _tr(locale, "Stato nel piano: ", "Plan status: ")
            + _tr(locale, "attivo sul risultato.", "reaches result."),
            _tr(locale, "Ingressi: ", "Inputs: ")
            + "; ".join(
                f"{p}: {t}"
                + (
                    _tr(locale, " (opzionale)", " (optional)")
                    if p in definition["optional_inputs"]
                    else _tr(locale, " (obbligatorio)", " (required)")
                )
                for p, t in definition["inputs"].items()
            ),
            _tr(locale, "Uscite: ", "Outputs: ")
            + "; ".join(f"{p}: {t}" for p, t in definition["outputs"].items()),
            block(values),
        ]
        if node.type in AGENTS:
            inventory = _agent_effective_inventory(
                graph, node, values, store, active_node, rows, locale=locale
            )
            rows += [
                _tr(
                    locale,
                    "Inventario effettivo agente (inline + nodi esterni):",
                    "Effective agent inventory (inline + external nodes):",
                ),
                block(inventory),
            ]
        if node.type == "tools":
            for identifier in values.get("custom_tools", []):
                tool = _load_for_node(
                    endpoint,
                    store,
                    identifier,
                    _tr(locale, "tool HTTP personalizzato", "custom HTTP tool"),
                    active_node,
                    rows,
                    locale=locale,
                )
                if tool is None:
                    continue
                tool["url"] = public_url(tool["url"])
                rows += [
                    _tr(locale, "Tool HTTP personalizzato:", "Custom HTTP tool:"),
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
                _tr(locale, "servizio MCP", "MCP service"),
                active_node,
                rows,
                locale=locale,
            )
            if remote is not None:
                rows += [
                    _tr(
                        locale,
                        "Servizio MCP da riconnettere nel progetto di destinazione:",
                        "MCP service to reconnect in target project:",
                    ),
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
                decision_connection, store, conn_id, "decision model", active_node, rows, locale=locale
            )
            if remote is not None:
                remote["url"] = public_url(remote["url"])
                rows += [
                    _tr(locale, "Decision model da riconnettere:", "Decision model to reconnect:"),
                    block(remote),
                ]
    rows += ["", _tr(locale, "## Collegamenti espliciti", "## Explicit connections"), ""]
    rows.extend(f"- `{e.source}.{e.source_port}` → `{e.target}.{e.target_port}`." for e in active_edges)
    rows += ["", _tr(locale, "## Memoria e servizi esterni", "## Memory and external services"), ""]
    if body.conversation_id:
        session = store.load_conversation(body.conversation_id)
        if base is not None and session["index_id"] != base.id:
            raise ValueError(
                _tr(
                    locale,
                    "La conversazione non appartiene all’indice di base",
                    "Conversation does not belong to the default index",
                )
            )
        rows += [
            _tr(
                locale,
                "Politica della chat selezionata; gli override dei singoli nodi hanno precedenza:",
                "Selected chat policy; node-level overrides take precedence:",
            ),
            block(session["config"]),
        ]
    else:
        rows.append(
            _tr(
                locale,
                "Nessuna chat selezionata: non viene inclusa cronologia conversazionale.",
                "No chat selected: conversation history is excluded.",
            )
        )
    rows += [
        _tr(
            locale,
            "I prompt completi sono nei parametri dei nodi. La memoria serve da contesto e "
            "non è una fonte citabile.",
            "Full prompts live in node parameters. Memory serves as context and is not a citable source.",
        ),
        _tr(
            locale,
            "Configurare le credenziali esternamente: Provider AI configurati (es. Ollama, vLLM, OpenRouter) "
            "per generazione/embedding, TypeSafe per Jev, "
            "server locale per Laya, autorizzazioni OAuth/Bearer per MCP e token dei tool HTTP. "
            "Il documento non include token, chiavi API, client secret o contenuti della chat.",
            "Configure credentials externally: configured AI Providers (e.g., Ollama, vLLM, OpenRouter) "
            "for generation/embedding, TypeSafe for Jev, "
            "local server for Laya, OAuth/Bearer permissions for MCP, and HTTP tool tokens. "
            "This document never includes tokens, API keys, client secrets, or chat contents.",
        ),
        "",
        _tr(
            locale,
            "## Verifiche da preservare nel codice di destinazione",
            "## Verification checks to preserve in target code",
        ),
        "",
        *[
            f"{idx}. {text}"
            for idx, text in enumerate(
                [
                    _tr(
                        locale,
                        "Validare porte, configurazioni e nodi obbligatori prima dell’esecuzione.",
                        "Validate ports, configurations, and required nodes before execution.",
                    ),
                    *(
                        [
                            _tr(
                                locale,
                                "Verificare entrambi i rami dei router e l’esclusione degli agenti e "
                                "tool sui rami inattivi.",
                                "Verify both router branches and ensure agents/tools on inactive "
                                "branches are skipped.",
                            )
                        ]
                        if (active_types & {"router", "complexity_router", "condition"})
                        else []
                    ),
                    _tr(
                        locale,
                        "Verificare limiti di passi, iterazioni, chiamate e token; non sostituire "
                        "errori con risposte simulate.",
                        "Enforce step, iteration, call, and token limits; never replace errors with "
                        "mock answers.",
                    ),
                    *(
                        [
                            _tr(
                                locale,
                                "Conservare provenienza dei chunk e citazioni sul testo canonico, anche "
                                "con parent/child e sentence window.",
                                "Preserve chunk provenance and canonical-text citations, including "
                                "with parent/child and sentence window.",
                            )
                        ]
                        if uses_index
                        else []
                    ),
                    _tr(
                        locale,
                        "Registrare input/output, modello effettivo, tool chiamati, consumi "
                        "disponibili e motivo di arresto.",
                        "Log input/output, effective model, invoked tools, usage/cost when available, "
                        "and stop reason.",
                    ),
                    _tr(
                        locale,
                        "Valutare su un dataset di domande: scegliere parametri sul dev e "
                        "verificare il vincitore sul test separato.",
                        "Evaluate on a question dataset: tune parameters on dev and verify the "
                        "winner on held-out test.",
                    ),
                ],
                start=1,
            )
        ],
        "",
        _tr(locale, "## Grafo da ricostruire", "## Graph to rebuild"),
        "",
        block(safe_graph_snapshot(graph)),
    ]
    if body.include_last_run:
        rows += _last_run_rows(store, body.run_id, locale=locale)
    return "\n\n".join(rows) + "\n"


def install(app, store):
    @app.post("/api/graphs/technical-export")
    def export(body: ExportRequest):
        try:
            filename = (
                "pipeline-technical-sheet.md"
                if body.locale == "en"
                else "pipeline-scheda-tecnica.md"
            )
            return {"filename": filename, "markdown": technical_document(body, store)}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
