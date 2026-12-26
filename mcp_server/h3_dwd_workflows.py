"""MCP tools for FeymanField's local MiniMax H3 DWD workflow."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import subprocess
import tempfile
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class H3DWDWorkflowTools:
    def __init__(self, *, root: Path, data_dir: Path, outputs_dir: Path,
                 engine_urls: list[str], make_download_url: Any) -> None:
        self.root = root
        self.data_dir = data_dir
        self.outputs_dir = outputs_dir
        self.engine_urls = engine_urls
        self.make_download_url = make_download_url
        self.owner = os.getenv("FEYMAN_MCP_OWNER", "default").strip() or "default"
        self.engine_app = root / "vendor" / "feyman-engine" / "app"
        self.python = Path(os.getenv("FEYMAN_ENGINE_PYTHON", str(self.engine_app / "env" / "bin" / "python"))).expanduser()
        self.worker = root / "app" / "minimax_h3_dwd_worker.py"
        self.ckpts = Path(os.getenv("FEYMAN_SHARED_CKPTS", str(Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app" / "ckpts"))).expanduser()
        self.output_dir = outputs_dir / "h3_dwd"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.gpu_lock = threading.Lock()
        self.jobs: dict[str, dict[str, Any]] = {}
        self.processes: dict[str, subprocess.Popen] = {}
        self.idempotency: dict[str, tuple[str, str]] = {}

    def _asset_path(self, asset_id: str, media_type: str) -> Path:
        if not asset_id or len(asset_id) != 32 or any(ch not in "0123456789abcdef" for ch in asset_id):
            raise ValueError("asset_id debe ser un ID devuelto por upload_reference_asset.")
        owner_dir = (self.outputs_dir / "reference_assets" / self.owner).resolve()
        meta_path = (owner_dir / f"{asset_id}.json").resolve()
        meta_path.relative_to(owner_dir)
        if not meta_path.is_file():
            raise FileNotFoundError("No se encontró el asset de referencia.")
        item = json.loads(meta_path.read_text(encoding="utf-8"))
        if item.get("owner") != self.owner or item.get("media_type") != media_type:
            raise ValueError(f"El asset debe pertenecer a {self.owner} y ser de tipo {media_type}.")
        path = Path(str(item.get("path") or "")).resolve(strict=True)
        path.relative_to(owner_dir)
        return path

    def _local_media_path(self, path_value: str, asset_id: str, media_type: str) -> Path | None:
        if asset_id:
            path = self._asset_path(asset_id, media_type)
        else:
            if not path_value.strip():
                return None
            path = Path(path_value).expanduser().resolve(strict=True)
            allowed = [self.outputs_dir.resolve(), (self.data_dir / "uploads").resolve(),
                       (self.engine_app / "uploads").resolve()]
            if not any(path.is_relative_to(root) for root in allowed):
                raise ValueError("Usa un asset_id de upload_reference_asset o una ruta dentro de data/mcp_outputs, data/uploads o Feyman Engine uploads.")
        if not path.is_file():
            raise FileNotFoundError(f"No existe el archivo {media_type}.")
        valid = {".png", ".jpg", ".jpeg", ".webp", ".bmp"} if media_type == "image" else {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
        if path.suffix.lower() not in valid:
            raise ValueError(f"Formato {media_type} no permitido: {path.suffix}")
        return path

    @staticmethod
    def _dimensions(resolution: str, ratio: str) -> tuple[int, int]:
        presets = {
            ("480p", "16:9"): (864, 480), ("480p", "9:16"): (480, 864),
            ("480p", "1:1"): (640, 640), ("480p", "4:5"): (544, 672),
            ("580p", "16:9"): (1024, 576), ("580p", "9:16"): (576, 1024),
            ("580p", "1:1"): (768, 768), ("580p", "4:5"): (640, 800),
            ("720p", "16:9"): (1280, 704), ("720p", "9:16"): (704, 1280),
            ("720p", "1:1"): (960, 960), ("720p", "4:5"): (768, 960),
        }
        if (resolution, ratio) not in presets:
            raise ValueError("resolution debe ser 480p, 580p o 720p; aspect_ratio: 16:9, 9:16, 1:1 o 4:5.")
        return presets[(resolution, ratio)]

    def catalog_entry(self) -> dict[str, Any]:
        base = self.ckpts / "minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot.safetensors"
        adapter = self.ckpts / "pi-H3" / "pi_h3_4step_dwd_adapter" / "diffusion_pytorch_model.safetensors"
        return {
            "model_type": "minimax_h3_dwd", "name": "MiniMax H3 DWD · Pruned · 4 pasos",
            "category": "video", "family": "MiniMax H3", "is_downloaded": base.is_file() and adapter.is_file(),
            "is_t2v": True, "is_i2v": True, "supports_end_frame": True,
            "supports_audio_input": False, "returns_audio": True, "fps": 24,
            "duration_seconds": {"min": 5, "max": 15, "window_seconds": 5},
            "windowing": "automático; encadena el último fotograma de cada ventana",
        }

    def _snapshot(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            out = dict(job)
        if out.get("output_path"):
            out["download_url"] = self.make_download_url(out["output_path"])
        return out

    def get_status(self, job_id: str) -> dict[str, Any] | None:
        return self._snapshot(job_id)

    def active_jobs(self) -> list[dict[str, Any]]:
        with self.lock:
            ids = [key for key, job in self.jobs.items()
                   if job.get("status") in {"queued", "running"}]
        return [state for job_id in ids if (state := self.get_status(job_id)) is not None]

    def completed_jobs(self) -> list[dict[str, Any]]:
        with self.lock:
            ids = [key for key, job in self.jobs.items() if job.get("status") == "completed"]
        return [state for job_id in ids if (state := self.get_status(job_id)) is not None]

    def cancel(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            if job.get("status") in {"completed", "failed", "cancelled"}:
                return {"job_id": job_id, "cancelled": False, "status": job.get("status")}
            job["cancel_requested"] = True
            process = self.processes.get(job_id)
        if process is not None and process.poll() is None:
            process.terminate()
        return {"job_id": job_id, "cancelled": True, "status": "cancelling"}

    async def wait(self, job_id: str, timeout_seconds: float = 3600,
                   poll_interval: float = 2.0) -> dict[str, Any]:
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while time.monotonic() < deadline:
            state = self.get_status(job_id)
            if state is None:
                raise FileNotFoundError("No se encontró el job H3 DWD de este servidor MCP.")
            if state.get("status") in {"completed", "failed", "cancelled"}:
                return state
            await asyncio.sleep(max(0.5, float(poll_interval)))
        state = self.get_status(job_id) or {"job_id": job_id}
        state["timed_out"] = True
        return state

    async def create(self, *, prompt: str, duration_seconds: float = 10.0,
                     image_start_path: str = "", image_start_asset_id: str = "",
                     image_end_path: str = "", image_end_asset_id: str = "",
                     face_reference_path: str = "", face_reference_asset_id: str = "",
                     resolution: str = "720p", aspect_ratio: str = "16:9", steps: int = 4,
                     seed: int = -1, color_calibration: bool = True,
                     rtx_vsr_scale: str = "", dry_run: bool = False,
                     idempotency_key: str = "", wait: bool = False,
                     timeout_seconds: int = 3600, audio_guide_path: str = "",
                     gpu: int = 0) -> dict[str, Any]:
        if gpu != 0:
            raise ValueError("Este MCP está configurado solo para la GPU local 0.")
        if audio_guide_path.strip():
            raise ValueError("MiniMax H3 DWD genera su audio nativo; para lip-sync con WAV guía usa generate_video con minimax_h3_ref2va_fused_turbo.")
        text = prompt.strip()
        if not text:
            raise ValueError("prompt es obligatorio.")
        duration = float(duration_seconds)
        if not 5 <= duration <= 15:
            raise ValueError("MiniMax H3 DWD admite de 5 a 15 segundos.")
        if not 2 <= int(steps) <= 12:
            raise ValueError("steps debe estar entre 2 y 12; 4 es el valor recomendado.")
        if rtx_vsr_scale not in {"", "1.5", "2", "3"}:
            raise ValueError("rtx_vsr_scale debe ser vacío, 1.5, 2 o 3.")
        width, height = self._dimensions(resolution, aspect_ratio)
        start = self._local_media_path(image_start_path, image_start_asset_id, "image")
        end = self._local_media_path(image_end_path, image_end_asset_id, "image")
        face = self._local_media_path(face_reference_path, face_reference_asset_id, "image")
        windows = int(math.ceil(duration / 5.0))
        params = {
            "model_type": "minimax_h3_dwd", "prompt": text, "duration_seconds": duration,
            "window_seconds": 5.0, "windows": windows, "resolution": resolution,
            "dimensions": f"{width}x{height}", "aspect_ratio": aspect_ratio,
            "steps": int(steps), "seed": int(seed), "image_start": str(start) if start else "",
            "image_end": str(end) if end else "", "face_reference": str(face) if face else "",
            "color_calibration": bool(color_calibration), "rtx_vsr_scale": rtx_vsr_scale,
            "gpu": 0, "audio_output": "native H3 DWD audio",
            "external_audio_guide": False,
        }
        if dry_run:
            params["window_plan"] = [
                {"index": i + 1, "duration_seconds": 5.0,
                 "image_start": "original" if i == 0 else f"window_{i:03d}_last_frame",
                 "image_end": "provided_final_frame" if i == windows - 1 and end else ""}
                for i in range(windows)
            ]
            return {"dry_run": True, "render_started": False, "effective_parameters": params}

        fingerprint = hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        idem = idempotency_key.strip()
        with self.lock:
            if idem and idem in self.idempotency:
                old_fingerprint, old_id = self.idempotency[idem]
                if old_fingerprint != fingerprint:
                    raise ValueError("idempotency_key ya se usó con parámetros distintos.")
                existing = self._snapshot(old_id)
                if existing:
                    return existing
            job_id = "mcp_h3dwd_" + uuid.uuid4().hex
            out_path = self.output_dir / f"{job_id}.mp4"
            self.jobs[job_id] = {
                "job_id": job_id, "status": "queued", "progress": 0,
                "message": f"En cola · {windows} ventanas H3 DWD de 5 s",
                "window": 0, "total_windows": windows, "gpu": 0,
                "model_type": "minimax_h3_dwd", "output_path": "",
                "error": "", "cancel_requested": False,
                "effective_parameters": params, "created_at": time.time(),
            }
            if idem:
                self.idempotency[idem] = (fingerprint, job_id)

        thread = threading.Thread(
            target=self._run_job,
            args=(job_id, text, duration, width, height, int(steps), int(seed),
                  bool(color_calibration), start, end, face, rtx_vsr_scale, out_path),
            name=f"mcp-{job_id}", daemon=True,
        )
        thread.start()
        if wait:
            return await self.wait(job_id, timeout_seconds=timeout_seconds)
        return self._snapshot(job_id) or {"job_id": job_id, "status": "queued"}

    def _run_job(self, job_id: str, prompt: str, duration: float, width: int, height: int,
                 steps: int, seed: int, color_calibration: bool, first: Path, end: Path,
                 face: Path, rtx_scale: str, output: Path) -> None:
        work_dir = Path(tempfile.mkdtemp(prefix=f"{job_id}_", dir=self.output_dir))
        process: subprocess.Popen | None = None
        try:
            with self.gpu_lock:
                with self.lock:
                    if self.jobs[job_id].get("cancel_requested"):
                        raise RuntimeError("Generación cancelada por el usuario.")
                    self.jobs[job_id].update(status="running", progress=1, message="Liberando modelo H3 y preparando ventanas…")
                if not self.engine_urls:
                    raise RuntimeError("No hay Feyman Engine local configurado.")
                engine_url = self.engine_urls[0]
                try:
                    req = urllib.request.Request(f"{engine_url}/api/v1/jobs", method="GET")
                    with urllib.request.urlopen(req, timeout=10) as response:
                        raw = json.loads(response.read().decode("utf-8") or "{}")
                    active = raw.get("jobs") or []
                    active = [j for j in active if isinstance(j, dict) and j.get("status") in {"queued", "running", "processing", "downloading"}]
                    if active:
                        raise RuntimeError("La GPU local ya tiene un job activo; no voy a interrumpirlo. Reintenta cuando termine.")
                    req = urllib.request.Request(f"{engine_url}/api/v1/system/release-model", data=b"{}",
                        headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(req, timeout=30) as response:
                        response.read()
                except RuntimeError:
                    raise
                except Exception as exc:
                    raise RuntimeError(f"No pude preparar la GPU local sin interrumpir jobs: {exc}") from exc

                env = os.environ.copy()
                wrapper_dir = self.engine_app / "ffmpeg_wrappers"
                env["PATH"] = f"{wrapper_dir}{os.pathsep}{env.get('PATH', '')}"
                env["FFMPEG_BINARY"] = str(wrapper_dir / "ffmpeg")
                env["FFPROBE_BINARY"] = str(wrapper_dir / "ffprobe")
                env["CUDA_VISIBLE_DEVICES"] = "0"
                env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
                env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
                env["PYTHONUNBUFFERED"] = "1"
                refs_json: Path | None = None
                if face:
                    refs_json = work_dir / "h3_refs.json"
                    refs_json.write_text(json.dumps([{
                        "type": "image", "name": "Identity face reference",
                        "path": str(face), "image_intent": "identity",
                    }]), encoding="utf-8")

                def cancelled() -> bool:
                    with self.lock:
                        return bool(self.jobs[job_id].get("cancel_requested"))

                def progress(index: int, count: int, percent: int, message: str) -> None:
                    fraction = max(0, min(100, int(percent))) / 100
                    overall = min(98, 2 + int(94 * (index + fraction) / max(1, count)))
                    with self.lock:
                        self.jobs[job_id].update(status="running", progress=overall,
                            window=min(count, index + 1), total_windows=count, message=message)

                def track(active_process: subprocess.Popen | None) -> None:
                    nonlocal process
                    process = active_process
                    with self.lock:
                        if active_process is None:
                            self.processes.pop(job_id, None)
                        else:
                            self.processes[job_id] = active_process

                from app.h3_dwd_workflow import run_h3_dwd_window_sequence
                result = run_h3_dwd_window_sequence(
                    worker_python=self.python, worker_script=self.worker,
                    engine_app_dir=self.engine_app, shared_ckpts=self.ckpts,
                    job_id=job_id, gpu_id=0, prompt=prompt, output_path=output,
                    width=width, height=height, duration=duration, steps=steps,
                    seed=None if seed < 0 else seed, color_calibration=color_calibration,
                    first_frame=str(first) if first else "", last_frame=str(end) if end else "",
                    refs_json_path=refs_json, env=env, is_cancelled=cancelled,
                    on_progress=progress, on_process=track,
                )

                if rtx_scale:
                    python = Path(os.getenv("FEYMAN_RTX_VSR_PYTHON", str(self.engine_app / "env" / "bin" / "python")))
                    worker = self.root / "app" / "rtx_vsr_worker.py"
                    temp_output = output.with_name(f".{output.stem}.rtx.mp4")
                    command = [str(python), str(worker), "--input", str(output), "--output", str(temp_output),
                               "--scale", rtx_scale, "--quality", "ULTRA"]
                    up = subprocess.run(command, env=env, capture_output=True, text=True, timeout=3600)
                    if up.returncode == 0 and temp_output.is_file():
                        temp_output.replace(output)
                    else:
                        temp_output.unlink(missing_ok=True)
                        with self.lock:
                            self.jobs[job_id]["rtx_warning"] = (up.stderr or up.stdout or "RTX VSR falló")[-600:]

                with self.lock:
                    self.jobs[job_id].update(status="completed", progress=100,
                        message=f"Video listo · {result['windows']} ventanas H3 DWD de 5 s",
                        output_path=str(output.resolve()), completed_at=time.time(),
                        window=result["windows"], total_windows=result["windows"])
        except Exception as exc:
            with self.lock:
                cancelled_flag = bool(self.jobs[job_id].get("cancel_requested"))
            cancelled_flag = cancelled_flag or "cancelad" in str(exc).lower()
            with self.lock:
                self.jobs[job_id].update(status="cancelled" if cancelled_flag else "failed",
                    progress=0, message="Cancelado." if cancelled_flag else "H3 DWD falló.",
                    error="" if cancelled_flag else str(exc), completed_at=time.time())
            output.unlink(missing_ok=True)
        finally:
            if process is not None and process.poll() is None:
                try:
                    process.kill(); process.wait(timeout=5)
                except Exception:
                    pass
            with self.lock:
                self.processes.pop(job_id, None)
            for child in work_dir.iterdir():
                child.unlink(missing_ok=True)
            work_dir.rmdir()


def register_h3_dwd_tools(mcp: Any, *, root: Path, data_dir: Path,
                          outputs_dir: Path, engine_urls: list[str],
                          make_download_url: Any) -> H3DWDWorkflowTools:
    tools = H3DWDWorkflowTools(root=root, data_dir=data_dir, outputs_dir=outputs_dir,
        engine_urls=engine_urls, make_download_url=make_download_url)
    import sys
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    @mcp.tool()
    async def generate_h3_dwd_video(
        prompt: str,
        duration_seconds: float = 10.0,
        image_start_asset_id: str = "",
        image_start_path: str = "",
        image_end_asset_id: str = "",
        image_end_path: str = "",
        face_reference_asset_id: str = "",
        face_reference_path: str = "",
        resolution: str = "720p",
        aspect_ratio: str = "16:9",
        steps: int = 4,
        seed: int = -1,
        color_calibration: bool = True,
        rtx_vsr_scale: str = "",
        audio_guide_path: str = "",
        dry_run: bool = False,
        idempotency_key: str = "",
        wait: bool = False,
        timeout_seconds: int = 3600,
        gpu: int = 0,
    ) -> dict[str, Any]:
        """Crea video MiniMax H3 DWD usando el mismo worker local de FeymanField.

        Image inputs may be supplied as paths under data/mcp_outputs or as IDs
        returned by upload_reference_asset. H3 DWD emits native audio from its
        prompt; external audio guides belong to generate_video with H3 Ref2VA.
        Durations above five seconds are split into chained five-second windows.
        """
        return await tools.create(
            prompt=prompt, duration_seconds=duration_seconds,
            image_start_path=image_start_path, image_start_asset_id=image_start_asset_id,
            image_end_path=image_end_path, image_end_asset_id=image_end_asset_id,
            face_reference_path=face_reference_path,
            face_reference_asset_id=face_reference_asset_id,
            resolution=resolution, aspect_ratio=aspect_ratio, steps=steps, seed=seed,
            color_calibration=color_calibration, rtx_vsr_scale=rtx_vsr_scale,
            audio_guide_path=audio_guide_path, dry_run=dry_run,
            idempotency_key=idempotency_key, wait=wait,
            timeout_seconds=timeout_seconds, gpu=gpu,
        )

    @mcp.tool()
    def get_h3_dwd_video_status(job_id: str) -> dict[str, Any]:
        """Devuelve progreso por ventana, errores y URL autenticada del MP4 H3 DWD."""
        state = tools.get_status(job_id)
        if state is None:
            raise FileNotFoundError("No se encontró el job H3 DWD.")
        return state

    @mcp.tool()
    async def wait_for_h3_dwd_video(job_id: str, timeout_seconds: int = 3600,
                                    poll_interval: float = 2.0) -> dict[str, Any]:
        """Espera el ensamblado final de todas las ventanas y devuelve la ruta MP4."""
        return await tools.wait(job_id, timeout_seconds, poll_interval)

    @mcp.tool()
    def cancel_h3_dwd_video(job_id: str) -> dict[str, Any]:
        """Cancela el worker y la ventana H3 DWD activa."""
        result = tools.cancel(job_id)
        if result is None:
            raise FileNotFoundError("No se encontró el job H3 DWD.")
        return result

    return tools
