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

AI Studio is structured as a compiled React SPA (`frontend/`) served by a two-tier FastAPI backend (`src/raglab/`):

```mermaid
flowchart TD
    UI["React + ReactFlow SPA (frontend/src)"] -->|"HTTP /api/*"| Platform["Platform App (src/raglab/platform.py): TrustedHost, Auth Cookie, CSRF Origin, Account Dispatch"]
    Platform -->|"Account-scoped workspace"| WorkspaceAPI["Workspace App (src/raglab/api.py)"]
    WorkspaceAPI --> FlowEngine["FlowGraph Engine (graphs.py, graph_studio.py, composable.py)"]
    WorkspaceAPI --> Experiments["Auto-Tune Engine (experiments.py, judging.py, metrics.py)"]
    WorkspaceAPI --> Ingestion["Ingestion & Indexing (parsing.py, chunking_service.py, embeddings.py)"]
    WorkspaceAPI --> Knowledge["Knowledge / GraphRAG (knowledge/api.py, building.py, retrieval.py)"]
    FlowEngine --> Providers["Provider Registry & Dialect Adapters (providers.py, http_client.py)"]
    FlowEngine --> Agents["Agent Runtime & Tools (agent_runtime.py, python_tools.py, mcp_oauth.py)"]
    Experiments --> Store["Workspace Persistence (storage.py, SQLite WAL, secrets.py, experiment-cache/)"]
    Ingestion --> Store
    Knowledge --> Store
```

- **Platform layer** ([`platform.py`](../src/raglab/platform.py)): handles user registration/login, `HttpOnly` sessions, `TrustedHostMiddleware`, Origin checks, and per-user workspace isolation. Also exposes the TTL-cached `/api/models/catalog` endpoint.
- **Workspace layer** ([`api.py`](../src/raglab/api.py)): serves datasets, documents, indexes, FlowGraphs, runs, Auto-Tune jobs, providers, skills, Python tools, MCP connections, and Technical Export v2 within an isolated account directory.
- **Frozen boundary**: [`src/raglab/advisor/`](../src/raglab/advisor) is frozen behind the Beta toggle — avoid editing it unless your PR specifically targets the advisor subsystem.

---

## 2. Repository & Module Map

### Backend (`src/raglab/`)

| Domain | Key Modules | Responsibility |
| --- | --- | --- |
| Platform, Security & Jobs | `platform.py`, `accounts.py`, `config.py`, `secrets.py`, `locks.py`, `jobs.py`, `http_client.py` | Multi-account isolation, encrypted secret stores (`0600`), shared `httpx` pool, resource locks, background jobs. |
| FlowGraph & Execution | `graphs.py`, `graph_studio.py`, `composable.py`, `pipeline.py`, `pipeline_models.py`, `decisions.py`, `memory.py`, `memory_api.py` | Graph schema/ports/validation, `node_requires_llm()`, `execution_plan()`, composable LangGraph execution, decisions, memory strategies. |
| Ingestion & Indexing | `parsing.py`, `office_web_parsing.py`, `document_parsing.py`, `pdf_ai.py`, `markdown_parsing.py`, `chunking.py`, `splitters.py`, `contextual_chunking.py`, `late_chunking.py`, `semantic_chunking.py`, `chunking_service.py`, `embeddings.py`, `retrieval.py`, `reranking.py` | Pure-Python Office/PDF/HTML/URL parsers, 10+ chunkers, contextual & late chunking, dense/BM25/hybrid retrieval, reranking. |
| Knowledge & GraphRAG | `knowledge/api.py`, `knowledge/building.py`, `knowledge/retrieval.py`, `knowledge/traversal.py`, `knowledge/vectors.py`, `knowledge/agent.py`, `knowledge/models.py` | Entity/community graph building, vector prep, traversal, GraphRAG agent policy enforcement. |
| Agents & Extensibility | `agent_models.py`, `agent_runtime.py`, `agent_tools.py`, `python_tools.py`, `_python_tool_runner.py`, `skills_store.py`, `endpoint_tools.py`, `mcp_oauth.py` | Agent loops, inline + external node resource merging, `SKILL.md` store, isolated `python -I` runner, HTTP tools, MCP OAuth/`stdio`. |
| Providers, Budgets & Traces | `providers.py`, `generation.py`, `judging.py`, `budgets.py`, `observability.py`, `progress.py`, `runtime.py` | Role defaults (`generation`, `embedding`, `vision`, `rerank`), payload adapters (`openrouter` / `ollama` / `openai_compatible`), shared `RequestBudget` / `Ledger`, cooperative `checkpoint()`. |
| Auto-Tune, Datasets & Export | `datasets.py`, `experiments.py`, `metrics.py`, `evaluation.py`, `technical_export.py`, `reporting.py`, `storage.py`, `cli.py` | Golden Datasets, Auto-Tune presets/grid/pruning/cache/constraints/Pareto, metrics, secret-redacted Markdown export v2, CLI entrypoint. |

### Frontend (`frontend/src/`)

| Domain | Key Files | Responsibility |
| --- | --- | --- |
| App Shell & Navigation | `main.tsx`, `navigation.ts`, `api.ts`, `uiPreferences.tsx`, `AccountGate.tsx`, `SetupPanel.tsx` | Workspace navigation, locale/theme preferences, typed API client, authentication gate, global setup views. |
| FlowGraph Studio | `GraphStudio.tsx`, `GraphFlow.tsx`, `GraphNode.tsx`, `NodePalette.tsx`, `flowProjection.ts`, `graphTypes.ts`, `graphHistory.ts`, `LiveTrace.tsx` | ReactFlow canvas, drag/drop & auto-splicing without zoom reset, per-node preflight banner, undo/redo, live execution trace. |
| Auto-Tune & Datasets | `ExperimentPanel.tsx`, `experimentHelpers.ts`, `GoldenDatasetPanel.tsx`, `DatasetEditor.tsx`, `MetricsGuide.tsx` | Guided Auto-Tune preset/chip UX, Advanced JSON mode, Multi-Graph picker, constraints/Pareto/drift helpers, dataset CRUD. |
| Providers, Docs & Agent UI | `ProviderProfilesPanel.tsx`, `ProviderOverrideField.tsx`, `DocumentsIngestionPanel.tsx`, `ChunkingPanel.tsx`, `ChunkPreview.tsx`, `AgentFields.tsx`, `PythonToolsPanel.tsx`, `SkillsPanel.tsx`, `MCPConnections.tsx`, `EndpointTools.tsx`, `GraphRagPanel.tsx` | AI provider registry UI, 4-step ingestion & chunk preview, inline/external agent resources, GraphRAG builder. |
| Results & Export | `RunHistoryCompare.tsx`, `runDiff.ts`, `TechnicalExport.tsx` | Enriched run history, side-by-side A/B diffing, Scheda tecnica v2 Markdown exporter. |

---

## 3. Core Subsystems & Extension Playbooks

### Adding a New FlowGraph Node

1. Define the node's Pydantic parameter model in `src/raglab/pipeline_models.py` (or `src/raglab/agent_models.py` for agentic nodes).
2. Register the node type, ports, validation rules, and `node_requires_llm()` classification in [`src/raglab/graphs.py`](../src/raglab/graphs.py) (`validate_provider_capabilities()`).
3. Add catalog metadata, defaults, and `execution_plan()` cost/capability checks in [`src/raglab/graph_studio.py`](../src/raglab/graph_studio.py).
4. Implement runtime execution inside [`src/raglab/composable.py`](../src/raglab/composable.py), honoring `RequestBudget` and `progress.checkpoint()`.
5. Update frontend node rendering/splicing in [`frontend/src/flowProjection.ts`](../frontend/src/flowProjection.ts) and [`frontend/src/GraphStudio.tsx`](../frontend/src/GraphStudio.tsx), plus unit tests in Python (`tests/test_graphs.py`, `tests/test_graph_validation_v2.py`) and Vitest (`frontend/src/__tests__/flowProjection.test.ts`).

### Adding a Document Parser or Chunking Strategy

- **Parsers** live in `src/raglab/office_web_parsing.py`, `src/raglab/markdown_parsing.py`, `src/raglab/pdf_ai.py`, and `src/raglab/parsing.py`. Always normalize canonical offsets into `Document.text` cleanly.
- **Chunking strategies** live in `src/raglab/splitters.py`, `src/raglab/chunking.py`, and `src/raglab/chunking_service.py`. Preserve the **immutable `Chunk.text` & `SourceRange` invariant**: contextual prefixes belong on retrieval-only fields so `[S1]` citations resolve against the canonical source text verbatim.

### AI Provider Resolution & Dialect Adapters

All embedding, generation, task, rerank, and judge calls resolve through shared workspace helpers rather than reading raw OpenRouter env vars:

- `resolve_provider_profile(store, role=..., provider_id=...)` ([`providers.py`](../src/raglab/providers.py)) validates capabilities (`chat`, `embedding`, `rerank`, `vision`) and private-host policy.
- `resolve_client_config(store, role=..., provider_id=..., model=...)` ([`providers.py`](../src/raglab/providers.py)) builds client settings for OpenRouter, Ollama, or OpenAI-compatible servers.
- `resolve_embedding_config(store, ...)` ([`embeddings.py`](../src/raglab/embeddings.py)) resolves workspace embedding config everywhere (ingestion, query execution, knowledge graphs, and experiments).

### Auto-Tune & Experiments Internals (`src/raglab/experiments.py`)

Key building blocks in [`src/raglab/experiments.py`](../src/raglab/experiments.py) and [`frontend/src/experimentHelpers.ts`](../frontend/src/experimentHelpers.ts):

- **Preset suggestion (`suggest_search()`, `POST /api/experiments/suggest`)**: returns *Veloce* (`<= 12` variants, `exhaustive: True`), *Bilanciato* (`<= 36`), or *Approfondito* (`<= 96`), suggesting `chunking.*` only for pure BM25 graphs and pre-built compatible `index_id` values for dense/hybrid/MMR/GraphRAG.
- **Structural pass-through toggles (`bypass_node()`)**: rewires `hyde`, `multi_query`, `rerank`, `mmr`, and `rewrite` cleanly when toggled `False`, automatically pruning child axes belonging to bypassed nodes.
- **Multi-graph comparison (`mode="multi_graph"`)**: evaluates `2–5` saved/canvas graphs side by side with variant `0` as baseline.
- **Sequential trial cache (`_resolved_provider_signature()`, `_trial_cache_key()`)**: executes strictly sequentially (`1` trial at a time) and caches completed rows under `<store.root>/experiment-cache/<sha256>.json`, keyed by graph semantic hash, `index_id`, question hash, `generate` flag, objective/judge version, `evaluation_k`, and resolved provider/model signatures (without exposing secrets).
- **2-stage pruning (`_select_stage1_questions()`, `_pruning_plan_for()`)**: triggers above `12` variants or `120` dev runs (`len(dev) > 5`) unless `exhaustive=True`; screens `5–10` deterministic dev questions (zero-LLM `evidence_recall_at_5` screening when optimizing judged objectives over pre-generation parameters), then promotes baseline + top-K finalists.
- **Constraints, Pareto & Drift-safe Apply (`_evaluate_constraints()`, `compute_pareto_frontier()`, `POST /api/experiments/{id}/apply`)**: filters by `max_mean_ms`, `max_cost_usd` (checked against `mean_cost_usd`; unknown costs fail), and `max_error_rate` (default `0.0`), annotates Pareto trade-offs across `(score desc, mean_ms asc, mean_cost_usd asc)`, sets `best = None` + `no_winner_reason` if all fail constraints, and flags `drifted: true` if the canvas changed since launch.

---

## 4. Security, Isolation & Budget Invariants

- **Local execution guardrail (`RAG_ALLOW_LOCAL_EXECUTION`)**: enforced centrally in [`src/raglab/config.py`](../src/raglab/config.py). Must default to `False`; never bypass isolated `python -I` subprocess boundaries or `stdio` MCP checks.
- **Private host & SSRF protection**: non-loopback private LAN provider hosts require `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1`; public URL ingestion strips/blocks private redirects.
- **Secret redaction**: API keys, bearer tokens, custom headers, and `stdio` MCP env dicts must never appear in HTTP errors, experiment fingerprints, judge metadata, or `technical_export.py` Markdown output.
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
