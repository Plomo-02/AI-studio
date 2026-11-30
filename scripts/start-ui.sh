#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -x .venv/bin/python ]] || { echo 'Eseguire prima bash scripts/bootstrap-macos.sh' >&2; exit 1; }
[[ -f src/raglab/static/index.html ]] || { echo 'Eseguire prima bash scripts/build-ui.sh' >&2; exit 1; }
if [[ -f .cache/langfuse/sdk.env ]]; then
    export RAG_TRACE_ENV_FILE="$PWD/.cache/langfuse/sdk.env"
fi
echo 'AI Studio: http://127.0.0.1:8000 (porta modificabile con --port). Ctrl+C arresta il server.'
exec .venv/bin/python -m raglab --workspace "${RAG_WORKSPACE:-workspace}" serve "$@"
