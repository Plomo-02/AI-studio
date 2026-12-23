"""Deploy & export Flowgraphs as Docker Compose snapshots or standalone Python projects."""

from __future__ import annotations

import io
import json
import re
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import Response
from pydantic import Field

from raglab.agent_models import AGENTS
from raglab.graph_revisions import safe_graph_snapshot
from raglab.graphs import Graph
from raglab.models import Contract, IndexSnapshot
from raglab.providers import (
    BUILTIN_OPENROUTER_ID,
    DEFAULT_GENERATION_MODEL,
    OPENROUTER_BASE_URL,
    get_provider,
    load_ai_settings,
    load_roles,
    public_profile,
)
from raglab.storage import Store, write_json
from raglab.url_credentials import public_url

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ENV_SAFE_RE = re.compile(r"[^A-Z0-9]+")

_SUPPORTED_STANDALONE_NODES = {
    "query",
    "index_ref",
    "retrieve",
    "context",
    "generate",
    "rewrite",
    "multi_query",
    "hyde",
    "mmr",
    "rerank",
    "router",
    "complexity_router",
    "tools",
    "evidence_merge",
    "answer_merge",
    "tools_merge",
    "python",
    "http",
    "condition",
    *AGENTS,
}

_PARTIAL_STANDALONE_NODES = {
    "graph_retrieve": (
        "GraphRAG (Louvain / traversal sul grafo di conoscenza) è semplificato in ricerca chunk "
        "nel codice Python standalone. Usa lo Snapshot Docker per la parità al 100%.",
        "GraphRAG (Louvain / knowledge-graph traversal) is simplified to chunk search in "
        "standalone Python. Use the Docker Snapshot for 100% parity.",
    ),
    "graph_agent": (
        "L'agente GraphRAG è omesso nella versione Python standalone. Usa lo Snapshot Docker.",
        "GraphRAG planner agent is omitted in standalone Python. Use the Docker Snapshot.",
    ),
    "mcp_tools": (
        "Le connessioni MCP (HTTP/stdio) richiedono il runtime AI Studio per discovery e auth. "
        "In Python standalone sono aggiunti solo stub. Usa lo Snapshot Docker per la parità al 100%.",
        "MCP connections (HTTP/stdio) require the AI Studio runtime for discovery and auth. "
        "Standalone Python emits stubs only. Use the Docker Snapshot for 100% parity.",
    ),
    "decision": (
        "Il nodo Decision (Jev/Laya) richiede una connessione dedicata; in Python standalone "
        "è semplificato. Usa lo Snapshot Docker per la parità al 100%.",
        "The Decision node (Jev/Laya) requires its dedicated connection and is simplified in "
        "standalone Python. Use the Docker Snapshot for 100% parity.",
    ),
    "repeat": (
        "Il ciclo `repeat` annidato non viene compilato automaticamente in Python standalone. "
        "Usa lo Snapshot Docker per la parità al 100%.",
        "Nested `repeat` loops are not automatically compiled in standalone Python. "
        "Use the Docker Snapshot for 100% parity.",
    ),
}

_CORE_RUNTIME_DEPS = [
    "pydantic>=2.9,<3",
    "httpx>=0.27,<1",
    "tokenizers>=0.20,<1",
    "pypdf>=5,<7",
    "python-dotenv>=1,<2",
    "fastapi>=0.115,<1",
    "uvicorn>=0.32,<1",
    "numpy>=2,<3",
    "networkx>=3.4,<4",
    "cryptography>=44,<48",
    "python-multipart>=0.0.20,<1",
    "pdfplumber>=0.11,<1",
    "pypdfium2>=4.30,<6",
    "pillow>=11,<13",
    "jsonschema>=4.23,<5",
    "langgraph>=1.0,<2",
    "langgraph-checkpoint-sqlite>=3,<4",
    "python-docx>=1.1,<2",
    "openpyxl>=3.1,<4",
    "python-pptx>=1.0,<2",
    "beautifulsoup4>=4.12,<5",
]


class DeployPreviewRequest(Contract):
    name: str = Field(default="ai-studio-agent", max_length=100)
    graph: Graph
    index_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    service_name: str | None = Field(default=None, max_length=64)
    port: int = Field(default=8080, ge=1024, le=65535)
    include_corpus: bool = True
    enable_ingest: bool = True
    include_tokenizer: bool = True
    locale: Literal["it", "en"] = "en"


class DockerBundleRequest(DeployPreviewRequest):
    pass


class PythonBundleRequest(Contract):
    name: str = Field(default="ai-studio-agent", max_length=100)
    graph: Graph
    index_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    service_name: str | None = Field(default=None, max_length=64)
    port: int = Field(default=8080, ge=1024, le=65535)
    enable_ingest: bool = True
    locale: Literal["it", "en"] = "en"


def _tr(locale: str, it_text: str, en_text: str) -> str:
    return en_text if locale == "en" else it_text


def _slugify(raw: str | None, fallback: str = "ai-studio-agent") -> str:
    cleaned = _SLUG_RE.sub("-", (raw or "").strip().lower()).strip("-")
    if not cleaned:
        return fallback
    cleaned = cleaned[:48].rstrip("-")
    if not cleaned or not cleaned[0].isalnum():
        return fallback
    return cleaned


def _env_key(raw: str) -> str:
    cleaned = _ENV_SAFE_RE.sub("_", raw.strip().upper()).strip("_")
    return cleaned or "CUSTOM"


def _is_local_url(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return host in {"127.0.0.1", "localhost", "::1"} or host.endswith(".localhost")


def _walk_nodes(graph_dict: dict[str, Any]):
    """Yield every node dict in the graph including nested strategy_graph / body_graph nodes."""
    for node in graph_dict.get("nodes") or ():
        if not isinstance(node, dict):
            continue
        yield node
        params = node.get("parameters") or {}
        if not isinstance(params, dict):
            continue
        for key in ("strategy_graph", "body_graph"):
            nested = params.get(key)
            if isinstance(nested, dict) and isinstance(nested.get("nodes"), list):
                yield from _walk_nodes(nested)


def _collect_artifact_hashes(value: Any, found: set[str], src_store: Store) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _collect_artifact_hashes(item, found, src_store)
    elif isinstance(value, list):
        for item in value:
            _collect_artifact_hashes(item, found, src_store)
    elif isinstance(value, str) and _HEX64_RE.fullmatch(value):
        if (src_store.artifacts / value).is_file():
            found.add(value)


def _resolve_active_index(store: Store, requested_index_id: str | None) -> IndexSnapshot | None:
    if requested_index_id:
        try:
            return store.load_index(requested_index_id)
        except ValueError:
            return None
    try:
        return store.load_index()
    except ValueError:
        return None


def analyze_graph_for_deploy(
    store: Store,
    graph: Graph,
    *,
    name: str = "ai-studio-agent",
    service_name: str | None = None,
    port: int = 8080,
    index_id: str | None = None,
    include_corpus: bool = True,
    enable_ingest: bool = True,
    include_tokenizer: bool = True,
    tokenizer_dir: Path | None = None,
    locale: str = "en",
) -> dict[str, Any]:
    """Validate, normalize, and collect every resource referenced by a query Flowgraph."""
    normalized = graph.normalized()
    if normalized.kind != "query":
        raise ValueError(
            _tr(
                locale,
                "Esporta / Deploy supporta soltanto grafi di tipo query.",
                "Export / Deploy supports query Flowgraphs only.",
            )
        )
    normalized.validate_graph(locale=locale)
    safe_graph = safe_graph_snapshot(normalized)
    slug = _slugify(service_name or name)

    all_nodes = list(_walk_nodes(safe_graph))
    node_types = sorted({str(n.get("type") or "") for n in all_nodes if n.get("type")})

    active_index = _resolve_active_index(store, index_id)
    active_index_id = active_index.id if active_index else None

    index_ids: list[str] = []
    if active_index_id:
        index_ids.append(active_index_id)

    requires_embeddings = False
    uses_knowledge_graph = False
    needs_local_execution = False
    has_strategy_graph = False

    roles = load_roles(store)
    provider_ids: list[str] = []

    def add_unique(target: list[str], value: str | None) -> None:
        if value and value not in target:
            target.append(value)

    for role_pid in (
        roles.generation_provider_id,
        roles.embedding_provider_id,
        roles.vision_provider_id,
        roles.rerank_provider_id,
    ):
        add_unique(provider_ids, role_pid)

    skill_ids: list[str] = []
    python_tool_ids: list[str] = []
    endpoint_tool_ids: list[str] = []
    mcp_connection_ids: list[str] = []
    decision_connection_ids: list[str] = []

    for node in all_nodes:
        ntype = str(node.get("type") or "")
        params = node.get("parameters") or {}
        if not isinstance(params, dict):
            params = {}

        if isinstance(params.get("strategy_graph"), dict):
            has_strategy_graph = True

        for pkey in ("provider_id", "embedding_provider_id", "rerank_provider_id", "reviewer_provider_id"):
            val = params.get(pkey)
            if isinstance(val, str) and val.strip():
                add_unique(provider_ids, val.strip())

        if ntype == "index_ref":
            ref_id = params.get("index_id")
            if isinstance(ref_id, str) and _HEX64_RE.fullmatch(ref_id):
                add_unique(index_ids, ref_id)

        if ntype == "retrieve" and str(params.get("mode") or "bm25") != "bm25":
            requires_embeddings = True
        if ntype == "mmr":
            requires_embeddings = True
        if ntype in {"graph_retrieve", "graph_agent"}:
            uses_knowledge_graph = True
            requires_embeddings = True
        if ntype == "rewrite":
            mem = params.get("memory") or {}
            if (
                isinstance(mem, dict)
                and mem.get("strategy") in {"retrieval", "hybrid"}
                and mem.get("retrieval_mode", "hybrid") != "bm25"
            ):
                requires_embeddings = True

        if ntype == "python":
            needs_local_execution = True
        if ntype == "http":
            ep_id = params.get("endpoint_id")
            if isinstance(ep_id, str) and _HEX32_RE.fullmatch(ep_id):
                add_unique(endpoint_tool_ids, ep_id)
        if ntype == "tools":
            for tid in params.get("custom_tools") or ():
                if isinstance(tid, str) and _HEX32_RE.fullmatch(tid):
                    add_unique(endpoint_tool_ids, tid)
        if ntype == "mcp_tools":
            cid = params.get("connection_id")
            if isinstance(cid, str) and _HEX32_RE.fullmatch(cid):
                add_unique(mcp_connection_ids, cid)
        if ntype == "decision":
            cid = params.get("connection_id")
            if isinstance(cid, str) and _HEX32_RE.fullmatch(cid):
                add_unique(decision_connection_ids, cid)

        if ntype in AGENTS:
            for item in params.get("skills") or ():
                if isinstance(item, dict) and isinstance(item.get("skill_id"), str):
                    if _HEX32_RE.fullmatch(item["skill_id"]):
                        add_unique(skill_ids, item["skill_id"])
            tools_spec = params.get("tools") or {}
            if isinstance(tools_spec, dict):
                for eid in tools_spec.get("custom_endpoint_tools") or ():
                    if isinstance(eid, str) and _HEX32_RE.fullmatch(eid):
                        add_unique(endpoint_tool_ids, eid)
                for pid in tools_spec.get("custom_python_tools") or ():
                    if isinstance(pid, str) and _HEX32_RE.fullmatch(pid):
                        add_unique(python_tool_ids, pid)
                        needs_local_execution = True
            for conn in params.get("mcp_connections") or ():
                if isinstance(conn, dict) and isinstance(conn.get("connection_id"), str):
                    if _HEX32_RE.fullmatch(conn["connection_id"]):
                        add_unique(mcp_connection_ids, conn["connection_id"])

    if not provider_ids:
        add_unique(provider_ids, BUILTIN_OPENROUTER_ID)

    # Gather index metadata
    index_summaries: list[dict[str, Any]] = []
    valid_index_ids: list[str] = []
    total_documents = 0
    total_chunks = 0
    vector_index_count = 0
    knowledge_graph_count = 0
    with store.connection() as db:
        for idx_id in index_ids:
            try:
                snap = store.load_index(idx_id)
            except ValueError:
                continue
            valid_index_ids.append(idx_id)
            vec_count = db.execute(
                "SELECT COUNT(*) FROM vector_indexes WHERE index_id=?", (idx_id,)
            ).fetchone()[0]
            kg_row = db.execute(
                "SELECT value FROM settings WHERE key=?", (f"knowledge:{idx_id}",)
            ).fetchone()
            has_kg = bool(kg_row and kg_row[0])
            index_summaries.append(
                {
                    "id": idx_id,
                    "name": store.get_index_name(idx_id),
                    "documents": len(snap.documents),
                    "chunks": len(snap.chunks),
                    "has_vectors": vec_count > 0,
                    "vector_count": vec_count,
                    "has_knowledge_graph": has_kg,
                }
            )
            total_documents += len(snap.documents)
            total_chunks += len(snap.chunks)
            vector_index_count += vec_count
            if has_kg:
                knowledge_graph_count += 1

    # Gather sanitized provider metadata & env vars
    env_vars: list[dict[str, Any]] = [
        {
            "name": "AGENT_API_KEY",
            "description": _tr(
                locale,
                "Opzionale: se impostata, protegge /invoke, /chat e /ingest con Bearer token.",
                "Optional: when set, protects /invoke, /chat, and /ingest with Bearer auth.",
            ),
            "required": False,
            "default_value": "",
        }
    ]
    seen_env = {"AGENT_API_KEY"}

    def add_env(var_name: str, description: str, *, required: bool = False, default: str = "") -> None:
        if var_name in seen_env:
            return
        seen_env.add(var_name)
        env_vars.append(
            {
                "name": var_name,
                "description": description,
                "required": required,
                "default_value": default,
            }
        )

    providers_summary: list[dict[str, Any]] = []
    has_local_provider = False
    for pid in provider_ids:
        try:
            profile = get_provider(store, pid, private=False)
        except ValueError:
            continue
        pub = public_profile(profile)
        clean_url = public_url(pub.get("base_url") or "")
        is_local = _is_local_url(clean_url)
        if is_local:
            has_local_provider = True
        env_key_var = None
        env_url_var = None
        if profile.kind == "openrouter":
            env_key_var = "OPENROUTER_API_KEY"
            add_env(
                "OPENROUTER_API_KEY",
                _tr(
                    locale,
                    "Chiave API OpenRouter per il profilo predefinito.",
                    "OpenRouter API key for the default provider profile.",
                ),
                required=True,
                default="",
            )
        else:
            upper = _env_key(profile.id)
            env_key_var = f"PROVIDER_{upper}_API_KEY"
            if profile.kind == "ollama":
                env_url_var = "OLLAMA_BASE_URL"
                add_env(
                    "OLLAMA_BASE_URL",
                    _tr(
                        locale,
                        "URL di Ollama (in Docker usa host.docker.internal per raggiungere l'host).",
                        "Ollama URL (inside Docker use host.docker.internal to reach host).",
                    ),
                    required=False,
                    default="",
                )
            elif "vllm" in profile.name.lower() or "vllm" in profile.id.lower():
                env_url_var = "VLLM_BASE_URL"
                add_env(
                    "VLLM_BASE_URL",
                    _tr(
                        locale,
                        "URL di vLLM (in Docker usa host.docker.internal per raggiungere l'host).",
                        "vLLM URL (inside Docker use host.docker.internal to reach host).",
                    ),
                    required=False,
                    default="",
                )
            else:
                env_url_var = f"PROVIDER_{upper}_BASE_URL"
                add_env(
                    env_url_var,
                    _tr(
                        locale,
                        f"Override URL base per il profilo «{profile.name}».",
                        f"Base URL override for provider «{profile.name}».",
                    ),
                    required=False,
                    default="",
                )
            if profile.kind == "openai_compatible" or pub.get("has_api_key"):
                add_env(
                    env_key_var,
                    _tr(
                        locale,
                        f"API key per il profilo «{profile.name}» (opzionale se locale senza auth).",
                        f"API key for provider «{profile.name}» (optional if local unauthenticated).",
                    ),
                    required=False,
                    default="",
                )
        providers_summary.append(
            {
                "id": profile.id,
                "name": profile.name,
                "kind": profile.kind,
                "base_url": clean_url,
                "is_local": is_local,
                "needs_api_key_env": profile.kind == "openrouter" or bool(pub.get("has_api_key")),
                "env_var": env_key_var,
                "url_env_var": env_url_var,
            }
        )

    # Check MCP stdio execution and tool/connection secret env vars
    for cid in mcp_connection_ids:
        path = store.root / ".mcp-connections" / f"{cid}.json"
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if raw.get("transport") == "stdio":
            needs_local_execution = True
        if raw.get("secret"):
            ename = _env_key(str(raw.get("name") or cid[:8]))
            add_env(
                f"MCP_{ename}_TOKEN",
                _tr(
                    locale,
                    f"Bearer token per connessione MCP «{raw.get('name', cid[:8])}».",
                    f"Bearer token for MCP connection «{raw.get('name', cid[:8])}».",
                ),
            )

    for eid in endpoint_tool_ids:
        path = store.root / ".endpoint-tools" / f"{eid}.json"
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if raw.get("secret"):
            ename = _env_key(str(raw.get("name") or eid[:8]))
            add_env(
                f"ENDPOINT_{ename}_TOKEN",
                _tr(
                    locale,
                    f"Bearer token per tool HTTP «{raw.get('name', eid[:8])}».",
                    f"Bearer token for HTTP tool «{raw.get('name', eid[:8])}».",
                ),
            )

    for did in decision_connection_ids:
        path = store.root / ".decision-connections" / f"{did}.json"
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if raw.get("secret"):
            ename = _env_key(str(raw.get("name") or did[:8]))
            add_env(
                f"DECISION_{ename}_TOKEN",
                _tr(
                    locale,
                    f"Token per connessione decision «{raw.get('name', did[:8])}».",
                    f"Token for decision connection «{raw.get('name', did[:8])}».",
                ),
            )

    if needs_local_execution:
        add_env(
            "RAG_ALLOW_LOCAL_EXECUTION",
            _tr(
                locale,
                "Abilita esecuzione nodi/tool Python e MCP stdio (1=attivo, 0=disattivo).",
                "Enable Python nodes/tools and MCP stdio execution (1=on, 0=off).",
            ),
            default="1",
        )
    if has_local_provider:
        add_env(
            "RAG_ALLOW_PRIVATE_PROVIDER_HOSTS",
            _tr(
                locale,
                "Consente host privati/host.docker.internal per Ollama/vLLM in Docker.",
                "Allow private/host.docker.internal hosts for Ollama/vLLM inside Docker.",
            ),
            default="true",
        )

    tok_available = bool(
        tokenizer_dir
        and (tokenizer_dir / "manifest.json").is_file()
        and (tokenizer_dir / "tokenizer.json").is_file()
    )

    default_chunk_config = (
        active_index.chunk_config.model_dump(mode="json") if active_index else None
    )

    return {
        "name": name.strip() or "ai-studio-agent",
        "slug": slug,
        "port": port,
        "graph": safe_graph,
        "node_count": len(all_nodes),
        "edge_count": len(safe_graph.get("edges") or ()),
        "node_types": node_types,
        "active_index_id": active_index_id,
        "index_ids": valid_index_ids,
        "indexes": index_summaries,
        "total_documents": total_documents,
        "total_chunks": total_chunks,
        "vector_index_count": vector_index_count,
        "knowledge_graph_count": knowledge_graph_count,
        "requires_embeddings": requires_embeddings,
        "uses_knowledge_graph": uses_knowledge_graph,
        "has_strategy_graph": has_strategy_graph,
        "needs_local_execution": needs_local_execution,
        "has_local_provider": has_local_provider,
        "provider_ids": provider_ids,
        "providers": providers_summary,
        "skill_ids": skill_ids,
        "python_tool_ids": python_tool_ids,
        "endpoint_tool_ids": endpoint_tool_ids,
        "mcp_connection_ids": mcp_connection_ids,
        "decision_connection_ids": decision_connection_ids,
        "default_chunk_config": default_chunk_config,
        "include_corpus": include_corpus,
        "enable_ingest": enable_ingest,
        "include_tokenizer": include_tokenizer,
        "tokenizer_bundled_available": tok_available,
        "env_vars": env_vars,
        "locale": locale,
    }


def _copy_sanitized_providers(src_store: Store, dst_root: Path, provider_ids: list[str]) -> None:
    src_dir = src_store.root / ".providers"
    dst_dir = dst_root / ".providers"
    dst_dir.mkdir(parents=True, exist_ok=True)
    # Never copy master.key!
    target_ids = set(provider_ids)
    target_ids.add(BUILTIN_OPENROUTER_ID)
    for pid in sorted(target_ids):
        try:
            profile = get_provider(src_store, pid, private=False)
        except ValueError:
            continue
        clean_url = public_url(profile.base_url)
        if not clean_url:
            clean_url = profile.base_url
        payload = profile.model_dump(mode="json", exclude={"api_key", "custom_headers"})
        payload["base_url"] = clean_url
        payload["encrypted_api_key"] = ""
        payload["encrypted_headers"] = ""
        write_json(dst_dir / f"{profile.id}.json", payload)

    roles_path = src_dir / "roles.json"
    if roles_path.is_file():
        write_json(dst_dir / "roles.json", load_roles(src_store).model_dump(mode="json"))
    settings_path = src_dir / "settings.json"
    if settings_path.is_file():
        write_json(dst_dir / "settings.json", load_ai_settings(src_store).model_dump(mode="json"))


def _copy_sanitized_resources(src_store: Store, dst_root: Path, analysis: dict[str, Any]) -> None:
    # Skills (no credentials)
    if analysis["skill_ids"]:
        dst_skills = dst_root / ".skills"
        dst_skills.mkdir(parents=True, exist_ok=True)
        for sid in analysis["skill_ids"]:
            src_file = src_store.root / ".skills" / f"{sid}.json"
            if src_file.is_file():
                shutil.copy2(src_file, dst_skills / f"{sid}.json")

    # Python tools (no credentials)
    if analysis["python_tool_ids"]:
        dst_py = dst_root / ".python-tools"
        dst_py.mkdir(parents=True, exist_ok=True)
        for pid in analysis["python_tool_ids"]:
            src_file = src_store.root / ".python-tools" / f"{pid}.json"
            if src_file.is_file():
                shutil.copy2(src_file, dst_py / f"{pid}.json")

    # Endpoint tools (scrub secrets & URL credentials)
    if analysis["endpoint_tool_ids"]:
        dst_ep = dst_root / ".endpoint-tools"
        dst_ep.mkdir(parents=True, exist_ok=True)
        for eid in analysis["endpoint_tool_ids"]:
            src_file = src_store.root / ".endpoint-tools" / f"{eid}.json"
            if not src_file.is_file():
                continue
            try:
                raw = json.loads(src_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            raw["url"] = public_url(str(raw.get("url") or ""))
            raw["secret"] = ""
            raw["url_secret"] = ""
            raw.pop("token", None)
            write_json(dst_ep / f"{eid}.json", raw)

    # MCP connections (scrub secrets, oauth_secret, encrypted_env, raw env values)
    if analysis["mcp_connection_ids"]:
        dst_mcp = dst_root / ".mcp-connections"
        dst_mcp.mkdir(parents=True, exist_ok=True)
        for cid in analysis["mcp_connection_ids"]:
            src_file = src_store.root / ".mcp-connections" / f"{cid}.json"
            if not src_file.is_file():
                continue
            try:
                raw = json.loads(src_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            if raw.get("url"):
                raw["url"] = public_url(str(raw["url"]))
            raw["secret"] = ""
            raw.pop("token", None)
            raw.pop("oauth_secret", None)
            raw.pop("env_encrypted", None)
            raw.pop("encrypted_env", None)
            if "env" in raw and isinstance(raw["env"], dict):
                raw["env"] = {k: "" for k in raw["env"]}
            write_json(dst_mcp / f"{cid}.json", raw)

    # Decision connections (scrub secret)
    if analysis["decision_connection_ids"]:
        dst_dec = dst_root / ".decision-connections"
        dst_dec.mkdir(parents=True, exist_ok=True)
        for did in analysis["decision_connection_ids"]:
            src_file = src_store.root / ".decision-connections" / f"{did}.json"
            if not src_file.is_file():
                continue
            try:
                raw = json.loads(src_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            raw["url"] = public_url(str(raw.get("url") or ""))
            raw["secret"] = ""
            raw.pop("token", None)
            write_json(dst_dec / f"{did}.json", raw)


def _copy_artifact_if_present(src_store: Store, dst_store: Store, artifact_hash: str) -> None:
    if not _HEX64_RE.fullmatch(artifact_hash):
        return
    src_path = src_store.artifacts / artifact_hash
    if not src_path.is_file():
        return
    dst_path = dst_store.artifacts / artifact_hash
    if dst_path.exists():
        return
    dst_store.put_bytes(src_store.read_bytes(artifact_hash))


def _build_pruned_snapshot_workspace(
    src_store: Store,
    dst_workspace: Path,
    analysis: dict[str, Any],
) -> None:
    """Create a pruned, secret-free Store snapshot containing only resources needed to run."""
    dst_store = Store(dst_workspace)
    exported_index_ids: list[str] = []

    if analysis["include_corpus"]:
        # Copy indexes + referenced document/image artifacts
        for idx_id in analysis["index_ids"]:
            try:
                snap = src_store.load_index(idx_id)
            except ValueError:
                continue
            refs: set[str] = set()
            _collect_artifact_hashes(snap.model_dump(mode="json"), refs, src_store)
            for ref in refs:
                _copy_artifact_if_present(src_store, dst_store, ref)
            dst_store.save_index(snap)
            exported_index_ids.append(idx_id)

        if analysis["active_index_id"] in exported_index_ids:
            dst_store.activate_index(analysis["active_index_id"])

        # Copy filtered index-names.json
        src_names = src_store.load_index_names()
        filtered_names = {k: v for k, v in src_names.items() if k in exported_index_ids}
        if filtered_names:
            write_json(dst_workspace / "index-names.json", filtered_names)

        # Copy vector indexes + knowledge graphs for exported indexes
        all_vector_owner_ids = list(exported_index_ids)
        with src_store.connection() as src_db:
            for idx_id in exported_index_ids:
                kg_setting = src_db.execute(
                    "SELECT value FROM settings WHERE key=?", (f"knowledge:{idx_id}",)
                ).fetchone()
                if not kg_setting or not kg_setting[0]:
                    continue
                kg_id = kg_setting[0]
                try:
                    kg = src_store.load_knowledge_graph(kg_id, index_id=idx_id)
                except ValueError:
                    continue
                dst_store.save_knowledge_graph(kg)
                dst_store.activate_knowledge_graph(kg.id)
                all_vector_owner_ids.append(kg.id)

            for owner_id in all_vector_owner_ids:
                rows = src_db.execute(
                    "SELECT index_id, config_hash, artifact_hash FROM vector_indexes WHERE index_id=?",
                    (owner_id,),
                ).fetchall()
                for v_idx_id, v_cfg_hash, v_art_hash in rows:
                    try:
                        manifest = src_store.get_json(v_art_hash)
                    except (ValueError, OSError):
                        continue
                    refs = set()
                    _collect_artifact_hashes(manifest, refs, src_store)
                    for ref in refs:
                        _copy_artifact_if_present(src_store, dst_store, ref)
                    dst_store.save_vector_index(v_idx_id, v_cfg_hash, manifest)

            # Copy matching embedding cache entries for exported chunk ids so append ingests reuse cache
            if exported_index_ids:
                emb_rows = src_db.execute("SELECT cache_key, artifact_hash FROM embedding_cache").fetchall()
                # Limit blindly copying huge unrelated caches: only copy when corpus is included and <= 50000
                if len(emb_rows) <= 50000:
                    for c_key, c_art_hash in emb_rows:
                        try:
                            cached = src_store.get_json(c_art_hash)
                        except (ValueError, OSError):
                            continue
                        if isinstance(cached, dict) and isinstance(cached.get("vector_artifact"), str):
                            _copy_artifact_if_present(src_store, dst_store, cached["vector_artifact"])
                        dst_store.cache_embedding(c_key, cached)

    # Always preserve embedding-dims:* settings so local embeddings keep auto-detected dimensions
    with src_store.connection() as src_db:
        dim_rows = src_db.execute(
            "SELECT key, value FROM settings WHERE key LIKE 'embedding-dims:%'"
        ).fetchall()
    if dim_rows:
        with dst_store.connection() as dst_db:
            for key, value in dim_rows:
                dst_db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, value))

    # Preserve parsing defaults and saved ingestion pipelines for POST /ingest
    for filename in ("parsing-defaults.json", "ingestion-pipelines.json"):
        src_file = src_store.root / filename
        if src_file.is_file():
            shutil.copy2(src_file, dst_workspace / filename)

    _copy_sanitized_providers(src_store, dst_workspace, analysis["provider_ids"])
    _copy_sanitized_resources(src_store, dst_workspace, analysis)


_AGPL_NOTICE_FALLBACK = (
    "AI Studio — Copyright (c) 2026 Filippo Piombino.\n"
    "Licensed under the GNU Affero General Public License v3.0 (AGPL-3.0-only).\n"
    "Full license text: https://www.gnu.org/licenses/agpl-3.0.en.html\n"
    "Dual commercial licensing: see COMMERCIAL.md at https://github.com/Plomo-02/AI-studio\n"
)


def _resolve_repo_file(filename: str) -> Path | None:
    """Locate a root-level repository file (e.g. LICENSE, COMMERCIAL.md) when present."""
    for base in (Path(__file__).resolve().parents[2], Path.cwd()):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    return None


def _generate_runtime_pyproject() -> str:
    deps = ",\n".join(f'  "{d}"' for d in _CORE_RUNTIME_DEPS)
    return (
        "[build-system]\n"
        'requires = ["hatchling>=1.27,<2"]\n'
        'build-backend = "hatchling.build"\n\n'
        "[project]\n"
        'name = "rag-agent-lab"\n'
        'version = "0.1.0"\n'
        'description = "AI Studio headless runtime"\n'
        'license = "AGPL-3.0-only"\n'
        'authors = [{ name = "Filippo Piombino" }]\n'
        'requires-python = ">=3.12,<3.13"\n'
        f"dependencies = [\n{deps},\n]\n\n"
        "[project.scripts]\n"
        'raglab = "raglab.cli:main"\n\n'
        "[tool.hatch.build.targets.wheel]\n"
        'packages = ["src/raglab"]\n'
    )


def _generate_server_py() -> str:
    return '''"""Headless production API server generated by AI Studio.

Endpoints:
- GET  /health  (public, used by Docker healthcheck)
- POST /invoke  (stateless query against the frozen Flowgraph)
- POST /chat    (multi-turn conversational query with persistent memory)
- POST /ingest  (optional live document ingestion, enabled via agent_manifest.json)
"""

from __future__ import annotations

import hmac
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from raglab.chunking import TokenCounter, chunk_document
from raglab.chunking_service import make_snapshot
from raglab.embeddings import OpenRouterEmbedder, prepare_vectors, resolve_embedding_config
from raglab.generation import ConfigurationError, GenerationError
from raglab.graphs import Graph, default_graphs
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.parsing import DOCUMENT_SUFFIXES, MAX_FILE_BYTES, parse_file
from raglab.providers import (
    AIProviderUpdate,
    list_providers,
    update_provider,
)
from raglab.service import load_counter, query
from raglab.storage import Store, write_json


class InvokeRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    generate: bool = True
    max_api_calls: int = Field(default=12, ge=1, le=30)
    max_estimated_tokens: int = Field(default=100000, ge=1000, le=500000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = Field(default=None, max_length=64)
    generate: bool = True
    max_api_calls: int = Field(default=12, ge=1, le=30)
    max_estimated_tokens: int = Field(default=100000, ge=1000, le=500000)


def _env_key(raw: str) -> str:
    chars = [ch if ch.isalnum() else "_" for ch in raw.strip().upper()]
    return "_".join(part for part in "".join(chars).split("_") if part) or "CUSTOM"


def _rewrite_localhost(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").lower().rstrip(".")
    if host not in {"127.0.0.1", "localhost", "::1"}:
        return url
    netloc = "host.docker.internal"
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _apply_env_overrides(store: Store) -> None:
    """Apply env-var API keys, base URLs, and Docker localhost rewriting idempotently."""
    in_docker = os.environ.get("DOCKER_CONTAINER", "").strip() in {"1", "true", "yes"} or (
        os.environ.get("REWRITE_LOCALHOST_TO_HOST_DOCKER_INTERNAL", "").strip().lower()
        in {"1", "true", "yes"}
    )
    ollama_override = os.environ.get("OLLAMA_BASE_URL", "").strip()
    vllm_override = os.environ.get("VLLM_BASE_URL", "").strip()

    for profile in list_providers(store):
        upper = _env_key(profile.id)
        patch: dict[str, Any] = {}
        key_val = os.environ.get(f"PROVIDER_{upper}_API_KEY", "").strip()
        if profile.kind == "openrouter":
            or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
            if or_key:
                key_val = or_key
        if key_val:
            patch["api_key"] = key_val

        url_override = os.environ.get(f"PROVIDER_{upper}_BASE_URL", "").strip()
        if not url_override and profile.kind == "ollama" and ollama_override:
            url_override = ollama_override
        elif (
            not url_override
            and ("vllm" in profile.name.lower() or "vllm" in profile.id.lower())
            and vllm_override
        ):
            url_override = vllm_override
        elif not url_override and in_docker:
            rewritten = _rewrite_localhost(profile.base_url)
            if rewritten != profile.base_url:
                url_override = rewritten

        if url_override and url_override != profile.base_url:
            patch["base_url"] = url_override

        if patch:
            try:
                update_provider(
                    store,
                    profile.id,
                    AIProviderUpdate.model_validate(patch),
                    allow_private_hosts=True,
                )
            except ValueError:
                pass

    # Optional token injection for sanitized endpoint/mcp/decision configs
    for folder, prefix in (
        (".endpoint-tools", "ENDPOINT_"),
        (".mcp-connections", "MCP_"),
        (".decision-connections", "DECISION_"),
    ):
        directory = store.root / folder
        if not directory.is_dir():
            continue
        for json_file in sorted(directory.glob("*.json")):
            try:
                data = json.loads(json_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            env_name = f"{prefix}{_env_key(str(data.get('name') or json_file.stem))}_TOKEN"
            token = os.environ.get(env_name, "").strip()
            if token:
                from raglab.secrets import SecretStore

                secret_store = SecretStore(directory / "master.key")
                data["secret"] = secret_store.encrypt(token)
                write_json(json_file, data)


def _rebind_index_ref(graph_dict: dict[str, Any], original_id: str | None, active_id: str | None) -> dict:
    """Rebind pinned index_ref pointing to the original snapshot index after POST /ingest updates it."""
    if not original_id or not active_id or original_id == active_id:
        return graph_dict
    cloned = json.loads(json.dumps(graph_dict))

    def _walk(g: dict[str, Any]) -> None:
        for node in g.get("nodes") or ():
            params = node.get("parameters") or {}
            if node.get("type") == "index_ref" and params.get("index_id") == original_id:
                params["index_id"] = active_id
            for key in ("strategy_graph", "body_graph"):
                if isinstance(params.get(key), dict):
                    _walk(params[key])

    _walk(cloned)
    return cloned


def _verify_auth(authorization: Annotated[str | None, Header()] = None) -> None:
    expected = os.environ.get("AGENT_API_KEY", "").strip()
    if not expected:
        return
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing or invalid Authorization Bearer token")
    provided = authorization[7:].strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(401, "Invalid API key")


def _format_report(report: dict[str, Any]) -> dict[str, Any]:
    answer_obj = report.get("answer") or {}
    pipeline = report.get("pipeline") or {}
    return {
        "run_id": report.get("run_id"),
        "status": report.get("status"),
        "answer": answer_obj.get("text") if isinstance(answer_obj, dict) else None,
        "abstained": bool(answer_obj.get("abstained", False)) if isinstance(answer_obj, dict) else False,
        "citations": report.get("context_citations", []),
        "retrieved_count": len(report.get("retrieved") or ()),
        "duration_ms": report.get("duration_ms"),
        "cost_usd": pipeline.get("cost_reported_usd", report.get("cost")),
        "error": report.get("error"),
    }


def create_deployed_app(
    base_dir: Path | None = None,
    *,
    generator=None,
    embedder=None,
    task_generator=None,
    reranker=None,
    counter: TokenCounter | None = None,
) -> FastAPI:
    root = (base_dir or Path(__file__).resolve().parent).resolve()
    manifest_path = root / "agent_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    snapshot_dir = Path(os.environ.get("AGENT_SNAPSHOT_DIR", str(root / "snapshot")))
    data_dir = Path(os.environ.get("AGENT_DATA_DIR", str(root / "data")))
    runtime_workspace = data_dir / "workspace"
    tokenizer_dir = Path(os.environ.get("AGENT_TOKENIZER_DIR", str(snapshot_dir / "tokenizer")))

    src_workspace = snapshot_dir / "workspace"
    if not (runtime_workspace / "metadata.sqlite3").is_file() and src_workspace.is_dir():
        runtime_workspace.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_workspace, runtime_workspace, dirs_exist_ok=True)

    store = Store(runtime_workspace)
    _apply_env_overrides(store)

    ingest_lock = threading.Lock()
    mem_history: dict[str, list[dict[str, str]]] = {}
    enable_ingest = bool(manifest.get("enable_ingest", True)) or (
        os.environ.get("ENABLE_INGEST", "").strip().lower() in {"1", "true", "yes"}
    )

    def _get_counter() -> TokenCounter:
        if counter is not None:
            return counter
        return load_counter(tokenizer_dir)

    def _active_index():
        try:
            return store.load_index()
        except ValueError:
            return None

    def _rebind_graph(graph_dict: dict[str, Any], orig_id: str | None, active_id: str | None) -> dict:
        return _rebind_index_ref(graph_dict, orig_id, active_id)

    def _run_query(
        question: str,
        *,
        generate: bool,
        max_api_calls: int,
        max_estimated_tokens: int,
        conversation_id: str | None = None,
        conversation_revision: int | None = None,
    ) -> dict[str, Any]:
        active = _active_index()
        graph_dict = _rebind_graph(
            manifest["graph"], manifest.get("active_index_id"), active.id if active else None
        )
        frozen_graph = Graph.model_validate(graph_dict)
        return query(
            question,
            active,
            store,
            _get_counter(),
            RetrievalConfig(),
            generate=generate,
            generator=generator,
            graph=frozen_graph,
            embedder=embedder,
            task_generator=task_generator,
            reranker=reranker,
            max_api_calls=max_api_calls,
            max_estimated_tokens=max_estimated_tokens,
            conversation_id=conversation_id,
            conversation_revision=conversation_revision,
        )

    app = FastAPI(
        title=f"{manifest.get('name', 'AI Studio Agent')} API",
        version="1.0.0",
        description="Deployed AI Studio Flowgraph snapshot.",
    )

    @app.get("/health")
    def health():
        active = _active_index()
        return {
            "status": "ok",
            "agent": manifest.get("name"),
            "slug": manifest.get("slug"),
            "has_index": active is not None,
            "active_index_id": active.id if active else None,
            "documents": len(active.documents) if active else 0,
            "chunks": len(active.chunks) if active else 0,
            "enable_ingest": enable_ingest,
            "auth_enabled": bool(os.environ.get("AGENT_API_KEY", "").strip()),
        }

    @app.post("/invoke", dependencies=[Depends(_verify_auth)])
    def invoke(body: InvokeRequest):
        try:
            report = _run_query(
                body.question,
                generate=body.generate,
                max_api_calls=body.max_api_calls,
                max_estimated_tokens=body.max_estimated_tokens,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        payload = _format_report(report)
        if payload["status"] in {"blocked_configuration", "failed"}:
            raise HTTPException(422, payload["error"] or "Execution failed")
        return payload

    @app.post("/chat", dependencies=[Depends(_verify_auth)])
    def chat(body: ChatRequest):
        active = _active_index()
        cid = (body.conversation_id or "").strip() or None
        if active is not None:
            conv = None
            if cid:
                try:
                    conv = store.load_conversation(cid)
                except ValueError:
                    conv = None
            if conv is None:
                conv = store.create_conversation(active.id, "API Chat", {})
                cid = conv["id"]
            try:
                report = _run_query(
                    body.question,
                    generate=body.generate,
                    max_api_calls=body.max_api_calls,
                    max_estimated_tokens=body.max_estimated_tokens,
                    conversation_id=cid,
                    conversation_revision=conv["revision"],
                )
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            updated = store.load_conversation(cid)
            payload = _format_report(report)
            if payload["status"] in {"blocked_configuration", "failed"}:
                raise HTTPException(422, payload["error"] or "Execution failed")
            return {
                "conversation_id": cid,
                "turn_count": updated["turns"],
                **payload,
            }

        # Fallback memory when graph has no document index
        cid = cid or uuid4().hex
        history = mem_history.setdefault(cid, [])
        try:
            report = _run_query(
                body.question,
                generate=body.generate,
                max_api_calls=body.max_api_calls,
                max_estimated_tokens=body.max_estimated_tokens,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        payload = _format_report(report)
        if payload["status"] in {"blocked_configuration", "failed"}:
            raise HTTPException(422, payload["error"] or "Execution failed")
        history.append({"question": body.question, "answer": payload["answer"] or ""})
        return {
            "conversation_id": cid,
            "turn_count": len(history),
            **payload,
        }

    if enable_ingest:

        @app.post("/ingest", dependencies=[Depends(_verify_auth)])
        async def ingest_docs(
            files: Annotated[list[UploadFile], File(...)],
            mode: Annotated[Literal["append", "replace"], Form()] = "append",
            prepare_embeddings: Annotated[bool | None, Form()] = None,
        ):
            if not files:
                raise HTTPException(422, "Upload at least one document file")
            parsed_docs = []
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                for upload in files:
                    raw_name = Path(upload.filename or "document.txt").name
                    suffix = Path(raw_name).suffix.lower()
                    if suffix not in DOCUMENT_SUFFIXES:
                        raise HTTPException(422, f"Unsupported file format: {raw_name}")
                    raw_bytes = await upload.read()
                    if len(raw_bytes) > MAX_FILE_BYTES:
                        raise HTTPException(413, f"File exceeds max size limit: {raw_name}")
                    target = tmp_path / raw_name
                    target.write_bytes(raw_bytes)
                    store.put_bytes(raw_bytes)
                    parsed_docs.append(parse_file(target, raw_name, {}))

            with ingest_lock:
                actual_counter = _get_counter()
                previous = _active_index()
                if previous is not None:
                    chunk_cfg = previous.chunk_config
                elif manifest.get("default_chunk_config"):
                    chunk_cfg = ChunkConfig.model_validate(manifest["default_chunk_config"])
                else:
                    chunk_cfg = ChunkConfig()

                if mode == "append" and previous is not None:
                    incoming_names = {d.name for d in parsed_docs}
                    documents = [d for d in previous.documents if d.name not in incoming_names] + parsed_docs
                else:
                    documents = parsed_docs

                chunks = [
                    chunk
                    for doc in documents
                    for chunk in chunk_document(doc, chunk_cfg, actual_counter, store=store)
                ]
                ing_graph = default_graphs(chunk_cfg, RetrievalConfig())[0]
                audit = {"calls": [], "evidence": [], "source": "deploy_ingest"}
                new_index = make_snapshot(
                    documents, chunks, chunk_cfg, actual_counter, store, ing_graph, audit, None
                )
                store.activate_index(new_index.id)

                should_embed = (
                    bool(manifest.get("requires_embeddings"))
                    if prepare_embeddings is None
                    else bool(prepare_embeddings)
                )
                embeddings_prepared = False
                embedding_warning = None
                if should_embed:
                    try:
                        actual_emb = embedder or OpenRouterEmbedder(
                            resolve_embedding_config(store), store=store
                        )
                        prepare_vectors(new_index, store, actual_emb)
                        embeddings_prepared = True
                    except (ConfigurationError, GenerationError, ValueError) as warn:
                        embedding_warning = str(warn)

                return {
                    "index_id": new_index.id,
                    "documents": len(new_index.documents),
                    "chunks": len(new_index.chunks),
                    "mode": mode,
                    "embeddings_prepared": embeddings_prepared,
                    "embedding_warning": embedding_warning,
                }

    return app


def _lazy_app() -> FastAPI:
    return create_deployed_app()


if __name__ == "__main__" or os.environ.get("AGENT_AUTOSTART_APP", "1") == "1":
    if (Path(__file__).resolve().parent / "agent_manifest.json").is_file():
        app = _lazy_app()
'''


def _generate_dockerfile() -> str:
    return (
        "FROM python:3.12-slim\n\n"
        "WORKDIR /app\n\n"
        "ENV PYTHONUNBUFFERED=1 \\\n"
        "    DOCKER_CONTAINER=1 \\\n"
        "    AGENT_SNAPSHOT_DIR=/app/snapshot \\\n"
        "    AGENT_DATA_DIR=/app/data \\\n"
        "    AGENT_TOKENIZER_DIR=/app/snapshot/tokenizer\n\n"
        "COPY runtime/ /app/runtime/\n"
        "RUN pip install --no-cache-dir /app/runtime\n\n"
        "COPY agent_manifest.json server.py /app/\n"
        "COPY snapshot/ /app/snapshot/\n\n"
        "# Fallback: download only the tokenizer if not bundled in the snapshot\n"
        'RUN python -c "from pathlib import Path; '
        "import json, urllib.request; "
        "d=Path('/app/snapshot/tokenizer'); "
        "from raglab.preparation import E5_REVISION; "
        "from raglab.models import digest; "
        "m=d/'manifest.json'; "
        "d.mkdir(parents=True, exist_ok=True); "
        "url=f'https://huggingface.co/intfloat/multilingual-e5-small/resolve/{E5_REVISION}/tokenizer.json'; "
        "raw=None if m.is_file() else urllib.request.urlopen(url, timeout=60).read(); "
        "(d/'tokenizer.json').write_bytes(raw) if raw else None; "
        "m.write_text(json.dumps({'model':'intfloat/multilingual-e5-small','revision':E5_REVISION,"
        "'sha256':digest(raw),'url':url})) if raw else None\"\n\n"
        "EXPOSE 8080\n\n"
        'CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]\n'
    )


def _generate_docker_compose(analysis: dict[str, Any]) -> str:
    slug = analysis["slug"]
    port = analysis["port"]
    env_lines = [
        f"      - {item['name']}=${{{item['name']}:-{item['default_value']}}}"
        for item in analysis["env_vars"]
    ]
    if not any(item["name"] == "RAG_ALLOW_PRIVATE_PROVIDER_HOSTS" for item in analysis["env_vars"]):
        env_lines.append(
            "      - RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=${RAG_ALLOW_PRIVATE_PROVIDER_HOSTS:-true}"
        )
    env_block = "\n".join(env_lines)
    return (
        "services:\n"
        f"  {slug}:\n"
        "    build: .\n"
        f"    container_name: {slug}\n"
        "    ports:\n"
        f'      - "${{PORT:-{port}}}:8080"\n'
        "    volumes:\n"
        "      - ./data:/app/data\n"
        "    extra_hosts:\n"
        '      - "host.docker.internal:host-gateway"\n'
        "    environment:\n"
        f"{env_block}\n"
        "    restart: unless-stopped\n"
        "    healthcheck:\n"
        '      test: ["CMD", "python", "-c", '
        '"import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:8080/health\')"]\n'
        "      interval: 30s\n"
        "      timeout: 5s\n"
        "      retries: 3\n"
        "      start_period: 15s\n"
    )


def _generate_env_example(analysis: dict[str, Any]) -> str:
    lines = [
        f"# Environment configuration for {analysis['name']}",
        "# Copy to .env and fill in your secrets before running. Never commit .env!",
        "",
        f"PORT={analysis['port']}",
        "",
    ]
    for item in analysis["env_vars"]:
        lines.append(f"# {item['description']}")
        lines.append(f"{item['name']}={item['default_value']}")
        lines.append("")
    return "\n".join(lines)


def _generate_docker_readme(analysis: dict[str, Any]) -> str:
    port = analysis["port"]
    slug = analysis["slug"]
    ingest_note = (
        "\n### Update documents live (`POST /ingest`)\n\n"
        "```bash\n"
        f"curl -X POST http://localhost:{port}/ingest \\\n"
        '  -F "files=@./new-doc.pdf" \\\n'
        '  -F "mode=append"\n'
        "```\n"
        if analysis["enable_ingest"]
        else ""
    )
    return (
        f"# {analysis['name']} — AI Studio Docker Snapshot\n\n"
        "Self-contained API service exported from AI Studio.\n"
        "No API keys or secrets are bundled inside this archive.\n\n"
        "## Quick Start (3 steps)\n\n"
        "```bash\n"
        f"cp .env.example .env   # add your API keys if needed\n"
        "docker compose up -d --build\n"
        f"curl http://localhost:{port}/health\n"
        "```\n\n"
        f"Interactive Swagger docs: http://localhost:{port}/docs\n\n"
        "## Endpoints\n\n"
        "### Health check\n\n"
        "```bash\n"
        f"curl http://localhost:{port}/health\n"
        "```\n\n"
        "### Stateless query (`POST /invoke`)\n\n"
        "```bash\n"
        f"curl -X POST http://localhost:{port}/invoke \\\n"
        '  -H "Content-Type: application/json" \\\n'
        '  -d \'{"question": "What does this knowledge base cover?"}\'\n'
        "```\n\n"
        "### Conversational query (`POST /chat`)\n\n"
        "```bash\n"
        f"curl -X POST http://localhost:{port}/chat \\\n"
        '  -H "Content-Type: application/json" \\\n'
        '  -d \'{"question": "Summarize the main points."}\'\n'
        "```\n"
        f"{ingest_note}\n"
        "## Authentication\n\n"
        "Set `AGENT_API_KEY` in `.env` to protect `/invoke`, `/chat`, and `/ingest` "
        "with `Authorization: Bearer <AGENT_API_KEY>`.\n\n"
        "## Local Ollama / vLLM on Host\n\n"
        f"This container (`{slug}`) configures `host.docker.internal` automatically.\n"
        "Localhost provider URLs (`127.0.0.1` / `localhost`) are rewritten to "
        "`host.docker.internal` inside Docker. Override via `OLLAMA_BASE_URL` or "
        "`VLLM_BASE_URL` in `.env` if needed.\n\n"
        "## License\n\n"
        "The bundled `raglab` runtime is dual-licensed under **AGPL-3.0-only** "
        "(see `LICENSE` and `runtime/LICENSE`) and a Commercial License. "
        "If you modify the runtime and expose it over a network, AGPL-3.0 requires "
        "making the corresponding source code available to users under AGPL-3.0.\n"
    )


def _add_runtime_package(zf: zipfile.ZipFile) -> None:
    """Bundle headless raglab Python package excluding static frontend assets and bytecode."""
    raglab_dir = Path(__file__).resolve().parent
    zf.writestr("runtime/pyproject.toml", _generate_runtime_pyproject())
    zf.writestr("runtime/README.md", "# AI Studio Headless Runtime\n")
    license_file = _resolve_repo_file("LICENSE")
    if license_file is not None:
        zf.write(license_file, "runtime/LICENSE")
    else:
        zf.writestr("runtime/LICENSE", _AGPL_NOTICE_FALLBACK)
    commercial_file = _resolve_repo_file("COMMERCIAL.md")
    if commercial_file is not None:
        zf.write(commercial_file, "runtime/COMMERCIAL.md")
    for path in sorted(raglab_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(raglab_dir)
        if any(part in {"static", "__pycache__"} for part in rel.parts):
            continue
        if path.suffix in {".pyc", ".pyo"}:
            continue
        arcname = f"runtime/src/raglab/{rel.as_posix()}"
        zf.write(path, arcname)


def _scrub_index_refs_for_empty_corpus(graph_dict: dict[str, Any], old_ids: set[str]) -> dict[str, Any]:
    cloned = json.loads(json.dumps(graph_dict))

    def _walk(g: dict[str, Any]) -> None:
        for node in g.get("nodes") or ():
            params = node.get("parameters") or {}
            if node.get("type") == "index_ref" and params.get("index_id") in old_ids:
                params["index_id"] = None
            for key in ("strategy_graph", "body_graph"):
                if isinstance(params.get(key), dict):
                    _walk(params[key])

    _walk(cloned)
    return cloned


def build_docker_bundle_bytes(
    store: Store,
    req: DockerBundleRequest,
    tokenizer_dir: Path,
) -> tuple[str, bytes]:
    """Build a self-contained Docker Compose snapshot zip archive in memory."""
    analysis = analyze_graph_for_deploy(
        store,
        req.graph,
        name=req.name,
        service_name=req.service_name,
        port=req.port,
        index_id=req.index_id,
        include_corpus=req.include_corpus,
        enable_ingest=req.enable_ingest,
        include_tokenizer=req.include_tokenizer,
        tokenizer_dir=tokenizer_dir,
        locale=req.locale,
    )
    slug = analysis["slug"]
    manifest_graph = (
        analysis["graph"]
        if analysis["include_corpus"]
        else _scrub_index_refs_for_empty_corpus(analysis["graph"], set(analysis["index_ids"]))
    )
    manifest = {
        "schema_version": 1,
        "name": analysis["name"],
        "slug": slug,
        "created_at": datetime.now(UTC).isoformat(),
        "port": analysis["port"],
        "active_index_id": analysis["active_index_id"] if analysis["include_corpus"] else None,
        "include_corpus": analysis["include_corpus"],
        "enable_ingest": analysis["enable_ingest"],
        "requires_embeddings": analysis["requires_embeddings"],
        "uses_knowledge_graph": analysis["uses_knowledge_graph"],
        "default_chunk_config": analysis["default_chunk_config"],
        "graph": manifest_graph,
    }

    buffer = io.BytesIO()
    with tempfile.TemporaryDirectory() as tmp:
        snap_ws = Path(tmp) / "workspace"
        _build_pruned_snapshot_workspace(store, snap_ws, analysis)

        with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("Dockerfile", _generate_dockerfile())
            zf.writestr("docker-compose.yml", _generate_docker_compose(analysis))
            zf.writestr(".env.example", _generate_env_example(analysis))
            zf.writestr(".gitignore", ".env\ndata/\n__pycache__/\n.venv/\n")
            zf.writestr("README.md", _generate_docker_readme(analysis))
            license_file = _resolve_repo_file("LICENSE")
            if license_file is not None:
                zf.write(license_file, "LICENSE")
            else:
                zf.writestr("LICENSE", _AGPL_NOTICE_FALLBACK)
            zf.writestr("agent_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.writestr("server.py", _generate_server_py())
            _add_runtime_package(zf)

            for path in sorted(snap_ws.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(snap_ws)
                # Final belt-and-suspenders guard against leaking keys
                if path.name == "master.key" or ".accounts" in rel.parts:
                    continue
                zf.write(path, f"snapshot/workspace/{rel.as_posix()}")

            if analysis["include_tokenizer"] and analysis["tokenizer_bundled_available"]:
                zf.write(tokenizer_dir / "manifest.json", "snapshot/tokenizer/manifest.json")
                zf.write(tokenizer_dir / "tokenizer.json", "snapshot/tokenizer/tokenizer.json")

    return f"{slug}-docker-snapshot.zip", buffer.getvalue()


def generate_standalone_python(
    store: Store,
    graph: Graph,
    *,
    name: str = "ai-studio-agent",
    service_name: str | None = None,
    port: int = 8080,
    index_id: str | None = None,
    enable_ingest: bool = True,
    locale: str = "en",
) -> dict[str, Any]:
    """Compile a query Flowgraph into readable, zero-raglab standalone Python files."""
    normalized = graph.normalized()
    if normalized.kind != "query":
        raise ValueError(
            _tr(
                locale,
                "La generazione Python supporta soltanto grafi di tipo query.",
                "Python generation supports query Flowgraphs only.",
            )
        )
    normalized.validate_graph(locale=locale)
    safe_graph = safe_graph_snapshot(normalized)
    slug = _slugify(service_name or name)

    all_nodes = list(_walk_nodes(safe_graph))
    supported: list[str] = []
    unsupported: list[str] = []
    warnings: list[str] = []

    for node in all_nodes:
        ntype = str(node.get("type") or "")
        if ntype in _PARTIAL_STANDALONE_NODES:
            if ntype not in unsupported:
                unsupported.append(ntype)
                it_msg, en_msg = _PARTIAL_STANDALONE_NODES[ntype]
                warnings.append(_tr(locale, it_msg, en_msg))
        elif ntype in _SUPPORTED_STANDALONE_NODES:
            if ntype not in supported:
                supported.append(ntype)
        elif ntype and ntype not in unsupported:
            unsupported.append(ntype)
            warnings.append(
                _tr(
                    locale,
                    f"Nodo `{ntype}` non compilato automaticamente in Python standalone; "
                    "usa lo Snapshot Docker per la parità al 100%.",
                    f"Node `{ntype}` is not auto-compiled in standalone Python; "
                    "use the Docker Snapshot for 100% parity.",
                )
            )
        if isinstance((node.get("parameters") or {}).get("strategy_graph"), dict):
            msg = _tr(
                locale,
                "Il grafo contiene un `strategy_graph` annidato; il codice Python standalone "
                "esporta solo il loop principale. Usa lo Snapshot Docker per la parità al 100%.",
                "Graph contains a nested `strategy_graph`; standalone Python emits only the "
                "primary loop. Use the Docker Snapshot for 100% parity.",
            )
            if msg not in warnings:
                warnings.append(msg)

    # Extract concrete configuration from graph nodes + workspace roles
    roles = load_roles(store)
    active_index = _resolve_active_index(store, index_id)

    def _provider_info(pid: str | None) -> tuple[str, str, str]:
        try:
            prof = get_provider(store, pid or BUILTIN_OPENROUTER_ID, private=False)
            env_name = (
                "OPENROUTER_API_KEY"
                if prof.kind == "openrouter"
                else f"PROVIDER_{_env_key(prof.id)}_API_KEY"
            )
            base = public_url(prof.base_url) or OPENROUTER_BASE_URL
            if prof.kind == "ollama" and not base.endswith("/v1"):
                base = base.rstrip("/") + "/v1"
            return base, env_name, prof.kind
        except ValueError:
            return OPENROUTER_BASE_URL, "OPENROUTER_API_KEY", "openrouter"

    llm_node = next((n for n in all_nodes if n.get("type") in {"generate", *AGENTS}), None)
    llm_params = (llm_node or {}).get("parameters") or {}
    llm_pid = llm_params.get("provider_id") or roles.generation_provider_id
    llm_base, llm_env, llm_kind = _provider_info(llm_pid)
    llm_model = llm_params.get("model") or roles.generation_model or DEFAULT_GENERATION_MODEL
    max_output_tokens = int(llm_params.get("max_output_tokens") or 768)
    system_prompt = str(
        llm_params.get("prompt")
        or "Answer the user's question concisely using the provided context. "
        "Cite sources as [S1], [S2], etc. Reply in the same language as the user."
    )

    emb_pid = roles.embedding_provider_id
    emb_base, emb_env, _ = _provider_info(emb_pid)
    emb_model = roles.embedding_model or "qwen/qwen3-embedding-8b"

    ret_node = next((n for n in all_nodes if n.get("type") in {"retrieve", "graph_retrieve"}), None)
    ret_params = (ret_node or {}).get("parameters") or {}
    ctx_node = next((n for n in all_nodes if n.get("type") == "context"), None)
    ctx_params = (ctx_node or {}).get("parameters") or {}
    rerank_node = next((n for n in all_nodes if n.get("type") == "rerank"), None)
    mmr_node = next((n for n in all_nodes if n.get("type") == "mmr"), None)
    mq_node = next((n for n in all_nodes if n.get("type") == "multi_query"), None)
    hyde_node = next((n for n in all_nodes if n.get("type") == "hyde"), None)
    rewrite_node = next((n for n in all_nodes if n.get("type") == "rewrite"), None)
    agent_node = next((n for n in all_nodes if n.get("type") in AGENTS), None)

    chunk_cfg = active_index.chunk_config if active_index else None
    config_dict = {
        "name": name.strip() or "ai-studio-agent",
        "slug": slug,
        "llm": {
            "base_url": llm_base,
            "api_key_env": llm_env,
            "kind": llm_kind,
            "model": llm_model,
            "temperature": 0.0,
            "max_output_tokens": max_output_tokens,
            "system_prompt": system_prompt,
        },
        "embedding": {
            "base_url": emb_base,
            "api_key_env": emb_env,
            "model": emb_model,
        },
        "retrieval": {
            "enabled": ret_node is not None,
            "mode": str(ret_params.get("mode") or "bm25"),
            "top_k": int(ret_params.get("top_k") or 5),
            "candidate_k": int(ret_params.get("candidate_k") or 20),
            "rrf_k": int(ret_params.get("rrf_k") or 60),
            "min_score": ret_params.get("min_score"),
        },
        "context": {
            "max_tokens": int(ctx_params.get("context_tokens") or 2400),
        },
        "chunking": {
            "max_tokens": int(chunk_cfg.max_tokens) if chunk_cfg else 384,
            "overlap": int(chunk_cfg.overlap) if chunk_cfg else 48,
        },
        "features": {
            "rewrite": rewrite_node is not None,
            "multi_query": mq_node is not None,
            "hyde": hyde_node is not None,
            "mmr": mmr_node is not None,
            "rerank": rerank_node is not None,
            "agent_loop": agent_node is not None,
            "agent_max_steps": int((agent_node or {}).get("parameters", {}).get("max_steps") or 3),
        },
        "rerank": {
            "top_k": int((rerank_node or {}).get("parameters", {}).get("top_k") or 5),
            "model": str((rerank_node or {}).get("parameters", {}).get("model") or "qwen/qwen3-reranker-8b"),
        },
    }

    config_literal = json.dumps(config_dict, ensure_ascii=False, indent=4)
    # Replace JSON booleans/null with Python literals safely via ast-independent exact load wrapper
    pipeline_py = f'''"""Standalone Python RAG / Agent pipeline generated by AI Studio.

Zero dependency on `raglab`. Configure keys in `.env` and run `uvicorn app:app --reload`.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import numpy as np

PIPELINE_CONFIG: dict[str, Any] = json.loads({config_literal!r})

_TOKEN_RE = re.compile(r"\\w+", re.UNICODE)


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


@dataclass
class Chunk:
    id: str
    source: str
    text: str
    tokens: list[str] = field(default_factory=list)
    embedding: np.ndarray | None = None


class SimpleDocumentStore:
    """In-memory BM25 + optional dense vector + RRF hybrid retriever."""

    def __init__(self, chunk_size: int = 384, overlap: int = 48) -> None:
        self.chunk_size = max(64, chunk_size)
        self.overlap = max(0, min(overlap, self.chunk_size // 2))
        self.chunks: list[Chunk] = []

    def add_document(self, name: str, text: str) -> int:
        words = text.split()
        if not words:
            return 0
        step = max(1, self.chunk_size - self.overlap)
        added = 0
        for start in range(0, len(words), step):
            segment = " ".join(words[start : start + self.chunk_size]).strip()
            if not segment:
                continue
            self.chunks.append(
                Chunk(id=uuid4().hex[:12], source=name, text=segment, tokens=_tokenize(segment))
            )
            added += 1
            if start + self.chunk_size >= len(words):
                break
        return added

    def bm25_search(self, query: str, top_k: int = 20) -> list[tuple[Chunk, float]]:
        if not self.chunks:
            return []
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        doc_count = len(self.chunks)
        avg_len = sum(len(c.tokens) for c in self.chunks) / max(1, doc_count)
        df: Counter[str] = Counter()
        for chunk in self.chunks:
            for tok in set(chunk.tokens):
                df[tok] += 1
        k1, b = 1.5, 0.75
        scored: list[tuple[Chunk, float]] = []
        for chunk in self.chunks:
            tf = Counter(chunk.tokens)
            score = 0.0
            dl = len(chunk.tokens)
            for tok in q_tokens:
                if tok not in tf:
                    continue
                idf = math.log((doc_count - df[tok] + 0.5) / (df[tok] + 0.5) + 1.0)
                num = tf[tok] * (k1 + 1.0)
                den = tf[tok] + k1 * (1.0 - b + b * dl / max(1.0, avg_len))
                score += idf * num / den
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def dense_search(
        self, query_vec: np.ndarray, top_k: int = 20
    ) -> list[tuple[Chunk, float]]:
        scored: list[tuple[Chunk, float]] = []
        q_norm = np.linalg.norm(query_vec) or 1.0
        for chunk in self.chunks:
            if chunk.embedding is None:
                continue
            c_norm = np.linalg.norm(chunk.embedding) or 1.0
            sim = float(np.dot(query_vec, chunk.embedding) / (q_norm * c_norm))
            scored.append((chunk, sim))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    @staticmethod
    def rrf_fuse(
        rankings: list[list[tuple[Chunk, float]]], rrf_k: int = 60, top_k: int = 5
    ) -> list[tuple[Chunk, float]]:
        scores: dict[str, float] = {{}}
        by_id: dict[str, Chunk] = {{}}
        for ranking in rankings:
            for rank, (chunk, _) in enumerate(ranking, start=1):
                by_id[chunk.id] = chunk
                scores[chunk.id] = scores.get(chunk.id, 0.0) + 1.0 / (rrf_k + rank)
        ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        return [(by_id[cid], score) for cid, score in ordered[:top_k]]


class AgentPipeline:
    """Self-contained runtime compiling the exported AI Studio Flowgraph."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or PIPELINE_CONFIG
        chunk_cfg = self.config["chunking"]
        self.store = SimpleDocumentStore(chunk_cfg["max_tokens"], chunk_cfg["overlap"])
        self.conversations: dict[str, list[dict[str, str]]] = {{}}

    def _headers(self, env_name: str) -> dict[str, str]:
        headers = {{"Content-Type": "application/json"}}
        key = os.environ.get(env_name, "").strip()
        if key:
            headers["Authorization"] = f"Bearer {{key}}"
        return headers

    def _chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        llm = self.config["llm"]
        base_url = os.environ.get("LLM_BASE_URL", llm["base_url"]).rstrip("/")
        payload: dict[str, Any] = {{
            "model": os.environ.get("LLM_MODEL", llm["model"]),
            "messages": messages,
            "temperature": llm.get("temperature", 0.0),
            "max_tokens": llm.get("max_output_tokens", 768),
        }}
        if tools:
            payload["tools"] = tools
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                f"{{base_url}}/chat/completions",
                headers=self._headers(llm["api_key_env"]),
                json=payload,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]

    def _embed(self, texts: list[str]) -> list[np.ndarray]:
        emb = self.config["embedding"]
        base_url = os.environ.get("EMBEDDING_BASE_URL", emb["base_url"]).rstrip("/")
        payload = {{
            "model": os.environ.get("EMBEDDING_MODEL", emb["model"]),
            "input": texts,
        }}
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                f"{{base_url}}/embeddings",
                headers=self._headers(emb["api_key_env"]),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()["data"]
            return [np.asarray(item["embedding"], dtype=np.float32) for item in data]

    def ingest_texts(self, docs: list[tuple[str, str]], *, mode: str = "append") -> int:
        if mode == "replace":
            self.store.chunks.clear()
        added = 0
        new_chunks: list[Chunk] = []
        for name, text in docs:
            before = len(self.store.chunks)
            added += self.store.add_document(name, text)
            new_chunks.extend(self.store.chunks[before:])
        if self.config["retrieval"]["mode"] in {{"dense", "hybrid"}} and new_chunks:
            vectors = self._embed([c.text for c in new_chunks])
            for chunk, vec in zip(new_chunks, vectors, strict=False):
                chunk.embedding = vec
        return added

    def ingest_directory(self, directory: Path) -> int:
        docs: list[tuple[str, str]] = []
        for path in sorted(directory.rglob("*")):
            if path.is_file() and path.suffix.lower() in {{".md", ".txt"}}:
                docs.append((path.relative_to(directory).as_posix(), path.read_text(encoding="utf-8")))
        return self.ingest_texts(docs, mode="replace")

    def retrieve(self, question: str) -> list[tuple[Chunk, float]]:
        ret = self.config["retrieval"]
        if not ret["enabled"] or not self.store.chunks:
            return []
        mode = ret["mode"]
        cand_k = ret["candidate_k"]
        top_k = ret["top_k"]
        if mode == "bm25":
            return self.store.bm25_search(question, top_k=top_k)
        q_vec = self._embed([question])[0]
        if mode == "dense":
            return self.store.dense_search(q_vec, top_k=top_k)
        bm25_hits = self.store.bm25_search(question, top_k=cand_k)
        dense_hits = self.store.dense_search(q_vec, top_k=cand_k)
        return self.store.rrf_fuse([bm25_hits, dense_hits], rrf_k=ret["rrf_k"], top_k=top_k)

    def _build_context(self, hits: list[tuple[Chunk, float]]) -> tuple[str, list[dict[str, Any]]]:
        budget_chars = self.config["context"]["max_tokens"] * 4
        parts: list[str] = []
        citations: list[dict[str, Any]] = []
        total = 0
        for idx, (chunk, score) in enumerate(hits, start=1):
            label = f"S{{idx}}"
            block = f"[{{label}}] {{chunk.source}}\\n{{chunk.text}}\\n\\n"
            if total + len(block) > budget_chars and parts:
                break
            parts.append(block)
            total += len(block)
            citations.append(
                {{"label": label, "source": chunk.source, "chunk_id": chunk.id, "score": score}}
            )
        return "".join(parts), citations

    def invoke(self, question: str, *, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
        features = self.config["features"]
        effective_query = question
        if features["rewrite"] and history:
            rewrite_msg = self._chat_completion(
                [
                    {{
                        "role": "system",
                        "content": "Rewrite the user follow-up into a standalone search query.",
                    }},
                    {{"role": "user", "content": f"History: {{history[-4:]}}\\nQuestion: {{question}}"}},
                ]
            )
            effective_query = (rewrite_msg.get("content") or question).strip()

        hits = self.retrieve(effective_query)
        context_text, citations = self._build_context(hits)

        messages: list[dict[str, Any]] = [
            {{"role": "system", "content": self.config["llm"]["system_prompt"]}}
        ]
        for turn in (history or [])[-6:]:
            messages.append({{"role": "user", "content": turn["question"]}})
            messages.append({{"role": "assistant", "content": turn["answer"]}})
        user_content = f"Context:\\n{{context_text}}\\nQuestion: {{question}}" if context_text else question
        messages.append({{"role": "user", "content": user_content}})

        if features["agent_loop"]:
            tools = [
                {{
                    "type": "function",
                    "function": {{
                        "name": "search_documents",
                        "description": "Search the indexed knowledge base for relevant passages.",
                        "parameters": {{
                            "type": "object",
                            "properties": {{"query": {{"type": "string"}}}},
                            "required": ["query"],
                        }},
                    }},
                }}
            ]
            for _ in range(features["agent_max_steps"]):
                msg = self._chat_completion(messages, tools=tools)
                tool_calls = msg.get("tool_calls") or []
                if not tool_calls:
                    return {{
                        "answer": (msg.get("content") or "").strip(),
                        "citations": citations,
                        "retrieved_count": len(hits),
                    }}
                messages.append(msg)
                for call in tool_calls:
                    args = json.loads(call["function"].get("arguments") or "{{}}")
                    sub_hits = self.retrieve(str(args.get("query") or question))
                    sub_ctx, sub_cits = self._build_context(sub_hits)
                    citations.extend(sub_cits)
                    messages.append(
                        {{
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": sub_ctx or "No matching documents found.",
                        }}
                    )

        final_msg = self._chat_completion(messages)
        return {{
            "answer": (final_msg.get("content") or "").strip(),
            "citations": citations,
            "retrieved_count": len(hits),
        }}

    def chat(self, question: str, conversation_id: str | None = None) -> dict[str, Any]:
        cid = conversation_id or uuid4().hex
        history = self.conversations.setdefault(cid, [])
        result = self.invoke(question, history=history)
        history.append({{"question": question, "answer": result["answer"]}})
        return {{"conversation_id": cid, "turn_count": len(history), **result}}
'''

    ingest_route = (
        '''
@app.post("/ingest", dependencies=[Depends(_verify_auth)])
async def ingest(
    files: Annotated[list[UploadFile], File(...)],
    mode: Annotated[Literal["append", "replace"], Form()] = "append",
):
    docs: list[tuple[str, str]] = []
    for upload in files:
        raw = await upload.read()
        text = raw.decode("utf-8", errors="replace")
        docs.append((upload.filename or "document.txt", text))
    added = pipeline.ingest_texts(docs, mode=mode)
    return {"added_chunks": added, "total_chunks": len(pipeline.store.chunks), "mode": mode}
'''
        if enable_ingest
        else ""
    )

    app_py = f'''"""FastAPI wrapper for the standalone AI Studio pipeline."""

from __future__ import annotations

import hmac
import os
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field

from pipeline import PIPELINE_CONFIG, AgentPipeline

load_dotenv()

pipeline = AgentPipeline()
app = FastAPI(title=f"{{PIPELINE_CONFIG['name']}} API", version="1.0.0")


class InvokeRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = Field(default=None, max_length=64)


def _verify_auth(authorization: Annotated[str | None, Header()] = None) -> None:
    expected = os.environ.get("AGENT_API_KEY", "").strip()
    if not expected:
        return
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing or invalid Bearer token")
    if not hmac.compare_digest(authorization[7:].strip(), expected):
        raise HTTPException(401, "Invalid API key")


@app.get("/health")
def health():
    return {{
        "status": "ok",
        "agent": PIPELINE_CONFIG["name"],
        "chunks": len(pipeline.store.chunks),
        "auth_enabled": bool(os.environ.get("AGENT_API_KEY", "").strip()),
    }}


@app.post("/invoke", dependencies=[Depends(_verify_auth)])
def invoke(body: InvokeRequest):
    return pipeline.invoke(body.question)


@app.post("/chat", dependencies=[Depends(_verify_auth)])
def chat(body: ChatRequest):
    return pipeline.chat(body.question, conversation_id=body.conversation_id)
{ingest_route}'''

    env_keys = sorted({llm_env, emb_env, "AGENT_API_KEY"})
    env_example = "\n".join(
        [
            f"# Standalone Python config for {name}",
            "LLM_MODEL=" + llm_model,
            "EMBEDDING_MODEL=" + emb_model,
            *[f"{k}=" for k in env_keys],
            "",
        ]
    )
    requirements = (
        "fastapi>=0.115,<1\n"
        "uvicorn>=0.32,<1\n"
        "httpx>=0.27,<1\n"
        "numpy>=2,<3\n"
        "pydantic>=2.9,<3\n"
        "python-dotenv>=1,<2\n"
        "python-multipart>=0.0.20,<1\n"
    )
    readme = (
        f"# {name} — Standalone Python Pipeline\n\n"
        "Pure Python project generated by AI Studio with zero dependency on `raglab`.\n\n"
        "## Quick Start\n\n"
        "```bash\n"
        "python -m venv .venv && source .venv/bin/activate\n"
        "pip install -r requirements.txt\n"
        "cp .env.example .env   # add your API keys\n"
        f"uvicorn app:app --host 0.0.0.0 --port {port}\n"
        "```\n\n"
        f"Swagger UI: http://localhost:{port}/docs\n"
    )

    files = [
        {"path": "pipeline.py", "language": "python", "content": pipeline_py},
        {"path": "app.py", "language": "python", "content": app_py},
        {"path": "requirements.txt", "language": "text", "content": requirements},
        {"path": ".env.example", "language": "bash", "content": env_example},
        {"path": ".gitignore", "language": "text", "content": ".env\n__pycache__/\n.venv/\n"},
        {"path": "README.md", "language": "markdown", "content": readme},
    ]
    return {
        "slug": slug,
        "compatible": len(unsupported) == 0,
        "supported_nodes": supported,
        "unsupported_nodes": unsupported,
        "warnings": warnings,
        "files": files,
    }


def build_python_bundle_bytes(store: Store, req: PythonBundleRequest) -> tuple[str, bytes]:
    """Package generated standalone Python files into a downloadable zip archive."""
    generated = generate_standalone_python(
        store,
        req.graph,
        name=req.name,
        service_name=req.service_name,
        port=req.port,
        index_id=req.index_id,
        enable_ingest=req.enable_ingest,
        locale=req.locale,
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_entry in generated["files"]:
            zf.writestr(file_entry["path"], file_entry["content"])
    return f"{generated['slug']}-python-standalone.zip", buffer.getvalue()


def install(app, store: Store, tokenizer_dir: Path) -> None:
    """Mount Deploy / Export endpoints on the FastAPI app."""

    @app.post("/api/graphs/deploy/preview")
    def deploy_preview(body: DeployPreviewRequest):
        try:
            analysis = analyze_graph_for_deploy(
                store,
                body.graph,
                name=body.name,
                service_name=body.service_name,
                port=body.port,
                index_id=body.index_id,
                include_corpus=body.include_corpus,
                enable_ingest=body.enable_ingest,
                include_tokenizer=body.include_tokenizer,
                tokenizer_dir=tokenizer_dir,
                locale=body.locale,
            )
            standalone = generate_standalone_python(
                store,
                body.graph,
                name=body.name,
                service_name=body.service_name,
                port=body.port,
                index_id=body.index_id,
                enable_ingest=body.enable_ingest,
                locale=body.locale,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

        summary = {
            "name": analysis["name"],
            "slug": analysis["slug"],
            "port": analysis["port"],
            "node_count": analysis["node_count"],
            "edge_count": analysis["edge_count"],
            "node_types": analysis["node_types"],
            "active_index_id": analysis["active_index_id"],
            "indexes": analysis["indexes"],
            "total_documents": analysis["total_documents"],
            "total_chunks": analysis["total_chunks"],
            "vector_index_count": analysis["vector_index_count"],
            "knowledge_graph_count": analysis["knowledge_graph_count"],
            "requires_embeddings": analysis["requires_embeddings"],
            "uses_knowledge_graph": analysis["uses_knowledge_graph"],
            "has_strategy_graph": analysis["has_strategy_graph"],
            "needs_local_execution": analysis["needs_local_execution"],
            "has_local_provider": analysis["has_local_provider"],
            "providers": analysis["providers"],
            "skills_count": len(analysis["skill_ids"]),
            "python_tools_count": len(analysis["python_tool_ids"]),
            "endpoint_tools_count": len(analysis["endpoint_tool_ids"]),
            "mcp_connections_count": len(analysis["mcp_connection_ids"]),
            "decision_connections_count": len(analysis["decision_connection_ids"]),
            "tokenizer_bundled_available": analysis["tokenizer_bundled_available"],
            "include_corpus": analysis["include_corpus"],
            "enable_ingest": analysis["enable_ingest"],
        }
        return {
            "slug": analysis["slug"],
            "summary": summary,
            "env_vars": analysis["env_vars"],
            "docker_files_list": [
                "docker-compose.yml",
                "Dockerfile",
                ".env.example",
                ".gitignore",
                "README.md",
                "agent_manifest.json",
                "server.py",
                "runtime/",
                "snapshot/workspace/",
                *(
                    ["snapshot/tokenizer/"]
                    if analysis["include_tokenizer"] and analysis["tokenizer_bundled_available"]
                    else []
                ),
            ],
            "standalone_python": standalone,
        }

    @app.post("/api/graphs/deploy/docker-bundle")
    def deploy_docker_bundle(body: DockerBundleRequest):
        try:
            filename, payload = build_docker_bundle_bytes(store, body, tokenizer_dir)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return Response(
            content=payload,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/graphs/deploy/python-bundle")
    def deploy_python_bundle(body: PythonBundleRequest):
        try:
            filename, payload = build_python_bundle_bytes(store, body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return Response(
            content=payload,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
