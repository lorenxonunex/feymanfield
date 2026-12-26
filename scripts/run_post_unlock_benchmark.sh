#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
BENCHMARK_PY="$PROJECT_DIR/scripts/benchmark_tensor_unlock.py"
PYTHON_BIN="$PROJECT_DIR/vendor/feyman-engine/app/env/bin/python"
OUTPUT_DIR="$PROJECT_DIR/data/benchmarks"
DONE_MARKER="$OUTPUT_DIR/post-unlock-benchmark.done"
LOG_FILE="$OUTPUT_DIR/post-unlock-benchmark.log"

mkdir -p "$OUTPUT_DIR"
[[ -e "$DONE_MARKER" ]] && exit 0

# Wait for the driver and then require five consecutive cool, mostly-idle samples.
for _ in $(seq 1 120); do
  nvidia-smi >/dev/null 2>&1 && break
  sleep 1
done

idle_samples=0
for _ in $(seq 1 180); do
  read -r temperature utilization < <(
    nvidia-smi --query-gpu=temperature.gpu,utilization.gpu \
      --format=csv,noheader,nounits | sed 's/,/ /'
  )
  if [[ "$temperature" -le 55 && "$utilization" -le 10 ]]; then
    idle_samples=$((idle_samples + 1))
    [[ "$idle_samples" -ge 5 ]] && break
  else
    idle_samples=0
  fi
  sleep 1
done

{
  date --iso-8601=seconds
  cat /proc/cmdline
  "$PYTHON_BIN" "$BENCHMARK_PY"
} 2>&1 | tee "$LOG_FILE"

date --iso-8601=seconds > "$DONE_MARKER"
if [[ -n "${FEYMAN_SYSTEMD_SERVICE:-}" ]]; then
  systemctl --user enable "$FEYMAN_SYSTEMD_SERVICE" >/dev/null 2>&1 || true
fi
if [[ -n "${FEYMAN_BENCHMARK_SYSTEMD_SERVICE:-}" ]]; then
  systemctl --user disable "$FEYMAN_BENCHMARK_SYSTEMD_SERVICE" >/dev/null 2>&1 || true
fi
