# Contributing to AI Studio

Thank you for helping test, improve, and grow AI Studio!

> **Community:** Join our [Discord server](https://discord.gg/DD2WBcuGGW) to ask questions, discuss ideas, or get help with your first PR.
>
> **Architecture & Extension Playbooks:** See [`docs/TECHNICAL_GUIDE.md`](docs/TECHNICAL_GUIDE.md) for the full architecture diagram, module map, and step-by-step guides to adding FlowGraph nodes, parsers, chunkers, providers, or Auto-Tune features.

## Development Setup

### Prerequisites
- Python `3.12` and [`uv`](https://docs.astral.sh/uv/)
- Node.js `24+` and `npm`

### Quick Setup
```bash
git clone https://github.com/Plomo-02/AI-studio.git
cd AI-studio

# Install Python dependencies
uv sync --locked

# Build frontend
npm --prefix frontend ci
npm --prefix frontend run build

# Download reproducible dev corpus & E5 tokenizer (no paid API calls)
.venv/bin/python -m raglab prepare --corpus .cache/fastapi-pilot
```

*(On macOS you can also run `bash scripts/bootstrap-macos.sh`.)*

### Running Locally
```bash
RAG_ALLOW_LOCAL_EXECUTION=1 .venv/bin/raglab serve --port 8000
```
Open `http://127.0.0.1:8000`.

Optional local ML extra (`transformers` + `torch` for local Late Chunking and `cross_encoder_local` reranking):
```bash
uv sync --extra local-ml
```

## Running the Verification Suite

Before opening a Pull Request, please run the full offline verification gate:

```bash
bash scripts/verify.sh
```

This runs:
1. `ruff check src tests scripts`
2. `pytest` (offline suite, zero paid API calls)
3. Graph helpers verification
4. `tsc -b`, `vitest run`, and `vite build` (ensuring no JS chunk exceeds `500 kB`)

Optional browser E2E checks (requires Chrome/Playwright):
```bash
.venv/bin/python scripts/check_advisor_contracts.py
.venv/bin/python scripts/check_workbench_e2e.py
```

## Project Conventions

- **Security boundaries:**
  - Keep local execution (`stdio` MCP and isolated `python -I` custom tools) gated behind `RAG_ALLOW_LOCAL_EXECUTION`.
  - Keep private/LAN AI provider host access gated behind `RAG_ALLOW_PRIVATE_PROVIDER_HOSTS`, and preserve anti-SSRF redirect/IP checks for public URL ingestion.
  - Never expose raw API keys, custom headers, MCP tokens, or `stdio` environment variables in API responses, technical exports, or Docker/Python deploy bundles.
- **Advisor boundary:** `src/raglab/advisor/` is currently frozen behind the Beta toggle; avoid modifying it unless your PR specifically targets the advisor module.
- **Tests:** Prefer TDD at real boundaries (FastAPI `TestClient`, SQLite/disk persistence, pure TypeScript Vitest helpers, Playwright E2E).

## Contributor License Agreement (CLA)

AI Studio is dual-licensed under **AGPL-3.0-only** and a **Commercial License** (see [`COMMERCIAL.md`](COMMERCIAL.md)).

By submitting a Pull Request or otherwise contributing code, documentation, or assets to this repository, you confirm that:
1. You have the right to submit the contribution, and
2. You agree to the full terms of the [**Contributor License Agreement (`CLA.md`)**](CLA.md), granting the project maintainer (`Plomo-02` / Filippo Piombino) a perpetual, worldwide, non-exclusive, irrevocable license to use, modify, sublicense, and distribute your contribution under both **AGPL-3.0-only** and the project's **Commercial License**, while you retain copyright to your own code.

### Signing via Pull Request

When you open a PR, our automated `CLA Check` workflow (`.github/workflows/cla.yml`) verifies whether you have already signed. First-time external contributors simply reply on the PR with:

```text
I have read the CLA Document and I hereby sign the CLA
```

Your signature is recorded automatically in [`.github/cla-signatures.json`](.github/cla-signatures.json) (you only need to sign once).
