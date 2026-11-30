#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
command -v docker >/dev/null || { echo 'Installare e avviare Docker Desktop.' >&2; exit 1; }
mkdir -p .cache/langfuse
if [[ ! -f .cache/langfuse/.env ]]; then
    .venv/bin/python - <<'PY'
import os
import secrets
from pathlib import Path
directory = Path('.cache/langfuse')
values = {key: secrets.token_hex(32) for key in (
    'POSTGRES_PASSWORD', 'SALT', 'ENCRYPTION_KEY', 'CLICKHOUSE_PASSWORD',
    'REDIS_AUTH', 'MINIO_ROOT_PASSWORD', 'NEXTAUTH_SECRET', 'LANGFUSE_LOCAL_PASSWORD',
)}
values.update(LANGFUSE_PUBLIC_KEY='pk-lf-' + secrets.token_hex(16),
              LANGFUSE_SECRET_KEY='sk-lf-' + secrets.token_hex(32))
path = directory / '.env'
descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(descriptor, 'w') as output:
    output.write(''.join(f'{key}={value}\n' for key, value in values.items()))
path = directory / 'sdk.env'
descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(descriptor, 'w') as output:
    output.write('LANGFUSE_BASE_URL=http://localhost:3000\nRAG_TRACE_ENABLED=true\n')
    for key in ('LANGFUSE_PUBLIC_KEY', 'LANGFUSE_SECRET_KEY'):
        output.write(f'{key}={values[key]}\n')
print('Credenziali locali generate in .cache/langfuse/.env; nessuna chiave OpenRouter copiata.')
PY
fi
case "${1:-up}" in
    up) docker compose --env-file .cache/langfuse/.env -f infra/langfuse/compose.yml up -d ;;
    stop) docker compose --env-file .cache/langfuse/.env -f infra/langfuse/compose.yml stop ;;
    status) docker compose --env-file .cache/langfuse/.env -f infra/langfuse/compose.yml ps ;;
    logs) docker compose --env-file .cache/langfuse/.env -f infra/langfuse/compose.yml logs --tail=80 ;;
    *) echo 'Uso: bash scripts/langfuse-local.sh [up|stop|status|logs]' >&2; exit 1 ;;
esac
