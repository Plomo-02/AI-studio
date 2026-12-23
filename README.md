# AI Studio

[![Discord](https://img.shields.io/badge/Discord-Join%20Community-5865F2?logo=discord&logoColor=white)](https://discord.gg/DD2WBcuGGW)

**A deeply customizable, local-first workbench for building, inspecting, and benchmarking RAG pipelines and agentic workflows.**

From document parsing and **10+ chunking strategies** to **customizable reranking**, **25+ composable Flowgraph nodes**, **per-node AI provider overrides**, **reusable ingestion pipelines**, **`SKILL.md` skills**, **isolated custom Python tools**, and **MCP servers**, AI Studio lets you swap and tune every single layer — running **100% locally** (Ollama, vLLM, LM Studio, or any OpenAI-compatible server) or via **OpenRouter**, with reproducible experiments, live trace observability, strict citation provenance, and cost/token accounting.

> **Documentation:** Jump to [Quick Start](#quick-start), read the [**User Guide (`docs/USER_GUIDE.md`)**](docs/USER_GUIDE.md) to use AI Studio end-to-end, or check the [**Technical & Contributor Guide (`docs/TECHNICAL_GUIDE.md`)**](docs/TECHNICAL_GUIDE.md) for architecture and extension playbooks.

https://github.com/user-attachments/assets/6b53f129-cb7e-4882-a195-3a45ce7ceebd

<p align="center">
  <img src="docs/assets/flowgraph-studio.png" alt="AI Studio FlowGraph Studio" width="100%" />
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/assets/smart-auto-search.png" alt="Smart Auto-Search Experiments" width="100%" />
      <br /><sub><b>Smart Auto-Search</b> — Stratified Warmup + TPE + Local Zoom</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/assets/deploy-export.png" alt="Export and Deploy Modal" width="100%" />
      <br /><sub><b>Export / Deploy</b> — Docker Compose Snapshot &amp; Standalone Python</sub>
    </td>
  </tr>
</table>

---

## Key Capabilities

- **Multi-Provider AI Registry, Quick Switcher & 1-Click Local Detection**
  - Configure `openrouter`, `ollama`, or `openai_compatible` profiles with encrypted API keys & custom headers, automatic model discovery (`/v1/models` + `/api/tags`), **1-click local detection** for **Ollama** (`POST /api/providers/detect-ollama`) and **vLLM** (`POST /api/providers/detect-vllm`, auto-probing `127.0.0.1:{8000,8001,8080,8002}/v1` or a custom URL with `max_model_len` and embedding/rerank capability detection), per-role defaults (*Generation*, *Embedding*, *Vision*, *Rerank*), and per-node `provider_id` overrides.
  - **Topbar Quick Model Switcher** (`QuickModelSwitcher`) to change the active LLM provider/model from any view without leaving your workflow.
  - Clean payload dialect adapters (OpenRouter-specific parameters are stripped for local endpoints), `$0.00 (local)` zero-cost accounting, and full local embedding model support (with configurable index budgets defaulting to `500` calls / `5,000,000` tokens and `:tag`/`org/` alias matching).
- **Default Semantic Search Ingestion, Named Pipelines & Multi-RAG Indexes**
  - Start immediately with **Default · Semantic Search RAG** quick ingestion (with optional *Customize settings*), save & reuse **Named Ingestion Pipelines** (`/api/ingestion-pipelines`), and upload single files or **entire folders** (up to 100 files, including Markdown subfolder image resolution).
  - Pure-Python parsing for `Markdown`, `PDF`, `DOCX`, `XLSX`, `CSV` (header-preserving blocks + truncation warnings), `PPTX` (slides + optional speaker notes & images), and `HTML` files or public URL snapshots (with anti-SSRF host/redirect validation).
  - Manage multiple **Multi-RAG named indexes** (create, rename, switch active index, append files directly to an existing index, delete & force-delete with GraphRAG cleanup), collapsible dropdown document search, and an explicit missing-embeddings preparation banner.
- **10+ Chunking Strategies + Composable Contextual & Late Chunking**
  - Token, character, sentence, paragraph, recursive, structure-aware, code-aware, semantic, parent-child, and sentence-window splitters.
  - Composable **Contextual Chunking** (`structural` deterministic `$0.00` or `llm` with persistent disk cache, budget caps, and cooperative cancellation) keeping `Chunk.text` & `SourceRange` immutable for exact citations.
  - Pluggable **Late Chunking** (`http` native `late_chunking=true` for Jina/TEI-compatible servers, or `local` via optional `.[local-ml]`).
  - Adaptive embedding dimension auto-detection, configurable `max_embedding_tokens`, and composite cache isolation.
- **Customizable Reranking**
  - Choose `api_rerank` (`/rerank`), `llm_rerank` (using any chat model including local Ollama), or optional `cross_encoder_local`, with `score_threshold`, custom `instruction`, `text_field` (`canonical` vs `retrieval`), and `blend_alpha`.
- **FlowGraph Studio & Reusable Nodes**
  - Visual node-based editor with renamed/regrouped node categories, **Save as** (`Salva con nome`), **New canvas** (`Nuovo canvas`), contextual Conversation topbar scoped to FlowGraph, pinned `index_ref` mismatch warnings, live execution trace, and reusable saved node revisions (`Save to library` → `Saved nodes`).
- **Extensible Agents (Inline + Graph Nodes)**
  - Configure **Skills** (`SKILL.md` YAML+Markdown, `always_on` or `on_demand` via tracked `load_skill` tool), isolated **custom Python tools** (`python -I` subprocess with JSON Schema Draft 2020-12 & *"Testa script"*), HTTP endpoints, and **MCP servers** (`http` and local `stdio` with encrypted env) directly inside any Agent node inspector (`+ Crea nuovo`) or via external graph nodes with deterministic deduplicated merging.
- **Smart Auto-Search Experiments, A/B Comparison & Technical Export v2**
  - Pure-Python **Smart Auto-Search** optimizer (**Stratified Warmup + TPE + Local Coordinate Zoom**) with `Fast` (`20`), `Balanced` (`45`), and `Thorough` (`90`) trial budgets — automatically exploring retrieval, rerank, MMR, HyDE, multi-query, context, BM25-only chunking, GraphRAG, Agent params, and structural ON/OFF pass-through toggles with zero manual grid JSON.
  - Persistent provider-aware trial cache, deterministic **2-stage pruning** (including zero-LLM pre-generation screening on `evidence_recall_at_5`), **local LLM-as-a-Judge** with per-experiment provider/model overrides, and **Multi-Graph** comparison (`2–5` saved graphs).
  - **Hard Constraints & Pareto Frontier**: enforce `max_mean_ms`, `max_cost_usd` (`mean_cost_usd`), and `max_error_rate` (`0.0` default), inspect Pareto-optimal trade-offs, and apply any variant back to Flowgraph with drift confirmation.
  - Run history A/B diffing and secret-free **Scheda tecnica v2** Markdown export.
- **Export & Deploy (Docker Compose Snapshot & Standalone Python)**
  - **Docker Compose Snapshot (`.zip`)**: self-contained headless Python runtime (`raglab` bundled with zero PyPI dependency and no static frontend), pruned SQLite workspace with optional frozen indexes/vectors/GraphRAG (`include_corpus`), optional live `POST /ingest` (`enable_ingest`), FastAPI `server.py` (`GET /health`, `POST /invoke`, `POST /chat`, `POST /ingest`, Swagger `/docs`), optional `AGENT_API_KEY` Bearer auth, automatic `host.docker.internal` bridge for host Ollama/vLLM, and **zero exported secrets/API keys** (`.env.example` only).
  - **Standalone Python Code**: readable zero-`raglab`-dependency Python project (`pipeline.py`, `app.py`, `requirements.txt`, `.env.example`, `README.md`) with live in-app preview, copy, honest compatibility warnings, and `.zip` download.
- **Built-in MCP Server for Coding Agents**
  - Zero-dependency server exposing **9 MCP tools** (`list_workspace_resources`, `rag_search`, `ingest_sources`, `get_flowgraph_catalog`, `get_flowgraph`, `validate_flowgraph`, `save_flowgraph`, `run_flowgraph`, `evaluate_flowgraph`) over **`stdio`** (`raglab mcp`) and **Streamable HTTP** (`POST /mcp`).

---

## Quick Start

### Prerequisites
- Python `3.12` + [`uv`](https://docs.astral.sh/uv/)
- Node.js `24+` + `npm` *(for building the frontend)*

### Install & Run

```bash
git clone https://github.com/Plomo-02/AI-studio.git
cd AI-studio

# 1. Install Python dependencies
uv sync --locked

# 2. Build the React frontend
npm --prefix frontend ci
npm --prefix frontend run build

# 3. Download public dev corpus & E5 tokenizer (offline-safe, zero paid calls)
.venv/bin/python -m raglab prepare --corpus .cache/fastapi-pilot

# 4. Launch AI Studio
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000
```

Open **`http://127.0.0.1:8000`** in your browser.

*(On macOS, `bash scripts/bootstrap-macos.sh`, `bash scripts/build-ui.sh`, and `bash scripts/start-ui.sh` are also available.)*

### Local AI Setup (100% Offline / Zero Paid Calls)

AI Studio is model-agnostic and discovers models automatically from **Ollama** (`http://127.0.0.1:11434/v1`), **LM Studio**, **vLLM**, **OpenRouter**, or any OpenAI-compatible server:

```bash
# With Ollama, pull any local chat and embedding models you want to use:
ollama pull <your-chat-model>
ollama pull <your-embedding-model>
```

Then open **Settings → AI Providers** and click **Detect Ollama** or **Detect vLLM** (or add any OpenAI-compatible server manually) to discover models and assign roles (*Generation*, *Embedding*, *Vision*, *Rerank*). You can switch the active LLM provider/model at any time from the **Quick Model Switcher** in the top bar.

### Development Mode (Hot-Reload Frontend)

```bash
# Terminal 1: Backend API
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000

# Terminal 2: Vite dev server (proxies /api to :8000)
npm --prefix frontend run dev
```

### Optional Extras & Environment Flags

- **Local ML (`Late Chunking local` & `cross_encoder_local`):**
  ```bash
  uv sync --extra local-ml
  ```
- **Security Flags:**
  - `RAG_ALLOW_LOCAL_EXECUTION=1` — **Opt-in execution guardrail** (disabled by default):
    - **What it unlocks:** custom user-defined **Python tools** (executed via isolated `python -I` subprocesses + *"Testa script"*) and local **`stdio` MCP servers** (`npx`, `python`, etc.).
    - **What still works when unset (`0`):** everything else runs normally — FlowGraph workflows (including local Ollama/vLLM/LM Studio), document ingestion, chunking, embeddings, reranking, Auto-Tune, local LLM-as-a-Judge, `SKILL.md` skills, HTTP endpoint tools, and remote `http` MCP servers. When disabled, only custom Python tools and `stdio` MCP servers are blocked with a UI notice.
    - **Why opt-in:** prevents arbitrary code/command execution on the host in shared or multi-tenant deployments. Safe to enable (`=1`) on your personal workstation.
  - `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=1` — Opt-in for AI provider endpoints on private LAN IPs (`localhost` / `127.0.0.1` are allowed by default).
- **Optional Langfuse Tracing:** `uv sync --extra observability` (see [`documentazione/LANGFUSE_LOCALE.md`](documentazione/LANGFUSE_LOCALE.md)).

---

## Verification & Testing

Run the full offline verification gate (`ruff`, `pytest`, graph helpers, `vitest`, `tsc -b`, `vite build`):

```bash
bash scripts/verify.sh
```

Browser E2E suites (Playwright + headless Chrome, zero paid API calls):

```bash
.venv/bin/python scripts/check_advisor_contracts.py
.venv/bin/python scripts/check_workbench_e2e.py
```

---

## Contributing & Community

Honestly, I'm building AI Studio mostly solo in my spare time, and there's way more on the list than one person can knock out quickly — from the [Roadmap](ROADMAP.md) (Unified Project CLI, assisted Golden Dataset generation, Agent Orchestrator, deeper auto-search sweeps) to UI polish, bug fixes, docs, and new nodes, parsers, or provider adapters.

If you find this useful and have a bit of time to jump in, **any help is genuinely appreciated**: trying it out on messy real-world documents, opening an issue when something feels clunky, suggesting UX improvements, or picking up a PR. No contribution is too small!

Join our [**Discord community**](https://discord.gg/DD2WBcuGGW) to ask questions, share FlowGraphs and Auto-Search benchmarks, get help with local setups, or chat with contributors.

Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) before submitting a Pull Request.

---

## License

Copyright (c) 2026 Filippo Piombino.

AI Studio is dual-licensed:

- **Open Source / Community:** Licensed under the **GNU Affero General Public License v3.0 (`AGPL-3.0-only`)** — see [`LICENSE`](LICENSE). Free for personal, academic, research, community, and AGPL-compliant deployments.
- **Commercial License:** Available for companies that wish to use, embed, or offer AI Studio in proprietary products or hosted services without AGPL-3.0 obligations — see [`COMMERCIAL.md`](COMMERCIAL.md).
- **Contributions & CLA:** By submitting a contribution, you agree to the **Contributor License Agreement** in [`CLA.md`](CLA.md) (summarized in [`CONTRIBUTING.md`](CONTRIBUTING.md#contributor-license-agreement-cla)), allowing the project to distribute contributions under both AGPL-3.0 and the Commercial License.

### Trademarks & Non-Affiliation

AI Studio is an independent open-source project and is **not affiliated with, endorsed by, or sponsored by** OpenRouter, Google (including Google AI Studio), Ollama, vLLM, Langfuse, or any other third-party AI provider or model creator. All product names, logos, and trademarks are the property of their respective owners and are used solely to describe compatibility.

---

## Documentation

- [**User Guide (`docs/USER_GUIDE.md`)**](docs/USER_GUIDE.md) — product manual: installation, `RAG_ALLOW_LOCAL_EXECUTION` & env flags, Ollama/vLLM 1-click setup & Quick Model Switcher, Multi-RAG ingestion & named pipelines, FlowGraph, Agents/MCP, Smart Auto-Search, Docker/Python Export & Deploy, and CLI reference.
- [**Technical & Contributor Guide (`docs/TECHNICAL_GUIDE.md`)**](docs/TECHNICAL_GUIDE.md) — architecture diagram, backend/frontend module map, extension playbooks (nodes, parsers, chunkers, providers, Smart Auto-Search, Deploy/Export), security/budget invariants, and CI workflow.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — PR workflow, verification gates, and Dual-License CLA.
- [`SECURITY.md`](SECURITY.md) — private vulnerability reporting, supported versions, and security model.
- [`CHANGELOG.md`](CHANGELOG.md) — release notes and version history (`v0.1.0`).
- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) — community participation guidelines.
- [`ROADMAP.md`](ROADMAP.md) — upcoming `v0.2.0+` milestones (Unified Project CLI, Agent Orchestrator, and more).
- **Historical Technical Notes (Italian):**
  - [Setup macOS](documentazione/SETUP_MACOS.md)
  - [Langfuse locale e Docker](documentazione/LANGFUSE_LOCALE.md)
  - [Valutazioni macOS Dev (Novera / MultiHop-RAG)](documentazione/VALUTAZIONE_MACOS_DEV.md)
  - [Progetto teorico Flowgraph](documentazione/PROGETTO_TEORICO_FLOWGRAPH.md)
  - [Analisi errori consulente](documentazione/ANALISI_ERRORI_CONSULENTE.md)

## Built-in MCP Server for Coding Agents

AI Studio exposes a zero-dependency MCP server (both **`stdio`** via `raglab mcp` and **Streamable HTTP** on `/mcp` inside `raglab serve`) compatible with Claude Code, Cursor, Antigravity, Windsurf, and Codex.

- **`stdio`:**
  ```json
  {
    "mcpServers": {
      "ai-studio": {
        "command": "raglab",
        "args": ["--workspace", "/path/to/workspace", "mcp"]
      }
    }
  }
  ```
- **Streamable HTTP (`raglab serve`):** `http://127.0.0.1:8000/mcp` (supports optional `RAGLAB_MCP_TOKEN` for Bearer auth).

| Tool | Description |
| :--- | :--- |
| `list_workspace_resources` | List indexes, saved FlowGraphs, Knowledge Graphs, pipelines, Golden Datasets, and sanitized AI providers |
| `rag_search` | Run `bm25`, `dense`, `hybrid`, or `graphrag` search with exact provenance citations |
| `ingest_sources` | Index local files/folders (allowlisted) or URLs using saved ingestion pipelines |
| `get_flowgraph_catalog` | Return available nodes, ports, parameter schemas, and ready-to-edit templates |
| `get_flowgraph` | Read a saved FlowGraph by ID or name |
| `validate_flowgraph` | Validate a FlowGraph's DAG, ports, referenced resources, and call budget |
| `save_flowgraph` | Validate and save a FlowGraph (with live frontend notification and auto-layout) |
| `run_flowgraph` | Execute a FlowGraph and persist its run/trace in the workspace |
| `evaluate_flowgraph` | Benchmark a FlowGraph on a Golden Dataset (`dev`/`test` splits) |

For security options (`--read-only`, `--allow-path`, `RAGLAB_MCP_ALLOWED_PATHS`, `RAGLAB_MCP_TOKEN`), see [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).
