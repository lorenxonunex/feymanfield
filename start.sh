#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

if [[ "${1:-}" == "--video-vault-only" ]]; then
  VIDEO_VAULT_APP="${FEYMAN_VIDEO_VAULT_APP:-$ROOT_DIR/apps/video-vault/app.py}"
  if [[ ! -f "$VIDEO_VAULT_APP" ]]; then
    echo "No encuentro Video Vault: $VIDEO_VAULT_APP" >&2
    exit 1
  fi
  export PYTHONDONTWRITEBYTECODE=1
  exec /usr/bin/python3 "$VIDEO_VAULT_APP"
fi

if [[ "${1:-}" == "--stop" ]]; then
  mapfile -t PROCESS_ROWS < <(ps -eo pid=,ppid=,args=)
  declare -A TARGETS=()
  declare -A PROTECTED=()
  ancestor="$$"
  while [[ "$ancestor" -gt 1 ]]; do
    PROTECTED["$ancestor"]=1
    ancestor="$(ps -o ppid= -p "$ancestor" 2>/dev/null | tr -d ' ' || echo 1)"
    [[ -n "$ancestor" ]] || break
  done
  ROOT_ALIASES=("$ROOT_DIR")

  for row in "${PROCESS_ROWS[@]}"; do
    read -r pid ppid args <<<"$row"
    matched=0
    for root_alias in "${ROOT_ALIASES[@]}"; do
      if [[ "$args" == *"$root_alias/start.sh"* \
         || "$args" == *"$root_alias/app/main.py"* \
         || "$args" == *"$root_alias/vendor/feyman-engine/app/feyman_engine.py"* \
         || "$args" == *"$root_alias/scripts/recover_current_multishorts.py"* ]]; then
        matched=1
        break
      fi
    done
    if [[ "$matched" -eq 1 && "$pid" != "$$" && -z "${PROTECTED[$pid]:-}" ]]; then
      TARGETS["$pid"]=1
    fi
  done

  changed=1
  while [[ "$changed" -eq 1 ]]; do
    changed=0
    for row in "${PROCESS_ROWS[@]}"; do
      read -r pid ppid args <<<"$row"
      if [[ -n "${TARGETS[$ppid]:-}" && -z "${TARGETS[$pid]:-}" && "$pid" != "$$" ]]; then
        TARGETS["$pid"]=1
        changed=1
      fi
    done
  done

  if [[ "${#TARGETS[@]}" -eq 0 ]]; then
    echo "FeymanField ya estaba detenido."
    exit 0
  fi

  mapfile -t PIDS < <(printf '%s\n' "${!TARGETS[@]}" | sort -rn)
  echo "Deteniendo FeymanField (${#PIDS[@]} procesos)..."
  kill -TERM "${PIDS[@]}" 2>/dev/null || true
  for _ in $(seq 1 10); do
    alive=()
    for pid in "${PIDS[@]}"; do
      kill -0 "$pid" 2>/dev/null && alive+=("$pid")
    done
    [[ "${#alive[@]}" -eq 0 ]] && break
    sleep 1
  done
  if [[ "${#alive[@]}" -gt 0 ]]; then
    kill -KILL "${alive[@]}" 2>/dev/null || true
  fi
  echo "FeymanField detenido."
  exit 0
fi

ENGINE_APP="$ROOT_DIR/vendor/feyman-engine/app"
PYTHON_ENV="$ENGINE_APP/env/bin/python"
SHARED_CKPTS="${FEYMAN_SHARED_CKPTS:-$ENGINE_APP/ckpts}"
SHARED_LORAS="${FEYMAN_ENGINE_LORAS_DIR:-$ENGINE_APP/loras}"
FFMPEG_BIN_DIR="$ENGINE_APP/ffmpeg_bins"
FFMPEG_WRAPPER_DIR="$ENGINE_APP/ffmpeg_wrappers"
ENGINE_PORT="${FEYMAN_ENGINE_PORT:-42014}"
FEYMAN_PORT="${FEYMAN_PORT:-8791}"

if [[ ! -x "$PYTHON_ENV" ]]; then
  echo "No encuentro el entorno Python del motor Feyman: $PYTHON_ENV" >&2
  exit 1
fi
SETTINGS_FILE="${FEYMAN_SETTINGS_FILE:-$ROOT_DIR/settings/settings.local.json}"
setting_value() {
  local section="$1" key="$2"
  [[ -f "$SETTINGS_FILE" ]] || return 0
  "$PYTHON_ENV" -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); print(((d.get(sys.argv[2]) or {}).get(sys.argv[3]) or ""))' "$SETTINGS_FILE" "$section" "$key" 2>/dev/null || true
}
if [[ -z "${FEYMAN_SHARED_CKPTS:-}" ]]; then
  configured="$(setting_value paths checkpoints_dir)"
  [[ -z "$configured" ]] || SHARED_CKPTS="$configured"
fi
if [[ -z "${FEYMAN_ENGINE_LORAS_DIR:-}" ]]; then
  configured="$(setting_value paths loras_dir)"
  [[ -z "$configured" ]] || SHARED_LORAS="$configured"
fi
if [[ -n "${FEYMAN_SHARED_CKPTS:-}" && ! -d "$SHARED_CKPTS" ]]; then
  echo "La ruta FEYMAN_SHARED_CKPTS no existe: $SHARED_CKPTS" >&2
  exit 1
fi
if [[ -n "${FEYMAN_ENGINE_LORAS_DIR:-}" && ! -d "$SHARED_LORAS" ]]; then
  echo "La ruta FEYMAN_ENGINE_LORAS_DIR no existe: $SHARED_LORAS" >&2
  exit 1
fi
mkdir -p "$SHARED_CKPTS" "$SHARED_LORAS" "$ROOT_DIR/data" "$ROOT_DIR/logs" "$ENGINE_APP/outputs" "$ENGINE_APP/uploads"
for pair in "$SHARED_CKPTS:$ENGINE_APP/ckpts" "$SHARED_LORAS:$ENGINE_APP/loras"; do
  target="${pair%%:*}"; link="${pair#*:}"
  if [[ "$target" != "$link" ]]; then
    if [[ -e "$link" && ! -L "$link" ]]; then
      echo "La ruta del motor ya existe y no es un enlace: $link" >&2
      exit 1
    fi
    ln -sfn "$target" "$link"
  fi
done

export SERVER_NAME="127.0.0.1"
export PINOKIO_SHARE_LOCAL="false"
export FEYMAN_HEADLESS="${FEYMAN_HEADLESS:-1}"
export FEYMAN_ENABLE_REACT_UI="${FEYMAN_ENABLE_REACT_UI:-0}"
export CUDA_DEVICE_ORDER="PCI_BUS_ID"
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"
export TORCH_CUDNN_V8_API_ENABLED="1"
if [[ -x "$FFMPEG_BIN_DIR/ffmpeg" && -x "$FFMPEG_BIN_DIR/ffprobe" ]]; then
  export PATH="$FFMPEG_WRAPPER_DIR:$PATH"
  export FFMPEG_BINARY="$FFMPEG_WRAPPER_DIR/ffmpeg"
  export FFPROBE_BINARY="$FFMPEG_WRAPPER_DIR/ffprobe"
else
  SYSTEM_FFMPEG="$(command -v ffmpeg || true)"
  SYSTEM_FFPROBE="$(command -v ffprobe || true)"
  if [[ -z "$SYSTEM_FFMPEG" || -z "$SYSTEM_FFPROBE" ]]; then
    echo "Instala ffmpeg y ffprobe del sistema o coloca sus binarios en $FFMPEG_BIN_DIR." >&2
    exit 1
  fi
  export FFMPEG_BINARY="$SYSTEM_FFMPEG"
  export FFPROBE_BINARY="$SYSTEM_FFPROBE"
fi

DETECTED_GPUS="$(nvidia-smi -L 2>/dev/null | grep -c '^GPU ' || echo 1)"
[[ "$DETECTED_GPUS" =~ ^[0-9]+$ ]] || DETECTED_GPUS=1
ENGINE_PORT_GPU1="${FEYMAN_ENGINE_PORT_GPU1:-42016}"
ENGINE_PIDS=()

echo "Iniciando motor local Feyman GPU 0 en :$ENGINE_PORT (GPUs detectadas: $DETECTED_GPUS)"
export PYTHONFAULTHANDLER=1
if ! "$PYTHON_ENV" -c "import mmap, torch" >/dev/null 2>&1; then
  echo "ERROR: Pre-flight check de Python/PyTorch falló en $PYTHON_ENV" >&2
  exit 1
fi

WATCHDOG_LOG="$ROOT_DIR/logs/feyman-engine-watchdog.log"
STOP_FILE="$ROOT_DIR/logs/.engine-stop.$$"
WEB_PID_FILE="$ROOT_DIR/logs/.web.$$.pid"
rm -f "$STOP_FILE" "$WEB_PID_FILE"

supervise_engine() {
  local gpu_id="$1"
  local port="$2"
  local log_file="$3"
  local pid_file="$4"
  local crash_times=()

  while [[ ! -f "$STOP_FILE" ]]; do
    (
      cd "$ENGINE_APP"
      CUDA_VISIBLE_DEVICES="$gpu_id" SERVER_PORT="$port" "$PYTHON_ENV" "$ENGINE_APP/feyman_engine.py"
    ) >"$log_file" 2>&1 &
    local child_pid=$!
    echo "$child_pid" >"$pid_file"
    local rc=0
    wait "$child_pid" || rc=$?
    rm -f "$pid_file"
    [[ -f "$STOP_FILE" ]] && break

    local ts
    ts="$(date '+%Y-%m-%d %H:%M:%S')"
    local crash_copy="$ROOT_DIR/logs/feyman-engine-gpu${gpu_id}-crash-$(date '+%Y%m%d-%H%M%S').log"
    cp -f "$log_file" "$crash_copy" 2>/dev/null || true
    ls -1t "$ROOT_DIR/logs/feyman-engine-gpu${gpu_id}-crash-"*.log 2>/dev/null | tail -n +6 | xargs -r rm -f
    echo "[$ts] GPU $gpu_id (:$port) terminó inesperadamente (exit=$rc). Log guardado en $crash_copy" >>"$WATCHDOG_LOG"

    local now_s
    now_s="$(date +%s)"
    local recent=()
    for t in "${crash_times[@]}"; do
      if (( now_s - t < 300 )); then
        recent+=("$t")
      fi
    done
    recent+=("$now_s")
    crash_times=("${recent[@]}")
    if (( ${#crash_times[@]} >= 5 )); then
      echo "[$ts] GPU $gpu_id superó 5 reinicios en 5 min; deteniendo supervisor para reinicio systemd." >>"$WATCHDOG_LOG"
      if [[ "$gpu_id" == "0" && -f "$WEB_PID_FILE" ]]; then
        local wpid
        wpid="$(cat "$WEB_PID_FILE" 2>/dev/null || true)"
        [[ -n "$wpid" ]] && kill "$wpid" 2>/dev/null || true
      fi
      break
    fi

    echo "[$ts] Reiniciando motor GPU $gpu_id (:$port) en 3 s..." >>"$WATCHDOG_LOG"
    sleep 3
  done
}

ENGINE_PID_FILES=()
declare -A GPU_SUP_PIDS=()
declare -A GPU_PORTS=()

ENGINE_PID_FILE="$ROOT_DIR/logs/.engine-gpu0.$$.pid"
ENGINE_PID_FILES+=("$ENGINE_PID_FILE")
GPU_PORTS[0]="$ENGINE_PORT"
supervise_engine "0" "$ENGINE_PORT" "$ROOT_DIR/logs/feyman-engine.log" "$ENGINE_PID_FILE" &
ENGINE_SUP_PID=$!
GPU_SUP_PIDS[0]="$ENGINE_SUP_PID"
ENGINE_PIDS+=("$ENGINE_SUP_PID")

if [[ "$DETECTED_GPUS" -ge 2 ]]; then
  for gpu_idx in $(seq 1 $((DETECTED_GPUS - 1))); do
    gport=$((ENGINE_PORT_GPU1 + gpu_idx - 1))
    gpid_file="$ROOT_DIR/logs/.engine-gpu${gpu_idx}.$$.pid"
    glog="$ROOT_DIR/logs/feyman-engine-gpu${gpu_idx}.log"
    ENGINE_PID_FILES+=("$gpid_file")
    GPU_PORTS[$gpu_idx]="$gport"
    echo "Iniciando motor local Feyman GPU $gpu_idx en :$gport"
    supervise_engine "$gpu_idx" "$gport" "$glog" "$gpid_file" &
    gsup=$!
    GPU_SUP_PIDS[$gpu_idx]="$gsup"
    ENGINE_PIDS+=("$gsup")
  done
fi

cleanup() {
  echo "Deteniendo el motor local Feyman..."
  touch "$STOP_FILE"
  for pf in "${ENGINE_PID_FILES[@]}" "$WEB_PID_FILE"; do
    if [[ -f "$pf" ]]; then
      local cpid
      cpid="$(cat "$pf" 2>/dev/null || true)"
      [[ -n "$cpid" ]] && kill "$cpid" 2>/dev/null || true
      rm -f "$pf"
    fi
  done
  for pid in "${ENGINE_PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  done
  rm -f "$STOP_FILE"
}
trap cleanup EXIT INT TERM

echo "Esperando el motor local Feyman GPU 0..."
ready=0
for _ in $(seq 1 120); do
  if curl -fsS --max-time 2 "http://127.0.0.1:$ENGINE_PORT/api/v1/models" >/dev/null 2>&1; then
    ready=1
    break
  fi
  if ! kill -0 "$ENGINE_SUP_PID" 2>/dev/null; then
    echo "El motor local terminó antes de iniciar. Últimas líneas:"
    tail -40 "$ROOT_DIR/logs/feyman-engine.log" || true
    exit 1
  fi
  sleep 1
done

if [ "$ready" -ne 1 ]; then
  echo "Timeout esperando el motor Feyman en :$ENGINE_PORT"
  tail -40 "$ROOT_DIR/logs/feyman-engine.log" || true
  exit 1
fi

GPU_IDS_VAL="0"
GPU_URLS_VAL="0=http://127.0.0.1:$ENGINE_PORT"
if [[ "$DETECTED_GPUS" -ge 2 ]]; then
  for gpu_idx in $(seq 1 $((DETECTED_GPUS - 1))); do
    gport="${GPU_PORTS[$gpu_idx]}"
    gsup="${GPU_SUP_PIDS[$gpu_idx]}"
    echo "Esperando motor Feyman GPU $gpu_idx en :$gport..."
    gready=0
    for _ in $(seq 1 90); do
      if curl -fsS --max-time 2 "http://127.0.0.1:$gport/api/v1/models" >/dev/null 2>&1; then
        gready=1
        break
      fi
      if ! kill -0 "$gsup" 2>/dev/null; then
        echo "Aviso: el motor Feyman GPU $gpu_idx no pudo iniciar; continuando sin ella."
        break
      fi
      sleep 1
    done
    if [ "$gready" -eq 1 ]; then
      GPU_IDS_VAL="${GPU_IDS_VAL},${gpu_idx}"
      GPU_URLS_VAL="${GPU_URLS_VAL},${gpu_idx}=http://127.0.0.1:${gport}"
      echo "Motor Feyman GPU $gpu_idx listo en :$gport"
    fi
  done
fi

# Optional engines on other LAN workers. Format: "2=http://host:port,3=http://host:port".
# Only expose a GPU to FeymanField after its engine responds successfully.
REMOTE_GPU_ENGINE_URLS="${FEYMAN_REMOTE_GPU_ENGINE_URLS:-}"
if [[ -n "$REMOTE_GPU_ENGINE_URLS" ]]; then
  IFS=',' read -r -a REMOTE_GPU_ENTRIES <<< "$REMOTE_GPU_ENGINE_URLS"
  for entry in "${REMOTE_GPU_ENTRIES[@]}"; do
    [[ "$entry" == *=* ]] || continue
    gpu_idx="${entry%%=*}"
    engine_url="${entry#*=}"
    [[ "$gpu_idx" =~ ^[0-9]+$ && -n "$engine_url" ]] || continue
    if [[ -n "${GPU_URLS_VAL}" ]] && [[ ",${GPU_IDS_VAL}," == *",${gpu_idx},"* ]]; then
      echo "Aviso: GPU remota $gpu_idx omitida porque el ID ya está ocupado."
      continue
    fi
    GPU_IDS_VAL="${GPU_IDS_VAL},${gpu_idx}"
    GPU_URLS_VAL="${GPU_URLS_VAL},${gpu_idx}=${engine_url%/}"
    if curl -fsS --max-time 3 "${engine_url%/}/api/v1/system-stats" >/dev/null 2>&1; then
      echo "Motor Feyman GPU remota $gpu_idx listo en ${engine_url%/}"
    else
      echo "Motor Feyman GPU remota $gpu_idx configurado; aparecerá disponible cuando responda."
    fi
  done
fi

export FEYMAN_GPU_IDS="$GPU_IDS_VAL"
export FEYMAN_GPU_ENGINE_URLS="$GPU_URLS_VAL"
export FEYMAN_ENGINE_URL="http://127.0.0.1:$ENGINE_PORT"
export FEYMAN_ENGINE_APP="$ENGINE_APP"
export FEYMAN_SHARED_CKPTS="$SHARED_CKPTS"
export FEYMAN_ENGINE_LORAS_DIR="$SHARED_LORAS"
export FEYMAN_ENGINE_SITE_PACKAGES="$ENGINE_APP/env/lib/python3.10/site-packages"
export FEYMANFIELD_SFX_MODEL_DIR="$SHARED_CKPTS"
export AURORA_DATA_DIR="$ROOT_DIR/data"
export AURORA_MODELS_DIR="$SHARED_CKPTS"
export AURORA_HOST="${FEYMAN_HOST:-0.0.0.0}"
export AURORA_PORT="$FEYMAN_PORT"

echo "FeymanField standalone escuchando en http://127.0.0.1:$FEYMAN_PORT"
"$PYTHON_ENV" "$ROOT_DIR/app/main.py" --host "$AURORA_HOST" --port "$FEYMAN_PORT" &
WEB_PID=$!
echo "$WEB_PID" >"$WEB_PID_FILE"
wait "$WEB_PID"
