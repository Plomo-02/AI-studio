#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

run_build=true
for arg in "$@"; do
  case "$arg" in
    --build) run_build=true ;;
    --no-build) run_build=false ;;
    -h|--help)
      echo "Uso: bash scripts/verify.sh [--build | --no-build]"
      exit 0
      ;;
    *)
      echo "Argomento non riconosciuto: $arg" >&2
      exit 2
      ;;
  esac
done

case "$(uname -m)" in
  arm64) task_arch=arm64 ;;
  x86_64) task_arch=x64 ;;
  *) echo "Architettura non supportata: $(uname -m)" >&2; exit 1 ;;
esac

tools_root="$PWD"
if [[ ! -x "$tools_root/.venv/bin/python" ]] && command -v git >/dev/null; then
  common_dir="$(git rev-parse --git-common-dir 2>/dev/null || true)"
  if [[ -n "$common_dir" ]]; then
    repo_root="$(cd "$common_dir/.." && pwd)"
    if [[ -x "$repo_root/.venv/bin/python" ]]; then
      tools_root="$repo_root"
    fi
  fi
fi

venv_bin="$tools_root/.venv/bin"
[[ -x "$venv_bin/python" ]] || { echo "Ambiente Python mancante: eseguire bash scripts/bootstrap-macos.sh" >&2; exit 1; }
[[ -x "$venv_bin/ruff" ]] || { echo "ruff mancante in $venv_bin" >&2; exit 1; }

node_bin_dir="$PWD/.tools/node-v24.11.0-darwin-$task_arch/bin"
if [[ ! -x "$node_bin_dir/node" ]] && [[ -x "$tools_root/.tools/node-v24.11.0-darwin-$task_arch/bin/node" ]]; then
  node_bin_dir="$tools_root/.tools/node-v24.11.0-darwin-$task_arch/bin"
fi
if [[ -d "$node_bin_dir" ]]; then
  export PATH="$node_bin_dir:$PATH"
fi
command -v node >/dev/null || { echo "Node 24 mancante: eseguire bash scripts/bootstrap-macos.sh" >&2; exit 1; }

mkdir -p .cache
export PYTHONPATH="$PWD/src:$PWD${PYTHONPATH:+:$PYTHONPATH}"

echo "[1/4] Ruff lint..."
"$venv_bin/ruff" check src tests scripts

echo "[2/4] Pytest..."
"$venv_bin/python" -m pytest -q

echo "[3/4] Graph helpers check..."
node scripts/check_graph_helpers.mjs

echo "[4/4] Frontend typecheck + Vitest..."
(
  cd frontend
  npx tsc --noEmit
  npm test
  if [[ "$run_build" == true ]]; then
    echo "[+] Frontend build..."
    build_output="$(npm run build 2>&1)"
    printf '%s\n' "$build_output"
    if grep -q "larger than 500 kB" <<<"$build_output"; then
      echo "Errore: Vite build ha prodotto chunk > 500 kB." >&2
      exit 1
    fi
  fi
)

echo "Tutte le verifiche completate con successo."
