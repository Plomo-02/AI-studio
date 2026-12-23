# Changelog

All notable changes to AI Studio are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-23

Initial open-source release of **AI Studio** — a local-first workbench for building, optimizing, and deploying RAG pipelines and agentic workflows.

### Added

- **FlowGraph Studio**:
  - Visual node-based editor with 25+ composable query, retrieval, reranking, routing, context, generation, control, and agent nodes.
  - Grouped and renamed Node Library, **Save as** (`Salva con nome`), **New canvas** (`Nuovo canvas`), undo/redo, live execution trace with clickable provenance citations `[S1]`, and FlowGraph-scoped conversation memory bar.
  - Reusable saved node library (`Save to library` → `Saved nodes`) with immutable revisions and nested `strategy_graph` / `repeat` sub-graphs.
  - Explicit `Question` (`query`) contract, dynamic required-port markers (`*`), and pinned `index_ref` mismatch warnings.
- **Multi-Provider AI Registry & Local-First Support**:
  - Profiles for `openrouter`, `ollama`, and `openai_compatible` endpoints with encrypted workspace secret storage (`0600`), payload dialect adapters, and `$0.00 (local)` zero-cost accounting.
  - **1-click local detection** for **Ollama** (`POST /api/providers/detect-ollama`) and **vLLM** (`POST /api/providers/detect-vllm`, auto-probing `:8000/:8001/:8080/:8002` or custom URL with `max_model_len` and embedding/rerank capability detection).
  - **Topbar Quick Model Switcher** (`QuickModelSwitcher`) to change the active LLM provider/model from any view.
  - Local embedding model support with configurable budgets (`500` calls / `5,000,000` tokens default) and `:tag`/`org/` alias matching.
- **Default Semantic Search Ingestion & Multi-RAG Indexes**:
  - Zero-friction **Default · Semantic Search RAG** quick ingestion with optional **Customize settings**.
  - **Named Ingestion Pipelines** (`/api/ingestion-pipelines`) to save, reuse, and delete chunking/parsing/embedding configurations.
  - Pure-Python parsing for `Markdown`, `PDF`, `DOCX`, `XLSX`, `CSV`, `PPTX`, and `HTML` / public URL snapshots (with anti-SSRF validation), single-file and **entire folder upload** (up to 100 files, with Markdown subfolder image resolution).
  - **Multi-RAG named indexes** (create, rename, switch, append files to active index, delete & force-delete with GraphRAG cleanup), compact dropdown document search, and explicit missing-embeddings preparation callout.
  - 10+ chunking strategies plus composable **Contextual Chunking** (`structural` / `llm`) and optional **Late Chunking** (`http` / `local`).
- **Extensible Agents & Tools**:
  - Inline and graph-node configuration for **Skills** (`SKILL.md`), isolated **custom Python tools** (`python -I` subprocess, gated by `RAG_ALLOW_LOCAL_EXECUTION=1`), HTTP endpoint tools, and **MCP servers** (`http` with OAuth and local `stdio`).
- **Golden Datasets & Smart Auto-Search Experiments**:
  - Pure-Python **Smart Auto-Search** optimizer (**Stratified Warmup + TPE + Local Coordinate Zoom**) with `Fast` (`20`), `Balanced` (`45`), and `Thorough` (`90`) budgets.
  - Automatic multidimensional search space (retrieval, rerank, MMR, HyDE, multi-query, context, BM25-only chunking, GraphRAG, Agent params, and structural ON/OFF toggles), pinned `index_ref` resolution, persistent trial cache, deterministic 2-stage pruning, **local LLM-as-a-Judge**, **Multi-Graph** comparison (`2–5` graphs), Hard Constraints, Pareto Frontier, and drift-safe apply.
- **Export & Deploy**:
  - **Docker Compose Snapshot (`.zip`)**: self-contained headless Python runtime (`raglab` bundled without PyPI dependency or static UI assets), pruned SQLite workspace with optional frozen indexes/vectors/GraphRAG (`include_corpus`), optional live `POST /ingest`, FastAPI `server.py` (`GET /health`, `POST /invoke`, `POST /chat`, `POST /ingest`, Swagger `/docs`), optional `AGENT_API_KEY` Bearer auth, automatic `host.docker.internal` bridge for host Ollama/vLLM, and zero exported secrets.
  - **Standalone Python Code**: readable zero-`raglab`-dependency project (`pipeline.py`, `app.py`, `requirements.txt`, `.env.example`, `README.md`) with live preview, copy, compatibility warnings, and `.zip` download.
  - **Technical Export v2**: reproducible secret-redacted Markdown pipeline specification.
- **Built-in MCP Server for Coding Agents**:
  - Zero-dependency MCP server exposing **9 tools** (`list_workspace_resources`, `rag_search`, `ingest_sources`, `get_flowgraph_catalog`, `get_flowgraph`, `validate_flowgraph`, `save_flowgraph`, `run_flowgraph`, `evaluate_flowgraph`) over **`stdio`** (`raglab mcp --allow-path ... [--read-only]`) and **Streamable HTTP** (`POST /mcp`, `DELETE /mcp`, optional `RAGLAB_MCP_TOKEN` Bearer auth).
  - Supports cross-process workspace locks, allowed-path containment for `ingest_sources`, secret stripping, and compact `models_count` provider summaries.
- **Licensing & Governance**:
  - Dual-licensed under **AGPL-3.0** (`LICENSE`) and a **Commercial License** (`COMMERCIAL.md`), with Contributor License Agreement in `CONTRIBUTING.md`.
