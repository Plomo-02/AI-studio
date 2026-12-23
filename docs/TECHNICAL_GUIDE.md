# AI Studio Technical & Contributor Guide

Architecture, module map, extension playbooks, security/budget invariants, and testing workflow for contributors working on **AI Studio**.

> Looking for product setup and usage instead? See the [**User Guide**](USER_GUIDE.md).  
> Contribution rules and Dual-License CLA live in [`CONTRIBUTING.md`](../CONTRIBUTING.md).  
> Upcoming `v0.2.0+` work (Unified Project CLI) is tracked in [`ROADMAP.md`](../ROADMAP.md).

---

## Table of Contents

- [1. System Architecture & Request Lifecycle](#1-system-architecture--request-lifecycle)
- [2. Repository & Module Map](#2-repository--module-map)
- [3. Core Subsystems & Extension Playbooks](#3-core-subsystems--extension-playbooks)
- [4. Security, Isolation & Budget Invariants](#4-security-isolation--budget-invariants)
- [5. Development Workflow, Testing & CI](#5-development-workflow-testing--ci)

---

## 1. System Architecture & Request Lifecycle

AI Studio is structured as a compiled React SPA (`frontend/`) served directly by the workspace FastAPI backend (`src/raglab/`):

```mermaid
flowchart TD
    UI["React + ReactFlow SPA (frontend/src)"] -->|"HTTP /api/* (TrustedHost + Origin guard)"| WorkspaceAPI["Workspace App (src/raglab/api.py)"]
    WorkspaceAPI --> FlowEngine["FlowGraph Engine (graphs.py, graph_studio.py, composable.py)"]
    WorkspaceAPI --> Experiments["Smart Auto-Search (smart_search.py, experiments.py, judging.py)"]
    WorkspaceAPI --> Ingestion["Ingestion & Multi-RAG (parsing.py, chunking_service.py, embeddings.py)"]
    WorkspaceAPI --> Knowledge["Knowledge / GraphRAG (knowledge/api.py, building.py, retrieval.py)"]
    WorkspaceAPI --> DeployExport["Deploy & Export (deploy_export.py, technical_export.py)"]
    WorkspaceAPI --> MCPServer["MCP Server (mcp_server.py: stdio + /mcp)"]
    FlowEngine --> Providers["Provider Registry & Dialect Adapters (providers.py, http_client.py)"]
    FlowEngine --> Agents["Agent Runtime & Tools (agent_runtime.py, python_tools.py, mcp_oauth.py)"]
    Experiments --> Store["Workspace Persistence (storage.py, SQLite WAL, secrets.py, experiment-cache/)"]
    Ingestion --> Store
    Knowledge --> Store
    DeployExport --> Store
    MCPServer --> Store
```

- **Workspace layer** ([`api.py`](../src/raglab/api.py)): mounted directly by `raglab serve` with `TrustedHostMiddleware` and CSRF Origin checks. Serves datasets, documents, Multi-RAG indexes, named ingestion pipelines, FlowGraphs, runs, Smart Auto-Search jobs, providers (including 1-click Ollama/vLLM detection), skills, Python tools, MCP connections, Technical Export v2, Docker/Python Deploy Export, and the Streamable HTTP MCP endpoint (`/mcp`).
- **Frozen boundary**: [`src/raglab/advisor/`](../src/raglab/advisor) is frozen behind the Beta toggle — avoid editing it unless your PR specifically targets the advisor subsystem.

---

## 2. Repository & Module Map

### Backend (`src/raglab/`)

| Domain | Key Modules | Responsibility |
| --- | --- | --- |
| Platform, Security & Jobs | `config.py`, `secrets.py`, `locks.py`, `jobs.py`, `http_client.py` | Host/Origin security config, encrypted workspace secret stores (`0600`), shared `httpx` pool, resource locks, background jobs. |
| FlowGraph & Execution | `graphs.py`, `graph_studio.py`, `composable.py`, `engine.py`, `graph_values.py`, `graph_revisions.py`, `pipeline.py`, `pipeline_models.py`, `decisions.py`, `memory.py`, `memory_api.py` | Graph schema/ports/validation, `graph_requires_question()`, `node_requires_llm()`, `execution_plan()`, bound argument resolution, immutable node-library revisions, composable LangGraph execution, decisions, memory strategies. |
| Ingestion & Indexing | `parsing.py`, `office_web_parsing.py`, `document_parsing.py`, `pdf_ai.py`, `markdown_parsing.py`, `import_api.py`, `ingestion_service.py`, `chunking.py`, `splitters.py`, `contextual_chunking.py`, `late_chunking.py`, `semantic_chunking.py`, `chunking_service.py`, `embeddings.py`, `retrieval.py`, `reranking.py` | Pure-Python Office/PDF/HTML/URL parsers, folder upload & Markdown subfolder images, shared headless ingestion service, named ingestion pipelines (`/api/ingestion-pipelines`), 10+ chunkers, contextual & late chunking, dense/BM25/hybrid retrieval, reranking. |
| Knowledge & GraphRAG | `knowledge/api.py`, `knowledge/building.py`, `knowledge/retrieval.py`, `knowledge/traversal.py`, `knowledge/vectors.py`, `knowledge/agent.py`, `knowledge/models.py` | Entity/community graph building, vector prep, traversal, GraphRAG agent policy enforcement. |
| Agents & Extensibility | `agent_models.py`, `agent_runtime.py`, `agent_tools.py`, `python_tools.py`, `_python_tool_runner.py`, `skills_store.py`, `endpoint_tools.py`, `mcp_oauth.py`, `mcp_server.py` | Agent loops, inline + external node resource merging, `SKILL.md` store, isolated `python -I` runner, HTTP tools, MCP OAuth/`stdio` client, and built-in zero-dependency MCP server (`stdio` + `/mcp`, tested in `tests/test_mcp_server.py`). |
| Providers, Budgets & Traces | `providers.py`, `generation.py`, `judging.py`, `budgets.py`, `observability.py`, `progress.py`, `runtime.py` | Role defaults (`generation`, `embedding`, `vision`, `rerank`), `POST /api/providers/detect-ollama` & `POST /api/providers/detect-vllm`, payload adapters (`openrouter` / `ollama` / `openai_compatible`), shared `RequestBudget` / `Ledger`, cooperative `checkpoint()`. |
| Smart Search, Datasets & Export | `datasets.py`, `smart_search.py`, `experiments.py`, `metrics.py`, `evaluation.py`, `technical_export.py`, `deploy_export.py`, `reporting.py`, `storage.py`, `cli.py` | Golden Datasets, pure-Python Smart Auto-Search (Sobol/LHS warmup + TPE + Local Coordinate Zoom), Multi-Graph comparison, metrics, secret-redacted Markdown export v2, Docker Compose snapshot & standalone Python generator, CLI entrypoint. |

### Frontend (`frontend/src/`)

| Domain | Key Files | Responsibility |
| --- | --- | --- |
| App Shell & Navigation | `main.tsx`, `navigation.ts`, `api.ts`, `uiPreferences.tsx`, `SetupPanel.tsx`, `QuickModelSwitcher.tsx`, `ConversationTopbar.tsx` | Workspace navigation, locale/theme preferences, typed API client, global setup views, topbar quick LLM switcher, FlowGraph-scoped conversation bar. |
| FlowGraph Studio | `GraphStudio.tsx`, `GraphFlow.tsx`, `GraphNode.tsx`, `NodePalette.tsx`, `PythonNodeFields.tsx`, `HttpNodeFields.tsx`, `SaveNodeToLibrary.tsx`, `NodeRevisionFields.tsx`, `StrategyBindingsPanel.tsx`, `RepeatNodeFields.tsx`, `flowProjection.ts`, `graphTypes.ts`, `graphHistory.ts`, `nodeLibrary.ts`, `strategyBindings.ts`, `strategyNavigation.ts`, `runRevisions.ts`, `LiveTrace.tsx` | ReactFlow canvas, Save as / New canvas, grouped palette, drag/drop & auto-splicing without zoom reset, dynamic required-port markers (`isInputPortRequired()`), `insertQuestionNode()`, reusable node revisions, nested strategy navigation, per-node preflight banner, undo/redo, live execution trace. |
| Smart Search & Datasets | `ExperimentPanel.tsx`, `experimentHelpers.ts`, `GoldenDatasetPanel.tsx`, `DatasetEditor.tsx`, `MetricsGuide.tsx` | Smart Auto-Search budget UX (`fast`/`balanced`/`thorough`), Multi-Graph picker, constraints/Pareto/drift helpers, dataset CRUD. |
| Providers, Docs & Agent UI | `ProviderProfilesPanel.tsx`, `ProviderOverrideField.tsx`, `ollamaDetect.ts`, `DocumentsIngestionPanel.tsx`, `ChunkingPanel.tsx`, `ChunkPreview.tsx`, `AgentFields.tsx`, `PythonToolsPanel.tsx`, `SkillsPanel.tsx`, `MCPConnections.tsx`, `EndpointTools.tsx`, `GraphRagPanel.tsx` | AI provider registry UI, 1-click Ollama & vLLM detection, default semantic ingestion + named pipelines + Multi-RAG indexes + folder upload + chunk preview, inline/external agent resources, GraphRAG builder. |
| Results, Export & Deploy | `RunHistoryCompare.tsx`, `runDiff.ts`, `TechnicalExport.tsx`, `DeployExportModal.tsx` | Enriched run history, side-by-side A/B diffing, Scheda tecnica v2 Markdown exporter, lazy-loaded Docker Compose Snapshot & Standalone Python modal. |

---

## 3. Core Subsystems & Extension Playbooks

### Adding a New FlowGraph Node

1. Define the node's Pydantic parameter model in `src/raglab/pipeline_models.py` (or `src/raglab/agent_models.py` for agentic nodes).
2. Register the node type, ports, validation rules, and `node_requires_llm()` classification in [`src/raglab/graphs.py`](../src/raglab/graphs.py) (`validate_provider_capabilities()`).
3. Add catalog metadata, defaults, and `execution_plan()` cost/capability checks in [`src/raglab/graph_studio.py`](../src/raglab/graph_studio.py).
4. Implement runtime execution inside [`src/raglab/composable.py`](../src/raglab/composable.py), honoring `RequestBudget` and `progress.checkpoint()`.
5. Update frontend node rendering/splicing in [`frontend/src/GraphNode.tsx`](../frontend/src/GraphNode.tsx) (`summarizeNode()`, `isInputPortRequired()`), [`frontend/src/flowProjection.ts`](../frontend/src/flowProjection.ts), and [`frontend/src/GraphStudio.tsx`](../frontend/src/GraphStudio.tsx), plus unit tests in Python (`tests/test_graphs.py`, `tests/test_graph_validation_v2.py`) and Vitest (`frontend/src/__tests__/flowProjection.test.ts`, `frontend/src/__tests__/graphNodeMemo.test.ts`).

### FlowGraph Execution Contracts: Question Input, Bindings & Reusable Nodes

- **Explicit `Question` (`query`) contract**: [`graph_requires_question()`](../src/raglab/graphs.py) inspects the active subgraph (including nested `strategy_graph` / `body_graph` sub-graphs) and sets `requires_question` in `execution_plan()`. When `requires_question` is `false`, [`GraphStudio.tsx`](../frontend/src/GraphStudio.tsx) replaces both the quick-run input and the `Run & Result` question textarea with a prompt-only status notice + one-click [`insertQuestionNode()`](../frontend/src/graphTypes.ts) button, and submits `question: ""` / `benchmark_id: null`.
- **Optional `bindings` & dynamic required ports**: [`PythonNodeConfig` and `HttpNodeConfig`](../src/raglab/agent_models.py) default `bindings` to `{}` (`default_factory=dict`). At runtime, [`bound_arguments()`](../src/raglab/graph_values.py) resolves mapped `query`, `data`, or `previous` ports into `args`, while [`isInputPortRequired()`](../frontend/src/GraphNode.tsx) renders `*` dynamically only on ports actually referenced by `parameters.bindings`. `insertQuestionNode()` likewise avoids auto-wiring `Question.query` into standalone `python`/`http` nodes unless `bindings` maps `port: "query"`.
- **Reusable node library & nested strategies**: agent, `python`, and `http` nodes can be pinned as immutable workspace revisions via [`graph_revisions.py`](../src/raglab/graph_revisions.py) and `/api/node-library` ([`SaveNodeToLibrary.tsx`](../frontend/src/SaveNodeToLibrary.tsx)), surfaced in [`NodePalette.tsx`](../frontend/src/NodePalette.tsx) under `Saved nodes` once at least one revision exists. Agent `strategy_graph` editing supports nested `condition` and `repeat` control nodes.

### Adding a Document Parser or Chunking Strategy

- **Parsers** live in `src/raglab/office_web_parsing.py`, `src/raglab/markdown_parsing.py`, `src/raglab/pdf_ai.py`, and `src/raglab/parsing.py`. Always normalize canonical offsets into `Document.text` cleanly.
- **Chunking strategies** live in `src/raglab/splitters.py`, `src/raglab/chunking.py`, and `src/raglab/chunking_service.py`. Preserve the **immutable `Chunk.text` & `SourceRange` invariant**: contextual prefixes belong on retrieval-only fields so `[S1]` citations resolve against the canonical source text verbatim.

### AI Provider Resolution & Dialect Adapters

All embedding, generation, task, rerank, and judge calls resolve through shared workspace helpers rather than reading raw OpenRouter env vars:

- `resolve_provider_profile(store, role=..., provider_id=...)` ([`providers.py`](../src/raglab/providers.py)) validates capabilities (`chat`, `embedding`, `rerank`, `vision`) and private-host policy.
- `resolve_client_config(store, role=..., provider_id=..., model=...)` ([`providers.py`](../src/raglab/providers.py)) builds client settings for OpenRouter, Ollama, or OpenAI-compatible servers.
- `resolve_embedding_config(store, ...)` ([`embeddings.py`](../src/raglab/embeddings.py)) resolves workspace embedding config everywhere (ingestion, query execution, knowledge graphs, and experiments).

### Smart Auto-Search Internals (`src/raglab/smart_search.py` & `src/raglab/experiments.py`)

Key building blocks in [`src/raglab/smart_search.py`](../src/raglab/smart_search.py), [`src/raglab/experiments.py`](../src/raglab/experiments.py), and [`frontend/src/experimentHelpers.ts`](../frontend/src/experimentHelpers.ts):

- **Search space builder (`build_search_space()`)**: inspects active Flowgraph nodes (resolving pinned `index_ref` as `effective_index` and flagging `pinned_index_mismatch`), prevents pairing `dense`/`hybrid` retrieval with dynamic un-embedded `chunking.max_tokens`, includes GraphRAG and Agent dimensions, and canonicalizes disabled pass-through parameters (`_canonicalize_config()`).
- **Pure-Python optimizer (`SMART_BUDGETS`)**: runs **Stratified Warmup + TPE + Local Coordinate Zoom** with `fast` (`20` trials), `balanced` (`45` trials), and `thorough` (`90` trials) budgets.
- **Structural pass-through toggles (`bypass_node()`)**: rewires `hyde`, `multi_query`, `rerank`, `mmr`, and `rewrite` cleanly when toggled `False`.
- **Multi-graph comparison (`mode="multi_graph"`)**: evaluates `2–5` saved/canvas graphs side by side with variant `0` as baseline.
- **Sequential trial cache (`_resolved_provider_signature()`, `_trial_cache_key()`)**: executes strictly sequentially (`1` trial at a time) and caches completed rows under `<store.root>/experiment-cache/<sha256>.json`, keyed by graph semantic hash, `index_id`, question hash, `generate` flag, objective/judge version, `evaluation_k`, and resolved provider/model signatures (without exposing secrets).
- **2-stage pruning (`_select_stage1_questions()`, `_pruning_plan_for()`)**: screens a deterministic representative dev subset (zero-LLM `evidence_recall_at_5` screening when optimizing judged objectives over pre-generation parameters), then promotes baseline + top-K finalists.
- **Constraints, Pareto & Drift-safe Apply (`_evaluate_constraints()`, `compute_pareto_frontier()`, `POST /api/experiments/{id}/apply`)**: filters by `max_mean_ms`, `max_cost_usd` (checked against `mean_cost_usd`; unknown costs fail), and `max_error_rate` (default `0.0`), annotates Pareto trade-offs across `(score desc, mean_ms asc, mean_cost_usd asc)`, sets `best = None` + `no_winner_reason` if all fail constraints, and flags `drifted: true` if the canvas changed since launch.

### Deploy & Export Internals (`src/raglab/deploy_export.py`)

Mounted in [`src/raglab/api.py`](../src/raglab/api.py) with three endpoints (`POST /api/graphs/deploy/preview`, `/docker-bundle`, `/python-bundle`):

- **Pruned SQLite snapshot (`_build_pruned_snapshot_workspace()`)**: creates a fresh `Store` and clones only referenced indexes, every 64-hex binary artifact referenced by them (`raw_hash`, images, vector matrices via `_collect_artifact_hashes()`), `vector_indexes`, `knowledge_graphs`, `embedding_cache`, and `embedding-dims:*` settings — excluding `runs/`, `datasets/`, `experiments/`, `experiment-cache/`, `jobs/`, `imports/`, `advisor.sqlite3`, `master.key`, and `.accounts/`.
- **Self-contained headless `runtime/`**: copies `src/raglab/` (excluding `static/` and `__pycache__/`) plus a minimal `pyproject.toml`, and bundles `.cache/e5-tokenizer/` when available (with a tokenizer-only download fallback in the generated `Dockerfile`).
- **Generated `server.py` runtime**: seeds `./data/workspace` from `/app/snapshot/workspace`, applies env overrides (`OPENROUTER_API_KEY`, `OLLAMA_BASE_URL`, `VLLM_BASE_URL`, `PROVIDER_*`), rewrites `127.0.0.1`/`localhost` → `host.docker.internal` when `DOCKER_CONTAINER=1`, dynamically rebinds pinned `index_ref` nodes after `POST /ingest`, and enforces optional Bearer auth via `AGENT_API_KEY` (`hmac.compare_digest`).
- **Standalone Python compiler (`generate_standalone_python()`)**: embeds extracted configuration safely via `json.loads(repr(...))`, emits zero-`raglab`-dependency `pipeline.py` + `app.py`, and reports honest warnings for nodes better served by the Docker Snapshot.

### Built-in MCP Server (`src/raglab/mcp_server.py`)

Exposes AI Studio directly to external coding agents over both **`stdio`** (`raglab mcp`) and **Streamable HTTP** (`install_http_mcp()` mounting `POST /mcp`, `DELETE /mcp`, and `GET /mcp -> 405`):

- **Cross-process workspace safety**: shares `Store` and `ResourceLockRegistry` (with lock files under `<workspace>/.locks/` on `stdio`) so external agents and the web UI never corrupt indexes or drafts concurrently.
- **Filesystem containment & read-only mode**: `resolve_allowed_paths()` restricts local `ingest_sources` paths to configured roots (`--allow-path`, `RAGLAB_MCP_ALLOWED_PATHS`); `--read-only` disables `ingest_sources` and `save_flowgraph`.
- **Compact, secret-free payloads**: `_strip_secrets()` removes credentials from all responses, and `_tool_list_workspace_resources()` replaces bulky `models_cache` lists with `models_count` to preserve agent context windows.
- **HTTP sessions & auth**: tracks up to `256` active `Mcp-Session-Id` entries in an LRU `OrderedDict` and validates optional `RAGLAB_MCP_TOKEN` Bearer tokens via `hmac.compare_digest`.

---

## 4. Security, Isolation & Budget Invariants

- **Local execution guardrail (`RAG_ALLOW_LOCAL_EXECUTION`)**: enforced centrally in [`src/raglab/config.py`](../src/raglab/config.py). Must default to `False`; never bypass isolated `python -I` subprocess boundaries or `stdio` MCP checks.
- **Private host & SSRF protection**: non-loopback private LAN provider hosts require `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1`; public URL ingestion strips/blocks private redirects.
- **Zero-secret export invariant**: API keys, bearer tokens, URL credentials, custom headers, OAuth/MCP tokens, `stdio` env dicts, `master.key`, and `.accounts/` must never appear in HTTP errors, experiment fingerprints, judge metadata, `technical_export.py` Markdown output, or `deploy_export.py` Docker/Python bundles.
- **Frontend bundle cap (`500 kB`)**: `scripts/verify.sh` fails if any Vite JS chunk exceeds `500 kB`; lazy-load heavy modals/panels (`DeployExportModal`, `TechnicalExport`, `ExperimentPanel`).
- **Budget & cancellation**: LLM/embedding/judge/agent steps must register spend through `RequestBudget` / `Ledger` (`budgets.py`, `pipeline.py`) and check `progress.checkpoint()` frequently.
- **Advisor contract gate**: run `scripts/check_advisor_contracts.py` before modifying anything adjacent to `src/raglab/advisor/`.

---

## 5. Development Workflow, Testing & CI

### Hot-Reload Development

```bash
# Terminal 1: FastAPI backend on :8000
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000

# Terminal 2: Vite dev server (hot module reload, proxies /api to :8000)
npm --prefix frontend run dev
```

### Offline Verification Gate

Run all static, Python, graph, and frontend checks before opening a PR:

```bash
bash scripts/verify.sh
```

Or run targeted checks individually using `--locked` so `uv.lock` stays consistent:

```bash
# Lint & Python unit/integration suite
uv run --locked ruff check src tests scripts
uv run --locked python -m pytest

# Graph contracts & Frontend typecheck / Vitest / Vite bundle (< 500 kB chunk cap)
node scripts/check_graph_helpers.mjs
cd frontend && npx tsc --noEmit && npm test && npm run build

# Playwright browser E2E suites (zero paid calls)
uv run --locked python scripts/check_workbench_e2e.py
uv run --locked python scripts/check_advisor_contracts.py
```

### Continuous Integration (`.github/workflows/ci.yml`)

Every push and PR to `main` runs GitHub Actions [`ci.yml`](../.github/workflows/ci.yml), enforcing:

1. `uv sync --locked` (fails immediately if `pyproject.toml` and `uv.lock` diverge)
2. `npm --prefix frontend ci` against public `registry.npmjs.org`
3. `uv run --locked ruff check src tests scripts`
4. `.cache` initialization + `raglab prepare --corpus .cache/fastapi-pilot`
5. `uv run --locked python -m pytest` (tests requiring gitignored local evaluation archives skip cleanly on fresh clones)
6. `node scripts/check_graph_helpers.mjs` + graph smoke test
7. `npm --prefix frontend test` (`vitest run`) & `npm --prefix frontend run build` (`tsc -b && vite build`)

Keep `uv.lock` updated via `uv lock` whenever modifying `pyproject.toml`, and keep `frontend/package-lock.json` pointing exclusively to `https://registry.npmjs.org/`.
