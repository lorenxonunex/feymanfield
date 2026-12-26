"""Thread-safe persistent worker manager for Qwen3-VL 4B Image-to-Prompt."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional


class Qwen3VLManager:
    def __init__(
        self,
        *,
        python_bin: Path,
        worker_script: Path,
        engine_app: Path,
        ckpts_dir: Path,
        idle_timeout_s: int = 180,
    ) -> None:
        self.python_bin = Path(python_bin)
        self.worker_script = Path(worker_script)
        self.engine_app = Path(engine_app)
        self.ckpts_dir = Path(ckpts_dir)
        self.idle_timeout_s = max(45, int(idle_timeout_s))
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._device_mode: str = "idle"

    def is_available(self) -> bool:
        return (
            self.python_bin.is_file()
            and self.worker_script.is_file()
            and (self.ckpts_dir / "Qwen3-VL-4B-Instruct" / "Qwen3-VL-4B-Instruct_quanto_bf16_int8.safetensors").is_file()
            and (self.ckpts_dir / "Qwen3-VL-4B-Instruct_vision_bf16.safetensors").is_file()
        )

    def _free_vram_mb(self) -> int:
        try:
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=3,
            ).strip().splitlines()
            if out:
                return int(float(out[0].strip()))
        except Exception:
            pass
        return 0

    def _is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            alive = self._is_alive()
            return {
                "available": self.is_available(),
                "loaded": alive,
                "device": self._device_mode if alive else "idle",
                "model": "Qwen3-VL-4B-Instruct",
                "free_vram_mb": self._free_vram_mb(),
            }

    def unload(self) -> bool:
        with self._lock:
            return self._stop_locked()

    def _stop_locked(self) -> bool:
        proc = self._proc
        self._proc = None
        self._device_mode = "idle"
        if proc is None:
            return False
        if proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                    proc.stdin.flush()
                proc.wait(timeout=4)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        return True

    def _ensure_started_locked(
        self,
        *,
        gpu_busy_fn: Optional[Callable[[], bool]] = None,
        release_vram_fn: Optional[Callable[[], Any]] = None,
    ) -> None:
        if self._is_alive():
            return

        if not self.is_available():
            raise RuntimeError("No se encontraron los pesos locales de Qwen3-VL-4B-Instruct.")

        gpu_busy = False
        if callable(gpu_busy_fn):
            try:
                gpu_busy = bool(gpu_busy_fn())
            except Exception:
                gpu_busy = False

        device_arg = "cpu"
        if not gpu_busy:
            free_mb = self._free_vram_mb()
            if free_mb < 6200 and callable(release_vram_fn):
                try:
                    release_vram_fn()
                except Exception:
                    pass
                free_mb = self._free_vram_mb()
            if free_mb >= 6000:
                device_arg = "cuda"

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

        cmd = [
            str(self.python_bin),
            str(self.worker_script),
            "--daemon",
            "--idle-timeout",
            str(self.idle_timeout_s),
            "--device",
            device_arg,
            "--engine-app",
            str(self.engine_app),
            "--ckpts",
            str(self.ckpts_dir),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
            env=env,
        )
        ready_line = proc.stdout.readline() if proc.stdout else ""
        if not ready_line:
            rc = proc.poll()
            raise RuntimeError(f"Qwen3-VL worker no pudo iniciar (código {rc}).")
        try:
            ready = json.loads(ready_line)
        except Exception as exc:
            proc.kill()
            raise RuntimeError(f"Respuesta inicial inválida de Qwen3-VL: {exc}") from exc
        if not ready.get("ready"):
            proc.kill()
            raise RuntimeError(f"Qwen3-VL worker rechazó inicio: {ready}")

        self._proc = proc
        self._device_mode = device_arg

    def analyze(
        self,
        image_path: str,
        *,
        mode: str = "exact_image",
        language: str = "en",
        detail: str = "ultra",
        extra_notes: str = "",
        gpu_busy_fn: Optional[Callable[[], bool]] = None,
        release_vram_fn: Optional[Callable[[], Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            self._ensure_started_locked(gpu_busy_fn=gpu_busy_fn, release_vram_fn=release_vram_fn)
            proc = self._proc
            if proc is None or proc.stdin is None or proc.stdout is None:
                raise RuntimeError("Qwen3-VL worker no disponible.")

            payload = {
                "cmd": "describe",
                "image": str(image_path),
                "mode": mode,
                "language": language,
                "detail": detail,
                "extra_notes": extra_notes,
            }
            try:
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                resp_line = proc.stdout.readline()
            except Exception as exc:
                self._stop_locked()
                raise RuntimeError(f"Error de comunicación con Qwen3-VL: {exc}") from exc

            if not resp_line:
                self._stop_locked()
                raise RuntimeError("Qwen3-VL terminó inesperadamente durante el análisis.")

            try:
                resp = json.loads(resp_line)
            except Exception as exc:
                self._stop_locked()
                raise RuntimeError(f"Respuesta inválida de Qwen3-VL: {exc}") from exc

            if not resp.get("ok"):
                raise RuntimeError(str(resp.get("error") or "Error al analizar la imagen con Qwen3-VL."))
            return resp
