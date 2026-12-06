# AI Studio User Guide

A practical end-to-end manual for installing, configuring, running, and benchmarking RAG pipelines and agentic workflows in **AI Studio** (`v0.1.0`) — 100% locally or with cloud providers.

> Looking for a 30-second setup? See the [Quick Start](../README.md#quick-start) in [`README.md`](../README.md).  
> Interested in upcoming `v0.2.0+` work (including the Unified Project CLI)? See [`ROADMAP.md`](../ROADMAP.md).

---

## Table of Contents

- [1. Installation & Launch](#1-installation--launch)
- [2. Security & Environment Variables](#2-security--environment-variables)
- [3. Accounts & Workspaces](#3-accounts--workspaces)
- [4. AI Providers & 100% Local Setup](#4-ai-providers--100-local-setup)
- [5. Documents, Ingestion & Chunking](#5-documents-ingestion--chunking)
- [6. FlowGraph Studio](#6-flowgraph-studio)
- [7. Agents, Skills, Python Tools & MCP](#7-agents-skills-python-tools--mcp)
- [8. Golden Datasets & Auto-Tune](#8-golden-datasets--auto-tune)
- [9. Results, A/B Comparison & Technical Export v2](#9-results-ab-comparison--technical-export-v2)
- [10. CLI Reference, End-to-End Verification & Troubleshooting](#10-cli-reference-end-to-end-verification--troubleshooting)

---

## 1. Installation & Launch

### Prerequisites

- **Python 3.12** (`>=3.12,<3.13`) and [`uv`](https://docs.astral.sh/uv/)
- **Node.js 24+** and `npm` (for building or developing the React UI)
- *(Optional)* **Ollama** (or LM Studio / vLLM) if you want zero-cost local models

### Production-Style Local Install

```bash
git clone https://github.com/Plomo-02/AI-studio.git
cd AI-studio

# 1. Install locked Python dependencies
uv sync --locked

# 2. Build the React frontend into src/raglab/static/
npm --prefix frontend ci
npm --prefix frontend run build

# 3. Prepare the pinned E5 tokenizer (.cache/e5-tokenizer) and FastAPI pilot corpus
.venv/bin/python -m raglab prepare --corpus .cache/fastapi-pilot

# 4. Start AI Studio (backend + static frontend on http://127.0.0.1:8000)
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser.

On **macOS**, three convenience scripts are also provided:

- [`scripts/bootstrap-macos.sh`](../scripts/bootstrap-macos.sh) — syncs Python 3.12 via `uv` and downloads Node 24 locally into `.tools/`
- [`scripts/build-ui.sh`](../scripts/build-ui.sh) — runs `npm ci` + `npm run build`
- [`scripts/start-ui.sh`](../scripts/start-ui.sh) — starts `raglab serve` (prepend `RAG_ALLOW_LOCAL_EXECUTION=1` if you want Python tools and local `stdio` MCP enabled)

### Development Mode (Hot-Reload UI + API)

```bash
# Terminal 1: FastAPI backend on :8000
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000

# Terminal 2: Vite dev server (proxies /api to :8000)
npm --prefix frontend run dev
```

### Optional Extras

- **Local ML (`local` Late Chunking & `cross_encoder_local` reranker):**
  ```bash
  uv sync --extra local-ml
  ```
- **Local Observability (Langfuse tracing):**
  ```bash
  uv sync --extra observability
  ```
  See [`documentazione/LANGFUSE_LOCALE.md`](../documentazione/LANGFUSE_LOCALE.md) for Docker setup details.

---

## 2. Security & Environment Variables

AI Studio defaults to **safe-by-default** execution so exposing an instance by accident cannot run local code on your machine unless explicitly opted in.

### `RAG_ALLOW_LOCAL_EXECUTION=1`

This opt-in guardrail controls arbitrary host code execution (disabled when unset or `0`):

- **What setting `RAG_ALLOW_LOCAL_EXECUTION=1` unlocks:**
  1. **Custom Python Tools**: user-defined Python scripts in agent nodes and the *"Testa script"* button (executed in isolated `python -I` subprocesses).
  2. **Local `stdio` MCP Servers**: spawning local processes (`npx`, `python`, etc.) communicating over stdin/stdout.
- **What continues to work normally when unset (`0`):**
  - **Everything else** — FlowGraph workflows (including local Ollama/vLLM/LM Studio), document ingestion, chunking, embeddings, reranking, Auto-Tune sweeps, local LLM-as-a-Judge, `SKILL.md` skills, HTTP endpoint tools, and remote `http` MCP servers.
  - Only custom Python tools and `stdio` MCP servers are blocked, with a clear banner in the UI telling you how to enable them.
- **Why opt-in:** prevents remote users in shared or multi-tenant deployments from executing arbitrary commands or scripts on the server host. Safe to enable (`=1`) on your personal workstation.

### Full Environment Variable Reference

| Variable | Default | Purpose |
| --- | --- | --- |
| `RAG_ALLOW_LOCAL_EXECUTION` | `false` | Set to `1` / `true` to enable custom Python tools (`python -I`) and local `stdio` MCP servers. |
| `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS` | `false` | Set to `1` / `true` to allow AI provider endpoints on private LAN IPs (`localhost` / `127.0.0.1` are always allowed). |
| `RAG_WORKSPACE` | `workspace` | Workspace root directory used by helper scripts (`scripts/start-ui.sh`). On `raglab`, pass `--workspace <path>`. |
| `OPENROUTER_API_KEY` | unset | Optional OpenRouter API key env fallback (encrypted per-account UI profiles are preferred). |
| `RAGLAB_PUBLIC_BASE_URL` | unset | Public base URL used for OAuth redirects and reverse-proxy deployments. |
| `RAGLAB_ALLOWED_HOSTS` | local loopback | Comma-separated extra hosts permitted by `TrustedHostMiddleware`. |
| `RAGLAB_ALLOWED_ORIGINS` | local loopback | Comma-separated extra CORS/Origin allowlist entries. |
| `RAGLAB_COOKIE_SAMESITE` | `lax` | Session cookie `SameSite` policy (`lax`, `strict`, or `none`). |
| `RAGLAB_COOKIE_SECURE` | auto | Set to `true` when serving over HTTPS behind a reverse proxy. |
| `RAG_TRACE_ENABLED` | `false` | Set to `true` to enable Langfuse trace emission. |
| `RAG_TRACE_ENV_FILE` | unset | Path to `.env` containing Langfuse keys/endpoints. |

---

## 3. Accounts & Workspaces

When you open **`http://127.0.0.1:8000`**, AI Studio prompts you to create or sign in to a local account:

- Each account gets an **isolated workspace directory**, encrypted secret stores (`0600` permissions) for API keys, custom provider headers, OAuth tokens, and `stdio` MCP environment variables.
- Sessions use `HttpOnly` cookies with `SameSite=lax` by default and CSRF Origin validation on mutating requests.
- On the first local account setup, you can optionally associate an existing CLI workspace (e.g., created with `raglab ingest`).

---

## 4. AI Providers & 100% Local Setup

AI Studio supports running **100% locally** (zero paid calls) as well as cloud inference via OpenRouter.

### Configuring Ollama (100% Local)

1. Start Ollama and pull a chat model plus an embedding model:
   ```bash
   ollama pull llama3.2
   ollama pull nomic-embed-text
   ```
2. In AI Studio, open **Setup → AI Providers** (or **Impostazioni → Provider AI**).
3. Add or edit a profile with kind **`ollama`** (default endpoint `http://127.0.0.1:11434/v1`) or **`openai_compatible`** (for LM Studio, vLLM, or llama.cpp server).
4. Click model discovery to load available models automatically from `/v1/models` and Ollama's `/api/tags`.
5. Assign **Role Defaults** (*Predefiniti per ruolo*):
   - **Generation** — used by `generate`, `rewrite`, `hyde`, `multi_query`, `router`, agents, and LLM-as-a-Judge by default.
   - **Embedding** — used when preparing dense vector indexes and dense/hybrid/MMR/GraphRAG queries.
   - **Vision** — optional multimodal PDF page parsing / visual embeddings.
   - **Rerank** — used by `api_rerank` or `llm_rerank` nodes.

### Per-Node Overrides & Local Cost Accounting

- Any LLM or Rerank node in FlowGraph can override the workspace default with its own **`provider_id`** and **`model`**.
- Requests sent to `ollama` or `openai_compatible` automatically adapt request payloads (stripping OpenRouter-only fields) and display **`$0.00 (local)`** in traces, run history, and Auto-Tune tables.

---

## 5. Documents, Ingestion & Chunking

Open **Documenti** to build searchable indexes from local files or public web pages.

### Supported Input Formats

- **Plain & structured text**: `Markdown` (`.md`), `HTML` (noise-stripped with optional main-content selector), and public **URL snapshots** (with anti-SSRF host/redirect validation).
- **Office & tabular**: `DOCX` (hierarchy + tables + optional embedded images), `XLSX` (sheets + repeated headers + truncation warnings), `CSV` (encoding auto-detection + repeated headers), and `PPTX` (slides + optional speaker notes + images).
- **PDF**: text/table extraction via pure-Python parsers, figure extraction, optional vision OCR, and per-page provenance.

### Ready-to-Use Pilot Datasets on Disk

If you want to start testing immediately without assembling your own files:

1. **FastAPI Pilot Corpus** (`30` Markdown documentation files):
   - Located in [`data/fastapi-pilot/documents/`](../data/fastapi-pilot/documents) (and downloaded to `.cache/macos-fastapi-pilot/documents/` if bootstrapped).
   - Paired with curated questions in `questions.dev.json` (`20` questions) that you can load in **1 click** inside **Auto-Tune** (*"Usa dataset pilota di esempio"*).
2. **Synthetic Advisor Benchmark** (`16` Italian service docs + golden set):
   - Located in [`data/synthetic-advisor-v1/`](../data/synthetic-advisor-v1).

### Chunking Strategies & Advanced Indexing

Choose from **10+ splitters** and preview exact chunk boundaries before committing an index:

- **Core splitters**: `tokens`, `characters`, `sentences`, `paragraphs`, `recursive`, `structure` (heading/section-aware), `code`, `semantic`, `parent_child`, and `sentence_window`.
- **Composable Contextual Chunking**: select `none`, `structural` (deterministic, `$0.00`), or `llm` (disk-cached, budget-capped, cancellable). Original `Chunk.text` and `SourceRange` stay immutable so `[S1]` citations remain exact.
- **Late Chunking** (optional): `http` native (`late_chunking=true` on compatible embedding servers) or `local` (requires `uv sync --extra local-ml`).
- **Dense Vector Indexes**: click **Prepare vectors** on an index snapshot to compute embeddings (with automatic dimension detection and `max_embedding_tokens` guarding) so `dense`, `hybrid`, `mmr`, `hyde`, and `graph_retrieve` pipelines can run.

---

## 6. FlowGraph Studio

**FlowGraph** is a visual node-based pipeline builder supporting **25+ query, retrieval, reranking, routing, context, generation, and agent nodes**.

### Building & Editing Workflows

- **Drag & Drop + Auto-Splicing**: drag any pass-through node (`rewrite`, `multi_query`, `hyde`, `rerank`, `mmr`) onto the canvas; compatible edges automatically splice cleanly into your flow without resetting your zoom/pan viewport.
- **Node Inspector**: edit retrieval `mode` (`bm25`, `dense`, `hybrid`), `top_k`, `candidate_k`, `rrf_k`, `filters`, reranker settings (`api_rerank`, `llm_rerank`, `cross_encoder_local`, `score_threshold`, `blend_alpha`, `instruction`), context token budgets, or per-node provider overrides.
- **Graph Versions**: save, rename, duplicate, and switch between saved graphs from the FlowGraph toolbar.

### Real Local Execution & Preflight Validation

- Validation checks **per-node** requirements strictly on the active subgraph:
  - Pure **BM25** graphs (without LLM nodes or with generation toggled off) run **immediately with zero AI providers configured**.
  - LLM-dependent nodes (`generate`, `hyde`, `multi_query`, `rewrite`, `llm` routers, agents) validate credentials against their resolved provider (workspace role default or per-node `provider_id`).
- **Live Execution**: run queries directly in FlowGraph with real-time node execution status, cooperative cancellation, auto-reconnect across page reloads, multi-turn conversation memory, and clickable provenance citations `[S1]` highlighted against the original source document.

---

## 7. Agents, Skills, Python Tools & MCP

FlowGraph supports agent nodes (`agent`, `react_agent`, `self_rag`, `reflection_agent`, `agent_loop`, `graph_agent`) with extensible tools configurable **inline** inside the agent inspector (*`+ Crea nuovo`*) or via external connected graph nodes:

- **Skills (`SKILL.md`)**: YAML + Markdown instruction bundles configured as `always_on` or loaded dynamically on demand via the tracked `load_skill` tool.
- **Custom Python Tools**: user-written Python functions (`def run(args: dict, context: dict)`) validated against JSON Schema Draft 2020-12 with an interactive *"Testa script"* button. Requires `RAG_ALLOW_LOCAL_EXECUTION=1`.
- **HTTP Endpoint Tools**: call external REST APIs with configurable schema and headers.
- **MCP Connections**: connect Model Context Protocol servers over **`http`** (including OAuth flows) or local **`stdio`** subprocesses (encrypted environment variables; `stdio` requires `RAG_ALLOW_LOCAL_EXECUTION=1`).

---

## 8. Golden Datasets & Auto-Tune

Click **Auto-Tune** directly in the FlowGraph toolbar to systematically search for the best configuration for your active pipeline and corpus.

### Step 1: Pick or Create a Golden Dataset

- Choose an existing dataset or click **Crea o importa Golden Dataset** (if none exists yet).
- For the FastAPI corpus, click **Usa dataset pilota di esempio** to load a ready-made `dev`/`test` split with annotated source quotes and reference answers.
- Choose your **evaluation metric (`objective`)**:
  - *Retrieval-only (zero LLM calls)*: `evidence_recall_at_5`, `ndcg_at_k`, `mrr_at_k`, `precision_at_k`, `context_evidence_recall`.
  - *Judged end-to-end*: `faithfulness`, `answer_relevance`, `answer_correctness`.

### Step 2: Guided Auto-Tune vs Advanced vs Multi-Graph

1. **Guided Mode (`Guidata (Auto-Tune)`)** — visual parameter chips without writing raw JSON:
   - **Veloce** (`<= 12` variants): core retrieval/context/rerank parameters (`top_k`, `mode` when dense vectors are ready, `rerank.top_k`, `context_tokens`) evaluated **directly** (`exhaustive: true`, no pruning).
   - **Bilanciato** (`<= 36` variants): expands ranges, adds structural ON/OFF toggles (up to 3), and enables 2-stage pruning when beneficial.
   - **Approfondito** (`<= 96` variants): wider grid (including `candidate_k`, `rrf_k`, GraphRAG hops/weights, up to 5 toggles) with 2-stage pruning.
   - **Graph-aware chunking vs index selection**: `chunking.max_tokens` is suggested **only** on pure BM25 graphs; for dense/hybrid/MMR/GraphRAG pipelines, Auto-Tune suggests **compatible pre-built `index_id` snapshots** instead.
2. **Advanced Mode (`Avanzata (griglia JSON)`)**: define arbitrary node parameter axes as JSON arrays plus `chunking.*` fields (`chunking.strategy`, `chunking.contextual_mode`, etc.).
3. **Structural ON/OFF Toggles**: toggle pass-through nodes (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`) ON and OFF cleanly with automatic edge rewiring — child parameter axes for an OFF node are automatically skipped.
4. **Multi-Graph Mode (`Confronta grafi salvati`)**: compare `2–5` saved FlowGraphs (plus your current canvas) side by side, using the first graph as baseline.

### Step 3: Local LLM-as-a-Judge & Execution Engine

- **Local Judge + Per-Experiment Override**: judged objectives default to your workspace **Generation** profile (including local Ollama) and let you override **Provider giudice** and **Modello giudice** per experiment.
- **Sequential Execution + Persistent Trial Cache**: runs strictly sequentially (`1` trial at a time) for reliable local timing and caches completed trials on disk under `<workspace>/experiment-cache/<sha256>.json` (keyed by graph semantic hash, `index_id`, question hash, `generate` flag, objective/rubric, `evaluation_k`, and resolved provider/model signatures). Toggle **Ignora cache** to force fresh runs.
- **Deterministic 2-Stage Pruning**: activates above `12` variants or `120` dev runs (`dev > 5`). Stage 1 evaluates `5–10` (~30%) representative dev questions (automatically using zero-LLM `evidence_recall_at_5` screening when optimizing a judged objective over pre-generation parameters only), then promotes baseline + top-K finalists to full dev evaluation. Check **Brute force esaustiva (100%)** to disable pruning.

### Step 4: Hard Constraints, Pareto Frontier & Safe Apply

- **Hard Constraints** (*Limiti, vincoli, cache e potatura*):
  - `max_mean_ms` — maximum mean latency (ms)
  - `max_cost_usd` — maximum mean cost per query (`mean_cost_usd`; unknown costs fail when this constraint is active)
  - `max_error_rate` — fraction of failed/incomplete questions allowed (`0.0` by default)
- **No-Winner Guardrail**: if no variant satisfies all constraints, `best` stays empty and Auto-Tune explains which constraints excluded candidates — you can still manually inspect **Pareto** optimal variants (`score desc, mean_ms asc, mean_cost_usd asc`) in the ranking table.
- **Safe Apply with Drift Confirmation**: click **Applica al Flowgraph** (for the winner) or **Applica questa variante** (on any row) to write it back to the canvas. If you edited the canvas after launching the experiment, AI Studio asks for explicit confirmation before overwriting your draft.

---

## 9. Results, A/B Comparison & Technical Export v2

- **Risultati & Storico**: browse all completed, cancelled, or budget-stopped runs with status badges, model/mode metadata, token counts, and costs (`$0.00 (local)` when local).
- **Confronto A/B**: compare any two runs side by side across retrieved sources, latency, costs, and metrics.
- **Scheda tecnica v2**: export a clean, reproducible **Markdown** specification of your pipeline configuration (parsing, chunking, retrieval, GraphRAG, rerank, agents, and optional last run summary) with **all secrets, API keys, and headers redacted**.

---

## 10. CLI Reference, End-to-End Verification & Troubleshooting

### CLI Commands (`raglab`)

Global flags before any subcommand: `--workspace <dir>` (default `workspace`) and `--tokenizer-dir <dir>` (default `.cache/e5-tokenizer`).

```bash
# Check Python environment, tokenizer, and provider readiness (zero API calls)
.venv/bin/raglab doctor

# Download E5 tokenizer manifest & prepare pilot corpus
.venv/bin/raglab prepare --corpus data/fastapi-pilot

# Start web UI + API server
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000

# Ingest documents from CLI (10 chunking strategies available)
.venv/bin/raglab ingest data/fastapi-pilot --chunking recursive --chunk-tokens 256 --overlap 32

# Inspect vector preparation budget/cache without spending API calls (--plan) or generate vectors
.venv/bin/raglab embed --plan

# Retrieval-only query or full LLM-backed ask
.venv/bin/raglab search "How do I raise HTTPException?" --mode bm25 --top-k 5
.venv/bin/raglab ask "How do I raise HTTPException?" --mode hybrid --top-k 5

# Offline retrieval evaluation (zero LLM calls)
.venv/bin/raglab evaluate --questions data/fastapi-pilot/questions.dev.json --split dev --top-k 5

# Export built-in FlowGraphs or validate a graph JSON file
.venv/bin/raglab graph export ./exported-graphs
.venv/bin/raglab graph validate ./exported-graphs/query-hybrid.json

# Inspect exact source excerpt cited in a run
.venv/bin/raglab source <run_id> S1
```

### Automated Verification Suites

```bash
# Full offline verification gate: ruff, pytest, graph helpers, tsc, vitest, vite build
bash scripts/verify.sh

# Full Playwright E2E suite in headless Chrome (zero paid API calls)
uv run --locked python scripts/check_workbench_e2e.py

# Advisor contract verification in headless Chrome
uv run --locked python scripts/check_advisor_contracts.py
```

### Troubleshooting

- **`Manifesto tokenizer mancante: eseguire raglab prepare`**: run `.venv/bin/python -m raglab prepare --corpus .cache/fastapi-pilot` to populate `.cache/e5-tokenizer`.
- **`RAG_ALLOW_LOCAL_EXECUTION=1` warning in Python Tools / MCP**: restart the server with `RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000` to enable isolated `python -I` tools and local `stdio` MCP servers.
- **Dense/Hybrid/MMR FlowGraph blocked before run**: go to **Documenti**, ensure an **Embedding** provider is configured, and click **Prepare vectors** on the selected index snapshot.
- **Ollama unreachable or models missing**: verify Ollama is running (`http://127.0.0.1:11434`), run `ollama list`, and refresh discovery inside **Setup → AI Providers**.
- **LAN/Docker provider blocked**: endpoints on private non-loopback IPs require `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1`.
