# AI Studio

**An extensible, local-first workbench for building, inspecting, and benchmarking RAG pipelines and agentic workflows.**

AI Studio combines a visual **Flowgraph Studio** (25+ composable query/agent nodes) with reproducible indexing, document parsing, experiments, and live trace observability — running **100% locally** (Ollama, vLLM, LM Studio, or any OpenAI-compatible server) or via **OpenRouter**, with strict citation provenance and cost/token accounting.

> **Documentation:** Jump to [Quick Start](#quick-start), read the [**User Guide (`docs/USER_GUIDE.md`)**](docs/USER_GUIDE.md) to use AI Studio end-to-end, or check the [**Technical & Contributor Guide (`docs/TECHNICAL_GUIDE.md`)**](docs/TECHNICAL_GUIDE.md) for architecture and extension playbooks.

---

## Key Capabilities

- **Multi-Provider AI Registry & Role Defaults**
  - Configure `openrouter`, `ollama`, or `openai_compatible` profiles with encrypted API keys & custom headers, automatic model discovery (`/v1/models` + `/api/tags`), per-role defaults (*Generation*, *Embedding*, *Vision*, *Rerank*), and per-node `provider_id` overrides.
  - Clean payload dialect adapters (OpenRouter-specific parameters are stripped for local endpoints) and `$0.00 (local)` zero-cost accounting.
- **Pure-Python Office & Web Ingestion (4-Step Wizard)**
  - Parse `Markdown`, `PDF`, `DOCX`, `XLSX`, `CSV` (header-preserving blocks + truncation warnings), `PPTX` (slides + optional speaker notes & images), and `HTML` files or public URL snapshots (with anti-SSRF host/redirect validation).
- **10+ Chunking Strategies + Composable Contextual & Late Chunking**
  - Token, character, sentence, paragraph, recursive, structure-aware, code-aware, semantic, parent-child, and sentence-window splitters.
  - Composable **Contextual Chunking** (`structural` deterministic `$0.00` or `llm` with persistent disk cache, budget caps, and cooperative cancellation) keeping `Chunk.text` & `SourceRange` immutable for exact citations.
  - Pluggable **Late Chunking** (`http` native `late_chunking=true` for Jina/TEI-compatible servers, or `local` via optional `.[local-ml]`).
  - Adaptive embedding dimension auto-detection, configurable `max_embedding_tokens`, and composite cache isolation.
- **Customizable Reranking**
  - Choose `api_rerank` (`/rerank`), `llm_rerank` (using any chat model including local Ollama), or optional `cross_encoder_local`, with `score_threshold`, custom `instruction`, `text_field` (`canonical` vs `retrieval`), and `blend_alpha`.
- **Extensible Agents (Inline + Graph Nodes)**
  - Configure **Skills** (`SKILL.md` YAML+Markdown, `always_on` or `on_demand` via tracked `load_skill` tool), isolated **custom Python tools** (`python -I` subprocess with JSON Schema Draft 2020-12 & *"Testa script"*), HTTP endpoints, and **MCP servers** (`http` and local `stdio` with encrypted env) directly inside any Agent node inspector (`+ Crea nuovo`) or via external graph nodes with deterministic deduplicated merging.
- **Auto-Tune, Experiments, A/B Comparison & Technical Export v2**
  - **Guided Auto-Tune** from the Flowgraph toolbar (`Veloce` max 12 / `Bilanciato` max 36 / `Approfondito` max 96 presets) plus **Advanced JSON** grid mode and **Multi-Graph** comparison (`2–5` saved graphs).
  - **Structural ON/OFF pass-through toggles** (`hyde`, `multi_query`, `rerank`, `mmr`, `rewrite`) with clean edge rewiring, persistent provider-aware trial cache, deterministic **2-stage pruning** (including zero-LLM pre-generation screening on `evidence_recall_at_5`), and **local LLM-as-a-Judge** with per-experiment provider/model overrides.
  - **Hard Constraints & Pareto Frontier**: enforce `max_mean_ms`, `max_cost_usd` (`mean_cost_usd`), and `max_error_rate` (`0.0` default), inspect Pareto-optimal trade-offs, and apply any variant back to Flowgraph with drift confirmation.
  - Run history A/B diffing and secret-free **Scheda tecnica v2** Markdown export.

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

Then open **Setup → AI Providers** in the UI to select your provider profiles and assign any discovered models to *Generation*, *Embedding*, *Vision*, or *Rerank*.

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

Contributions, bug reports, UX feedback, and new node/parser/provider ideas are very welcome!
Please read [`CONTRIBUTING.md`](CONTRIBUTING.md) before submitting a Pull Request.

---

## License

AI Studio is dual-licensed:

- **Open Source / Community:** Licensed under the **GNU Affero General Public License v3.0 (`AGPL-3.0`)** — see [`LICENSE`](LICENSE). Free for personal, academic, research, community, and AGPL-compliant deployments.
- **Commercial License:** Available for companies that wish to use, embed, or offer AI Studio in proprietary products or hosted services without AGPL-3.0 obligations — see [`COMMERCIAL.md`](COMMERCIAL.md).
- **Contributions & CLA:** By submitting a contribution, you agree to the **Contributor License Agreement** in [`CONTRIBUTING.md`](CONTRIBUTING.md#contributor-license-agreement-cla), allowing the project to distribute contributions under both AGPL-3.0 and the Commercial License.

---

## Documentation

- [**User Guide (`docs/USER_GUIDE.md`)**](docs/USER_GUIDE.md) — product manual: installation, `RAG_ALLOW_LOCAL_EXECUTION` & env flags, Ollama/local setup, ingestion, FlowGraph, Agents/MCP, Auto-Tune, and CLI reference.
- [**Technical & Contributor Guide (`docs/TECHNICAL_GUIDE.md`)**](docs/TECHNICAL_GUIDE.md) — architecture diagram, backend/frontend module map, extension playbooks (nodes, parsers, chunkers, providers, Auto-Tune), security/budget invariants, and CI workflow.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — PR workflow, verification gates, and Dual-License CLA.
- [`ROADMAP.md`](ROADMAP.md) — upcoming `v0.2.0+` milestones (Unified Project CLI).
- **Historical Technical Notes (Italian):**
  - [Setup macOS](documentazione/SETUP_MACOS.md)
  - [Langfuse locale e Docker](documentazione/LANGFUSE_LOCALE.md)
  - [Valutazioni macOS Dev (Novera / MultiHop-RAG)](documentazione/VALUTAZIONE_MACOS_DEV.md)
  - [Progetto teorico Flowgraph](documentazione/PROGETTO_TEORICO_FLOWGRAPH.md)
  - [Analisi errori consulente](documentazione/ANALISI_ERRORI_CONSULENTE.md)
