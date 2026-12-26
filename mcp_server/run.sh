#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd -P)"

export FEYMAN_ROOT="${FEYMAN_ROOT:-$ROOT_DIR}"
export FEYMAN_ENGINE_PORT="${FEYMAN_ENGINE_PORT:-42014}"
export FEYMAN_ENGINE_PORT_GPU1="${FEYMAN_ENGINE_PORT_GPU1:-42016}"
export FEYMAN_WEB_URL="${FEYMAN_WEB_URL:-http://127.0.0.1:8791}"
if [[ -z "${FEYMAN_ENGINE_URLS:-}" && -z "${FEYMAN_GPU_ENGINE_URLS:-}" ]]; then
  GPU_COUNT="$(nvidia-smi -L 2>/dev/null | grep -c '^GPU ' || echo 1)"
  if [[ "$GPU_COUNT" -ge 2 ]]; then
    export FEYMAN_ENGINE_URLS="http://127.0.0.1:42014,http://127.0.0.1:42016"
  else
    export FEYMAN_ENGINE_URLS="http://127.0.0.1:42014"
  fi
fi

exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/server.py" "$@"
