#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

[[ "$(uname -s)" == Darwin ]] || { echo 'Questo script richiede macOS.' >&2; exit 1; }
command -v uv >/dev/null || { echo 'Installare uv e ripetere il comando.' >&2; exit 1; }
export UV_CACHE_DIR="$PWD/.cache/uv"
export UV_PYTHON_INSTALL_DIR="$PWD/.tools/python"
uv sync --python 3.12.16 --managed-python --locked

case "$(uname -m)" in
    arm64) task_arch=arm64 ;;
    x86_64) task_arch=x64 ;;
    *) echo 'Architettura Mac non supportata.' >&2; exit 1 ;;
esac
# Versione fissata per il setup, indipendente dalle installazioni globali.
task_node="node-v24.11.0-darwin-$task_arch"
if [[ ! -x ".tools/$task_node/bin/node" ]]; then
    mkdir -p .cache/node .tools
    task_archive="$task_node.tar.gz"
    curl --fail --location --output ".cache/node/$task_archive" "https://nodejs.org/dist/v24.11.0/$task_archive"
    curl --fail --location --output .cache/node/SHASUMS256.txt https://nodejs.org/dist/v24.11.0/SHASUMS256.txt
    (cd .cache/node && awk -v file="$task_archive" '$2 == file' SHASUMS256.txt > selected.sha256
        test -s selected.sha256 && shasum -a 256 -c selected.sha256)
    tar -xzf ".cache/node/$task_archive" -C .tools
fi
".tools/$task_node/bin/node" --version
echo 'Ambiente pronto. Compilare la UI con: bash scripts/build-ui.sh'
