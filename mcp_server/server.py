#!/usr/bin/env python3
"""FeymanField MCP Server.

Exposes FeymanField / Feyman Engine local AI generation capabilities (images, videos,
upscaling, music, Prompt Master LLM, OmniVoice voice cloning, dual-GPU status,
models, LoRAs, and job management) over the Model Context Protocol (stdio).

Designed to run standalone without touching or restarting feymanfield.service.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import socket
import sys
import tempfile
import time
import uuid
import wave
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx

from youtube_oauth import YouTubeOAuthManager
from youtube_workflows import WorkflowError, YouTubeWorkflowManager

try:
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]
    try:
        from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef]
    except ImportError:
        class ToolError(RuntimeError):  # type: ignore[no-redef]
            pass

# Always log to stderr so stdout stays strictly JSON-RPC.
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="[feymanfield-mcp] %(levelname)s: %(message)s",
)
logger = logging.getLogger("feymanfield-mcp")

# ---------------------------------------------------------------------------
# Configuration & Paths
# ---------------------------------------------------------------------------

FEYMAN_ROOT = Path(
    os.getenv(
        "FEYMAN_ROOT",
        str(Path(__file__).resolve().parents[1]),
    )
).expanduser()
if str(FEYMAN_ROOT) not in sys.path:
    sys.path.insert(0, str(FEYMAN_ROOT))
try:
    from app.settings_store import get_setting
except Exception:
    def get_setting(section, key, default=""):
        return default

DATA_DIR = FEYMAN_ROOT / "data"
ENGINE_OUTPUTS_DIR = FEYMAN_ROOT / "vendor" / "feyman-engine" / "app" / "outputs"
MCP_OUTPUTS_DIR = DATA_DIR / "mcp_outputs"
AUDIO_PROFILES_FILE = DATA_DIR / "audio_profiles.json"
AUDIO_REFERENCES_DIR = DATA_DIR / "audio_references"
LORA_DESCRIPTIONS_FILE = DATA_DIR / "lora_descriptions_custom.json"

OMNIVOICE_RUNTIME_PYTHON = DATA_DIR / "omnivoice_runtime" / ".venv" / "bin" / "python"
OMNIVOICE_WORKER = FEYMAN_ROOT / "scripts" / "omnivoice_clone_worker.py"
OMNIVOICE_MODEL_DIR = Path(
    os.getenv(
        "FEYMAN_OMNIVOICE_MODEL_DIR",
        str(get_setting("paths", "omnivoice_model_dir", str(FEYMAN_ROOT / "vendor" / "feyman-engine" / "app" / "ckpts" / "omnivoice"))),
    )
).expanduser()

PROMPT_LLM_PYTHON = Path(
    os.getenv(
        "FEYMAN_PROMPT_LLM_PYTHON",
        str(FEYMAN_ROOT / "cinema-agents" / ".image-venv" / "bin" / "python"),
    )
)
PROMPT_LLM_WORKER = FEYMAN_ROOT / "app" / "prompt_llm_worker.py"
PROMPT_LLM_DIR = DATA_DIR / "prompt-llm"
RTX_VSR_PYTHON = Path(os.getenv("FEYMAN_RTX_VSR_PYTHON", str(FEYMAN_ROOT / "vendor" / "rtx-vsr" / ".venv" / "bin" / "python")))
RTX_VSR_WORKER = FEYMAN_ROOT / "app" / "rtx_vsr_worker.py"
FFMPEG_WRAPPER_DIR = FEYMAN_ROOT / "vendor" / "feyman-engine" / "app" / "ffmpeg_wrappers"

_engine_urls_env = (os.getenv("FEYMAN_ENGINE_URLS") or str(get_setting("services", "engine_urls", ""))).strip()
_gpu_engine_map = os.getenv("FEYMAN_GPU_ENGINE_URLS", "").strip()
if not _engine_urls_env and _gpu_engine_map:
    indexed_urls = {}
    for item in _gpu_engine_map.split(","):
        if "=" in item:
            gpu_index, gpu_url = item.split("=", 1)
            if gpu_index.strip().isdigit() and gpu_url.strip():
                indexed_urls[int(gpu_index.strip())] = gpu_url.strip()
    _engine_urls_env = ",".join(indexed_urls[index] for index in sorted(indexed_urls))
if not _engine_urls_env:
    engine_port = os.getenv("FEYMAN_ENGINE_PORT", "42014")
    engine_gpu1_port = os.getenv("FEYMAN_ENGINE_PORT_GPU1", "42016")
    _engine_urls_env = f"http://127.0.0.1:{engine_port},http://127.0.0.1:{engine_gpu1_port}"

ENGINE_URLS: list[str] = [
    u.strip().rstrip("/")
    for u in _engine_urls_env.split(",")
    if u.strip()
]

FEYMAN_WEB_URL = os.getenv("FEYMAN_WEB_URL", "http://127.0.0.1:8791").rstrip("/")
FEYMAN_OUTPUTS_DIR = DATA_DIR / "outputs"
PODCASTS_DIR = DATA_DIR / "podcasts"
REFERENCE_ASSETS_DIR = MCP_OUTPUTS_DIR / "reference_assets"
PODCAST_OWNER = os.getenv("FEYMAN_MCP_OWNER", str(get_setting("profile", "default_user", "default"))).strip() or "default"

PUBLIC_MCP_BASE_URL = (os.getenv("FEYMAN_MCP_PUBLIC_URL") or str(get_setting("services", "mcp_public_url", "")) or f"http://127.0.0.1:{os.getenv('FEYMAN_MCP_PORT', '8792')}").rstrip("/")


def _allowed_output_roots() -> list[Path]:
    return [ENGINE_OUTPUTS_DIR, FEYMAN_OUTPUTS_DIR, MCP_OUTPUTS_DIR, PODCASTS_DIR]


def _make_download_url(path_str: str) -> str:
    if not path_str:
        return ""
    p = Path(path_str).expanduser()
    try:
        resolved = p.resolve()
    except Exception:
        resolved = p
    for root in _allowed_output_roots():
        try:
            rel = resolved.relative_to(root.resolve())
            return f"{PUBLIC_MCP_BASE_URL}/files/{quote(rel.as_posix(), safe='/')}"
        except Exception:
            continue
    return f"{PUBLIC_MCP_BASE_URL}/files/{quote(p.name, safe='')}"


def _find_served_output_file(rel_path: str) -> Path | None:
    cleaned = unquote(rel_path).lstrip("/")
    if not cleaned or ".." in Path(cleaned).parts:
        return None
    for root in _allowed_output_roots():
        try:
            root_resolved = root.resolve()
            candidate = (root_resolved / cleaned).resolve()
            candidate.relative_to(root_resolved)
            if candidate.is_file():
                return candidate
        except Exception:
            continue
    return None

# In-memory map of job_id -> engine_url so status/cancel calls hit the right GPU.
_JOB_GPU_MAP: dict[str, str] = {}

mcp = MCPServer("feymanfield")

_orig_mcp_tool = mcp.tool


def _format_tool_error(exc: Exception) -> str:
    if isinstance(exc, WorkflowError):
        prefix = f"[{exc.code}] " if getattr(exc, "code", "") else ""
        details = getattr(exc, "details", None)
        if details:
            try:
                details_str = json.dumps(details, ensure_ascii=False)
                return f"{prefix}{exc} (detalles: {details_str})"
            except Exception:
                pass
        return f"{prefix}{exc}"
    if isinstance(exc, httpx.HTTPStatusError):
        detail = ""
        try:
            payload = exc.response.json()
            if isinstance(payload, dict):
                detail = str(payload.get("detail") or payload.get("error") or "")
        except Exception:
            detail = (exc.response.text or "")[:300]
        return f"HTTP {exc.response.status_code} en {exc.request.url}: {detail or exc}"
    return f"{type(exc).__name__}: {exc}"


def _guarded_mcp_tool(*d_args: Any, **d_kwargs: Any) -> Any:
    raw_decorator = _orig_mcp_tool(*d_args, **d_kwargs)

    def _decorator(fn: Any) -> Any:
        if asyncio.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def _async_wrapper(*args: Any, **kwargs: Any) -> Any:
                try:
                    return await fn(*args, **kwargs)
                except ToolError:
                    raise
                except Exception as exc:
                    msg = _format_tool_error(exc)
                    logger.warning("Tool '%s' error: %s", fn.__name__, msg)
                    raise ToolError(msg) from exc

            return raw_decorator(_async_wrapper)

        @functools.wraps(fn)
        def _sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except ToolError:
                raise
            except Exception as exc:
                msg = _format_tool_error(exc)
                logger.warning("Tool '%s' error: %s", fn.__name__, msg)
                raise ToolError(msg) from exc

        return raw_decorator(_sync_wrapper)

    return _decorator


mcp.tool = _guarded_mcp_tool  # type: ignore[method-assign]

try:
    from .podcast_workflows import register_podcast_tools
    from .h3_dwd_workflows import register_h3_dwd_tools
except ImportError:
    from podcast_workflows import register_podcast_tools
    from h3_dwd_workflows import register_h3_dwd_tools

register_podcast_tools(
    mcp,
    root=FEYMAN_ROOT,
    data_dir=DATA_DIR,
    outputs_dir=MCP_OUTPUTS_DIR,
    ffmpeg_dir=FFMPEG_WRAPPER_DIR,
    make_download_url=_make_download_url,
)

H3_DWD_TOOLS = register_h3_dwd_tools(
    mcp,
    root=FEYMAN_ROOT,
    data_dir=DATA_DIR,
    outputs_dir=MCP_OUTPUTS_DIR,
    engine_urls=ENGINE_URLS,
    make_download_url=_make_download_url,
)


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _gpu_index_for_url(url: str) -> int:
    try:
        return ENGINE_URLS.index(url)
    except ValueError:
        return 0


def _resolve_output_path(item: Any) -> str:
    """Resolve a Feyman Engine output entry (filename, dict, or path) to an absolute path."""
    if isinstance(item, dict):
        raw = str(item.get("path") or item.get("file") or item.get("name") or "")
    else:
        raw = str(item or "")
    raw = raw.strip()
    if not raw:
        return ""
    p = Path(raw)
    if p.is_absolute() and p.exists():
        return str(p)
    candidate = ENGINE_OUTPUTS_DIR / p.name
    if candidate.exists():
        return str(candidate)
    return raw


def _is_active_job(job: dict[str, Any]) -> bool:
    status = str(job.get("status") or "").lower()
    return status in {"queued", "pending", "running", "processing", "starting", "in_progress"}


def _is_terminal_status(status: str) -> bool:
    return status.lower() in {"completed", "done", "succeeded", "success", "failed", "error", "cancelled", "canceled"}


async def _http_json(
    method: str,
    url: str,
    *,
    json_body: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.request(method, url, json=json_body)
        resp.raise_for_status()
        return resp.json()


async def _upload_file_to_engine(
    engine_url: str,
    local_path: str,
    *,
    is_audio: bool = False,
) -> str:
    """Upload a local file, HTTP(S) URL, or base64 data URI to Feyman Engine and return its uploaded path."""
    src = local_path.strip()
    temp_file: Path | None = None
    try:
        if src.startswith(("http://", "https://")):
            async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
                r = await client.get(src)
                r.raise_for_status()
                url_name = Path(unquote(src.split("?", 1)[0])).name or ("ref.wav" if is_audio else "ref.png")
                suffix = Path(url_name).suffix or (".wav" if is_audio else ".png")
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                    tf.write(r.content)
                    temp_file = Path(tf.name)
                path = temp_file
                upload_name = url_name
        elif src.startswith("data:") and ";base64," in src:
            header, b64_data = src.split(";base64,", 1)
            mime = header[5:].split(";", 1)[0].strip()
            ext = mimetypes.guess_extension(mime) or (".wav" if is_audio else ".png")
            raw_bytes = base64.b64decode(b64_data)
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tf:
                tf.write(raw_bytes)
                temp_file = Path(tf.name)
            path = temp_file
            upload_name = f"upload_{uuid.uuid4().hex[:8]}{ext}"
        else:
            path = Path(src).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"Archivo local no encontrado: {path}")
            upload_name = path.name

        endpoint = f"{engine_url}/api/v1/upload-audio" if is_audio else f"{engine_url}/api/v1/upload"
        async with httpx.AsyncClient(timeout=120.0) as client:
            with path.open("rb") as fh:
                files = {"file": (upload_name, fh, "application/octet-stream")}
                resp = await client.post(endpoint, files=files)
                resp.raise_for_status()
                data = resp.json()
    finally:
        if temp_file is not None:
            try:
                temp_file.unlink(missing_ok=True)
            except Exception:
                pass

    uploaded = (
        data.get("path")
        or data.get("filepath")
        or data.get("file_path")
        or data.get("filename")
        or data.get("name")
        or data.get("url")
    )
    if not uploaded:
        raise RuntimeError(f"Feyman Engine no devolvió ruta de archivo subido: {data}")
    return str(uploaded)


async def _select_engine(gpu: str | int = "auto") -> tuple[str, int]:
    """Select an active engine by explicit index or by queue and live GPU load."""
    gpu_str = str(gpu).strip().lower()
    if gpu_str not in {"", "auto"}:
        idx = int(gpu_str)
        if idx < 0 or idx >= len(ENGINE_URLS):
            raise ValueError(f"GPU inválida '{gpu}'. Disponibles: 0..{len(ENGINE_URLS) - 1}")
        return ENGINE_URLS[idx], idx

    best_url: str | None = None
    best_idx = 0
    best_score = (10**9, 1.0, 100, 10**9)

    async with httpx.AsyncClient(timeout=5.0) as client:
        for idx, url in enumerate(ENGINE_URLS):
            try:
                resp = await client.get(f"{url}/api/v1/jobs")
                if resp.status_code != 200:
                    continue
                data = resp.json()
                jobs = data.get("jobs", []) if isinstance(data, dict) else []
                active = sum(1 for j in jobs if isinstance(j, dict) and _is_active_job(j))
                stats_resp = await client.get(f"{url}/api/v1/system-stats")
                if stats_resp.status_code != 200:
                    continue
                stats_data = stats_resp.json()
                gpu_stats = stats_data.get("gpu", {}) if isinstance(stats_data, dict) else {}
                if not isinstance(gpu_stats, dict) or gpu_stats.get("available") is False:
                    continue
                vram_total = float(gpu_stats.get("vram_total_gb") or 0)
                vram_used = float(gpu_stats.get("vram_used_gb") or 0)
                vram_ratio = float(gpu_stats.get("vram_percent") or (100 * vram_used / vram_total if vram_total else 100)) / 100
                utilization = int(gpu_stats.get("utilization") or 0)
                score = (active, round(vram_ratio, 3), utilization, idx)
                if score < best_score:
                    best_score = score
                    best_url = url
                    best_idx = idx
            except Exception:
                continue

    if best_url is None:
        raise RuntimeError(
            f"Ninguna instancia de Feyman Engine respondió en {', '.join(ENGINE_URLS)}. "
            "Verifica que feymanfield.service esté activo."
        )
    return best_url, best_idx


async def _find_job_status(job_id: str, gpu: str | int = "auto") -> dict[str, Any]:
    """Query Feyman Engine for job status, searching cached GPU first then all GPUs."""
    candidates: list[str] = []
    gpu_str = str(gpu).strip().lower()
    if gpu_str not in {"", "auto"}:
        idx = int(gpu_str)
        candidates.append(ENGINE_URLS[idx])
    else:
        if job_id in _JOB_GPU_MAP:
            candidates.append(_JOB_GPU_MAP[job_id])
        for url in ENGINE_URLS:
            if url not in candidates:
                candidates.append(url)

    last_error = ""
    async with httpx.AsyncClient(timeout=15.0) as client:
        for url in candidates:
            try:
                resp = await client.get(f"{url}/api/v1/status/{quote(job_id, safe='')}")
                if resp.status_code == 200:
                    data = resp.json()
                    _JOB_GPU_MAP[job_id] = url
                    raw_outputs = data.get("outputs") or []
                    if isinstance(raw_outputs, str):
                        raw_outputs = [raw_outputs]
                    resolved_outputs = [
                        p for p in (_resolve_output_path(o) for o in raw_outputs) if p
                    ]
                    download_urls = [_make_download_url(p) for p in resolved_outputs]
                    return {
                        "job_id": job_id,
                        "gpu": _gpu_index_for_url(url),
                        "engine_url": url,
                        "status": data.get("status"),
                        "progress": data.get("progress"),
                        "message": data.get("message") or data.get("detail") or "",
                        "error": data.get("error"),
                        "output_paths": resolved_outputs,
                        "download_urls": download_urls,
                        "raw": data,
                    }
                last_error = f"HTTP {resp.status_code} en {url}"
            except Exception as exc:
                last_error = f"{url}: {exc}"

    return {
        "job_id": job_id,
        "status": "not_found",
        "error": last_error or "Trabajo no encontrado en ninguna GPU de Feyman Engine.",
        "output_paths": [],
    }


async def _poll_until_done(
    job_id: str,
    *,
    timeout_seconds: float = 300.0,
    poll_interval: float = 2.5,
    gpu: str | int = "auto",
) -> dict[str, Any]:
    deadline = time.monotonic() + max(5.0, float(timeout_seconds))
    interval = max(1.0, float(poll_interval))
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = await _find_job_status(job_id, gpu=gpu)
        status = str(last.get("status") or "").lower()
        if _is_terminal_status(status) or status == "not_found":
            return last
        await asyncio.sleep(interval)

    last["timed_out"] = True
    last["note"] = (
        f"El trabajo sigue corriendo tras {timeout_seconds}s. "
        "Usa get_job_status(job_id) o wait_for_job(job_id) para seguir esperando."
    )
    return last


def _find_prompt_llm_model() -> Path:
    env_model = os.getenv("FEYMAN_PROMPT_LLM_MODEL", "").strip()
    if env_model:
        p = Path(env_model).expanduser()
        if p.is_file():
            return p

    preferred = PROMPT_LLM_DIR / "Dolphin3.0-Llama3.1-8B"
    if preferred.is_dir():
        ggufs = sorted(preferred.glob("*.gguf"))
        if ggufs:
            return ggufs[0]

    if PROMPT_LLM_DIR.is_dir():
        ggufs = sorted(PROMPT_LLM_DIR.rglob("*.gguf"))
        if ggufs:
            return ggufs[0]

    raise FileNotFoundError(
        f"No se encontró ningún modelo .gguf en {PROMPT_LLM_DIR} para Prompt Master."
    )


def _load_lora_descriptions() -> dict[str, Any]:
    if not LORA_DESCRIPTIONS_FILE.is_file():
        return {}
    try:
        data = json.loads(LORA_DESCRIPTIONS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _classify_model(m: dict[str, Any]) -> str:
    family = str(m.get("family") or "").lower()
    mtype = str(m.get("model_type") or "").lower()
    if family in {"tts", "audio", "music"} or any(
        k in mtype for k in ("tts", "yue", "ace_step", "mmaudio", "audio")
    ):
        return "audio"
    if (
        family in {"krea2", "qwen", "flux", "flux2", "zimage", "sdxl", "image"}
        or "image" in mtype
        or "krea" in mtype
    ):
        return "image"
    return "video"


# ---------------------------------------------------------------------------
# MCP Tools: Status, Models & LoRAs
# ---------------------------------------------------------------------------


@mcp.tool()
async def feymanfield_status() -> dict[str, Any]:
    """Devuelve el estado en vivo de FeymanField y todas las GPUs configuradas (VRAM, RAM, CPU y trabajos activos)."""
    gpus: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=5.0) as client:
        for idx, url in enumerate(ENGINE_URLS):
            entry: dict[str, Any] = {"gpu": idx, "url": url, "online": False}
            try:
                stats_r = await client.get(f"{url}/api/v1/system-stats")
                jobs_r = await client.get(f"{url}/api/v1/jobs")
                entry["online"] = stats_r.status_code == 200
                if stats_r.status_code == 200:
                    entry["stats"] = stats_r.json()
                if jobs_r.status_code == 200:
                    jobs = jobs_r.json().get("jobs", [])
                    active = [j for j in jobs if isinstance(j, dict) and _is_active_job(j)]
                    entry["active_jobs_count"] = len(active)
                    entry["active_jobs"] = [
                        {
                            "job_id": j.get("job_id") or j.get("id"),
                            "status": j.get("status"),
                            "progress": j.get("progress"),
                            "model_type": j.get("model_type"),
                        }
                        for j in active[:10]
                    ]
            except Exception as exc:
                entry["error"] = str(exc)
            gpus.append(entry)

        web_online = False
        try:
            wr = await client.get(f"{FEYMAN_WEB_URL}/")
            web_online = wr.status_code < 500
        except Exception:
            web_online = False

    return {
        "feymanfield_web": {"url": FEYMAN_WEB_URL, "online": web_online},
        "engine_gpus": gpus,
        "h3_dwd_jobs": H3_DWD_TOOLS.active_jobs(),
        "outputs_dir": str(ENGINE_OUTPUTS_DIR),
    }


@mcp.tool()
async def list_models(
    downloaded_only: bool = True,
    category: str = "all",
) -> dict[str, Any]:
    """Lista los modelos disponibles en FeymanField/Feyman Engine.

    Args:
        downloaded_only: Si es True (recomendado), muestra solo los modelos ya descargados y listos para usar.
        category: Filtro de categoría: 'all', 'image', 'video' o 'audio'.
    """
    url, gpu_idx = await _select_engine("auto")
    data = await _http_json("GET", f"{url}/api/v1/models", timeout=20.0)
    models = data.get("models", []) if isinstance(data, dict) else []
    cat_filter = category.strip().lower()

    results: list[dict[str, Any]] = []
    for m in models:
        if not isinstance(m, dict):
            continue
        is_dl = bool(m.get("is_downloaded"))
        if downloaded_only and not is_dl:
            continue
        cat = _classify_model(m)
        if cat_filter not in {"", "all"} and cat != cat_filter:
            continue
        results.append(
            {
                "model_type": m.get("model_type"),
                "name": m.get("name"),
                "category": cat,
                "family": m.get("family"),
                "is_downloaded": is_dl,
                "is_t2v": bool(m.get("is_t2v")),
                "is_i2v": bool(m.get("is_i2v")),
                "supports_end_frame": bool(m.get("supports_end_frame")),
                "supports_audio_input": bool(m.get("supports_audio_input")),
                "fps": m.get("fps"),
            }
        )

    dwd = H3_DWD_TOOLS.catalog_entry()
    if (cat_filter in {"", "all", "video"}
            and (not downloaded_only or dwd["is_downloaded"])
            and not any(m.get("model_type") == "minimax_h3_dwd" for m in results)):
        results.append(dwd)

    return {
        "gpu_queried": gpu_idx,
        "count": len(results),
        "models": results,
    }


@mcp.tool()
async def get_model_defaults(model_type: str) -> dict[str, Any]:
    """Obtiene los parámetros por defecto exactos de un modelo en Feyman Engine (resolución, pasos, frames, etc.)."""
    if model_type.strip() == "minimax_h3_dwd":
        return {
            "model_type": "minimax_h3_dwd", "name": "MiniMax H3 DWD · Pruned · 4 pasos",
            "duration_seconds": 10, "duration_min": 5, "duration_max": 15,
            "window_seconds": 5, "resolution": "720p", "steps": 4,
            "returns_audio": True, "external_audio_guide": False,
        }
    url, _ = await _select_engine("auto")
    defaults = await _http_json(
        "GET",
        f"{url}/api/v1/defaults/{quote(model_type, safe='')}",
        timeout=15.0,
    )
    return {"model_type": model_type, "defaults": defaults}


@mcp.tool()
async def get_model_options(model_type: str) -> dict[str, Any]:
    """Obtiene TODAS las opciones de la página de FeymanField para un modelo de imagen, I2I o video:
    resoluciones y aspectos válidos, pasos (min/max/default), guidance, flow_shift, sample_solvers,
    VAE decoders (LTX 2.5 / MiniMax H3), upscalers, frames/fps y capacidades de imagen a imagen / video.
    Llama a esta herramienta antes de generate_image o generate_video si necesitas mostrar o elegir opciones exactas.
    """
    if model_type.strip() == "minimax_h3_dwd":
        return {
            "model_type": "minimax_h3_dwd", "architecture": "MiniMax H3 Pruned DWD",
            "resolution_presets": {"480p": ["16:9", "9:16", "1:1", "4:5"],
                                   "580p": ["16:9", "9:16", "1:1", "4:5"],
                                   "720p": ["16:9", "9:16", "1:1", "4:5"]},
            "steps": {"default": 4, "min": 2, "max": 12},
            "video": {"fps": 24, "duration_min_seconds": 5,
                      "duration_max_seconds": 15, "window_seconds": 5,
                      "supports_start_frame": True, "supports_end_frame": True,
                      "returns_audio": True, "supports_external_audio_guide": False,
                      "multi_window": True, "continuity": "last frame to next window"},
            "upscalers": {"rtx_vsr_scale_choices": ["", "1.5", "2", "3"]},
        }
    url, _ = await _select_engine("auto")
    enc = quote(model_type.strip(), safe="")
    options = await _http_json("GET", f"{url}/api/v1/model-options/{enc}", timeout=15.0)
    defaults = await _http_json("GET", f"{url}/api/v1/defaults/{enc}", timeout=15.0)
    opt = options if isinstance(options, dict) else {}
    defs = defaults if isinstance(defaults, dict) else {}

    vae_decoders: dict[str, Any] = {}
    if opt.get("ltx25_video_vae_choices"):
        vae_decoders["ltx25_video_vae"] = {
            "default": opt.get("ltx25_video_vae_default", "nad"),
            "choices": opt.get("ltx25_video_vae_choices"),
        }
    if opt.get("minimax_h3_video_vae_choices"):
        vae_decoders["minimax_h3_video_vae"] = {
            "default": opt.get("minimax_h3_video_vae_default", "auto"),
            "choices": opt.get("minimax_h3_video_vae_choices"),
        }

    return {
        "model_type": model_type.strip(),
        "architecture": opt.get("architecture"),
        "resolution_preset_order": opt.get("resolution_preset_order") or [],
        "resolution_presets": opt.get("resolution_presets") or {},
        "image_aspect_presets": {
            "1K": {"1:1": "1024x1024", "16:9": "1344x768", "9:16": "768x1344", "4:3": "1152x896", "3:4": "896x1152", "4:5": "896x1120", "21:9": "1536x640"},
            "2K": {"1:1": "2048x2048", "16:9": "2560x1440", "9:16": "1440x2560", "4:5": "1664x2080"},
        },
        "supports_auto_aspect": bool(opt.get("supports_auto_aspect")),
        "steps": {
            "default": opt.get("default_num_inference_steps", defs.get("num_inference_steps")),
            "min": opt.get("inference_steps_min"),
            "max": opt.get("inference_steps_max"),
            "locked": bool(opt.get("lock_inference_steps")),
        },
        "guidance": {
            "default_guidance_scale": opt.get("default_guidance_scale", defs.get("guidance_scale")),
            "locked": bool(opt.get("lock_guidance_scale")),
            "audio_guidance": opt.get("audio_guidance"),
            "flow_shift": defs.get("flow_shift", opt.get("flow_shift")),
        },
        "sample_solvers": opt.get("sample_solvers") or [],
        "vae_decoders": vae_decoders,
        "upscalers": {
            "default_upscale_media": {"method": "rtx_vsr_3", "scale": 3.0},
            "rtx_vsr_available": RTX_VSR_PYTHON.is_file() and RTX_VSR_WORKER.is_file(),
            "rtx_vsr_methods": ["rtx_vsr_3", "rtx_vsr_2", "rtx_vsr_1.5"],
            "engine_upscale_methods": ["flashvsr2", "realesrgan", "seedvr2"],
            "vae_upsamplers": opt.get("vae_upsamplers") or {},
            "vae_upsampler_modes": opt.get("vae_upsampler_modes") or [],
            "spatial_upsampling_choices": ["", "1.5x", "2x", "3x"],
            "temporal_upsampling_choices": ["", "rife2", "rife4"],
        },
        "video": {
            "fps": opt.get("fps"),
            "frames_minimum": opt.get("frames_minimum"),
            "frames_maximum": opt.get("frames_maximum"),
            "frames_steps": opt.get("frames_steps"),
            "supports_end_frame": bool(opt.get("supports_end_frame")),
            "video_continuation": bool(opt.get("video_continuation")),
            "returns_audio": bool(opt.get("returns_audio")),
            "multi_window": bool(opt.get("multi_window_sequence_controls") or opt.get("sliding_window")),
        },
        "image_to_image": {
            "max_image_refs": opt.get("max_image_refs"),
            "no_negative_prompt": bool(opt.get("no_negative_prompt")),
            "model_modes": opt.get("model_modes"),
        },
        "defaults": defs,
    }


@mcp.tool()
async def list_loras(model_type: str) -> dict[str, Any]:
    """Lista los LoRAs instalados para un modelo (ej. 'krea2_turbo', 'minimax_h3_fused_turbo', 'ltx2_25')."""
    url, _ = await _select_engine("auto")
    data = await _http_json(
        "GET",
        f"{url}/api/v1/loras/{quote(model_type, safe='')}",
        timeout=20.0,
    )
    raw_loras = data.get("loras", []) if isinstance(data, dict) else []
    descriptions = _load_lora_descriptions()

    items: list[dict[str, Any]] = []
    for entry in raw_loras:
        fname = unquote(str(entry)) if isinstance(entry, str) else str(entry.get("filename") or entry)
        meta = descriptions.get(fname) or descriptions.get(Path(fname).stem) or {}
        item: dict[str, Any] = {"filename": fname}
        if isinstance(meta, dict) and meta:
            if meta.get("description"):
                item["description"] = meta["description"]
            if meta.get("triggers"):
                item["triggers"] = meta["triggers"]
            if meta.get("recommended_weight") is not None:
                item["recommended_weight"] = meta["recommended_weight"]
        items.append(item)

    return {"model_type": model_type, "count": len(items), "loras": items}


@mcp.tool()
async def reload_models() -> dict[str, Any]:
    """Recarga en caliente los modelos y finetunes en todas las GPUs de Feyman Engine sin reiniciar el servidor."""
    results: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        for idx, url in enumerate(ENGINE_URLS):
            try:
                r = await client.post(f"{url}/api/v1/models/reload")
                results.append({"gpu": idx, "url": url, "status_code": r.status_code, "ok": r.status_code == 200})
            except Exception as exc:
                results.append({"gpu": idx, "url": url, "ok": False, "error": str(exc)})
    return {"reloaded": results}


# ---------------------------------------------------------------------------
# MCP Tools: Image, Video, Upscale & Music Generation
# ---------------------------------------------------------------------------


_IMAGE_ASPECT_MAP: dict[str, dict[str, str]] = {
    "1k": {
        "1:1": "1024x1024",
        "16:9": "1344x768",
        "9:16": "768x1344",
        "4:3": "1152x896",
        "3:4": "896x1152",
        "4:5": "896x1120",
        "21:9": "1536x640",
    },
    "2k": {
        "1:1": "2048x2048",
        "16:9": "2560x1440",
        "9:16": "1440x2560",
        "4:5": "1664x2080",
        "4:3": "2048x1536",
        "3:4": "1536x2048",
    },
}


def _resolve_resolution(
    options: dict[str, Any],
    resolution: str,
    aspect_ratio: str,
    *,
    is_image: bool,
) -> str:
    res = resolution.strip()
    ratio = aspect_ratio.strip().lower()
    if "x" in res.lower() and all(p.strip().isdigit() for p in res.lower().split("x", 1)):
        return res.lower()

    presets = options.get("resolution_presets") if isinstance(options, dict) else None
    if isinstance(presets, dict) and presets:
        tier = res if res in presets else (res.lower() if res.lower() in presets else "")
        if not tier:
            order = options.get("resolution_preset_order") or list(presets.keys())
            tier = "720p" if "720p" in presets else (order[0] if order else "")
        tier_vals = presets.get(tier, {}).get("values", {}) if tier else {}
        if isinstance(tier_vals, dict) and tier_vals:
            if ratio and ratio in tier_vals:
                return str(tier_vals[ratio])
            if not ratio:
                return str(tier_vals.get("16:9") or tier_vals.get("1:1") or next(iter(tier_vals.values())))

    if is_image and (ratio or res.lower() in _IMAGE_ASPECT_MAP):
        tier_key = "2k" if res.lower() in ("2k", "1440p", "2048") else "1k"
        table = _IMAGE_ASPECT_MAP[tier_key]
        if ratio in table:
            return table[ratio]
        return table["1:1"]

    return res


def _apply_vae_and_upscaler(
    payload: dict[str, Any],
    effective_model: str,
    vae_decoder: str = "",
    upscaler: str = "",
    spatial_upsampling: str = "",
    temporal_upsampling: str = "",
) -> None:
    vd = vae_decoder.strip()
    if vd:
        if effective_model.startswith("ltx"):
            payload["ltx25_video_vae"] = vd.lower()
        elif effective_model.startswith("minimax_h3"):
            payload["minimax_h3_video_vae"] = vd.lower()
        else:
            payload["vae_decoder"] = vd
    up = upscaler.strip()
    if up and up.lower() not in ("none", "off", "false"):
        payload["spatial_upsampling"] = up
    if spatial_upsampling.strip():
        payload["spatial_upsampling"] = spatial_upsampling.strip()
    if temporal_upsampling.strip():
        payload["temporal_upsampling"] = temporal_upsampling.strip()


@mcp.tool()
async def generate_image(
    prompt: str,
    model_type: str = "krea2_turbo",
    resolution: str = "1024x1024",
    aspect_ratio: str = "",
    steps: int | None = None,
    guidance_scale: float | None = None,
    flow_shift: float | None = None,
    sample_solver: str = "",
    denoising_strength: float | None = None,
    negative_prompt: str = "",
    seed: int = -1,
    loras: list[str] | None = None,
    lora_multipliers: list[float] | None = None,
    reference_images: list[str] | None = None,
    krea2_ref_boost: float | None = None,
    krea2_grounding_px: int | None = None,
    remove_background_images_ref: int | None = None,
    model_mode: str = "",
    vae_decoder: str = "",
    upscaler: str = "",
    batch_size: int = 1,
    extra_params: dict[str, Any] | None = None,
    wait: bool = True,
    timeout_seconds: int = 300,
    gpu: str = "auto",
) -> dict[str, Any]:
    """Genera una o más imágenes en FeymanField/Feyman Engine (Text-to-Image o Image-to-Image con referencia) con todas las opciones de la página web.

    Args:
        prompt: Descripción detallada de la imagen.
        model_type: Modelo de imagen. Ej: 'krea2_turbo', 'krea2_turbo_edit' (I2I), 'qwen_image_21_7B_turbo', 'qwen_image_2512_20B'.
        resolution: Resolución 'WxH' (ej. '1024x1024', '1440x2560') o preset '1K'/'2K' combinado con aspect_ratio.
        aspect_ratio: Relación de aspecto opcional ('1:1', '16:9', '9:16', '4:3', '3:4', '4:5', '21:9'). Si se indica y resolution es preset o default, calcula WxH.
        steps: Pasos de inferencia (None usa el óptimo por defecto del modelo).
        guidance_scale: Escala CFG / guidance (None usa el default del modelo).
        flow_shift: Flow shift del sampler (None usa el default del modelo).
        sample_solver: Solver / sampler opcional (consultar get_model_options).
        denoising_strength: Fuerza de denoising para Image-to-Image (0.0–1.0).
        negative_prompt: Qué evitar en la imagen.
        seed: Semilla (-1 para aleatoria).
        loras: Lista opcional de nombres de archivo LoRA (obtenidos con list_loras).
        lora_multipliers: Lista opcional de pesos para cada LoRA (ej. [0.8]).
        reference_images: Lista opcional de rutas locales de imágenes de referencia para Image-to-Image / consistencia facial.
        krea2_ref_boost: Refuerzo de identidad facial en krea2_turbo_edit (por defecto 1.0 cuando hay referencia).
        krea2_grounding_px: Grounding px en krea2_turbo_edit (por defecto 768 cuando hay referencia).
        remove_background_images_ref: 1 para quitar fondo de la imagen de referencia, 0 para mantenerlo.
        model_mode: Modo del modelo (consultar get_model_options).
        vae_decoder: Selector de VAE decoder opcional.
        upscaler: Upscaler espacial opcional (ej. '1.5x', '2x' o nombre devuelto por get_model_options).
        batch_size: Número de imágenes a generar (1-4).
        extra_params: Diccionario opcional con cualquier parámetro avanzado adicional de Feyman Engine.
        wait: Si es True, espera a que termine y devuelve las rutas locales de las imágenes generadas.
        timeout_seconds: Tiempo máximo de espera si wait=True.
        gpu: 'auto' (elige la GPU menos ocupada), '0' o '1'.
    """
    engine_url, gpu_idx = await _select_engine(gpu)

    effective_model = model_type.strip()
    refs = [r for r in (reference_images or []) if str(r).strip()]
    if refs and effective_model == "krea2_turbo":
        # Auto-upgrade to krea2_turbo_edit when identity/reference images are provided.
        effective_model = "krea2_turbo_edit"

    enc = quote(effective_model, safe="")
    defaults = await _http_json("GET", f"{engine_url}/api/v1/defaults/{enc}", timeout=15.0)
    options = await _http_json("GET", f"{engine_url}/api/v1/model-options/{enc}", timeout=15.0)

    resolved_res = _resolve_resolution(
        options if isinstance(options, dict) else {},
        "" if (aspect_ratio.strip() and resolution == "1024x1024") else resolution,
        aspect_ratio,
        is_image=True,
    ) or resolution

    payload: dict[str, Any] = dict(defaults) if isinstance(defaults, dict) else {}
    payload.update(
        {
            "model_type": effective_model,
            "prompt": prompt,
            "resolution": resolved_res,
            "image_mode": 1,
            "batch_size": max(1, min(int(batch_size), 4)),
            "seed": int(seed),
        }
    )
    if steps is not None:
        payload["num_inference_steps"] = int(steps)
    if guidance_scale is not None:
        payload["guidance_scale"] = float(guidance_scale)
    if flow_shift is not None:
        payload["flow_shift"] = float(flow_shift)
    if sample_solver.strip():
        payload["sample_solver"] = sample_solver.strip()
    if denoising_strength is not None:
        payload["denoising_strength"] = float(denoising_strength)
    if negative_prompt:
        payload["negative_prompt"] = negative_prompt
    if remove_background_images_ref is not None:
        payload["remove_background_images_ref"] = int(remove_background_images_ref)
    if model_mode.strip():
        payload["model_mode"] = model_mode.strip()

    _apply_vae_and_upscaler(payload, effective_model, vae_decoder=vae_decoder, upscaler=upscaler)

    if loras:
        payload["activated_loras"] = list(loras)
        if lora_multipliers:
            payload["loras_multipliers"] = " ".join(str(float(w)) for w in lora_multipliers)
        else:
            payload["loras_multipliers"] = " ".join("1.0" for _ in loras)

    if refs:
        uploaded_refs = [
            await _upload_file_to_engine(engine_url, r, is_audio=False)
            for r in refs
        ]
        payload["image_refs"] = uploaded_refs
        if effective_model == "krea2_turbo_edit":
            payload["video_prompt_type"] = "KI"
            payload["guidance_scale"] = float(guidance_scale) if guidance_scale is not None else 0
            payload["krea2_ref_boost"] = float(krea2_ref_boost) if krea2_ref_boost is not None else 1.0
            payload["krea2_grounding_px"] = int(krea2_grounding_px) if krea2_grounding_px is not None else 768
            if not negative_prompt:
                payload["negative_prompt"] = ""
        else:
            payload.setdefault("image_prompt_type", "R")

    if isinstance(extra_params, dict):
        payload.update(extra_params)

    result = await _http_json(
        "POST",
        f"{engine_url}/api/v1/generate",
        json_body=payload,
        timeout=60.0,
    )
    job_id = str(result.get("job_id") or result.get("id") or "")
    if not job_id:
        raise RuntimeError(f"Feyman Engine no devolvió job_id: {result}")

    _JOB_GPU_MAP[job_id] = engine_url
    if not wait:
        return {
            "job_id": job_id,
            "gpu": gpu_idx,
            "model_type": effective_model,
            "resolution": payload.get("resolution"),
            "status": "queued",
            "message": "Imagen encolada. Usa get_job_status(job_id) o wait_for_job(job_id) para obtener la ruta.",
        }

    return await _poll_until_done(job_id, timeout_seconds=timeout_seconds, gpu=gpu_idx)


@mcp.tool()
async def generate_video(
    prompt: str,
    model_type: str = "minimax_h3_fused_turbo",
    resolution: str = "",
    aspect_ratio: str = "",
    video_length: int | None = None,
    duration_seconds: float | None = None,
    steps: int | None = None,
    guidance_scale: float | None = None,
    audio_guidance_scale: float | None = None,
    flow_shift: float | None = None,
    sample_solver: str = "",
    denoising_strength: float | None = None,
    vae_decoder: str = "",
    upscaler: str = "",
    spatial_upsampling: str = "",
    temporal_upsampling: str = "",
    negative_prompt: str = "",
    seed: int = -1,
    loras: list[str] | None = None,
    lora_multipliers: list[float] | None = None,
    image_start_path: str = "",
    image_end_path: str = "",
    audio_guide_path: str = "",
    video_guide_path: str = "",
    multi_window: bool | None = None,
    extra_params: dict[str, Any] | None = None,
    wait: bool = False,
    timeout_seconds: int = 900,
    gpu: str = "auto",
) -> dict[str, Any]:
    """Genera un video en FeymanField/Feyman Engine (Text-to-Video, Image-to-Video, Start+End o Lip-Sync con audio guía) con todas las opciones de la página web.

    Args:
        prompt: Prompt cinematográfico del video.
        model_type: Modelo de video. Ej: 'minimax_h3_fused_turbo', 'minimax_h3_10eros_max_8step_turbo', 'minimax_h3_sulphur3_int8_convrot', 'ltx2_25', 'ltx2_25_dev'.
        resolution: Resolución 'WxH' (ej. '1152x640', '480x864') o preset de calidad ('480p', '540p', '720p', '768p', '1080p') combinado con aspect_ratio.
        aspect_ratio: Relación de aspecto opcional ('16:9', '9:16', '1:1', '4:3', '3:4', '21:9', 'auto').
        video_length: Número exacto de frames (ej. 121 ≈ 5s a 24fps, 243 ≈ 10s a 24fps).
        duration_seconds: Duración deseada en segundos (si se da y video_length es None, calcula frames usando los fps del modelo).
        steps: Pasos de inferencia (None usa el valor por defecto del modelo).
        guidance_scale: Escala CFG / guidance de video.
        audio_guidance_scale: Escala CFG / guidance de audio (para modelos con audio como LTX 2.5 / H3).
        flow_shift: Flow shift del sampler.
        sample_solver: Solver / sampler opcional (consultar get_model_options).
        denoising_strength: Fuerza de denoising opcional.
        vae_decoder: Selector de VAE decoder (LTX 2.5: 'fast' o 'nad'; MiniMax H3: 'auto', 'full', 'full_int8', 'lightvae', 'lightvae_int8').
        upscaler: Alias rápido de spatial_upsampling (ej. '1.5x', '2x').
        spatial_upsampling: Upscaler espacial de Feyman Engine.
        temporal_upsampling: Interpolación temporal de frames (ej. 'rife2', 'rife4').
        negative_prompt: Prompt negativo opcional.
        seed: Semilla (-1 aleatoria).
        loras: Lista opcional de archivos LoRA.
        lora_multipliers: Lista opcional de pesos LoRA.
        image_start_path: Ruta local de imagen inicial para Image-to-Video (I2V).
        image_end_path: Ruta local opcional de fotograma final (Start+End frame).
        audio_guide_path: Ruta local opcional de audio (.wav/.mp3) para Lip-Sync / Audio-Image-to-Video.
        video_guide_path: Ruta local opcional de video guía / control.
        multi_window: Forzar/desactivar minimax_h3_multi_window (None lo activa automático en H3 > 124 frames).
        extra_params: Diccionario opcional con cualquier parámetro avanzado adicional de Feyman Engine.
        wait: False por defecto (recomendado para videos porque tardan varios minutos; devuelve job_id inmediatamente).
        timeout_seconds: Tiempo máximo de espera si wait=True.
        gpu: 'auto' (elige la GPU menos ocupada), '0' o '1'.
    """
    engine_url, gpu_idx = await _select_engine(gpu)
    effective_model = model_type.strip()

    if effective_model == "minimax_h3_dwd":
        if video_guide_path.strip() or audio_guide_path.strip():
            raise ValueError("MiniMax H3 DWD no acepta audio/video guía externo; usa minimax_h3_ref2va_fused_turbo para audio guiado.")
        if loras:
            raise ValueError("MiniMax H3 DWD no expone LoRAs en su flujo MCP.")
        if multi_window is False:
            raise ValueError("MiniMax H3 DWD requiere ventanas automáticas de 5 s para solicitudes mayores de 5 s.")
        if vae_decoder.strip() or spatial_upsampling.strip() or temporal_upsampling.strip():
            raise ValueError("H3 DWD usa su decodificador DWD; solo admite RTX VSR como postproceso.")
        duration = float(duration_seconds) if duration_seconds is not None else (float(video_length) / 24 if video_length else 10.0)
        requested_res = resolution.strip() or "720p"
        ratio = aspect_ratio.strip() or "16:9"
        if "x" in requested_res.lower():
            dimensions = requested_res.lower().split("x", 1)
            width, height = int(dimensions[0]), int(dimensions[1])
            ratio = "9:16" if height > width else ("1:1" if width == height else ratio)
            requested_res = "480p" if min(width, height) <= 480 else ("580p" if min(width, height) <= 576 else "720p")
        scale = ""
        for candidate in (upscaler, spatial_upsampling):
            clean = candidate.strip().lower().removesuffix("x")
            if clean in {"1.5", "2", "3"}:
                scale = clean
                break
            if clean.startswith("rtx_vsr_"):
                scale = clean.removeprefix("rtx_vsr_").removesuffix("x")
        return await H3_DWD_TOOLS.create(
            prompt=prompt, duration_seconds=duration,
            image_start_path=image_start_path, image_end_path=image_end_path,
            resolution=requested_res, aspect_ratio=ratio,
            steps=int(steps or 4), seed=int(seed), rtx_vsr_scale=scale,
            wait=wait, timeout_seconds=timeout_seconds,
            gpu=0 if str(gpu).strip().lower() in {"auto", "0"} else int(gpu),
        )

    enc = quote(effective_model, safe="")
    defaults = await _http_json("GET", f"{engine_url}/api/v1/defaults/{enc}", timeout=15.0)
    options = await _http_json("GET", f"{engine_url}/api/v1/model-options/{enc}", timeout=15.0)
    opt_dict = options if isinstance(options, dict) else {}

    payload: dict[str, Any] = dict(defaults) if isinstance(defaults, dict) else {}
    payload.update(
        {
            "model_type": effective_model,
            "prompt": prompt,
            "image_mode": 0,
            "seed": int(seed),
        }
    )
    resolved_res = _resolve_resolution(opt_dict, resolution, aspect_ratio, is_image=False)
    if resolved_res:
        payload["resolution"] = resolved_res

    if video_length is not None:
        payload["video_length"] = int(video_length)
    elif duration_seconds is not None and duration_seconds > 0:
        fps = float(opt_dict.get("fps") or (24 if effective_model.startswith("minimax_h3") else 25 if effective_model.startswith("ltx") else 16))
        step_f = int(opt_dict.get("frames_steps") or 4)
        min_f = int(opt_dict.get("frames_minimum") or 17)
        max_f = int(opt_dict.get("frames_maximum") or 481)
        raw_f = int(round(duration_seconds * fps)) + 1
        snapped = max(min_f, min(max_f, ((raw_f - 1 + step_f // 2) // step_f) * step_f + 1))
        payload["video_length"] = snapped

    if steps is not None:
        payload["num_inference_steps"] = int(steps)
    if guidance_scale is not None:
        payload["guidance_scale"] = float(guidance_scale)
    if audio_guidance_scale is not None:
        payload["audio_guidance_scale"] = float(audio_guidance_scale)
    if flow_shift is not None:
        payload["flow_shift"] = float(flow_shift)
    if sample_solver.strip():
        payload["sample_solver"] = sample_solver.strip()
    if denoising_strength is not None:
        payload["denoising_strength"] = float(denoising_strength)
    if negative_prompt:
        payload["negative_prompt"] = negative_prompt

    _apply_vae_and_upscaler(
        payload,
        effective_model,
        vae_decoder=vae_decoder,
        upscaler=upscaler,
        spatial_upsampling=spatial_upsampling,
        temporal_upsampling=temporal_upsampling,
    )

    # Prevent 12GB VRAM clip truncation on MiniMax-H3 > 124 frames.
    final_len = int(payload.get("video_length") or 0)
    if multi_window is not None:
        payload["minimax_h3_multi_window"] = bool(multi_window)
    elif effective_model.startswith("minimax_h3") and final_len > 124:
        if not any(tag in effective_model for tag in ("omni", "ref2va", "viggle", "fasth3")):
            payload["minimax_h3_multi_window"] = True

    if loras:
        payload["activated_loras"] = list(loras)
        if lora_multipliers:
            payload["loras_multipliers"] = " ".join(str(float(w)) for w in lora_multipliers)
        else:
            payload["loras_multipliers"] = " ".join("1.0" for _ in loras)

    img_flags = ""
    if image_start_path.strip():
        uploaded_start = await _upload_file_to_engine(engine_url, image_start_path, is_audio=False)
        payload["image_start"] = uploaded_start
        img_flags += "S"
    if image_end_path.strip():
        uploaded_end = await _upload_file_to_engine(engine_url, image_end_path, is_audio=False)
        payload["image_end"] = uploaded_end
        img_flags += "E"
    if img_flags:
        payload["image_prompt_type"] = img_flags
        payload["video_prompt_type"] = ""

    if video_guide_path.strip():
        uploaded_vguide = await _upload_file_to_engine(engine_url, video_guide_path, is_audio=False)
        payload["video_guide"] = uploaded_vguide

    if audio_guide_path.strip():
        uploaded_audio = await _upload_file_to_engine(engine_url, audio_guide_path, is_audio=True)
        payload["audio_guide"] = uploaded_audio
        payload["audio_prompt_type"] = "A"

    if isinstance(extra_params, dict):
        payload.update(extra_params)

    result = await _http_json(
        "POST",
        f"{engine_url}/api/v1/generate",
        json_body=payload,
        timeout=60.0,
    )
    job_id = str(result.get("job_id") or result.get("id") or "")
    if not job_id:
        raise RuntimeError(f"Feyman Engine no devolvió job_id: {result}")

    _JOB_GPU_MAP[job_id] = engine_url
    if not wait:
        return {
            "job_id": job_id,
            "gpu": gpu_idx,
            "model_type": effective_model,
            "resolution": payload.get("resolution"),
            "video_length": payload.get("video_length"),
            "status": "queued",
            "message": (
                "Video encolado en Feyman Engine. Usa get_job_status(job_id) o "
                "wait_for_job(job_id) para consultar avance y obtener el archivo .mp4."
            ),
        }

    return await _poll_until_done(job_id, timeout_seconds=timeout_seconds, poll_interval=4.0, gpu=gpu_idx)


async def _materialize_input_file(src: str, *, is_audio: bool = False) -> tuple[Path, bool]:
    """Resolve a local path, HTTP(S) URL, or base64 data URI to a local file. Returns (path, is_temp)."""
    raw = src.strip()
    if raw.startswith(("http://", "https://")):
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            r = await client.get(raw)
            r.raise_for_status()
            url_name = Path(unquote(raw.split("?", 1)[0])).name or ("media.wav" if is_audio else "media.png")
            suffix = Path(url_name).suffix or (".wav" if is_audio else ".png")
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tf:
                tf.write(r.content)
                return Path(tf.name), True
    if raw.startswith("data:") and ";base64," in raw:
        header, b64_data = raw.split(";base64,", 1)
        mime = header[5:].split(";", 1)[0].strip()
        ext = mimetypes.guess_extension(mime) or (".wav" if is_audio else ".png")
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tf:
            tf.write(base64.b64decode(b64_data))
            return Path(tf.name), True
    p = Path(raw).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Archivo local no encontrado: {p}")
    return p, False


@mcp.tool()
async def upscale_media(
    file_path: str,
    media_type: str = "image",
    method: str = "rtx_vsr_3",
    scale: float = 3.0,
    wait: bool = True,
    timeout_seconds: int = 600,
    gpu: str = "auto",
) -> dict[str, Any]:
    """Escala (upscale) una imagen o video a 3x por defecto usando NVIDIA RTX VSR (con fallback automático 3x Lanczos si el SSD 480GB de RTX VSR no está montado) o los upscalers de Feyman Engine.

    Args:
        file_path: Ruta local, URL HTTP(S) (ej. download_url de otro output) o data URI base64 de la imagen/video a escalar.
        media_type: 'image' o 'video'.
        method: 'rtx_vsr_3' (3x, por defecto), 'rtx_vsr_2' (2x), 'rtx_vsr_1.5' (1.5x), 'flashvsr2', 'realesrgan', 'seedvr2'.
        scale: Factor de escala (por defecto 3.0 = 3x).
        wait: Si es True, espera hasta completar y devuelve output_paths + download_urls.
        timeout_seconds: Tiempo máximo de espera si wait=True.
        gpu: 'auto', '0' o '1'.
    """
    mtype = "image" if media_type.strip().lower() == "image" else "video"
    meth = method.strip().lower() or "rtx_vsr_3"

    rtx_scale_map = {"rtx_vsr_1.5": 1.5, "rtx_vsr_2": 2.0, "rtx_vsr_3": 3.0}
    if meth in rtx_scale_map or meth in {"rtx_vsr", "rtx", "rtx_upscaler"}:
        effective_scale = rtx_scale_map.get(meth, float(scale or 3.0))
        src_path, is_temp = await _materialize_input_file(file_path, is_audio=False)
        out_dir = MCP_OUTPUTS_DIR / "upscaled"
        out_dir.mkdir(parents=True, exist_ok=True)
        ext = ".png" if mtype == "image" else (src_path.suffix or ".mp4")
        out_name = f"{src_path.stem}_upscale_{str(effective_scale).rstrip('0').rstrip('.')}x_{uuid.uuid4().hex[:6]}{ext}"
        out_path = out_dir / out_name

        try:
            if RTX_VSR_PYTHON.is_file() and RTX_VSR_WORKER.is_file():
                _, gpu_idx = await _select_engine(gpu)
                env = os.environ.copy()
                env.setdefault("FFMPEG_BINARY", str(FFMPEG_WRAPPER_DIR / "ffmpeg"))
                env.setdefault("FFPROBE_BINARY", str(FFMPEG_WRAPPER_DIR / "ffprobe"))
                env["CUDA_VISIBLE_DEVICES"] = str(gpu_idx)
                env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
                cmd = [
                    str(RTX_VSR_PYTHON),
                    str(RTX_VSR_WORKER),
                    "--input",
                    str(src_path),
                    "--output",
                    str(out_path),
                    "--scale",
                    str(effective_scale),
                    "--quality",
                    "ULTRA",
                ]
                if mtype == "image":
                    cmd.append("--image")
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                )
                _, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=float(timeout_seconds))
                if proc.returncode != 0 or not out_path.is_file():
                    raise RuntimeError(
                        f"NVIDIA RTX VSR falló (exit {proc.returncode}): {stderr_b.decode('utf-8', 'replace')[-600:]}"
                    )
                engine = f"nvidia_rtx_vsr_{effective_scale}x_ultra"
                note = "Escalado con NVIDIA RTX VSR ULTRA."
            else:
                ffmpeg_bin = str(FFMPEG_WRAPPER_DIR / "ffmpeg") if (FFMPEG_WRAPPER_DIR / "ffmpeg").is_file() else "ffmpeg"
                scale_expr = f"trunc(iw*{effective_scale}/2)*2:trunc(ih*{effective_scale}/2)*2"
                if mtype == "image":
                    cmd = [ffmpeg_bin, "-y", "-i", str(src_path), "-vf", f"scale={scale_expr}:flags=lanczos", str(out_path)]
                else:
                    cmd = [
                        ffmpeg_bin, "-y", "-i", str(src_path),
                        "-vf", f"scale={scale_expr}:flags=lanczos",
                        "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
                        "-c:a", "copy", str(out_path),
                    ]
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=float(timeout_seconds))
                if proc.returncode != 0 or not out_path.is_file():
                    raise RuntimeError(
                        f"Upscale fallback FFmpeg falló (exit {proc.returncode}): {stderr_b.decode('utf-8', 'replace')[-600:]}"
                    )
                engine = f"ffmpeg_lanczos_{effective_scale}x_fallback"
                note = (
                    f"Escalado a {effective_scale}x con Lanczos (fallback porque el entorno NVIDIA RTX VSR "
                    f"en {RTX_VSR_PYTHON} no está montado actualmente)."
                )
        finally:
            if is_temp:
                try:
                    src_path.unlink(missing_ok=True)
                except Exception:
                    pass

        dl = _make_download_url(str(out_path))
        return {
            "status": "completed",
            "engine": engine,
            "scale": effective_scale,
            "media_type": mtype,
            "output_paths": [str(out_path)],
            "download_urls": [dl],
            "size_bytes": out_path.stat().st_size,
            "note": note,
        }

    engine_url, gpu_idx = await _select_engine(gpu)
    uploaded = await _upload_file_to_engine(engine_url, file_path, is_audio=False)
    result = await _http_json(
        "POST",
        f"{engine_url}/api/v1/tools/upscale",
        json_body={
            "media_path": uploaded,
            "media_type": mtype,
            "method": meth,
            "scale": float(scale or 3.0),
        },
        timeout=60.0,
    )
    job_id = str(result.get("job_id") or result.get("id") or "")
    if not job_id:
        return {"gpu": gpu_idx, "result": result}

    _JOB_GPU_MAP[job_id] = engine_url
    if not wait:
        return {"job_id": job_id, "gpu": gpu_idx, "status": "queued"}
    return await _poll_until_done(job_id, timeout_seconds=timeout_seconds, gpu=gpu_idx)


@mcp.tool()
async def generate_music(
    prompt: str,
    lyrics: str = "",
    model_type: str = "yue2",
    seed: int = -1,
    wait: bool = False,
    timeout_seconds: int = 600,
    gpu: str = "auto",
) -> dict[str, Any]:
    """Genera música con los modelos musicales locales de Feyman Engine (ej. 'yue2', 'ace_step_v1')."""
    engine_url, gpu_idx = await _select_engine(gpu)
    defaults = await _http_json(
        "GET",
        f"{engine_url}/api/v1/defaults/{quote(model_type, safe='')}",
        timeout=15.0,
    )
    payload: dict[str, Any] = dict(defaults) if isinstance(defaults, dict) else {}
    payload.update(
        {
            "model_type": model_type,
            "prompt": prompt,
            "seed": int(seed),
        }
    )
    if lyrics.strip():
        payload["lyrics"] = lyrics
        payload["alt_prompt"] = lyrics

    result = await _http_json(
        "POST",
        f"{engine_url}/api/v1/generate",
        json_body=payload,
        timeout=60.0,
    )
    job_id = str(result.get("job_id") or result.get("id") or "")
    if not job_id:
        raise RuntimeError(f"Feyman Engine no devolvió job_id: {result}")
    _JOB_GPU_MAP[job_id] = engine_url
    if not wait:
        return {"job_id": job_id, "gpu": gpu_idx, "model_type": model_type, "status": "queued"}
    return await _poll_until_done(job_id, timeout_seconds=timeout_seconds, poll_interval=4.0, gpu=gpu_idx)


# ---------------------------------------------------------------------------
# MCP Tools: Job Management & Recent Outputs
# ---------------------------------------------------------------------------


@mcp.tool()
async def get_job_status(job_id: str, gpu: str = "auto") -> dict[str, Any]:
    """Consulta el estado, progreso y rutas de salida locales de un trabajo (job_id) en Feyman Engine."""
    custom = H3_DWD_TOOLS.get_status(job_id)
    if custom is not None:
        return custom
    return await _find_job_status(job_id, gpu=gpu)


@mcp.tool()
async def wait_for_job(
    job_id: str,
    timeout_seconds: int = 600,
    poll_interval: float = 3.0,
    gpu: str = "auto",
) -> dict[str, Any]:
    """Espera hasta que un trabajo (job_id) termine o falle y devuelve las rutas locales de los archivos generados."""
    if H3_DWD_TOOLS.get_status(job_id) is not None:
        return await H3_DWD_TOOLS.wait(job_id, timeout_seconds, poll_interval)
    return await _poll_until_done(
        job_id,
        timeout_seconds=timeout_seconds,
        poll_interval=poll_interval,
        gpu=gpu,
    )


@mcp.tool()
async def cancel_job(job_id: str, gpu: str = "auto") -> dict[str, Any]:
    """Cancela un trabajo activo o en cola en Feyman Engine."""
    custom = H3_DWD_TOOLS.cancel(job_id)
    if custom is not None:
        return custom
    status = await _find_job_status(job_id, gpu=gpu)
    engine_url = status.get("engine_url")
    if not engine_url:
        return {"job_id": job_id, "cancelled": False, "error": "Trabajo no encontrado."}

    data = await _http_json(
        "POST",
        f"{engine_url}/api/v1/cancel/{quote(job_id, safe='')}",
        timeout=20.0,
    )
    return {"job_id": job_id, "gpu": status.get("gpu"), "cancelled": True, "response": data}


@mcp.tool()
async def list_recent_outputs(limit: int = 20, mode: str = "all") -> dict[str, Any]:
    """Lista los archivos generados recientemente en FeymanField/Feyman Engine con sus rutas locales absolutas.

    Args:
        limit: Cantidad máxima de resultados (1-100).
        mode: Filtro: 'all', 'image', 'video' o 'audio'.
    """
    url, _ = await _select_engine("auto")
    data = await _http_json("GET", f"{url}/api/v1/outputs", timeout=20.0)
    outputs = data.get("outputs", []) if isinstance(data, dict) else []
    mode_filter = mode.strip().lower()
    cap = max(1, min(int(limit), 100))

    items: list[dict[str, Any]] = []
    for o in outputs:
        if not isinstance(o, dict):
            continue
        o_mode = str(o.get("mode") or "").lower()
        name = str(o.get("name") or "")
        ext = Path(name).suffix.lower()
        if not o_mode:
            if ext in {".png", ".jpg", ".jpeg", ".webp"}:
                o_mode = "image"
            elif ext in {".mp4", ".mov", ".webm", ".mkv"}:
                o_mode = "video"
            elif ext in {".wav", ".mp3", ".m4a", ".flac", ".ogg"}:
                o_mode = "audio"
        if mode_filter not in {"", "all"} and o_mode != mode_filter:
            continue
        resolved_path = _resolve_output_path(o)
        items.append(
            {
                "name": name,
                "mode": o_mode,
                "path": resolved_path,
                "download_url": _make_download_url(resolved_path),
                "updated_at": o.get("metadata_updated_at"),
            }
        )
        if len(items) >= cap:
            break

    if mode_filter in {"", "all", "video"} and len(items) < cap:
        seen = {item.get("path") for item in items}
        for job in sorted(H3_DWD_TOOLS.completed_jobs(), key=lambda x: float(x.get("created_at") or 0), reverse=True):
            path = str(job.get("output_path") or "")
            if job.get("status") != "completed" or not path or path in seen or not Path(path).is_file():
                continue
            items.append({"name": Path(path).name, "mode": "video", "path": path,
                          "download_url": _make_download_url(path), "updated_at": job.get("completed_at"),
                          "model_type": "minimax_h3_dwd", "job_id": job.get("job_id")})
            if len(items) >= cap:
                break

    return {"count": len(items), "outputs": items}


# ---------------------------------------------------------------------------
# MCP Tools: Prompt Master (Local Dolphin 3.0 8B CPU)
# ---------------------------------------------------------------------------


@mcp.tool()
async def enhance_prompt(
    prompt: str,
    kind: str = "image",
    safety: str = "sfw",
) -> dict[str, Any]:
    """Mejora y expande un prompt corto usando Prompt Master local (Dolphin 3.0 Llama 3.1 8B en CPU, 0 VRAM).

    Args:
        prompt: Idea o borrador breve del usuario.
        kind: 'image' o 'video'.
        safety: 'sfw' o 'nsfw'.
    """
    if not PROMPT_LLM_PYTHON.is_file():
        raise FileNotFoundError(f"Python de Prompt Master no encontrado: {PROMPT_LLM_PYTHON}")
    if not PROMPT_LLM_WORKER.is_file():
        raise FileNotFoundError(f"Worker de Prompt Master no encontrado: {PROMPT_LLM_WORKER}")
    model_path = _find_prompt_llm_model()

    cmd = [
        str(PROMPT_LLM_PYTHON),
        str(PROMPT_LLM_WORKER),
        str(model_path),
        prompt,
        "--kind",
        kind.strip().lower(),
        "--safety",
        safety.strip().lower(),
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=180.0)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Prompt Master falló (exit {proc.returncode}): {stderr_b.decode('utf-8', 'replace')[-600:]}"
        )

    raw_out = stdout_b.decode("utf-8", "replace").strip()
    # Parse last JSON line printed by worker.
    for line in reversed(raw_out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            parsed = json.loads(line)
            return {
                "enhanced_prompt": parsed.get("prompt", ""),
                "kind": parsed.get("kind", kind),
                "safety": parsed.get("safety", safety),
                "model": model_path.name,
            }
    return {"enhanced_prompt": raw_out, "kind": kind, "safety": safety, "model": model_path.name}


# ---------------------------------------------------------------------------
# MCP Tools: OmniVoice Voice Cloning (Always speed = 1.0)
# ---------------------------------------------------------------------------


def _load_voice_profiles() -> list[dict[str, Any]]:
    if not AUDIO_PROFILES_FILE.is_file():
        return []
    try:
        data = json.loads(AUDIO_PROFILES_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


@mcp.tool()
async def list_voices() -> dict[str, Any]:
    """Lista los perfiles de voz guardados en FeymanField para clonación con OmniVoice (speed = 1.0)."""
    profiles = _load_voice_profiles()
    voices = [
        {
            "id": p.get("id"),
            "name": p.get("name"),
            "owner": p.get("owner"),
            "voice_type": p.get("voice_type"),
            "reference_name": p.get("reference_name"),
        }
        for p in profiles
        if isinstance(p, dict)
    ]
    return {"count": len(voices), "voices": voices}


@mcp.tool()
async def generate_voice(
    text: str,
    voice_name_or_id: str,
    language: str = "Spanish",
    output_filename: str = "",
    reference_text: str = "",
    num_step: int = 16,
    guidance_scale: float = 2.0,
    speed: float = 1.0,
    denoise: bool = True,
    preprocess_prompt: bool = True,
    postprocess_output: bool = True,
) -> dict[str, Any]:
    """Genera voz con OmniVoice usando un perfil guardado y controles compatibles del modelo.

    Args:
        text: Texto a narrar.
        voice_name_or_id: Nombre (ej. 'Renata Nuevo', 'Alberto') o ID de un perfil listado en list_voices().
        language: Idioma de síntesis (por defecto 'Spanish', también 'English', etc.).
        output_filename: Nombre opcional para el archivo .wav de salida.
        reference_text: Transcripción exacta del audio de referencia. Vacío usa el texto guardado en el perfil.
        num_step: Pasos de inferencia OmniVoice (rango admitido 1–64; por defecto 16).
        guidance_scale: Guidance OmniVoice (rango admitido 0–5; por defecto 2.0).
        speed: Velocidad hablada OmniVoice (rango admitido 0.5–2.0; por defecto 1.0).
        denoise: Añade el token de limpieza de ruido de OmniVoice.
        preprocess_prompt: Aplica el preprocesado de referencia de OmniVoice (recorte de silencios y puntuación).
        postprocess_output: Aplica el postprocesado de salida de OmniVoice.
    """
    if not 1 <= int(num_step) <= 64:
        raise ValueError("num_step debe estar entre 1 y 64.")
    if not 0.0 <= float(guidance_scale) <= 5.0:
        raise ValueError("guidance_scale debe estar entre 0 y 5.")
    if not 0.5 <= float(speed) <= 2.0:
        raise ValueError("speed debe estar entre 0.5 y 2.0.")
    if len(reference_text) > 5000:
        raise ValueError("reference_text no puede superar 5,000 caracteres.")
    if not OMNIVOICE_RUNTIME_PYTHON.is_file():
        raise FileNotFoundError(f"Entorno OmniVoice no encontrado: {OMNIVOICE_RUNTIME_PYTHON}")
    if not OMNIVOICE_WORKER.is_file():
        raise FileNotFoundError(f"Worker OmniVoice no encontrado: {OMNIVOICE_WORKER}")
    if not OMNIVOICE_MODEL_DIR.is_dir():
        raise FileNotFoundError(f"Pesos de OmniVoice no encontrados en: {OMNIVOICE_MODEL_DIR}")

    query = voice_name_or_id.strip().lower()
    profiles = _load_voice_profiles()
    match = next(
        (
            p
            for p in profiles
            if isinstance(p, dict)
            and (
                str(p.get("id") or "").lower() == query
                or str(p.get("name") or "").lower() == query
                or query in str(p.get("name") or "").lower()
            )
        ),
        None,
    )
    if not match:
        available = [p.get("name") for p in profiles if isinstance(p, dict)]
        raise ValueError(
            f"Voz '{voice_name_or_id}' no encontrada. Disponibles: {', '.join(str(a) for a in available)}"
        )

    ref_name = str(match.get("reference_name") or "")
    ref_path = AUDIO_REFERENCES_DIR / ref_name
    if not ref_path.is_file():
        # Search recursively inside audio_references if stored under owner subdir.
        found = list(AUDIO_REFERENCES_DIR.rglob(ref_name)) if ref_name else []
        if not found:
            raise FileNotFoundError(f"Audio de referencia no encontrado para '{match.get('name')}': {ref_name}")
        ref_path = found[0]

    voices_out_dir = MCP_OUTPUTS_DIR / "voices"
    voices_out_dir.mkdir(parents=True, exist_ok=True)
    if output_filename.strip():
        safe_name = Path(output_filename.strip()).name
        if not safe_name.lower().endswith(".wav"):
            safe_name += ".wav"
    else:
        safe_name = f"voice_{uuid.uuid4().hex[:10]}.wav"
    out_path = voices_out_dir / safe_name
    if out_path.exists():
        raise FileExistsError(f"El archivo de salida ya existe; usa otro output_filename: {out_path.name}")

    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as tf:
        tf.write(text.strip())
        text_file = Path(tf.name)

    try:
        cmd = [
            str(OMNIVOICE_RUNTIME_PYTHON),
            str(OMNIVOICE_WORKER),
            "--model-dir",
            str(OMNIVOICE_MODEL_DIR),
            "--reference",
            str(ref_path),
            "--reference-text",
            str(reference_text or match.get("reference_text") or ""),
            "--text-file",
            str(text_file),
            "--language",
            language.strip() or "Spanish",
            "--output",
            str(out_path),
            "--num-step",
            str(int(num_step)),
            "--guidance-scale",
            str(float(guidance_scale)),
            "--speed",
            str(float(speed)),
            "--denoise",
            str(bool(denoise)).lower(),
            "--preprocess-prompt",
            str(bool(preprocess_prompt)).lower(),
            "--postprocess-output",
            str(bool(postprocess_output)).lower(),
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=300.0)
        if proc.returncode != 0 or not out_path.is_file():
            raise RuntimeError(
                f"OmniVoice falló (exit {proc.returncode}): {stderr_b.decode('utf-8', 'replace')[-600:]}"
            )
    finally:
        try:
            text_file.unlink(missing_ok=True)
        except Exception:
            pass

    worker_result: dict[str, Any] = {}
    for line in stdout_b.decode("utf-8", "replace").splitlines()[::-1]:
        try:
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                worker_result = parsed
                break
        except json.JSONDecodeError:
            continue
    return {
        "voice": match.get("name"),
        "language": language,
        "speed": float(speed),
        "inference": worker_result.get("inference", {
            "num_step": int(num_step), "guidance_scale": float(guidance_scale),
            "denoise": bool(denoise), "preprocess_prompt": bool(preprocess_prompt),
            "postprocess_output": bool(postprocess_output),
        }),
        "output_path": str(out_path),
        "download_url": _make_download_url(str(out_path)),
        "size_bytes": out_path.stat().st_size,
    }


# ---------------------------------------------------------------------------
# YouTube Workflows & YouTube Data API OAuth 2.0
# ---------------------------------------------------------------------------

YOUTUBE_WORKFLOWS = YouTubeWorkflowManager(
    data_dir=DATA_DIR,
    web_url=FEYMAN_WEB_URL,
    make_download_url=_make_download_url,
    engine_urls=ENGINE_URLS,
)
YOUTUBE_OAUTH = YouTubeOAuthManager(data_dir=DATA_DIR)


@mcp.tool()
async def youtube_create_workflow(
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
    """Start or dry-run a YouTube or Documentary workflow reusing existing FeymanField pipelines.

    workflow_type: Shorts4YouTube | MultiShorts4YouTube | LongVideos4YouTube | MultiLongV4YouTube | Documentales
    mode: 'auto' (full pipeline) or 'manual' (pauses after images for visual review & approval)
    video_model: Exact model_type (e.g. 'ltx2_22B_10eros_v14_gguf_q4_k_m', 'minimax_h3_fused_turbo', 'ltx2_25') or alias ('h3', 'h3_dwd', 'ltx25'). Never silently falls back to H3.
    rtx_super_resolution: '', '1.5'/'1.5x', '2'/'2x', or '3'/'3x' (normalized automatically to backend format).
    """
    return await YOUTUBE_WORKFLOWS.create_workflow(
        workflow_type=workflow_type,
        topics=topics,
        scripts=scripts,
        visual_contexts=visual_contexts,
        video_model=video_model,
        voice=voice,
        duration=duration,
        resolution=resolution,
        count=count,
        user=user,
        mode=mode,
        lora_name=lora_name,
        lora_strength=lora_strength,
        rtx_super_resolution=rtx_super_resolution,
        ltx25_video_vae=ltx25_video_vae,
        doc_style=doc_style,
        doc_language=doc_language,
        doc_video_percent=doc_video_percent,
        allow_duplicate=allow_duplicate,
        dry_run=dry_run,
    )


@mcp.tool()
async def youtube_get_workflow_status(workflow_id: str, user: str = "default") -> dict[str, Any]:
    """Get progress, ETA, per-video status, and authenticated download URLs for a YouTube workflow."""
    return await YOUTUBE_WORKFLOWS.get_workflow_status_async(workflow_id, user=user)


@mcp.tool()
async def youtube_list_workflows(user: str = "default", limit: int = 20) -> dict[str, Any]:
    """List YouTube & Documentary MCP workflows visible to the user."""
    return await YOUTUBE_WORKFLOWS.list_workflows_async(user=user, limit=limit)


@mcp.tool()
async def youtube_cancel_workflow(workflow_id: str, user: str = "default") -> dict[str, Any]:
    """Cancel an active YouTube or Documentary MCP workflow."""
    return await YOUTUBE_WORKFLOWS.cancel_workflow(workflow_id, user=user)


@mcp.tool()
async def youtube_resume_workflow(
    workflow_id: str,
    mode: str = "",
    dry_run: bool = False,
    user: str = "default",
) -> dict[str, Any]:
    """Resume a failed/interrupted workflow from the last completed step without regenerating narration or existing images."""
    return await YOUTUBE_WORKFLOWS.resume_workflow(workflow_id, mode=mode, user=user, dry_run=dry_run)


@mcp.tool()
async def youtube_get_scenes(
    workflow_id: str,
    video_index: int = 0,
    user: str = "default",
) -> dict[str, Any]:
    """List all scenes with narration text, image/video prompts, status, and authenticated download URLs."""
    return YOUTUBE_WORKFLOWS.get_scenes(workflow_id, video_index=video_index, user=user)


@mcp.tool()
async def youtube_regenerate_scene_image(
    workflow_id: str,
    scene_index: int,
    new_image_prompt: str = "",
    video_index: int = 0,
    user: str = "default",
) -> dict[str, Any]:
    """Regenerate a single scene's image with an updated prompt without altering other scenes."""
    return await YOUTUBE_WORKFLOWS.regenerate_scene_image(
        workflow_id,
        scene_index,
        new_image_prompt=new_image_prompt,
        video_index=video_index,
        user=user,
    )


@mcp.tool()
async def youtube_approve_images(
    workflow_id: str,
    video_index: int = 0,
    approved: bool = True,
    user: str = "default",
) -> dict[str, Any]:
    """Explicitly approve generated scene images before clip generation."""
    return YOUTUBE_WORKFLOWS.approve_images(workflow_id, video_index=video_index, approved=approved, user=user)


@mcp.tool()
async def youtube_generate_clips(
    workflow_id: str,
    video_index: int = 0,
    defer_assembly: bool = True,
    user: str = "default",
) -> dict[str, Any]:
    """Explicitly generate video clips (or assemble documentary) ONLY after images are approved."""
    return await YOUTUBE_WORKFLOWS.generate_clips(
        workflow_id,
        video_index=video_index,
        defer_assembly=defer_assembly,
        user=user,
    )


@mcp.tool()
async def youtube_regenerate_clip(
    workflow_id: str,
    scene_index: int,
    new_video_prompt: str = "",
    video_index: int = 0,
    user: str = "default",
) -> dict[str, Any]:
    """Regenerate a single video clip in an active/awaiting-assembly Short."""
    return await YOUTUBE_WORKFLOWS.regenerate_clip(
        workflow_id,
        scene_index,
        new_video_prompt=new_video_prompt,
        video_index=video_index,
        user=user,
    )


@mcp.tool()
async def youtube_assemble_video(
    workflow_id: str,
    video_index: int = 0,
    user: str = "default",
) -> dict[str, Any]:
    """Assemble the final video after reviewing clips and return authenticated download URLs."""
    return await YOUTUBE_WORKFLOWS.assemble_video(workflow_id, video_index=video_index, user=user)


@mcp.tool()
async def youtube_oauth_status(user: str = "default") -> dict[str, Any]:
    """Check YouTube Data API OAuth 2.0 client configuration and user authorization status."""
    return YOUTUBE_OAUTH.status(user=user)


@mcp.tool()
async def youtube_oauth_begin(
    user: str = "default",
    redirect_uri: str = "",
) -> dict[str, Any]:
    """Generate a Google OAuth 2.0 authorization URL for YouTube Data API v3."""
    return YOUTUBE_OAUTH.begin_oauth(user=user, redirect_uri=redirect_uri)


@mcp.tool()
async def youtube_oauth_complete(
    code: str,
    state: str = "",
    user: str = "default",
) -> dict[str, Any]:
    """Exchange Google OAuth 2.0 authorization code for tokens and fetch user channels."""
    return await YOUTUBE_OAUTH.complete_oauth(code=code, state=state, user=user)


@mcp.tool()
async def youtube_list_channels(user: str = "default") -> dict[str, Any]:
    """List YouTube channels available for the authorized user."""
    return await YOUTUBE_OAUTH.list_channels(user=user)


@mcp.tool()
async def youtube_list_videos(
    channel_id: str = "",
    max_results: int = 20,
    user: str = "default",
) -> dict[str, Any]:
    """List existing YouTube videos, thumbnails, privacy status, views, likes, and comments."""
    return await YOUTUBE_OAUTH.list_videos(user=user, channel_id=channel_id, max_results=max_results)


@mcp.tool()
async def youtube_get_analytics(
    channel_id: str = "",
    video_id: str = "",
    days: int = 28,
    user: str = "default",
) -> dict[str, Any]:
    """Query YouTube Analytics API: views, watch time, retention, CTR, and subscriber changes."""
    return await YOUTUBE_OAUTH.get_analytics(user=user, channel_id=channel_id, video_id=video_id, days=days)


@mcp.tool()
async def youtube_create_thumbnail(
    topic_or_prompt: str,
    channel_identity: str = "",
    style: str = "high-contrast YouTube thumbnail, bold visual focal point, clean composition",
    ratio: str = "16:9",
    model: str = "qwen_image_21_7B_turbo",
    dry_run: bool = False,
    user: str = "default",
) -> dict[str, Any]:
    """Generate a channel-branded YouTube thumbnail using existing Feyman Engine image generation."""
    YOUTUBE_WORKFLOWS.get_user_permissions(user)
    full_prompt = ", ".join(p for p in [topic_or_prompt.strip(), channel_identity.strip(), style.strip()] if p)
    if dry_run:
        return {
            "dry_run": True,
            "would_generate": True,
            "prompt": full_prompt,
            "ratio": ratio,
            "model": model,
            "user": user,
        }
    return await generate_image(prompt=full_prompt, model_type=model, aspect_ratio=ratio, wait=True)


@mcp.tool()
async def youtube_set_thumbnail(
    youtube_video_id: str,
    image_base64: str = "",
    mime_type: str = "image/jpeg",
    user: str = "default",
    dry_run: bool = False,
    thumbnail_path: str = "",
) -> dict[str, Any]:
    """Upload or dry-run validate a custom YouTube thumbnail (JPEG/PNG <=2MB) for an existing video."""
    perms = YOUTUBE_WORKFLOWS.get_user_permissions(user)
    if not perms.get("can_upload_youtube", True):
        raise RuntimeError(f"El usuario '{user}' no tiene permiso para cambiar miniaturas en YouTube.")
    thumb = Path(thumbnail_path).expanduser() if thumbnail_path else None
    return await YOUTUBE_OAUTH.set_thumbnail(
        user=user,
        youtube_video_id=youtube_video_id,
        image_base64=image_base64,
        mime_type=mime_type,
        thumbnail_path=thumb,
        dry_run=dry_run,
    )


@mcp.tool()
async def youtube_upload_private(
    file_path_or_workflow_id: str,
    title: str,
    description: str = "",
    tags: list[str] | None = None,
    channel_id: str = "",
    thumbnail_path: str = "",
    category_id: str = "22",
    made_for_kids: bool = False,
    contains_synthetic_media: bool = True,
    video_index: int = 0,
    dry_run: bool = False,
    user: str = "default",
) -> dict[str, Any]:
    """Upload a video to YouTube as PRIVATE (never public directly) with audience & synthetic media flags."""
    perms = YOUTUBE_WORKFLOWS.get_user_permissions(user)
    if not perms.get("can_upload_youtube", True):
        raise RuntimeError(f"El usuario '{user}' no tiene permiso para subir videos a YouTube.")

    candidate = Path(file_path_or_workflow_id).expanduser()
    if not dry_run and not candidate.is_file():
        wf = YOUTUBE_WORKFLOWS._workflows.get(file_path_or_workflow_id)
        if not wf:
            raise FileNotFoundError(f"No se encontró archivo ni workflow_id '{file_path_or_workflow_id}'.")
        outputs = wf.get("outputs") or []
        if video_index < 0 or video_index >= len(outputs):
            raise ValueError(f"video_index={video_index} fuera de rango para workflow '{file_path_or_workflow_id}'.")
        candidate = Path(str(outputs[video_index].get("output_path") or ""))

    thumb = Path(thumbnail_path).expanduser() if thumbnail_path else None
    return await YOUTUBE_OAUTH.upload_private(
        user=user,
        video_path=candidate,
        title=title,
        description=description,
        tags=tags,
        channel_id=channel_id,
        thumbnail_path=thumb,
        category_id=category_id,
        made_for_kids=made_for_kids,
        contains_synthetic_media=contains_synthetic_media,
        dry_run=dry_run,
    )


@mcp.tool()
async def youtube_publish_video(
    youtube_video_id: str,
    privacy_status: str = "public",
    confirm_publish: bool = False,
    dry_run: bool = False,
    user: str = "default",
) -> dict[str, Any]:
    """Explicitly publish (or change privacy of) a previously uploaded YouTube video. Requires confirm_publish=true."""
    perms = YOUTUBE_WORKFLOWS.get_user_permissions(user)
    if not perms.get("can_publish_youtube", False):
        raise RuntimeError(f"El usuario '{user}' no tiene permiso para publicar videos en YouTube.")
    return await YOUTUBE_OAUTH.publish_video(
        user=user,
        youtube_video_id=youtube_video_id,
        privacy_status=privacy_status,
        confirm_publish=confirm_publish,
        dry_run=dry_run,
    )


@mcp.tool()
async def youtube_schedule_publish(
    youtube_video_id: str,
    publish_at_tijuana: str,
    privacy_status: str = "public",
    confirm_schedule: bool = False,
    dry_run: bool = False,
    user: str = "default",
) -> dict[str, Any]:
    """Schedule a previously uploaded private YouTube video to publish at an America/Tijuana date/time."""
    perms = YOUTUBE_WORKFLOWS.get_user_permissions(user)
    if not perms.get("can_publish_youtube", False):
        raise RuntimeError(f"El usuario '{user}' no tiene permiso para programar publicaciones en YouTube.")
    return YOUTUBE_OAUTH.schedule_publish(
        user=user,
        youtube_video_id=youtube_video_id,
        publish_at_tijuana=publish_at_tijuana,
        privacy_status=privacy_status,
        confirm_schedule=confirm_schedule,
        dry_run=dry_run,
    )


@mcp.tool()
async def youtube_list_schedules(user: str = "default") -> dict[str, Any]:
    """List scheduled YouTube publications (America/Tijuana) for the user."""
    return YOUTUBE_OAUTH.list_schedules(user=user)


@mcp.tool()
async def youtube_cancel_schedule(schedule_id: str, user: str = "default") -> dict[str, Any]:
    """Cancel a pending scheduled YouTube publication."""
    return YOUTUBE_OAUTH.cancel_schedule(schedule_id=schedule_id, user=user)


def _verify_scoped_token(provided: str, tokens_file: Path) -> bool:
    if not provided or not tokens_file.is_file():
        return False
    try:
        entries = json.loads(tokens_file.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(entries, list):
        return False
    digest = hashlib.sha256(provided.encode("utf-8")).hexdigest()
    now = time.time()
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("revoked"):
            continue
        expected_hash = str(entry.get("token_sha256") or "")
        expires_at = float(entry.get("expires_at") or 0)
        if expected_hash and now < expires_at and hmac.compare_digest(digest, expected_hash):
            return True
    return False


def _wrap_bearer_auth(asgi_app: Any, expected_token: str, tokens_file: Path) -> Any:
    """Wrap an ASGI app with constant-time Bearer token authentication."""
    from starlette.responses import JSONResponse

    class _BearerAuthMiddleware:
        def __init__(self, app: Any) -> None:
            self.app = app

        async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
            if scope.get("type") not in {"http", "websocket"}:
                await self.app(scope, receive, send)
                return

            if scope.get("type") == "http" and scope.get("path") == "/oauth/callback" and scope.get("method") == "GET":
                await self.app(scope, receive, send)
                return

            auth_header = ""
            for key, value in scope.get("headers") or []:
                if key.lower() == b"authorization":
                    auth_header = value.decode("latin-1").strip()
                    break

            provided = ""
            if auth_header.lower().startswith("bearer "):
                provided = auth_header[7:].strip()

            valid_master = bool(expected_token and provided and hmac.compare_digest(provided, expected_token))
            valid_scoped = bool(provided and _verify_scoped_token(provided, tokens_file))

            if not (valid_master or valid_scoped):
                resp = JSONResponse(
                    {"error": "Unauthorized", "detail": "Bearer token requerido, expirado o inválido."},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await resp(scope, receive, send)
                return

            await self.app(scope, receive, send)

    return _BearerAuthMiddleware(asgi_app)


def main() -> None:
    parser = argparse.ArgumentParser(description="FeymanField MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default=os.getenv("FEYMAN_MCP_TRANSPORT", "stdio"),
        help="MCP transport (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("FEYMAN_MCP_HOST", "0.0.0.0"),
        help="Bind host for HTTP/SSE transport (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("FEYMAN_MCP_PORT", "8792")),
        help="Bind port for HTTP/SSE transport (default: 8792)",
    )
    parser.add_argument(
        "--path",
        default=os.getenv("FEYMAN_MCP_PATH", "/mcp"),
        help="HTTP endpoint path for streamable-http (default: /mcp)",
    )
    args = parser.parse_args()

    logger.info(
        "Iniciando FeymanField MCP Server (transport=%s, root=%s, engines=%s)",
        args.transport,
        FEYMAN_ROOT,
        ENGINE_URLS,
    )
    if args.transport == "streamable-http":
        import uvicorn
        from mcp.server.transport_security import TransportSecuritySettings
        from starlette.responses import FileResponse, HTMLResponse, JSONResponse
        from starlette.routing import Route

        credentials = (get_setting("credentials", "mcp_bearer_token", "") or "").strip()
        expected_token = (os.getenv("FEYMAN_MCP_TOKEN") or credentials).strip()
        if not expected_token:
            logger.error("FEYMAN_MCP_TOKEN no está configurado; todas las peticiones HTTP serán rechazadas con 401.")

        global PUBLIC_MCP_BASE_URL
        if not os.getenv("FEYMAN_MCP_PUBLIC_URL") and not get_setting("services", "mcp_public_url", ""):
            PUBLIC_MCP_BASE_URL = f"http://127.0.0.1:{args.port}"

        async def _serve_output_file(request: Any) -> Any:
            rel = str(request.path_params.get("file_path") or "")
            found = _find_served_output_file(rel)
            if not found:
                return JSONResponse({"error": "Archivo no encontrado", "file": rel}, status_code=404)
            media_type = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
            return FileResponse(path=str(found), media_type=media_type, filename=found.name)

        async def _oauth_callback(request: Any) -> Any:
            err = request.query_params.get("error")
            if err:
                return HTMLResponse(f"<h2>Error OAuth: {err}</h2>", status_code=400)
            code = str(request.query_params.get("code") or "").strip()
            state = str(request.query_params.get("state") or "").strip()
            if not code:
                return HTMLResponse("<h2>Falta parámetro code.</h2>", status_code=400)
            try:
                res = await YOUTUBE_OAUTH.complete_oauth(code=code, state=state)
                ch_titles = ", ".join(c.get("title") or c.get("channel_id") or "" for c in res.get("channels") or []) or "sin canales detectados"
                return HTMLResponse(
                    f"<html><body style='font-family:sans-serif;background:#0b0f17;color:#e5e7eb;padding:40px;'>"
                    f"<h2>YouTube OAuth autorizado correctamente</h2>"
                    f"<p>Usuario: <b>{res.get('user')}</b></p>"
                    f"<p>Canales: <b>{ch_titles}</b></p>"
                    f"<p>Ya puedes cerrar esta pestaña y usar LoganAdmin.</p>"
                    f"</body></html>"
                )
            except Exception as exc:
                return HTMLResponse(f"<h2>Error completando OAuth: {exc}</h2>", status_code=500)

        app = mcp.streamable_http_app(
            streamable_http_path=args.path,
            stateless_http=True,
            session_idle_timeout=None,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
            host=args.host,
        )
        app.router.routes.append(Route("/files/{file_path:path}", _serve_output_file, methods=["GET", "HEAD"]))
        app.router.routes.append(Route("/oauth/callback", _oauth_callback, methods=["GET"]))

        import contextlib

        orig_lifespan = app.router.lifespan_context

        async def _scheduler_loop() -> None:
            while True:
                try:
                    await YOUTUBE_OAUTH.run_due_schedules()
                except Exception as exc:
                    logger.warning("Error en scheduler de YouTube: %s", exc)
                await asyncio.sleep(30.0)

        @contextlib.asynccontextmanager
        async def _combined_lifespan(a: Any) -> Any:
            try:
                reconciled = await YOUTUBE_WORKFLOWS.reconcile_all_active()
                if reconciled:
                    logger.info("Reconciliados %d workflow(s) de YouTube al iniciar MCP.", reconciled)
            except Exception as exc:
                logger.warning("Error reconciliando workflows al iniciar MCP: %s", exc)
            sched_task = asyncio.create_task(_scheduler_loop())
            try:
                async with orig_lifespan(a) as state:
                    yield state
            finally:
                sched_task.cancel()

        app.router.lifespan_context = _combined_lifespan
        tokens_file = Path(
            os.getenv("FEYMAN_MCP_TOKENS_FILE", str(Path.home() / ".config" / "feymanfield-mcp" / "tokens.json"))
        ).expanduser()
        protected_app = _wrap_bearer_auth(app, expected_token, tokens_file)

        logger.info(
            "Escuchando MCP Streamable HTTP (stateless, Bearer auth activo) en http://%s:%d%s y descargas en %s/files/<archivo>",
            args.host,
            args.port,
            args.path,
            PUBLIC_MCP_BASE_URL,
        )
        uvicorn.run(protected_app, host=args.host, port=args.port, log_level="info")
    elif args.transport == "sse":
        from mcp.server.transport_security import TransportSecuritySettings

        logger.info("Escuchando MCP SSE en http://%s:%d", args.host, args.port)
        mcp.run(
            transport="sse",
            host=args.host,
            port=args.port,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
