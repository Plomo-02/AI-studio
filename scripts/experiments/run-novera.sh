#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -x .venv/bin/python ]] || { echo 'Eseguire prima bash scripts/bootstrap-macos.sh' >&2; exit 1; }
exec .venv/bin/python -m scripts.experiments.run_novera "$@"
