#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
CKPTS="${FEYMAN_SHARED_CKPTS:-$ROOT_DIR/vendor/feyman-engine/app/ckpts}"
LORAS="${FEYMAN_ENGINE_LORAS_DIR:-$ROOT_DIR/vendor/feyman-engine/app/loras}"
if [[ -n "${FEYMAN_SHARED_CKPTS:-}" && ! -d "$CKPTS" ]]; then
  echo "La ruta FEYMAN_SHARED_CKPTS no existe: $CKPTS" >&2
  exit 1
fi
if [[ -n "${FEYMAN_ENGINE_LORAS_DIR:-}" && ! -d "$LORAS" ]]; then
  echo "La ruta FEYMAN_ENGINE_LORAS_DIR no existe: $LORAS" >&2
  exit 1
fi
mkdir -p "$CKPTS" "$LORAS"
for port in 8791 42014 42016; do
  if ss -H -ltn | awk -v suffix=":$port" '$4 ~ (suffix "$" ) {found=1} END {exit !found}'; then
    echo "El puerto $port ya está ocupado." >&2
    exit 1
  fi
done
export FEYMAN_PORT=8791
export FEYMAN_ENGINE_PORT=42014
export FEYMAN_ENGINE_PORT_GPU1=42016
export FEYMAN_HOST="${FEYMAN_HOST:-0.0.0.0}"
exec "$ROOT_DIR/start.sh" "$@"
