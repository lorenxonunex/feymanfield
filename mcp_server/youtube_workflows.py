"""YouTube & Documentary workflow orchestration for FeymanField MCP Server.

Reuses the existing FeymanField backend pipelines (/api/youtube/shorts/*,
/api/documentaries/*, and /api/generations) via authenticated local user
sessions without duplicating generation logic. Supports:
- Automatic and manual (phase-gated) production modes
- Visual scene review, single-image regeneration, explicit image approval
- Explicit clip generation, single-clip regeneration, and final assembly
- Documentales module (10+ min, Alberto-Dot voice, H3, RTX 3x upscale)
- Per-user permissions, concurrency limits, and SHA-256 deduplication
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, unquote

import httpx

logger = logging.getLogger("feymanfield-mcp.youtube_workflows")

WORKFLOW_TYPES = (
    "Shorts4YouTube",
    "MultiShorts4YouTube",
    "LongVideos4YouTube",
    "MultiLongV4YouTube",
    "Documentales",
)

LONG_DURATIONS = {225, 300, 420, 540, 660}
VALID_RESOLUTIONS = {"480p", "720p", "1080p"}
SHORTS_VALID_RESOLUTIONS = {"480p", "720p"}
VALID_RTX_SCALES = {"": "", "1.5": "1.5", "2": "2", "3": "3"}
VIDEO_MODEL_ALIASES = {
    "h3": "minimax_h3_fused_turbo",
    "h3_fast": "minimax_h3_fused_turbo",
    "minimax_h3": "minimax_h3_fused_turbo",
    "h3_dwd": "minimax_h3_dwd",
    "ltx25": "ltx2_25",
    "ltx-2.5": "ltx2_25",
    "ltx2.5": "ltx2_25",
    "ltx25_dev": "ltx2_25_dev",
    "ltx-2.5-dev": "ltx2_25_dev",
    "ltx2_22b_10eros_v14_gguf_q4_k_m": "ltx2_22B_10eros_v14_gguf_q4_k_m",
    "10eros_v14_gguf": "ltx2_22B_10eros_v14_gguf_q4_k_m",
    "10eros_v14_q4": "ltx2_22B_10eros_v14_gguf_q4_k_m",
    "ltx-2.3 22b 10eros v1.4": "ltx2_22B_10eros_v14_gguf_q4_k_m",
    "ltx-2.3 22b 10eros v1.4 — gguf q4_k_m": "ltx2_22B_10eros_v14_gguf_q4_k_m",
    "ltx-2.3 22b 10eros v1.4 - gguf q4_k_m": "ltx2_22B_10eros_v14_gguf_q4_k_m",
}


class WorkflowError(RuntimeError):
    """Structured workflow validation or execution error."""

    def __init__(self, message: str, *, code: str = "workflow_error", details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


class YouTubeWorkflowManager:
    """Manages YouTube & Documentary workflows, phase control, concurrency, and dedup."""

    def __init__(
        self,
        *,
        data_dir: Path,
        web_url: str,
        make_download_url: Callable[[str], str],
        engine_urls: list[str] | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.web_url = web_url.rstrip("/")
        self.make_download_url = make_download_url
        if engine_urls:
            self.engine_urls = [u.strip().rstrip("/") for u in engine_urls if u.strip()]
        else:
            env_urls = os.getenv("FEYMAN_ENGINE_URLS", "").strip()
            if env_urls:
                self.engine_urls = [u.strip().rstrip("/") for u in env_urls.split(",") if u.strip()]
            else:
                port0 = os.getenv("FEYMAN_ENGINE_PORT", "42014")
                port1 = os.getenv("FEYMAN_ENGINE_PORT_GPU1", "42016")
                self.engine_urls = [f"http://127.0.0.1:{port0}", f"http://127.0.0.1:{port1}"]
        self.workflows_file = data_dir / "mcp_youtube_workflows.json"
        self.permissions_file = data_dir / "mcp_permissions.json"
        self.sessions_file = data_dir / "sessions.json"
        self.users_file = data_dir / "users.json"
        self.voice_profiles_file = data_dir / "audio_profiles.json"
        self.audio_refs_dir = data_dir / "audio_references"

        self.max_concurrent_global = max(1, int(os.getenv("FEYMAN_MCP_MAX_CONCURRENT_YOUTUBE", "2")))
        self.max_concurrent_per_user = max(1, int(os.getenv("FEYMAN_MCP_MAX_USER_YOUTUBE", "1")))
        self.dedup_window_sec = max(0, int(os.getenv("FEYMAN_MCP_DEDUP_WINDOW_SEC", "600")))
        self.narration_timeout_sec = max(120, int(os.getenv("FEYMAN_MCP_NARRATION_TIMEOUT_SEC", "1800")))
        self.image_timeout_sec = max(120, int(os.getenv("FEYMAN_MCP_IMAGE_TIMEOUT_SEC", "1800")))
        self.video_timeout_sec = max(600, int(os.getenv("FEYMAN_MCP_VIDEO_TIMEOUT_SEC", "14400")))
        self.assemble_timeout_sec = max(120, int(os.getenv("FEYMAN_MCP_ASSEMBLE_TIMEOUT_SEC", "900")))
        self.assemble_wait_sec = max(1.0, float(os.getenv("FEYMAN_MCP_ASSEMBLE_WAIT_SEC", "15.0")))
        self.outputs_dir = data_dir / "outputs"
        self.engine_outputs_dir = data_dir.parent / "vendor" / "feyman-engine" / "app" / "outputs"

        self._lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._workflows: dict[str, dict[str, Any]] = self._load_workflows()

    def _load_workflows(self) -> dict[str, dict[str, Any]]:
        try:
            if self.workflows_file.is_file():
                raw = json.loads(self.workflows_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except Exception:
            pass
        return {}

    def _save_workflows(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.workflows_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._workflows, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.workflows_file)

    def _load_permissions(self) -> dict[str, Any]:
        default_cfg: dict[str, Any] = {
            "default": {
                "allowed_workflows": list(WORKFLOW_TYPES),
                "max_concurrent": self.max_concurrent_per_user,
                "max_batch_count": 10,
                "can_upload_youtube": True,
                "can_publish_youtube": False,
            },
            "users": {
                "default": {
                    "role": "admin",
                    "allowed_workflows": list(WORKFLOW_TYPES),
                    "max_concurrent": self.max_concurrent_per_user,
                    "max_batch_count": 10,
                    "can_upload_youtube": True,
                    "can_publish_youtube": True,
                },
            },
        }
        try:
            if self.permissions_file.is_file():
                raw = json.loads(self.permissions_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return raw
        except Exception:
            pass
        return default_cfg

    def get_user_permissions(self, username: str) -> dict[str, Any]:
        uname = str(username or "").strip().lower()
        if not uname:
            raise WorkflowError("Usuario requerido.", code="invalid_user")
        if self.users_file.is_file():
            users = json.loads(self.users_file.read_text(encoding="utf-8"))
            if uname not in users:
                raise WorkflowError(f"El usuario '{uname}' no existe en FeymanField.", code="unknown_user")
        cfg = self._load_permissions()
        base = dict(cfg.get("default") or {})
        user_override = (cfg.get("users") or {}).get(uname) or {}
        base.update(user_override)
        return {"username": uname, **base}

    def _get_session_cookie(self, username: str) -> str:
        uname = username.strip().lower()
        if not self.sessions_file.is_file():
            raise WorkflowError(
                f"No hay sesiones activas en {self.sessions_file}. Inicia sesión primero en FeymanField web.",
                code="missing_session",
            )
        raw = json.loads(self.sessions_file.read_text(encoding="utf-8"))
        now = time.time()
        candidates = [
            (tok, meta)
            for tok, meta in raw.items()
            if isinstance(meta, dict)
            and str(meta.get("username", "")).lower() == uname
            and float(meta.get("expires", 0)) > now
        ]
        if not candidates:
            raise WorkflowError(
                f"El usuario '{uname}' no tiene una sesión web activa en FeymanField.",
                code="missing_session",
            )
        candidates.sort(key=lambda item: float(item[1].get("expires", 0)), reverse=True)
        return candidates[0][0]

    def _resolve_voice_reference(self, username: str, voice: str) -> dict[str, str]:
        query = str(voice or "").strip()
        if not query:
            raise WorkflowError("Debes especificar una voz (ID o nombre de perfil de OmniVoice).", code="invalid_voice")

        q_path = Path(query).expanduser()
        if q_path.is_file():
            return {"voice_reference_path": str(q_path), "voice_name": q_path.stem, "voice_id": q_path.stem}

        if self.voice_profiles_file.is_file():
            profiles = json.loads(self.voice_profiles_file.read_text(encoding="utf-8"))
            if isinstance(profiles, list):
                for p in profiles:
                    if not isinstance(p, dict):
                        continue
                    owner = str(p.get("owner") or "").lower()
                    if owner and owner not in {username.lower(), "shared", "public"}:
                        continue
                    pid = str(p.get("id") or "")
                    pname = str(p.get("name") or "")
                    if query == pid or query.lower() == pname.lower():
                        ref_path = str(p.get("reference_path") or p.get("audio_path") or p.get("reference_name") or "")
                        if ref_path and Path(ref_path).is_file():
                            return {"voice_reference_path": ref_path, "voice_name": pname or pid, "voice_id": pid}
                        for candidate in (
                            self.audio_refs_dir / username.lower() / Path(ref_path).name,
                            self.audio_refs_dir / (owner or username.lower()) / Path(ref_path).name,
                            self.audio_refs_dir / Path(ref_path).name,
                        ):
                            if ref_path and candidate.is_file():
                                return {"voice_reference_path": str(candidate), "voice_name": pname or pid, "voice_id": pid}

        # Fallback: check audio_references/<username> by stem/filename
        user_ref_dir = self.audio_refs_dir / username.lower()
        if user_ref_dir.is_dir():
            for f in user_ref_dir.iterdir():
                if f.is_file() and (f.stem.lower() == query.lower() or f.name.lower() == query.lower()):
                    return {"voice_reference_path": str(f), "voice_name": f.stem, "voice_id": f.stem}

        raise WorkflowError(
            f"Voz '{query}' no encontrada para el usuario '{username}'. Usa list_voices() para ver las disponibles.",
            code="voice_not_found",
        )

    @staticmethod
    def _normalize_video_model(video_model: str) -> str:
        raw = str(video_model or "h3").strip()
        if raw.lower().startswith("maestro:"):
            raw = raw.split(":", 1)[1].strip()
        if not raw:
            raw = "h3"
        return VIDEO_MODEL_ALIASES.get(raw.lower(), raw)

    @staticmethod
    def _normalize_rtx_super_resolution(value: str) -> str:
        raw = str(value or "").strip().lower()
        if raw in {"", "off", "none", "false", "0", "disabled", "desactivado"}:
            return ""
        if raw.startswith("rtx_vsr_"):
            raw = raw[len("rtx_vsr_"):]
        raw = raw.replace("×", "").replace("x", "").strip()
        if raw in {"1.5", "1.50"}:
            return "1.5"
        if raw in {"2", "2.0"}:
            return "2"
        if raw in {"3", "3.0"}:
            return "3"
        raise WorkflowError(
            f"rtx_super_resolution inválido ('{value}'). Valores admitidos: '', '1.5x' ('1.5'), '2x' ('2') o '3x' ('3').",
            code="invalid_rtx_super_resolution",
            details={"requested": value, "allowed": ["", "1.5", "2", "3"]},
        )

    @staticmethod
    def _video_backend_for_model(model_type: str) -> str:
        if model_type in {"ltx2_25", "ltx2_25_dev"}:
            return "ltx25"
        if model_type == "minimax_h3_dwd":
            return "h3_dwd"
        if model_type == "minimax_h3_fused_turbo":
            return "h3"
        return model_type

    async def _engine_get(self, path: str, *, timeout: float = 10.0) -> dict[str, Any]:
        last_err: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for base_url in self.engine_urls:
                try:
                    resp = await client.get(f"{base_url}{path}")
                    if resp.status_code == 404:
                        detail = ""
                        try:
                            detail = str(resp.json().get("detail") or "")
                        except Exception:
                            detail = resp.text
                        raise WorkflowError(
                            detail or f"Recurso no encontrado en Feyman Engine: {path}",
                            code="engine_not_found",
                            details={"path": path, "engine_url": base_url},
                        )
                    resp.raise_for_status()
                    data = resp.json()
                    return data if isinstance(data, dict) else {"data": data}
                except WorkflowError:
                    raise
                except Exception as exc:
                    last_err = exc
                    continue
        raise WorkflowError(
            f"No se pudo conectar con Feyman Engine ({', '.join(self.engine_urls)}): {last_err}",
            code="engine_unreachable",
            details={"engine_urls": self.engine_urls},
        )

    async def _resolve_video_model(self, video_model: str, *, is_documentary: bool = False) -> dict[str, Any]:
        requested = str(video_model or "h3").strip()
        candidate = self._normalize_video_model(requested)

        catalog_resp = await self._engine_get("/api/v1/models", timeout=10.0)
        catalog = catalog_resp.get("models") if isinstance(catalog_resp, dict) else []
        if not isinstance(catalog, list):
            catalog = []

        # Match order: exact model_type -> case-insensitive model_type -> exact name -> unique partial name
        matched: dict[str, Any] | None = None
        cand_low = candidate.lower()
        req_low = requested.lower()
        for entry in catalog:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("model_type") or "") == candidate:
                matched = entry
                break
        if matched is None:
            for entry in catalog:
                if not isinstance(entry, dict):
                    continue
                mt = str(entry.get("model_type") or "").lower()
                nm = str(entry.get("name") or "").lower()
                if mt == cand_low or nm == cand_low or nm == req_low:
                    matched = entry
                    break
        if matched is None:
            partials = [
                entry for entry in catalog
                if isinstance(entry, dict)
                and (cand_low in str(entry.get("model_type") or "").lower() or cand_low in str(entry.get("name") or "").lower())
            ]
            if len(partials) == 1:
                matched = partials[0]
            elif len(partials) > 1:
                # Prefer downloaded exact-family matches without falling back to unrelated models
                downloaded_partials = [p for p in partials if p.get("is_downloaded")]
                if len(downloaded_partials) == 1:
                    matched = downloaded_partials[0]
                else:
                    raise WorkflowError(
                        f"El nombre de modelo '{requested}' es ambiguo; especifica el model_type exacto.",
                        code="ambiguous_video_model",
                        details={"requested": requested, "matches": [p.get("model_type") for p in partials[:10]]},
                    )

        if matched is None:
            raise WorkflowError(
                f"Modelo de video '{requested}' no encontrado en Feyman Engine (no se sustituye por H3). "
                "Usa list_models(kind='video') para consultar los model_type instalados.",
                code="video_model_not_found",
                details={"requested": requested, "normalized": candidate},
            )

        resolved_type = str(matched.get("model_type") or "")
        family = str(matched.get("family") or "").lower()
        name = str(matched.get("name") or resolved_type)
        is_downloaded = bool(matched.get("is_downloaded"))

        is_video_model = (
            family != "tts"
            and (
                bool(matched.get("is_t2v"))
                or bool(matched.get("is_i2v"))
                or family in {"wan", "wan2_2", "ltxv", "ltx25", "ltx2", "minimax_h3", "kandinsky5", "longcat"}
            )
            and not ("image" in resolved_type.lower() and not matched.get("is_i2v"))
        )
        if not is_video_model:
            raise WorkflowError(
                f"El modelo '{resolved_type}' ({name}, familia '{family}') no es un modelo de video compatible con workflows de YouTube.",
                code="not_a_video_model",
                details={"model_type": resolved_type, "family": family},
            )

        if not is_downloaded:
            raise WorkflowError(
                f"El modelo '{resolved_type}' ({name}) no está descargado/instalado en Feyman Engine.",
                code="video_model_not_installed",
                details={"model_type": resolved_type, "name": name, "is_downloaded": False},
            )

        supports_start_frame = bool(matched.get("is_i2v")) or resolved_type.startswith(("ltx2_", "ltxv_")) or family in {"ltx2", "ltx25", "ltxv"}
        if not is_documentary and not supports_start_frame:
            raise WorkflowError(
                f"El modelo '{resolved_type}' ({name}) no soporta animación Image2Video (start frame) para escenas.",
                code="video_model_no_i2v",
                details={"model_type": resolved_type, "name": name, "supports_start_frame": False},
            )

        enc = quote(resolved_type, safe="")
        defaults = await self._engine_get(f"/api/v1/defaults/{enc}", timeout=10.0)
        options = await self._engine_get(f"/api/v1/model-options/{enc}", timeout=10.0)
        opt_defaults = options.get("defaults") if isinstance(options.get("defaults"), dict) else {}
        merged_defaults = {**opt_defaults, **(defaults if isinstance(defaults, dict) else {})}

        default_fps = float(
            merged_defaults.get("fps")
            or (24 if (resolved_type.startswith("minimax_h3") or resolved_type.startswith("ltx2_25") or resolved_type == "ltx2_22B_10eros_v14_gguf_q4_k_m") else (25 if resolved_type.startswith("ltx2_") else 16))
        )
        frames_min = int(options.get("frames_minimum") or 17)
        frames_max = int(options.get("frames_maximum") or 241)
        frames_steps = max(1, int(options.get("frames_steps") or 4))

        return {
            "requested": requested,
            "model_type": resolved_type,
            "model_id": f"maestro:{resolved_type}",
            "video_backend": self._video_backend_for_model(resolved_type),
            "name": name,
            "family": family or str(options.get("family") or ""),
            "is_downloaded": is_downloaded,
            "supports_start_frame": supports_start_frame,
            "substituted_with_h3": False,
            "fps": default_fps,
            "frames_minimum": frames_min,
            "frames_maximum": frames_max,
            "frames_steps": frames_steps,
            "default_steps": int(merged_defaults.get("num_inference_steps") or 9),
            "default_guidance_scale": merged_defaults.get("guidance_scale"),
            "default_audio_guidance_scale": merged_defaults.get("audio_guidance_scale"),
            "reference_pipeline": bool(merged_defaults.get("reference_pipeline", False)),
            "sliding_window_size": int(merged_defaults.get("sliding_window_size") or 0),
            "sliding_window_overlap": int(merged_defaults.get("sliding_window_overlap") or 0),
            "default_resolution": str(merged_defaults.get("resolution") or ""),
        }

    @staticmethod
    def _estimate_short_clip_durations(audio_duration_seconds: float, fps: int = 24, seconds_per_clip: int = 10) -> list[float]:
        """Mirror app/main.py::_short_clip_durations for validation and dry-run planning."""
        duration = float(audio_duration_seconds)
        if not math.isfinite(duration) or duration < 3:
            raise WorkflowError("La duración debe ser de al menos 3 segundos.", code="invalid_duration")
        total_frames = max(1, math.ceil(duration * fps - 1e-6))
        target_frames = max(1, round(seconds_per_clip * fps))
        clip_count = max(1, math.ceil(total_frames / target_frames))
        frames = [target_frames] * (clip_count - 1)
        frames.append(total_frames - sum(frames))
        minimum_frames = 3 * fps
        if len(frames) > 1 and frames[-1] < minimum_frames:
            borrow = minimum_frames - frames[-1]
            if frames[-2] - borrow >= minimum_frames:
                frames[-2] -= borrow
                frames[-1] += borrow
        if any(count < minimum_frames or count > 20 * fps for count in frames):
            raise WorkflowError(
                "No se pudo repartir la duración entre clips válidos de 3 a 20 segundos.",
                code="invalid_clip_durations",
            )
        durations = [round(count / fps, 3) for count in frames]
        return durations

    @staticmethod
    def _compute_effective_video_plan(
        *,
        model_info: dict[str, Any],
        is_long: bool,
        is_documentary: bool,
        duration: int,
        resolution: str,
        rtx_scale_str: str,
        ltx25_video_vae: str,
        loras: list[dict[str, Any]],
    ) -> dict[str, Any]:
        model_type = model_info["model_type"]
        is_ltx = model_type.lower().startswith("ltx")
        orientation = "horizontal" if is_long else "vertical"
        aspect_ratio = "16:9" if is_long else "9:16"

        if is_documentary:
            base_w, base_h = (1920, 1080) if resolution == "1080p" else (1280, 720)
            engine_w, engine_h = base_w, base_h
        elif is_long:
            base_w, base_h = (1280, 720) if (is_ltx or resolution == "720p") else (848, 480)
            if is_ltx:
                engine_w, engine_h = (1280, 704) if resolution == "720p" else (896, 512)
            else:
                engine_w, engine_h = base_w, base_h
        else:
            # Shorts vertical 9:16
            base_w, base_h = (720, 1280) if resolution == "720p" else (480, 864)
            if is_ltx:
                # LTX-2/2.3/2.5 VAE requires dimensions divisible by 64 (ltx2.py rounds up to mult of 64)
                engine_w, engine_h = (704, 1280) if resolution == "720p" else (512, 896)
            else:
                engine_w, engine_h = base_w, base_h

        scale_factor = float(rtx_scale_str) if rtx_scale_str else 1.0
        final_w = int(round(base_w * scale_factor))
        final_h = int(round(base_h * scale_factor))
        # Ensure even dims for H.264/RTX VSR
        final_w += final_w % 2
        final_h += final_h % 2

        fps = float(model_info.get("fps") or 24.0)
        frames_min = int(model_info.get("frames_minimum") or 17)
        frames_max = int(model_info.get("frames_maximum") or 241)
        frames_steps = max(1, int(model_info.get("frames_steps") or 4))

        clip_durations = (
            YouTubeWorkflowManager._estimate_short_clip_durations(duration, fps=24, seconds_per_clip=10)
            if not is_documentary
            else []
        )
        min_clip_sec = min(clip_durations) if clip_durations else 0.0
        max_clip_sec = max(clip_durations) if clip_durations else 0.0

        def _snap_frames(sec: float) -> int:
            raw_f = max(1, round(sec * fps))
            snapped = ((raw_f - 1 + frames_steps // 2) // frames_steps) * frames_steps + 1
            return max(frames_min, snapped)

        clip_frames = [_snap_frames(d) for d in clip_durations] if clip_durations else []
        sliding_window_size = int(model_info.get("sliding_window_size") or 0)
        sliding_window_overlap = int(model_info.get("sliding_window_overlap") or 0)
        uses_sliding_window = bool(clip_frames and max(clip_frames) > sliding_window_size > 0)

        if clip_durations:
            min_supported_sec = round(frames_min / fps, 2)
            if min_clip_sec < min_supported_sec:
                raise WorkflowError(
                    f"La duración mínima por clip ({min_clip_sec}s) es menor al mínimo del modelo ({min_supported_sec}s / {frames_min} frames).",
                    code="clip_duration_too_short",
                )
            if not is_ltx and not model_type.startswith("minimax_h3") and max(clip_frames) > frames_max:
                raise WorkflowError(
                    f"Un clip de {max_clip_sec}s ({max(clip_frames)} frames) excede el máximo del modelo ({frames_max} frames).",
                    code="clip_duration_too_long",
                )

        web_payload_preview = {
            "endpoint": "/api/documentaries/prepare" if is_documentary else "/api/youtube/shorts/video",
            "long_form": is_long,
            "video_model": model_type,
            "video_backend": model_info["video_backend"],
            "resolution": resolution,
            "rtx_video_super_resolution": rtx_scale_str,
            "ltx25_video_vae": ltx25_video_vae,
            "loras": loras,
            "duration": duration,
        }

        return {
            "orientation": orientation,
            "aspect_ratio": aspect_ratio,
            "resolution_preset": resolution,
            "base_frame_size": f"{base_w}x{base_h}",
            "engine_aligned_resolution": f"{engine_w}x{engine_h}",
            "rtx_video_super_resolution": rtx_scale_str,
            "rtx_scale_factor": scale_factor,
            "upscaled_output_resolution": f"{final_w}x{final_h}",
            "i2v_conditioning": {
                "mode": "Image2Video",
                "image_prompt_type": "S",
                "video_prompt_type": "",
                "supports_start_frame": bool(model_info.get("supports_start_frame")),
            },
            "clip_plan_estimate": {
                "estimated_clip_count": len(clip_durations),
                "clip_durations_seconds": clip_durations,
                "clip_frames_at_model_fps": clip_frames,
                "model_fps": fps,
                "frames_minimum": frames_min,
                "frames_maximum": frames_max,
                "frames_steps": frames_steps,
                "sliding_window_size": sliding_window_size,
                "sliding_window_overlap": sliding_window_overlap,
                "uses_sliding_window": uses_sliding_window,
            },
            "model_parameters": {
                "num_inference_steps": model_info.get("default_steps"),
                "guidance_scale": model_info.get("default_guidance_scale"),
                "audio_guidance_scale": model_info.get("default_audio_guidance_scale"),
                "reference_pipeline": model_info.get("reference_pipeline"),
                "ltx25_video_vae": ltx25_video_vae,
                "loras": loras,
            },
            "web_payload_preview": web_payload_preview,
        }

    @staticmethod
    def _fingerprint(payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    def _extract_generation_output_path(self, g_st: dict[str, Any]) -> str:
        direct = str(g_st.get("output_path") or "").strip()
        if direct and Path(direct).is_file():
            return direct
        candidates: list[str] = []
        for fn in g_st.get("output_files") or []:
            if fn:
                candidates.append(str(fn))
        out_url = str(g_st.get("output_url") or "").strip()
        if out_url:
            candidates.append(unquote(out_url.split("?", 1)[0].rsplit("/", 1)[-1]))
        for cand in candidates:
            p = Path(cand)
            if p.is_file():
                return str(p)
            for root in (self.outputs_dir, self.engine_outputs_dir):
                joined = root / p.name
                if joined.is_file():
                    return str(joined)
        return ""

    def _resolve_video_output_path(self, v_st: dict[str, Any] | None, op_id: str, *, is_long: bool = False) -> str:
        candidates: list[Path] = []
        if isinstance(v_st, dict):
            direct = str(v_st.get("output_path") or "").strip()
            if direct:
                candidates.append(Path(direct))
            out_url = str(v_st.get("output_url") or "").strip()
            if out_url:
                name = unquote(out_url.split("?", 1)[0].rsplit("/", 1)[-1])
                if name:
                    candidates.append(self.outputs_dir / name)
                    candidates.append(self.engine_outputs_dir / name)
        if op_id:
            suffixes = ("long_final.mp4", "short_final.mp4") if is_long else ("short_final.mp4", "long_final.mp4")
            for suffix in suffixes:
                candidates.append(self.outputs_dir / f"{op_id}_{suffix}")
        for cand in candidates:
            try:
                if cand.is_file() and cand.stat().st_size > 0:
                    return str(cand)
            except OSError:
                continue
        return ""

    def _record_item_completed(
        self,
        wf: dict[str, Any],
        video_index: int,
        *,
        op_id: str = "",
        doc_id: str = "",
        out_path: str = "",
        message: str = "",
        finalize_workflow: bool = True,
    ) -> None:
        items = wf.get("items") or []
        item = items[video_index]
        clean_path = str(out_path or "").strip()
        dl_url = self.make_download_url(clean_path) if clean_path else ""
        if op_id:
            item["operation_id"] = op_id
        if doc_id:
            item["doc_id"] = doc_id
        item["status"] = "completed"
        item["phase"] = "completed"
        item["progress"] = 100
        item["output_path"] = clean_path
        item["download_url"] = dl_url
        item["error"] = ""

        entry: dict[str, Any] = {
            "index": video_index,
            "topic": item.get("topic") or "",
            "output_path": clean_path,
            "download_url": dl_url,
        }
        if op_id or item.get("operation_id"):
            entry["operation_id"] = op_id or str(item.get("operation_id") or "")
        if doc_id or item.get("doc_id"):
            entry["doc_id"] = doc_id or str(item.get("doc_id") or "")
        if clean_path and Path(clean_path).is_file():
            try:
                entry["size_bytes"] = Path(clean_path).stat().st_size
            except OSError:
                pass

        existing_outputs = [o for o in (wf.get("outputs") or []) if isinstance(o, dict) and o.get("index") != video_index]
        existing_outputs.append(entry)
        existing_outputs.sort(key=lambda o: int(o.get("index", 0)))
        wf["outputs"] = existing_outputs

        if finalize_workflow:
            total = max(1, len(items))
            all_completed = all(it.get("status") == "completed" for it in items)
            if all_completed:
                wf["status"] = "completed"
                wf["phase"] = "completed"
                wf["progress"] = 100
                wf["error"] = ""
                wf["message"] = message or f"Completado ({len(existing_outputs)}/{total} videos)."
            else:
                avg_prog = int(sum(int(it.get("progress") or 0) for it in items) / total)
                wf["progress"] = min(99, max(0, avg_prog))
                pending_statuses = {str(it.get("status") or "") for it in items if it.get("status") != "completed"}
                if "awaiting_assembly" in pending_statuses:
                    wf["status"] = "awaiting_assembly"
                    wf["phase"] = "awaiting_assembly"
                elif "awaiting_image_approval" in pending_statuses:
                    wf["status"] = "awaiting_image_approval"
                    wf["phase"] = "awaiting_image_approval"
                else:
                    wf["status"] = "running"
                    wf["phase"] = "running"
                wf["error"] = ""
                wf["message"] = message or f"Video {video_index + 1}/{total} completado."

        wf["updated_at"] = time.time()
        self._save_workflows()

    def _record_item_error(
        self,
        wf: dict[str, Any],
        video_index: int,
        error_msg: str,
        *,
        op_id: str = "",
        doc_id: str = "",
        status: str = "error",
        phase: str = "error",
        progress: int | None = None,
        message: str = "",
    ) -> None:
        items = wf.get("items") or []
        if 0 <= video_index < len(items):
            item = items[video_index]
            if op_id:
                item["operation_id"] = op_id
            if doc_id:
                item["doc_id"] = doc_id
            item["status"] = status
            item["phase"] = phase
            item["error"] = error_msg
            if progress is not None:
                item["progress"] = progress
        if wf.get("status") != "cancelled":
            wf["status"] = status
            wf["phase"] = phase
            wf["error"] = error_msg
            wf["message"] = message or error_msg
            if progress is not None:
                wf["progress"] = progress
        wf["updated_at"] = time.time()
        self._save_workflows()

    async def _web_request(
        self,
        session_cookie: str,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        url = f"{self.web_url}{path}"
        headers = {"Cookie": f"feymanfield_session={session_cookie}"}
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, headers=headers, json=json_body)
        data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        if resp.status_code >= 400:
            detail = data.get("detail") or data.get("error") or resp.text or resp.reason_phrase
            raise WorkflowError(f"Error en FeymanField ({resp.status_code}): {detail}", code="backend_error")
        return data

    def _inspect_concurrency_and_dedup(
        self,
        *,
        username: str,
        perms: dict[str, Any],
        fingerprint: str,
        allow_duplicate: bool,
    ) -> dict[str, Any]:
        active_statuses = {"queued", "running", "generating_clips", "assembling"}
        active_global = [w for w in self._workflows.values() if w.get("status") in active_statuses]
        active_user = [w for w in active_global if w.get("owner") == username]
        user_limit = int(perms.get("max_concurrent", self.max_concurrent_per_user))
        blocking_reasons: list[dict[str, Any]] = []

        if len(active_global) >= self.max_concurrent_global:
            blocking_reasons.append({
                "code": "concurrency_limit",
                "message": f"Límite global de trabajos simultáneos alcanzado ({len(active_global)}/{self.max_concurrent_global}).",
                "active_global": len(active_global),
                "limit": self.max_concurrent_global,
                "active_workflow_ids": [w.get("id") for w in active_global],
            })
        if len(active_user) >= user_limit:
            blocking_reasons.append({
                "code": "user_concurrency_limit",
                "message": (
                    f"El usuario '{username}' ya tiene {len(active_user)}/{user_limit} trabajos activos "
                    f"({', '.join(str(w.get('id')) for w in active_user)})."
                ),
                "active_user": len(active_user),
                "limit": user_limit,
                "active_workflow_ids": [w.get("id") for w in active_user],
            })

        if not allow_duplicate:
            now = time.time()
            for wf in self._workflows.values():
                if wf.get("owner") != username or wf.get("fingerprint") != fingerprint:
                    continue
                status = wf.get("status")
                if status in active_statuses | {"awaiting_image_approval", "awaiting_assembly"}:
                    blocking_reasons.append({
                        "code": "duplicate_job",
                        "message": f"Ya existe un trabajo idéntico activo o en revisión (workflow_id={wf['id']}).",
                        "existing_workflow_id": wf["id"],
                        "status": status,
                    })
                    break
                if status == "completed" and (now - float(wf.get("updated_at", 0))) < self.dedup_window_sec:
                    blocking_reasons.append({
                        "code": "duplicate_job",
                        "message": f"Trabajo duplicado detectado: ya se completó uno idéntico recientemente (workflow_id={wf['id']}). Usa allow_duplicate=true para forzar.",
                        "existing_workflow_id": wf["id"],
                        "status": status,
                    })
                    break

        return {
            "can_start_now": len(blocking_reasons) == 0,
            "active_global": len(active_global),
            "global_limit": self.max_concurrent_global,
            "active_user": len(active_user),
            "user_limit": user_limit,
            "active_user_workflow_ids": [w.get("id") for w in active_user],
            "blocking_reasons": blocking_reasons,
        }

    async def _check_concurrency_and_dedup(
        self,
        *,
        username: str,
        perms: dict[str, Any],
        fingerprint: str,
        allow_duplicate: bool,
    ) -> None:
        info = self._inspect_concurrency_and_dedup(
            username=username,
            perms=perms,
            fingerprint=fingerprint,
            allow_duplicate=allow_duplicate,
        )
        if info["blocking_reasons"]:
            first = info["blocking_reasons"][0]
            raise WorkflowError(
                first["message"],
                code=first["code"],
                details=first,
            )

    async def create_workflow(
        self,
        *,
        workflow_type: str,
        topics: list[str],
        scripts: list[str] | None = None,
        visual_contexts: list[str] | None = None,
        video_model: str = "h3",
        voice: str = "",
        duration: int | None = None,
        resolution: str = "480p",
        count: int | None = None,
        user: str = "default",
        mode: str = "auto",
        lora_name: str = "",
        lora_strength: float = 1.0,
        rtx_super_resolution: str = "",
        ltx25_video_vae: str = "",
        doc_style: str = "Documental cinematográfico de investigación",
        doc_language: str = "es",
        doc_video_percent: int = 70,
        allow_duplicate: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        if workflow_type not in WORKFLOW_TYPES:
            raise WorkflowError(
                f"workflow_type inválido. Usa uno de: {', '.join(WORKFLOW_TYPES)}.",
                code="invalid_workflow_type",
            )

        wf_mode = str(mode or "auto").strip().lower()
        if wf_mode not in {"auto", "manual"}:
            raise WorkflowError("mode debe ser 'auto' o 'manual'.", code="invalid_mode")

        perms = self.get_user_permissions(user)
        uname = perms["username"]
        if workflow_type not in (perms.get("allowed_workflows") or []):
            raise WorkflowError(
                f"El usuario '{uname}' no tiene permiso para ejecutar '{workflow_type}'.",
                code="permission_denied",
            )

        is_doc = workflow_type == "Documentales"
        is_multi = workflow_type.startswith("Multi")
        is_long = ("Long" in workflow_type) or is_doc

        clean_topics = [str(t or "").strip() for t in (topics or []) if str(t or "").strip()]
        clean_scripts = [str(s or "").strip() for s in (scripts or [])]
        clean_contexts = [str(c or "").strip() for c in (visual_contexts or [])]

        target_count = int(count if count is not None else max(1, len(clean_topics), len(clean_scripts)))
        if not is_multi and target_count != 1:
            raise WorkflowError(f"{workflow_type} solo admite count=1.", code="invalid_count")
        max_batch = int(perms.get("max_batch_count", 10))
        if target_count < 1 or target_count > max_batch:
            raise WorkflowError(
                f"Cantidad inválida ({target_count}); máximo permitido para '{uname}': {max_batch}.",
                code="invalid_count",
            )

        if len(clean_topics) < target_count and len(clean_scripts) < target_count:
            raise WorkflowError(
                f"Debes proporcionar {target_count} temas o guiones para {workflow_type}.",
                code="invalid_topics",
            )

        model_info = await self._resolve_video_model(video_model, is_documentary=is_doc)
        model_type = model_info["model_type"]

        res = str(resolution or ("720p" if model_type.lower().startswith("ltx") else "480p")).strip().lower()
        if is_doc:
            if res not in VALID_RESOLUTIONS:
                raise WorkflowError("Resolución inválida para Documentales; usa '480p', '720p' o '1080p'.", code="invalid_resolution")
        else:
            if res not in SHORTS_VALID_RESOLUTIONS:
                raise WorkflowError(
                    f"Resolución base '{res}' no admitida en {workflow_type}. Usa '480p' o '720p' "
                    "(para salida HD/2K combina con rtx_super_resolution='2x' o '3x').",
                    code="invalid_resolution",
                    details={"requested": res, "allowed": sorted(SHORTS_VALID_RESOLUTIONS)},
                )

        normalized_rtx = self._normalize_rtx_super_resolution(rtx_super_resolution)

        vae_choice = str(ltx25_video_vae or ("fast" if model_type.startswith("ltx2_22B_10eros") else "fast")).strip().lower()
        if vae_choice not in {"fast", "nad"}:
            raise WorkflowError(
                f"ltx25_video_vae inválido ('{ltx25_video_vae}'). Usa 'fast' o 'nad'.",
                code="invalid_vae",
            )

        clean_lora_name = Path(str(lora_name or "").strip()).name if str(lora_name or "").strip() else ""
        try:
            clean_lora_strength = float(lora_strength)
        except (TypeError, ValueError) as exc:
            raise WorkflowError("lora_strength debe ser un número entre 0 y 2.", code="invalid_lora") from exc
        if clean_lora_name:
            if not math.isfinite(clean_lora_strength) or not 0.0 <= clean_lora_strength <= 2.0:
                raise WorkflowError("lora_strength debe estar entre 0 y 2.", code="invalid_lora")
            loras_resp = await self._engine_get(f"/api/v1/loras/{quote(model_type, safe='')}", timeout=10.0)
            available_loras = set(loras_resp.get("loras") or [])
            if clean_lora_name not in available_loras:
                raise WorkflowError(
                    f"La LoRA '{clean_lora_name}' no es compatible o no está instalada para '{model_type}'.",
                    code="incompatible_lora",
                    details={"model_type": model_type, "lora_name": clean_lora_name},
                )
        loras_list = [{"name": clean_lora_name, "strength": clean_lora_strength}] if clean_lora_name else []

        if is_doc:
            dur = int(duration if duration is not None else 600)
            if not 120 <= dur <= 1800:
                raise WorkflowError("Duración inválida para Documentales (120–1800 segundos).", code="invalid_duration")
        elif is_long:
            dur = int(duration if duration is not None else 225)
            if dur not in LONG_DURATIONS:
                raise WorkflowError(
                    "Duración inválida para LongVideos; usa 225, 300, 420, 540 o 660 segundos.",
                    code="invalid_duration",
                )
        else:
            dur = max(60, min(115, int(duration if duration is not None else 90)))

        voice_info = self._resolve_voice_reference(uname, voice)
        session_cookie = self._get_session_cookie(uname)
        effective_plan = self._compute_effective_video_plan(
            model_info=model_info,
            is_long=is_long,
            is_documentary=is_doc,
            duration=dur,
            resolution=res,
            rtx_scale_str=normalized_rtx,
            ltx25_video_vae=vae_choice,
            loras=loras_list,
        )

        items = []
        for idx in range(target_count):
            t = clean_topics[idx] if idx < len(clean_topics) else ""
            s = clean_scripts[idx] if idx < len(clean_scripts) else ""
            c = clean_contexts[idx] if idx < len(clean_contexts) else ""
            items.append({"index": idx, "topic": t or s[:200], "script": s, "visual_context": c})

        fingerprint = self._fingerprint({
            "user": uname,
            "workflow_type": workflow_type,
            "mode": wf_mode,
            "items": items,
            "model_type": model_type,
            "voice": voice_info["voice_reference_path"],
            "duration": dur,
            "resolution": res,
            "lora_name": clean_lora_name,
            "rtx_super_resolution": normalized_rtx,
            "ltx25_video_vae": vae_choice,
        })

        await self.reconcile_all_active(username=uname)
        async with self._lock:
            concurrency_info = self._inspect_concurrency_and_dedup(
                username=uname,
                perms=perms,
                fingerprint=fingerprint,
                allow_duplicate=allow_duplicate,
            )

            if dry_run:
                return {
                    "dry_run": True,
                    "valid": True,
                    "workflow_type": workflow_type,
                    "mode": wf_mode,
                    "owner": uname,
                    "count": target_count,
                    "long_form": is_long,
                    "is_documentary": is_doc,
                    "duration_seconds": dur,
                    "target_minutes": round(dur / 60.0, 2),
                    "resolution": res,
                    "rtx_super_resolution": normalized_rtx,
                    "rtx_super_resolution_requested": rtx_super_resolution,
                    "video_model": model_type,
                    "video_model_resolved": {
                        "requested": model_info["requested"],
                        "model_type": model_type,
                        "model_id": model_info["model_id"],
                        "video_backend": model_info["video_backend"],
                        "name": model_info["name"],
                        "family": model_info["family"],
                        "is_downloaded": model_info["is_downloaded"],
                        "supports_start_frame": model_info["supports_start_frame"],
                        "substituted_with_h3": False,
                    },
                    "voice": voice_info["voice_name"],
                    "effective_params": effective_plan,
                    "concurrency": concurrency_info,
                    "fingerprint": fingerprint,
                }

            if concurrency_info["blocking_reasons"]:
                first = concurrency_info["blocking_reasons"][0]
                raise WorkflowError(first["message"], code=first["code"], details=first)

            wf_id = uuid.uuid4().hex[:16]
            now = time.time()
            wf_record = {
                "id": wf_id,
                "owner": uname,
                "workflow_type": workflow_type,
                "mode": wf_mode,
                "long_form": is_long,
                "is_documentary": is_doc,
                "status": "queued",
                "phase": "queued",
                "progress": 0,
                "message": f"En cola ({workflow_type}, modo {wf_mode})…",
                "created_at": now,
                "updated_at": now,
                "fingerprint": fingerprint,
                "config": {
                    "count": target_count,
                    "duration_seconds": dur,
                    "resolution": res,
                    "video_model": model_type,
                    "video_backend": model_info["video_backend"],
                    "video_model_name": model_info["name"],
                    "voice_name": voice_info["voice_name"],
                    "voice_id": voice_info.get("voice_id") or "",
                    "voice_reference_path": voice_info["voice_reference_path"],
                    "lora_name": clean_lora_name,
                    "lora_strength": clean_lora_strength,
                    "rtx_super_resolution": normalized_rtx,
                    "ltx25_video_vae": vae_choice,
                    "doc_style": doc_style,
                    "doc_language": doc_language,
                    "doc_video_percent": doc_video_percent,
                },
                "items": [
                    {
                        **it,
                        "status": "pending",
                        "progress": 0,
                        "phase": "pending",
                        "operation_id": "",
                        "doc_id": "",
                        "narration_audio_path": "",
                        "images_approved": False,
                        "scenes": [],
                        "output_path": "",
                        "download_url": "",
                        "error": "",
                    }
                    for it in items
                ],
                "outputs": [],
                "error": "",
            }
            self._workflows[wf_id] = wf_record
            self._save_workflows()

            if is_doc:
                task = asyncio.create_task(self._run_documentary_prepare(wf_id, session_cookie))
            else:
                task = asyncio.create_task(self._run_prepare_images(wf_id, session_cookie))
            self._tasks[wf_id] = task

        return self._public_view(wf_record)

    async def _run_prepare_images(self, wf_id: str, session_cookie: str) -> None:
        wf = self._workflows[wf_id]
        cfg = wf["config"]
        is_long = bool(wf["long_form"])
        wf_mode = wf.get("mode", "auto")
        dur = int(cfg["duration_seconds"])
        voice_path = cfg["voice_reference_path"]

        try:
            wf["status"] = "running"
            wf["phase"] = "preparing_images"
            wf["updated_at"] = time.time()
            self._save_workflows()

            total = len(wf["items"])
            for idx, item in enumerate(wf["items"]):
                if wf.get("status") == "cancelled":
                    break
                item["status"] = "running"
                item["phase"] = "planning"
                wf["message"] = f"Video {idx + 1}/{total}: planificando guion…"
                wf["updated_at"] = time.time()
                self._save_workflows()

                script = item.get("script") or ""
                if not script:
                    plan = await self._web_request(
                        session_cookie,
                        "POST",
                        "/api/youtube/shorts/plan",
                        json_body={
                            "idea": item["topic"],
                            "duration": dur,
                            "long_form": is_long,
                            "voice_reference_path": voice_path,
                        },
                        timeout=180.0,
                    )
                    script = str(plan.get("developed") or "").strip()
                    item["script"] = script
                    self._save_workflows()

                narration_audio_path = str(item.get("narration_audio_path") or "").strip()
                if not (narration_audio_path and Path(narration_audio_path).is_file()):
                    item["phase"] = "narration"
                    wf["message"] = f"Video {idx + 1}/{total}: sintetizando narración OmniVoice…"
                    self._save_workflows()
                    narr_op = str(item.get("narration_op") or "").strip()
                    if not narr_op:
                        narr_start = await self._web_request(
                            session_cookie,
                            "POST",
                            "/api/youtube/shorts/narration",
                            json_body={
                                "script": script,
                                "duration": dur,
                                "long_form": is_long,
                                "voice_reference_path": voice_path,
                            },
                            timeout=60.0,
                        )
                        narr_op = narr_start["operation_id"]
                        item["narration_op"] = narr_op
                        self._save_workflows()
                    narration_audio_path = ""
                    narr_deadline = time.time() + self.narration_timeout_sec
                    while time.time() < narr_deadline:
                        if wf.get("status") == "cancelled":
                            raise WorkflowError("Cancelado por el usuario.", code="cancelled")
                        st = await self._web_request(session_cookie, "GET", f"/api/youtube/shorts/narration/{narr_op}")
                        if st.get("status") == "completed":
                            narration_audio_path = str(st.get("audio_path") or "")
                            break
                        if st.get("status") in {"error", "failed", "cancelled"}:
                            item["narration_op"] = ""
                            raise WorkflowError(st.get("error") or st.get("message") or "Error en narración.")
                        await asyncio.sleep(2.0)
                    if not narration_audio_path:
                        raise WorkflowError("Timeout esperando narración OmniVoice.")
                    item["narration_audio_path"] = narration_audio_path
                    self._save_workflows()

                scenes = item.get("scenes") or []
                if not scenes:
                    item["phase"] = "prompts"
                    wf["message"] = f"Video {idx + 1}/{total}: generando prompts visuales…"
                    self._save_workflows()
                    prompts_res = await self._web_request(
                        session_cookie,
                        "POST",
                        "/api/youtube/shorts/prompts",
                        json_body={
                            "script": script,
                            "narration_audio_path": narration_audio_path,
                            "duration": dur if is_long else None,
                            "visual_context": item.get("visual_context") or "",
                            "long_form": is_long,
                        },
                        timeout=180.0,
                    )
                    clip_plans = prompts_res.get("clip_plans") or []
                    scenes = [
                        {
                            "scene_index": c_idx,
                            "sequence": c_idx + 1,
                            "story_beat": str(c_plan.get("story_beat") or c_plan.get("narration_segment") or ""),
                            "image_prompt": str(c_plan.get("image_prompt") or c_plan.get("prompt") or item["topic"]),
                            "video_prompt": str(c_plan.get("video_prompt") or c_plan.get("image_prompt") or item["topic"]),
                            "duration_seconds": float(c_plan.get("duration_seconds") or 10),
                            "gen_id": "",
                            "image_status": "pending",
                            "image_path": "",
                            "image_download_url": "",
                            "clip_status": "pending",
                            "clip_download_url": "",
                            "approved": wf_mode == "auto",
                        }
                        for c_idx, c_plan in enumerate(clip_plans)
                    ]
                    item["scenes"] = scenes
                    self._save_workflows()

                item["phase"] = "images"
                ratio = "16:9" if is_long else "9:16"
                for c_idx, sc in enumerate(scenes):
                    if wf.get("status") == "cancelled":
                        raise WorkflowError("Cancelado por el usuario.", code="cancelled")

                    existing_img = str(sc.get("image_path") or "").strip()
                    if existing_img and Path(existing_img).is_file():
                        sc["image_status"] = "completed"
                        sc["image_download_url"] = self.make_download_url(existing_img)
                        continue

                    wf["message"] = f"Video {idx + 1}/{total}: imagen {c_idx + 1}/{len(scenes)}…"
                    wf["progress"] = int(((idx + (c_idx / max(1, len(scenes))) * 0.45) / total) * 100)
                    self._save_workflows()

                    gen_id = str(sc.get("gen_id") or "").strip()
                    need_new_gen = not bool(gen_id)
                    if gen_id:
                        try:
                            g_check = await self._web_request(session_cookie, "GET", f"/api/generations/{gen_id}")
                            if g_check.get("status") in {"error", "failed", "cancelled"}:
                                need_new_gen = True
                        except Exception:
                            need_new_gen = True

                    if need_new_gen:
                        gen = await self._web_request(
                            session_cookie,
                            "POST",
                            "/api/generations",
                            json_body={
                                "prompt": sc["image_prompt"],
                                "model_id": "maestro:qwen_image_21_7B_turbo",
                                "kind": "image",
                                "mode": "Text2Image",
                                "ratio": ratio,
                                "resolution": "720p",
                                "duration": 5,
                                "references": [],
                            },
                            timeout=60.0,
                        )
                        gen_id = gen["id"]
                        sc["gen_id"] = gen_id
                        sc["image_status"] = "running"
                        self._save_workflows()

                    image_path = ""
                    img_deadline = time.time() + self.image_timeout_sec
                    while time.time() < img_deadline:
                        if wf.get("status") == "cancelled":
                            raise WorkflowError("Cancelado por el usuario.", code="cancelled")
                        g_st = await self._web_request(session_cookie, "GET", f"/api/generations/{gen_id}")
                        phase_label = g_st.get("reported_phase") or g_st.get("message") or "generando"
                        wf["message"] = f"Video {idx + 1}/{total}: imagen {c_idx + 1}/{len(scenes)} ({phase_label} · {g_st.get('progress', 0)}%)…"
                        wf["updated_at"] = time.time()
                        if g_st.get("status") == "completed":
                            image_path = self._extract_generation_output_path(g_st)
                            if image_path:
                                break
                        if g_st.get("status") in {"error", "failed", "cancelled"}:
                            sc["gen_id"] = ""
                            raise WorkflowError(g_st.get("error") or "Error generando imagen de escena.")
                        await asyncio.sleep(2.0)
                    if not image_path:
                        raise WorkflowError(f"Timeout ({self.image_timeout_sec}s) generando imagen de escena {c_idx + 1}.")

                    sc["image_status"] = "completed"
                    sc["image_path"] = image_path
                    sc["image_download_url"] = self.make_download_url(image_path)
                    sc["approved"] = wf_mode == "auto"
                    self._save_workflows()
                item["images_approved"] = wf_mode == "auto"

                if wf_mode == "manual":
                    item["status"] = "awaiting_image_approval"
                    item["phase"] = "awaiting_image_approval"
                    item["progress"] = 45

            if wf.get("status") == "cancelled":
                return

            if wf_mode == "manual":
                wf["status"] = "awaiting_image_approval"
                wf["phase"] = "awaiting_image_approval"
                wf["progress"] = 45
                wf["message"] = "Imágenes listas. Revisa las escenas, regenera las que quieras y aprueba antes de generar clips."
            else:
                for idx in range(total):
                    await self._execute_clip_generation(wf_id, idx, session_cookie, defer_assembly=False)
                wf["status"] = "completed"
                wf["phase"] = "completed"
                wf["progress"] = 100
                wf["message"] = f"Completado ({len(wf['outputs'])}/{total} videos)."
        except Exception as exc:
            if wf.get("status") != "cancelled":
                wf["status"] = "error"
                wf["phase"] = "error"
                wf["error"] = str(exc)
                wf["message"] = str(exc)
        finally:
            wf["updated_at"] = time.time()
            self._save_workflows()
            self._tasks.pop(wf_id, None)

    async def _run_documentary_prepare(self, wf_id: str, session_cookie: str) -> None:
        wf = self._workflows[wf_id]
        cfg = wf["config"]
        wf_mode = wf.get("mode", "auto")
        item = wf["items"][0]

        try:
            wf["status"] = "running"
            wf["phase"] = "preparing_documentary"
            wf["message"] = "Iniciando preparación de Documental en DocuStudio…"
            wf["updated_at"] = time.time()
            self._save_workflows()

            res_map = {"480p": "720p", "720p": "720p", "1080p": "1080p"}
            prep = await self._web_request(
                session_cookie,
                "POST",
                "/api/documentaries/prepare",
                json_body={
                    "topic": item["topic"],
                    "target_minutes": max(2, int(round(int(cfg["duration_seconds"]) / 60.0))),
                    "style": cfg.get("doc_style") or "Documental cinematográfico de investigación",
                    "language": cfg.get("doc_language") or "es",
                    "voice_id": cfg.get("voice_id") or cfg.get("voice_name") or "",
                    "video_percent": int(cfg.get("doc_video_percent") or 70),
                    "resolution": res_map.get(cfg.get("resolution", "480p"), "720p"),
                },
                timeout=60.0,
            )
            doc_id = str(prep.get("id") or "")
            if not doc_id:
                raise WorkflowError("DocuStudio no devolvió ID de documental.")
            item["doc_id"] = doc_id
            self._save_workflows()

            for _ in range(1800):
                if wf.get("status") == "cancelled":
                    await self._web_request(session_cookie, "POST", f"/api/documentaries/{doc_id}/cancel")
                    return
                proj = await self._web_request(session_cookie, "GET", f"/api/documentaries/{doc_id}")
                st = str(proj.get("status") or "")
                wf["progress"] = int(proj.get("progress") or 0)
                wf["message"] = str(proj.get("message") or f"Documental: {st}…")
                wf["updated_at"] = time.time()

                raw_scenes = proj.get("scenes") or []
                item["scenes"] = [
                    {
                        "scene_index": s_idx,
                        "scene_id": str(sc.get("id") or ""),
                        "sequence": s_idx + 1,
                        "story_beat": str(sc.get("narration") or ""),
                        "image_prompt": str(sc.get("image_prompt") or ""),
                        "video_prompt": str(sc.get("search_query") or ""),
                        "duration_seconds": float(sc.get("duration_sec") or 8),
                        "image_status": "completed" if sc.get("image_path") else str(sc.get("status") or "pending"),
                        "image_path": str(sc.get("image_path") or ""),
                        "image_download_url": self.make_download_url(str(sc.get("image_path") or "")) if sc.get("image_path") else "",
                        "clip_status": "completed" if sc.get("video_path") else "pending",
                        "clip_download_url": self.make_download_url(str(sc.get("video_path") or "")) if sc.get("video_path") else "",
                        "approved": wf_mode == "auto",
                    }
                    for s_idx, sc in enumerate(raw_scenes)
                ]
                self._save_workflows()

                if st in {"ready", "awaiting_approval", "prepared"}:
                    break
                if st in {"error", "failed", "cancelled"}:
                    raise WorkflowError(proj.get("error") or proj.get("message") or "Error preparando documental.")
                await asyncio.sleep(3.0)

            if wf_mode == "manual":
                item["status"] = "awaiting_image_approval"
                item["phase"] = "awaiting_image_approval"
                wf["status"] = "awaiting_image_approval"
                wf["phase"] = "awaiting_image_approval"
                wf["progress"] = 60
                wf["message"] = "Escenas del documental listas. Revisa y aprueba antes de ensamblar."
            else:
                await self._assemble_documentary(wf_id, session_cookie)
        except Exception as exc:
            if wf.get("status") != "cancelled":
                wf["status"] = "error"
                wf["phase"] = "error"
                wf["error"] = str(exc)
                wf["message"] = str(exc)
        finally:
            wf["updated_at"] = time.time()
            self._save_workflows()
            self._tasks.pop(wf_id, None)

    async def _assemble_documentary(
        self,
        wf_id: str,
        session_cookie: str,
        *,
        manage_task_lifecycle: bool = False,
        already_started: bool = False,
    ) -> None:
        wf = self._workflows[wf_id]
        item = wf["items"][0]
        doc_id = str(item.get("doc_id") or "").strip()
        try:
            if not doc_id:
                raise WorkflowError("No hay doc_id registrado para ensamblar el documental.", code="missing_doc_id")
            item["status"] = "assembling"
            item["phase"] = "assembling"
            item["error"] = ""
            wf["status"] = "assembling"
            wf["phase"] = "assembling"
            wf["error"] = ""
            wf["message"] = "Ensamblando documental final…"
            wf["updated_at"] = time.time()
            self._save_workflows()

            if not already_started:
                await self._web_request(session_cookie, "POST", f"/api/documentaries/{doc_id}/assemble", timeout=60.0)

            deadline = time.time() + max(self.assemble_timeout_sec, 3600)
            transient_errors = 0
            while time.time() < deadline:
                if wf.get("status") == "cancelled":
                    try:
                        await self._web_request(session_cookie, "POST", f"/api/documentaries/{doc_id}/cancel")
                    except Exception:
                        pass
                    return
                try:
                    proj = await self._web_request(session_cookie, "GET", f"/api/documentaries/{doc_id}", timeout=30.0)
                    transient_errors = 0
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    transient_errors += 1
                    if transient_errors >= 3:
                        raise WorkflowError(f"Error de conexión consultando documental {doc_id}: {exc}", code="assemble_poll_failed") from exc
                    await asyncio.sleep(2.0)
                    continue

                st = str(proj.get("status") or "")
                prog = int(proj.get("progress") or 90)
                item["progress"] = prog
                wf["progress"] = prog
                wf["message"] = str(proj.get("message") or "Ensamblando documental…")
                wf["updated_at"] = time.time()
                self._save_workflows()

                if st == "completed":
                    out_path = str(proj.get("output_path") or "").strip()
                    if not out_path or not Path(out_path).is_file():
                        raise WorkflowError(
                            f"El backend marcó el documental {doc_id} como completado pero el archivo final no existe en disco.",
                            code="missing_output_file",
                        )
                    self._record_item_completed(
                        wf,
                        0,
                        doc_id=doc_id,
                        out_path=out_path,
                        message="Documental completado.",
                        finalize_workflow=True,
                    )
                    return
                if st in {"error", "failed", "cancelled"}:
                    raise WorkflowError(proj.get("error") or proj.get("message") or "Error ensamblando documental.", code="assemble_failed")
                await asyncio.sleep(3.0)

            raise WorkflowError(f"Timeout ensamblando documental (doc_id={doc_id}).", code="assemble_timeout")
        except Exception as exc:
            logger.warning("Error ensamblando documental workflow=%s doc_id=%s: %s", wf_id, doc_id, exc)
            if manage_task_lifecycle:
                self._record_item_error(
                    wf,
                    0,
                    str(exc),
                    doc_id=doc_id,
                    status="error",
                    phase="assemble_error",
                )
            else:
                raise
        finally:
            if manage_task_lifecycle:
                self._tasks.pop(wf_id, None)

    async def _start_clip_operation(
        self,
        wf_id: str,
        video_index: int,
        session_cookie: str,
        *,
        defer_assembly: bool,
    ) -> str:
        wf = self._workflows[wf_id]
        cfg = wf["config"]
        item = wf["items"][video_index]
        is_long = bool(wf["long_form"])
        dur = int(cfg["duration_seconds"])
        loras = [{"name": cfg["lora_name"], "strength": float(cfg["lora_strength"])}] if cfg.get("lora_name") else []
        model_type = str(cfg.get("video_model") or "").strip()
        video_backend = str(cfg.get("video_backend") or self._video_backend_for_model(model_type))
        rtx_normalized = self._normalize_rtx_super_resolution(str(cfg.get("rtx_super_resolution") or ""))
        ltx_vae = str(cfg.get("ltx25_video_vae") or "fast").strip().lower()
        if ltx_vae not in {"fast", "nad"}:
            ltx_vae = "fast"

        clips_payload = [
            {
                "sequence": sc["sequence"],
                "image_path": sc["image_path"],
                "video_prompt": sc["video_prompt"],
                "duration": sc["duration_seconds"],
            }
            for sc in item["scenes"]
        ]

        vid_start = await self._web_request(
            session_cookie,
            "POST",
            "/api/youtube/shorts/video",
            json_body={
                "long_form": is_long,
                "video_model": model_type,
                "video_backend": video_backend,
                "resolution": cfg["resolution"],
                "rtx_video_super_resolution": rtx_normalized,
                "ltx25_video_vae": ltx_vae,
                "loras": loras,
                "clips": clips_payload,
                "narration_audio_path": item["narration_audio_path"],
                "duration": dur,
                "defer_assembly": defer_assembly and not is_long,
            },
            timeout=60.0,
        )
        op_id = str(vid_start.get("operation_id") or "").strip()
        if not op_id:
            raise WorkflowError(f"FeymanField no devolvió operation_id al iniciar clips: {vid_start}", code="missing_operation_id")

        item["operation_id"] = op_id
        item["status"] = "generating_clips"
        item["phase"] = "video"
        item["error"] = ""
        wf["status"] = "generating_clips"
        wf["phase"] = "generating_clips"
        wf["error"] = ""
        wf["message"] = f"Video {video_index + 1}: generando clips ({model_type})…"
        wf["updated_at"] = time.time()
        self._save_workflows()
        return op_id

    async def _poll_clip_operation(
        self,
        wf_id: str,
        video_index: int,
        op_id: str,
        session_cookie: str,
        *,
        manage_task_lifecycle: bool = False,
    ) -> None:
        wf = self._workflows[wf_id]
        item = wf["items"][video_index]
        total = len(wf["items"])
        try:
            for _ in range(3600):
                if wf.get("status") == "cancelled":
                    await self._web_request(session_cookie, "POST", f"/api/youtube/shorts/video/{op_id}/cancel")
                    raise WorkflowError("Cancelado por el usuario.", code="cancelled")
                v_st = await self._web_request(session_cookie, "GET", f"/api/youtube/shorts/video/{op_id}")
                item["progress"] = int(v_st.get("progress") or 0)
                wf["progress"] = int(((video_index + (item["progress"] / 100.0)) / total) * 100)
                wf["message"] = str(v_st.get("message") or wf.get("message") or f"Video {video_index + 1}: generando clips…")
                wf["updated_at"] = time.time()

                clip_statuses = v_st.get("clip_statuses") or []
                for s_idx, cst in enumerate(clip_statuses):
                    if s_idx < len(item["scenes"]):
                        item["scenes"][s_idx]["clip_status"] = str(cst.get("status") or "pending")
                        if cst.get("output_url"):
                            item["scenes"][s_idx]["clip_download_url"] = cst["output_url"]

                if v_st.get("status") == "awaiting_approval":
                    item["status"] = "awaiting_assembly"
                    item["phase"] = "awaiting_assembly"
                    wf["status"] = "awaiting_assembly"
                    wf["phase"] = "awaiting_assembly"
                    wf["message"] = "Clips generados y esperando ensamblado final."
                    self._save_workflows()
                    return
                if v_st.get("status") == "completed":
                    out_path = self._resolve_video_output_path(v_st, op_id, is_long=bool(wf.get("long_form")))
                    if not out_path:
                        raise WorkflowError(
                            f"El backend marcó la operación {op_id} como completada pero el archivo MP4 final no existe en disco.",
                            code="missing_output_file",
                        )
                    self._record_item_completed(
                        wf,
                        video_index,
                        op_id=op_id,
                        out_path=out_path,
                        finalize_workflow=manage_task_lifecycle,
                    )
                    return
                if v_st.get("status") in {"error", "failed", "cancelled"}:
                    raise WorkflowError(v_st.get("error") or v_st.get("message") or "Error en video.", code="video_generation_failed")
                await asyncio.sleep(3.0)
            raise WorkflowError(f"Timeout esperando generación de clips (operation_id={op_id}).", code="video_timeout")
        except Exception as exc:
            logger.warning("Error en polling de clips workflow=%s op_id=%s: %s", wf_id, op_id, exc)
            if manage_task_lifecycle:
                self._record_item_error(
                    wf,
                    video_index,
                    str(exc),
                    op_id=op_id,
                    status="error",
                    phase="error",
                )
            else:
                raise
        finally:
            if manage_task_lifecycle:
                self._tasks.pop(wf_id, None)

    async def _poll_assemble_operation(
        self,
        wf_id: str,
        video_index: int,
        op_id: str,
        session_cookie: str,
        *,
        manage_task_lifecycle: bool = True,
    ) -> None:
        wf = self._workflows[wf_id]
        item = wf["items"][video_index]
        total = max(1, len(wf.get("items") or []))
        deadline = time.time() + self.assemble_timeout_sec
        transient_errors = 0
        try:
            while time.time() < deadline:
                if wf.get("status") == "cancelled":
                    try:
                        await self._web_request(session_cookie, "POST", f"/api/youtube/shorts/video/{op_id}/cancel")
                    except Exception:
                        pass
                    return

                try:
                    v_st = await self._web_request(
                        session_cookie,
                        "GET",
                        f"/api/youtube/shorts/video/{op_id}",
                        timeout=30.0,
                    )
                    transient_errors = 0
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    transient_errors += 1
                    logger.warning(
                        "Error transitorio (%d/3) consultando ensamblado workflow=%s op_id=%s: %s",
                        transient_errors,
                        wf_id,
                        op_id,
                        exc,
                    )
                    if transient_errors >= 3:
                        raise WorkflowError(
                            f"Error de conexión consultando ensamblado (operation_id={op_id}): {exc}",
                            code="assemble_poll_failed",
                        ) from exc
                    await asyncio.sleep(1.5)
                    continue

                backend_status = str(v_st.get("status") or "").strip().lower()
                backend_error = str(v_st.get("error") or "").strip()
                backend_msg = str(v_st.get("message") or "").strip()
                backend_prog = int(v_st.get("progress") or 90)

                item["operation_id"] = op_id
                clip_statuses = v_st.get("clip_statuses") or []
                for s_idx, cst in enumerate(clip_statuses):
                    if s_idx < len(item.get("scenes") or []):
                        item["scenes"][s_idx]["clip_status"] = str(cst.get("status") or "pending")
                        if cst.get("output_url"):
                            item["scenes"][s_idx]["clip_download_url"] = cst["output_url"]

                if backend_status == "completed":
                    out_path = self._resolve_video_output_path(v_st, op_id, is_long=bool(wf.get("long_form")))
                    if not out_path:
                        raise WorkflowError(
                            f"El backend marcó la operación {op_id} como completada pero el archivo MP4 final no existe en disco.",
                            code="missing_output_file",
                        )
                    self._record_item_completed(
                        wf,
                        video_index,
                        op_id=op_id,
                        out_path=out_path,
                        message="" if total > 1 else "Video final ensamblado y completado.",
                        finalize_workflow=True,
                    )
                    logger.info("Ensamblado completado workflow=%s op_id=%s output=%s", wf_id, op_id, out_path)
                    return

                if backend_status in {"error", "failed", "cancelled"}:
                    raise WorkflowError(
                        backend_error or backend_msg or f"El ensamblado falló en el backend ({backend_status}).",
                        code="assemble_failed",
                    )

                if backend_status == "awaiting_approval":
                    # app/main.py rolls back to awaiting_approval with error=... if _assemble_short_video_output fails
                    err_detail = backend_error or backend_msg or "El backend revirtió el ensamblado a awaiting_approval sin generar el MP4 final."
                    raise WorkflowError(err_detail, code="assemble_failed")

                item["status"] = "assembling"
                item["phase"] = "assembling"
                item["progress"] = max(90, min(99, backend_prog))
                wf["status"] = "assembling"
                wf["phase"] = "assembling"
                wf["progress"] = max(90, min(99, int(((video_index + (item["progress"] / 100.0)) / total) * 100)))
                wf["message"] = backend_msg or "Ensamblando video final aprobado…"
                wf["updated_at"] = time.time()
                self._save_workflows()
                await asyncio.sleep(1.5)

            raise WorkflowError(
                f"Timeout ({self.assemble_timeout_sec}s) esperando ensamblado final (operation_id={op_id}).",
                code="assemble_timeout",
            )
        except Exception as exc:
            logger.warning("Error en ensamblado workflow=%s op_id=%s: %s", wf_id, op_id, exc)
            if manage_task_lifecycle:
                self._record_item_error(
                    wf,
                    video_index,
                    str(exc),
                    op_id=op_id,
                    status="error",
                    phase="assemble_error",
                )
            else:
                raise
        finally:
            if manage_task_lifecycle:
                self._tasks.pop(wf_id, None)

    async def _execute_clip_generation(
        self,
        wf_id: str,
        video_index: int,
        session_cookie: str,
        *,
        defer_assembly: bool,
    ) -> None:
        op_id = await self._start_clip_operation(wf_id, video_index, session_cookie, defer_assembly=defer_assembly)
        await self._poll_clip_operation(wf_id, video_index, op_id, session_cookie, manage_task_lifecycle=False)

    def _get_owned_wf(self, workflow_id: str, user: str) -> tuple[dict[str, Any], dict[str, Any]]:
        perms = self.get_user_permissions(user)
        wf = self._workflows.get(workflow_id)
        if not wf:
            raise WorkflowError(f"Workflow '{workflow_id}' no encontrado.", code="not_found")
        if wf.get("owner") != perms["username"] and perms.get("role") != "admin":
            raise WorkflowError("No tienes permiso para acceder a este workflow.", code="permission_denied")
        return wf, perms

    def get_scenes(self, workflow_id: str, *, video_index: int = 0, user: str = "default") -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        items = wf.get("items") or []
        if not 0 <= video_index < len(items):
            raise WorkflowError(f"video_index={video_index} fuera de rango.", code="invalid_index")
        item = items[video_index]
        return {
            "workflow_id": workflow_id,
            "workflow_type": wf["workflow_type"],
            "mode": wf.get("mode", "auto"),
            "status": wf["status"],
            "video_index": video_index,
            "topic": item.get("topic"),
            "images_approved": bool(item.get("images_approved")),
            "scene_count": len(item.get("scenes") or []),
            "scenes": item.get("scenes") or [],
        }

    async def regenerate_scene_image(
        self,
        workflow_id: str,
        scene_index: int,
        *,
        new_image_prompt: str = "",
        video_index: int = 0,
        user: str = "default",
    ) -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        item = wf["items"][video_index]
        scenes = item.get("scenes") or []
        if not 0 <= scene_index < len(scenes):
            raise WorkflowError(f"scene_index={scene_index} fuera de rango.", code="invalid_index")
        sc = scenes[scene_index]
        prompt = str(new_image_prompt or sc.get("image_prompt") or "").strip()
        session_cookie = self._get_session_cookie(wf["owner"])

        if wf.get("is_documentary") and item.get("doc_id"):
            res = await self._web_request(
                session_cookie,
                "POST",
                f"/api/documentaries/{item['doc_id']}/scenes/{sc['scene_id']}/regen-image",
                json_body={"image_prompt": prompt},
                timeout=300.0,
            )
            new_path = str(res.get("image_path") or sc.get("image_path") or "")
        else:
            ratio = "16:9" if wf.get("long_form") else "9:16"
            gen = await self._web_request(
                session_cookie,
                "POST",
                "/api/generations",
                json_body={
                    "prompt": prompt,
                    "model_id": "maestro:qwen_image_21_7B_turbo",
                    "kind": "image",
                    "mode": "Text2Image",
                    "ratio": ratio,
                    "resolution": "720p",
                    "duration": 5,
                    "references": [],
                },
                timeout=60.0,
            )
            gen_id = gen["id"]
            new_path = ""
            deadline = time.time() + self.image_timeout_sec
            while time.time() < deadline:
                g_st = await self._web_request(session_cookie, "GET", f"/api/generations/{gen_id}")
                if g_st.get("status") == "completed":
                    new_path = self._extract_generation_output_path(g_st)
                    if new_path:
                        break
                if g_st.get("status") in {"error", "failed", "cancelled"}:
                    raise WorkflowError(g_st.get("error") or "Error regenerando imagen.")
                await asyncio.sleep(2.0)
            if not new_path:
                raise WorkflowError(f"Timeout ({self.image_timeout_sec}s) regenerando imagen de escena.")

        sc["image_prompt"] = prompt
        sc["image_path"] = new_path
        sc["image_download_url"] = self.make_download_url(new_path) if new_path else ""
        sc["approved"] = False
        item["images_approved"] = False
        wf["updated_at"] = time.time()
        self._save_workflows()
        return {"workflow_id": workflow_id, "video_index": video_index, "scene": sc}

    def approve_images(
        self,
        workflow_id: str,
        *,
        video_index: int = 0,
        approved: bool = True,
        user: str = "default",
    ) -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        item = wf["items"][video_index]
        scenes = item.get("scenes") or []
        if not scenes:
            raise WorkflowError("El workflow aún no tiene escenas generadas.", code="no_scenes")
        if approved and any(not sc.get("image_path") for sc in scenes):
            raise WorkflowError("Faltan imágenes por generar antes de aprobar.", code="incomplete_images")
        for sc in scenes:
            sc["approved"] = bool(approved)
        item["images_approved"] = bool(approved)
        wf["updated_at"] = time.time()
        self._save_workflows()
        return {
            "workflow_id": workflow_id,
            "video_index": video_index,
            "images_approved": item["images_approved"],
            "scene_count": len(scenes),
        }

    async def generate_clips(
        self,
        workflow_id: str,
        *,
        video_index: int = 0,
        defer_assembly: bool = True,
        user: str = "default",
    ) -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        if workflow_id in self._tasks and not self._tasks[workflow_id].done():
            raise WorkflowError(f"El workflow '{workflow_id}' ya tiene una tarea en ejecución.", code="already_running")
        item = wf["items"][video_index]
        if not item.get("images_approved"):
            raise WorkflowError(
                "Las imágenes deben estar aprobadas explícitamente con youtube_approve_images antes de generar clips.",
                code="approval_required",
            )
        session_cookie = self._get_session_cookie(wf["owner"])
        if wf.get("is_documentary"):
            task = asyncio.create_task(
                self._assemble_documentary(workflow_id, session_cookie, manage_task_lifecycle=True)
            )
            self._tasks[workflow_id] = task
        else:
            op_id = await self._start_clip_operation(
                workflow_id,
                video_index,
                session_cookie,
                defer_assembly=defer_assembly,
            )
            task = asyncio.create_task(
                self._poll_clip_operation(
                    workflow_id,
                    video_index,
                    op_id,
                    session_cookie,
                    manage_task_lifecycle=True,
                )
            )
            self._tasks[workflow_id] = task
        return self._public_view(wf)

    async def regenerate_clip(
        self,
        workflow_id: str,
        scene_index: int,
        *,
        new_video_prompt: str = "",
        video_index: int = 0,
        user: str = "default",
    ) -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        item = wf["items"][video_index]
        op_id = item.get("operation_id") or ""
        if not op_id:
            raise WorkflowError("No hay una operación de video activa para regenerar clips.", code="no_video_operation")
        sc = item["scenes"][scene_index]
        prompt = str(new_video_prompt or sc.get("video_prompt") or "").strip()
        session_cookie = self._get_session_cookie(wf["owner"])
        res = await self._web_request(
            session_cookie,
            "POST",
            "/api/youtube/shorts/clip/regenerate",
            json_body={
                "video_operation_id": op_id,
                "clip_index": scene_index,
                "image_path": sc["image_path"],
                "video_prompt": prompt,
            },
            timeout=60.0,
        )
        sc["video_prompt"] = prompt
        sc["clip_status"] = "regenerating"
        wf["updated_at"] = time.time()
        self._save_workflows()
        return {"workflow_id": workflow_id, "scene_index": scene_index, "regen_operation_id": res.get("operation_id")}

    async def assemble_video(
        self,
        workflow_id: str,
        *,
        video_index: int = 0,
        user: str = "default",
    ) -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        items = wf.get("items") or []
        if not 0 <= video_index < len(items):
            raise WorkflowError(f"video_index={video_index} fuera de rango.", code="invalid_index")
        item = items[video_index]
        session_cookie = self._get_session_cookie(wf["owner"])

        existing_task = self._tasks.get(workflow_id)
        if existing_task and not existing_task.done():
            if wf.get("status") == "assembling":
                try:
                    await asyncio.wait_for(asyncio.shield(existing_task), timeout=self.assemble_wait_sec)
                except asyncio.TimeoutError:
                    pass
                return self._public_view(wf)
            raise WorkflowError(f"El workflow '{workflow_id}' ya tiene una tarea en ejecución.", code="already_running")

        if wf.get("is_documentary"):
            doc_id = str(item.get("doc_id") or "").strip()
            if not doc_id:
                raise WorkflowError("No hay doc_id registrado para ensamblar el documental.", code="missing_doc_id")
            already_started = False
            try:
                proj = await self._web_request(session_cookie, "GET", f"/api/documentaries/{doc_id}", timeout=30.0)
                st = str(proj.get("status") or "").strip().lower()
                if st == "completed":
                    out_path = str(proj.get("output_path") or "").strip()
                    if out_path and Path(out_path).is_file():
                        self._record_item_completed(
                            wf,
                            video_index,
                            doc_id=doc_id,
                            out_path=out_path,
                            message="Documental completado.",
                            finalize_workflow=True,
                        )
                        return self._public_view(wf)
                elif st == "assembling":
                    already_started = True
            except Exception as exc:
                logger.warning("Pre-check documental workflow=%s doc_id=%s falló: %s", workflow_id, doc_id, exc)

            task = asyncio.create_task(
                self._assemble_documentary(
                    workflow_id,
                    session_cookie,
                    manage_task_lifecycle=True,
                    already_started=already_started,
                )
            )
            self._tasks[workflow_id] = task
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=self.assemble_wait_sec)
            except asyncio.TimeoutError:
                pass
            if wf.get("status") == "error":
                raise WorkflowError(
                    wf.get("error") or "Error ensamblando documental.",
                    code="assemble_failed",
                    details={"workflow_id": workflow_id, "doc_id": doc_id, "status": wf.get("status")},
                )
            return self._public_view(wf)

        op_id = str(item.get("operation_id") or "").strip()
        if not op_id:
            raise WorkflowError("Genera primero los clips antes de ensamblar.", code="no_video_operation")

        need_post = True
        try:
            current_st = await self._web_request(
                session_cookie,
                "GET",
                f"/api/youtube/shorts/video/{op_id}",
                timeout=30.0,
            )
            cur_status = str(current_st.get("status") or "").strip().lower()
            if cur_status == "completed":
                out_path = self._resolve_video_output_path(current_st, op_id, is_long=bool(wf.get("long_form")))
                if out_path:
                    self._record_item_completed(
                        wf,
                        video_index,
                        op_id=op_id,
                        out_path=out_path,
                        message="Video final recuperado y completado.",
                        finalize_workflow=True,
                    )
                    return self._public_view(wf)
                err_msg = f"El backend marcó la operación {op_id} como completada pero el archivo MP4 final no existe en disco."
                self._record_item_error(wf, video_index, err_msg, op_id=op_id, status="error", phase="assemble_error")
                raise WorkflowError(err_msg, code="missing_output_file", details={"workflow_id": workflow_id, "operation_id": op_id})
            if cur_status == "assembling":
                need_post = False
        except WorkflowError as exc:
            if exc.code == "missing_output_file":
                raise
            logger.warning("Pre-check de ensamblado falló workflow=%s op_id=%s: %s", workflow_id, op_id, exc)
        except Exception as exc:
            logger.warning("Pre-check de ensamblado falló workflow=%s op_id=%s: %s", workflow_id, op_id, exc)

        if need_post:
            review_paths = [sc["image_path"] for sc in (item.get("scenes") or [])]
            try:
                await self._web_request(
                    session_cookie,
                    "POST",
                    f"/api/youtube/shorts/video/{op_id}/assemble",
                    json_body={"review_image_paths": review_paths},
                    timeout=60.0,
                )
            except Exception as exc:
                self._record_item_error(
                    wf,
                    video_index,
                    str(exc),
                    op_id=op_id,
                    status="error",
                    phase="assemble_error",
                )
                raise WorkflowError(
                    str(exc),
                    code="assemble_request_failed",
                    details={"workflow_id": workflow_id, "operation_id": op_id},
                ) from exc

        item["operation_id"] = op_id
        item["status"] = "assembling"
        item["phase"] = "assembling"
        item["progress"] = max(90, int(item.get("progress") or 90))
        item["error"] = ""
        wf["status"] = "assembling"
        wf["phase"] = "assembling"
        wf["progress"] = max(90, int(wf.get("progress") or 90))
        wf["error"] = ""
        wf["message"] = "Ensamblando video final aprobado…"
        wf["updated_at"] = time.time()
        self._save_workflows()

        task = asyncio.create_task(
            self._poll_assemble_operation(
                workflow_id,
                video_index,
                op_id,
                session_cookie,
                manage_task_lifecycle=True,
            )
        )
        self._tasks[workflow_id] = task

        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=self.assemble_wait_sec)
        except asyncio.TimeoutError:
            pass

        if wf.get("status") == "error":
            raise WorkflowError(
                wf.get("error") or "Error ensamblando video final.",
                code="assemble_failed",
                details={"workflow_id": workflow_id, "operation_id": op_id, "status": wf.get("status")},
            )
        return self._public_view(wf)

    async def reconcile_workflow(self, workflow_id: str, *, attach_poller: bool = True) -> bool:
        """Synchronize an active/orphaned workflow with the backend and disk outputs.

        Returns True if the persisted workflow state was modified.
        """
        wf = self._workflows.get(workflow_id)
        if not wf:
            return False
        wf_status = str(wf.get("status") or "")
        if wf_status in {"completed", "cancelled"}:
            return False

        has_live_task = workflow_id in self._tasks and not self._tasks[workflow_id].done()
        if has_live_task and wf_status != "assembling":
            return False

        items = wf.get("items") or []
        if not items:
            return False

        try:
            session_cookie = self._get_session_cookie(wf["owner"])
        except Exception as exc:
            logger.debug("reconcile_workflow(%s): sin sesión activa para '%s': %s", workflow_id, wf.get("owner"), exc)
            # Still allow disk fallback recovery if an MP4 already exists for an assembling item
            session_cookie = ""

        changed = False
        for idx, item in enumerate(items):
            if item.get("status") == "completed" and item.get("output_path") and Path(str(item["output_path"])).is_file():
                continue

            if wf.get("is_documentary"):
                doc_id = str(item.get("doc_id") or "").strip()
                if not doc_id or not session_cookie:
                    continue
                try:
                    proj = await self._web_request(session_cookie, "GET", f"/api/documentaries/{doc_id}", timeout=20.0)
                except Exception as exc:
                    if wf_status == "assembling" and not has_live_task:
                        self._record_item_error(
                            wf,
                            idx,
                            f"No se pudo verificar el ensamblado del documental {doc_id}: {exc}",
                            doc_id=doc_id,
                            status="error",
                            phase="assemble_error",
                        )
                        changed = True
                    continue
                st = str(proj.get("status") or "").strip().lower()
                if st == "completed":
                    out_path = str(proj.get("output_path") or "").strip()
                    if out_path and Path(out_path).is_file():
                        self._record_item_completed(
                            wf,
                            idx,
                            doc_id=doc_id,
                            out_path=out_path,
                            message="Documental completado.",
                            finalize_workflow=True,
                        )
                        changed = True
                elif st in {"error", "failed", "cancelled"}:
                    self._record_item_error(
                        wf,
                        idx,
                        str(proj.get("error") or proj.get("message") or f"Documental en estado {st}."),
                        doc_id=doc_id,
                        status="cancelled" if st == "cancelled" else "error",
                        phase="cancelled" if st == "cancelled" else "assemble_error",
                    )
                    changed = True
                elif st == "assembling" and attach_poller and not has_live_task:
                    task = asyncio.create_task(
                        self._assemble_documentary(
                            workflow_id,
                            session_cookie,
                            manage_task_lifecycle=True,
                            already_started=True,
                        )
                    )
                    self._tasks[workflow_id] = task
                    has_live_task = True
                continue

            op_id = str(item.get("operation_id") or "").strip()
            if not op_id:
                continue

            v_st: dict[str, Any] | None = None
            backend_err: Exception | None = None
            if session_cookie:
                try:
                    v_st = await self._web_request(
                        session_cookie,
                        "GET",
                        f"/api/youtube/shorts/video/{op_id}",
                        timeout=20.0,
                    )
                except Exception as exc:
                    backend_err = exc

            if v_st is None:
                # Fallback: check if final MP4 already exists on disk
                disk_path = self._resolve_video_output_path(None, op_id, is_long=bool(wf.get("long_form")))
                if disk_path:
                    self._record_item_completed(
                        wf,
                        idx,
                        op_id=op_id,
                        out_path=disk_path,
                        message="Video final recuperado desde disco.",
                        finalize_workflow=True,
                    )
                    changed = True
                elif wf_status == "assembling" and not has_live_task and backend_err is not None:
                    self._record_item_error(
                        wf,
                        idx,
                        f"Error consultando estado de ensamblado (operation_id={op_id}): {backend_err}",
                        op_id=op_id,
                        status="error",
                        phase="assemble_error",
                    )
                    changed = True
                continue

            backend_status = str(v_st.get("status") or "").strip().lower()
            backend_error = str(v_st.get("error") or "").strip()
            backend_msg = str(v_st.get("message") or "").strip()

            clip_statuses = v_st.get("clip_statuses") or []
            for s_idx, cst in enumerate(clip_statuses):
                if s_idx < len(item.get("scenes") or []):
                    item["scenes"][s_idx]["clip_status"] = str(cst.get("status") or "pending")
                    if cst.get("output_url"):
                        item["scenes"][s_idx]["clip_download_url"] = cst["output_url"]

            if backend_status == "completed":
                out_path = self._resolve_video_output_path(v_st, op_id, is_long=bool(wf.get("long_form")))
                if out_path:
                    self._record_item_completed(
                        wf,
                        idx,
                        op_id=op_id,
                        out_path=out_path,
                        message="Video final completado y sincronizado con el backend.",
                        finalize_workflow=True,
                    )
                else:
                    self._record_item_error(
                        wf,
                        idx,
                        f"El backend reportó completado (operation_id={op_id}) pero el archivo MP4 final no existe en disco.",
                        op_id=op_id,
                        status="error",
                        phase="assemble_error",
                    )
                changed = True
            elif backend_status in {"error", "failed", "cancelled"}:
                self._record_item_error(
                    wf,
                    idx,
                    backend_error or backend_msg or f"Operación de video finalizó con estado '{backend_status}'.",
                    op_id=op_id,
                    status="cancelled" if backend_status == "cancelled" else "error",
                    phase="cancelled" if backend_status == "cancelled" else ("assemble_error" if wf_status == "assembling" else "error"),
                )
                changed = True
            elif backend_status == "awaiting_approval":
                if wf_status == "assembling":
                    err_detail = backend_error or backend_msg or "El ensamblado se detuvo en el backend y volvió a awaiting_approval."
                    self._record_item_error(
                        wf,
                        idx,
                        err_detail,
                        op_id=op_id,
                        status="error" if backend_error else "awaiting_assembly",
                        phase="assemble_error" if backend_error else "awaiting_assembly",
                        progress=90,
                        message=err_detail,
                    )
                    changed = True
                elif wf_status == "generating_clips":
                    item["status"] = "awaiting_assembly"
                    item["phase"] = "awaiting_assembly"
                    item["progress"] = 90
                    wf["status"] = "awaiting_assembly"
                    wf["phase"] = "awaiting_assembly"
                    wf["progress"] = 90
                    wf["message"] = "Clips generados y esperando ensamblado final."
                    wf["updated_at"] = time.time()
                    self._save_workflows()
                    changed = True
            elif backend_status == "assembling":
                if attach_poller and not has_live_task and session_cookie:
                    task = asyncio.create_task(
                        self._poll_assemble_operation(
                            workflow_id,
                            idx,
                            op_id,
                            session_cookie,
                            manage_task_lifecycle=True,
                        )
                    )
                    self._tasks[workflow_id] = task
                    has_live_task = True
            elif backend_status in {"queued", "running", "generating_video"}:
                if attach_poller and not has_live_task and session_cookie:
                    task = asyncio.create_task(
                        self._poll_clip_operation(
                            workflow_id,
                            idx,
                            op_id,
                            session_cookie,
                            manage_task_lifecycle=True,
                        )
                    )
                    self._tasks[workflow_id] = task
                    has_live_task = True

        return changed

    async def reconcile_all_active(self, *, username: str = "") -> int:
        """Reconcile all non-terminal workflows (optionally filtered by owner)."""
        reconciled = 0
        uname = username.strip().lower()
        for wf_id, wf in list(self._workflows.items()):
            if uname and str(wf.get("owner") or "").lower() != uname:
                continue
            if wf.get("status") in {"assembling", "generating_clips", "running", "queued"}:
                try:
                    if await self.reconcile_workflow(wf_id):
                        reconciled += 1
                except Exception as exc:
                    logger.warning("Error reconciliando workflow=%s: %s", wf_id, exc)
        return reconciled

    def _public_view(self, wf: dict[str, Any]) -> dict[str, Any]:
        elapsed = max(1.0, time.time() - float(wf.get("created_at") or time.time()))
        prog = int(wf.get("progress") or 0)
        eta_seconds = int((elapsed / prog) * (100 - prog)) if 0 < prog < 100 and wf.get("status") in {"running", "generating_clips", "assembling"} else None
        return {
            "workflow_id": wf["id"],
            "owner": wf["owner"],
            "workflow_type": wf["workflow_type"],
            "mode": wf.get("mode", "auto"),
            "long_form": wf["long_form"],
            "is_documentary": bool(wf.get("is_documentary")),
            "status": wf["status"],
            "phase": wf["phase"],
            "progress": prog,
            "eta_seconds": eta_seconds,
            "message": wf["message"],
            "created_at": wf["created_at"],
            "updated_at": wf["updated_at"],
            "fingerprint": wf.get("fingerprint") or "",
            "config": {k: v for k, v in (wf.get("config") or {}).items() if k != "voice_reference_path"},
            "items": [
                {
                    "index": it["index"],
                    "topic": it["topic"],
                    "status": it["status"],
                    "phase": it["phase"],
                    "progress": it["progress"],
                    "images_approved": bool(it.get("images_approved")),
                    "scene_count": len(it.get("scenes") or []),
                    "operation_id": it.get("operation_id") or "",
                    "doc_id": it.get("doc_id") or "",
                    "output_path": it.get("output_path") or "",
                    "download_url": it.get("download_url") or "",
                    "error": it.get("error") or "",
                }
                for it in (wf.get("items") or [])
            ],
            "outputs": wf.get("outputs") or [],
            "error": wf.get("error") or "",
        }

    def get_workflow_status(self, workflow_id: str, user: str = "default") -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        return self._public_view(wf)

    async def get_workflow_status_async(self, workflow_id: str, user: str = "default") -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        if wf.get("status") in {"assembling", "generating_clips", "running", "queued"}:
            await self.reconcile_workflow(workflow_id)
        return self._public_view(wf)

    def list_workflows(self, user: str = "default", limit: int = 20) -> dict[str, Any]:
        perms = self.get_user_permissions(user)
        uname = perms["username"]
        is_admin = perms.get("role") == "admin"
        items = [
            self._public_view(wf)
            for wf in self._workflows.values()
            if is_admin or wf.get("owner") == uname
        ]
        items.sort(key=lambda x: float(x.get("updated_at", 0)), reverse=True)
        return {"user": uname, "count": len(items[:limit]), "workflows": items[:limit]}

    async def list_workflows_async(self, user: str = "default", limit: int = 20) -> dict[str, Any]:
        perms = self.get_user_permissions(user)
        uname = perms["username"]
        is_admin = perms.get("role") == "admin"
        await self.reconcile_all_active(username="" if is_admin else uname)
        return self.list_workflows(user=user, limit=limit)

    async def cancel_workflow(self, workflow_id: str, user: str = "default") -> dict[str, Any]:
        wf, _ = self._get_owned_wf(workflow_id, user)
        wf["status"] = "cancelled"
        wf["phase"] = "cancelled"
        wf["message"] = "Cancelado por el usuario."
        for it in wf.get("items") or []:
            if it.get("status") not in {"completed", "cancelled"}:
                it["status"] = "cancelled"
                it["phase"] = "cancelled"
        wf["updated_at"] = time.time()
        self._save_workflows()
        task = self._tasks.get(workflow_id)
        if task and not task.done():
            task.cancel()
        return self._public_view(wf)

    async def resume_workflow(
        self,
        workflow_id: str,
        *,
        mode: str = "",
        user: str = "default",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        wf, perms = self._get_owned_wf(workflow_id, user)
        if workflow_id in self._tasks and not self._tasks[workflow_id].done():
            raise WorkflowError(f"El workflow '{workflow_id}' ya se está ejecutando.", code="already_running")

        target_mode = str(mode or wf.get("mode") or "auto").strip().lower()
        if target_mode not in {"auto", "manual"}:
            raise WorkflowError("mode debe ser 'auto' o 'manual'.", code="invalid_mode")

        item = (wf.get("items") or [{}])[0]
        has_script = bool(item.get("script"))
        narr_path = str(item.get("narration_audio_path") or "")
        has_narration = bool(narr_path and Path(narr_path).is_file())
        scenes = item.get("scenes") or []
        completed_images = sum(1 for sc in scenes if sc.get("image_path") and Path(str(sc.get("image_path"))).is_file())

        if dry_run:
            return {
                "dry_run": True,
                "resumable": True,
                "workflow_id": workflow_id,
                "current_status": wf.get("status"),
                "target_mode": target_mode,
                "has_script": has_script,
                "has_narration": has_narration,
                "narration_audio_path": narr_path if has_narration else "",
                "total_scenes_saved": len(scenes),
                "completed_images_saved": completed_images,
                "will_skip_narration": has_narration,
                "will_skip_completed_images": completed_images > 0,
            }

        session_cookie = self._get_session_cookie(wf["owner"])
        await self.reconcile_all_active(username=wf["owner"])
        async with self._lock:
            await self._check_concurrency_and_dedup(
                username=wf["owner"],
                perms=perms,
                fingerprint=f"resume-{workflow_id}-{time.time()}",
                allow_duplicate=True,
            )
            wf["mode"] = target_mode
            wf["status"] = "queued"
            wf["phase"] = "resuming"
            wf["error"] = ""
            wf["message"] = f"Reanudando workflow en modo {target_mode}…"
            wf["updated_at"] = time.time()
            self._save_workflows()

            if wf.get("is_documentary"):
                task = asyncio.create_task(self._run_documentary_prepare(workflow_id, session_cookie))
            else:
                task = asyncio.create_task(self._run_prepare_images(workflow_id, session_cookie))
            self._tasks[workflow_id] = task

        return self._public_view(wf)
