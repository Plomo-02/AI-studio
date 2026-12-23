"""Zero-dependency MCP server exposing AI Studio over stdio and Streamable HTTP (/mcp)."""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from raglab import datasets as datasets_mod
from raglab import experiments as experiments_mod
from raglab.config import PlatformConfig, is_local_execution_enabled, platform_config_var
from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config
from raglab.graph_revisions import safe_graph_snapshot
from raglab.graph_studio import execution_plan, node_catalog, template_catalog, template_graph
from raglab.graphs import Graph, graph_requires_index, graph_requires_question
from raglab.http_client import close_http_clients
from raglab.ingestion_service import (
    QuickIndexRequest,
    create_import_from_sources,
    resolve_ingestion_pipeline,
    run_quick_index,
)
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.knowledge.retrieval import graph_retrieve, knowledge_requirements
from raglab.locks import ResourceBusyError, ResourceLockRegistry
from raglab.memory import validate_conversation
from raglab.metrics import run_metrics
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.providers import list_providers, load_roles, public_profile, workspace_runtime_settings
from raglab.runtime import local_execution
from raglab.runtime import settings as runtime_settings
from raglab.service import load_counter
from raglab.service import query as run_query
from raglab.storage import ResourceNotFoundError, Store, write_json

SUPPORTED_MCP_PROTOCOLS: tuple[str, ...] = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
STRUCTURED_CONTENT_PROTOCOLS: frozenset[str] = frozenset({"2025-06-18", "2025-11-25"})
DEFAULT_PROTOCOL_VERSION = "2025-11-25"
SERVER_INFO = {"name": "ai-studio", "version": "0.1.0"}
SERVER_INSTRUCTIONS = (
    "AI Studio local RAG & FlowGraph MCP server. "
    "Start with `list_workspace_resources` to inspect indexes, saved FlowGraphs, Knowledge Graphs, "
    "ingestion pipelines, and Golden Datasets. "
    "To search indexed documents with exact citations, call `rag_search`. "
    "To design or edit a FlowGraph: call `get_flowgraph_catalog` (and optionally `get_flowgraph`), "
    "build or modify the graph JSON, check it with `validate_flowgraph`, then save it with "
    "`save_flowgraph` (it becomes immediately visible in the AI Studio frontend with auto-layout). "
    "Run saved or inline FlowGraphs with `run_flowgraph` and benchmark them with `evaluate_flowgraph`."
)

MAX_HTTP_SESSIONS = 256
_SENSITIVE_KEY_NAMES = frozenset(
    {"api_key", "secret", "token", "oauth_secret", "client_secret", "encrypted_api_key", "encrypted_headers"}
)


def _strip_secrets(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _strip_secrets(v)
            for k, v in value.items()
            if k.casefold() not in _SENSITIVE_KEY_NAMES
        }
    if isinstance(value, list):
        return [_strip_secrets(item) for item in value]
    return value


def resolve_allowed_paths(
    workspace: Path,
    *,
    cli_paths: Sequence[Path] = (),
    include_defaults: bool = True,
) -> tuple[Path, ...]:
    """Resolve allowed local filesystem roots for `ingest_sources`."""
    candidates: list[Path] = []
    if include_defaults:
        candidates.append(workspace)
        candidates.append(Path.cwd())
    candidates.extend(cli_paths)
    env_raw = os.getenv("RAGLAB_MCP_ALLOWED_PATHS", "").strip()
    if env_raw:
        for part in env_raw.split(os.pathsep):
            cleaned = part.strip()
            if cleaned:
                candidates.append(Path(cleaned))
    resolved: list[Path] = []
    for path in candidates:
        item = path.expanduser().resolve()
        if item not in resolved:
            resolved.append(item)
    return tuple(resolved)


# ---------------------------------------------------------------------------
# Tool input contracts (Pydantic v2, strict)
# ---------------------------------------------------------------------------

Hex32 = str
Hex64 = str


class ListWorkspaceResourcesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_documents: bool = Field(
        default=False,
        description="Include the list of document names for each index snapshot.",
    )
    max_items: int = Field(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of items returned per resource collection.",
    )


class RagSearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=4000, description="Search query text.")
    index_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        description="Optional index snapshot ID (defaults to active index).",
    )
    mode: Literal["bm25", "dense", "hybrid", "graphrag"] = Field(
        default="bm25",
        description="Retrieval mode: bm25, dense, hybrid, or graphrag.",
    )
    top_k: int = Field(default=5, ge=1, le=20, description="Maximum number of hits to return.")
    context_tokens: int = Field(
        default=2400, ge=128, le=8000, description="Context token budget for citation packing."
    )
    candidate_k: int = Field(
        default=20, ge=1, le=100, description="Candidate count per retriever in hybrid mode."
    )
    rrf_k: int = Field(default=60, ge=1, le=1000, description="RRF smoothing constant in hybrid mode.")
    document_name: str | None = Field(
        default=None, max_length=300, description="Optional exact document name filter."
    )
    section_contains: str | None = Field(
        default=None, min_length=1, max_length=200, description="Optional section substring filter."
    )
    knowledge_graph_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        description="Optional GraphRAG knowledge graph ID (defaults to active KG for the index).",
    )
    graph_mode: Literal["local", "community", "hybrid", "paths"] = Field(
        default="hybrid", description="GraphRAG search mode."
    )


class IngestSourcesArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: list[str] = Field(
        default_factory=list,
        max_length=100,
        description="Local file or directory paths within allowed roots.",
    )
    urls: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Remote HTTP/HTTPS URLs to fetch and ingest.",
    )
    pipeline: str | None = Field(
        default=None,
        max_length=120,
        description="Optional saved ingestion pipeline ID or case-insensitive name.",
    )
    index_name: str | None = Field(
        default=None, max_length=120, description="Optional human-readable name for the new index."
    )
    collection_mode: Literal["replace", "append"] | None = Field(
        default=None, description="Override pipeline collection mode (replace or append)."
    )
    prepare_embeddings: bool | None = Field(
        default=None, description="Override whether dense embeddings are prepared after indexing."
    )
    late_chunking_mode: Literal["off", "http", "local"] | None = Field(
        default=None, description="Override late chunking mode."
    )


class GetFlowgraphCatalogArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locale: Literal["en", "it"] = Field(default="en", description="Catalog label locale.")
    scope: Literal["query", "strategy"] = Field(
        default="query", description="Node scope: query (root FlowGraph) or strategy (inner sub-graph)."
    )
    include_templates: bool = Field(default=True, description="Include available template descriptors.")
    template_name: str | None = Field(
        default=None,
        max_length=80,
        description="Optional template ID to return as a ready-to-edit FlowGraph JSON.",
    )


class GetFlowgraphArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Saved FlowGraph version ID."
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=120,
        description="Saved FlowGraph name (case-insensitive, picks latest match).",
    )


class ValidateFlowgraphArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph: dict[str, Any] = Field(description="FlowGraph JSON object (kind='query').")
    index_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Optional target index ID."
    )
    generate: bool = Field(default=True, description="Whether generation nodes will be executed.")
    max_api_calls: int = Field(default=12, ge=1, le=30, description="Max API calls budget for plan.")
    conversation_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{32}$", description="Optional conversation ID for memory nodes."
    )
    locale: Literal["en", "it"] = Field(default="en", description="Diagnostic message locale.")


class SaveFlowgraphArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    name: str = Field(min_length=1, max_length=80, description="Name for the saved FlowGraph version.")
    graph: dict[str, Any] = Field(description="FlowGraph JSON object (kind='query').")
    index_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Optional index ID used for validation."
    )
    run_validation: bool = Field(
        default=True,
        alias="validate",
        description="Run execution_plan validation and return warnings/can_run.",
    )
    clear_layout: bool = Field(
        default=True,
        description="Clear node coordinates so GraphStudio applies automatic layout when opened.",
    )
    locale: Literal["en", "it"] = Field(default="en", description="Validation warning locale.")


class RunFlowgraphArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Saved FlowGraph version ID."
    )
    name: str | None = Field(
        default=None, min_length=1, max_length=120, description="Saved FlowGraph name."
    )
    graph: dict[str, Any] | None = Field(
        default=None, description="Inline FlowGraph JSON object (alternative to graph_id/name)."
    )
    question: str = Field(default="", max_length=4000, description="User question or input.")
    index_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Optional index ID override."
    )
    generate: bool = Field(default=True, description="Execute generation nodes (false for retrieval-only).")
    max_api_calls: int = Field(default=12, ge=1, le=30, description="Max API calls allowed.")
    max_estimated_tokens: int = Field(
        default=100000, ge=1000, le=500000, description="Estimated token budget."
    )
    conversation_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{32}$", description="Optional conversation ID."
    )
    conversation_revision: int | None = Field(
        default=None, ge=0, description="Expected conversation revision."
    )


class EvaluateFlowgraphArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Saved FlowGraph version ID."
    )
    name: str | None = Field(
        default=None, min_length=1, max_length=120, description="Saved FlowGraph name."
    )
    graph: dict[str, Any] | None = Field(
        default=None, description="Inline FlowGraph JSON object (alternative to graph_id/name)."
    )
    dataset_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Golden Dataset ID."
    )
    dataset_name: str | None = Field(
        default=None, min_length=1, max_length=120, description="Golden Dataset name (case-insensitive)."
    )
    index_id: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="Optional index ID override."
    )
    objective: Literal[
        "evidence_recall_at_5",
        "ndcg_at_k",
        "mrr_at_k",
        "precision_at_k",
        "context_evidence_recall",
        "faithfulness",
        "answer_relevance",
        "answer_correctness",
    ] = Field(default="evidence_recall_at_5", description="Evaluation objective metric.")
    evaluation_k: int = Field(default=5, ge=1, le=20, description="Cutoff k for ranking metrics.")
    validate_test: bool = Field(default=True, description="Run holdout test split validation.")
    max_api_calls: int = Field(default=100, ge=0, le=2000, description="Maximum API calls budget.")
    max_estimated_tokens: int = Field(
        default=1000000, ge=1000, le=10000000, description="Maximum estimated tokens budget."
    )
    judge_provider_id: str | None = Field(default=None, description="Optional judge provider ID.")
    judge_model: str | None = Field(default=None, description="Optional judge model name.")
    ignore_cache: bool = Field(default=False, description="Ignore cached trial results.")
    experiment_name: str | None = Field(
        default=None, max_length=100, description="Optional label saved with the experiment report."
    )


@dataclass
class _ToolProgressAdapter:
    """Forwards progress updates to MCP `notifications/progress` when requested."""

    progress_token: str | int | None
    sink: Callable[[dict[str, Any]], None] | None
    _step: int = 0

    def check_cancelled(self) -> None:
        return None

    def update_progress(self, **kwargs: Any) -> None:
        if self.progress_token is None or self.sink is None:
            return
        self._step += 1
        processed = kwargs.get("processed", kwargs.get("completed"))
        total = kwargs.get("total")
        phase = kwargs.get("phase") or "working"
        current_file = kwargs.get("current_file")
        message = f"{phase}: {current_file}" if current_file else str(phase)
        params: dict[str, Any] = {
            "progressToken": self.progress_token,
            "progress": float(processed if processed is not None else self._step),
            "message": message,
        }
        if total is not None:
            params["total"] = float(total)
        self.sink({"jsonrpc": "2.0", "method": "notifications/progress", "params": params})


@dataclass
class _ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[Any, _ToolProgressAdapter], dict[str, Any]]
    mutating: bool = False


@dataclass
class AIStudioMCPServer:
    """Transport-agnostic MCP server wrapping AI Studio workspace operations."""

    store: Store
    locks: ResourceLockRegistry
    tokenizer_dir: Path = Path(".cache/e5-tokenizer")
    counter: Any = None
    allowed_paths: tuple[Path, ...] = ()
    read_only: bool = False
    generator: Any = None
    task_generator: Any = None
    judge_generator: Any = None
    embedder: Any = None
    reranker: Any = None
    parser: Any = None
    platform_config: PlatformConfig | None = None
    allow_local_execution: bool | None = None
    _counter_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    _tools: OrderedDict[str, _ToolSpec] = field(default_factory=OrderedDict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._register_tools()

    def get_counter(self):
        if self.counter is not None:
            return self.counter
        with self._counter_lock:
            if self.counter is None:
                self.counter = load_counter(self.tokenizer_dir)
            return self.counter

    def _register_tools(self) -> None:
        specs = [
            _ToolSpec(
                name="list_workspace_resources",
                description=(
                    "List AI Studio workspace resources: indexes (with vector status), saved FlowGraphs, "
                    "Knowledge Graphs, ingestion pipelines, Golden Datasets, and sanitized AI providers."
                ),
                input_model=ListWorkspaceResourcesArgs,
                handler=self._tool_list_workspace_resources,
                mutating=False,
            ),
            _ToolSpec(
                name="rag_search",
                description=(
                    "Search an AI Studio index using bm25, dense, hybrid, or graphrag retrieval and return "
                    "exact citations (document name, page, character offsets, score, and text)."
                ),
                input_model=RagSearchArgs,
                handler=self._tool_rag_search,
                mutating=False,
            ),
            _ToolSpec(
                name="ingest_sources",
                description=(
                    "Ingest and index local files/directories (within allowed roots) and/or URLs, optionally "
                    "reusing a saved ingestion pipeline."
                ),
                input_model=IngestSourcesArgs,
                handler=self._tool_ingest_sources,
                mutating=True,
            ),
            _ToolSpec(
                name="get_flowgraph_catalog",
                description=(
                    "Return available FlowGraph node definitions (types, ports, parameter schemas) and "
                    "template descriptors. Optionally returns a ready-to-edit template graph JSON."
                ),
                input_model=GetFlowgraphCatalogArgs,
                handler=self._tool_get_flowgraph_catalog,
                mutating=False,
            ),
            _ToolSpec(
                name="get_flowgraph",
                description="Load a saved FlowGraph definition by ID or name for inspection or editing.",
                input_model=GetFlowgraphArgs,
                handler=self._tool_get_flowgraph,
                mutating=False,
            ),
            _ToolSpec(
                name="validate_flowgraph",
                description=(
                    "Validate a FlowGraph JSON (DAG structure, port compatibility, parameters, referenced "
                    "workspace resources, and call budget) before saving or running it."
                ),
                input_model=ValidateFlowgraphArgs,
                handler=self._tool_validate_flowgraph,
                mutating=False,
            ),
            _ToolSpec(
                name="save_flowgraph",
                description=(
                    "Validate and save a FlowGraph as a named version in the workspace. By default clears "
                    "node coordinates so GraphStudio auto-layouts the graph when opened in the frontend."
                ),
                input_model=SaveFlowgraphArgs,
                handler=self._tool_save_flowgraph,
                mutating=True,
            ),
            _ToolSpec(
                name="run_flowgraph",
                description=(
                    "Execute a saved or inline FlowGraph on a question/input, persist the run report for "
                    "UI Trace inspection, and return answer, citations, cost, usage, and trace summary."
                ),
                input_model=RunFlowgraphArgs,
                handler=self._tool_run_flowgraph,
                mutating=False,
            ),
            _ToolSpec(
                name="evaluate_flowgraph",
                description=(
                    "Benchmark a saved or inline FlowGraph on a Golden Dataset using AI Studio's experiment "
                    "engine and return dev/test metrics, latency, cost, and warnings."
                ),
                input_model=EvaluateFlowgraphArgs,
                handler=self._tool_evaluate_flowgraph,
                mutating=False,
            ),
        ]
        for spec in specs:
            self._tools[spec.name] = spec

    # ------------------------------------------------------------------
    # Resolution helpers
    # ------------------------------------------------------------------

    def _resolve_saved_graph(self, graph_id: str | None, name: str | None) -> dict[str, Any]:
        if graph_id:
            return self.store.load_graph(graph_id)
        if name and name.strip():
            target = name.strip().casefold()
            for row in self.store.list_graphs():
                if row["name"].strip().casefold() == target:
                    return self.store.load_graph(row["id"])
            available = [row["name"] for row in self.store.list_graphs()[:20]]
            hint = f" Disponibili: {', '.join(available)}" if available else " Nessun FlowGraph salvato."
            raise ResourceNotFoundError(f"FlowGraph non trovato: {name!r}.{hint}")
        raise ValueError("Specifica `graph_id` o `name`.")

    def _resolve_graph_input(
        self, graph_id: str | None, name: str | None, inline_graph: dict[str, Any] | None
    ) -> tuple[Graph, str]:
        sources = sum(bool(x) for x in (graph_id, name, inline_graph is not None))
        if sources == 0:
            raise ValueError("Specifica esattamente uno tra `graph_id`, `name` o `graph`.")
        if inline_graph is not None and (graph_id or name):
            raise ValueError("Usa `graph` oppure `graph_id`/`name`, non entrambi.")
        if inline_graph is not None:
            parsed = Graph.model_validate(inline_graph)
            if parsed.kind != "query":
                raise ValueError("AI Studio FlowGraph supporta grafi con kind='query'.")
            return parsed, "inline"
        saved = self._resolve_saved_graph(graph_id, name)
        parsed = Graph.model_validate(saved["graph"])
        if parsed.kind != "query":
            raise ValueError("AI Studio FlowGraph supporta grafi con kind='query'.")
        return parsed, saved["name"]

    def _resolve_dataset(self, dataset_id: str | None, dataset_name: str | None) -> dict[str, Any]:
        if dataset_id:
            return datasets_mod.load(self.store, dataset_id)
        if dataset_name and dataset_name.strip():
            target = dataset_name.strip().casefold()
            ds_dir = datasets_mod.directory(self.store)
            available: list[str] = []
            for path in sorted(ds_dir.glob("*.json")):
                try:
                    loaded = datasets_mod.load(self.store, path.stem)
                except ValueError:
                    continue
                available.append(str(loaded.get("name", "")))
                if str(loaded.get("name", "")).strip().casefold() == target:
                    return loaded
            hint = f" Disponibili: {', '.join(available)}" if available else " Nessun dataset salvato."
            raise ResourceNotFoundError(f"Golden Dataset non trovato: {dataset_name!r}.{hint}")
        raise ValueError("Specifica `dataset_id` o `dataset_name`.")

    def _embedding_config(self):
        return self.embedder.config if self.embedder is not None else resolve_embedding_config(self.store)

    # ------------------------------------------------------------------
    # Tool implementations
    # ------------------------------------------------------------------

    def _tool_list_workspace_resources(
        self, args: ListWorkspaceResourcesArgs, _progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        indexes_raw = self.store.list_indexes()[: args.max_items]
        indexes = []
        for item in indexes_raw:
            entry = dict(item)
            entry["has_vectors"] = self.store.find_any_vector_index(item["id"]) is not None
            if args.include_documents:
                try:
                    snap = self.store.load_index(item["id"])
                    entry["documents"] = [doc.name for doc in snap.documents]
                except ValueError:
                    entry["documents"] = []
            indexes.append(entry)

        ds_dir = datasets_mod.directory(self.store)
        datasets = []
        for path in sorted(ds_dir.glob("*.json"))[: args.max_items]:
            try:
                datasets.append(datasets_mod.summary(datasets_mod.load(self.store, path.stem)))
            except ValueError:
                continue

        providers = []
        for profile in list_providers(self.store, private=False):
            sanitized = _strip_secrets(public_profile(profile))
            cached_models = sanitized.pop("models_cache", None)
            sanitized["models_count"] = len(cached_models) if isinstance(cached_models, list) else 0
            providers.append(sanitized)

        return {
            "workspace_id": self.store.workspace_id(),
            "active_index_id": self.store.active_index_id(),
            "read_only": self.read_only,
            "local_ingest_enabled": bool(self.allowed_paths) and not self.read_only,
            "indexes": indexes,
            "flowgraphs": self.store.list_graphs()[: args.max_items],
            "knowledge_graphs": self.store.list_knowledge_graphs()[: args.max_items],
            "ingestion_pipelines": self.store.list_ingestion_pipelines()[: args.max_items],
            "datasets": datasets,
            "providers": providers,
            "role_defaults": load_roles(self.store).model_dump(mode="json"),
        }

    def _tool_rag_search(self, args: RagSearchArgs, _progress: _ToolProgressAdapter) -> dict[str, Any]:
        index = self.store.load_index(args.index_id)
        if args.document_name and args.document_name not in {d.name for d in index.documents}:
            raise ValueError(f"Documento non presente nell'indice: {args.document_name!r}")

        filters = {"name": args.document_name} if args.document_name else {}
        if args.mode == "graphrag":
            cfg = GraphRetrievalConfig(
                top_k=args.top_k,
                context_tokens=args.context_tokens,
                filters=filters,
                section_contains=args.section_contains,
                knowledge_graph_id=args.knowledge_graph_id,
                search_mode=args.graph_mode,
            )
            actual_embedder = None
            if knowledge_requirements(cfg)["graph_vectors"]:
                actual_embedder = self.embedder or OpenRouterEmbedder(
                    resolve_embedding_config(self.store), store=self.store
                )
            hits, meta = graph_retrieve(
                index, self.store, args.query.strip(), cfg, embedder=actual_embedder
            )
            documents = {doc.id: doc for doc in index.documents}
            hits_payload = []
            for rank, hit in enumerate(hits, 1):
                chunk = hit.chunk
                src = chunk.context_source or chunk.source
                doc = documents.get(src.document_id)
                hits_payload.append(
                    {
                        "rank": rank,
                        "chunk_id": chunk.id,
                        "document_id": src.document_id,
                        "name": doc.name if doc else "",
                        "page": chunk.page,
                        "section": chunk.section,
                        "start": src.start,
                        "end": src.end,
                        "score": hit.score,
                        "text": (doc.text[src.start : src.end] if doc else chunk.text),
                    }
                )
            return {
                "mode": "graphrag",
                "index_id": index.id,
                "knowledge_graph_id": meta.get("knowledge_graph_id"),
                "hits": hits_payload,
                "graph": meta.get("graph"),
            }

        if args.mode == "hybrid" and args.candidate_k < args.top_k:
            raise ValueError("Il numero di candidati (`candidate_k`) deve essere almeno `top_k`.")

        cfg = RetrievalConfig(
            mode=args.mode,
            top_k=args.top_k,
            context_tokens=args.context_tokens,
            filters=filters,
            candidate_k=args.candidate_k,
            rrf_k=args.rrf_k,
            section_contains=args.section_contains,
        )
        report = run_query(
            args.query.strip(),
            index,
            self.store,
            self.get_counter(),
            cfg,
            generate=False,
            embedder=self.embedder,
        )
        citations_by_chunk = {
            c["chunk_id"]: c for c in (report.get("context_citations") or ()) if c.get("chunk_id")
        }
        documents = {doc.id: doc for doc in index.documents}
        hits_payload = []
        for rank, hit in enumerate(report.get("retrieved") or (), 1):
            chunk = hit.get("chunk") or {}
            chunk_id = chunk.get("id")
            cit = citations_by_chunk.get(chunk_id)
            src = (cit or {}).get("source") or chunk.get("context_source") or chunk.get("source") or {}
            doc = documents.get(src.get("document_id"))
            start = src.get("start")
            end = src.get("end")
            text = (
                doc.text[start:end]
                if doc is not None and isinstance(start, int) and isinstance(end, int)
                else chunk.get("text", "")
            )
            hits_payload.append(
                {
                    "rank": rank,
                    "label": cit.get("label") if cit else None,
                    "chunk_id": chunk_id,
                    "document_id": src.get("document_id"),
                    "name": (cit or {}).get("name") or (doc.name if doc else ""),
                    "page": chunk.get("page"),
                    "section": chunk.get("section"),
                    "start": start,
                    "end": end,
                    "score": hit.get("score"),
                    "text": text,
                }
            )
        return {
            "run_id": report["run_id"],
            "status": report["status"],
            "mode": args.mode,
            "index_id": index.id,
            "error": report.get("error"),
            "context_tokens_e5": report.get("context_tokens_e5", 0),
            "hits": hits_payload,
            "citations": report.get("context_citations", []),
        }

    def _tool_ingest_sources(
        self, args: IngestSourcesArgs, progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        if not args.paths and not args.urls:
            raise ValueError("Specifica almeno un elemento in `paths` o `urls`.")

        pipeline = resolve_ingestion_pipeline(self.store, args.pipeline)
        req_kwargs: dict[str, Any] = {}
        if pipeline is not None:
            req_kwargs.update(
                parsing=pipeline["parsing"],
                chunking=pipeline["chunking"],
                collection_mode=pipeline["collection_mode"],
                prepare_embeddings=pipeline["prepare_embeddings"],
                late_chunking_mode=pipeline["late_chunking_mode"],
            )
        if args.collection_mode is not None:
            req_kwargs["collection_mode"] = args.collection_mode
        if args.prepare_embeddings is not None:
            req_kwargs["prepare_embeddings"] = args.prepare_embeddings
        if args.late_chunking_mode is not None:
            req_kwargs["late_chunking_mode"] = args.late_chunking_mode
        if args.index_name is not None:
            req_kwargs["index_name"] = args.index_name
        req = QuickIndexRequest.model_validate(req_kwargs)

        lock_keys = ["index_build"]
        if req.prepare_embeddings:
            lock_keys.append("semantic_index")

        with self.locks.hold(
            lock_keys,
            "Un'operazione di indicizzazione è già in corso. Attendi il completamento.",
            raise_http=False,
        ):
            job = create_import_from_sources(
                self.store,
                paths=args.paths,
                urls=args.urls,
                allowed_roots=self.allowed_paths,
            )
            result = run_quick_index(
                self.store,
                self.get_counter,
                job["id"],
                req,
                parser=self.parser,
                generator=self.generator,
                embedder=self.embedder,
                ctx=progress,
            )
            result["pipeline_used"] = pipeline["name"] if pipeline else None
            return result

    def _tool_get_flowgraph_catalog(
        self, args: GetFlowgraphCatalogArgs, _progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "nodes": node_catalog(args.locale, include_control=args.scope == "strategy"),
        }
        if args.include_templates:
            payload["templates"] = template_catalog(args.locale)
        if args.template_name:
            try:
                chunk_config = self.store.load_index().chunk_config
            except ValueError:
                chunk_config = ChunkConfig()
            payload["template_graph"] = template_graph(chunk_config, args.template_name).model_dump(
                mode="json"
            )
        return payload

    def _tool_get_flowgraph(self, args: GetFlowgraphArgs, _progress: _ToolProgressAdapter) -> dict[str, Any]:
        saved = self._resolve_saved_graph(args.graph_id, args.name)
        normalized = Graph.model_validate(saved["graph"]).normalized()
        return {
            "id": saved["id"],
            "name": saved["name"],
            "created_at": saved["created_at"],
            "graph": safe_graph_snapshot(normalized),
        }

    def _tool_validate_flowgraph(
        self, args: ValidateFlowgraphArgs, _progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        parsed = Graph.model_validate(args.graph)
        if parsed.kind != "query":
            raise ValueError("AI Studio FlowGraph supporta grafi con kind='query'.")
        if args.index_id:
            index = self.store.load_index(args.index_id)
        else:
            try:
                index = self.store.load_index()
            except ValueError:
                index = None
        plan = execution_plan(
            parsed,
            index,
            self.store,
            self._embedding_config(),
            generate=args.generate,
            max_api_calls=args.max_api_calls,
            conversation_id=args.conversation_id,
            task_generator=self.task_generator,
            generator=self.generator,
            check_credentials=True,
            allow_invalid=True,
            locale=args.locale,
        )
        return {
            **plan,
            "semantic_hash": parsed.normalized().semantic_hash(),
        }

    def _tool_save_flowgraph(
        self, args: SaveFlowgraphArgs, _progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        parsed = Graph.model_validate(args.graph)
        if parsed.kind != "query":
            raise ValueError("AI Studio FlowGraph supporta grafi con kind='query'.")
        # Always enforce structural DAG and port compatibility before saving.
        parsed.validate_graph()
        normalized = parsed.normalized()
        if args.clear_layout:
            normalized = normalized.model_copy(update={"layout": {}})

        can_run = True
        warnings: list[str] = []
        if args.run_validation:
            if args.index_id:
                index = self.store.load_index(args.index_id)
            else:
                try:
                    index = self.store.load_index()
                except ValueError:
                    index = None
            plan = execution_plan(
                normalized,
                index,
                self.store,
                self._embedding_config(),
                generate=True,
                max_api_calls=12,
                task_generator=self.task_generator,
                generator=self.generator,
                check_credentials=True,
                allow_invalid=True,
                locale=args.locale,
            )
            can_run = bool(plan.get("can_run", False))
            warnings = list(plan.get("warnings") or ())

        clean_name = args.name.strip()
        if not clean_name:
            raise ValueError("Inserisci un nome valido per il FlowGraph.")
        saved = self.store.save_graph(clean_name, safe_graph_snapshot(normalized))
        return {
            "id": saved["id"],
            "name": saved["name"],
            "created_at": saved["created_at"],
            "semantic_hash": normalized.semantic_hash(),
            "can_run": can_run,
            "warnings": warnings,
            "frontend_hint": (
                "Saved in workspace; GraphStudio will show a live notification "
                "and auto-layout nodes when opened."
            ),
        }

    def _tool_run_flowgraph(self, args: RunFlowgraphArgs, _progress: _ToolProgressAdapter) -> dict[str, Any]:
        graph_obj, graph_label = self._resolve_graph_input(args.graph_id, args.name, args.graph)
        requires_index = graph_requires_index(graph_obj)
        requires_question = graph_requires_question(graph_obj)
        question_clean = args.question.strip()
        if requires_question and not question_clean:
            raise ValueError("Inserisci una domanda (`question`).")

        if requires_index or args.index_id:
            index = self.store.load_index(args.index_id)
        else:
            try:
                index = self.store.load_index()
            except ValueError:
                index = None

        if self.locks.is_locked("experiment"):
            raise ResourceBusyError("Un esperimento è già in corso. Attendi il completamento.")

        exec_key = f"execution:{uuid4().hex}"
        lock_keys = [exec_key]
        if args.conversation_id:
            lock_keys.append(f"conversation:{args.conversation_id}")

        with self.locks.hold(
            lock_keys,
            "Un'esecuzione è già in corso. Attendi il completamento.",
            raise_http=False,
        ):
            if self.locks.is_locked("experiment"):
                raise ResourceBusyError("Un esperimento è già in corso. Attendi il completamento.")
            validate_conversation(
                self.store,
                args.conversation_id,
                index.id if index is not None else None,
                args.conversation_revision,
            )
            plan = execution_plan(
                graph_obj,
                index,
                self.store,
                self._embedding_config(),
                generate=args.generate,
                max_api_calls=args.max_api_calls,
                conversation_id=args.conversation_id,
                task_generator=self.task_generator,
                generator=self.generator,
                check_credentials=True,
            )
            if plan.get("requires_question") and not question_clean:
                raise ValueError("Inserisci una domanda (`question`).")
            if not plan["can_run"]:
                raise ValueError("; ".join(plan["warnings"]))

            result = run_query(
                question_clean,
                index,
                self.store,
                self.get_counter(),
                RetrievalConfig(),
                generate=args.generate,
                generator=self.generator,
                embedder=self.embedder,
                graph=graph_obj,
                task_generator=self.task_generator,
                reranker=self.reranker,
                max_api_calls=args.max_api_calls,
                max_estimated_tokens=args.max_estimated_tokens,
                conversation_id=args.conversation_id,
                conversation_revision=args.conversation_revision,
            )
            result_index = self.store.load_index(result["index_id"]) if result.get("index_id") else None
            metrics = run_metrics(result, result_index, None)
            self.store.save_web_metadata(result["run_id"], {"metrics": metrics, "benchmark": None})

        trace_summary = [
            {
                "node_id": ev.get("node_id"),
                "node_type": ev.get("node_type"),
                "status": ev.get("status"),
                "duration_ms": ev.get("duration_ms"),
            }
            for ev in (result.get("trace") or ())
        ]
        return {
            "run_id": result["run_id"],
            "flowgraph": graph_label,
            "status": result["status"],
            "index_id": result.get("index_id"),
            "answer": result.get("answer"),
            "error": result.get("error"),
            "citations": result.get("context_citations", []),
            "usage": result.get("usage"),
            "cost_usd": result.get("cost"),
            "duration_ms": result.get("duration_ms"),
            "response_model": result.get("response_model"),
            "upstream_provider": result.get("upstream_provider"),
            "trace_summary": trace_summary,
        }

    @staticmethod
    def _baseline_eval_axes(graph_obj: Graph) -> list[experiments_mod.Axis]:
        """Build a single identity axis so `experiments.search` evaluates one FlowGraph as-is."""
        active_ids = set(graph_obj.validate_graph())
        for node in graph_obj.nodes:
            if node.id not in active_ids:
                continue
            params = node.parameters or {}
            for key, value in params.items():
                if isinstance(value, (bool, int, float, str)):
                    return [experiments_mod.Axis(node_id=node.id, field=key, values=[value])]
        raise ValueError(
            "Impossibile valutare questo FlowGraph senza parametri scalari su un nodo attivo."
        )

    def _tool_evaluate_flowgraph(
        self, args: EvaluateFlowgraphArgs, _progress: _ToolProgressAdapter
    ) -> dict[str, Any]:
        graph_obj, graph_label = self._resolve_graph_input(args.graph_id, args.name, args.graph)
        dataset = self._resolve_dataset(args.dataset_id, args.dataset_name)
        index_id = args.index_id or dataset.get("index_id") or self.store.load_index().id

        if self.locks.has_prefix("execution:"):
            raise ResourceBusyError("Attendi il completamento dell'esecuzione in corso.")

        req = experiments_mod.SearchRequest(
            name=args.experiment_name or f"MCP eval · {graph_label}"[:100],
            mode="single_graph",
            index_id=index_id,
            dataset_id=dataset["id"],
            graph=graph_obj,
            axes=self._baseline_eval_axes(graph_obj),
            objective=args.objective,
            evaluation_k=args.evaluation_k,
            validate_test=args.validate_test,
            max_api_calls=args.max_api_calls,
            max_estimated_tokens=args.max_estimated_tokens,
            judge_provider_id=args.judge_provider_id,
            judge_model=args.judge_model,
            ignore_cache=args.ignore_cache,
        )
        with self.locks.hold(
            "experiment",
            "Un esperimento è già in corso. Attendi il completamento.",
            raise_http=False,
        ):
            report = experiments_mod.search(
                req,
                self.store,
                self.get_counter(),
                self._embedding_config(),
                generator=self.generator,
                task_generator=self.task_generator,
                judge_generator=self.judge_generator,
                embedder=self.embedder,
                reranker=self.reranker,
            )

        exp_id = uuid4().hex
        exp_dir = self.store.root / "experiments"
        exp_dir.mkdir(exist_ok=True)
        persisted = {
            **report,
            "id": exp_id,
            "created_at": report.get("created_at") or datetime.now(UTC).isoformat(),
        }
        write_json(exp_dir / f"{exp_id}.json", persisted)

        compact_variants = []
        for variant in (report.get("variants") or ()):
            compact_variants.append(
                {
                    "id": variant.get("id"),
                    "label": variant.get("label"),
                    "status": variant.get("status"),
                    "score": variant.get("score"),
                    "summary": variant.get("summary"),
                    "constraint_violations": variant.get("constraint_violations"),
                }
            )
        return {
            "experiment_id": exp_id,
            "flowgraph": graph_label,
            "dataset_id": dataset["id"],
            "dataset_name": dataset.get("name"),
            "index_id": index_id,
            "objective": args.objective,
            "status": report.get("status"),
            "best": report.get("best"),
            "variants": compact_variants,
            "holdout": report.get("holdout", []),
            "warnings": report.get("warnings", []),
            "cache_hits": report.get("cache_hits", 0),
            "cache_misses": report.get("cache_misses", 0),
        }

    # ------------------------------------------------------------------
    # JSON-RPC 2.0 protocol dispatch
    # ------------------------------------------------------------------

    def _run_with_runtime_context(self, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        active_config = self.platform_config or PlatformConfig.from_env()
        cfg_token = platform_config_var.set(active_config)
        exec_token = local_execution.set(
            is_local_execution_enabled(self.allow_local_execution)
        )
        settings_token = (
            runtime_settings.set(workspace_runtime_settings(self.store))
            if runtime_settings.get() is None
            else None
        )
        try:
            return fn()
        finally:
            if settings_token is not None:
                runtime_settings.reset(settings_token)
            local_execution.reset(exec_token)
            platform_config_var.reset(cfg_token)

    def _list_tools_payload(self) -> list[dict[str, Any]]:
        tools = []
        for spec in self._tools.values():
            if self.read_only and spec.mutating:
                continue
            tools.append(
                {
                    "name": spec.name,
                    "description": spec.description,
                    "inputSchema": spec.input_model.model_json_schema(),
                }
            )
        return tools

    @staticmethod
    def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    @staticmethod
    def _rpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def handle_message(
        self,
        raw_message: Any,
        *,
        session_protocol: str | None = None,
        progress_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """Process one JSON-RPC 2.0 request or notification and return `(response, protocol)`."""
        protocol = (
            session_protocol if session_protocol in SUPPORTED_MCP_PROTOCOLS else DEFAULT_PROTOCOL_VERSION
        )
        if not isinstance(raw_message, dict) or raw_message.get("jsonrpc") != "2.0":
            return self._rpc_error(None, -32600, "Invalid JSON-RPC 2.0 request"), protocol

        method = raw_message.get("method")
        if not isinstance(method, str) or not method:
            return self._rpc_error(raw_message.get("id"), -32600, "Missing or invalid method"), protocol

        is_notification = "id" not in raw_message
        req_id = raw_message.get("id")
        params = raw_message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return (None, protocol) if is_notification else (
                self._rpc_error(req_id, -32602, "Params must be an object"),
                protocol,
            )

        if method == "notifications/initialized" or method.startswith("notifications/"):
            return None, protocol

        if method == "initialize":
            client_proto = params.get("protocolVersion")
            negotiated = (
                client_proto if isinstance(client_proto, str) and client_proto in SUPPORTED_MCP_PROTOCOLS
                else DEFAULT_PROTOCOL_VERSION
            )
            result = {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": SERVER_INSTRUCTIONS,
            }
            return (None, negotiated) if is_notification else (self._rpc_result(req_id, result), negotiated)

        if method == "ping":
            return (None, protocol) if is_notification else (self._rpc_result(req_id, {}), protocol)

        if method == "tools/list":
            result = {"tools": self._list_tools_payload()}
            return (None, protocol) if is_notification else (self._rpc_result(req_id, result), protocol)

        if method == "tools/call":
            if is_notification:
                return None, protocol
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or tool_name not in self._tools:
                return self._rpc_error(req_id, -32602, f"Unknown tool: {tool_name!r}"), protocol
            spec = self._tools[tool_name]
            if self.read_only and spec.mutating:
                err_payload = {
                    "error": (
                        f"Tool '{tool_name}' is disabled because the MCP server "
                        "is running in --read-only mode."
                    )
                }
                res: dict[str, Any] = {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "isError": True,
                }
                if protocol in STRUCTURED_CONTENT_PROTOCOLS:
                    res["structuredContent"] = err_payload
                return self._rpc_result(req_id, res), protocol

            raw_args = params.get("arguments")
            if raw_args is None:
                raw_args = {}
            if not isinstance(raw_args, dict):
                return self._rpc_error(req_id, -32602, "Tool arguments must be an object"), protocol

            try:
                validated_args = spec.input_model.model_validate(raw_args)
            except ValidationError as error:
                details = [
                    {"loc": list(item["loc"]), "msg": item["msg"], "type": item["type"]}
                    for item in error.errors()
                ]
                return (
                    self._rpc_error(req_id, -32602, f"Invalid arguments for '{tool_name}': {details}"),
                    protocol,
                )

            meta = params.get("_meta")
            progress_token = meta.get("progressToken") if isinstance(meta, dict) else None
            progress = _ToolProgressAdapter(progress_token=progress_token, sink=progress_sink)
            try:
                output = self._run_with_runtime_context(lambda: spec.handler(validated_args, progress))
                clean_output = _strip_secrets(output)
                res = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(clean_output, ensure_ascii=False, allow_nan=False),
                        }
                    ],
                    "isError": False,
                }
                if protocol in STRUCTURED_CONTENT_PROTOCOLS:
                    res["structuredContent"] = clean_output
                return self._rpc_result(req_id, res), protocol
            except (ResourceBusyError, ValueError, RuntimeError, OSError) as error:
                err_payload = {"error": str(error), "type": type(error).__name__}
                res = {
                    "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                    "isError": True,
                }
                if protocol in STRUCTURED_CONTENT_PROTOCOLS:
                    res["structuredContent"] = err_payload
                return self._rpc_result(req_id, res), protocol

        return (None, protocol) if is_notification else (
            self._rpc_error(req_id, -32601, f"Method not found: {method}"),
            protocol,
        )


# ---------------------------------------------------------------------------
# Transports: stdio & Streamable HTTP (/mcp)
# ---------------------------------------------------------------------------


def run_stdio_server(server: AIStudioMCPServer, *, stdin=None, stdout=None) -> int:
    """Run MCP JSON-RPC 2.0 loop over stdin/stdout with strict stdout isolation."""
    inp = stdin or sys.stdin
    out = stdout or sys.stdout
    original_stdout = sys.stdout
    write_lock = threading.Lock()
    session_protocol: str | None = None

    def write_message(payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n"
        with write_lock:
            out.write(encoded)
            out.flush()

    if stdout is None:
        sys.stdout = sys.stderr
    try:
        for raw_line in inp:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as error:
                write_message(
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": f"Parse error: {error.msg}"},
                    }
                )
                continue
            response, negotiated = server.handle_message(
                message,
                session_protocol=session_protocol,
                progress_sink=write_message,
            )
            if isinstance(message, dict) and message.get("method") == "initialize":
                session_protocol = negotiated
            if response is not None:
                write_message(response)
        return 0
    finally:
        if stdout is None:
            sys.stdout = original_stdout
        close_http_clients()


def install_http_mcp(
    app: FastAPI,
    server: AIStudioMCPServer,
    *,
    token_env: str = "RAGLAB_MCP_TOKEN",
) -> None:
    """Mount Streamable HTTP MCP endpoints (`POST /mcp`, `DELETE /mcp`, `GET /mcp` -> 405)."""
    sessions: OrderedDict[str, dict[str, Any]] = OrderedDict()
    sessions_lock = threading.Lock()

    def _check_bearer(request: Request) -> JSONResponse | None:
        expected = os.getenv(token_env, "").strip()
        if not expected:
            return None
        auth = request.headers.get("authorization") or ""
        prefix = "Bearer "
        if not auth.startswith(prefix) or not hmac.compare_digest(auth[len(prefix) :], expected):
            return JSONResponse(
                {"detail": "Token MCP mancante o non valido"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None

    def _store_session(protocol: str) -> str:
        session_id = uuid4().hex
        with sessions_lock:
            sessions[session_id] = {"protocol": protocol, "created_at": time.time()}
            sessions.move_to_end(session_id)
            while len(sessions) > MAX_HTTP_SESSIONS:
                sessions.popitem(last=False)
        return session_id

    @app.post("/mcp")
    async def mcp_post(request: Request):
        auth_error = _check_bearer(request)
        if auth_error is not None:
            return auth_error

        header_proto = request.headers.get("mcp-protocol-version")
        if header_proto and header_proto not in SUPPORTED_MCP_PROTOCOLS:
            return JSONResponse(
                {"detail": f"Unsupported MCP-Protocol-Version: {header_proto}"},
                status_code=400,
            )

        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}},
                status_code=400,
            )

        method = body.get("method") if isinstance(body, dict) else None
        session_id = request.headers.get("mcp-session-id")
        session_protocol = header_proto

        if method != "initialize" and session_id:
            with sessions_lock:
                session = sessions.get(session_id)
                if session is None:
                    return JSONResponse({"detail": "MCP session not found"}, status_code=404)
                sessions.move_to_end(session_id)
                session_protocol = session["protocol"]

        response, negotiated = await anyio.to_thread.run_sync(
            lambda: server.handle_message(body, session_protocol=session_protocol)
        )

        headers: dict[str, str] = {"MCP-Protocol-Version": negotiated}
        if method == "initialize":
            headers["Mcp-Session-Id"] = _store_session(negotiated)
        elif session_id:
            headers["Mcp-Session-Id"] = session_id

        if response is None:
            return Response(status_code=202, headers=headers)
        return JSONResponse(response, headers=headers)

    @app.delete("/mcp")
    async def mcp_delete(request: Request):
        auth_error = _check_bearer(request)
        if auth_error is not None:
            return auth_error
        session_id = request.headers.get("mcp-session-id")
        if not session_id:
            return JSONResponse({"detail": "Missing Mcp-Session-Id header"}, status_code=404)
        with sessions_lock:
            removed = sessions.pop(session_id, None)
        if removed is None:
            return JSONResponse({"detail": "MCP session not found"}, status_code=404)
        return Response(status_code=204)

    @app.get("/mcp")
    async def mcp_get():
        return Response(status_code=405, headers={"Allow": "POST, DELETE"})
