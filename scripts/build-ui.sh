#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
case "$(uname -m)" in arm64) task_arch=arm64 ;; x86_64) task_arch=x64 ;; *) exit 1 ;; esac
export PATH="$PWD/.tools/node-v24.11.0-darwin-$task_arch/bin:$PATH"
export npm_config_cache="$PWD/.cache/npm"
command -v node >/dev/null || { echo 'Eseguire prima bash scripts/bootstrap-macos.sh' >&2; exit 1; }
node --input-type=module -e 'const [major, minor] = process.versions.node.split(".").map(Number); if (major < 22 || (major === 22 && minor < 12)) throw Error("Node 22.12+ richiesto")'
cd frontend
npm ci --no-audit --no-fund
npm run build
