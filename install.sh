#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
cd "$ROOT_DIR"
need() { command -v "$1" >/dev/null 2>&1 || { echo "Falta $1. Revisa README.md para los requisitos del sistema." >&2; exit 1; }; }
need python3.10; need python3.12; need ffmpeg; need ffprobe; need nvidia-smi
if ! nvidia-smi >/dev/null 2>&1; then echo "No se detecta un driver NVIDIA operativo. Se requiere un driver compatible con CUDA 12.8 y 13.2." >&2; exit 1; fi
make_env() {
  local interpreter="$1" env_dir="$2" manifest="$3"
  if [[ ! -x "$env_dir/bin/python" ]]; then "$interpreter" -m venv "$env_dir"; fi
  "$env_dir/bin/python" -m pip install --upgrade pip
  "$env_dir/bin/python" -m pip install -r "$manifest"
}
ENGINE_APP="$ROOT_DIR/vendor/feyman-engine/app"
make_env python3.10 "$ENGINE_APP/env" "$ROOT_DIR/requirements.txt"
make_env python3.12 "$ROOT_DIR/mcp_server/.venv" "$ROOT_DIR/mcp_server/requirements.txt"
make_env python3.10 "$ROOT_DIR/data/omnivoice_runtime/.venv" "$ROOT_DIR/requirements/omnivoice-py310-cu128.txt"
make_env python3.10 "$ROOT_DIR/vendor/prompt-llm/.venv" "$ROOT_DIR/requirements/prompt-llm-py310.lock"
make_env python3.12 "$ROOT_DIR/vendor/rtx-vsr/.venv" "$ROOT_DIR/requirements/rtx-vsr-py312-cu132.lock"
mkdir -p "$ENGINE_APP/ckpts" "$ENGINE_APP/loras" "$ENGINE_APP/outputs" "$ENGINE_APP/uploads" "$ROOT_DIR/data" "$ROOT_DIR/logs"
printf '\nDependencias instaladas en entornos separados.\nWeb + Feyman Engine: ./start.sh\nMCP por stdio: ./mcp_server/run.sh\nMCP HTTP local: ./mcp_server/run.sh --transport streamable-http --host 127.0.0.1 --port 8792\nLos pesos no se descargan ni se incluyen. Configura rutas y credenciales en Ajustes.\n'
