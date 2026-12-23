from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from raglab.config import PlatformConfig, is_local_execution_enabled, platform_config_var
from raglab.embeddings import (
    OpenRouterEmbedder,
    indexing_plan,
    prepare_vectors,
    resolve_embedding_config,
)
from raglab.evaluation import load_questions
from raglab.generation import DEFAULT_MODEL, ConfigurationError, GenerationError
from raglab.graph_revisions import public_workspace_dependencies, safe_graph_snapshot, safe_node_parameters
from raglab.graphs import Graph
from raglab.http_client import close_http_clients
from raglab.i18n import get_locale, reset_locale, set_locale, tr
from raglab.jobs import JobError, JobManager, respond
from raglab.jobs import install as install_jobs
from raglab.judging import judge_answer
from raglab.locks import ResourceLockRegistry
from raglab.metrics import run_metrics
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.observability import flush as flush_observability
from raglab.pipeline_models import RewriteConfig
from raglab.progress import current as progress_current
from raglab.runtime import local_execution
from raglab.runtime import settings as runtime_settings
from raglab.service import load_counter, query
from raglab.storage import ResourceConflictError, ResourceNotFoundError, Store
from raglab.url_credentials import public_url

RunId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
IndexId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ChunkingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: ChunkConfig
    document_name: str | None = Field(default=None, max_length=300)
    max_calls: int = Field(default=50, ge=1, le=100)
    max_tokens: int = Field(default=500000, ge=1, le=2000000)
    source_index_id: IndexId
    activate: bool = True


class SemanticIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    late_chunking_mode: Literal["off", "http", "local"] | None = None
    provider_id: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=150)
    index_id: IndexId | None = None


class RenameIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=120)


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(default="", max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    context_tokens: int = Field(default=2400, ge=128, le=8000)
    document_name: str | None = Field(default=None, max_length=300)
    benchmark_id: str | None = Field(default=None, max_length=100)
    generate: bool = True
    mode: str = Field(default="bm25", pattern=r"^(bm25|dense|hybrid)$")
    candidate_k: int = Field(default=20, ge=1, le=100)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    min_score: float | None = Field(default=None, ge=-1, allow_inf_nan=False)
    max_per_document: int | None = Field(default=None, ge=1, le=100)
    section_contains: str | None = Field(default=None, min_length=1, max_length=200)
    graph: Graph | None = None
    index_id: IndexId | None = None
    max_api_calls: int = Field(default=12, ge=1, le=30)
    max_estimated_tokens: int = Field(default=100000, ge=1000, le=500000)
    conversation_id: RunId | None = None
    conversation_revision: int | None = Field(default=None, ge=0)
    rewrite: RewriteConfig | None = None


class GraphRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph: Graph
    index_id: IndexId | None = None
    generate: bool = True
    max_api_calls: int = Field(default=12, ge=1, le=30)
    conversation_id: RunId | None = None
    conversation_revision: int | None = Field(default=None, ge=0)
    locale: Literal["en", "it"] | None = None


class SaveGraphRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    graph: Graph
    name: str = Field(min_length=1, max_length=80)


class RenameGraphRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)


class FlowgraphDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=80)
    graph: Graph
    selected_version_id: str | None = Field(default=None, max_length=64)
    generate: bool = True
    max_calls: int = Field(default=12, ge=1, le=30)
    max_tokens: int = Field(default=100000, ge=1000, le=500000)
    question: str = Field(default="", max_length=4000)
    example_id: str = Field(default="", max_length=100)
    updated_at: int | None = None


class NodeLibraryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    node_type: str = Field(min_length=1, max_length=80)
    parameters: dict = Field(default_factory=dict)
    definition_id: str | None = Field(default=None, min_length=1, max_length=64)
    source_revision_id: str | None = Field(default=None, min_length=1, max_length=64)


class UIPreferencesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["light", "dark"] | None = None
    locale: Literal["it", "en"] | None = None
    advisor_beta: bool | None = None


def create_app(
    workspace: Path = Path("workspace"),
    tokenizer_dir: Path = Path(".cache/e5-tokenizer"),
    questions_path: Path = Path("data/fastapi-pilot/questions.dev.json"),
    *,
    counter=None,
    generator=None,
    judge_generator=None,
    embedder=None,
    task_generator=None,
    reranker=None,
    config: PlatformConfig | None = None,
    allow_local_execution: bool | None = None,
) -> FastAPI:
    load_dotenv(Path.cwd() / ".env", override=False)
    platform_config = config or PlatformConfig.from_env()
    if allow_local_execution is not None:
        platform_config = replace(platform_config, allow_local_execution=allow_local_execution)
    local_execution_override: bool | None = (
        allow_local_execution
        if allow_local_execution is not None
        else (config.allow_local_execution if config is not None else None)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        close_http_clients()
        flush_observability()

    app = FastAPI(title="AI Studio", version="0.2.0", lifespan=lifespan)
    app.state.config = platform_config
    app.state.local_execution_override = local_execution_override
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(platform_config.allowed_hosts))
    store = Store(workspace)
    from raglab.agent_tools import install as install_tools

    install_tools(app, store)
    from raglab.endpoint_tools import install as install_endpoint_tools

    install_endpoint_tools(app, store)
    from raglab.python_tools import install as install_python_tools

    install_python_tools(app, store)
    from raglab.skills_store import install as install_skills

    install_skills(app, store)
    from raglab.decisions import install as install_decisions

    install_decisions(app, store)
    from raglab.providers import install as install_providers

    install_providers(app, store)
    # Keep app.state.active exclusively isolated for advisor/api.py.
    active = threading.Lock()
    locks = ResourceLockRegistry(lock_dir=store.root / ".locks")
    jobs = JobManager(store)
    store.boot_id = jobs.boot_id
    store.reconcile_runs(jobs.boot_id)
    app.state.active = active
    app.state.locks = locks
    app.state.jobs = jobs
    app.state.store = store
    install_jobs(app, jobs)
    static_dir = Path(__file__).parent / "static"

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, error: RequestValidationError):
        # I payload dei form possono contenere segreti: mai rifletterli negli errori 422.
        return JSONResponse(
            {"detail": [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in error.errors()]},
            status_code=422,
        )

    @app.middleware("http")
    async def local_requests(request: Request, call_next):
        from raglab.providers import workspace_runtime_settings

        active_config = getattr(request.app.state, "config", platform_config)
        query_locale = (request.query_params.get("locale") or "").strip().lower()
        header_locale = (request.headers.get("x-ui-locale") or "").strip().lower()
        if query_locale in {"en", "it"}:
            resolved_locale = query_locale
        elif header_locale in {"en", "it"}:
            resolved_locale = header_locale
        else:
            prefs = store.load_ui_preferences()
            resolved_locale = prefs["locale"] if prefs.get("configured") else "en"
        locale_token = set_locale(resolved_locale)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if not active_config.is_origin_allowed(origin):
                reset_locale(locale_token)
                return JSONResponse(
                    {"detail": tr("Origine non consentita", "Origin not allowed", resolved_locale)},
                    status_code=403,
                )
        cfg_token = platform_config_var.set(active_config)
        exec_token = local_execution.set(is_local_execution_enabled(app_state=request.app.state))
        settings_token = (
            runtime_settings.set(workspace_runtime_settings(store))
            if runtime_settings.get() is None
            else None
        )
        try:
            response = await call_next(request)
        finally:
            if settings_token is not None:
                runtime_settings.reset(settings_token)
            local_execution.reset(exec_token)
            platform_config_var.reset(cfg_token)
            reset_locale(locale_token)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_index(index_id=None):
        try:
            return store.load_index(index_id)
        except ValueError as error:
            raise HTTPException(503, str(error)) from None

    def benchmark(index):
        if not questions_path.is_file():
            return []
        try:
            return load_questions(questions_path, index)
        except ValueError:
            return []

    def saved_run(run_id):
        try:
            report = store.load_run(run_id)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None
        if report.get("graph") is not None:
            report["graph"] = safe_graph_snapshot(report["graph"])
        for key in ("workspace_dependencies", "workspace_dependency_snapshots"):
            if isinstance(report.get(key), list):
                report[key] = public_workspace_dependencies(report[key])

        def sanitize(value):
            if isinstance(value, dict):
                for key, child in list(value.items()):
                    if key == "endpoint_url" and isinstance(child, str):
                        value[key] = public_url(child)
                    elif key == "endpoint_definition" and isinstance(child, dict):
                        definition = dict(child)
                        if isinstance(definition.get("url"), str):
                            definition["url"] = public_url(definition["url"])
                        value[key] = definition
                    else:
                        value[key] = sanitize(child)
                return value
            if isinstance(value, list):
                return [sanitize(child) for child in value]
            return value

        return sanitize(report)

    def public_run(report):
        index = None
        if report.get("index_id"):
            try:
                index = current_index(report["index_id"])
            except HTTPException:
                index = None
        metadata = store.load_web_metadata(report["run_id"])
        return {
            "run_id": report["run_id"],
            "execution_id": report.get("execution_id"),
            "index_id": index.id if index else report.get("index_id"),
            "chunk_config": (
                index.chunk_config.model_dump(mode="json") if index else report.get("chunk_config")
            ),
            "question": report["question"],
            "graph": safe_graph_snapshot(report["graph"]) if report.get("graph") is not None else None,
            "source_index_ids": report.get("source_index_ids", [index.id] if index else []),
            "agents": report.get("agents", {}),
            "graph_hash": report.get("graph_hash"),
            "effective_graph_hash": report.get("effective_graph_hash"),
            "node_revisions": report.get("node_revisions", []),
            "workspace_dependencies": public_workspace_dependencies(
                report.get("workspace_dependencies") or []
            ),
            "flow": report.get("flow"),
            "generation_enabled": report.get("generation_enabled"),
            "pipeline": report.get("pipeline"),
            "agent_decision": report.get("agent_decision"),
            "decisions": report.get("decisions", {}),
            "conversation_id": report.get("conversation_id"),
            "conversation_revision": report.get("conversation_revision"),
            "conversation_save_error": report.get("conversation_save_error"),
            "rewrite": report.get("rewrite"),
            "memory": report.get("memory"),
            "status": report["status"],
            "answer": report.get("answer"),
            "error": report.get("error"),
            "retrieved": report.get("retrieved", []),
            "context_citations": report.get("context_citations", []),
            "context_expansions": report.get("context_expansions", []),
            "excluded_from_context": report.get("excluded_from_context", []),
            "metrics": metadata.get("metrics") or run_metrics(report, index),
            "benchmark": metadata.get("benchmark"),
            "trace": [
                {
                    k: e.get(k)
                    for k in (
                        "sequence",
                        "node_path",
                        "configuration_node_path",
                        "node_id",
                        "node_type",
                        "status",
                        "duration_ms",
                        "error",
                        "diagnostics",
                        "input_bindings",
                        "node_revision",
                    )
                }
                for e in report.get("trace", [])
            ],
            "model": report.get("response_model") or report.get("generator_config", {}).get("model"),
            "upstream_provider": report.get("upstream_provider"),
            "judgment": store.load_judgment(report["run_id"]),
            "retrieval": report.get("retrieval") or {"mode": "bm25", "score_type": "bm25"},
        }

    @app.get("/api/status")
    def status():
        from raglab.providers import (
            DEFAULT_VISION_MODEL,
            load_roles,
            resolve_client_config,
            resolve_provider_profile,
        )

        roles = load_roles(store)
        configured, error, model, reasoning, gateway = False, None, DEFAULT_MODEL, None, "OpenRouter"
        try:
            gen_profile = resolve_provider_profile(store, role="generation")
            gateway = gen_profile.name
        except ValueError:
            gen_profile = None
        try:
            resolved_gen = resolve_client_config(store, role="generation")
            configured = True
            model = resolved_gen.model
            reasoning = resolved_gen.reasoning_enabled
        except ConfigurationError as problem:
            if gen_profile is not None and gen_profile.kind != "openrouter":
                model = roles.generation_model or DEFAULT_MODEL
                configured = True
            else:
                error = str(problem)

        vision_configured, vision_model = False, roles.vision_model or DEFAULT_VISION_MODEL
        try:
            vision_profile = resolve_provider_profile(store, role="vision")
        except ValueError:
            vision_profile = None
        try:
            resolved_vision = resolve_client_config(store, role="vision")
            vision_configured = True
            vision_model = resolved_vision.model
        except ConfigurationError:
            if vision_profile is not None and vision_profile.kind != "openrouter":
                vision_configured = True
        try:
            index = store.load_index()
            info = {
                "id": index.id,
                "name": store.get_index_name(index.id),
                "documents": len(index.documents),
                "chunks": len(index.chunks),
                "names": [d.name for d in index.documents],
                "chunk_tokens": index.chunk_config.max_tokens,
                "overlap": index.chunk_config.effective_parameters()["overlap"],
                "chunk_config": index.chunk_config.model_dump(mode="json"),
            }
        except ValueError:
            info = None
        semantic = None
        if info:
            try:
                from raglab.late_chunking import is_local_ml_available
                from raglab.providers import BUILTIN_OPENROUTER_ID, resolve_provider_profile
                from raglab.runtime import api_key as runtime_api_key

                embedding_config = embedder.config if embedder else resolve_embedding_config(store)
                effective_profile = resolve_provider_profile(
                    store, role="embedding", provider_id=embedding_config.provider_id
                )
                embed_configured = bool(
                    embedder is not None
                    or effective_profile.kind != "openrouter"
                    or (effective_profile.id == BUILTIN_OPENROUTER_ID and runtime_api_key())
                    or effective_profile.api_key.get_secret_value().strip()
                )
                descriptor = store.load_vector_index(index.id, embedding_config.semantic_hash())
                plan = indexing_plan(index, store, embedding_config)
                semantic = {
                    "ready": descriptor is not None,
                    "model": embedding_config.model,
                    "provider": embedding_config.provider,
                    "provider_id": effective_profile.id,
                    "provider_kind": effective_profile.kind,
                    "provider_name": effective_profile.name,
                    "embedding_configured": embed_configured,
                    "disabled_reason": (
                        None
                        if embed_configured
                        else "OpenRouter is selected for embeddings without an API key: "
                        "configure a key in Settings or choose a local embedding profile (e.g. Ollama)."
                    ),
                    "dimensions": embedding_config.dimensions,
                    "late_chunking_mode": embedding_config.late_chunking_mode,
                    "late_chunking_supported": bool(effective_profile.capabilities.late_chunking),
                    "local_ml_available": is_local_ml_available(),
                    "max_index_calls": embedding_config.max_index_calls,
                    "max_index_token_estimate": embedding_config.max_index_token_estimate,
                    **{k: v for k, v in plan.items() if k != "batches"},
                    "vector_index_id": descriptor["id"] if descriptor else None,
                }
            except (ValueError, ConfigurationError) as problem:
                semantic = {
                    "ready": False,
                    "embedding_configured": False,
                    "disabled_reason": str(problem),
                    "error": str(problem),
                }
        return {
            "gateway": gateway,
            "model": model,
            "llm_configured": configured,
            "vision_configured": vision_configured,
            "vision_model": vision_model,
            "configuration_error": error,
            "reasoning_enabled": reasoning,
            "allow_local_execution": is_local_execution_enabled(app_state=app.state),
            "index": info,
            "semantic": semantic,
        }

    @app.get("/api/chunking/catalog")
    def chunking_catalog(locale: Literal["en", "it"] | None = None):
        from raglab.chunking_service import catalog

        return catalog(locale)

    @app.get("/api/graphs/catalog")
    def graph_catalog(
        locale: Literal["en", "it"] | None = None,
        scope: Literal["query", "strategy"] = "query",
    ):
        from raglab.graph_studio import node_catalog, template_catalog

        resolved_locale = locale or get_locale()
        return {
            "nodes": node_catalog(resolved_locale, include_control=scope == "strategy"),
            "templates": template_catalog(resolved_locale),
        }

    @app.get("/api/graphs/template/{name}")
    def graph_template(name: str, rewrite: bool = False):
        from raglab.graph_studio import template_graph

        try:
            chunk_config = store.load_index().chunk_config
        except ValueError:
            chunk_config = ChunkConfig()
        try:
            graph = template_graph(chunk_config, name)
            if rewrite and not any(n.type == "rewrite" for n in graph.nodes):
                from raglab.graph_studio import add_rewrite

                graph = add_rewrite(graph, RewriteConfig())
            return graph.model_dump(mode="json")
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/graphs/validate")
    def validate_graph(body: GraphRequest):
        from raglab.graph_studio import execution_plan

        if body.index_id:
            index = current_index(body.index_id)
        else:
            try:
                index = store.load_index()
            except ValueError:
                index = None
        try:
            embedding_config = embedder.config if embedder else resolve_embedding_config(store)
            return execution_plan(
                body.graph,
                index,
                store,
                embedding_config,
                generate=body.generate,
                max_api_calls=body.max_api_calls,
                conversation_id=body.conversation_id,
                task_generator=task_generator,
                generator=generator,
                check_credentials=True,
                allow_invalid=True,
                locale=body.locale or get_locale(),
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/api/graphs")
    def saved_graphs():
        return store.list_graphs()

    @app.get("/api/node-library")
    def saved_node_definitions(search: str = Query(default="", max_length=100)):
        return store.list_node_definitions(search)

    @app.post("/api/node-library")
    def save_node_definition(body: NodeLibraryRequest):
        try:
            from raglab.graphs import node_parameter_model

            parameter_model = node_parameter_model(body.node_type)
            if parameter_model is None:
                raise HTTPException(422, tr("Tipo di nodo non supportato", "Unsupported node type"))
            source = store.load_node_definition(body.source_revision_id) if body.source_revision_id else None
            if source and source["node_type"] != body.node_type:
                raise HTTPException(
                    422,
                    tr(
                        "La revisione sorgente appartiene a un altro tipo di nodo",
                        "Source revision belongs to a different node type",
                    ),
                )
            if source and body.definition_id and source["definition_id"] != body.definition_id:
                raise HTTPException(
                    422,
                    tr(
                        "La revisione sorgente non corrisponde alla definizione selezionata",
                        "Source revision does not match the selected definition",
                    ),
                )
            parameters = parameter_model.model_validate(body.parameters).model_dump(mode="json")
            if body.node_type == "http":
                from raglab.endpoint_tools import endpoint

                endpoint_id = parameters.get("endpoint_id")
                if not endpoint_id:
                    raise HTTPException(
                        422,
                        tr(
                            "Seleziona un endpoint HTTP prima di salvarlo",
                            "Select an HTTP endpoint before saving",
                        ),
                    )
                current = endpoint(store, endpoint_id)
                parameters["endpoint_manifest"] = {
                    "endpoint_id": endpoint_id,
                    "name": current["name"],
                    "url": current["url"],
                    "input_schema": current["input_schema"],
                    "timeout_seconds": current["timeout_seconds"],
                }
                parameters = parameter_model.model_validate(parameters).model_dump(mode="json")
            return store.save_node_definition(
                body.name,
                body.node_type,
                safe_node_parameters(parameters),
                definition_id=source["definition_id"] if source else body.definition_id,
            )
        except ValidationError as error:
            raise HTTPException(422, error.errors()) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/api/node-library/{definition_id}")
    def load_node_definition(definition_id: str):
        try:
            saved = store.load_node_definition(definition_id)
            return {**saved, "parameters": safe_node_parameters(saved["parameters"])}
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/node-library/{definition_id}/revisions")
    def list_node_revisions(definition_id: str):
        try:
            return store.list_node_revisions(definition_id)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/graphs/draft")
    def get_graph_draft():
        draft = store.load_flowgraph_draft()
        if draft and "graph" in draft:
            draft = {**draft, "graph": safe_graph_snapshot(draft["graph"])}
        return {"workspace_id": store.workspace_id(), "draft": draft}

    @app.put("/api/graphs/draft")
    def put_graph_draft(body: FlowgraphDraftRequest):
        if body.graph.kind != "query":
            raise HTTPException(
                422,
                tr("Questo editor gestisce grafi query", "This editor only supports query graphs"),
            )
        payload = {
            "name": body.name.strip() or tr("La mia pipeline", "My pipeline"),
            "graph": safe_graph_snapshot(body.graph.normalized()),
            "selected_version_id": body.selected_version_id or None,
            "generate": body.generate,
            "max_calls": body.max_calls,
            "max_tokens": body.max_tokens,
            "question": body.question,
            "example_id": body.example_id,
            "updated_at": body.updated_at,
        }
        saved = store.save_flowgraph_draft(payload)
        return {"workspace_id": store.workspace_id(), "draft": saved}

    @app.get("/api/ui-preferences")
    def get_ui_preferences():
        return store.load_ui_preferences()

    @app.put("/api/ui-preferences")
    def put_ui_preferences(body: UIPreferencesRequest):
        updates = body.model_dump(exclude_none=True)
        return store.save_ui_preferences(updates)

    @app.get("/api/graphs/{graph_id}")
    def load_graph(graph_id: IndexId):
        try:
            saved = store.load_graph(graph_id)
            return {
                **saved,
                "graph": safe_graph_snapshot(Graph.model_validate(saved["graph"]).normalized()),
            }
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.post("/api/graphs")
    def save_graph(body: SaveGraphRequest):
        if body.graph.kind != "query":
            raise HTTPException(
                422,
                tr("Questo editor gestisce grafi query", "This editor only supports query graphs"),
            )
        return store.save_graph(
            body.name.strip() or "Pipeline", safe_graph_snapshot(body.graph.normalized())
        )

    @app.patch("/api/graphs/{graph_id}")
    def rename_graph(graph_id: IndexId, body: RenameGraphRequest):
        clean = body.name.strip()
        if not clean:
            raise HTTPException(
                422,
                tr("Inserisci un nome valido per la pipeline", "Enter a valid pipeline name"),
            )
        try:
            return store.rename_graph(graph_id, clean)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.delete("/api/graphs/{graph_id}")
    def delete_graph(graph_id: IndexId):
        try:
            store.delete_graph(graph_id)
            return {"deleted": True}
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/runs/{run_id}/nodes/{node_id}")
    def node_artifacts(
        run_id: RunId,
        node_id: str,
        scope: Annotated[list[str] | None, Query()] = None,
    ):
        import json

        report = saved_run(run_id)
        expected_path = [*(scope or []), node_id]
        event = next(
            (
                e
                for e in report.get("trace", [])
                if e["node_id"] == node_id
                and e.get("node_path", [e["node_id"]]) == expected_path
            ),
            None,
        )
        if not event:
            raise HTTPException(404, tr("Nodo non presente nella run", "Node not found in run"))
        return {
            "event": event,
            "input": json.loads(store.read_bytes(event["input_artifact"])),
            "output": json.loads(store.read_bytes(event["output_artifact"]))
            if event.get("output_artifact")
            else None,
            "calls": [
                c
                for c in report.get("pipeline", {}).get("calls", [])
                if c["node_id"] == node_id
                and c.get("node_path", [c["node_id"]]) == expected_path
            ],
        }

    @app.get("/api/indexes")
    def indexes():
        try:
            active_id = store.load_index().id
        except ValueError:
            active_id = None
        return {"active_id": active_id, "versions": store.list_indexes()}

    @app.get("/api/indexes/{index_id}")
    def index_details(index_id: IndexId):
        value = current_index(index_id)
        return {
            "id": value.id,
            "name": store.get_index_name(value.id),
            "documents": len(value.documents),
            "chunks": len(value.chunks),
            "names": [d.name for d in value.documents],
            "chunk_config": value.chunk_config.model_dump(mode="json"),
        }

    @app.patch("/api/indexes/{index_id}")
    def rename_index(index_id: IndexId, body: RenameIndexRequest):
        with locks.hold(
            "index_build",
            tr("Un'operazione sull'indice è già in corso", "An index operation is already running"),
        ):
            try:
                saved = store.set_index_name(index_id, body.name)
                return {"id": index_id, "name": saved}
            except ValueError as error:
                raise HTTPException(404, str(error)) from None

    @app.post("/api/indexes/{index_id}/activate")
    def activate(index_id: IndexId):
        with locks.hold(
            "index_build",
            tr("Un'operazione sull'indice è già in corso", "An index operation is already running"),
        ):
            try:
                store.activate_index(index_id)
                return {"active_id": index_id}
            except ValueError as error:
                raise HTTPException(404, str(error)) from None

    @app.delete("/api/indexes/{index_id}")
    def delete_index(index_id: IndexId, force: bool = False):
        with locks.hold(
            ["index_build", f"chunking_preview:{index_id}", "semantic_index"],
            tr("Un'operazione sull'indice è già in corso", "An index operation is already running"),
        ):
            try:
                store.delete_index(index_id, force=force)
                return {"deleted": True}
            except ResourceNotFoundError as error:
                raise HTTPException(404, str(error)) from None
            except ResourceConflictError as error:
                raise HTTPException(409, str(error)) from None

    @app.post("/api/chunking/plan")
    def chunking_plan(body: ChunkingRequest):
        from raglab.chunking_service import preflight

        base = current_index(body.source_index_id)
        budget = {"max_calls": body.max_calls, "max_tokens": body.max_tokens}
        actual_counter = counter or load_counter(tokenizer_dir)
        actual_embedder = (
            (embedder or OpenRouterEmbedder(store=store)) if body.config.strategy == "semantic" else None
        )
        try:
            corpus = preflight(base, body.config, actual_counter, store, actual_embedder, budget)
            selected = [d for d in base.documents if d.name == body.document_name]
            if body.document_name and not selected:
                raise ValueError(
                    tr("Documento non presente nell'indice", "Document not found in the index")
                )
            preview_index = base.model_copy(update={"documents": tuple(selected)})
            preview = preflight(preview_index, body.config, actual_counter, store, actual_embedder, budget)
            return {"corpus": corpus, "preview": preview}
        except (ConfigurationError, ValueError) as error:
            raise HTTPException(422, str(error)) from None

    def execute_chunking(body, preview):
        from raglab.chunking_service import chunk_job, preview_payload

        lock_key = f"chunking_preview:{body.source_index_id}" if preview else "index_build"
        with locks.hold(
            lock_key,
            tr("Un'operazione sull'indice è già in corso", "An index operation is already running"),
        ):
            try:
                base = current_index(body.source_index_id)
                actual_counter = counter or load_counter(tokenizer_dir)
                if not preview and not body.activate:
                    # Legacy workspaces may infer the active version from the latest row.
                    # Pin that version before saving a node-specific preparation.
                    store.activate_index(store.load_index().id)
                result, audit = chunk_job(
                    base,
                    body.config,
                    actual_counter,
                    store,
                    embedder=embedder,
                    document_name=body.document_name,
                    preview=preview,
                    budget={"max_calls": body.max_calls, "max_tokens": body.max_tokens},
                    generator=task_generator or generator,
                )
                if preview:
                    return preview_payload(result, audit, actual_counter)
                if body.activate:
                    store.activate_index(result.id)
                return {
                    "index_id": result.id,
                    "chunks": len(result.chunks),
                    "documents": len(result.documents),
                    "job_id": audit["job_id"],
                    "calls": len(audit["calls"]),
                    "cost_reported_usd": audit["cost_reported_usd"],
                    "active": bool(body.activate),
                }
            except (ConfigurationError, GenerationError, ValueError) as error:
                raise HTTPException(422, str(error)) from None

    @app.post("/api/chunking/preview")
    def preview_chunking(body: ChunkingRequest):
        return execute_chunking(body, True)

    @app.post("/api/chunking/apply")
    def apply_chunking(body: ChunkingRequest, background: bool = False):
        if not background:
            return execute_chunking(body, False)
        current_index(body.source_index_id)

        def work(ctx):
            from raglab.chunking_service import chunk_job

            ctx.check_cancelled()
            try:
                base = current_index(body.source_index_id)
                actual_counter = counter or load_counter(tokenizer_dir)
                if not body.activate:
                    store.activate_index(store.load_index().id)
                result, audit = chunk_job(
                    base,
                    body.config,
                    actual_counter,
                    store,
                    embedder=embedder,
                    document_name=body.document_name,
                    preview=False,
                    budget={"max_calls": body.max_calls, "max_tokens": body.max_tokens},
                    cancel_check=ctx.check_cancelled,
                    generator=task_generator or generator,
                    on_progress=lambda done, total: ctx.update_progress(
                        phase="contextual_chunking", completed=done, total=total
                    ),
                )
                if body.activate:
                    store.activate_index(result.id)
                return {
                    "index_id": result.id,
                    "chunks": len(result.chunks),
                    "documents": len(result.documents),
                    "job_id": audit["job_id"],
                    "calls": len(audit["calls"]),
                    "cost_reported_usd": audit["cost_reported_usd"],
                    "active": bool(body.activate),
                }
            except (ConfigurationError, GenerationError, ValueError) as error:
                raise JobError(str(error), 422) from None

        handle = jobs.submit(
            "chunking_apply",
            work,
            locks=locks,
            lock_keys=("index_build",),
            busy_message=tr(
                "Un'operazione sull'indice è già in corso",
                "An index operation is already running",
            ),
            initial_progress={"phase": "chunking"},
        )
        return respond(handle, background=True, default_error_status=422)

    @app.post("/api/semantic-index")
    def build_semantic_index(
        background: bool = False,
        body: Annotated[SemanticIndexRequest | None, Body()] = None,
    ):
        index = current_index(body.index_id if body and body.index_id else None)

        def work(ctx):
            try:
                if embedder is not None:
                    actual_embedder = embedder
                    if body and body.late_chunking_mode is not None:
                        actual_embedder = OpenRouterEmbedder(
                            embedder.config.model_copy(
                                update={"late_chunking_mode": body.late_chunking_mode}
                            ),
                            api_key=embedder.api_key,
                            transport=embedder.transport,
                            store=store,
                        )
                else:
                    resolved_cfg = resolve_embedding_config(
                        store,
                        provider_id=body.provider_id if body else None,
                        model=body.model if body else None,
                        late_chunking_mode=body.late_chunking_mode if body else None,
                    )
                    actual_embedder = OpenRouterEmbedder(resolved_cfg, store=store)
                result = prepare_vectors(
                    index,
                    store,
                    actual_embedder,
                    cancel_check=ctx.check_cancelled,
                    on_progress=lambda done, total: ctx.update_progress(
                        phase="embedding", completed=done, total=total
                    ),
                )
            except (ConfigurationError, GenerationError, ValueError) as error:
                raise JobError(str(error), 503) from None
            return {
                "ready": True,
                "vector_index_id": result["id"],
                "dimensions": result["dimensions"],
                "chunks": len(result["chunk_ids"]),
                "reused": result["reused"],
                "late_chunking_mode": result.get("late_chunking_mode", "off"),
            }

        handle = jobs.submit(
            "semantic_index",
            work,
            locks=locks,
            lock_keys=("semantic_index",),
            busy_message=tr(
                "Indicizzazione semantica già in corso. Attendi il completamento.",
                "Semantic indexing is already running. Wait for it to finish.",
            ),
            initial_progress={"phase": "embedding"},
        )
        return respond(handle, background=background, default_error_status=503)

    @app.get("/api/questions")
    def questions():
        return [
            {"id": q.id, "question": q.question, "category": q.category, "language": q.language}
            for q in benchmark(current_index())
            if q.split == "dev"
        ]

    @app.get("/api/runs")
    def history(limit: Annotated[int, Query(ge=1, le=200)] = 50):
        return store.recent_runs(limit=limit)

    @app.get("/api/runs/{run_id}")
    def detail(run_id: RunId):
        return public_run(saved_run(run_id))

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: RunId):
        with locks.hold(
            f"judge:{run_id}",
            tr("Valutazione in corso per questa run", "Evaluation is currently running for this run"),
        ):
            try:
                store.delete_run(run_id)
                return {"deleted": True}
            except ResourceNotFoundError as error:
                raise HTTPException(404, str(error)) from None
            except ResourceConflictError as error:
                raise HTTPException(409, str(error)) from None

    @app.post("/api/query")
    def ask(body: QueryRequest):
        from raglab.graphs import graph_requires_index, graph_requires_question

        requires_index = graph_requires_index(body.graph) if body.graph is not None else True
        requires_question = graph_requires_question(body.graph) if body.graph is not None else True
        if requires_question and not body.question.strip():
            raise HTTPException(422, tr("Inserisci una domanda", "Enter a question"))
        if requires_index:
            index = current_index(body.index_id)
        elif body.index_id:
            index = current_index(body.index_id)
        else:
            try:
                index = store.load_index()
            except ValueError:
                index = None
        reference = next((q for q in benchmark(index) if q.id == body.benchmark_id), None) if index else None
        if body.benchmark_id and (
            reference is None
            or reference.split != "dev"
            or reference.question.strip() != body.question.strip()
        ):
            raise HTTPException(
                422,
                tr(
                    "La domanda modificata non corrisponde all'esempio annotato",
                    "The edited question does not match the annotated example",
                ),
            )
        filters = {"name": body.document_name} if body.document_name else {}
        if body.mode == "hybrid" and body.candidate_k < body.top_k:
            raise HTTPException(
                422,
                tr(
                    "Il numero di candidati deve essere almeno top-k",
                    "Candidate count must be at least top-k",
                ),
            )
        if body.document_name and (
            index is None or body.document_name not in {d.name for d in index.documents}
        ):
            raise HTTPException(
                422,
                tr("Documento non presente nell'indice", "Document not found in the index"),
            )
        if locks.is_locked("experiment"):
            raise HTTPException(
                409,
                tr(
                    "Un esperimento è già in corso. Attendi il completamento.",
                    "An experiment is already running. Wait for it to finish.",
                ),
            )
        live_job = progress_current.get()
        exec_key = f"execution:{live_job['id'] if live_job is not None else uuid4().hex}"
        lock_keys = [exec_key]
        if body.conversation_id:
            lock_keys.append(f"conversation:{body.conversation_id}")
        with locks.hold(
            lock_keys,
            tr(
                "Un'esecuzione è già in corso. Attendi il completamento.",
                "A run is already in progress. Wait for it to finish.",
            ),
        ):
            if locks.is_locked("experiment"):
                raise HTTPException(
                    409,
                    tr(
                        "Un esperimento è già in corso. Attendi il completamento.",
                        "An experiment is already running. Wait for it to finish.",
                    ),
                )
            actual_counter = counter or load_counter(tokenizer_dir)
            from raglab.memory import validate_conversation

            try:
                validate_conversation(
                    store,
                    body.conversation_id,
                    index.id if index is not None else None,
                    body.conversation_revision,
                )
            except ValueError as error:
                raise HTTPException(409, str(error)) from None
            if body.rewrite is not None:
                if body.graph:
                    raise HTTPException(
                        422,
                        tr(
                            "Con un grafo esplicito configura il nodo Rewrite nel canvas",
                            "With an explicit graph, configure the Rewrite node on the canvas",
                        ),
                    )
                from raglab.graph_studio import add_rewrite
                from raglab.graphs import default_graphs

                config = RetrievalConfig(
                    mode=body.mode,
                    top_k=body.top_k,
                    context_tokens=body.context_tokens,
                    filters=filters,
                    candidate_k=body.candidate_k,
                    rrf_k=body.rrf_k,
                    min_score=body.min_score,
                    max_per_document=body.max_per_document,
                    section_contains=body.section_contains,
                )
                body.graph = add_rewrite(default_graphs(index.chunk_config, config)[1], body.rewrite)
            if body.graph:
                from raglab.graph_studio import execution_plan

                try:
                    plan = execution_plan(
                        body.graph,
                        index,
                        store,
                        embedder.config if embedder else resolve_embedding_config(store),
                        generate=body.generate,
                        max_api_calls=body.max_api_calls,
                        conversation_id=body.conversation_id,
                        task_generator=task_generator,
                        generator=generator,
                        check_credentials=True,
                        locale=get_locale(),
                    )
                    if plan.get("requires_question") and not body.question.strip():
                        raise ValueError(tr("Inserisci una domanda", "Enter a question"))
                    if not plan["can_run"]:
                        raise ValueError("; ".join(plan["warnings"]))
                except ValueError as error:
                    raise HTTPException(422, str(error)) from None
            result = query(
                body.question.strip(),
                index,
                store,
                actual_counter,
                RetrievalConfig(
                    mode=body.mode,
                    top_k=body.top_k,
                    context_tokens=body.context_tokens,
                    filters=filters,
                    candidate_k=body.candidate_k,
                    rrf_k=body.rrf_k,
                    min_score=body.min_score,
                    max_per_document=body.max_per_document,
                    section_contains=body.section_contains,
                ),
                generate=body.generate,
                generator=generator,
                embedder=embedder,
                graph=body.graph,
                task_generator=task_generator,
                reranker=reranker,
                max_api_calls=body.max_api_calls,
                max_estimated_tokens=body.max_estimated_tokens,
                conversation_id=body.conversation_id,
                conversation_revision=body.conversation_revision,
            )
            result_index = current_index(result["index_id"]) if result.get("index_id") else None
            metrics = run_metrics(result, result_index, reference)
            store.save_web_metadata(
                result["run_id"],
                {
                    "metrics": metrics,
                    "benchmark": reference.model_dump(mode="json") if reference else None,
                },
            )
            return public_run(result)

    from raglab.progress import install as install_progress

    install_progress(app, store, ask, QueryRequest)
    from raglab.datasets import install as install_datasets
    from raglab.deploy_export import install as install_deploy_export
    from raglab.experiments import install as install_experiments
    from raglab.technical_export import install as install_technical_export

    install_datasets(app, store, questions_path)
    install_technical_export(app, store)
    install_deploy_export(app, store, tokenizer_dir)
    install_experiments(
        app,
        store,
        locks,
        lambda: counter or load_counter(tokenizer_dir),
        generator=generator,
        task_generator=task_generator,
        judge_generator=judge_generator,
        embedder=embedder,
        reranker=reranker,
        jobs=jobs,
    )
    from raglab.mcp_server import AIStudioMCPServer, install_http_mcp, resolve_allowed_paths

    mcp_server = AIStudioMCPServer(
        store=store,
        locks=locks,
        tokenizer_dir=tokenizer_dir,
        counter=counter,
        allowed_paths=resolve_allowed_paths(workspace, include_defaults=False),
        generator=generator,
        task_generator=task_generator,
        judge_generator=judge_generator,
        embedder=embedder,
        reranker=reranker,
        platform_config=platform_config,
        allow_local_execution=local_execution_override,
    )
    install_http_mcp(app, mcp_server)

    @app.post("/api/runs/{run_id}/judge")
    def evaluate(run_id: RunId):
        report = saved_run(run_id)
        if report.get("status") != "completed" or not report.get("answer"):
            raise HTTPException(
                422,
                tr(
                    "Serve una risposta completata per valutare la qualità",
                    "A completed answer is required to evaluate quality",
                ),
            )
        with locks.hold(
            f"judge:{run_id}",
            tr(
                "Valutazione già in corso per questa run",
                "Evaluation is already running for this run",
            ),
        ):
            existing = store.load_judgment(run_id)
            if existing:
                return existing
            from raglab.models import Question

            data = store.load_web_metadata(run_id).get("benchmark")
            reference = Question.model_validate(data) if data else None
            try:
                result = judge_answer(report, reference, judge_generator, store=store)
            except ConfigurationError as error:
                raise HTTPException(503, str(error)) from None
            store.save_judgment(run_id, result)
            return result

    @app.get("/api/runs/{run_id}/source/{label}")
    def source(run_id: RunId, label: Annotated[str, Field(pattern=r"^S[1-9][0-9]*$")]):
        report = saved_run(run_id)
        citation = next((c for c in report["context_citations"] if c["label"] == label), None)
        if citation is None:
            raise HTTPException(404, tr("Fonte non presente nella run", "Source not found in run"))
        index = current_index(report["index_id"])
        doc = next((d for d in index.documents if d.id == citation["source"]["document_id"]), None)
        if doc is None:
            raise HTTPException(
                404,
                tr("Documento sorgente non presente nell'indice", "Source document not found in index"),
            )
        return {"citation": citation, "text": doc.text, "name": doc.name, "metadata": doc.metadata}

    @app.get("/api/runs/{run_id}/chunks/{chunk_id}/source")
    def chunk_source(run_id: RunId, chunk_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]):
        report = saved_run(run_id)
        hit = next((h for h in report.get("retrieved", []) if h["chunk"]["id"] == chunk_id), None)
        if hit is None:
            raise HTTPException(404, tr("Chunk non presente nella run", "Chunk not found in run"))
        chunk = hit["chunk"]
        index = current_index(report["index_id"])
        doc = next((d for d in index.documents if d.id == chunk["source"]["document_id"]), None)
        if doc is None:
            raise HTTPException(
                404,
                tr("Documento sorgente non presente nell'indice", "Source document not found in index"),
            )
        citation = {
            "label": tr("Passaggio recuperato", "Retrieved passage"),
            "chunk_id": chunk_id,
            "source": chunk["source"],
            "name": doc.name,
            "page": chunk.get("page"),
            "section": chunk.get("section"),
            "metadata": chunk.get("metadata", {}),
        }
        return {"citation": citation, "text": doc.text, "name": doc.name, "metadata": doc.metadata}

    @app.get("/api/runs/{run_id}/export")
    def export(run_id: RunId):
        report = saved_run(run_id)
        return JSONResponse(
            {
                **report,
                "web_metadata": store.load_web_metadata(run_id),
                "judgment": store.load_judgment(run_id),
            },
            headers={"Content-Disposition": f'attachment; filename="rag-{run_id}.json"'},
        )

    @app.get("/")
    def home():
        path = static_dir / "index.html"
        if not path.is_file():
            raise HTTPException(
                503,
                tr(
                    "Frontend da compilare: eseguire bash scripts/build-ui.sh",
                    "Frontend not built: run bash scripts/build-ui.sh",
                ),
            )
        return FileResponse(path)

    if (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")
    reports = store.root / "runs"
    reports.mkdir(exist_ok=True)

    @app.api_route("/reports/{run_id}.json", methods=["GET", "HEAD"])
    def public_report(run_id: RunId):
        report = saved_run(run_id)
        return JSONResponse(report)

    app.mount("/reports", StaticFiles(directory=reports), name="reports")
    from raglab.knowledge.api import install as install_knowledge

    install_knowledge(
        app, store, locks, current_index, embedder=embedder, generator=task_generator, jobs=jobs
    )
    from raglab.memory_api import install as install_memory

    install_memory(app, store, locks, current_index)
    from raglab.import_api import install as install_imports

    install_imports(
        app,
        store,
        locks,
        lambda: counter or load_counter(tokenizer_dir),
        jobs=jobs,
        generator=task_generator or generator,
    )
    from raglab.advisor.api import install as install_advisor

    install_advisor(
        app,
        store,
        active,
        lambda: counter or load_counter(tokenizer_dir),
        generator=generator,
        task_generator=task_generator,
        judge_generator=judge_generator,
        embedder=embedder,
        reranker=reranker,
    )
    return app
