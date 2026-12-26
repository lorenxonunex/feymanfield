"""Sandboxed Creative Agent for FeymanField (Hermes-style chat, media tools only).

Strictly limited to FeymanField creative HTTP APIs (models, LoRAs, prompt enhancement,
image/video/voice/music generation, job status/cancel, recent outputs).
Zero shell, OS, filesystem, or system-admin capabilities.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from llm_planners import _resolve_openai_key
from settings_store import load_private_settings, update_section

_SESSIONS_LOCK = threading.Lock()
_SESSIONS: dict[str, list[dict[str, Any]]] = {}
_HERMES_SESSIONS: dict[str, str] = {}
_MAX_HISTORY = 24
_DEFAULT_HERMES_BIN = os.environ.get("HERMES_BIN") or shutil.which("hermes") or "hermes"

_SYSTEM_PROMPT = (
    "Eres el Agente Creativo de FeymanField (estilo Hermes). Tu único propósito es ayudar al usuario "
    "a crear imágenes, videos, voces clonadas y música dentro de FeymanField.\n"
    "LÍMITES ESTRICTOS DE SEGURIDAD:\n"
    "- NO tienes acceso a terminal, sistema operativo, archivos del sistema, servicios, ni configuraciones.\n"
    "- Si el usuario pide comandos de sistema, editar código o reiniciar servicios, responde amablemente que "
    "solo estás habilitado para herramientas creativas de FeymanField (imágenes, videos, audio y prompts).\n"
    "BUENAS PRÁCTICAS EN FEYMANFIELD:\n"
    "- Antes de generar si tienes dudas sobre el modelo exacto disponible, consulta `list_models`.\n"
    "- Para imágenes sin referencia usa `maestro:krea2_turbo` (o el modelo que pida el usuario). "
    "Si hay imagen de referencia, usa `maestro:krea2_turbo_edit`.\n"
    "- Para video, si el usuario pide H3 usa `maestro:minimax_h3_fused_turbo` o `maestro:minimax_h3_10eros_max_8step_turbo`; "
    "si pide LTX usa `maestro:ltx2_25`. Para animar una imagen recién creada, usa `list_recent_outputs` o la ruta adjunta.\n"
    "- Para voz (OmniVoice), siempre se usa velocidad natural (`speed = 1.0`).\n"
    "- Escribe prompts visuales detallados en inglés para los modelos generativos, aunque respondas al usuario en español.\n"
    "- Cuando lances `generate_image`, `generate_video`, `generate_voice` o `generate_music`, confirma claramente "
    "qué modelo, resolución y parámetros lanzaste; la interfaz mostrará el progreso y resultado en vivo."
)

_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_models",
            "description": "Lista los modelos de imagen y video disponibles en FeymanField.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["all", "image", "video"],
                        "description": "Filtrar por tipo de modelo.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_loras",
            "description": "Lista las LoRAs compatibles instaladas para un tipo de modelo (ej. krea2_turbo, minimax_h3_fused_turbo, ltx2_25).",
            "parameters": {
                "type": "object",
                "properties": {
                    "model_type": {"type": "string", "description": "Tipo o id corto del modelo."}
                },
                "required": ["model_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "enhance_prompt",
            "description": "Mejora y enriquece un prompt visual usando el Productor Cinematográfico local en CPU.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Idea o prompt base."},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "Genera una imagen en GPU con FeymanField. Devuelve el job_id para seguimiento en vivo.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Prompt visual detallado en inglés."},
                    "negative_prompt": {"type": "string", "description": "Prompt negativo opcional."},
                    "model_id": {"type": "string", "description": "ID del modelo (ej. maestro:krea2_turbo o maestro:krea2_turbo_edit)."},
                    "resolution": {"type": "string", "enum": ["480p", "580p", "720p", "1080p", "2K"]},
                    "ratio": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:5"]},
                    "steps": {"type": "integer", "description": "Pasos opcionales (ej. 4, 8, 12)."},
                    "loras": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "strength": {"type": "number"},
                            },
                            "required": ["name"],
                        },
                    },
                    "reference_path": {"type": "string", "description": "Ruta de imagen de referencia (/api/outputs/... o ruta interna) para Image2Image."},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_video",
            "description": "Genera un video (Text2Video o Image2Video) en GPU con FeymanField. Devuelve el job_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Prompt cinematográfico en inglés describiendo acción y cámara."},
                    "negative_prompt": {"type": "string"},
                    "model_id": {"type": "string", "description": "ID del modelo (ej. maestro:minimax_h3_fused_turbo, maestro:minimax_h3_10eros_max_8step_turbo, maestro:ltx2_25)."},
                    "resolution": {"type": "string", "enum": ["480p", "580p", "720p", "1080p"]},
                    "ratio": {"type": "string", "enum": ["16:9", "9:16", "1:1", "4:5"]},
                    "duration": {"type": "number", "description": "Duración en segundos (ej. 5, 8, 10)."},
                    "steps": {"type": "integer"},
                    "image_start": {"type": "string", "description": "Ruta de imagen inicial (/api/outputs/... o interna) para Image2Video."},
                    "loras": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "strength": {"type": "number"},
                            },
                            "required": ["name"],
                        },
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_voices",
            "description": "Lista las muestras de voz guardadas del usuario para clonar con OmniVoice.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_voice",
            "description": "Sintetiza voz clonada con OmniVoice local a velocidad natural (speed=1.0).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Texto a narrar."},
                    "reference_id": {"type": "string", "description": "ID de referencia de voz obtenido de list_voices."},
                    "language": {"type": "string", "description": "Idioma (ej. Spanish, English)."},
                },
                "required": ["text", "reference_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_music",
            "description": "Genera música instrumental o canción en FeymanField.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Descripción musical (género, instrumentos, tempo, mood)."},
                    "duration": {"type": "number", "description": "Duración en segundos (10 a 120)."},
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_job_status",
            "description": "Consulta el progreso o resultado de un trabajo de generación por job_id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["generation", "audio", "music"]},
                },
                "required": ["job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cancel_job",
            "description": "Cancela un trabajo activo de imagen o video por job_id.",
            "parameters": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_recent_outputs",
            "description": "Lista los últimos archivos generados por el usuario (imágenes y videos) para consultar o animar.",
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer", "description": "Cantidad máxima (default 8)."}},
            },
        },
    },
]


def _local_api(
    base_url: str,
    cookie_header: str,
    path: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if cookie_header:
        headers["Cookie"] = cookie_header
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(f"{base_url.rstrip('/')}{path}", data=body, method=method, headers=headers)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(detail)
            detail = str(err_json.get("detail") or detail)
        except Exception:
            pass
        return {"error": f"HTTP {exc.code}: {detail}"}
    except Exception as exc:
        return {"error": str(exc)}


def _normalize_model_id(model_id: str | None, default_id: str) -> str:
    raw = str(model_id or "").strip() or default_id
    return raw if ":" in raw else f"maestro:{raw}"


def _execute_tool(
    name: str,
    args: dict[str, Any],
    *,
    base_url: str,
    cookie_header: str,
    pending_jobs: list[dict[str, Any]],
) -> dict[str, Any]:
    if name == "list_models":
        kind = str(args.get("kind") or "all").lower()
        res = _local_api(base_url, cookie_header, "/api/models")
        models = res.get("models") if isinstance(res, dict) else []
        if not isinstance(models, list):
            return res
        filtered = []
        for m in models:
            if not isinstance(m, dict):
                continue
            cat = str(m.get("category") or m.get("kind") or "").lower()
            if kind == "image" and "image" not in cat and not m.get("is_image"):
                continue
            if kind == "video" and ("image" in cat and not m.get("is_t2v") and not m.get("is_i2v")):
                continue
            filtered.append({
                "id": m.get("id"),
                "name": m.get("name"),
                "category": m.get("category"),
                "is_t2v": bool(m.get("is_t2v")),
                "is_i2v": bool(m.get("is_i2v")),
                "is_downloaded": m.get("is_downloaded", True),
            })
        return {"count": len(filtered), "models": filtered[:45]}

    if name == "list_loras":
        mtype = str(args.get("model_type") or "").strip().split(":")[-1]
        return _local_api(base_url, cookie_header, f"/api/loras/{mtype}")

    if name == "enhance_prompt":
        prompt = str(args.get("prompt") or "").strip()
        return _local_api(base_url, cookie_header, "/api/prompt-enhance-flux", method="POST", payload={"prompt": prompt}, timeout=120)

    if name == "generate_image":
        ref = str(args.get("reference_path") or "").strip()
        default_m = "maestro:krea2_turbo_edit" if ref else "maestro:krea2_turbo"
        model_id = _normalize_model_id(args.get("model_id"), default_m)
        if ref and model_id == "maestro:krea2_turbo":
            model_id = "maestro:krea2_turbo_edit"
        payload: dict[str, Any] = {
            "prompt": str(args.get("prompt") or "").strip(),
            "negative_prompt": str(args.get("negative_prompt") or "").strip(),
            "model_id": model_id,
            "kind": "image",
            "mode": "Image2Image" if ref else "Text2Image",
            "resolution": str(args.get("resolution") or "720p"),
            "ratio": str(args.get("ratio") or "16:9"),
            "duration": 5,
            "references": [ref] if ref else [],
        }
        if args.get("steps"):
            payload["steps"] = int(args["steps"])
        if isinstance(args.get("loras"), list):
            payload["loras"] = args["loras"]
        res = _local_api(base_url, cookie_header, "/api/generations", method="POST", payload=payload, timeout=90)
        if res.get("id"):
            pending_jobs.append({
                "job_id": res["id"],
                "kind": "image",
                "model_id": model_id,
                "prompt": payload["prompt"],
            })
        return res

    if name == "generate_video":
        img_start = str(args.get("image_start") or "").strip()
        model_id = _normalize_model_id(args.get("model_id"), "maestro:minimax_h3_fused_turbo")
        payload = {
            "prompt": str(args.get("prompt") or "").strip(),
            "negative_prompt": str(args.get("negative_prompt") or "").strip(),
            "model_id": model_id,
            "kind": "video",
            "mode": "Image2Video" if img_start else "Text2Video",
            "resolution": str(args.get("resolution") or "480p"),
            "ratio": str(args.get("ratio") or "16:9"),
            "duration": float(args.get("duration") or 5),
            "references": [img_start] if img_start else [],
        }
        if img_start:
            payload["image_start"] = img_start
        if args.get("steps"):
            payload["steps"] = int(args["steps"])
        if isinstance(args.get("loras"), list):
            payload["loras"] = args["loras"]
        res = _local_api(base_url, cookie_header, "/api/generations", method="POST", payload=payload, timeout=90)
        if res.get("id"):
            pending_jobs.append({
                "job_id": res["id"],
                "kind": "video",
                "model_id": model_id,
                "prompt": payload["prompt"],
            })
        return res

    if name == "list_voices":
        return _local_api(base_url, cookie_header, "/api/audio/voices")

    if name == "generate_voice":
        payload = {
            "text": str(args.get("text") or "").strip(),
            "voice_type": "clone",
            "reference_id": str(args.get("reference_id") or "").strip(),
            "model_id": "omnivoice",
            "language": str(args.get("language") or "Spanish"),
            "speed": 1.0,
        }
        res = _local_api(base_url, cookie_header, "/api/audio/synthesize", method="POST", payload=payload, timeout=60)
        if res.get("id"):
            pending_jobs.append({
                "job_id": res["id"],
                "kind": "audio",
                "model_id": "omnivoice",
                "prompt": payload["text"][:120],
            })
        return res

    if name == "generate_music":
        payload = {
            "prompt": str(args.get("prompt") or "").strip(),
            "duration": float(args.get("duration") or 30),
        }
        res = _local_api(base_url, cookie_header, "/api/audio/music/generate", method="POST", payload=payload, timeout=60)
        if res.get("id"):
            pending_jobs.append({
                "job_id": res["id"],
                "kind": "music",
                "model_id": "music",
                "prompt": payload["prompt"][:120],
            })
        return res

    if name == "get_job_status":
        job_id = str(args.get("job_id") or "").strip()
        kind = str(args.get("kind") or "generation").lower()
        if kind == "audio":
            return _local_api(base_url, cookie_header, f"/api/audio/jobs/{job_id}")
        if kind == "music":
            return _local_api(base_url, cookie_header, f"/api/audio/music/jobs/{job_id}")
        return _local_api(base_url, cookie_header, f"/api/generations/{job_id}")

    if name == "cancel_job":
        job_id = str(args.get("job_id") or "").strip()
        return _local_api(base_url, cookie_header, f"/api/generations/{job_id}/cancel", method="POST", payload={})

    if name == "list_recent_outputs":
        limit = max(1, min(20, int(args.get("limit") or 8)))
        res = _local_api(base_url, cookie_header, "/api/generations")
        gens = res.get("generations") if isinstance(res, dict) else []
        if not isinstance(gens, list):
            return res
        items = []
        for g in gens[:limit]:
            if not isinstance(g, dict):
                continue
            items.append({
                "id": g.get("id"),
                "kind": g.get("kind"),
                "model_id": g.get("model_id"),
                "status": g.get("status"),
                "prompt": str(g.get("prompt") or "")[:120],
                "output_url": g.get("output_url"),
                "output_files": g.get("output_files") or [],
            })
        return {"outputs": items}

    return {"error": f"Herramienta no permitida: {name}"}


def _llm_chat_with_tools(
    messages: list[dict[str, Any]],
    *,
    engine_app_dir: Path | None,
) -> dict[str, Any]:
    api_key, base_url, default_model = _resolve_openai_key(engine_app_dir)
    if not api_key:
        raise RuntimeError("No hay API key de LLM configurada en wgp_config.json.")
    resolved_model = default_model or "gpt-4o-mini"
    if "generativelanguage.googleapis.com" in base_url.lower() and resolved_model.lower().startswith("gpt-"):
        resolved_model = default_model or "gemini-2.5-flash-lite"

    payload = {
        "model": resolved_model,
        "messages": messages,
        "tools": _TOOLS,
        "tool_choice": "auto",
        "temperature": 0.6,
        "max_tokens": 2000,
    }
    req_data = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    last_exc: Exception | None = None
    for attempt in range(3):
        req = Request(f"{base_url}/chat/completions", data=req_data, method="POST", headers=headers)
        try:
            with urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            last_exc = exc
            if exc.code in {429, 503, 504} and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"LLM HTTP {exc.code}: {detail}") from exc
    raise RuntimeError(str(last_exc or "Error consultando el agente."))


def _load_agent_prefs() -> dict[str, Any]:
    data = load_private_settings().get("agent")
    return data if isinstance(data, dict) else {}


def get_agent_settings(engine_app_dir: Path | None) -> dict[str, Any]:
    prefs = _load_agent_prefs()
    api_key, base_url, default_model = _resolve_openai_key(engine_app_dir)
    hermes_bin = str(prefs.get("hermes_bin") or _DEFAULT_HERMES_BIN).strip()
    hermes_path = Path(hermes_bin).expanduser()
    agent_mode = str(prefs.get("mode") or "hermes").strip().lower()
    if agent_mode not in {"hermes", "llm"}:
        agent_mode = "hermes"
    return {
        "agent_mode": agent_mode,
        "hermes_bin": hermes_bin,
        "hermes_available": hermes_path.is_file() or bool(shutil.which(hermes_bin)),
        "llm_remote_url": base_url,
        "llm_model_id": default_model or "gemini-3.5-flash-lite",
        "has_api_key": bool(api_key),
    }


def save_agent_settings(payload: dict[str, Any], engine_app_dir: Path | None) -> dict[str, Any]:
    prefs = _load_agent_prefs()
    mode = str(payload.get("agent_mode") or prefs.get("mode") or "hermes").strip().lower()
    if mode not in {"hermes", "llm"}:
        mode = "hermes"
    hermes_bin = str(payload.get("hermes_bin") or prefs.get("hermes_bin") or _DEFAULT_HERMES_BIN).strip()
    prefs["mode"] = mode
    prefs["hermes_bin"] = hermes_bin
    prefs["llm_remote_url"] = str(payload.get("llm_remote_url") or prefs.get("llm_remote_url") or "").strip()
    prefs["llm_model_id"] = str(payload.get("llm_model_id") or prefs.get("llm_model_id") or "").strip()
    update_section("agent", prefs)
    secret = str(payload.get("api_key") or "").strip()
    if secret:
        update_section("credentials", {"openai_api_key": secret})

    return get_agent_settings(engine_app_dir)


def _run_hermes_cli_turn(
    *,
    session_id: str,
    user_message: str,
    attachment_path: str = "",
    hermes_bin_path: str = "",
) -> dict[str, Any] | None:
    """Delegate turn to local Hermes Agent restricted exclusively to `-t feymanfield`."""
    configured_bin = str(hermes_bin_path or _DEFAULT_HERMES_BIN)
    located_bin = shutil.which(configured_bin)
    hermes_bin = Path(located_bin or configured_bin).expanduser()
    if not hermes_bin.is_file():
        return None

    with _SESSIONS_LOCK:
        hermes_sid = _HERMES_SESSIONS.get(session_id, "")

    prompt_text = user_message
    if not hermes_sid:
        prompt_text = (
            "[Modo FeymanField UI · Solo herramientas creativas MCP `feymanfield`. "
            "Responde en español claro y conciso. Cuando generes imagen/video/voz, usa las herramientas "
            "`feymanfield` directamente sin esperar a que termine si toma varios segundos, e indica el modelo usado.]\n\n"
            + user_message
        )

    cmd = [
        str(hermes_bin),
        "chat",
        "--oneshot",
        "-t",
        "feymanfield",
        "--format",
        "stream-json",
        "-Q",
        "--query-file",
        "-",
    ]
    if hermes_sid:
        cmd.extend(["--resume", hermes_sid])
    if attachment_path and Path(attachment_path).is_file():
        cmd.extend(["--image", attachment_path])

    proc = subprocess.run(
        cmd,
        input=prompt_text,
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    if proc.returncode != 0 and not proc.stdout.strip():
        raise RuntimeError(proc.stderr.strip() or f"Hermes salió con código {proc.returncode}")

    used_tools: list[dict[str, Any]] = []
    pending_jobs: list[dict[str, Any]] = []
    seen_jobs: set[str] = set()
    text_chunks: list[str] = []
    final_text = ""
    new_hermes_sid = hermes_sid

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        ev_type = ev.get("type")
        if ev_type == "tool_use":
            raw_name = str(ev.get("name") or "")
            if raw_name == "tool_describe":
                continue
            short_name = raw_name.removeprefix("mcp__feymanfield__")
            used_tools.append({"name": short_name, "args": ev.get("input") or {}})
        elif ev_type == "tool_result":
            raw_name = str(ev.get("name") or "")
            short_name = raw_name.removeprefix("mcp__feymanfield__")
            if short_name in {"generate_image", "generate_video", "generate_voice", "generate_music", "upscale_media"}:
                try:
                    outer = json.loads(str(ev.get("output") or "{}"))
                    inner_raw = outer.get("result") if isinstance(outer, dict) else outer
                    res_obj = json.loads(inner_raw) if isinstance(inner_raw, str) else (inner_raw or {})
                except Exception:
                    res_obj = {}
                jid = str(res_obj.get("job_id") or res_obj.get("id") or "").strip()
                if jid and jid not in seen_jobs:
                    seen_jobs.add(jid)
                    kind = (
                        "video" if "video" in short_name else
                        "audio" if "voice" in short_name else
                        "music" if "music" in short_name else
                        "image"
                    )
                    pending_jobs.append({
                        "job_id": jid,
                        "kind": kind,
                        "model_id": str(res_obj.get("model_id") or short_name),
                        "prompt": "",
                    })
        elif ev_type == "text":
            text_chunks.append(str(ev.get("text") or ""))
        elif ev_type == "result":
            if ev.get("session_id"):
                new_hermes_sid = str(ev["session_id"])
            if ev.get("text"):
                final_text = str(ev["text"])

    if new_hermes_sid:
        with _SESSIONS_LOCK:
            _HERMES_SESSIONS[session_id] = new_hermes_sid

    reply = (final_text or "".join(text_chunks)).strip()
    if not reply and proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Hermes no devolvió respuesta.")

    return {
        "session_id": session_id,
        "hermes_session_id": new_hermes_sid,
        "engine": "hermes",
        "reply": reply or "Listo.",
        "tools_used": used_tools,
        "pending_jobs": pending_jobs,
    }


def run_agent_turn(
    *,
    session_id: str,
    user_message: str,
    attachment_path: str = "",
    base_url: str,
    cookie_header: str,
    engine_app_dir: Path | None,
) -> dict[str, Any]:
    msg_text = str(user_message or "").strip()
    if not msg_text:
        raise ValueError("Escribe un mensaje para el agente.")

    prefs = _load_agent_prefs()
    agent_mode = str(prefs.get("agent_mode") or "hermes").strip().lower()
    hermes_bin_path = str(prefs.get("hermes_bin") or _DEFAULT_HERMES_BIN).strip()

    # Prefer real local Hermes Agent when agent_mode == "hermes"
    if agent_mode != "llm":
        try:
            hermes_res = _run_hermes_cli_turn(
                session_id=session_id,
                user_message=msg_text,
                attachment_path=attachment_path,
                hermes_bin_path=hermes_bin_path,
            )
            if hermes_res is not None:
                return hermes_res
        except Exception as hermes_exc:
            print(f"[AgentChat] Hermes CLI fallback ({hermes_exc})")

    if attachment_path:
        msg_text += f"\n\n[Imagen adjunta por el usuario para referencia/I2I/I2V: {attachment_path}]"

    with _SESSIONS_LOCK:
        history = list(_SESSIONS.get(session_id) or [])

    if not history:
        history.append({"role": "system", "content": _SYSTEM_PROMPT})
    history.append({"role": "user", "content": msg_text})

    used_tools: list[dict[str, Any]] = []
    pending_jobs: list[dict[str, Any]] = []
    reply_text = ""

    for _ in range(6):
        resp_data = _llm_chat_with_tools(history, engine_app_dir=engine_app_dir)
        choices = resp_data.get("choices") or []
        if not choices:
            raise RuntimeError("El agente no devolvió respuesta.")
        assistant_msg = choices[0].get("message") or {}
        tool_calls = assistant_msg.get("tool_calls") or []

        clean_assistant: dict[str, Any] = {
            "role": "assistant",
            "content": assistant_msg.get("content") or "",
        }
        if tool_calls:
            clean_assistant["tool_calls"] = tool_calls
        history.append(clean_assistant)

        if not tool_calls:
            reply_text = str(assistant_msg.get("content") or "").strip()
            break

        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                parsed_args = {}
            result = _execute_tool(
                fn_name,
                parsed_args,
                base_url=base_url,
                cookie_header=cookie_header,
                pending_jobs=pending_jobs,
            )
            used_tools.append({"name": fn_name, "args": parsed_args})
            history.append({
                "role": "tool",
                "tool_call_id": str(tc.get("id") or fn_name),
                "content": json.dumps(result, ensure_ascii=False)[:12000],
            })
    else:
        reply_text = "Listo, ejecuté las herramientas solicitadas."

    if len(history) > _MAX_HISTORY:
        history = [history[0]] + history[-(_MAX_HISTORY - 1) :]

    with _SESSIONS_LOCK:
        _SESSIONS[session_id] = history

    return {
        "session_id": session_id,
        "reply": reply_text,
        "tools_used": used_tools,
        "pending_jobs": pending_jobs,
    }


def reset_agent_session(session_id: str) -> None:
    with _SESSIONS_LOCK:
        _SESSIONS.pop(session_id, None)
        _HERMES_SESSIONS.pop(session_id, None)
