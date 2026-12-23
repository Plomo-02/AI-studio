# AI Studio User Guide

A practical end-to-end manual for installing, configuring, running, and benchmarking RAG pipelines and agentic workflows in **AI Studio** (`v0.1.0`) — 100% locally or with cloud providers.

> Looking for a 30-second setup? See the [Quick Start](../README.md#quick-start) in [`README.md`](../README.md).  
> Want to contribute, inspect the architecture, or run developer test suites? See the [**Technical & Contributor Guide**](TECHNICAL_GUIDE.md).  
> Interested in upcoming `v0.2.0+` work (including the Unified Project CLI)? See [`ROADMAP.md`](../ROADMAP.md).

---

## Table of Contents

- [1. Installation & Launch](#1-installation--launch)
- [2. Security & Environment Variables](#2-security--environment-variables)
- [3. Workspaces & Local Secret Storage](#3-workspaces--local-secret-storage)
- [4. AI Providers & 100% Local Setup](#4-ai-providers--100-local-setup)
- [5. Documents, Ingestion & Multi-RAG Indexes](#5-documents-ingestion--multi-rag-indexes)
- [6. FlowGraph Studio](#6-flowgraph-studio)
- [7. Agents, Skills, Python Tools & MCP](#7-agents-skills-python-tools--mcp)
- [8. Golden Datasets & Smart Auto-Search](#8-golden-datasets--smart-auto-search)
- [9. Results, A/B Comparison & Technical Export v2](#9-results-ab-comparison--technical-export-v2)
- [10. Export & Deploy (Docker Compose Snapshot & Standalone Python)](#10-export--deploy-docker-compose-snapshot--standalone-python)
- [11. CLI Reference & Troubleshooting](#11-cli-reference--troubleshooting)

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
| `OPENROUTER_API_KEY` | unset | Optional OpenRouter API key env fallback (encrypted workspace UI profiles are preferred). |
| `RAGLAB_PUBLIC_BASE_URL` | unset | Public base URL used for OAuth redirects and reverse-proxy deployments. |
| `RAGLAB_ALLOWED_HOSTS` | local loopback | Comma-separated extra hosts permitted by `TrustedHostMiddleware`. |
| `RAGLAB_ALLOWED_ORIGINS` | local loopback | Comma-separated extra CORS/Origin allowlist entries. |
| `RAGLAB_MCP_TOKEN` | unset | Optional Bearer token protecting HTTP MCP endpoints (`POST /mcp`, `DELETE /mcp`). |
| `RAGLAB_MCP_ALLOWED_PATHS` | unset | `:`-separated (POSIX) / `;`-separated (Windows) extra directories allowed for MCP `ingest_sources`. |
| `RAG_TRACE_ENABLED` | `false` | Set to `true` to enable Langfuse trace emission. |
| `RAG_TRACE_ENV_FILE` | unset | Path to `.env` containing Langfuse keys/endpoints. |

---

## 3. Workspaces & Local Secret Storage

When you open **`http://127.0.0.1:8000`**, AI Studio launches directly into your local workspace without requiring a login or account creation step:

- All documents, indexes, conversations, FlowGraphs, Golden Datasets, Auto-Tune cache, and provider profiles are stored inside the selected workspace directory (`--workspace <dir>`, default `workspace/`).
- API keys, custom provider headers, OAuth tokens, and `stdio` MCP environment variables are saved in encrypted workspace secret stores with `0600` file permissions.
- Mutating HTTP endpoints enforce `TrustedHostMiddleware` and Origin validation (`RAGLAB_ALLOWED_HOSTS`, `RAGLAB_ALLOWED_ORIGINS`).

---

## 4. AI Providers & 100% Local Setup

AI Studio supports running **100% locally** (zero paid calls) as well as cloud inference via OpenRouter.

### Configuring Ollama, vLLM & Local Embeddings (100% Local)

1. Start Ollama (or LM Studio / vLLM / llama.cpp) and make sure you have local chat and embedding models available (for example via Ollama):
   ```bash
   ollama pull <your-chat-model>
   ollama pull <your-embedding-model>
   ```
2. Open **Settings → AI Providers** (*Impostazioni → Provider AI*) and use 1-click auto-detection:
   - **Detect Ollama** (`POST /api/providers/detect-ollama`) — discovers local models from `http://127.0.0.1:11434` (`/v1/models` + `/api/tags`), detects capabilities, and assigns missing roles automatically.
   - **Detect vLLM** (`POST /api/providers/detect-vllm`) — auto-probes `127.0.0.1:{8000,8001,8080,8002}/v1` (or a custom `base_url`), reads `max_model_len` into `context_length`, detects chat/embedding/rerank capabilities, and warns if no embedding model is served.
   - Or add any `openai_compatible` profile manually for LM Studio, llama.cpp, or custom gateways.
3. Review **Role Defaults** (*Predefiniti per ruolo*):
   - **Generation** — used by `generate`, `rewrite`, `hyde`, `multi_query`, `router`, agents, and LLM-as-a-Judge by default.
   - **Embedding** — used when preparing dense vector indexes and dense/hybrid/MMR/GraphRAG queries (supports Ollama/vLLM `:tag` and `org/` alias matching).
   - **Vision** — optional multimodal PDF page parsing / visual embeddings.
   - **Rerank** — used by `api_rerank` or `llm_rerank` nodes.
4. **Topbar Quick Model Switcher**: click the active LLM model pill in the top bar from any view to switch provider or model immediately without navigating back to Settings.
5. **Local Embedding Budgets**: configure `embedding_max_calls` (default `500`) and `embedding_max_tokens` (default `5,000,000`) inside Workspace AI Settings when indexing larger corpora.

### Per-Node Overrides & Local Cost Accounting

- Any LLM or Rerank node in FlowGraph can override the workspace default with its own **`provider_id`** and **`model`**.
- Requests sent to `ollama` or `openai_compatible` automatically adapt request payloads (stripping OpenRouter-only fields) and display **`$0.00 (local)`** in traces, run history, and Smart Auto-Search tables.

---

## 5. Documents, Ingestion & Multi-RAG Indexes

Open **Documents** (*Documenti*) to ingest files or web pages and manage one or more named RAG indexes.

### Default Semantic Search & Named Ingestion Pipelines

- **Default · Semantic Search RAG**: uploads work immediately with sensible defaults (classic semantic-search chunking and parsing) — click **Customize settings** (*Personalizza impostazioni*) only when you want to tune parsing, OCR, table handling, chunking, or contextualization.
- **Named Ingestion Pipelines** (`/api/ingestion-pipelines`): save any custom parsing/chunking/embedding configuration under a memorable name so you can reuse or delete it in one click across datasets.

### Supported Input Formats & Folder Upload

- **Upload documents** or **Upload folder**: upload single files or an entire folder (up to **100 files** at once, preserving relative subfolder paths for Markdown image resolution).

- **Plain & structured text**: `Markdown` (`.md`), `HTML` (noise-stripped with optional main-content selector), and public **URL snapshots** (with anti-SSRF host/redirect validation).
- **Office & tabular**: `DOCX` (hierarchy + tables + optional embedded images), `XLSX` (sheets + repeated headers + truncation warnings), `CSV` (encoding auto-detection + repeated headers), and `PPTX` (slides + optional speaker notes + images).
- **PDF**: text/table extraction via pure-Python parsers, figure extraction, optional vision OCR, and per-page provenance.

### Multi-RAG Named Indexes & Missing-Embeddings Indicator

- Maintain **multiple named indexes** in the same workspace — each can use a different corpus and ingestion pipeline.
- **Upload target**: create a new named index or click **Add files to this index** (*Aggiungi file a questo indice*) to append documents directly into the active index.
- Switch active indexes, rename them, or delete them (including **Force delete** when referenced by historical runs, automatically cleaning up linked GraphRAG graphs).
- **Indexed documents dropdown**: search and inspect ingested documents inside a compact collapsible dropdown instead of filling the page.
- **Embeddings status callout**: when an index still lacks dense vectors for your active embedding model, a clear banner prompts you to click **Prepare embeddings** directly.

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
- **Question-Driven vs Prompt-Only Pipelines**: user questions enter a FlowGraph explicitly through a connected **`Question` (`query`)** node (under *Data & Composition*, or via templates such as **Direct Answer · LLM / Prompt**).
  - When a `Question` node is connected (`requires_question: true`), both the top quick-run bar and the right **`Run & Result`** drawer display synchronized question inputs.
  - When no `Question` node is connected (`requires_question: false`), the pipeline runs purely from node prompts/inputs: both question fields are replaced by a status notice and a one-click **`+ Add Question node`** (or **`Connect Question node`**) button so questions are never silently ignored.
- **Required Port Markers (`*`)**: an asterisk (`*`) next to an input port indicates that it must be connected before running (for example `query *` on `Query Rewrite`). On **`Python`** and **`HTTP`** nodes, `*` updates dynamically from **`Argument bindings · JSON`** (leaving `{}` shows no `*` and requires no incoming edges).
- **Reusable Saved Nodes (`Save to library` → `Saved nodes`)**: select any agent, `Python`, or `HTTP` node, open **`Save to library`** at the top of its inspector, enter a name, and click **`Save revision`**. Once at least one revision is saved in the workspace, a **`Saved nodes`** section appears at the bottom of the left **Node Library** so you can drag or click your custom node into any FlowGraph with revision tracking.
- **Node Inspector**: edit retrieval `mode` (`bm25`, `dense`, `hybrid`), `top_k`, `candidate_k`, `rrf_k`, `filters`, reranker settings (`api_rerank`, `llm_rerank`, `cross_encoder_local`, `score_threshold`, `blend_alpha`, `instruction`), context token budgets, or per-node provider overrides.
- **Save as & New canvas**: use **Save as** (*Salva con nome*) to store named reusable FlowGraph canvases and **New canvas** (*Nuovo canvas*) to start fresh (with unsaved-changes confirmation).
- **Grouped Node Library**: nodes are renamed and grouped cleanly by purpose; drag & drop or click to add them to the canvas.
- **Contextual Conversation Bar**: the conversation & memory top bar is shown only inside FlowGraph Studio so other pages stay uncluttered.
- **Pinned Index Mismatch Warning**: if an `index_ref` node is pinned to an older index snapshot different from the currently active index, FlowGraph and Experiments surface a clear notice.
- **Graph Versions**: save, rename, duplicate, and switch between saved graphs from the `Pipeline ▾` menu.

### Real Local Execution & Preflight Validation

- Validation checks **per-node** requirements strictly on the active subgraph:
  - Pure **BM25** graphs (without LLM nodes or with generation toggled off) run **immediately with zero AI providers configured**.
  - Prompt-only and direct-answer graphs (with no index or retrieval nodes) run immediately even in an **empty workspace** with zero indexed documents.
  - LLM-dependent nodes (`generate`, `hyde`, `multi_query`, `rewrite`, `llm` routers, agents) validate credentials against their resolved provider (workspace role default or per-node `provider_id`).
- **Live Execution**: run queries directly in FlowGraph with real-time node execution status, cooperative cancellation, auto-reconnect across page reloads, multi-turn conversation memory, and clickable provenance citations `[S1]` highlighted against the original source document.

---

## 7. Agents, Skills, Python Tools & MCP

FlowGraph supports agent nodes (`agent`, `react_agent`, `self_rag`, `reflection_agent`, `agent_loop`, `graph_agent`) with extensible tools configurable **inline** inside the agent inspector (*`+ Crea nuovo`*) or via external connected graph nodes:

- **Composable Custom Agents & Nested Strategies**: start from **`Prompt Agent`** (`agent`, under *Agents*) — or any agent node — customize its prompt, tools, skills, MCP servers, memory, and typed `output_fields`. Click **`Open strategy`** in the inspector to design an internal sub-graph from scratch (including **`Condition`** and **`Repeat`** control nodes), then save the configured node with **`Save to library`** to reuse it across pipelines.
- **Skills (`SKILL.md`)**: YAML + Markdown instruction bundles configured as `always_on` or loaded dynamically on demand via the tracked `load_skill` tool.
- **Custom Python Tools & FlowGraph `Python` Nodes**: user-written Python functions (`def run(args: dict, context: dict)`) work both as agent tools (validated against JSON Schema Draft 2020-12 with *"Testa script"*) and directly as standalone FlowGraph **`Python`** nodes emitting validated JSON on `data`:
  - **`Argument bindings · JSON`**: defaults to `{}` so standalone scripts (e.g. current date/time generators or fixed transforms) run without any connected inputs. To pass upstream values into `args`, map any combination of ports: `{"question": {"port": "query", "path": "effective"}}` for `Question`, `{"input_data": {"port": "data", "path": ""}}` (or a dotted sub-path) for an upstream `Python`/`HTTP`/agent `data` port, or `{"risposta": {"port": "previous", "path": "text"}}` for an upstream `Answer`/`Agent` `answer` output.
  - **Runtime & Dependencies (`python -I`)**: scripts execute in an isolated subprocess via the backend's own Python interpreter inside an empty temporary directory with a clean environment (`PATH=""`, no `PYTHONPATH`, no inherited secrets). Python 3.12's standard library (`datetime`, `zoneinfo`, `json`, `re`, `math`, etc.) and any packages installed in the backend `.venv` (such as `numpy`, `httpx`, `pydantic`, `jsonschema`, `beautifulsoup4`, `pypdf`, `openpyxl`) are importable. Requires `RAG_ALLOW_LOCAL_EXECUTION=1` and JSON-serializable output matching `Output JSON Schema`.
- **HTTP Endpoint Tools & FlowGraph `HTTP` Nodes**: call external REST APIs with configurable schema, headers, and optional `Argument bindings · JSON` (default `{}`).
- **MCP Connections**: connect Model Context Protocol servers over **`http`** (including OAuth flows) or local **`stdio`** subprocesses (encrypted environment variables; `stdio` requires `RAG_ALLOW_LOCAL_EXECUTION=1`).

---

## 8. Golden Datasets & Smart Auto-Search

Click **Experiments** (*Esperimenti*) directly in the FlowGraph toolbar to let AI Studio automatically discover the best configuration for your active pipeline and dataset — no manual JSON grid editing required.

### Step 1: Pick or Create a Golden Dataset

- Choose an existing dataset or click **Crea o importa Golden Dataset** (if none exists yet).
- For the FastAPI corpus, click **Usa dataset pilota di esempio** to load a ready-made `dev`/`test` split with annotated source quotes and reference answers.
- Choose your **evaluation metric (`objective`)**:
  - *Retrieval-only (zero LLM calls)*: `evidence_recall_at_5`, `ndcg_at_k`, `mrr_at_k`, `precision_at_k`, `context_evidence_recall`.
  - *Judged end-to-end*: `faithfulness`, `answer_relevance`, `answer_correctness`.

### Step 2: Smart Auto-Search vs Multi-Graph Comparison

1. **Smart Auto-Search (Default)** — pure-Python optimizer combining **Stratified Warmup + Tree-structured Parzen Estimator (TPE) + Local Coordinate Zoom**:
   - **Fast** (`20` trials, `5` stage-1 questions, `4` finalists)
   - **Balanced** (`45` trials, `6` stage-1 questions, `6` finalists)
   - **Thorough** (`90` trials, `8` stage-1 questions, `8` finalists)
   - **Automatic search space**: inspects your active Flowgraph and indexes to tune relevant parameters automatically — retrieval `mode` / `top_k` / `candidate_k` / `rrf_k`, `context_tokens`, `rerank`, `mmr`, `hyde`, `multi_query`, GraphRAG dimensions, Agent parameters, and structural ON/OFF toggles (rewiring bypassed nodes cleanly).
   - **Embedding safety**: dynamic `chunking.max_tokens` tuning is enabled **only** for pure BM25 graphs; dense/hybrid pipelines never pair un-embedded dynamic chunk sizes automatically. If an `index_ref` node is pinned to a specific index, Smart Auto-Search evaluates against that effective index and flags mismatches.
2. **Multi-Graph Mode (`Confronta grafi salvati`)**: compare `2–5` saved FlowGraphs (plus your current canvas) side by side, using the first graph as baseline.

### Step 3: Local LLM-as-a-Judge & Execution Engine

- **Local Judge + Per-Experiment Override**: judged objectives default to your workspace **Generation** profile (including local Ollama/vLLM) and let you override **Provider giudice** and **Modello giudice** per experiment.
- **Sequential Execution + Persistent Trial Cache**: runs strictly sequentially (`1` trial at a time) for reliable local timing and caches completed trials on disk under `<workspace>/experiment-cache/<sha256>.json` (keyed by graph semantic hash, `index_id`, question hash, `generate` flag, objective/rubric, `evaluation_k`, and resolved provider/model signatures). Toggle **Ignora cache** to force fresh runs.
- **Deterministic 2-Stage Pruning**: evaluates a deterministic representative dev subset in Stage 1 (using zero-LLM `evidence_recall_at_5` screening when optimizing judged objectives over pre-generation parameters), then promotes baseline + top-K finalists to full dev evaluation. Check **Brute force esaustiva (100%)** to disable pruning.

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

## 10. Export & Deploy (Docker Compose Snapshot & Standalone Python)

Once your FlowGraph performs satisfactorily, click **Export / Deploy** (*Esporta / Deploy*) in the FlowGraph toolbar (or `Pipeline ▾ → Export / Deploy (Docker & Python)`) to package and deploy it.

### Tab 1: Docker Compose Snapshot (Recommended · 100% Parity)

Exports a self-contained `<slug>-docker-snapshot.zip` with the headless Python runtime (`raglab` bundled without PyPI dependency and without static UI assets):

- **Service name & port**: customize container slug and host port (default `8080`).
- **Include indexes and vectors in snapshot** (`include_corpus`): freezes referenced documents, chunks, vector indexes, GraphRAG graphs, and embedding cache inside the zip. Turn off to deploy an empty service ready to receive documents via `POST /ingest`.
- **Enable `POST /ingest` endpoint** (`enable_ingest`): lets callers upload new PDF/Markdown documents live without rebuilding the container (automatically rebinding pinned `index_ref` nodes).
- **Zero-secret guarantee**: no API keys, bearer tokens, URL credentials, OAuth secrets, `master.key`, or `.accounts/` are ever exported — only a clean `.env.example` template.

**Launch in 3 steps:**

```bash
unzip my-agent-docker-snapshot.zip -d my-agent
cd my-agent
cp .env.example .env   # fill in API keys if needed (leave blank for local Ollama/vLLM)
docker compose up -d --build
```

**Exported HTTP API (`http://localhost:8080`, Swagger UI at `/docs`):**

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | `GET` | Public status check (agent name, active index, doc/chunk counts, auth status). |
| `/invoke` | `POST` | Stateless query returning `{answer, citations, abstained, duration_ms, cost_usd}`. |
| `/chat` | `POST` | Multi-turn conversation persisting history in `./data/workspace` by `conversation_id`. |
| `/ingest` | `POST` | Multipart document upload (`mode=append` or `replace`) when `enable_ingest` is enabled. |

- **Optional Bearer auth**: set `AGENT_API_KEY` in `.env` to protect `/invoke`, `/chat`, and `/ingest` with `Authorization: Bearer <AGENT_API_KEY>` (`/health` stays public for Docker healthchecks).
- **Local Ollama / vLLM on host**: `docker-compose.yml` configures `extra_hosts: ["host.docker.internal:host-gateway"]` and `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=true`, rewriting `127.0.0.1` / `localhost` provider URLs automatically inside Docker. Override via `OLLAMA_BASE_URL` or `VLLM_BASE_URL` in `.env`.

### Tab 2: Standalone Python Code

Generates a clean, editable, zero-`raglab`-dependency Python project (`pipeline.py`, `app.py`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md`) with:

- Live tabbed code preview and 1-click **Copy file**.
- Downloadable `<slug>-python-standalone.zip`.
- Honest node-level compatibility warnings — for advanced nodes (`graph_retrieve`, `graph_agent`, `mcp_tools`, `decision`, `repeat`, nested `strategy_graph`), use **Docker Compose Snapshot** for 100% parity.

---

## 11. CLI Reference & Troubleshooting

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

# Start built-in MCP server over stdio for coding agents (Claude Code, Cursor, Antigravity)
.venv/bin/raglab --workspace workspace mcp --allow-path ./data
.venv/bin/raglab --workspace workspace mcp --read-only
```

### Troubleshooting

- **`Manifesto tokenizer mancante: eseguire raglab prepare`**: run `.venv/bin/python -m raglab prepare --corpus .cache/fastapi-pilot` to populate `.cache/e5-tokenizer`.
- **`RAG_ALLOW_LOCAL_EXECUTION=1` warning in Python Tools / MCP**: restart the server with `RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000` to enable isolated `python -I` tools and local `stdio` MCP servers.
- **Dense/Hybrid/MMR FlowGraph blocked before run**: go to **Documenti**, ensure an **Embedding** provider is configured, and click **Prepare vectors** on the selected index snapshot.
- **Ollama / vLLM unreachable or models missing**: verify the server is running (`http://127.0.0.1:11434` for Ollama, `:8000/:8001/:8080/:8002` for vLLM), then click **Detect Ollama** or **Detect vLLM** inside **Settings → AI Providers**.
- **Docker Snapshot cannot reach host Ollama/vLLM**: confirm the host server binds to `0.0.0.0` (or allows connections from the Docker bridge) and check `OLLAMA_BASE_URL` / `VLLM_BASE_URL` in `.env` (defaulting to `http://host.docker.internal:...`).
- **LAN/Docker provider blocked**: endpoints on private non-loopback IPs require `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1`.

---

## MCP Server for Coding Agents

AI Studio includes a built-in, zero-dependency MCP server supporting both **`stdio`** and **Streamable HTTP (`/mcp`)**, so external coding agents (Claude Code, Cursor, Antigravity, Windsurf, Codex) can search documents, ingest sources, design/validate/save FlowGraphs, run workflows, and benchmark against Golden Datasets safely against the same workspace.

### Transport 1 — `stdio` (recommended for local agents)

```json
{
  "mcpServers": {
    "ai-studio": {
      "command": "/path/to/.venv/bin/raglab",
      "args": ["--workspace", "/path/to/workspace", "mcp"]
    }
  }
}
```

Optional CLI flags:
- `--allow-path <DIR>` (repeatable): allow `ingest_sources` to read files from additional local directories (defaults to the workspace directory and current working directory).
- `--read-only`: disable mutating tools (`ingest_sources`, `save_flowgraph`).

### Transport 2 — Streamable HTTP (`/mcp`)

When `raglab serve` is running, the MCP server is mounted at `http://127.0.0.1:8000/mcp`:

```json
{
  "mcpServers": {
    "ai-studio-http": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

Security controls:
- `RAGLAB_MCP_TOKEN`: when set, `POST /mcp` and `DELETE /mcp` require `Authorization: Bearer <token>`.
- `RAGLAB_MCP_ALLOWED_PATHS`: path-separator-delimited directories (`:` on POSIX, `;` on Windows) allowed for local filesystem ingestion in `ingest_sources`. On HTTP `/mcp`, local paths are **disabled by default** unless this variable is configured.
- `Origin` validation and `TrustedHostMiddleware` stay active automatically.
- Cross-process workspace locks (`<workspace>/.locks/`) coordinate `raglab serve` and `raglab mcp` safely.

### FlowGraph Design & Live Frontend Sync

Agents can follow the loop:
1. `list_workspace_resources` → inspect indexes, FlowGraphs, Knowledge Graphs, pipelines, datasets, and providers (secrets are never exposed).
2. `get_flowgraph_catalog` (and optionally `get_flowgraph`) → inspect node definitions, ports, parameter schemas, and templates.
3. `validate_flowgraph` → verify DAG structure, port compatibility, referenced resources, and call budget.
4. `save_flowgraph` → validate and save as a named version (clears coordinates by default so `GraphStudio` auto-layouts nodes with `arranged()`).

If the AI Studio FlowGraph editor is already open, it polls `/api/graphs` lightly (every 5s while visible and on window focus) and shows a non-destructive banner **"New Flowgraph created in workspace: … — [Open in canvas]"** without overwriting your unsaved draft.
