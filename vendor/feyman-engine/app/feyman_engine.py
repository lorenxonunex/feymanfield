"""FeymanField Native Engine — WanGP + MMGP Headless Server.

100% independent local generation engine built directly on top of WanGP (wgp.py),
MMGP (mmgp/) and WanGP's postprocessing modules. No Maestro server, no Gradio UI,
no React UI, no Pinokio/Tailscale/WebPush bloat.

Environment variables:
    SERVER_NAME - Host to bind (default: 127.0.0.1)
    SERVER_PORT - Port to bind (default: 42014)
"""

from __future__ import annotations

import gc
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any

import psutil
import torch
import uvicorn
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

# --- Bootstrap WanGP + MMGP before importing wgp ---
APP_DIR = Path(__file__).resolve().parent
os.chdir(APP_DIR)
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from shared.cuda_memory import apply_startup_settings
from shared.utils.media_tools import resolve_media_tool

CONFIG_PATH = APP_DIR / "wgp_config.json"
OUTPUTS_DIR = APP_DIR / "outputs"
UPLOADS_DIR = APP_DIR / "uploads"
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

apply_startup_settings(sys.argv, str(CONFIG_PATH))

# Prepare clean argv for WanGP
_CLI_ARGS = ["--multiple-images"]
if "--compile" in sys.argv[1:]:
    _CLI_ARGS.append("--compile")

from shared.api import ProgressUpdate, WanGPSession  # noqa: E402

app = FastAPI(title="FeymanField Native Engine (Feyman Core + Feyman VRAM)", version="1.0.0")

# --- Runtime state ---
_SESSION_LOCK = threading.RLock()
_SESSION: WanGPSession | None = None
_WGP: Any = None

_JOBS_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_QUEUE: queue.Queue[str] = queue.Queue()
_ACTIVE_JOB_ID: str | None = None
_ENGINE_EXEC_LOCK = threading.Lock()

_DOWNLOADS_LOCK = threading.RLock()
_DOWNLOADS: dict[str, dict[str, Any]] = {}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv"}
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ffmpeg_bin() -> str:
    return resolve_media_tool("ffmpeg", str(APP_DIR)) or shutil.which("ffmpeg") or "ffmpeg"


def _ffprobe_bin() -> str:
    return resolve_media_tool("ffprobe", str(APP_DIR)) or shutil.which("ffprobe") or "ffprobe"


def _ensure_engine() -> tuple[WanGPSession, Any]:
    global _SESSION, _WGP
    with _SESSION_LOCK:
        if _SESSION is not None and _WGP is not None:
            return _SESSION, _WGP
        session = WanGPSession(
            root=APP_DIR,
            config_path=CONFIG_PATH,
            output_dir=OUTPUTS_DIR,
            cli_args=_CLI_ARGS,
            console_output=True,
        ).ensure_ready()
        runtime = session._ensure_runtime()
        _SESSION = session
        _WGP = runtime.module
        return _SESSION, _WGP


def _resolve_media_path(raw: str | None) -> str | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    p = Path(text)
    if p.is_file():
        return str(p.resolve())
    for base in (UPLOADS_DIR, OUTPUTS_DIR, APP_DIR):
        cand = base / p.name
        if cand.is_file():
            return str(cand.resolve())
        cand2 = base / text.lstrip("/")
        if cand2.is_file():
            return str(cand2.resolve())
    return text


def _is_model_downloaded(wgp_mod: Any, model_type: str) -> bool:
    try:
        from shared.utils import files_locator as fl

        urls = wgp_mod.get_model_recursive_prop(model_type, "URLs", return_list=True) or []
        if not urls:
            return False
        for entry in urls:
            if isinstance(entry, str) and entry.strip():
                fname = fl.get_download_location(entry) if hasattr(fl, "get_download_location") else Path(entry).name
                if fl.locate_file(fname, error_if_none=False):
                    return True
                if fl.locate_file(Path(entry).name, error_if_none=False):
                    return True
        return False
    except Exception:
        return False


def _build_model_entry(wgp_mod: Any, model_type: str) -> dict[str, Any]:
    mdef = wgp_mod.get_model_def(model_type) or {}
    model_meta = mdef.get("model", {}) if isinstance(mdef.get("model"), dict) else {}
    family = str(wgp_mod.get_model_family(model_type) or "unknown")
    name = str(model_meta.get("name") or mdef.get("name") or model_type)
    description = str(model_meta.get("description") or mdef.get("description") or "")
    is_i2v = bool(wgp_mod.test_class_i2v(model_type))
    is_t2v = bool(wgp_mod.test_class_t2v(model_type))
    image_outputs = bool(mdef.get("image_outputs") or mdef.get("is_image_model"))
    audio_only = bool(mdef.get("audio_only") or family.lower() in {"tts", "audio"})
    supports_ref = bool(
        mdef.get("image_refs_relative_size")
        or mdef.get("omni_reference")
        or mdef.get("supports_ref_images")
        or model_meta.get("supports_ref_images")
        or model_meta.get("image_edit")
        or (image_outputs and "I" in str(mdef.get("video_prompt_type") or ""))
        or "edit" in model_type.lower()
        or "ref" in model_type.lower()
    )
    supports_end = bool(mdef.get("end_frame") or mdef.get("supports_end_frame") or is_i2v)
    supports_audio = bool(
        mdef.get("audio_prompt_type")
        or mdef.get("supports_audio_input")
        or mdef.get("audio_guide")
        or family.lower() in {"ltxv", "ltx2", "ltx25", "minimax_h3", "ovi"}
    )
    return {
        "model_type": model_type,
        "name": name,
        "family": family,
        "description": description,
        "is_downloaded": _is_model_downloaded(wgp_mod, model_type),
        "is_i2v": is_i2v,
        "is_t2v": is_t2v,
        "is_image": image_outputs,
        "is_audio": audio_only,
        "supports_image_edit": bool(mdef.get("image_edit") or model_meta.get("image_edit") or "edit" in model_type.lower() or supports_ref),
        "supports_image_inpaint": bool(mdef.get("inpaint") or "inpaint" in model_type.lower()),
        "supports_image_outpaint": bool(mdef.get("outpaint") or "outpaint" in model_type.lower()),
        "supports_ref_images": supports_ref,
        "supports_end_frame": supports_end,
        "supports_audio_input": supports_audio,
        "omni_reference": bool(mdef.get("omni_reference")),
        "director": mdef.get("director") if isinstance(mdef.get("director"), dict) else {},
    }


def _create_job(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    job_id = uuid.uuid4().hex
    job = {
        "job_id": job_id,
        "kind": kind,
        "status": "queued",
        "progress": 0,
        "phase": "queued",
        "message": "En cola de Feyman Engine…",
        "model_type": payload.get("model_type") or "",
        "payload": payload,
        "output_files": [],
        "error": None,
        "cancel_requested": False,
        "created_at": _now_iso(),
        "completed_at": None,
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
    _JOB_QUEUE.put(job_id)
    return job


def _update_job(job_id: str, **fields: Any) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(fields)


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "job_id": job["job_id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "phase": job["phase"],
        "message": job["message"],
        "model_type": job.get("model_type") or "",
        "output_files": list(job.get("output_files") or []),
        "error": job.get("error"),
        "created_at": job.get("created_at"),
        "completed_at": job.get("completed_at"),
    }


def _prepare_wgp_settings(wgp_mod: Any, payload: dict[str, Any]) -> dict[str, Any]:
    model_type = str(payload.get("model_type") or "").strip()
    if not model_type:
        raise ValueError("Falta model_type en la solicitud de generación.")
    defaults = dict(wgp_mod.get_default_settings(model_type) or {})
    settings = dict(defaults)
    settings["model_type"] = model_type

    # Direct passthrough of known WanGP fields
    for key, value in payload.items():
        if value is None or key in {"job_id", "progress_id"}:
            continue
        if key in {"image_start", "image_end", "video_source", "audio_guide", "audio_guide2", "audio_source", "video_guide", "image_mask"}:
            resolved = _resolve_media_path(value)
            if resolved:
                settings[key] = resolved
        elif key == "image_refs" and isinstance(value, list):
            resolved_refs = [r for r in (_resolve_media_path(item) for item in value) if r]
            if resolved_refs:
                settings["image_refs"] = resolved_refs
        elif key == "activated_loras" and isinstance(value, list):
            settings["activated_loras"] = [str(x) for x in value if str(x).strip()]
        else:
            settings[key] = value

    # Normalize seed
    if "seed" in settings and settings["seed"] is not None:
        try:
            settings["seed"] = int(settings["seed"])
        except Exception:
            settings["seed"] = -1

    return settings


def _run_wangp_generation(job_id: str, settings: dict[str, Any]) -> list[str]:
    session, wgp_mod = _ensure_engine()
    precision = str(settings.pop("precision", "auto") or "auto").strip().lower()
    if precision in {"int8", "fp8", "bf16", "fp16"}:
        target_quant = "bf16" if precision in {"bf16", "fp16"} else precision
        target_dtype = precision if precision in {"bf16", "fp16"} else "auto"
        prev_quant = wgp_mod.server_config.get("transformer_quantization", "int8")
        prev_dtype = wgp_mod.server_config.get("transformer_dtype_policy", "auto")
        if prev_quant != target_quant or prev_dtype != target_dtype:
            wgp_mod.server_config["transformer_quantization"] = target_quant
            wgp_mod.server_config["transformer_dtype_policy"] = target_dtype
            if hasattr(wgp_mod, "release_model"):
                try:
                    wgp_mod.release_model()
                except Exception:
                    pass
    _update_job(job_id, status="running", phase="loading_model", progress=5, message="Cargando modelo con Feyman Core + Feyman VRAM…")

    session_job = session.submit_task(settings)
    while True:
        with _JOBS_LOCK:
            cancel_req = bool((_JOBS.get(job_id) or {}).get("cancel_requested"))
        if cancel_req and not session_job.cancel_requested:
            session_job.cancel()
        event = session_job.events.get(timeout=0.5)
        if event is None:
            if session_job.events.closed or session_job.done:
                break
            continue
        if event.kind == "progress" and isinstance(event.data, ProgressUpdate):
            p = event.data
            _update_job(
                job_id,
                phase=p.phase or "inference",
                progress=max(1, min(99, int(p.progress))),
                message=p.status or p.phase or "Generando con Feyman Engine…",
            )

    result = session_job.result()
    with _JOBS_LOCK:
        cancel_req = bool((_JOBS.get(job_id) or {}).get("cancel_requested"))
    if cancel_req:
        raise InterruptedError("Generación cancelada por el usuario.")
    if not result.success:
        err_msg = "; ".join(str(e) for e in result.errors) if result.errors else "Feyman Engine terminó sin generar salida."
        raise RuntimeError(err_msg)

    outputs: list[str] = []
    for raw_path in result.generated_files:
        p = Path(str(raw_path))
        if p.is_file():
            # Ensure file is inside OUTPUTS_DIR so /api/v1/file/<name> can serve it
            if p.resolve().parent != OUTPUTS_DIR.resolve():
                dest = OUTPUTS_DIR / p.name
                if dest.exists():
                    dest = OUTPUTS_DIR / f"{job_id[:8]}_{p.name}"
                shutil.copy2(p, dest)
                outputs.append(dest.name)
            else:
                outputs.append(p.name)
    if not outputs:
        raise RuntimeError("Feyman Engine finalizó sin devolver archivos de salida.")
    return outputs


def _run_film_grain(job_id: str, payload: dict[str, Any]) -> list[str]:
    import cv2
    import numpy as np
    from postprocessing.film_grain import add_film_grain

    video_path = _resolve_media_path(payload.get("video_path"))
    if not video_path or not Path(video_path).is_file():
        raise FileNotFoundError(f"Video no encontrado: {payload.get('video_path')}")
    intensity = float(payload.get("intensity", 0.08))
    saturation = float(payload.get("saturation", 0.5))

    _update_job(job_id, status="running", phase="processing", progress=10, message="Aplicando Film Grain en GPU…")
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    frames = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    cap.release()
    if not frames:
        raise RuntimeError("No se pudieron leer fotogramas del video.")

    arr = np.stack(frames, axis=0)  # [T, H, W, C]
    tensor = torch.from_numpy(arr).permute(3, 0, 1, 2).contiguous()  # [C, T, H, W] uint8
    _update_job(job_id, progress=45, message="Procesando grano cinematográfico…")
    out_tensor = add_film_grain(tensor, grain_intensity=intensity, saturation=saturation)
    out_arr = out_tensor.permute(1, 2, 3, 0).cpu().numpy()

    tmp_vid = OUTPUTS_DIR / f"{job_id[:8]}_grain_noaudio.mp4"
    final_vid = OUTPUTS_DIR / f"{job_id[:8]}_film_grain.mp4"
    writer = cv2.VideoWriter(str(tmp_vid), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    for frame in out_arr:
        writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
    writer.release()

    _update_job(job_id, progress=85, message="Codificando H.264 y conservando audio…")
    cmd = [
        _ffmpeg_bin(), "-y",
        "-i", str(tmp_vid),
        "-i", str(video_path),
        "-map", "0:v:0", "-map", "1:a?",
        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-shortest",
        str(final_vid),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tmp_vid.unlink(missing_ok=True)
    return [final_vid.name]


def _run_upscale(job_id: str, payload: dict[str, Any]) -> list[str]:
    from PIL import Image

    media_path = _resolve_media_path(payload.get("media_path"))
    if not media_path or not Path(media_path).is_file():
        raise FileNotFoundError(f"Archivo no encontrado para escalado: {payload.get('media_path')}")
    media_type = str(payload.get("media_type") or "image").lower()
    scale = int(payload.get("scale", 2) or 2)
    scale = max(2, min(4, scale))

    _update_job(job_id, status="running", phase="upscaling", progress=20, message="Escalando archivo en Feyman Engine…")
    src = Path(media_path)
    if media_type == "image" or src.suffix.lower() in IMAGE_EXTS:
        with Image.open(src) as img:
            new_size = (img.width * scale, img.height * scale)
            upscaled = img.resize(new_size, Image.Resampling.LANCZOS)
            out_path = OUTPUTS_DIR / f"{job_id[:8]}_upscaled.png"
            upscaled.save(out_path, format="PNG")
        return [out_path.name]

    out_path = OUTPUTS_DIR / f"{job_id[:8]}_upscaled.mp4"
    cmd = [
        _ffmpeg_bin(), "-y",
        "-i", str(src),
        "-vf", f"scale=iw*{scale}:ih*{scale}:flags=lanczos",
        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "copy",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return [out_path.name]


def _run_revoice(job_id: str, payload: dict[str, Any]) -> list[str]:
    """Run SeedVC voice conversion using WanGP's bundled postprocessing/seedvc."""
    video_path = _resolve_media_path(payload.get("video_path"))
    refs = payload.get("voice_ref_paths") or []
    ref_path = _resolve_media_path(refs[0] if refs else None)
    if not video_path or not Path(video_path).is_file():
        raise FileNotFoundError(f"Video no encontrado: {payload.get('video_path')}")
    if not ref_path or not Path(ref_path).is_file():
        raise FileNotFoundError("Falta audio de referencia de voz para SeedVC.")

    _update_job(job_id, status="running", phase="revoice", progress=15, message="Ejecutando SeedVC en Feyman Engine…")
    src_audio = OUTPUTS_DIR / f"{job_id[:8]}_src.wav"
    out_audio = OUTPUTS_DIR / f"{job_id[:8]}_revoiced.wav"
    out_video = OUTPUTS_DIR / f"{job_id[:8]}_revoiced.mp4"

    subprocess.run(
        [_ffmpeg_bin(), "-y", "-i", str(video_path), "-vn", "-acodec", "pcm_s16le", "-ar", "22050", "-ac", "1", str(src_audio)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

    from postprocessing.voice_clone import clone_voice_audio  # type: ignore

    _update_job(job_id, progress=45, message="Convirtiendo voz con SeedVC…")
    clone_voice_audio(
        source_audio=str(src_audio),
        target_audio=str(ref_path),
        output_audio=str(out_audio),
        diffusion_steps=int(payload.get("diffusion_steps", 25)),
        cfg_rate=float(payload.get("cfg_rate", 0.7)),
    )
    _update_job(job_id, progress=85, message="Mezclando voz convertida en el video…")
    subprocess.run(
        [
            _ffmpeg_bin(), "-y",
            "-i", str(video_path), "-i", str(out_audio),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
            str(out_video),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    src_audio.unlink(missing_ok=True)
    out_audio.unlink(missing_ok=True)
    return [out_video.name]


def _worker_loop() -> None:
    global _ACTIVE_JOB_ID
    while True:
        job_id = _JOB_QUEUE.get()
        with _JOBS_LOCK:
            job = _JOBS.get(job_id)
            if not job or job.get("cancel_requested"):
                if job:
                    job["status"] = "cancelled"
                    job["phase"] = "cancelled"
                    job["message"] = "Cancelado antes de iniciar."
                    job["completed_at"] = _now_iso()
                _JOB_QUEUE.task_done()
                continue
            _ACTIVE_JOB_ID = job_id
            kind = job["kind"]
            payload = dict(job["payload"])

        try:
            with _ENGINE_EXEC_LOCK:
                _, wgp_mod = _ensure_engine()
                if kind == "generate":
                    settings = _prepare_wgp_settings(wgp_mod, payload)
                    outputs = _run_wangp_generation(job_id, settings)
                elif kind in {"retake", "edit_anything", "outpaint", "repaint", "recast"}:
                    settings = _prepare_wgp_settings(wgp_mod, payload)
                    if payload.get("video_path"):
                        settings["video_source"] = _resolve_media_path(payload["video_path"])
                    if payload.get("ref_image_path"):
                        settings["image_refs"] = [_resolve_media_path(payload["ref_image_path"])]
                    if payload.get("target_frame_path"):
                        settings["image_start"] = _resolve_media_path(payload["target_frame_path"])
                    if kind == "outpaint":
                        settings["outpainting_dims"] = [
                            int(payload.get("pad_top", 0)),
                            int(payload.get("pad_bottom", 0)),
                            int(payload.get("pad_left", 0)),
                            int(payload.get("pad_right", 0)),
                        ]
                    outputs = _run_wangp_generation(job_id, settings)
                elif kind == "film_grain":
                    outputs = _run_film_grain(job_id, payload)
                elif kind == "upscale":
                    outputs = _run_upscale(job_id, payload)
                elif kind == "revoice":
                    outputs = _run_revoice(job_id, payload)
                else:
                    raise ValueError(f"Tipo de trabajo no soportado: {kind}")

            _update_job(
                job_id,
                status="completed",
                progress=100,
                phase="completed",
                message="Completado por Feyman Engine.",
                output_files=outputs,
                completed_at=_now_iso(),
            )
        except InterruptedError as exc:
            _update_job(
                job_id,
                status="cancelled",
                phase="cancelled",
                message=str(exc),
                completed_at=_now_iso(),
            )
        except Exception as exc:
            traceback.print_exc()
            _update_job(
                job_id,
                status="failed",
                phase="error",
                error=str(exc),
                message=f"Error en Feyman Engine: {exc}",
                completed_at=_now_iso(),
            )
        finally:
            _ACTIVE_JOB_ID = None
            _JOB_QUEUE.task_done()


_WORKER_THREAD = threading.Thread(target=_worker_loop, daemon=True, name="feyman-engine-worker")
_WORKER_THREAD.start()


# --- API Endpoints ---

@app.get("/api/v1/health")
def health():
    _, wgp_mod = _ensure_engine()
    return {
        "status": "ok",
        "engine": "Feyman Engine (Feyman Core + Feyman VRAM)",
        "wangp_version": getattr(wgp_mod, "WanGP_version", "unknown"),
        "cuda_available": torch.cuda.is_available(),
    }


@app.get("/api/v1/system-stats")
def system_stats():
    vm = psutil.virtual_memory()
    gpu_info: dict[str, Any] = {"available": torch.cuda.is_available()}
    if torch.cuda.is_available():
        free_b, total_b = torch.cuda.mem_get_info()
        used_b = total_b - free_b
        gpu_info.update({
            "name": torch.cuda.get_device_name(0),
            "vram_used_gb": round(used_b / (1024 ** 3), 2),
            "vram_total_gb": round(total_b / (1024 ** 3), 2),
            "vram_percent": round((used_b / max(1, total_b)) * 100.0, 1),
        })
    return {
        "ram_used_gb": round(vm.used / (1024 ** 3), 2),
        "ram_total_gb": round(vm.total / (1024 ** 3), 2),
        "ram_percent": vm.percent,
        "gpu": gpu_info,
        "active_job_id": _ACTIVE_JOB_ID,
    }


@app.get("/api/v1/models")
def list_models():
    _, wgp_mod = _ensure_engine()
    model_types = list(getattr(wgp_mod, "displayed_model_types", None) or getattr(wgp_mod, "models_def", {}).keys())
    models = [_build_model_entry(wgp_mod, m) for m in model_types]
    return {"models": models, "count": len(models)}


@app.post("/api/v1/models/reload")
def reload_models():
    _, wgp_mod = _ensure_engine()
    if hasattr(wgp_mod, "reload_models_def"):
        wgp_mod.reload_models_def()
    model_types = list(getattr(wgp_mod, "displayed_model_types", None) or getattr(wgp_mod, "models_def", {}).keys())
    return {"status": "reloaded", "count": len(model_types)}


@app.get("/api/v1/defaults/{model_type}")
def model_defaults(model_type: str):
    _, wgp_mod = _ensure_engine()
    if model_type not in (getattr(wgp_mod, "models_def", {}) or {}):
        raise HTTPException(status_code=404, detail=f"Modelo no encontrado: {model_type}")
    return wgp_mod.get_default_settings(model_type)


@app.get("/api/v1/model-options/{model_type}")
def model_options(model_type: str):
    _, wgp_mod = _ensure_engine()
    mdef = wgp_mod.get_model_def(model_type)
    if not mdef:
        raise HTTPException(status_code=404, detail=f"Modelo no encontrado: {model_type}")
    defaults = wgp_mod.get_default_settings(model_type)
    return {
        "model_type": model_type,
        "family": wgp_mod.get_model_family(model_type),
        "resolutions": mdef.get("resolutions") or mdef.get("supported_resolutions") or [],
        "frames_minimum": mdef.get("frames_minimum", 1),
        "frames_maximum": mdef.get("frames_maximum", 241),
        "frames_steps": mdef.get("frames_steps", 4),
        "defaults": defaults,
    }


@app.get("/api/v1/loras/{model_type}")
def list_loras(model_type: str):
    _, wgp_mod = _ensure_engine()
    loras: list[str] = []
    seen: set[str] = set()
    search_dirs = []
    if hasattr(wgp_mod, "get_lora_search_dirs"):
        try:
            search_dirs = list(wgp_mod.get_lora_search_dirs(model_type) or [])
        except Exception:
            search_dirs = []
    if not search_dirs and hasattr(wgp_mod, "get_lora_dir"):
        try:
            d = wgp_mod.get_lora_dir(model_type)
            if d:
                search_dirs = [d]
        except Exception:
            pass
    for root_dir in search_dirs:
        p = Path(str(root_dir))
        if not p.is_dir():
            continue
        for f in sorted(p.rglob("*")):
            if f.is_file() and f.suffix.lower() in {".safetensors", ".sft", ".pt"}:
                rel = str(f.relative_to(p))
                if rel not in seen:
                    seen.add(rel)
                    loras.append(rel)
    return {"model_type": model_type, "loras": loras}


@app.get("/api/v1/models/downloads/status")
def downloads_status():
    with _DOWNLOADS_LOCK:
        return {"downloads": dict(_DOWNLOADS)}


@app.post("/api/v1/models/{model_type}/download")
def download_model(model_type: str):
    _, wgp_mod = _ensure_engine()
    if model_type not in (getattr(wgp_mod, "models_def", {}) or {}):
        raise HTTPException(status_code=404, detail=f"Modelo no encontrado: {model_type}")

    with _DOWNLOADS_LOCK:
        cur = _DOWNLOADS.get(model_type)
        if cur and cur.get("status") == "downloading":
            return {"status": "downloading", "model_type": model_type}
        _DOWNLOADS[model_type] = {"status": "downloading", "progress": 0, "error": None}

    def _dl():
        try:
            wgp_mod.download_models(model_type=model_type)
            with _DOWNLOADS_LOCK:
                _DOWNLOADS[model_type] = {"status": "completed", "progress": 100, "error": None}
        except Exception as exc:
            with _DOWNLOADS_LOCK:
                _DOWNLOADS[model_type] = {"status": "error", "progress": 0, "error": str(exc)}

    threading.Thread(target=_dl, daemon=True, name=f"dl-{model_type}").start()
    return {"status": "downloading", "model_type": model_type}


@app.post("/api/v1/generate")
async def submit_generate(request: Request):
    payload = await request.json()
    job = _create_job("generate", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/retake")
async def submit_retake(request: Request):
    payload = await request.json()
    job = _create_job("retake", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/edit-anything")
async def submit_edit_anything(request: Request):
    payload = await request.json()
    job = _create_job("edit_anything", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/outpaint")
async def submit_outpaint(request: Request):
    payload = await request.json()
    job = _create_job("outpaint", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/repaint")
async def submit_repaint(request: Request):
    payload = await request.json()
    job = _create_job("repaint", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/recast")
async def submit_recast(request: Request):
    payload = await request.json()
    job = _create_job("recast", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/tools/film-grain")
async def submit_film_grain(request: Request):
    payload = await request.json()
    job = _create_job("film_grain", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.post("/api/v1/tools/upscale")
async def submit_upscale(request: Request):
    payload = await request.json()
    job = _create_job("upscale", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.get("/api/v1/tools/revoice/status")
def revoice_status():
    seedvc_dir = APP_DIR / "postprocessing" / "seedvc"
    return {"available": seedvc_dir.is_dir(), "engine": "seedvc"}


@app.post("/api/v1/tools/revoice")
async def submit_revoice(request: Request):
    payload = await request.json()
    job = _create_job("revoice", payload)
    return {"job_id": job["job_id"], "status": job["status"]}


@app.get("/api/v1/tools/sound-effects/status")
def sfx_status():
    mmaudio_dir = APP_DIR / "postprocessing" / "mmaudio"
    return {"available": mmaudio_dir.is_dir(), "ready": mmaudio_dir.is_dir(), "engine": "mmaudio"}


@app.post("/api/v1/tools/sound-effects/prepare")
def sfx_prepare():
    mmaudio_dir = APP_DIR / "postprocessing" / "mmaudio"
    return {"status": "ready" if mmaudio_dir.is_dir() else "missing", "available": mmaudio_dir.is_dir()}


@app.post("/api/v1/director/generate-music")
async def generate_music(request: Request):
    payload = await request.json()
    model_type = str(payload.get("model_type") or "ace_step_1_5")
    gen_payload = {
        "model_type": model_type,
        "prompt": str(payload.get("style") or payload.get("prompt") or ""),
        "lyrics": str(payload.get("lyrics") or "[Instrumental]"),
        "audio_duration": int(payload.get("duration_seconds") or 30),
        "seed": int(payload.get("seed", -1)),
    }
    job = _create_job("generate", gen_payload)
    # Wait synchronously (caller uses long timeout=1800)
    while True:
        with _JOBS_LOCK:
            cur = dict(_JOBS.get(job["job_id"]) or {})
        if cur.get("status") == "completed":
            files = cur.get("output_files") or []
            fname = files[0] if files else ""
            return {"status": "completed", "filename": fname, "audio_path": str(OUTPUTS_DIR / fname) if fname else ""}
        if cur.get("status") in {"failed", "cancelled"}:
            raise HTTPException(status_code=500, detail=cur.get("error") or cur.get("message") or "Music generation failed")
        time.sleep(0.5)


@app.get("/api/v1/status/{job_id}")
def job_status(job_id: str):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        return _public_job(job)


@app.get("/api/v1/jobs")
def list_jobs():
    with _JOBS_LOCK:
        items = [_public_job(j) for j in _JOBS.values()]
    active = [j for j in items if j["status"] in {"queued", "running"}]
    return {"jobs": active, "all_jobs": items[-50:]}


@app.post("/api/v1/cancel/{job_id}")
def cancel_job(job_id: str):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado")
        job["cancel_requested"] = True
    if _SESSION is not None and _ACTIVE_JOB_ID == job_id:
        _SESSION.cancel()
    return {"job_id": job_id, "status": "cancelling"}


@app.post("/api/v1/system/release-model")
def release_model():
    if not _ENGINE_EXEC_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Hay una generación activa; no se puede liberar el modelo ahora.")
    try:
        with _JOBS_LOCK:
            has_active = _ACTIVE_JOB_ID is not None or any(
                item.get("status") in {"queued", "running"} for item in _JOBS.values()
            )
        if has_active:
            raise HTTPException(status_code=409, detail="Hay trabajos en cola o en ejecución; no se puede liberar el modelo ahora.")
        _, wgp_mod = _ensure_engine()
        if hasattr(wgp_mod, "release_model"):
            wgp_mod.release_model()
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        return {"status": "released"}
    finally:
        _ENGINE_EXEC_LOCK.release()


@app.post("/api/v1/upload")
async def upload_file(file: UploadFile = File(...)):
    orig = Path(file.filename or "upload.bin").name
    safe = f"{uuid.uuid4().hex[:10]}_{orig}"
    dest = UPLOADS_DIR / safe
    with dest.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    return {"filename": safe, "path": str(dest)}


@app.post("/api/v1/upload-audio")
async def upload_audio(file: UploadFile = File(...)):
    return await upload_file(file)


@app.get("/api/v1/outputs")
def list_outputs():
    files = []
    for p in sorted(OUTPUTS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file() and p.suffix.lower() in MEDIA_EXTS:
            files.append({"filename": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime})
    return {"outputs": files[:200]}


@app.get("/api/v1/file/{filename}")
def serve_file(filename: str):
    safe_name = Path(filename).name
    for base in (OUTPUTS_DIR, UPLOADS_DIR):
        cand = (base / safe_name).resolve()
        if cand.is_file() and base.resolve() in cand.parents:
            return FileResponse(cand)
    raise HTTPException(status_code=404, detail="Archivo no encontrado")


if __name__ == "__main__":
    host = os.environ.get("SERVER_NAME", "127.0.0.1")
    port = int(os.environ.get("SERVER_PORT", "42014"))
    print(f"[FeymanEngine] Iniciando motor nativo Feyman Core + Feyman VRAM en http://{host}:{port}")
    _ensure_engine()
    uvicorn.run(app, host=host, port=port, log_level="info")
