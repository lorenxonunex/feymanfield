from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import math
import os
from pathlib import Path

try:
    from .settings_store import get_setting
except ImportError:
    from settings_store import get_setting
import re
import shutil
import subprocess
import threading
import time
import urllib.error
from urllib.parse import quote
import urllib.request
import uuid
from typing import Any, Callable

try:
    from .flow_hd import (
        build_flow_hd_prompts,
        crop_face_bbox_hd_1080,
        ensure_hd_1080_image,
        extract_face_hd_1080,
        extract_face_hd_1080_if_detected,
        _ratio_and_preset_to_dims,
        _ratio_to_qwen_hd_dims,
    )
except ImportError:
    from flow_hd import (
        build_flow_hd_prompts,
        crop_face_bbox_hd_1080,
        ensure_hd_1080_image,
        extract_face_hd_1080,
        extract_face_hd_1080_if_detected,
        _ratio_and_preset_to_dims,
        _ratio_to_qwen_hd_dims,
    )


PODCAST_VIDEO_MODELS = [
    {
        "id": "minimax_h3_ref2va_fused_turbo",
        "name": "H3 Ref2VA Fused 4-Step — Flow HD (Audio y clips ~10s)",
        "engine": "h3",
        "is_omni_ref": True,
        "clip_seconds": 9.8,
        "max_clip_seconds": 9.9,
        "fps": 24,
        "words_per_clip": 24,
        "audio_window_seconds": 9.8,
        "steps": 4,
        "recommended": True,
    },
    {
        "id": "minimax_h3_ref2va_gptaq_int8",
        "name": "H3 Ref2VA GPTAQ INT8 — Flow HD (Clips ~5s · Referencias)",
        "engine": "h3",
        "is_omni_ref": True,
        "clip_seconds": 4.7,
        "max_clip_seconds": 4.95,
        "fps": 24,
        "words_per_clip": 12,
    },
    {
        "id": "ltx2_25",
        "name": "LTX-2.5 — Distilled + MSR (Clips ~10s · 24 fps)",
        "engine": "ltx",
        "is_omni_ref": False,
        "clip_seconds": 9.5,
        "max_clip_seconds": 9.9,
        "fps": 24,
        "words_per_clip": 23,
    },
    {
        "id": "ltx2_25_dev",
        "name": "LTX-2.5 — Dev + MSR (Clips ~10s · Alta calidad)",
        "engine": "ltx",
        "is_omni_ref": False,
        "clip_seconds": 9.5,
        "max_clip_seconds": 9.9,
        "fps": 24,
        "words_per_clip": 23,
    },
    {
        "id": "ltx2_22B_10eros",
        "name": "LTX-2.3 22B 10Eros (Clips ~10s · 25 fps)",
        "engine": "ltx",
        "is_omni_ref": False,
        "clip_seconds": 9.6,
        "max_clip_seconds": 10.0,
        "fps": 25,
        "words_per_clip": 24,
    },
    {
        "id": "minimax_h3_dwd",
        "name": "⚡ MiniMax H3 DWD · 4 pasos (0% Video VAE · 9.7×)",
        "engine": "h3",
        "is_omni_ref": False,
        "clip_seconds": 5.17,
        "max_clip_seconds": 15.0,
        "fps": 24,
        "words_per_clip": 14,
        "steps": 4,
    },
    {
        "id": "minimax_h3_fused_turbo",
        "name": "H3 Fused 4-Step — Frames (Clips ~5s · Rápido)",
        "engine": "h3",
        "is_omni_ref": False,
        "clip_seconds": 4.7,
        "max_clip_seconds": 4.95,
        "fps": 24,
        "words_per_clip": 12,
        "steps": 4,
    },
    {
        "id": "minimax_h3_sulphur3_int8_convrot",
        "name": "H3 Sulphur 3 (INT8 ConvRot) — Frames (Clips ~5s)",
        "engine": "h3",
        "is_omni_ref": False,
        "clip_seconds": 4.7,
        "max_clip_seconds": 4.95,
        "fps": 24,
        "words_per_clip": 12,
    },
    {
        "id": "minimax_h3_10eros_max_8step_turbo",
        "name": "H3 10Eros Max 8-Step Turbo v1.0 (Clips ~5s)",
        "engine": "h3",
        "is_omni_ref": False,
        "clip_seconds": 4.7,
        "max_clip_seconds": 4.95,
        "fps": 24,
        "words_per_clip": 12,
        "steps": 8,
    },
    {
        "id": "minimax_h3_singularity_gguf_q4_k_m",
        "name": "H3 Singularity GGUF Q4_K_M (Clips ~5s)",
        "engine": "h3",
        "is_omni_ref": False,
        "clip_seconds": 4.7,
        "max_clip_seconds": 4.95,
        "fps": 24,
        "words_per_clip": 12,
    },
]

PODCAST_VIDEO_MODEL_MAP = {m["id"]: m for m in PODCAST_VIDEO_MODELS}

PODCAST_RATIOS = {
    "16:9": {"label": "Horizontal 16:9 (YouTube / Spotify Video)", "ltx_res": "1024x576", "h3_res": "1280x720", "w": 1280, "h": 720},
    "1:1": {"label": "Cuadrado 1:1 (Estudio / Feed)", "ltx_res": "768x768", "h3_res": "768x768", "w": 768, "h": 768},
    "9:16": {"label": "Vertical 9:16 (Shorts / Reels / TikTok)", "ltx_res": "576x1024", "h3_res": "720x1280", "w": 720, "h": 1280},
}

PODCAST_TONES = [
    {"id": "conversacional", "label": "Conversacional y cercano (estilo charla real)"},
    {"id": "sin_filtro", "label": "Directo y sin filtro (experiencia y carácter)"},
    {"id": "reflexivo", "label": "Reflexivo / Filosófico (pausado e íntimo)"},
    {"id": "educativo", "label": "Divulgativo / Documental (claro y estructurado)"},
    {"id": "storytelling", "label": "Storytelling narrativo (historias y ganchos)"},
]

PODCAST_DURATIONS = [
    {"minutes": 1, "label": "1 min (Prueba rápida)"},
    {"minutes": 2, "label": "2 min (Cápsula)"},
    {"minutes": 3, "label": "3 min (Corto)"},
    {"minutes": 5, "label": "5 min (Episodio estándar)"},
    {"minutes": 7, "label": "7 min (Episodio profundo)"},
    {"minutes": 10, "label": "10 min (Episodio largo)"},
]


def _split_audio_text_at_word_boundary(text: str) -> tuple[str, str]:
    """Split spoken text into two ordered, non-empty pieces, preferring a sentence boundary."""
    words = str(text or "").split()
    if len(words) < 2:
        raise ValueError("No se puede subdividir un bloque de audio de una sola palabra.")
    midpoint = len(words) // 2
    low = max(1, int(len(words) * 0.35))
    high = min(len(words) - 1, int(len(words) * 0.65))
    sentence_breaks = [i for i in range(low, high + 1) if words[i - 1].endswith((".", "!", "?", "…", ";", ":"))]
    split_at = min(sentence_breaks, key=lambda i: abs(i - midpoint)) if sentence_breaks else midpoint
    return " ".join(words[:split_at]), " ".join(words[split_at:])


def _podcast_engine_timeout_seconds(engine: str, model_id: str, frames: int, resolution: str) -> int:
    """Allow measured slow H3 Ref2VA jobs to finish instead of timing out at 20 minutes."""
    if engine == "h3" and model_id == "minimax_h3_ref2va_fused_turbo":
        try:
            width, height = (int(part) for part in str(resolution).lower().split("x", 1))
            area_scale = max(1.0, (width * height) / (1280 * 720))
        except (TypeError, ValueError):
            area_scale = 1.0
        frame_scale = max(1.0, int(frames) / 243.0)
        return max(3600, int(math.ceil(3600 * area_scale * frame_scale)))
    if engine == "ltx":
        return 2400
    return 1800


def _omnivoice_segment_timeout_seconds(text: str) -> int:
    words = len(str(text or "").split())
    return max(900, min(1800, 600 + words * 20))


def podcast_catalog() -> dict[str, Any]:
    return {
        "video_models": PODCAST_VIDEO_MODELS,
        "ratios": [{"id": k, **v} for k, v in PODCAST_RATIOS.items()],
        "tones": PODCAST_TONES,
        "durations": PODCAST_DURATIONS,
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _slug(text: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (text or "").strip().lower()).strip("-")
    return (cleaned or "podcast")[:max_len]


def _format_srt_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - math.floor(seconds)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


class PodcastStudioManager:
    """Video-Podcast Studio powered by Flow HD (RTX 1080p refs -> Face 1080p -> Qwen Keyframe HD -> Lip-Sync -> RTX VSR)."""

    def __init__(
        self,
        *,
        root_dir: Path,
        data_dir: Path,
        engine_url_fn: Callable[[], str],
        engine_request_fn: Callable[..., dict[str, Any]],
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        omnivoice_runtime_dir: Path,
        omnivoice_model_dir: Path,
        engine_app_dir: Path,
        active_gpu_fn: Callable[[], int] | None = None,
        engine_urls_fn: Callable[[], list[str]] | None = None,
        engine_gpu_ids_fn: Callable[[], list[int]] | None = None,
        rtx_vsr_fn: Callable[..., Path] | None = None,
        models_dir: Path | None = None,
    ) -> None:
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.engine_url_fn = engine_url_fn
        self.engine_request_fn = engine_request_fn
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.active_gpu_fn = active_gpu_fn or (lambda: 0)
        self.engine_urls_fn = engine_urls_fn or (lambda: [str(self.engine_url_fn())])
        self.engine_gpu_ids_fn = engine_gpu_ids_fn or (lambda: list(range(len(self.engine_urls_fn() or [self.engine_url_fn()]))))
        self.rtx_vsr_fn = rtx_vsr_fn
        self.models_dir = Path(models_dir) if models_dir else (self.root_dir / "models")

        self.base_dir = self.data_dir / "podcasts"
        self.hosts_dir = self.base_dir / "hosts"
        self.projects_dir = self.base_dir / "projects"
        self.hosts_file = self.base_dir / "hosts.json"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.hosts_dir.mkdir(parents=True, exist_ok=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.Lock()
        self._dispatch_lock = threading.Lock()
        self._last_dispatch_ts = 0.0
        self._cancel_flags: set[str] = set()
        self._running_threads: dict[str, threading.Thread] = {}

    # ---------- Helpers ----------

    def _ffmpeg_bin(self) -> str:
        wrap = self.engine_app_dir / "ffmpeg_wrappers" / "ffmpeg"
        if wrap.is_file():
            return str(wrap)
        return shutil.which("ffmpeg") or "ffmpeg"

    def _ffprobe_bin(self) -> str:
        wrap = self.engine_app_dir / "ffmpeg_wrappers" / "ffprobe"
        if wrap.is_file():
            return str(wrap)
        return shutil.which("ffprobe") or "ffprobe"

    def _probe_duration(self, media_path: Path) -> float:
        if not media_path.is_file():
            return 0.0
        try:
            proc = subprocess.run(
                [
                    self._ffprobe_bin(), "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(media_path),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            return max(0.0, float((proc.stdout or "0").strip()))
        except Exception:
            return 0.0

    def _find_whisper_model(self) -> Path | None:
        roots = [
            self.models_dir / "whisper" / "models--Systran--faster-whisper-small" / "snapshots",
            self.engine_app_dir / "ckpts" / "whisper" / "models--Systran--faster-whisper-small" / "snapshots",
        ]
        for snap_root in roots:
            if snap_root.is_dir():
                for child in sorted(snap_root.iterdir()):
                    if child.is_dir() and (child / "model.bin").is_file() and (child / "config.json").is_file():
                        return child
        return None

    def _resolve_openai_key(self) -> tuple[str, str]:
        cfg_path = self.engine_app_dir / "wgp_config.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                services = cfg.get("services") or {}
                key = str(services.get("openai_api_key") or cfg.get("openai_api_key") or "").strip()
                base = str(services.get("openai_base_url") or "https://api.openai.com/v1").strip().rstrip("/")
                if key:
                    return key, base
            except Exception:
                pass
        key = str(os.environ.get("OPENAI_API_KEY") or "").strip()
        return key, "https://api.openai.com/v1"

    def _call_openai_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 4000) -> dict[str, Any] | None:
        api_key, base_url = self._resolve_openai_key()
        if api_key:
            payload = {
                "model": "gpt-4.1-mini",
                "temperature": 0.78,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            req = urllib.request.Request(
                f"{base_url}/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
                    parsed = _extract_json_object(content)
                    if parsed:
                        return parsed
            except Exception:
                pass

        # Fallback a Strata configurado para evitar guiones repetidos
        strata_url = (os.environ.get("FEYMAN_STRATA_URL") or get_setting("services", "strata_url", "")).rstrip("/")
        try:
            with urllib.request.urlopen(f"{strata_url}/models", timeout=4) as mr:
                models = json.loads(mr.read().decode("utf-8")).get("data") or []
            model_id = str((models[0] if models else {}).get("id") or "default")
            spayload = {
                "model": model_id,
                "temperature": 0.78,
                "max_tokens": min(max_tokens, 6000),
                "reasoning_effort": "low",
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            sreq = urllib.request.Request(
                f"{strata_url}/chat/completions",
                data=json.dumps(spayload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(sreq, timeout=90) as sresp:
                sdata = json.loads(sresp.read().decode("utf-8"))
                scontent = str(((sdata.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
                scontent = re.sub(r"<think>.*?</think>", "", scontent, flags=re.DOTALL).strip()
                return _extract_json_object(scontent)
        except Exception:
            return None

    def _engine_http_json(self, base_url: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 60) -> dict[str, Any]:
        url = f"{base_url.rstrip('/')}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}

    def _mem_available_gb(self) -> float:
        try:
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        return kb / (1024.0 * 1024.0)
        except Exception:
            pass
        return 32.0

    def _engine_generate_and_wait(
        self,
        payload: dict[str, Any],
        project_id: str,
        out_path: Path,
        timeout_sec: int = 3600,
        base_url: str | None = None,
        raise_on_failure: bool = False,
    ) -> Path | None:
        def fail(message: str) -> None:
            if raise_on_failure:
                raise RuntimeError(message)

        target_url = str(base_url or self.engine_url_fn()).rstrip("/")
        with self._dispatch_lock:
            now = time.time()
            gap = 3.5 - (now - self._last_dispatch_ts)
            if gap > 0:
                time.sleep(gap)
            self._last_dispatch_ts = time.time()

        payload = dict(payload)
        # Each GPU worker is a separate host. Transfer local media through the
        # engine's authenticated upload endpoints before submitting its job.
        for field, endpoint in (("image_start", "/api/v1/upload"), ("image_end", "/api/v1/upload"),
                                ("audio_guide", "/api/v1/upload-audio"), ("video_guide", "/api/v1/upload")):
            raw = str(payload.get(field) or "").strip()
            local = Path(raw).expanduser()
            if not raw or not local.is_file():
                continue
            boundary = "----FeymanPodcast" + uuid.uuid4().hex
            mime = "audio/wav" if field == "audio_guide" else ("image/png" if local.suffix.lower() == ".png" else "application/octet-stream")
            file_body = local.read_bytes()
            disposition_name = local.name.replace('"', "")
            body = (
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{disposition_name}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8") + file_body + f"\r\n--{boundary}--\r\n".encode("ascii")
            req = urllib.request.Request(f"{target_url}{endpoint}", data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Content-Length": str(len(body))}, method="POST")
            with urllib.request.urlopen(req, timeout=120) as upload_response:
                uploaded = json.loads(upload_response.read().decode("utf-8") or "{}")
            uploaded_path = (uploaded.get("path") or uploaded.get("filepath") or uploaded.get("file_path")
                             or uploaded.get("filename") or uploaded.get("name") or uploaded.get("url"))
            if not uploaded_path:
                raise RuntimeError(f"El worker de {target_url} no devolvió ruta para {field}.")
            payload[field] = str(uploaded_path)

        resp = self._engine_http_json(target_url, "/api/v1/generate", method="POST", payload=payload, timeout=60)
        job_id = str((resp or {}).get("job_id") or "")
        if not job_id:
            fail(f"Feyman Engine no devolvió job_id al enviar el clip ({(resp or {}).get('error') or (resp or {}).get('detail') or 'respuesta vacía'}).")
            return None

        deadline = time.time() + timeout_sec
        last_status = "sin respuesta de estado"
        while time.time() < deadline:
            if project_id in self._cancel_flags:
                try:
                    self._engine_http_json(target_url, f"/api/v1/cancel/{quote(job_id)}", method="POST", payload={}, timeout=15)
                except Exception:
                    pass
                return None
            time.sleep(2.5)
            try:
                job = self._engine_http_json(target_url, f"/api/v1/status/{quote(job_id)}", timeout=30) or {}
            except Exception:
                continue
            st = str(job.get("status") or "").lower()
            last_status = st or "estado vacío"
            if st in {"failed", "error", "cancelled"}:
                fail(
                    f"Feyman Engine terminó el job {job_id} con estado {st}: "
                    f"{job.get('error') or job.get('message') or 'sin detalle del motor'}."
                )
                return None
            if st in {"completed", "done", "succeeded"}:
                outputs = job.get("outputs") or job.get("output_files") or []
                if isinstance(outputs, str):
                    outputs = [outputs]
                if not outputs and job.get("output_path"):
                    outputs = [job["output_path"]]
                if not outputs:
                    fail(f"Feyman Engine marcó el job {job_id} como completado pero no devolvió outputs.")
                    return None
                image_exts = {".png", ".jpg", ".jpeg", ".webp"}
                want_image = out_path.suffix.lower() in image_exts
                if want_image:
                    raw_out = next(
                        (str(o) for o in reversed(outputs) if Path(str(o)).suffix.lower() in image_exts),
                        str(outputs[-1]),
                    )
                else:
                    raw_out = str(outputs[-1])

                src = Path(raw_out)
                if not src.is_file():
                    cand = self.engine_app_dir / "outputs" / Path(raw_out).name
                    if cand.is_file():
                        src = cand
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if src.is_file():
                    shutil.copy2(src, out_path)
                else:
                    try:
                        fname = Path(raw_out).name
                        with urllib.request.urlopen(f"{target_url}/api/v1/outputs/{quote(fname)}", timeout=60) as r:
                            out_path.write_bytes(r.read())
                    except Exception:
                        fail(f"Feyman Engine completó el job {job_id}, pero no se pudo descargar {Path(raw_out).name}.")
                        return None

                if not out_path.is_file():
                    fail(f"Feyman Engine completó el job {job_id}, pero el archivo de salida no existe: {raw_out}.")
                    return None
                if want_image:
                    from PIL import Image
                    try:
                        with Image.open(out_path) as im:
                            im.verify()
                    except Exception:
                        tmp_vid = out_path.with_suffix(Path(raw_out).suffix or ".mp4")
                        shutil.move(str(out_path), str(tmp_vid))
                        subprocess.run(
                            [self._ffmpeg_bin(), "-y", "-i", str(tmp_vid), "-frames:v", "1", str(out_path)],
                            capture_output=True,
                            timeout=60,
                        )
                        tmp_vid.unlink(missing_ok=True)
                return out_path if out_path.is_file() else None
        fail(
            f"Tiempo de espera agotado para el job {job_id} de Feyman Engine "
            f"({timeout_sec}s; último estado: {last_status}; modelo: {payload.get('model_type')}; "
            f"video_length: {payload.get('video_length')}). El job puede seguir activo en el motor."
        )
        return None

    # ---------- Hosts (Presentadores reutilizables opcionales) ----------

    def _load_hosts_raw(self) -> list[dict[str, Any]]:
        if not self.hosts_file.is_file():
            return []
        try:
            data = json.loads(self.hosts_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_hosts_raw(self, hosts: list[dict[str, Any]]) -> None:
        self.hosts_file.write_text(json.dumps(hosts, indent=2, ensure_ascii=False), encoding="utf-8")

    def list_hosts(self, owner: str) -> list[dict[str, Any]]:
        items = [h for h in self._load_hosts_raw() if h.get("owner") == owner]
        out = []
        for h in items:
            cams = h.get("cameras") or []
            out.append({
                "id": h["id"],
                "name": h.get("name", ""),
                "show_name": h.get("show_name", ""),
                "persona": h.get("persona", ""),
                "camera_count": len(cams),
                "cameras": [f"/api/podcast/hosts/{h['id']}/camera/{idx}" for idx in range(len(cams))],
                "created_at": h.get("created_at", ""),
            })
        return out

    def _save_data_url_image(self, data_url: str, dest_no_ext: Path) -> Path:
        raw = (data_url or "").strip()
        if "," not in raw:
            raise ValueError("Formato de imagen inválido.")
        header, b64 = raw.split(",", 1)
        ext = ".png"
        if "image/jpeg" in header or "image/jpg" in header:
            ext = ".jpg"
        elif "image/webp" in header:
            ext = ".webp"
        dest = dest_no_ext.with_suffix(ext)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(base64.b64decode(b64))
        return dest

    def create_host(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        name = str(body.get("name") or "").strip()
        show_name = str(body.get("show_name") or "").strip()
        persona = str(body.get("persona") or "").strip()
        cam_urls = body.get("camera_images") or []
        if not name:
            raise ValueError("El nombre del presentador es obligatorio.")
        if not isinstance(cam_urls, list) or not cam_urls:
            raise ValueError("Sube al menos 1 imagen del presentador.")
        host_id = f"host_{uuid.uuid4().hex[:10]}"
        hdir = self.hosts_dir / host_id
        hdir.mkdir(parents=True, exist_ok=True)

        saved_cams: list[str] = []
        for idx, item in enumerate(cam_urls[:3]):
            if isinstance(item, str) and item.startswith("data:image/"):
                saved = self._save_data_url_image(item, hdir / f"cam_{idx}")
                saved_cams.append(saved.name)
            elif isinstance(item, str) and Path(item).is_file():
                src = Path(item)
                dest = hdir / f"cam_{idx}{src.suffix or '.png'}"
                shutil.copy2(src, dest)
                saved_cams.append(dest.name)
        if not saved_cams:
            raise ValueError("No se pudo guardar ninguna imagen válida del presentador.")

        rec = {
            "id": host_id,
            "owner": owner,
            "name": name,
            "show_name": show_name,
            "persona": persona,
            "cameras": saved_cams,
            "created_at": _now_iso(),
        }
        with self._lock:
            hosts = self._load_hosts_raw()
            hosts.insert(0, rec)
            self._save_hosts_raw(hosts)
        return self.list_hosts(owner)[0]

    def delete_host(self, owner: str, host_id: str) -> bool:
        with self._lock:
            hosts = self._load_hosts_raw()
            kept = [h for h in hosts if not (h.get("id") == host_id and h.get("owner") == owner)]
            if len(kept) == len(hosts):
                return False
            self._save_hosts_raw(kept)
        shutil.rmtree(self.hosts_dir / host_id, ignore_errors=True)
        return True

    def get_host_camera_path(self, owner: str, host_id: str, cam_idx: int) -> Path | None:
        for h in self._load_hosts_raw():
            if h.get("id") == host_id and h.get("owner") == owner:
                cams = h.get("cameras") or []
                if not cams:
                    return None
                idx = max(0, min(cam_idx, len(cams) - 1))
                p = self.hosts_dir / host_id / cams[idx]
                return p if p.is_file() else None
        return None

    # ---------- Projects Storage ----------

    def _project_dir(self, project_id: str) -> Path:
        return self.projects_dir / project_id

    def _extract_last_video_frame(self, video_path: Path, output_path: Path) -> Path:
        """Extract the exact final decoded frame for the next chained clip."""
        probe = subprocess.run(
            [self._ffprobe_bin(), "-v", "error", "-select_streams", "v:0", "-count_frames",
             "-show_entries", "stream=nb_read_frames", "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            capture_output=True, text=True, timeout=60,
        )
        try:
            frame_count = int((probe.stdout or "").strip().splitlines()[0])
        except (IndexError, ValueError) as exc:
            raise RuntimeError(f"No se pudo contar los fotogramas de {video_path.name} para encadenar el clip.") from exc
        if probe.returncode or frame_count < 1:
            raise RuntimeError(f"El clip anterior no contiene fotogramas legibles: {video_path.name}.")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [self._ffmpeg_bin(), "-y", "-i", str(video_path), "-vf", f"select=eq(n\\,{frame_count - 1})",
             "-fps_mode", "vfr", "-frames:v", "1", str(output_path)],
            capture_output=True, text=True, timeout=120,
        )
        if proc.returncode or not output_path.is_file() or output_path.stat().st_size < 128:
            output_path.unlink(missing_ok=True)
            raise RuntimeError(f"No se pudo extraer exactamente el último fotograma de {video_path.name}: {(proc.stderr or '')[-300:]}")
        return output_path

    def _project_meta_path(self, project_id: str) -> Path:
        return self._project_dir(project_id) / "project.json"

    def _load_project(self, project_id: str) -> dict[str, Any] | None:
        meta = self._project_meta_path(project_id)
        if not meta.is_file():
            return None
        try:
            return json.loads(meta.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _save_project(self, proj: dict[str, Any]) -> None:
        pdir = self._project_dir(proj["id"])
        pdir.mkdir(parents=True, exist_ok=True)
        proj["updated_at"] = _now_iso()
        self._project_meta_path(proj["id"]).write_text(json.dumps(proj, indent=2, ensure_ascii=False), encoding="utf-8")

    def list_projects(self, owner: str) -> list[dict[str, Any]]:
        out = []
        for pdir in sorted(self.projects_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not pdir.is_dir():
                continue
            proj = self._load_project(pdir.name)
            if proj and proj.get("owner") == owner:
                out.append(self._public_project(proj))
        return out

    def get_project(self, owner: str, project_id: str) -> dict[str, Any] | None:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            return None
        return self._public_project(proj)

    def _public_project(self, proj: dict[str, Any]) -> dict[str, Any]:
        pdir = self._project_dir(proj["id"])
        final_mp4 = pdir / "podcast_final.mp4"
        final_mp3 = pdir / "podcast_audio.mp3"
        final_srt = pdir / "subtitulos.srt"
        kf_path = Path(str((proj.get("flow_hd_assets") or {}).get("keyframe_path") or ""))
        kf_url = ""
        if kf_path.is_file() and kf_path.parent == pdir:
            kf_url = f"/api/podcast/projects/{proj['id']}/file/{quote(kf_path.name)}"

        segs_out = []
        for seg in proj.get("segments") or []:
            s_copy = dict(seg)
            wav_name = seg.get("audio_file")
            if wav_name and (pdir / wav_name).is_file():
                s_copy["audio_url"] = f"/api/podcast/projects/{proj['id']}/file/{quote(wav_name)}"
            clip_name = f"clip_{int(seg.get('index') or 0):03d}.mp4"
            if (pdir / clip_name).is_file():
                s_copy["clip_url"] = f"/api/podcast/projects/{proj['id']}/file/{quote(clip_name)}"
            segs_out.append(s_copy)

        return {
            **proj,
            "segments": segs_out,
            "keyframe_url": kf_url or proj.get("keyframe_url") or "",
            "final_video_url": f"/api/podcast/projects/{proj['id']}/file/podcast_final.mp4" if final_mp4.is_file() else "",
            "final_audio_url": f"/api/podcast/projects/{proj['id']}/file/podcast_audio.mp3" if final_mp3.is_file() else "",
            "final_srt_url": f"/api/podcast/projects/{proj['id']}/file/subtitulos.srt" if final_srt.is_file() else "",
        }

    def get_project_file(self, owner: str, project_id: str, filename: str) -> Path | None:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            return None
        safe = Path(filename).name
        p = self._project_dir(project_id) / safe
        return p if p.is_file() else None

    def delete_project(self, owner: str, project_id: str) -> bool:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            return False
        self._cancel_flags.add(project_id)
        shutil.rmtree(self._project_dir(project_id), ignore_errors=True)
        return True

    # ---------- Flow HD Input Resolution & Preparation ----------

    def _resolve_visual_inputs(self, owner: str, body: dict[str, Any], pdir: Path) -> tuple[Path, list[Path]]:
        """Resolve Scenario (<Picture 1>) and 1-2 Hosts (<Picture 2>) from paths, data URLs, or saved host_id."""
        pdir.mkdir(parents=True, exist_ok=True)
        scene_raw = str(body.get("scene_path") or "").strip()
        scene_data_url = str(body.get("scene_data_url") or "").strip()
        scene_path: Path | None = None

        if scene_data_url.startswith("data:image/"):
            scene_path = self._save_data_url_image(scene_data_url, pdir / "input_scene")
        elif scene_raw and Path(scene_raw).is_file():
            src = Path(scene_raw)
            dest = pdir / f"input_scene{src.suffix or '.png'}"
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            scene_path = dest

        person_paths: list[Path] = []
        raw_persons = body.get("person_paths") or []
        if isinstance(raw_persons, list):
            for idx, item in enumerate(raw_persons[:2]):
                s = str(item or "").strip()
                if s.startswith("data:image/"):
                    person_paths.append(self._save_data_url_image(s, pdir / f"input_host_{idx+1}"))
                elif s and Path(s).is_file():
                    src = Path(s)
                    dest = pdir / f"input_host_{idx+1}{src.suffix or '.png'}"
                    if src.resolve() != dest.resolve():
                        shutil.copy2(src, dest)
                    person_paths.append(dest)

        host_id = str(body.get("host_id") or "").strip()
        if not person_paths and host_id:
            cam0 = self.get_host_camera_path(owner, host_id, 0)
            if cam0 and cam0.is_file():
                dest = pdir / f"input_host_1{cam0.suffix or '.png'}"
                shutil.copy2(cam0, dest)
                person_paths.append(dest)

        if not scene_path or not scene_path.is_file():
            raise ValueError("Debes subir una imagen de Escenario de Podcast (<Picture 1>).")
        if not person_paths or not person_paths[0].is_file():
            raise ValueError("Debes subir al menos 1 imagen de Host / Presentador (<Picture 2>).")
        return scene_path, person_paths

    def _rtx_fn_safe(self, media_path: Path, scale: float, job: dict[str, Any], media_type: str = "image") -> Path:
        if self.rtx_vsr_fn is not None:
            return self.rtx_vsr_fn(media_path, scale, job, media_type=media_type)
        return media_path

    def _ensure_flow_hd_assets(self, proj: dict[str, Any], force_regenerate: bool = False) -> dict[str, Any]:
        """Run Flow HD Stages 1-3: RTX 1080p refs -> Face 1080p -> Qwen Keyframe HD."""
        pdir = self._project_dir(proj["id"])
        work_dir = pdir / "flow_hd_work"
        work_dir.mkdir(parents=True, exist_ok=True)
        existing = dict(proj.get("flow_hd_assets") or {})

        if (
            not force_regenerate
            and existing.get("scene_hd")
            and Path(existing["scene_hd"]).is_file()
            and existing.get("person_hds")
            and all(Path(p).is_file() for p in existing["person_hds"])
            and (not existing.get("need_keyframe") or (existing.get("keyframe_path") and Path(existing["keyframe_path"]).is_file()))
        ):
            return existing

        scene_src = Path(str(proj.get("scene_path") or ""))
        person_srcs = [Path(p) for p in (proj.get("person_paths") or []) if p and Path(p).is_file()]
        if not scene_src.is_file() or not person_srcs:
            raise RuntimeError("Faltan las imágenes de Escenario o Host para Flow HD.")

        cfg = dict(proj.get("flow_hd") or {})
        job_stub = {"id": proj["id"], "gpu_id": self.active_gpu_fn()}
        ratio = str(proj.get("ratio") or "16:9")
        model_id = str(proj.get("video_model") or "minimax_h3_ref2va_fused_turbo")
        model_cfg = PODCAST_VIDEO_MODEL_MAP.get(model_id, PODCAST_VIDEO_MODELS[0])
        is_ltx = model_cfg["engine"] == "ltx"
        generate_keyframe = True if is_ltx else bool(cfg.get("generate_keyframe", True))
        auto_face_crop = bool(cfg.get("auto_face_crop", True))

        # Stage 1: RTX 1080p Scenario & Hosts
        proj["stage"] = "Flow HD (1/5) · Normalizando Escenario y Host(s) a ≥1080p con RTX SR..."
        proj["progress"] = max(int(proj.get("progress") or 0), 6)
        self._save_project(proj)
        scene_hd, _ = ensure_hd_1080_image(scene_src, work_dir, "scene1080", self._rtx_fn_safe, job_stub)
        person_hds: list[Path] = []
        for idx, psrc in enumerate(person_srcs[:2]):
            phd, _ = ensure_hd_1080_image(psrc, work_dir, f"host{idx+1}_1080", self._rtx_fn_safe, job_stub)
            person_hds.append(phd)

        # Stage 2: Face 1080p
        face_hd: Path | None = None
        if auto_face_crop:
            proj["stage"] = "Flow HD (2/5) · Extrayendo retrato facial 1080p del Host..."
            proj["progress"] = max(int(proj.get("progress") or 0), 12)
            self._save_project(proj)
            # Detect/crop from the original source first, then upscale only the face crop.
            manual_bbox = cfg.get("face_bbox")
            if manual_bbox is not None:
                face_hd, face_meta = crop_face_bbox_hd_1080(
                    person_srcs[0], work_dir / "face_identity_1080.png", manual_bbox,
                )
            elif bool(cfg.get("require_face_reference", False)):
                face_hd, face_meta = extract_face_hd_1080_if_detected(person_srcs[0], work_dir, self._rtx_fn_safe, job_stub)
                if face_hd is None or face_meta is None:
                    raise RuntimeError("No se detectó un rostro en la imagen original; no se sustituirá por un recorte heurístico.")
            else:
                face_hd, _ = extract_face_hd_1080(person_srcs[0], work_dir, self._rtx_fn_safe, job_stub)
            stable_face_hd = work_dir / "face_identity_1080.png"
            if face_hd.resolve() != stable_face_hd.resolve():
                shutil.copy2(face_hd, stable_face_hd)
                face_hd = stable_face_hd

        # Stage 3: Keyframe HD with Qwen Image 2.1 Turbo
        keyframe_path: Path | None = None
        if generate_keyframe:
            proj["stage"] = "Flow HD (3/5) · Componiendo Keyframe HD de estudio con Qwen Image 2.1 Turbo..."
            proj["progress"] = max(int(proj.get("progress") or 0), 18)
            self._save_project(proj)

            n_hosts = len(person_hds)
            if n_hosts >= 2:
                scene_desc = (
                    "Two podcast hosts seated naturally at the podcast studio desk/table inside Image 1, "
                    "facing studio microphones, warm cinematic podcast lighting, balanced medium-wide two-shot framing. "
                    "Place the first host from Image 2 and the second host from the additional reference image naturally at the table."
                )
            else:
                scene_desc = (
                    "A podcast host seated naturally at the podcast studio desk/set inside Image 1, "
                    "speaking toward a professional studio broadcast microphone, warm cinematic podcast key lighting, "
                    "crisp medium portrait framing ready for lip-sync animation."
                )
            extra_notes = str(proj.get("studio_prompt") or proj.get("topic") or "").strip()
            if extra_notes:
                scene_desc = f"{scene_desc} Studio mood/context: {extra_notes[:180]}"

            kf_prompt, _ = build_flow_hd_prompts(
                scene_desc,
                has_keyframe=True,
                has_face_crop=face_hd is not None,
                extra_people=max(0, n_hosts - 1),
            )
            qwen_refs = [str(scene_hd), str(person_hds[0])]
            if face_hd is not None:
                qwen_refs.append(str(face_hd))
            if len(person_hds) > 1:
                qwen_refs.append(str(person_hds[1]))

            kf_payload = {
                "model_type": "qwen_image_21_7B_turbo",
                "generation_mode": "image",
                "image_mode": 0,
                "prompt": kf_prompt,
                "negative_prompt": "blurry face, deformed eyes, disproportionate body, bad anatomy, plastic skin, low resolution, extra limbs",
                "resolution": _ratio_to_qwen_hd_dims(ratio),
                "num_inference_steps": 8,
                "guidance_scale": 1.0,
                "seed": -1,
                "image_refs": qwen_refs,
            }
            raw_kf = work_dir / "raw_keyframe.png"
            got_kf = self._engine_generate_and_wait(kf_payload, proj["id"], raw_kf, timeout_sec=600)
            if got_kf and got_kf.is_file():
                kf_1080, _ = ensure_hd_1080_image(got_kf, work_dir, "keyframe1080", self._rtx_fn_safe, job_stub)
                pub_kf = pdir / "keyframe_hd.png"
                shutil.copy2(kf_1080, pub_kf)
                keyframe_path = pub_kf
            else:
                self._log(proj, "Aviso: Qwen Keyframe HD no respondió; se usará el Host HD directamente.")

        assets = {
            "scene_hd": str(scene_hd),
            "person_hds": [str(p) for p in person_hds],
            "face_hd": str(face_hd) if face_hd else "",
            "keyframe_path": str(keyframe_path) if keyframe_path else "",
            "need_keyframe": generate_keyframe,
        }
        proj["flow_hd_assets"] = assets
        self._save_project(proj)
        return assets

    def generate_keyframe_preview(self, owner: str, project_id: str) -> dict[str, Any]:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            raise ValueError("Proyecto no encontrado.")
        self._ensure_flow_hd_assets(proj, force_regenerate=True)
        proj["stage"] = "Keyframe HD listo para revisión"
        self._save_project(proj)
        return self._public_project(proj)

    # ---------- Audio Upload & Word-Boundary Window Slicing ----------

    def _transcribe_words_local(self, audio_path: Path) -> list[dict[str, Any]]:
        """Transcribe audio in CPU with faster-whisper-small and return word timestamps."""
        model_dir = self._find_whisper_model()
        if not model_dir:
            return []
        py_bin = str(self.engine_app_dir / "env" / "bin" / "python")
        if not Path(py_bin).is_file():
            return []

        inline_code = (
            "import json, sys\n"
            "from faster_whisper import WhisperModel\n"
            "model_dir, audio_path = sys.argv[1], sys.argv[2]\n"
            "m = WhisperModel(model_dir, device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)\n"
            "segs, info = m.transcribe(audio_path, task='transcribe', beam_size=1, vad_filter=True, word_timestamps=True)\n"
            "words = []\n"
            "for s in segs:\n"
            "    if getattr(s, 'words', None):\n"
            "        for w in s.words:\n"
            "            txt = (w.word or '').strip()\n"
            "            if txt:\n"
            "                words.append({'word': txt, 'start': float(w.start), 'end': float(w.end)})\n"
            "    else:\n"
            "        txt = (s.text or '').strip()\n"
            "        if txt:\n"
            "            words.append({'word': txt, 'start': float(s.start), 'end': float(s.end)})\n"
            "print(json.dumps({'words': words, 'language': str(getattr(info, 'language', '') or '')}, ensure_ascii=False))\n"
        )
        try:
            proc = subprocess.run(
                [py_bin, "-c", inline_code, str(model_dir), str(audio_path)],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout.strip().splitlines()[-1])
                words = data.get("words") or []
                return [w for w in words if isinstance(w, dict) and w.get("word")]
        except Exception:
            pass
        return []

    def _split_audio_by_word_windows(
        self,
        src_audio: Path,
        pdir: Path,
        max_window_sec: float,
    ) -> list[dict[str, Any]]:
        """Slice uploaded audio into windows <= max_window_sec without cutting inside any word."""
        total_dur = self._probe_duration(src_audio)
        if total_dur <= 0.1:
            raise ValueError("El archivo de audio está vacío o no se pudo leer.")

        # Convert to clean 44.1kHz WAV once so sample-accurate slicing is exact
        master_wav = pdir / "uploaded_master.wav"
        conv = subprocess.run(
            [
                self._ffmpeg_bin(), "-y",
                "-i", str(src_audio),
                "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "1",
                str(master_wav),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if conv.returncode != 0 or not master_wav.is_file():
            raise RuntimeError("FFmpeg no pudo convertir el audio subido a WAV.")

        words = self._transcribe_words_local(master_wav)
        chunks: list[dict[str, Any]] = []

        if words:
            cur_start = 0.0
            cur_words: list[dict[str, Any]] = []
            for idx, w in enumerate(words):
                w_start = max(0.0, float(w["start"]))
                w_end = max(w_start + 0.05, float(w["end"]))
                if not cur_words:
                    # If first word starts late (>1.5s), start close to it to avoid dead silence
                    if idx == 0 and w_start > 1.2:
                        cur_start = max(0.0, w_start - 0.25)
                    cur_words.append(w)
                    continue

                projected_dur = w_end - cur_start
                if projected_dur <= max_window_sec:
                    cur_words.append(w)
                else:
                    # Cut cleanly in the silence/gap between last word in window and current word
                    prev_end = float(cur_words[-1]["end"])
                    gap = max(0.0, w_start - prev_end)
                    cut_point = prev_end + min(0.12, gap * 0.5)
                    if cut_point - cur_start > max_window_sec:
                        cut_point = min(cur_start + max_window_sec, prev_end + 0.02)
                    chunks.append({
                        "start": cur_start,
                        "end": max(cur_start + 0.6, cut_point),
                        "text": " ".join(str(x["word"]).strip() for x in cur_words).strip(),
                    })
                    cur_start = cut_point
                    cur_words = [w]

            if cur_words:
                last_end = min(total_dur, float(cur_words[-1]["end"]) + 0.25)
                # If last word alone exceeded max_window_sec, cap safely
                if last_end - cur_start > max_window_sec:
                    last_end = cur_start + max_window_sec
                chunks.append({
                    "start": cur_start,
                    "end": max(cur_start + 0.6, last_end),
                    "text": " ".join(str(x["word"]).strip() for x in cur_words).strip(),
                })
        else:
            # Fallback: silence-aware fixed windows around max_window_sec
            cursor = 0.0
            while cursor < total_dur - 0.15:
                end = min(total_dur, cursor + max_window_sec)
                chunks.append({
                    "start": cursor,
                    "end": end,
                    "text": f"Bloque de audio {len(chunks) + 1}",
                })
                cursor = end

        segments: list[dict[str, Any]] = []
        for idx, ch in enumerate(chunks, 1):
            seg_wav = pdir / f"seg_{idx:03d}.wav"
            dur = max(0.5, float(ch["end"]) - float(ch["start"]))
            fade_out_start = max(0.0, dur - 0.015)
            af = f"afade=t=in:st=0:d=0.012,afade=t=out:st={fade_out_start:.3f}:d=0.012"
            subprocess.run(
                [
                    self._ffmpeg_bin(), "-y",
                    "-ss", f"{ch['start']:.3f}",
                    "-t", f"{dur:.3f}",
                    "-i", str(master_wav),
                    "-af", af,
                    "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "1",
                    str(seg_wav),
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            real_dur = self._probe_duration(seg_wav) or dur
            segments.append({
                "index": idx,
                "camera_index": 0,
                "text": ch["text"],
                "motion_prompt_en": "The podcast host speaks naturally into the studio microphone with expressive facial movement and subtle hand gestures",
                "audio_file": seg_wav.name,
                "audio_duration": round(real_dur, 2),
                "status": "audio_ready",
            })
        return segments

    def create_plan_from_audio(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        """Create a Podcast project from an uploaded audio, sliced into H3/LTX windows without cutting words."""
        audio_path_str = str(body.get("audio_path") or "").strip()
        if not audio_path_str or not Path(audio_path_str).is_file():
            raise ValueError("Debes subir primero el archivo de audio para el guiado.")

        idempotency_key = str(body.get("idempotency_key") or "").strip()
        request_fingerprint = hashlib.sha256(
            json.dumps({k: v for k, v in body.items() if k != "idempotency_key"}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
        ).hexdigest()
        if idempotency_key:
            for project_dir in self.projects_dir.iterdir() if self.projects_dir.is_dir() else []:
                prior = self._load_project(project_dir.name)
                if not prior or prior.get("owner") != owner or prior.get("idempotency_key") != idempotency_key:
                    continue
                if prior.get("request_fingerprint") != request_fingerprint:
                    raise ValueError("idempotency_key ya está asociado a una solicitud distinta.")
                return self._public_project(prior)

        video_model = str(body.get("video_model") or "minimax_h3_ref2va_fused_turbo")
        if video_model not in PODCAST_VIDEO_MODEL_MAP:
            video_model = "minimax_h3_ref2va_fused_turbo"
        model_cfg = PODCAST_VIDEO_MODEL_MAP[video_model]

        ratio = str(body.get("ratio") or "16:9")
        if ratio not in PODCAST_RATIOS:
            ratio = "16:9"

        project_id = f"pod_{uuid.uuid4().hex[:10]}"
        pdir = self._project_dir(project_id)
        scene_path, person_paths = self._resolve_visual_inputs(owner, body, pdir)

        src_audio = Path(audio_path_str)
        saved_audio = pdir / f"uploaded_source{src_audio.suffix or '.wav'}"
        if src_audio.resolve() != saved_audio.resolve():
            shutil.copy2(src_audio, saved_audio)

        # Ref2VA Fused ships a native 243-frame (~10.1s) window. Keep each
        # guided audio section under 10s; other H3 variants retain 124 frames.
        max_win = float(model_cfg.get("audio_window_seconds") or (4.80 if model_cfg["engine"] == "h3" else 9.50))
        segments = self._split_audio_by_word_windows(saved_audio, pdir, max_win)

        flow_hd_cfg = {
            "enabled": bool(body.get("flow_hd", True)),
            "auto_face_crop": bool(body.get("auto_face_crop", True)),
            "require_face_reference": bool(body.get("require_face_reference", False)),
            "generate_keyframe": bool(body.get("generate_keyframe", True)),
            "realism_lora": bool(body.get("realism_lora", True)),
            "crossview_lora": bool(body.get("crossview_lora", False)),
            "final_rtx_scale": str(body.get("final_rtx_scale") if body.get("final_rtx_scale") is not None else "1.5"),
        }

        title = str(body.get("title") or src_audio.stem or "Podcast desde Audio").strip()[:90]
        proj = {
            "id": project_id,
            "owner": owner,
            "idempotency_key": idempotency_key,
            "request_fingerprint": request_fingerprint,
            "title": title,
            "topic": str(body.get("topic") or title),
            "studio_prompt": str(body.get("notes") or ""),
            "audio_mode": "upload",
            "uploaded_audio_path": str(saved_audio),
            "host_id": str(body.get("host_id") or ""),
            "scene_path": str(scene_path),
            "person_paths": [str(p) for p in person_paths],
            "flow_hd": flow_hd_cfg,
            "flow_hd_assets": {},
            "voice_id": "",
            "voice_name": "Audio subido (guiado directo)",
            "video_model": video_model,
            "video_model_name": model_cfg["name"],
            "ratio": ratio,
            "resolution": str(body.get("resolution") or "720p"),
            "chain_last_frame": bool(body.get("chain_last_frame", True)),
            "gpu_id": int(body["gpu_id"]) if str(body.get("gpu_id", "")).isdigit() else None,
            "steps": int(body["steps"]) if str(body.get("steps") or "").isdigit() else None,
            "clip_seconds": float(body.get("clip_seconds") or model_cfg["clip_seconds"]),
            "upscale_final": bool(flow_hd_cfg["final_rtx_scale"]),
            "segments": segments,
            "completed_clips": 0,
            "status": "planned",
            "progress": 0,
            "stage": f"Audio seccionado en {len(segments)} ventanas sin cortar palabras · Listo para producir",
            "logs": [f"Audio '{src_audio.name}' seccionado en {len(segments)} bloques (máx. {max_win:.1f}s c/u)."],
            "created_at": _now_iso(),
        }
        self._save_project(proj)
        return self._public_project(proj)

    # ---------- Script Planning (OmniVoice Chunk Mode, speed=1.0) ----------

    def _split_manual_script_to_windows(self, raw_text: str, words_per_clip: int) -> list[dict[str, Any]]:
        """Split a user-provided script into window-sized chunks without cutting words."""
        clean = re.sub(r"\s+", " ", (raw_text or "").strip())
        if not clean:
            raise ValueError("El guion está vacío.")
        words = clean.split(" ")
        segments: list[dict[str, Any]] = []
        cur: list[str] = []
        for w in words:
            cur.append(w)
            ends_sentence = w.endswith((".", "!", "?", "…"))
            if len(cur) >= words_per_clip or (ends_sentence and len(cur) >= max(6, words_per_clip - 4)):
                segments.append({
                    "index": len(segments) + 1,
                    "camera_index": 0,
                    "text": " ".join(cur).strip(),
                    "motion_prompt_en": "The podcast host speaks naturally into the studio microphone with expressive facial movement and subtle gestures",
                    "status": "pending",
                })
                cur = []
        if cur:
            segments.append({
                "index": len(segments) + 1,
                "camera_index": 0,
                "text": " ".join(cur).strip(),
                "motion_prompt_en": "The podcast host speaks naturally into the studio microphone with natural warmth",
                "status": "pending",
            })
        return segments

    def _generate_script_plan(
        self,
        *,
        topic: str,
        tone: str,
        duration_minutes: int,
        extra_notes: str,
        model_cfg: dict[str, Any],
        n_hosts: int,
    ) -> dict[str, Any]:
        clip_sec = float(model_cfg["clip_seconds"])
        words_per_clip = int(model_cfg["words_per_clip"])
        total_sec = max(25, int(duration_minutes) * 60)
        n_clips = max(4, int(math.ceil(total_sec / clip_sec)))
        tone_label = next((t["label"] for t in PODCAST_TONES if t["id"] == tone), tone)

        system_prompt = (
            "Eres un showrunner y guionista profesional de video-podcasts en español. "
            "Tu trabajo es desarrollar un tema en un monólogo o charla hablada natural, profunda, enganchadora "
            "y perfectamente dividida en bloques cortos para sincronización labial (Lip-Sync). "
            "Responde ÚNICAMENTE con un JSON válido."
        )
        user_prompt = (
            f"TEMA DEL PODCAST: {topic}\n"
            f"TONO: {tone_label}\n"
            f"HOSTS EN ESCENA: {n_hosts}\n"
            f"INDICACIONES EXTRA: {extra_notes or 'Ninguna'}\n"
            f"NÚMERO EXACTO DE BLOQUES: {n_clips}\n"
            f"PALABRAS POR BLOQUE: entre {max(7, words_per_clip - 2)} y {words_per_clip + 1} palabras "
            f"(CRÍTICO: cada bloque debe durar máximo {clip_sec:.1f}s al hablarse natural).\n\n"
            "Devuelve JSON con esta estructura exacta:\n"
            "{\n"
            '  "title": "Título atractivo del episodio",\n'
            '  "hook": "Frase resumen del gancho inicial",\n'
            '  "segments": [\n'
            '    {"index": 1, "text": "Texto hablado natural en español...", "motion_prompt_en": "Host speaks expressively into studio mic with subtle hand gesture"}\n'
            "  ]\n"
            "}\n"
            f"Asegúrate de generar exactamente {n_clips} bloques fluidos y continuos."
        )

        parsed = self._call_openai_json(system_prompt, user_prompt, max_tokens=min(12000, max(2500, n_clips * 95)))
        if parsed and isinstance(parsed.get("segments"), list) and len(parsed["segments"]) >= 2:
            raw_segs = parsed["segments"]
            clean_segs = []
            for idx, s in enumerate(raw_segs, 1):
                txt = re.sub(r"\s+", " ", str(s.get("text") or "").strip())
                if not txt:
                    continue
                # Enforce the selected audio-window word ceiling at OmniVoice speed=1.0.
                w_list = txt.split(" ")
                if len(w_list) > words_per_clip + 2:
                    txt = " ".join(w_list[: words_per_clip + 2])
                clean_segs.append({
                    "index": len(clean_segs) + 1,
                    "camera_index": 0,
                    "text": txt,
                    "motion_prompt_en": str(s.get("motion_prompt_en") or "The podcast host speaks naturally into the studio microphone with subtle gestures").strip(),
                    "status": "pending",
                })
            if clean_segs:
                return {
                    "title": str(parsed.get("title") or topic[:64]).strip(),
                    "hook": str(parsed.get("hook") or "").strip(),
                    "segments": clean_segs,
                }

        # Fallback offline splitter
        fallback_sentences = [
            f"Hoy vamos a hablar de {topic}, un tema que cambia por completo nuestra perspectiva.",
            "Muchas veces pensamos que todo está definido, pero la realidad nos sorprende cada día.",
            "Lo más importante no es lo que pasa afuera, sino cómo decides responder con claridad.",
            "Cuando aplicas esto en tu vida diaria, notas resultados reales desde la primera semana.",
            "Cuéntame qué opinas de este enfoque en los comentarios y seguimos en el próximo episodio.",
        ]
        fallback_script = ""
        while len(fallback_script.split()) < n_clips * words_per_clip + words_per_clip:
            fallback_script = (fallback_script + " " + " ".join(fallback_sentences)).strip()
        segs = self._split_manual_script_to_windows(fallback_script, words_per_clip)[:n_clips]
        for idx, seg in enumerate(segs, 1):
            seg.update({
                "index": idx,
                "camera_index": 0,
                "motion_prompt_en": "The podcast host speaks naturally into the studio microphone with calm gestures",
                "status": "pending",
            })
        return {"title": topic[:70], "hook": topic[:120], "segments": segs}

    def create_plan(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        topic = str(body.get("topic") or "").strip()
        manual_script = str(body.get("manual_script") or "").strip()
        if not topic and not manual_script:
            raise ValueError("Escribe el tema del podcast o pega un guion.")

        idempotency_key = str(body.get("idempotency_key") or "").strip()
        if idempotency_key:
            for project_dir in self.projects_dir.iterdir() if self.projects_dir.is_dir() else []:
                prior = self._load_project(project_dir.name)
                if not prior or prior.get("owner") != owner or prior.get("idempotency_key") != idempotency_key:
                    continue
                requested = dict(body)
                requested.pop("idempotency_key", None)
                if prior.get("request_fingerprint") != hashlib.sha256(
                    json.dumps(requested, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
                ).hexdigest():
                    raise ValueError("idempotency_key ya está asociado a una solicitud distinta.")
                return self._public_project(prior)

        voice_id = str(body.get("voice_id") or "").strip()
        if not voice_id:
            raise ValueError("Selecciona o clona una voz OmniVoice.")
        voices = self.voice_profiles_fn(owner)
        voice_obj = next((v for v in voices if v.get("id") == voice_id), None)
        if not voice_obj:
            raise ValueError("La voz seleccionada no existe.")

        video_model = str(body.get("video_model") or "minimax_h3_ref2va_fused_turbo")
        if video_model not in PODCAST_VIDEO_MODEL_MAP:
            video_model = "minimax_h3_ref2va_fused_turbo"
        model_cfg = PODCAST_VIDEO_MODEL_MAP[video_model]
        clip_seconds = float(body.get("clip_seconds") or model_cfg["clip_seconds"])
        if not math.isfinite(clip_seconds) or not 2.0 <= clip_seconds <= float(model_cfg["max_clip_seconds"]):
            raise ValueError(f"clip_seconds debe estar entre 2 y {model_cfg['max_clip_seconds']} para este modelo.")
        model_cfg = {**model_cfg, "words_per_clip": min(
            int(model_cfg.get("words_per_clip") or 24),
            max(5, min(40, round(clip_seconds * 2.5))),
        )}

        ratio = str(body.get("ratio") or "16:9")
        if ratio not in PODCAST_RATIOS:
            ratio = "16:9"
        tone = str(body.get("tone") or "conversacional")
        duration_minutes = max(1, min(10, int(body.get("duration_minutes") or 2)))
        extra_notes = str(body.get("notes") or "").strip()

        project_id = f"pod_{uuid.uuid4().hex[:10]}"
        pdir = self._project_dir(project_id)
        scene_path, person_paths = self._resolve_visual_inputs(owner, body, pdir)

        if manual_script:
            segments = self._split_manual_script_to_windows(manual_script, int(model_cfg["words_per_clip"]))
            plan = {"title": (topic or "Podcast Personalizado")[:80], "hook": "", "segments": segments}
        else:
            plan = self._generate_script_plan(
                topic=topic,
                tone=tone,
                duration_minutes=duration_minutes,
                extra_notes=extra_notes,
                model_cfg=model_cfg,
                n_hosts=len(person_paths),
            )

        flow_hd_cfg = {
            "enabled": bool(body.get("flow_hd", True)),
            "auto_face_crop": bool(body.get("auto_face_crop", True)),
            "require_face_reference": bool(body.get("require_face_reference", False)),
            "generate_keyframe": bool(body.get("generate_keyframe", True)),
            "realism_lora": bool(body.get("realism_lora", True)),
            "crossview_lora": bool(body.get("crossview_lora", False)),
            "final_rtx_scale": str(body.get("final_rtx_scale") if body.get("final_rtx_scale") is not None else "1.5"),
        }

        proj = {
            "id": project_id,
            "owner": owner,
            "idempotency_key": idempotency_key,
            "request_fingerprint": hashlib.sha256(
                json.dumps({k: v for k, v in body.items() if k != "idempotency_key"}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
            ).hexdigest(),
            "title": plan["title"],
            "hook": plan.get("hook", ""),
            "topic": topic or plan["title"],
            "studio_prompt": extra_notes,
            "audio_mode": "omnivoice",
            "tone": tone,
            "duration_minutes": duration_minutes,
            "host_id": str(body.get("host_id") or ""),
            "scene_path": str(scene_path),
            "person_paths": [str(p) for p in person_paths],
            "flow_hd": flow_hd_cfg,
            "flow_hd_assets": {},
            "voice_id": voice_id,
            "voice_name": voice_obj.get("name", voice_id),
            "video_model": video_model,
            "video_model_name": model_cfg["name"],
            "ratio": ratio,
            "resolution": str(body.get("resolution") or "720p"),
            "chain_last_frame": bool(body.get("chain_last_frame", True)),
            "gpu_id": int(body["gpu_id"]) if str(body.get("gpu_id", "")).isdigit() else None,
            "steps": int(body["steps"]) if str(body.get("steps") or "").isdigit() else None,
            "clip_seconds": clip_seconds,
            "upscale_final": bool(flow_hd_cfg["final_rtx_scale"]),
            "segments": plan["segments"],
            "completed_clips": 0,
            "status": "planned",
            "progress": 0,
            "stage": "Guion por ventanas listo para revisión",
            "logs": [f"Guion generado ({len(plan['segments'])} bloques) con Flow HD + {model_cfg['name']}."],
            "created_at": _now_iso(),
        }
        self._save_project(proj)
        return self._public_project(proj)

    def regenerate_plan(self, owner: str, project_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            raise ValueError("Proyecto no encontrado.")
        if proj.get("status") == "running":
            raise ValueError("No se puede regenerar mientras se produce.")
        if proj.get("audio_mode") == "upload":
            raise ValueError("Este proyecto usa audio subido directamente.")
        body = body or {}
        topic = str(body.get("topic") or proj.get("topic") or "").strip()
        tone = str(body.get("tone") or proj.get("tone") or "conversacional")
        duration_minutes = max(1, min(10, int(body.get("duration_minutes") or proj.get("duration_minutes") or 2)))
        extra_notes = str(body.get("notes") if body.get("notes") is not None else (proj.get("studio_prompt") or "")).strip()
        video_model = str(body.get("video_model") or proj.get("video_model") or "minimax_h3_ref2va_fused_turbo")
        model_cfg = PODCAST_VIDEO_MODEL_MAP.get(video_model, PODCAST_VIDEO_MODELS[0])

        plan = self._generate_script_plan(
            topic=topic,
            tone=tone,
            duration_minutes=duration_minutes,
            extra_notes=extra_notes,
            model_cfg=model_cfg,
            n_hosts=len(proj.get("person_paths") or [1]),
        )
        proj["topic"] = topic
        proj["tone"] = tone
        proj["duration_minutes"] = duration_minutes
        proj["studio_prompt"] = extra_notes
        proj["video_model"] = video_model
        proj["video_model_name"] = model_cfg["name"]
        proj["title"] = plan["title"]
        proj["hook"] = plan.get("hook", "")
        proj["segments"] = plan["segments"]
        proj["status"] = "planned"
        proj["progress"] = 0
        proj["stage"] = "Guion regenerado · Listo para revisión"
        self._log(proj, f"Guion regenerado ({len(plan['segments'])} bloques).")
        self._save_project(proj)
        return self._public_project(proj)

    def update_project(self, owner: str, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            raise ValueError("Proyecto no encontrado.")
        if proj.get("status") == "running":
            raise ValueError("No se puede editar mientras se produce.")
        if "title" in body:
            proj["title"] = str(body["title"] or proj["title"]).strip()
        if "video_model" in body and body["video_model"] in PODCAST_VIDEO_MODEL_MAP:
            proj["video_model"] = body["video_model"]
            proj["video_model_name"] = PODCAST_VIDEO_MODEL_MAP[body["video_model"]]["name"]
        if "ratio" in body and body["ratio"] in PODCAST_RATIOS:
            proj["ratio"] = body["ratio"]
        if "steps" in body:
            proj["steps"] = int(body["steps"]) if str(body.get("steps") or "").isdigit() else None
        if isinstance(body.get("flow_hd"), dict):
            proj["flow_hd"] = {**(proj.get("flow_hd") or {}), **body["flow_hd"]}
        if isinstance(body.get("segments"), list):
            updated = []
            for idx, item in enumerate(body["segments"], 1):
                txt = str(item.get("text") or "").strip()
                if not txt:
                    continue
                seg_obj = {
                    "index": len(updated) + 1,
                    "camera_index": int(item.get("camera_index") or 0),
                    "text": txt,
                    "motion_prompt_en": str(item.get("motion_prompt_en") or "The podcast host speaks naturally into the studio microphone").strip(),
                    "status": str(item.get("status") or "pending"),
                }
                if item.get("audio_file"):
                    seg_obj["audio_file"] = str(item["audio_file"])
                if item.get("audio_duration"):
                    seg_obj["audio_duration"] = float(item["audio_duration"])
                updated.append(seg_obj)
            if updated:
                proj["segments"] = updated
        self._save_project(proj)
        return self._public_project(proj)

    def _log(self, proj: dict[str, Any], message: str) -> None:
        logs = proj.setdefault("logs", [])
        logs.append(f"[{time.strftime('%H:%M:%S')}] {message}")
        if len(logs) > 80:
            proj["logs"] = logs[-80:]

    # ---------- OmniVoice Synthesis (ALWAYS speed=1.0) ----------

    def _synthesize_segment_audio(
        self,
        owner: str,
        voice_profile: dict[str, Any],
        text: str,
        out_wav: Path,
    ) -> Path:
        """Synthesize segment WAV with OmniVoice at natural speed=1.0 (never accelerated/slowed)."""
        txt_hash_file = out_wav.with_suffix(".txt")
        if out_wav.is_file() and out_wav.stat().st_size > 10240 and txt_hash_file.is_file():
            if txt_hash_file.read_text(encoding="utf-8").strip() == text.strip():
                return out_wav

        omni_py_path = self.omnivoice_runtime_dir / ".venv" / "bin" / "python"
        if not omni_py_path.is_file():
            omni_py_path = self.omnivoice_runtime_dir / "bin" / "python"
        if not omni_py_path.is_file():
            raise RuntimeError("Entorno OmniVoice no encontrado.")
        omni_py = str(omni_py_path)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        txt_file = out_wav.with_suffix(".input.txt")
        txt_file.write_text(text.strip(), encoding="utf-8")

        env = dict(os.environ)
        env["CUDA_VISIBLE_DEVICES"] = str(self.active_gpu_fn())
        lang = str(voice_profile.get("language") or "Spanish")

        if voice_profile.get("kind") == "design":
            inst_file = out_wav.with_suffix(".inst.txt")
            inst_file.write_text(str(voice_profile.get("instruction") or ""), encoding="utf-8")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--instruction-file", str(inst_file),
                "--text-file", str(txt_file),
                "--language", lang,
                "--seed", str(int(voice_profile.get("seed") or 42)),
                "--output", str(out_wav),
            ]
        else:
            ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=voice_profile.get("reference_id") or "")
            if not ref_path or not ref_path.is_file():
                raise RuntimeError("No se encontró el audio de referencia de la voz seleccionada.")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--reference", str(ref_path),
                "--reference-text", str(voice_profile.get("reference_text") or ""),
                "--text-file", str(txt_file),
                "--language", lang,
                "--output", str(out_wav),
            ]

        last_err = ""
        timeout_sec = _omnivoice_segment_timeout_seconds(text)
        for _ in range(3):
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec, env=env)
            except subprocess.TimeoutExpired as exc:
                partial = exc.stdout or exc.stderr or ""
                if isinstance(partial, bytes):
                    partial = partial.decode("utf-8", "replace")
                progress_text = next(
                    (line.split(maxsplit=2)[-1] for line in reversed(str(partial).splitlines()) if line.startswith("FEYMAN_PROGRESS ")),
                    "",
                )
                suffix = f" Último estado: {progress_text}." if progress_text else ""
                raise RuntimeError(
                    f"OmniVoice no terminó el audio de {out_wav.stem} en {timeout_sec}s.{suffix}"
                ) from None
            if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 10240:
                txt_hash_file.write_text(text.strip(), encoding="utf-8")
                return out_wav
            last_err = (proc.stderr or proc.stdout or "error OmniVoice").strip()[-400:]
            time.sleep(2.5)
        raise RuntimeError(f"OmniVoice falló al sintetizar segmento: {last_err}")

    def _synthesize_bounded_audio_segment(
        self,
        owner: str,
        voice_profile: dict[str, Any],
        text: str,
        pdir: Path,
        stem: str,
        max_duration_sec: float,
        depth: int = 0,
    ) -> list[tuple[str, Path, float]]:
        """Synthesize complete words and subdivide text until each WAV fits one video window."""
        wav_path = pdir / f"{stem}.wav"
        self._synthesize_segment_audio(owner, voice_profile, text, wav_path)
        duration = float(self._probe_duration(wav_path) or 0.0)
        if not math.isfinite(duration) or duration <= 0.1:
            raise RuntimeError(f"No se pudo medir la duración del audio sintetizado ({stem}).")
        if duration <= max_duration_sec:
            return [(text, wav_path, duration)]
        if depth >= 8:
            raise RuntimeError(
                f"OmniVoice sigue produciendo audio de {duration:.2f}s después de 8 subdivisiones; "
                f"límite por clip {max_duration_sec:.2f}s."
            )
        try:
            left, right = _split_audio_text_at_word_boundary(text)
        except ValueError as exc:
            raise RuntimeError(
                f"Una palabra sintetizada dura {duration:.2f}s y excede el máximo de {max_duration_sec:.2f}s."
            ) from exc
        return (
            self._synthesize_bounded_audio_segment(owner, voice_profile, left, pdir, f"{stem}_a", max_duration_sec, depth + 1)
            + self._synthesize_bounded_audio_segment(owner, voice_profile, right, pdir, f"{stem}_b", max_duration_sec, depth + 1)
        )

    def _compute_video_frames(self, engine: str, fps: int, audio_dur: float, max_sec: float, model_id: str = "") -> int:
        dur = max(2.0, min(max_sec, audio_dur + 0.12))
        if engine == "ltx":
            raw = int(math.ceil(dur * fps))
            k = max(3, int(math.ceil((raw - 1) / 8.0)))
            return min(257, k * 8 + 1)
        # Ref2VA Fused ships a 243-frame native window (~10.1s @24fps);
        # other H3 podcast profiles stay within their 124-frame window.
        h3_window_frames = 243 if model_id == "minimax_h3_ref2va_fused_turbo" else 124
        return max(33, min(h3_window_frames, int(math.ceil(dur * fps))))

    def _mux_clip_with_clean_audio(self, raw_video: Path, clean_wav: Path, final_clip: Path, target_w: int, target_h: int, fps: int) -> Path:
        dur = self._probe_duration(clean_wav)
        if dur <= 0:
            dur = self._probe_duration(raw_video) or 4.8
        vf = (
            f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},fps={fps},format=yuv420p"
        )
        cmd = [
            self._ffmpeg_bin(), "-y",
            "-i", str(raw_video),
            "-i", str(clean_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-t", f"{dur + 0.035:.3f}",
            "-movflags", "+faststart",
            str(final_clip),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0 or not final_clip.is_file():
            raise RuntimeError(f"FFmpeg falló al ensamblar clip: {(proc.stderr or '')[-300:]}")
        return final_clip

    # ---------- Production ----------

    def start_production(self, owner: str, project_id: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            raise ValueError("Proyecto no encontrado.")
        if proj.get("status") == "running":
            active_thread = self._running_threads.get(project_id)
            if active_thread is not None and active_thread.is_alive():
                return self._public_project(proj)
            # A persisted running state without a live worker means the process
            # stopped between requests; allow the normal idempotent worker to resume.
            proj["status"] = "interrupted"
            proj["stage"] = "Reanudando trabajo persistente después de interrupción..."
        body = body or {}
        requested_model = str(body.get("video_model") or "").strip()
        if requested_model:
            if requested_model not in PODCAST_VIDEO_MODEL_MAP:
                raise ValueError(f"Modelo de video desconocido para Podcast Studio: {requested_model}.")
            if requested_model != proj.get("video_model"):
                selected_cfg = PODCAST_VIDEO_MODEL_MAP[requested_model]
                proj["video_model"] = requested_model
                proj["video_model_name"] = selected_cfg["name"]
                proj["clip_seconds"] = float(body.get("clip_seconds") or selected_cfg["clip_seconds"])
                proj["steps"] = int(body["steps"]) if str(body.get("steps") or "").isdigit() else selected_cfg.get("steps")
                self._log(proj, f"Modelo seleccionado al producir: {requested_model} ({selected_cfg['name']}).")
        if "ratio" in body and body["ratio"] in PODCAST_RATIOS:
            proj["ratio"] = body["ratio"]
        if "steps" in body:
            proj["steps"] = int(body["steps"]) if str(body.get("steps") or "").isdigit() else PODCAST_VIDEO_MODEL_MAP[proj["video_model"]].get("steps")
        if not (proj.get("segments") or []):
            raise ValueError("El proyecto no tiene bloques de audio/guion.")

        voice_obj: dict[str, Any] | None = None
        if proj.get("audio_mode") != "upload":
            voices = self.voice_profiles_fn(owner)
            voice_obj = next((v for v in voices if v.get("id") == proj.get("voice_id")), None)
            if not voice_obj:
                raise ValueError("No se encontró la voz OmniVoice configurada.")

        self._cancel_flags.discard(project_id)
        proj["status"] = "running"
        proj["progress"] = 2
        proj["stage"] = "Iniciando pipeline Flow HD + Lip-Sync..."
        proj["error"] = ""
        self._save_project(proj)

        th = threading.Thread(
            target=self._produce_worker,
            args=(owner, project_id, voice_obj),
            daemon=True,
        )
        self._running_threads[project_id] = th
        th.start()
        return self._public_project(proj)

    def cancel_production(self, owner: str, project_id: str) -> dict[str, Any]:
        proj = self._load_project(project_id)
        if not proj or proj.get("owner") != owner:
            raise ValueError("Proyecto no encontrado.")
        self._cancel_flags.add(project_id)
        proj["status"] = "cancelled"
        proj["stage"] = "Producción cancelada por el usuario"
        self._save_project(proj)
        return self._public_project(proj)

    def _produce_worker(self, owner: str, project_id: str, voice_profile: dict[str, Any] | None) -> None:
        proj = self._load_project(project_id)
        if not proj:
            return
        pdir = self._project_dir(project_id)
        pdir.mkdir(parents=True, exist_ok=True)
        model_id = str(proj.get("video_model") or "minimax_h3_ref2va_fused_turbo")
        model_cfg = PODCAST_VIDEO_MODEL_MAP.get(model_id, PODCAST_VIDEO_MODELS[0])
        engine = model_cfg["engine"]
        fps = int(model_cfg["fps"])
        max_clip_sec = min(
            float(model_cfg["max_clip_seconds"]),
            float(proj.get("clip_seconds") or model_cfg["max_clip_seconds"]),
        )
        ratio = str(proj.get("ratio") or "16:9")
        ratio_cfg = PODCAST_RATIOS.get(ratio, PODCAST_RATIOS["16:9"])
        requested_resolution = str(proj.get("resolution") or "720p")
        if requested_resolution not in {"480p", "580p", "720p", "1080p"}:
            raise ValueError("resolution debe ser 480p, 580p, 720p o 1080p.")
        gen_res = _ratio_and_preset_to_dims(ratio, requested_resolution) if engine == "h3" else ratio_cfg["ltx_res"]
        chain_last_frame = bool(proj.get("chain_last_frame", True))
        target_w, target_h = int(ratio_cfg["w"]), int(ratio_cfg["h"])
        segments = proj.get("segments") or []
        total = len(segments)
        flow_cfg = dict(proj.get("flow_hd") or {})

        try:
            # --- FASE 1: Flow HD Visual Prep (1080p RTX SR + Face 1080p + Qwen Keyframe HD) ---
            assets = self._ensure_flow_hd_assets(proj, force_regenerate=False)
            scene_hd = assets["scene_hd"]
            person_hds = assets["person_hds"]
            face_hd = assets.get("face_hd") or ""
            keyframe_path = assets.get("keyframe_path") or ""
            if engine == "h3" and bool(proj.get("flow_hd", {}).get("require_face_reference", False)):
                if not face_hd or not Path(face_hd).is_file():
                    raise RuntimeError("Flow HD no produjo la referencia facial requerida; se cancela sin fallback.")

            if project_id in self._cancel_flags:
                return

            # --- FASE 2: Audio por bloque ---
            wav_paths: dict[int, Path] = {}
            wav_durs: dict[int, float] = {}

            if proj.get("audio_mode") == "upload":
                proj["stage"] = f"Audio guiado · Verificando {total} ventanas cortadas sin romper palabras..."
                proj["progress"] = 24
                self._save_project(proj)
                for seg in segments:
                    seg_num = int(seg["index"])
                    wf = pdir / str(seg.get("audio_file") or f"seg_{seg_num:03d}.wav")
                    if not wf.is_file():
                        raise RuntimeError(f"Falta el archivo de audio del bloque #{seg_num}.")
                    dur = self._probe_duration(wf) or float(model_cfg["clip_seconds"])
                    wav_paths[seg_num] = wf
                    wav_durs[seg_num] = dur
                    seg["audio_duration"] = round(dur, 2)
                    seg["status"] = "audio_ready"
            else:
                if not voice_profile:
                    raise RuntimeError("Falta perfil de voz OmniVoice.")
                source_segments = list(segments)
                source_total = len(source_segments)
                max_audio_sec = max(
                    1.0,
                    min(max_clip_sec - 0.25, float(proj.get("clip_seconds") or model_cfg["clip_seconds"]) - 0.15),
                )
                proj["stage"] = f"Sintetizando {source_total} bloques con OmniVoice (speed=1.0)..."
                self._save_project(proj)
                self._log(proj, f"Sintetizando {source_total} bloques con OmniVoice (speed=1.0; máx. {max_audio_sec:.2f}s por clip H3).")
                expanded_segments: list[dict[str, Any]] = []
                for idx, seg in enumerate(source_segments):
                    if project_id in self._cancel_flags:
                        return
                    proj["progress"] = 8 + int(12 * idx / max(1, source_total))
                    proj["stage"] = f"Sintetizando audio OmniVoice {idx + 1}/{source_total}..."
                    self._save_project(proj)
                    source_seg_num = int(seg["index"])
                    pieces = self._synthesize_bounded_audio_segment(
                        owner,
                        voice_profile,
                        str(seg.get("text") or "").strip(),
                        pdir,
                        f"seg_{source_seg_num:03d}",
                        max_audio_sec,
                    )
                    if len(pieces) > 1:
                        self._log(
                            proj,
                            f"Bloque de guion #{source_seg_num:03d} subdividido en {len(pieces)} ventanas "
                            f"para respetar el límite de {max_audio_sec:.2f}s sin cortar palabras.",
                        )
                    for piece_text, wav_file, dur in pieces:
                        seg_num = len(expanded_segments) + 1
                        piece_seg = dict(seg)
                        piece_seg.update({
                            "index": seg_num,
                            "text": piece_text,
                            "audio_file": wav_file.name,
                            "audio_duration": round(dur, 2),
                            "status": "audio_ready",
                        })
                        expanded_segments.append(piece_seg)
                        wav_paths[seg_num] = wav_file
                        wav_durs[seg_num] = dur
                    proj["progress"] = 20 + int(12 * (idx + 1) / max(1, source_total))
                    proj["stage"] = f"Audio OmniVoice {idx + 1}/{source_total} listo"
                    self._save_project(proj)
                segments = expanded_segments
                total = len(segments)
                proj["segments"] = segments
                if total != source_total:
                    self._log(proj, f"Audio preparado en {total} ventanas dentro del máximo del modelo (guion original: {source_total}).")
                    self._save_project(proj)

            # --- FASE 3: Clips Lip-Sync con Flow HD (H3 Ref2VA / H3 Frames / LTX-2.5 MSR) ---
            engine_urls = [u.rstrip("/") for u in (self.engine_urls_fn() or []) if u]
            if not engine_urls:
                engine_urls = [str(self.engine_url_fn()).rstrip("/")]
            engine_gpu_ids = list(self.engine_gpu_ids_fn() or range(len(engine_urls)))
            if len(engine_gpu_ids) != len(engine_urls):
                engine_gpu_ids = list(range(len(engine_urls)))
            max_workers = min(3, len(engine_urls)) if (len(engine_urls) >= 2 and self._mem_available_gb() >= 18.0) else 1
            if chain_last_frame:
                # Exact frame chaining is sequential by definition.
                max_workers = 1
            requested_gpu = proj.get("gpu_id")
            if requested_gpu is not None:
                try:
                    requested_gpu = int(requested_gpu)
                    selected_slot = engine_gpu_ids.index(requested_gpu)
                except (ValueError, TypeError) as exc:
                    raise ValueError(f"GPU solicitada no está disponible: {requested_gpu}.") from exc
                engine_urls = [engine_urls[selected_slot]]
                engine_gpu_ids = [requested_gpu]

            proj["stage"] = f"Flow HD (4/5) · Generando {total} clips Lip-Sync ({model_cfg['name']}) en {max_workers} GPU(s)..."
            self._save_project(proj)
            self._log(proj, f"Despachando {total} clips Flow HD + Lip-Sync ({model_id}) en {max_workers} GPU(s).")

            is_h3_omni = bool(model_cfg.get("is_omni_ref")) or ("ref2va" in model_id.lower()) or ("omniref" in model_id.lower())
            h3_refs: list[dict[str, Any]] = []
            if is_h3_omni and bool(flow_cfg.get("require_face_reference", False)):
                if not face_hd or not Path(face_hd).is_file():
                    raise RuntimeError("H3 Ref2VA requiere face_identity_1080.png; no se permite continuar sin identidad facial.")
            if is_h3_omni:
                # Ref2VA's semantic order is stable for every clip:
                # Picture 1 = scene, Picture 2 = host, Picture 3 = face.
                h3_refs = [
                    {"type": "image", "name": "Escenario HD 1080p", "path": scene_hd, "image_intent": "scene"},
                    {"type": "image", "name": "Host HD 1080p", "path": person_hds[0], "image_intent": "identity"},
                ]
                if face_hd:
                    h3_refs.append({"type": "image", "name": "Rostro HD 1080p", "path": face_hd, "image_intent": "identity"})
                for extra_idx, extra_p in enumerate(person_hds[1:], start=2):
                    h3_refs.append({"type": "image", "name": f"Host {extra_idx} HD 1080p", "path": extra_p, "image_intent": "identity"})

            msr_filename = "LTX-2.5-Licon-MSR-V1.safetensors"
            msr_path = self.models_dir / "loras" / "ltx2" / msr_filename
            use_ltx25_msr = model_id.startswith("ltx2_25") and msr_path.is_file()
            h3_dir = self.models_dir / "minimax_h3"
            use_gguf_q2k = (
                (h3_dir / "qwen3vl-32B-MiniMax-H3-Q2_K.gguf").is_file()
                and not (h3_dir / "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors").is_file()
            )

            def render_one_clip(seg: dict[str, Any], slot_idx: int) -> tuple[int, Path, int]:
                seg_num = int(seg["index"])
                final_clip = pdir / f"clip_{seg_num:03d}.mp4"
                if final_clip.is_file() and final_clip.stat().st_size > 30000:
                    return seg_num, final_clip, int(seg.get("gpu_id", engine_gpu_ids[slot_idx % len(engine_urls)]))

                wav_file = wav_paths[seg_num]
                dur = wav_durs[seg_num]
                frames = self._compute_video_frames(engine, fps, dur, max_clip_sec, model_id=model_id)
                if chain_last_frame:
                    if slot_idx == 0:
                        # The first clip must start from the composed studio frame;
                        # later clips continue from the exact prior final frame.
                        start_frame = str(keyframe_path if keyframe_path else person_hds[0])
                    else:
                        prev_seg_num = int(segments[slot_idx - 1]["index"])
                        prev_clip = pdir / f"clip_{prev_seg_num:03d}.mp4"
                        if not prev_clip.is_file():
                            raise RuntimeError(f"Falta clip anterior #{prev_seg_num:03d}; no se sustituirá el fotograma encadenado.")
                        start_frame = str(self._extract_last_video_frame(
                            prev_clip, pdir / "flow_hd_work" / "chain" / f"clip_{seg_num:03d}_start.png"))
                else:
                    start_frame = keyframe_path if keyframe_path else person_hds[0]
                motion_en = str(seg.get("motion_prompt_en") or "The podcast host speaks naturally into the studio microphone with subtle gestures").strip()

                if engine == "ltx":
                    ltx_prompt = (
                        f"{motion_en}, exact lip-sync matching the voice audio, preserving exact face, clothing, "
                        "studio microphone and background set from the starting frame, fixed tripod camera"
                    )
                    v_payload: dict[str, Any] = {
                        "model_type": model_id,
                        "generation_mode": "video",
                        "image_mode": 0,
                        "image_prompt_type": "S",
                        "audio_prompt_type": "A",
                        "image_start": start_frame,
                        "audio_guide": str(wav_file),
                        "prompt": ltx_prompt,
                        "negative_prompt": "blurry, distorted face, warped text, camera shake, jump cut, flicker, mutated hands",
                        "resolution": gen_res,
                        "video_length": frames,
                        "fps": fps,
                        "batch_size": 1,
                        "seed": -1,
                    }
                    if model_id.startswith("ltx2_25"):
                        v_payload["ltx25_video_vae"] = "fast"
                    elif model_id in {"ltx2_22B_10eros", "ltx2_22B_10eros_v14"}:
                        v_payload["ltx25_video_vae"] = "nad"
                    if use_ltx25_msr:
                        msr_refs = [scene_hd, person_hds[0]]
                        if face_hd:
                            msr_refs.append(face_hd)
                        for extra_p in person_hds[1:]:
                            msr_refs.append(extra_p)
                        v_payload["activated_loras"] = [msr_filename]
                        v_payload["loras_multipliers"] = "1.0"
                        v_payload["custom_settings"] = {
                            "ltx25_msr_enabled": True,
                            "ltx25_msr_images": msr_refs[:5],
                            "ltx25_msr_lora_path": str(msr_path),
                            "ltx25_msr_reference_frames": 33,
                        }
                else:
                    if chain_last_frame and bool(flow_cfg.get("require_face_reference", False)):
                        h3_prompt = (
                            f"Continue exactly from image_start without changing the pose or camera. "
                            f"Use <Picture 1> as the exact podcast studio environment and background. "
                            f"Preserve the host and outfit from <Picture 2> and facial identity from <Picture 3>. "
                            f"{motion_en}; exact lip-sync to the supplied audio guide; locked-off fixed tripod camera, no cuts or reframing."
                        )
                    else:
                        _, h3_prompt = build_flow_hd_prompts(
                            f"{motion_en}, exact lip-sync matching the voice audio, fixed tripod studio camera, calm studio lighting",
                            has_keyframe=bool(keyframe_path),
                            has_face_crop=bool(face_hd),
                            extra_people=max(0, len(person_hds) - 1),
                        )
                    active_loras: list[str] = []
                    lora_mults: list[str] = []
                    if bool(flow_cfg.get("realism_lora", True)):
                        active_loras.append("h3-realism-people-t2v-i2v-r2v.safetensors")
                        lora_mults.append("0.65")
                    if bool(flow_cfg.get("crossview_lora", False)):
                        active_loras.append("MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1_3500.safetensors")
                        lora_mults.append("0.75")

                    v_payload = {
                        "model_type": model_id,
                        "generation_mode": "video",
                        "image_mode": 0,
                        "image_prompt_type": "S",
                        "audio_prompt_type": "A",
                        "image_start": start_frame,
                        "audio_guide": str(wav_file),
                        "prompt": h3_prompt,
                        "negative_prompt": "blurry, distorted face, warped text, camera shake, jump cut, flicker, mutated hands",
                        "resolution": gen_res,
                        "video_length": frames,
                        "fps": fps,
                        "override_attention": "sdpa",
                        "batch_size": 1,
                        "seed": -1,
                    }
                    if active_loras:
                        v_payload["activated_loras"] = active_loras
                        v_payload["loras_multipliers"] = " ".join(lora_mults)
                    if is_h3_omni:
                        v_payload["minimax_h3_references"] = h3_refs
                    if model_id == "minimax_h3_ref2va_fused_turbo":
                        v_payload["sliding_window_size"] = 243
                    if use_gguf_q2k:
                        v_payload["minimax_h3_text_encoder"] = "gguf_q2_k"
                    if "fused_turbo" in model_id:
                        v_payload["guidance_scale"] = 1.0

                custom_steps = proj.get("steps")
                if isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50:
                    v_payload["num_inference_steps"] = int(custom_steps)
                elif "fused_turbo" in model_id:
                    v_payload["num_inference_steps"] = 4
                elif "10eros_max" in model_id:
                    v_payload["num_inference_steps"] = 8

                engine_slot = slot_idx % len(engine_urls)
                gpu_idx = engine_gpu_ids[engine_slot]
                target_url = engine_urls[engine_slot]
                raw_clip = pdir / f"raw_{seg_num:03d}.mp4"
                if bool(proj.get("flow_hd", {}).get("require_face_reference", False)):
                    refs = v_payload.get("minimax_h3_references") or []
                    has_face = any(str(ref.get("path") or "") == str(face_hd) and ref.get("image_intent") == "identity" for ref in refs if isinstance(ref, dict))
                    if not has_face or not v_payload.get("image_start") or not v_payload.get("audio_guide"):
                        raise RuntimeError("Payload H3 incompleto: exige referencia facial, image_start y audio_guide simultáneos.")
                wait_sec = _podcast_engine_timeout_seconds(engine, model_id, frames, gen_res)
                got = self._engine_generate_and_wait(
                    v_payload,
                    project_id,
                    raw_clip,
                    timeout_sec=wait_sec,
                    base_url=target_url,
                    raise_on_failure=True,
                )
                if not got or not got.is_file():
                    raise RuntimeError(f"Feyman Engine no devolvió video para el clip #{seg_num}.")
                self._mux_clip_with_clean_audio(got, wav_file, final_clip, target_w, target_h, fps)
                return seg_num, final_clip, gpu_idx

            completed_clips: dict[int, Path] = {}
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(render_one_clip, seg, idx): seg for idx, seg in enumerate(segments)}
                for fut in as_completed(futures):
                    if project_id in self._cancel_flags:
                        return
                    seg = futures[fut]
                    seg_num, clip_path, gpu_idx = fut.result()
                    completed_clips[seg_num] = clip_path
                    with self._lock:
                        seg["status"] = "done"
                        seg["gpu_id"] = gpu_idx
                        proj["completed_clips"] = len(completed_clips)
                        proj["progress"] = 32 + int(56 * len(completed_clips) / max(1, total))
                        proj["stage"] = f"Flow HD (4/5) · Clip Lip-Sync {len(completed_clips)}/{total} completado"
                        self._save_project(proj)
                        self._log(proj, f"Clip #{seg_num:03d} completado ({wav_durs[seg_num]:.1f}s).")

            if project_id in self._cancel_flags:
                return

            # --- FASE 4: Concatenación + RTX VSR Final (Etapa 5 de Flow HD) ---
            proj["stage"] = "Concatenando clips del podcast..."
            proj["progress"] = 90
            self._save_project(proj)

            ordered_clips = [completed_clips[int(s["index"])] for s in segments]
            concat_txt = pdir / "concat_list.txt"
            concat_txt.write_text(
                "\n".join(f"file '{str(c).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for c in ordered_clips) + "\n",
                encoding="utf-8",
            )
            final_mp4 = pdir / "podcast_final.mp4"
            proc_cat = subprocess.run(
                [
                    self._ffmpeg_bin(), "-y",
                    "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                    "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(final_mp4),
                ],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc_cat.returncode != 0 or not final_mp4.is_file():
                raise RuntimeError(f"Error al concatenar podcast final: {(proc_cat.stderr or '')[-300:]}")

            audio_concat_txt = pdir / "audio_concat_list.txt"
            ordered_wavs = [wav_paths[int(s["index"])] for s in segments]
            audio_concat_txt.write_text(
                "\n".join(f"file '{str(c).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for c in ordered_wavs) + "\n",
                encoding="utf-8",
            )
            final_wav = pdir / "podcast_audio.wav"
            proc_wav = subprocess.run(
                [self._ffmpeg_bin(), "-y", "-f", "concat", "-safe", "0", "-i", str(audio_concat_txt),
                 "-vn", "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(final_wav)],
                capture_output=True, text=True, timeout=300,
            )
            if proc_wav.returncode != 0 or not final_wav.is_file():
                raise RuntimeError(f"Error al ensamblar WAV final: {(proc_wav.stderr or '')[-300:]}")

            final_scale_raw = str(flow_cfg.get("final_rtx_scale", "1.5") or "").strip()
            if final_scale_raw in {"1.5", "2", "2.0", "3", "3.0"} and self.rtx_vsr_fn is not None:
                proj["stage"] = f"Flow HD (5/5) · Escalando podcast final ({final_scale_raw}×) con NVIDIA RTX VSR..."
                proj["progress"] = 94
                self._save_project(proj)
                self._log(proj, f"Aplicando RTX VSR {final_scale_raw}× al video final...")
                try:
                    self.rtx_vsr_fn(final_mp4, float(final_scale_raw), {"id": project_id, "gpu_id": self.active_gpu_fn()}, media_type="video")
                except Exception as exc:
                    self._log(proj, f"Aviso RTX VSR omitido ({exc}); se conserva video 720p.")

            final_mp3 = pdir / "podcast_audio.mp3"
            subprocess.run(
                [
                    self._ffmpeg_bin(), "-y",
                    "-i", str(final_mp4),
                    "-vn", "-c:a", "libmp3lame", "-b:a", "192k",
                    str(final_mp3),
                ],
                capture_output=True,
                text=True,
                timeout=300,
            )

            srt_lines = []
            cursor = 0.0
            for idx, seg in enumerate(segments, 1):
                cpath = completed_clips[int(seg["index"])]
                cdur = self._probe_duration(cpath) or wav_durs[int(seg["index"])]
                srt_lines.append(f"{idx}\n{_format_srt_ts(cursor)} --> {_format_srt_ts(cursor + cdur)}\n{seg['text']}\n")
                cursor += cdur
            (pdir / "subtitulos.srt").write_text("\n".join(srt_lines), encoding="utf-8")

            total_dur = self._probe_duration(final_mp4)
            proj["final_duration"] = round(total_dur, 1)
            proj["status"] = "completed"
            proj["stage"] = f"Podcast Flow HD terminado ({total_dur / 60.0:.1f} min · {total} clips)"
            proj["progress"] = 100
            self._save_project(proj)
            self._log(proj, f"Podcast final listo: {final_mp4.name} ({total_dur:.1f}s).")
        except Exception as exc:
            proj["status"] = "failed"
            proj["error"] = str(exc)
            proj["stage"] = f"Error: {exc}"
            self._save_project(proj)
            self._log(proj, f"ERROR: {exc}")
        finally:
            self._running_threads.pop(project_id, None)
