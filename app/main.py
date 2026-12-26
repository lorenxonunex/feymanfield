from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import secrets
import base64
import contextlib
import contextvars
import time
import uuid
import wave
from email import policy as email_policy
from email.parser import BytesParser
from datetime import datetime, timezone
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from .photo_video_timeline import build_photo_segments, photo_video_frame_count, validate_photo_timeline
    from .kdp_books import KdpBookManager, kdp_catalog, compute_kdp_spec
    from .h3_identity import H3IdentityStore
    from .flow_hd import ensure_hd_1080_image, extract_face_hd_1080_if_detected, run_flow_hd_pipeline
    from .qwen3_vl_manager import Qwen3VLManager
    from .ai_courses import AiCourseManager, course_catalog
    from .influencer_studio import InfluencerStudioManager, influencer_catalog
    from .novel_studio import NovelStudioManager, novel_catalog
    from .podcast_studio import PodcastStudioManager, podcast_catalog
    from .docu_studio import DocuStudioManager
    from .film_storyboard_pro import FilmStoryboardProManager
    from .sfx_studio import SfxStudioManager
    from .audiobook_studio import AudiobookStudioManager, audiobook_catalog
    from . import inpaint_capas
    from .lower_thirds import (
        LOGOS_DIR as LT_LOGOS_DIR,
        apply_lower_third_to_video,
        delete_profile as lt_delete_profile,
        load_profiles as lt_load_profiles,
        normalize_lower_third_config,
        save_logo_from_data_url as lt_save_logo_from_data_url,
        upsert_profile as lt_upsert_profile,
    )
except ImportError:
    from photo_video_timeline import build_photo_segments, photo_video_frame_count, validate_photo_timeline
    from kdp_books import KdpBookManager, kdp_catalog, compute_kdp_spec
    from h3_identity import H3IdentityStore
    from flow_hd import ensure_hd_1080_image, extract_face_hd_1080_if_detected, run_flow_hd_pipeline
    from qwen3_vl_manager import Qwen3VLManager
    from ai_courses import AiCourseManager, course_catalog
    from influencer_studio import InfluencerStudioManager, influencer_catalog
    from novel_studio import NovelStudioManager, novel_catalog
    from podcast_studio import PodcastStudioManager, podcast_catalog
    from docu_studio import DocuStudioManager
    from film_storyboard_pro import FilmStoryboardProManager
    from sfx_studio import SfxStudioManager
    from audiobook_studio import AudiobookStudioManager, audiobook_catalog
    import inpaint_capas
    from lower_thirds import (
        LOGOS_DIR as LT_LOGOS_DIR,
        apply_lower_third_to_video,
        delete_profile as lt_delete_profile,
        load_profiles as lt_load_profiles,
        normalize_lower_third_config,
        save_logo_from_data_url as lt_save_logo_from_data_url,
        upsert_profile as lt_upsert_profile,
    )

try:
    from .h3_dwd_workflow import run_h3_dwd_window_sequence
except ImportError:
    from h3_dwd_workflow import run_h3_dwd_window_sequence

ROOT = Path(__file__).resolve().parents[1]
try:
    from .settings_store import get_setting, public_settings, save_public_settings
except ImportError:
    from settings_store import get_setting, public_settings, save_public_settings

DATA_DIR = Path(os.getenv("AURORA_DATA_DIR", ROOT / "data"))
MODELS_DIR = Path(os.getenv("AURORA_MODELS_DIR", ROOT / "models"))
LTX25_MSR_FILENAME = "LTX-2.5-Licon-MSR-V1.safetensors"
LTX25_MSR_PATH = Path(os.getenv(
    "FEYMAN_LTX25_MSR_PATH",
    str(ROOT / "models" / "loras" / "ltx2" / LTX25_MSR_FILENAME),
))
LTX25_MSR_URL = "https://huggingface.co/LiconStudio/LTX-2.5-Multiple-Subject-Reference/resolve/main/LTX-2.5-Licon-MSR-V1.safetensors"
LTX25_MSR_DOWNLOAD = {"status": "not-installed", "error": ""}
PROMPT_EDIT_LORA_FILENAME = "ltx23_edit_anything_global_rank128_v1_9000steps_adamw.safetensors"
ENGINE_APP_DIR = Path(os.getenv(
    "FEYMAN_ENGINE_APP", ROOT / "vendor" / "feyman-engine" / "app",
))
# Several video and audio paths invoke FFmpeg tools by name. The bundled
# wrappers are not necessarily on the launcher PATH, so expose them to this
# process and all of its workers at startup.
_ffmpeg_wrapper_dir = ENGINE_APP_DIR / "ffmpeg_wrappers"
if _ffmpeg_wrapper_dir.is_dir():
    os.environ["PATH"] = f"{_ffmpeg_wrapper_dir}{os.pathsep}{os.environ.get('PATH', '')}"
RTX_VSR_PYTHON = Path(os.getenv("FEYMAN_RTX_VSR_PYTHON", str(ROOT / "vendor" / "rtx-vsr" / ".venv" / "bin" / "python")))
RTX_VSR_WORKER = ROOT / "app" / "rtx_vsr_worker.py"
RTX_VIDEO_UPSCALE_METHODS = {"rtx_vsr_1.5": 1.5, "rtx_vsr_2": 2.0, "rtx_vsr_3": 3.0}
PI_H3_PYTHON = ROOT / "cinema-agents" / ".pi-h3-venv" / "bin" / "python"
PI_H3_BASE_SITE = ROOT / "cinema-agents" / ".image-venv" / "lib" / "python3.12" / "site-packages"
PI_H3_SITE = ROOT / "cinema-agents" / ".pi-h3-venv" / "lib" / "python3.12" / "site-packages"
PI_H3_WORKER = ROOT / "app" / "pi_h3_worker.py"
PI_H3_MODELS = Path(os.getenv("FEYMAN_PI_H3_MODELS", str(get_setting("paths", "pi_h3_models_dir", str(ENGINE_APP_DIR / "ckpts" / "pi-H3")))))
PI_H3_BASE = os.getenv(
    "FEYMAN_PI_H3_BASE",
    str(ROOT / "models" / "pi-h3-base"),
)
FEYMAN_ENGINE_PYTHON = Path(os.getenv(
    "FEYMAN_ENGINE_PYTHON",
    str(ENGINE_APP_DIR / "env" / "bin" / "python"),
))
MINIMAX_H3_DWD_WORKER = ROOT / "app" / "minimax_h3_dwd_worker.py"
MINIMAX_H3_DWD_CKPTS = Path(os.getenv(
    "FEYMAN_SHARED_CKPTS",
    str(get_setting("paths", "checkpoints_dir", str(ENGINE_APP_DIR / "ckpts"))),
))
H3_DWD_LOCK = threading.Lock()
H3_DWD_VIRTUAL_LOCK = threading.Lock()
H3_DWD_VIRTUAL_JOBS: dict[str, dict] = {}
H3_DWD_VIRTUAL_PROCS: dict[str, subprocess.Popen] = {}
QWEN3_VL_PROMPT_WORKER = ROOT / "app" / "qwen3_vl_prompt_worker.py"
QWEN3_VL_MANAGER = Qwen3VLManager(
    python_bin=FEYMAN_ENGINE_PYTHON,
    worker_script=QWEN3_VL_PROMPT_WORKER,
    engine_app=ENGINE_APP_DIR,
    ckpts_dir=MINIMAX_H3_DWD_CKPTS,
    idle_timeout_s=180,
)
VISION_PROMPT_TMP_DIR = DATA_DIR / "vision_prompt_tmp"


def _is_gpu_render_active() -> bool:
    if H3_DWD_LOCK.locked():
        return True
    try:
        jdata = engine_request("/api/v1/jobs", timeout=3)
        for item in (jdata.get("jobs") or []):
            if str(item.get("status") or "").lower() in {"running", "queued", "processing"}:
                return True
    except Exception:
        pass
    return False
PROMPT_LLM_PATH = Path(os.getenv(
    "FEYMAN_PROMPT_LLM_PATH",
    str(get_setting("paths", "prompt_model_path", str(ROOT / "models" / "prompt-llm" / "Qwen3.5-0.8B-Heretic" / "Qwen3.5-0.8B-Heretic.Q4_K_M.gguf"))),
))
FLUX_PROMPT_LLM_PATH = Path(os.getenv(
    "FEYMAN_FLUX_PROMPT_LLM_PATH",
    str(get_setting("paths", "prompt_model_path", str(ROOT / "models" / "prompt-llm" / "Qwen3.5-0.8B-Heretic" / "Qwen3.5-0.8B-Heretic.Q4_K_M.gguf"))),
))
PROMPT_LLM_PYTHON = Path(os.getenv(
    "FEYMAN_PROMPT_LLM_PYTHON",
    str(ROOT / "vendor" / "prompt-llm" / ".venv" / "bin" / "python"),
))
PROMPT_LLM_WORKER = ROOT / "app" / "prompt_llm_worker.py"
PROMPT_LLM_LOCK = threading.Lock()
ENGINE_URL = os.getenv(
    "FEYMAN_ENGINE_URL", str(get_setting("services", "engine_urls", "http://127.0.0.1:42014")).split(",")[0],
).rstrip("/")


def _parse_gpu_engine_urls():
    mapping = {}
    raw = str(os.getenv("FEYMAN_GPU_ENGINE_URLS") or get_setting("services", "engine_urls", "") or "").strip()
    if raw:
        for part in raw.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                try:
                    mapping[int(k.strip())] = v.strip().rstrip("/")
                except ValueError:
                    pass
    if not mapping:
        configured = [part.strip().rstrip("/") for part in raw.split(",") if part.strip()]
        if configured and all("=" not in part for part in configured):
            mapping.update({index: value for index, value in enumerate(configured)})
        else:
            mapping[0] = ENGINE_URL
    return mapping


GPU_ENGINE_URLS = _parse_gpu_engine_urls()
ACTIVE_GPU = contextvars.ContextVar("feymanfield_gpu", default=0)
ACTIVE_USER = contextvars.ContextVar("feymanfield_user", default=None)
AUTH_FILE = DATA_DIR / "users.json"
SESSION_COOKIE = "feymanfield_session"
SESSION_TTL = 10 * 365 * 24 * 60 * 60
SESSIONS_FILE = DATA_DIR / "sessions.json"
SESSION_LOCK = threading.Lock()


def _load_persisted_sessions():
    try:
        if SESSIONS_FILE.is_file():
            raw = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                now = time.time()
                return {
                    k: v for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, dict) and float(v.get("expires", 0)) > now
                }
    except Exception:
        pass
    return {}


def _save_persisted_sessions():
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SESSIONS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(SESSIONS, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SESSIONS_FILE)
    except Exception:
        pass


SESSIONS = _load_persisted_sessions()
CREDIT_FILE = DATA_DIR / "credits.json"
CREDIT_LOCK = threading.Lock()
MONTHLY_FREE_FOTONS = 2000


def enhance_adult_video_prompt(source_prompt):
    """Enhance an adult-video prompt locally on CPU; never sends prompt off-box."""
    if not PROMPT_LLM_PATH.is_file():
        raise RuntimeError("El LLM local todavía no está instalado.")
    with PROMPT_LLM_LOCK:
        if not PROMPT_LLM_PYTHON.is_file():
            raise RuntimeError("No está disponible el entorno CPU del LLM local.")
        try:
            result = subprocess.run(
                [str(PROMPT_LLM_PYTHON), str(PROMPT_LLM_WORKER), str(PROMPT_LLM_PATH), str(source_prompt).strip()[:5000]],
                cwd=str(ROOT), capture_output=True, text=True, timeout=180,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("El LLM local tardó demasiado en responder.") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "fallo desconocido").strip()[-1000:]
            raise RuntimeError(f"El LLM local no pudo ejecutarse: {detail}")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("El LLM local devolvió una respuesta inválida.") from exc
        text = str(payload.get("prompt") or "").strip()
        if not text:
            raise RuntimeError("El LLM local no devolvió un prompt.")
        return text[:8000]


def enhance_flux_image_prompt(source_prompt):
    """Enhance an image prompt locally with the Flux prompt model on CPU."""
    if not FLUX_PROMPT_LLM_PATH.is_file():
        raise RuntimeError("El modelo Flux Prompt todavía no está instalado.")
    with PROMPT_LLM_LOCK:
        if not PROMPT_LLM_PYTHON.is_file():
            raise RuntimeError("No está disponible el entorno CPU del LLM local.")
        try:
            result = subprocess.run(
                [str(PROMPT_LLM_PYTHON), str(PROMPT_LLM_WORKER), str(FLUX_PROMPT_LLM_PATH), str(source_prompt).strip()[:5000], "--kind", "image"],
                cwd=str(ROOT), capture_output=True, text=True, timeout=240,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("El modelo Flux Prompt tardó demasiado en responder.") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "fallo desconocido").strip()[-1000:]
            raise RuntimeError(f"El modelo Flux Prompt no pudo ejecutarse: {detail}")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError("El modelo Flux Prompt devolvió una respuesta inválida.") from exc
        text = str(payload.get("prompt") or "").strip()
        if not text:
            raise RuntimeError("El modelo Flux Prompt no devolvió un prompt.")
        return text[:8000]


def _password_digest(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()

def _credit_month():
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _refresh_credit_record(records, username):
    month = _credit_month()
    account = records.get(username) or {"balance": 0, "month": "", "welcome_month": "", "ledger": []}
    if account.get("month") != month:
        account["month"] = month
        account["balance"] = int(account.get("balance", 0)) + MONTHLY_FREE_FOTONS
        account.setdefault("ledger", []).append({"id": f"monthly:{username}:{month}", "delta": MONTHLY_FREE_FOTONS, "reason": "Crédito gratis mensual", "created_at": now()})
        account["ledger"] = account["ledger"][-200:]
    records[username] = account
    return account


def credit_snapshot(username):
    with CREDIT_LOCK:
        records = read_json(CREDIT_FILE, {})
        account = _refresh_credit_record(records, username)
        write_json(CREDIT_FILE, records)
        return {"balance": max(0, int(account.get("balance", 0))), "monthly_free": MONTHLY_FREE_FOTONS, "month": account["month"], "welcome_required": account.get("welcome_month") != account["month"]}


def change_credits(username, delta, event_id, reason):
    with CREDIT_LOCK:
        records = read_json(CREDIT_FILE, {})
        account = _refresh_credit_record(records, username)
        ledger = account.setdefault("ledger", [])
        if any(entry.get("id") == event_id for entry in ledger):
            write_json(CREDIT_FILE, records)
            return {"balance": max(0, int(account.get("balance", 0))), "monthly_free": MONTHLY_FREE_FOTONS, "month": account["month"], "welcome_required": account.get("welcome_month") != account["month"]}
        balance = int(account.get("balance", 0))
        if delta < 0 and balance < -delta:
            write_json(CREDIT_FILE, records)
            return None
        account["balance"] = balance + int(delta)
        ledger.append({"id": event_id, "delta": int(delta), "reason": reason, "created_at": now()})
        account["ledger"] = ledger[-200:]
        write_json(CREDIT_FILE, records)
        return {"balance": max(0, int(account["balance"])), "monthly_free": MONTHLY_FREE_FOTONS, "month": account["month"], "welcome_required": account.get("welcome_month") != account["month"]}


def acknowledge_credit_welcome(username):
    with CREDIT_LOCK:
        records = read_json(CREDIT_FILE, {})
        account = _refresh_credit_record(records, username)
        account["welcome_month"] = account["month"]
        write_json(CREDIT_FILE, records)
        return {"balance": max(0, int(account.get("balance", 0))), "monthly_free": MONTHLY_FREE_FOTONS, "month": account["month"], "welcome_required": False}


def refund_job_credits(job, reason):
    cost = int(job.get("credit_cost", 0) or 0)
    owner = job.get("credit_owner") or job.get("owner")
    if cost > 0 and owner and not job.get("credit_refunded"):
        change_credits(owner, cost, f"refund:{job['id']}", reason)
        job["credit_refunded"] = True
        update_job(job["id"], credit_refunded=True)


def _password_digest(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


BOOTSTRAP_LOCK = threading.Lock()

def _write_initial_admin(username: str, password: str, display_name: str) -> bool:
    with BOOTSTRAP_LOCK:
        if read_json(AUTH_FILE, {}): return False
        salt = secrets.token_hex(16)
        record = {"display_name": display_name or username, "salt": salt, "password_hash": _password_digest(password, salt), "is_admin": True, "gpu_id": 0}
        DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, temp = tempfile.mkstemp(prefix=".users-", suffix=".tmp", dir=DATA_DIR)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream: json.dump({username: record}, stream, ensure_ascii=False)
            try: descriptor = os.open(AUTH_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError: return False
            os.close(descriptor); os.replace(temp, AUTH_FILE); os.chmod(AUTH_FILE, 0o600); return True
        finally:
            try: os.unlink(temp)
            except FileNotFoundError: pass


def register_output(path, owner=None):
    with OUTPUT_OWNER_LOCK:
        owners = read_json(OUTPUT_OWNER_FILE, {})
        owners[Path(path).name] = owner or ACTIVE_USER.get()
        write_json(OUTPUT_OWNER_FILE, owners)


def _record_capas_history(owner, filename, prompt, mode="InpaintCapas"):
    register_output(filename, owner)
    entry = {
        "id": uuid.uuid4().hex,
        "owner": owner or "default",
        "gpu_id": ACTIVE_GPU.get(),
        "kind": "image",
        "mode": mode,
        "model_id": "inpaint_capas",
        "model_name": "Inpaint Capas",
        "prompt": str(prompt or "Edición en Inpaint Capas")[:400],
        "status": "completed",
        "phase": "completed",
        "progress": 100,
        "message": "Guardado desde Inpaint Capas.",
        "output_url": f"/api/outputs/{quote(filename)}",
        "output_files": [filename],
        "created_at": now(),
        "completed_at": now(),
    }
    with LOCK:
        jobs = read_json(JOB_FILE, [])
        jobs.insert(0, entry)
        write_json(JOB_FILE, jobs)


REACT_PROJECTS_DIR = DATA_DIR / "react_projects"
REACT_PROJECTS_LOCK = threading.Lock()


def _react_projects_file(owner):
    REACT_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(owner or "default"))
    return REACT_PROJECTS_DIR / f"{safe}.json"


def _load_react_projects(owner):
    with REACT_PROJECTS_LOCK:
        items = read_json(_react_projects_file(owner), [])
        return sorted(items, key=lambda p: str(p.get("updated_at") or p.get("created_at") or ""), reverse=True)


def _save_react_projects(owner, items):
    with REACT_PROJECTS_LOCK:
        write_json(_react_projects_file(owner), items)


def output_belongs_to(filename, owner):
    if not owner:
        return False
    name = Path(filename).name
    if read_json(OUTPUT_OWNER_FILE, {}).get(name) == owner:
        return True
    # Images produced by the standard Feyman Engine generation flow are recorded
    # in the generation job before all callers need them (for example, when
    # regenerating a Short clip from a newly generated image).
    return any(
        job.get("owner") == owner
        and job.get("status") == "completed"
        and name in {Path(str(output)).name for output in job.get("output_files", [])}
        for job in read_json(JOB_FILE, [])
    )


def register_upload(path, owner):
    """Record ownership for a file accepted through this authenticated app."""
    try:
        resolved = Path(str(path)).resolve(strict=True)
        upload_root = (ENGINE_APP_DIR / "uploads").resolve()
    except (OSError, RuntimeError):
        raise ValueError("Feyman Engine devolvió una ruta de carga no válida.")
    if not resolved.is_file() or not resolved.is_relative_to(upload_root):
        raise ValueError("Feyman Engine guardó la carga fuera del directorio autorizado.")
    with UPLOAD_OWNER_LOCK:
        owners = read_json(UPLOAD_OWNER_FILE, {})
        owners[str(resolved)] = str(owner or "")
        write_json(UPLOAD_OWNER_FILE, owners)
    return str(resolved)


def upload_belongs_to(path, owner):
    """Require that a private upload was recorded for the current user."""
    if not owner:
        return False
    try:
        resolved = Path(str(path)).resolve(strict=True)
        upload_root = (ENGINE_APP_DIR / "uploads").resolve()
    except (OSError, RuntimeError):
        return False
    if not resolved.is_file() or not resolved.is_relative_to(upload_root):
        return False
    return read_json(UPLOAD_OWNER_FILE, {}).get(str(resolved)) == str(owner)


def _assign_legacy_data():
    for path, items_key in ((JOB_FILE, None), (CANVAS_FILE, None), (VIDEO_JOB_FILE, None)):
        records = read_json(path, [])
        changed = False
        for record in records:
            if not record.get("owner"):
                record["owner"] = "default"
                record.setdefault("gpu_id", 0)
                changed = True
        if changed:
            write_json(path, records)
    output_owners = read_json(OUTPUT_OWNER_FILE, {})
    for path, items in ((JOB_FILE, read_json(JOB_FILE, [])), (VIDEO_JOB_FILE, read_json(VIDEO_JOB_FILE, []))):
        for item in items:
            if item.get("owner") == "default":
                candidates = [*(item.get("output_files") or [])]
                if item.get("output_path"):
                    candidates.append(item["output_path"])
                output_url = str(item.get("output_url") or "")
                if output_url.startswith("/api/outputs/"):
                    candidates.append(output_url.rsplit("/", 1)[-1])
                for candidate in candidates:
                    name = Path(candidate).name
                    if name:
                        output_owners.setdefault(name, "default")
    write_json(OUTPUT_OWNER_FILE, output_owners)



def engine_url():
    return GPU_ENGINE_URLS.get(ACTIVE_GPU.get(), ENGINE_URL)


def spawn_user_task(target, *args, daemon=True):
    context = contextvars.copy_context()
    threading.Thread(target=lambda: context.run(target, *args), daemon=daemon).start()


def _cookie_session(handler):
    token = next((part.strip().split("=", 1)[1] for part in handler.headers.get("Cookie", "").split(";") if part.strip().startswith(SESSION_COOKIE + "=")), "")
    if not token:
        return None
    with SESSION_LOCK:
        session = SESSIONS.get(token)
        if session and session["expires"] > time.time():
            handler._refresh_session_cookie = token
            return token, dict(session)
        if session:
            SESSIONS.pop(token, None)
    handler._refresh_session_cookie = None
    return None


def _active_gpu_ids():
    configured = [int(value.strip()) for value in os.getenv("FEYMAN_GPU_IDS", "0").split(",") if value.strip().isdigit()]
    return configured[:len(GPU_ENGINE_URLS)]


def _query_physical_gpus():
    """Return physical NVIDIA GPUs keyed by PCI index using nvidia-smi."""
    info = {}
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=index,name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3,
        )
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 5:
                continue
            try:
                idx = int(parts[0])
                used_mb = float(parts[2])
                total_mb = float(parts[3])
                util = int(round(float(parts[4])))
            except ValueError:
                continue
            info[idx] = {
                "id": idx,
                "name": parts[1],
                "vram_used_gb": round(used_mb / 1024.0, 2),
                "vram_total_gb": round(total_mb / 1024.0, 2),
                "utilization": util,
            }
    except Exception:
        pass
    return info


def _list_gpu_inventory():
    """List all detected GPUs with live engine queue load and availability."""
    phys = _query_physical_gpus()
    active_ids = _active_gpu_ids() or [0]
    all_ids = sorted(set(phys.keys()) | set(active_ids))
    local_inflight = {}
    try:
        for jb in read_json(JOB_FILE, [])[:40]:
            if str(jb.get("status") or "").lower() in {"queued", "running"}:
                gid = int(jb.get("gpu_id", 0) or 0)
                local_inflight[gid] = local_inflight.get(gid, 0) + 1
    except Exception:
        pass
    gpus = []
    for gid in all_ids:
        meta = phys.get(gid, {"id": gid, "name": f"GPU {gid + 1}", "vram_used_gb": 0.0, "vram_total_gb": 0.0, "utilization": 0})
        available = gid in GPU_ENGINE_URLS and gid in active_ids
        st_running = 0
        st_queued = 0
        if available:
            station_url = GPU_ENGINE_URLS[gid]
            try:
                with urlopen(Request(f"{station_url}/api/v1/system-stats"), timeout=1.5) as resp:
                    station_stats = json.loads(resp.read().decode("utf-8"))
                station_gpu = station_stats.get("gpu") if isinstance(station_stats, dict) else None
                if isinstance(station_gpu, dict) and gid not in phys:
                    meta = {
                        "id": gid,
                        "name": str(station_gpu.get("name") or meta["name"]),
                        "vram_used_gb": float(station_gpu.get("vram_used_gb") or 0),
                        "vram_total_gb": float(station_gpu.get("vram_total_gb") or 0),
                        "utilization": int(station_gpu.get("utilization") or 0),
                    }
                if isinstance(station_gpu, dict) and station_gpu.get("available") is False:
                    available = False
            except Exception:
                available = False
            try:
                req = Request(f"{station_url}/api/v1/jobs")
                with urlopen(req, timeout=1.5) as resp:
                    jobs = json.loads(resp.read().decode("utf-8")).get("jobs", [])
                for jb in jobs:
                    jst = str(jb.get("status") or "").lower()
                    if jst == "running":
                        st_running += 1
                    elif jst in {"queued", "pending"}:
                        st_queued += 1
            except Exception:
                pass
        in_flight = max(st_running + st_queued, local_inflight.get(gid, 0))
        short_name = re.sub(r"^NVIDIA\s+(GeForce\s+)?", "", str(meta["name"])).strip() or f"GPU {gid + 1}"
        gpus.append({
            "id": gid,
            "label": f"GPU {gid + 1} · {short_name}",
            "name": meta["name"],
            "vram_used_gb": meta["vram_used_gb"],
            "vram_total_gb": meta["vram_total_gb"],
            "utilization": meta["utilization"],
            "running": st_running,
            "queued": st_queued,
            "in_flight": in_flight,
            "busy": in_flight > 0,
            "available": available,
        })
    return gpus


def _pick_best_gpu(requested_gpu=None):
    """Resolve explicit GPU id or pick the least-busy/idle active GPU when 'auto'."""
    active_ids = _active_gpu_ids() or [0]
    if requested_gpu is not None:
        raw = str(requested_gpu).strip().lower()
        if raw and raw != "auto":
            try:
                gid = int(raw)
                if gid in active_ids and gid in GPU_ENGINE_URLS:
                    return gid
            except ValueError:
                pass
    if len(active_ids) == 1:
        return active_ids[0]
    inventory = [g for g in _list_gpu_inventory() if g.get("available")]
    if not inventory:
        return active_ids[0]
    def _score(g):
        vram_ratio = (g["vram_used_gb"] / g["vram_total_gb"]) if g.get("vram_total_gb") else 0.0
        return (g["in_flight"], round(vram_ratio, 3), g["utilization"], g["id"])
    best = min(inventory, key=_score)
    return int(best["id"])


def _session_user(handler):
    found = _cookie_session(handler)
    if not found:
        return None
    token, session = found
    ACTIVE_GPU.set(session["gpu_id"])
    ACTIVE_USER.set(session["username"])
    with SESSION_LOCK:
        if token in SESSIONS:
            SESSIONS[token]["expires"] = time.time() + SESSION_TTL
    return {"token": token, **session}
DATA_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)
MODEL_FILE = DATA_DIR / "models.json"
JOB_FILE = DATA_DIR / "generations.json"
CANVAS_FILE = DATA_DIR / "canvas.json"
LOCK = threading.Lock()
RETAKE_LOCKS = {}
RETAKE_LOCKS_LOCK = threading.Lock()
NARRATION_OPS = {}
NARRATION_LOCK = threading.Lock()
VIDEO_OPS = {}
VIDEO_LOCK = threading.Lock()
VIDEO_JOB_FILE = DATA_DIR / "short_video_jobs.json"
VIDEO_ACTIVE = set()
VIDEO_JOB_TASKS = {}
VIDEO_JOB_TASKS_LOCK = threading.Lock()
OUTPUT_OWNER_FILE = DATA_DIR / "output_owners.json"
OUTPUT_OWNER_LOCK = threading.Lock()
UPLOAD_OWNER_FILE = DATA_DIR / "upload_owners.json"
UPLOAD_OWNER_LOCK = threading.Lock()
VOICE_PROFILES_FILE = DATA_DIR / "audio_profiles.json"
VOICE_JOBS_FILE = DATA_DIR / "audio_voice_jobs.json"
VOICE_TRANSCRIPTIONS_FILE = DATA_DIR / "audio_voice_transcriptions.json"
VOICE_PROCESSES = {}
VOICE_CANCEL_REQUESTS = set()
MUSIC_MODEL_ID = "ace_step_v1_5_turbo_lm_0_6b"
MUSIC_JOBS_FILE = DATA_DIR / "audio_music_jobs.json"
MUSIC_JOBS = {}
MUSIC_JOB_LOCK = threading.Lock()
SFX_JOBS_FILE = DATA_DIR / "audio_sfx_jobs.json"
SFX_JOBS = {}
SFX_JOB_LOCK = threading.Lock()
REVOICE_JOBS_FILE = DATA_DIR / "audio_revoice_jobs.json"
REVOICE_JOBS = {}
REVOICE_JOB_LOCK = threading.Lock()
SFX_MODEL_DIR = Path(os.getenv("FEYMANFIELD_SFX_MODEL_DIR", str(MODELS_DIR))).expanduser()
ENGINE_LORAS_DIR = Path(os.getenv(
    "FEYMAN_ENGINE_LORAS_DIR",
    str(get_setting("paths", "loras_dir", str(ENGINE_APP_DIR / "loras"))),
)).expanduser()
SFX_REQUIRED_BYTES = 14 * 1024**3
VOICE_REFERENCE_ROOT = DATA_DIR / "audio_references"
VOICE_JOB_LOCK = threading.Lock()
VOICE_PROFILE_LOCK = threading.Lock()
VOICE_TRANSCRIPTION_LOCK = threading.Lock()
VOICE_JOBS = {}
VOICE_TRANSCRIPTIONS = {}
# All model weights, including OmniVoice, live in Feyman Engine's shared checkpoint
# pool.  Keep an override for controlled deployments, but make the shared
# storage location the default so a launcher restart cannot silently switch
# back to the checkout-local models directory.
OMNIVOICE_MODEL_DIR = Path(
    os.getenv(
        "FEYMAN_OMNIVOICE_MODEL_DIR",
        str(get_setting("paths", "omnivoice_model_dir", str(ENGINE_APP_DIR / "ckpts" / "omnivoice"))),
    )
).expanduser()
OMNIVOICE_RUNTIME_DIR = DATA_DIR / "omnivoice_runtime"
OMNIVOICE_SETUP_FILE = DATA_DIR / "omnivoice_setup.json"
OMNIVOICE_SETUP_LOCK = threading.Lock()
OMNIVOICE_SETUP = {"status": "not-installed", "progress": 0, "message": "OmniVoice todavía no está instalado."}
OMNIVOICE_INSTALL_ACTIVE = False

STORYBOARD_STYLES = {
    "realistic": ("Realista", "fotografía cinematográfica fotorrealista de acción real, proporciones humanas naturales y óptica de cámara real"),
    "3d-animation": ("Animación 3D", "aspecto de largometraje animado en CGI 3D estilizado, personajes y entornos claramente generados por computadora, formas con volumen, rostros expresivos y estilizados, iluminación cinematográfica 3D, renderizado no fotorrealista"),
    "2d-animation": ("Animación 2D", "ilustración dibujada a mano para largometraje animado 2D, contornos de tinta limpios, colores con sombreado por celdas, fondos ilustrados, formas planas 2D, sin renderizado 3D"),
    "charcoal": ("Carboncillo", "estilo de dibujo e ilustración con textura de carboncillo"),
    "claymation": ("Animación con plastilina", "estilo artesanal de animación cuadro por cuadro con figuras de plastilina"),
    "concept-sketch": ("Boceto conceptual", "estilo de ilustración de boceto conceptual"),
}


def storyboard_style_contract(style_id, custom_style=""):
    """Resolve the selected StoryBoard look to one immutable prompt directive."""
    style_id = str(style_id or "realistic").strip().lower()
    if style_id == "custom":
        custom_style = " ".join(str(custom_style or "").split())[:160]
        if not custom_style:
            raise ValueError("Describe el estilo personalizado antes de continuar.")
        name, description = "Personalizado", custom_style
    elif style_id in STORYBOARD_STYLES:
        name, description = STORYBOARD_STYLES[style_id]
    else:
        raise ValueError("El estilo de StoryBoard no es válido.")
    directive = (
        f"CANDADO DE ESTILO VISUAL — MEDIO OBLIGATORIO: {description}. Mantén exactamente este medio y estilo visual "
        "en toda la historia, cada personaje y ubicación, cada fotograma del storyboard, cada instrucción de imagen, "
        "cada instrucción de video y el video final. No cambies de medio ni mezcles estilos visuales."
    )
    return {"id": style_id, "name": name, "description": description, "directive": directive}


def enforce_storyboard_style(prompt, style):
    """Put the style lock first so image and video models receive it verbatim."""
    text = str(prompt or "").strip()
    directive = str(style.get("directive") or "").strip()
    if not text:
        return directive
    if directive and directive.lower() in text.lower():
        return text
    return f"{directive}\n\n{text}" if directive else text

DEFAULT_MODELS = [
    {"id": "demo-image", "name": "FeymanField Image Demo", "kind": "image", "provider": "demo", "status": "ready", "size": "0 MB", "destination": "models/demo-image", "description": "Generador local de prueba, sin descarga."},
    {"id": "demo-video", "name": "FeymanField Video Demo", "kind": "video", "provider": "demo", "status": "ready", "size": "0 MB", "destination": "models/demo-video", "description": "Crea storyboards y tarjetas de video sin GPU."},
    {"id": "sdxl-local", "name": "Stable Diffusion XL local", "kind": "image", "provider": "diffusers", "status": "not-installed", "size": "~6.5 GB", "destination": "models/sdxl-local", "description": "Destino para un checkpoint Diffusers/SDXL elegido por el usuario."},
    {"id": "ltx-video-local", "name": "LTX Video local", "kind": "video", "provider": "comfyui", "status": "not-installed", "size": "variable", "destination": "models/ltx-video-local", "description": "Destino para workflows y pesos LTX conectados a ComfyUI."},
]


def _real_engine_request(path, method="GET", payload=None, timeout=10):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(f"{engine_url()}{path}", data=body, method=method,
                     headers={"Content-Type": "application/json"} if body else {})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _parse_h3_dwd_payload_dims(payload: dict) -> tuple[int, int]:
    res_raw = str(payload.get("resolution") or "").strip().lower()
    m = re.match(r"^(\d+)\s*[x×]\s*(\d+)$", res_raw)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
        # Clamp within H3 safe bounds and align to 32px
        w = max(256, min(1280, round(w / 32) * 32))
        h = max(256, min(1280, round(h / 32) * 32))
        return w, h
    return _h3_dwd_dimensions(res_raw or "720p", "16:9")


def _parse_h3_dwd_payload_duration(payload: dict) -> float:
    vl = payload.get("video_length")
    if isinstance(vl, (int, float)) and vl > 0:
        return max(5.0, min(15.0, float(vl) / 24.0))
    ds = payload.get("duration_seconds")
    if isinstance(ds, (int, float)) and ds > 0:
        return max(5.0, min(15.0, float(ds)))
    return 5.0


def _prepare_h3_dwd_face_lock_refs(
    *,
    job_stub: dict,
    work_dir: Path,
    first_frame: str = "",
    face_ref: str = "",
    explicit_refs: list | None = None,
    face_lock: bool = True,
    force_fallback: bool = False,
) -> tuple[str, Path | None, str]:
    """Standardize first frame & auto-cropped face to >=1080p via RTX SR (Flow HD technique).

    Returns `(resolved_first_frame, refs_json_path_or_none, status_note)`.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    # 1) If caller already passed full Ref2VA references (e.g. Flow HD or Podcast Studio), honor them directly.
    if explicit_refs and isinstance(explicit_refs, list):
        valid_refs = [r for r in explicit_refs if isinstance(r, dict) and r.get("path") and Path(str(r["path"])).is_file()]
        if valid_refs:
            refs_json = work_dir / "h3_refs.json"
            refs_json.write_text(json.dumps(valid_refs, ensure_ascii=False), encoding="utf-8")
            return first_frame, refs_json, f"{len(valid_refs)} ref(s) HD"

    if not face_lock:
        return first_frame, None, ""

    rtx_fn = lambda p, sc, jb, media_type="image": _apply_nvidia_rtx_vsr(p, sc, jb, media_type=media_type)
    resolved_first = first_frame
    if first_frame and Path(first_frame).is_file():
        try:
            start_hd, _ = ensure_hd_1080_image(Path(first_frame), work_dir, "start1080", rtx_fn, job_stub)
            resolved_first = str(start_hd)
        except Exception:
            resolved_first = first_frame

    face_source = face_ref if (face_ref and Path(face_ref).is_file()) else resolved_first
    if not face_source or not Path(face_source).is_file():
        return resolved_first, None, ""

    try:
        face_hd, face_meta = extract_face_hd_1080_if_detected(
            Path(face_source),
            work_dir,
            rtx_fn,
            job_stub,
            force_fallback=bool(force_fallback or (face_ref and Path(face_ref).is_file())),
        )
    except Exception:
        face_hd, face_meta = None, None

    if face_hd is None or not face_hd.is_file():
        return resolved_first, None, ""

    refs = [
        {
            "type": "image",
            "name": "Rostro HD 1080p",
            "path": str(face_hd),
            "image_intent": "identity",
        }
    ]
    refs_json = work_dir / "h3_refs.json"
    refs_json.write_text(json.dumps(refs, ensure_ascii=False), encoding="utf-8")
    det = (face_meta or {}).get("detected_by", "face")
    return resolved_first, refs_json, f"Rostro HD 1080p ({det})"


def _run_h3_dwd_window_sequence(**kwargs):
    return run_h3_dwd_window_sequence(
        worker_python=FEYMAN_ENGINE_PYTHON,
        worker_script=MINIMAX_H3_DWD_WORKER,
        engine_app_dir=ENGINE_APP_DIR,
        shared_ckpts=MINIMAX_H3_DWD_CKPTS,
        **kwargs,
    )

def _spawn_virtual_h3_dwd_job(payload: dict) -> dict:
    """Run MiniMax H3 DWD (0% Video VAE) behind the Feyman Engine /api/v1/generate contract.

    Every studio and workflow (Shorts, Multi-Shorts, Long Videos, Crear, Flow HD,
    Podcast Studio, Influencer Studio, Film Storyboard, AI Courses, Novel Studio)
    can select `minimax_h3_dwd` seamlessly with zero duplicated runner logic.
    """
    job_id = f"h3dwd_{uuid.uuid4().hex[:16]}"
    gpu_id = int(ACTIVE_GPU.get() or 0)
    width, height = _parse_h3_dwd_payload_dims(payload)
    duration = _parse_h3_dwd_payload_duration(payload)
    try:
        steps = max(2, min(12, int(payload.get("num_inference_steps") or 4)))
    except (TypeError, ValueError):
        steps = 4
    raw_seed = payload.get("seed")
    seed = None
    if raw_seed not in (None, "", -1, "-1"):
        try:
            seed = int(raw_seed)
        except (TypeError, ValueError):
            seed = None
    first_frame = str(payload.get("image_start") or "").strip()
    if not first_frame:
        refs = payload.get("image_refs") or []
        if isinstance(refs, list) and refs:
            first_frame = str(refs[0] or "").strip()
    last_frame = str(payload.get("image_end") or "").strip()
    explicit_h3_refs = payload.get("minimax_h3_references") if isinstance(payload.get("minimax_h3_references"), list) else None
    face_lock_enabled = bool(payload.get("h3_dwd_face_lock", True))
    prompt = str(payload.get("prompt") or "").strip()

    state = {
        "job_id": job_id,
        "status": "queued",
        "progress": 0,
        "phase": "queued",
        "step": 0,
        "total_steps": steps,
        "message": "Iniciando MiniMax H3…",
        "output_files": [],
        "error": "",
        "cancel_requested": False,
        "created_at": time.time(),
    }
    with H3_DWD_VIRTUAL_LOCK:
        H3_DWD_VIRTUAL_JOBS[job_id] = state
        # Keep map bounded to recent 60 virtual jobs
        if len(H3_DWD_VIRTUAL_JOBS) > 60:
            oldest = sorted(H3_DWD_VIRTUAL_JOBS.items(), key=lambda kv: kv[1].get("created_at", 0))[:20]
            for old_id, old_st in oldest:
                if old_st.get("status") in {"completed", "failed", "cancelled"}:
                    H3_DWD_VIRTUAL_JOBS.pop(old_id, None)

    def _update_v(**kw):
        with H3_DWD_VIRTUAL_LOCK:
            cur = H3_DWD_VIRTUAL_JOBS.get(job_id)
            if cur is not None:
                cur.update(kw)

    def _worker():
        out_name = f"{job_id}.mp4"
        out_path = (ENGINE_APP_DIR / "outputs" / out_name).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        proc = None
        gpu_tok = ACTIVE_GPU.set(gpu_id)
        try:
            with H3_DWD_LOCK:
                with H3_DWD_VIRTUAL_LOCK:
                    if H3_DWD_VIRTUAL_JOBS.get(job_id, {}).get("cancel_requested"):
                        raise RuntimeError("Generación cancelada por el usuario.")
                _update_v(status="running", progress=2, phase="loading", message="Cargando modelo MiniMax H3…")
                for attempt in range(4):
                    try:
                        _real_engine_request("/api/v1/system/release-model", method="POST", timeout=30)
                        break
                    except HTTPError as he:
                        if he.code == 409 and attempt < 3:
                            time.sleep(2)
                            continue
                        break
                    except Exception:
                        break

                env = os.environ.copy()
                wrapper_dir = ENGINE_APP_DIR / "ffmpeg_wrappers"
                env["PATH"] = f"{wrapper_dir}{os.pathsep}{env.get('PATH', '')}"
                env["FFMPEG_BINARY"] = str(wrapper_dir / "ffmpeg")
                env["FFPROBE_BINARY"] = str(wrapper_dir / "ffprobe")
                env["CUDA_VISIBLE_DEVICES"] = str(gpu_id)
                env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
                env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
                env["PYTHONUNBUFFERED"] = "1"

                face_work_dir = Path(tempfile.mkdtemp(prefix=f"h3dwd_v_{job_id}_"))
                try:
                    resolved_first, refs_json_path, face_note = _prepare_h3_dwd_face_lock_refs(
                        job_stub={"id": job_id, "gpu_id": gpu_id},
                        work_dir=face_work_dir,
                        first_frame=first_frame,
                        explicit_refs=explicit_h3_refs,
                        face_lock=face_lock_enabled,
                        force_fallback=False,
                    )
                    if face_note:
                        _update_v(status="running", progress=4, phase="loading", message="Estandarizando rostro HD…")
                    def _window_progress(index, count, pct, message):
                        overall = min(98, 3 + int(92 * (index + max(0, min(100, pct)) / 100) / max(1, count)))
                        _update_v(status="running", progress=overall, phase="window",
                                  window=index + 1, total_windows=count, message=message)

                    def _is_virtual_cancelled():
                        with H3_DWD_VIRTUAL_LOCK:
                            return bool(H3_DWD_VIRTUAL_JOBS.get(job_id, {}).get("cancel_requested"))

                    def _track_virtual_proc(active_proc):
                        with H3_DWD_VIRTUAL_LOCK:
                            if active_proc is None:
                                H3_DWD_VIRTUAL_PROCS.pop(job_id, None)
                            else:
                                H3_DWD_VIRTUAL_PROCS[job_id] = active_proc

                    _run_h3_dwd_window_sequence(
                        job_id=job_id, gpu_id=gpu_id, prompt=prompt, output_path=out_path,
                        width=width, height=height, duration=duration, steps=steps, seed=seed,
                        color_calibration=True,
                        first_frame=resolved_first, last_frame=last_frame,
                        refs_json_path=refs_json_path, env=env,
                        is_cancelled=_is_virtual_cancelled, on_progress=_window_progress,
                        on_process=_track_virtual_proc,
                    )
                finally:
                    shutil.rmtree(face_work_dir, ignore_errors=True)
                with H3_DWD_VIRTUAL_LOCK:
                    cancelled = bool(H3_DWD_VIRTUAL_JOBS.get(job_id, {}).get("cancel_requested"))
                if cancelled:
                    out_path.unlink(missing_ok=True)
                    _update_v(status="cancelled", progress=0, phase="cancelled", message="Cancelado por solicitud del usuario.", error="")
                    return
                if not out_path.is_file():
                    raise RuntimeError("MiniMax H3 DWD terminó sin ensamblar la salida.")
                _update_v(
                    status="completed",
                    progress=100,
                    phase="completed",
                    message=f"Video listo · {max(1, int(math.ceil(duration / 5.0)))} ventana(s) H3 de 5 s",
                    total_windows=max(1, int(math.ceil(duration / 5.0))),
                    output_files=[out_name],
                    error="",
                )
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            err_s = str(exc)
            is_cancel = "cancelad" in err_s.lower()
            _update_v(
                status="cancelled" if is_cancel else "failed",
                progress=0,
                phase="cancelled" if is_cancel else "failed",
                message="Cancelado." if is_cancel else f"Error MiniMax H3 DWD: {err_s}",
                error="" if is_cancel else err_s,
            )
        finally:
            with H3_DWD_VIRTUAL_LOCK:
                H3_DWD_VIRTUAL_PROCS.pop(job_id, None)
            ACTIVE_GPU.reset(gpu_tok)

    threading.Thread(target=_worker, name=f"h3dwd-{job_id}", daemon=True).start()
    return {"job_id": job_id, "status": "queued"}


def engine_request(path, method="GET", payload=None, timeout=10):
    if method == "POST" and path == "/api/v1/generate":
        with contextlib.suppress(Exception):
            QWEN3_VL_MANAGER.unload()
    # Virtual engine shim for `minimax_h3_dwd` so every video studio & workflow works natively.
    if method == "POST" and path == "/api/v1/generate" and isinstance(payload, dict) and str(payload.get("model_type") or "") == "minimax_h3_dwd":
        return _spawn_virtual_h3_dwd_job(payload)
    if path.startswith("/api/v1/status/h3dwd_"):
        jid = path[len("/api/v1/status/"):].strip("/")
        with H3_DWD_VIRTUAL_LOCK:
            st = H3_DWD_VIRTUAL_JOBS.get(jid)
            if st is not None:
                return dict(st)
        return {"job_id": jid, "status": "failed", "error": "Trabajo MiniMax H3 DWD no encontrado."}
    if method == "POST" and path.startswith("/api/v1/cancel/h3dwd_"):
        jid = path[len("/api/v1/cancel/"):].strip("/")
        with H3_DWD_VIRTUAL_LOCK:
            if jid in H3_DWD_VIRTUAL_JOBS:
                H3_DWD_VIRTUAL_JOBS[jid]["cancel_requested"] = True
            proc = H3_DWD_VIRTUAL_PROCS.get(jid)
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
        return {"ok": True, "job_id": jid}
    if path == "/api/v1/loras/minimax_h3_dwd":
        return {"loras": []}
    if path == "/api/v1/model-options/minimax_h3_dwd":
        return {"defaults": {"num_inference_steps": 4}, "ltx25_video_vae_choices": []}
    return _real_engine_request(path, method=method, payload=payload, timeout=timeout)


def _upstream_error_detail(exc):
    """Keep Feyman Engine's HTTP validation detail visible in the generation history."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
        body = json.loads(raw)
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, str) and detail.strip():
            return detail.strip()
        if isinstance(detail, list):
            return "; ".join(
                str(item.get("msg") or item) if isinstance(item, dict) else str(item)
                for item in detail
            )
    except Exception:
        pass
    return str(exc)


KDP_BOOKS = KdpBookManager(DATA_DIR, engine_url, engine_request)
H3_IDENTITIES = H3IdentityStore(DATA_DIR, ENGINE_LORAS_DIR, ENGINE_APP_DIR / "uploads")
AI_COURSES = AiCourseManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_url_fn=engine_url,
    engine_request_fn=engine_request,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    measure_voice_pace_fn=lambda p: _measure_voice_reference_pace(p),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
)
INFLUENCER_STUDIO = InfluencerStudioManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_url_fn=engine_url,
    engine_request_fn=engine_request,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
    engine_urls_fn=lambda: [GPU_ENGINE_URLS[k] for k in sorted(GPU_ENGINE_URLS)],
)
NOVEL_STUDIO = NovelStudioManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
)
AUDIOBOOK_STUDIO = AudiobookStudioManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
)
PODCAST_STUDIO = PodcastStudioManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_url_fn=engine_url,
    engine_request_fn=engine_request,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
    engine_urls_fn=lambda: list(GPU_ENGINE_URLS.values()),
    engine_gpu_ids_fn=lambda: sorted(GPU_ENGINE_URLS),
    rtx_vsr_fn=lambda *a, **kw: _apply_nvidia_rtx_vsr(*a, **kw),
    models_dir=MODELS_DIR,
)
def _record_docu_history(record: dict) -> None:
    with LOCK:
        jobs = read_json(JOB_FILE, [])
        jobs = [j for j in jobs if j.get("id") != record.get("id")]
        jobs.insert(0, record)
        write_json(JOB_FILE, jobs)


DOCU_STUDIO = DocuStudioManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_url_fn=engine_url,
    engine_request_fn=engine_request,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    register_output_fn=lambda path, owner=None: register_output(path, owner),
    record_history_fn=_record_docu_history,
)
FILM_STORYBOARD_PRO = FilmStoryboardProManager(
    root_dir=ROOT,
    data_dir=DATA_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    voice_profiles_fn=lambda owner: _voice_profiles(owner),
    resolve_voice_source_fn=lambda owner, **kw: _resolve_owned_voice_source(owner, **kw),
    omnivoice_runtime_dir=OMNIVOICE_RUNTIME_DIR,
    omnivoice_model_dir=OMNIVOICE_MODEL_DIR,
    read_jobs_fn=lambda: read_json(JOB_FILE, []),
    find_engine_output_fn=lambda files: _find_engine_output(files),
    register_output_fn=lambda path: register_output(path),
    active_gpu_fn=lambda: ACTIVE_GPU.get(),
)
SFX_STUDIO = SfxStudioManager(
    data_dir=DATA_DIR,
    engine_app_dir=ENGINE_APP_DIR,
    register_output_fn=lambda path: register_output(path),
)


def prompt_edit_lora_ready(model_type):
    """Check the exact LTX-2.3 Edit Anything adapter before charging."""
    try:
        installed = engine_request(f"/api/v1/loras/{quote(str(model_type))}", timeout=10).get("loras", [])
    except Exception:
        return False
    return PROMPT_EDIT_LORA_FILENAME in installed


def release_engine_model():
    try:
        QWEN3_VL_MANAGER.unload()
    except Exception:
        pass
    for attempt in range(4):
        try:
            return engine_request("/api/v1/system/release-model", method="POST", timeout=30)
        except HTTPError as exc:
            # Feyman Engine may briefly report that the generation worker is still
            # finishing its queue bookkeeping. Retry instead of silently
            # leaving the model resident in VRAM/RAM.
            if exc.code == 409 and attempt < 3:
                time.sleep(2)
                continue
            return None
        except Exception:
            return None
    return None


def engine_image_models():
    """Return image-capable Feyman Engine models without duplicating their weights."""
    try:
        catalog = engine_request("/api/v1/models", timeout=5).get("models", [])
    except Exception:
        return []
    models = []
    for item in catalog:
        model_id = str(item.get("model_type") or "")
        haystack = f"{model_id} {item.get('name', '')} {item.get('family', '')}".lower()
        if not model_id or item.get("family") == "tts":
            continue
        if not any(term in haystack for term in ("flux", "qwen_image", "z_image", "sdxl", "stable diffusion", "hidream", "moss_image", "krea", "image")):
            continue
        custom_krea_path = MODELS_DIR / "gonzaLomoKrea2_v40_fp8.safetensors"
        custom_krea = model_id == "krea2_turbo" and custom_krea_path.is_file()
        custom_krea_edit = model_id == "krea2_turbo_edit" and custom_krea_path.is_file()
        models.append({
            "id": f"maestro:{model_id}",
            "maestro_model_type": model_id,
            "name": (
                "Gonza Lomo Krea 2 v4.0 · FP8"
                if custom_krea else (
                    "Gonza Lomo Krea 2 v4.0 · FP8 (Image2Image)"
                    if custom_krea_edit else item.get("name", model_id)
                )
            ),
            "kind": "image",
            "provider": "maestro",
            "status": "ready" if item.get("is_downloaded") else "not-installed",
            "size": "gestionado por Feyman Engine",
            "destination": "carpeta compartida de Feyman Engine",
            "description": (
                "Checkpoint local gonzaLomoKrea2_v40_fp8.safetensors · 12.8 GB"
                if custom_krea else (
                    "Checkpoint local gonzaLomoKrea2_v40_fp8.safetensors + Identity Edit v1.2 (imagen de referencia)"
                    if custom_krea_edit else item.get("description", "Modelo de imagen compartido con Feyman Engine.")
                )
            ),
            "supports_image_edit": bool(item.get("supports_image_edit") or model_id.startswith("qwen_image_21")),
            "supports_image_inpaint": bool(item.get("supports_image_inpaint")),
            "supports_image_outpaint": bool(item.get("supports_image_outpaint")),
            "supports_ref_images": bool(item.get("supports_ref_images") or model_id.startswith("qwen_image_21")),
        })
    return models


def engine_video_models():
    try:
        catalog = engine_request("/api/v1/models", timeout=5).get("models", [])
    except Exception:
        return []
    models = []
    for item in catalog:
        model_id = str(item.get("model_type") or "")
        family = str(item.get("family") or "").lower()
        if not model_id or item.get("family") == "tts":
            continue
        if not (item.get("is_t2v") or item.get("is_i2v") or family in {"wan", "wan2_2", "ltxv", "ltx25", "ltx2", "minimax_h3", "kandinsky5", "longcat"}):
            continue
        if "image" in model_id.lower() and not item.get("is_i2v"):
            continue
        models.append({
            "id": f"maestro:{model_id}", "maestro_model_type": model_id,
            "name": item.get("name", model_id), "kind": "video", "provider": "maestro",
            "status": "ready" if item.get("is_downloaded") else "not-installed",
            "size": "gestionado por Feyman Engine", "destination": "carpeta compartida de Feyman Engine",
            "description": item.get("description", "Modelo de video compartido con Feyman Engine."),
            # This workflow supplies an existing soundtrack as a guide. Some
            # joint audio/video models accept audio only as a reference rather
            # than as a guide. H3 Fused Frames is an explicit exception to its
            # stale director.audio_input_mode metadata: a completed local run
            # confirms its image_start + audio_guide path works. LTX exposes
            # its start-frame path through the LTX family rather than is_i2v.
            "supports_audio_image2video": (
                bool(item.get("supports_audio_input"))
                and (bool(item.get("is_i2v")) or bool(item.get("supports_ref_images"))
                     or family in {"ltxv", "ltx25", "ltx2"})
                and (
                    str((item.get("director") or {}).get("audio_input_mode") or "")
                    == "generic_audio_guide"
                    or model_id.startswith("minimax_h3")
                )
            ),
            "supports_start_frame": bool(item.get("is_i2v")) or model_id.startswith(("ltx2_", "ltxv_")),
            "supports_end_frame": bool(item.get("supports_end_frame")),
            "supports_audio_input": bool(item.get("supports_audio_input")),
            "supports_ref_images": bool(item.get("supports_ref_images")),
            "omni_reference": bool(item.get("omni_reference")),
        })
    models.sort(key=lambda m: (0 if m.get("maestro_model_type") == "ltx2_22B_10eros_ltx" else 1))
    return models


def engine_audio_models():
    """Expose Feyman Engine's audio/TTS catalog using its live readiness flags."""
    try:
        catalog = engine_request("/api/v1/models", timeout=5).get("models", [])
    except Exception:
        return []
    models = []
    for item in catalog:
        model_type = str(item.get("model_type") or "")
        if not model_type or str(item.get("family") or "").lower() != "tts":
            continue
        models.append({
            "id": f"maestro:{model_type}",
            "maestro_model_type": model_type,
            "name": item.get("name", model_type),
            "kind": "audio",
            "provider": "maestro",
            "status": "ready" if item.get("is_downloaded") else "not-installed",
            "size": "gestionado por Feyman Engine",
            "destination": "carpeta compartida de Feyman Engine",
            "description": item.get("description", "Modelo de audio gestionado por Feyman Engine."),
        })
    return models


def music_model_status():
    try:
        catalog = engine_request("/api/v1/models", timeout=10).get("models", [])
        model = next((item for item in catalog if item.get("model_type") == MUSIC_MODEL_ID), None)
        downloads = engine_request("/api/v1/models/downloads/status", timeout=10).get("downloads", {})
    except Exception as exc:
        return {"model_id": MUSIC_MODEL_ID, "status": "unavailable", "message": f"El motor local no está disponible: {exc}"}
    download = downloads.get(MUSIC_MODEL_ID, {})
    status = "ready" if model and model.get("is_downloaded") else download.get("status") or "not-installed"
    if status in {"queued", "installing"}:
        status = "downloading"
    return {
        "model_id": MUSIC_MODEL_ID,
        "name": (model or {}).get("name", "ACE-Step 1.5 Turbo · LM 0.6B"),
        "status": status,
        "error": download.get("error") or "",
        "message": "Modelo listo para generar." if status == "ready" else "Descarga el modelo de música para habilitar la generación." if status == "not-installed" else "Modelo de música en preparación.",
    }


SFX_MODEL_FILES = (
    "mmaudio/mmaudio_large_44k_v2.pth",
    "mmaudio/v1-44.pth",
    "mmaudio/synchformer_state_dict.pth",
    "DFN5B-CLIP-ViT-H-14-378/open_clip_config.json",
    "DFN5B-CLIP-ViT-H-14-378/open_clip_pytorch_model.bin",
    "bigvgan_v2_44khz_128band_512x/config.json",
    "bigvgan_v2_44khz_128band_512x/bigvgan_generator.pt",
)


def sound_effects_model_status():
    missing = [name for name in SFX_MODEL_FILES if not (SFX_MODEL_DIR / name).is_file()]
    try:
        free_bytes = shutil.disk_usage(SFX_MODEL_DIR if SFX_MODEL_DIR.exists() else SFX_MODEL_DIR.parent).free
    except OSError:
        free_bytes = 0
    ready = not missing
    return {
        "status": "ready" if ready else "missing",
        "model_id": "mmaudio_large_44k_v2",
        "name": "MMAudio v2 · 44 kHz",
        "missing_files": missing,
        "required_bytes": SFX_REQUIRED_BYTES,
        "free_bytes": free_bytes,
        "can_download": ready or free_bytes >= SFX_REQUIRED_BYTES,
        "model_dir": str(SFX_MODEL_DIR),
    }


def sfx_job_public(job):
    if not job:
        return None
    return {key: job[key] for key in (
        "id", "owner", "prompt", "negative_prompt", "duration_requested", "video_guided",
        "status", "phase", "progress", "message", "error", "output_url", "video_url",
        "duration_seconds", "credit_cost", "created_at", "completed_at",
    ) if key in job}


VOICE_CLONE_MODEL_IDS = {
    "index_tts2", "qwen3_tts_base", "chatterbox", "kugelaudio_0_open",
    "fish_drama3", "fish_drama3_int4", "fish_drama3_small", "minimax_h3_voice_audio",
}


def omnivoice_ready():
    runtime_python = OMNIVOICE_RUNTIME_DIR / ".venv" / "bin" / "python"
    weights_ready = OMNIVOICE_MODEL_DIR.is_dir() and any(
        (OMNIVOICE_MODEL_DIR / name).is_file()
        for name in ("model.safetensors", "model.safetensors.index.json", "pytorch_model.bin")
    )
    source_ready = (ROOT / "vendor" / "omnivoice" / "omnivoice" / "models" / "omnivoice.py").is_file()
    return bool(runtime_python.is_file() and weights_ready and source_ready)


def audio_clone_models():
    """Native FeymanField clone catalog; never contacts the AudioStudio app."""
    models = [{
        "id": "omnivoice", "name": "OmniVoice · Recomendado", "provider": "feymanfield",
        "status": "ready" if omnivoice_ready() else "not-installed",
        "description": "Clonación local zero-shot en más de 600 idiomas. El modelo se instala la primera vez que lo eliges.",
        "recommended": True, "capability": "voice-clone",
    }]
    for model in engine_audio_models():
        model_type = model.get("maestro_model_type")
        if model_type not in VOICE_CLONE_MODEL_IDS:
            continue
        model["capability"] = "voice-clone"
        model["recommended"] = False
        models.append(model)
    return models


def _voice_profiles(owner):
    return [item for item in read_json(VOICE_PROFILES_FILE, []) if item.get("owner") == owner]


def owned_voice_avatar(owner, profile_id):
    if not re.fullmatch(r"[a-f0-9]{32}", str(profile_id or "")):
        return None
    profile = next((item for item in _voice_profiles(owner) if item.get("id") == profile_id), None)
    if not profile or not profile.get("avatar_name"):
        return None
    owner_root = (VOICE_REFERENCE_ROOT / str(owner) / "avatars").resolve()
    avatar = (owner_root / Path(profile["avatar_name"]).name).resolve()
    return avatar if owner_root in avatar.parents and avatar.is_file() else None


def _save_voice_profile(profile):
    with VOICE_PROFILE_LOCK:
        profiles = read_json(VOICE_PROFILES_FILE, [])
        profiles = [item for item in profiles if item.get("id") != profile["id"]]
        profiles.insert(0, profile)
        write_json(VOICE_PROFILES_FILE, profiles[:1000])


def _update_voice_job(job_id, **changes):
    with VOICE_JOB_LOCK:
        VOICE_JOBS.setdefault(job_id, {}).update(changes)
        jobs = read_json(VOICE_JOBS_FILE, [])
        existing = next((i for i, job in enumerate(jobs) if job.get("id") == job_id), None)
        if existing is None:
            jobs.insert(0, dict(VOICE_JOBS[job_id]))
        else:
            jobs[existing].update(changes)
        write_json(VOICE_JOBS_FILE, jobs[:1000])


def _get_voice_job(job_id, owner):
    with VOICE_JOB_LOCK:
        job = dict(VOICE_JOBS.get(job_id) or next((item for item in read_json(VOICE_JOBS_FILE, []) if item.get("id") == job_id), {}))
    return job if job.get("owner") == owner else None


def _voice_cancelled(job_id):
    with VOICE_JOB_LOCK:
        return job_id in VOICE_CANCEL_REQUESTS


def _update_music_job(job_id, **changes):
    with MUSIC_JOB_LOCK:
        current = dict(MUSIC_JOBS.get(job_id) or {})
        current.update(changes)
        MUSIC_JOBS[job_id] = current
        jobs = read_json(MUSIC_JOBS_FILE, [])
        existing = next((i for i, item in enumerate(jobs) if item.get("id") == job_id), None)
        if existing is None:
            jobs.insert(0, current)
        else:
            jobs[existing].update(changes)
        write_json(MUSIC_JOBS_FILE, jobs[:1000])


def _get_music_job(job_id, owner):
    with MUSIC_JOB_LOCK:
        job = dict(MUSIC_JOBS.get(job_id) or next(
            (item for item in read_json(MUSIC_JOBS_FILE, []) if item.get("id") == job_id), {}
        ))
    return job if job.get("owner") == owner else None


def music_job_public(job):
    if not job:
        return None
    return {key: job[key] for key in (
        "id", "owner", "model_id", "prompt", "lyrics", "instrumental", "duration_requested",
        "status", "phase", "progress", "message", "error", "output_url", "duration_seconds",
        "credit_cost", "created_at", "completed_at",
    ) if key in job}


def _update_sfx_job(job_id, **changes):
    with SFX_JOB_LOCK:
        current = dict(SFX_JOBS.get(job_id) or {})
        current.update(changes)
        SFX_JOBS[job_id] = current
        jobs = read_json(SFX_JOBS_FILE, [])
        existing = next((index for index, item in enumerate(jobs) if item.get("id") == job_id), None)
        if existing is None:
            jobs.insert(0, current)
        else:
            jobs[existing].update(changes)
        write_json(SFX_JOBS_FILE, jobs[:1000])


def _get_sfx_job(job_id, owner):
    with SFX_JOB_LOCK:
        job = dict(SFX_JOBS.get(job_id) or next(
            (item for item in read_json(SFX_JOBS_FILE, []) if item.get("id") == job_id), {}
        ))
    return job if job.get("owner") == owner else None


def _update_revoice_job(job_id, **changes):
    with REVOICE_JOB_LOCK:
        current = dict(REVOICE_JOBS.get(job_id) or {})
        current.update(changes)
        REVOICE_JOBS[job_id] = current
        jobs = read_json(REVOICE_JOBS_FILE, [])
        existing = next((index for index, item in enumerate(jobs) if item.get("id") == job_id), None)
        if existing is None:
            jobs.insert(0, current)
        else:
            jobs[existing].update(changes)
        write_json(REVOICE_JOBS_FILE, jobs[:1000])


def _get_revoice_job(job_id, owner):
    with REVOICE_JOB_LOCK:
        job = dict(REVOICE_JOBS.get(job_id) or next(
            (item for item in read_json(REVOICE_JOBS_FILE, []) if item.get("id") == job_id), {}
        ))
    return job if job.get("owner") == owner else None


def revoice_job_public(job):
    if not job:
        return None
    return {key: job[key] for key in (
        "id", "status", "phase", "progress", "message", "error", "output_url",
        "duration_seconds", "credit_cost", "created_at", "completed_at", "source_name",
    ) if key in job}


def _update_voice_transcription(transcription_id, **changes):
    with VOICE_TRANSCRIPTION_LOCK:
        VOICE_TRANSCRIPTIONS.setdefault(transcription_id, {}).update(changes)
        jobs = read_json(VOICE_TRANSCRIPTIONS_FILE, [])
        existing = next((i for i, item in enumerate(jobs) if item.get("id") == transcription_id), None)
        if existing is None:
            jobs.insert(0, dict(VOICE_TRANSCRIPTIONS[transcription_id]))
        else:
            jobs[existing].update(changes)
        write_json(VOICE_TRANSCRIPTIONS_FILE, jobs[:500])


def _get_voice_transcription(transcription_id, owner):
    with VOICE_TRANSCRIPTION_LOCK:
        job = dict(VOICE_TRANSCRIPTIONS.get(transcription_id) or next((item for item in read_json(VOICE_TRANSCRIPTIONS_FILE, []) if item.get("id") == transcription_id), {}))
    if job.get("owner") != owner:
        return None
    return {key: job[key] for key in ("id", "status", "progress", "message", "text", "language", "error") if key in job}


def _run_voice_transcription(transcription_id):
    with VOICE_TRANSCRIPTION_LOCK:
        job = dict(VOICE_TRANSCRIPTIONS.get(transcription_id) or {})
    if not job:
        return
    user_token = ACTIVE_USER.set(job.get("owner"))
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
    try:
        _update_voice_transcription(transcription_id, status="running", progress=8, message="Transcribiendo con faster-whisper-small local…")
        model_dir = _find_photo_whisper_model()
        interpreter = ENGINE_APP_DIR / "env" / "bin" / "python"
        worker = ROOT / "scripts" / "transcribe_voice_reference.py"
        result = subprocess.run(
            [str(interpreter), str(worker), "--audio", job["audio_path"], "--model-dir", str(model_dir)],
            capture_output=True, text=True, timeout=900,
        )
        if result.returncode != 0:
            detail = " | ".join((result.stderr or "").splitlines()[-6:])
            raise RuntimeError(detail or "faster-whisper-small no pudo transcribir el audio.")
        transcript = json.loads(result.stdout)
        text = str(transcript.get("text") or "").strip()
        if not text:
            raise RuntimeError("No se reconoció voz en el audio de referencia.")
        _update_voice_transcription(
            transcription_id, status="completed", progress=100, message="Transcripción automática lista.",
            text=text, language=str(transcript.get("language") or ""), completed_at=now(),
        )
    except Exception as exc:
        _update_voice_transcription(transcription_id, status="failed", progress=100, message="No se pudo transcribir automáticamente.", error=str(exc), completed_at=now())
    finally:
        ACTIVE_USER.reset(user_token)
        ACTIVE_GPU.reset(gpu_token)


def _set_omnivoice_setup(**changes):
    with OMNIVOICE_SETUP_LOCK:
        OMNIVOICE_SETUP.update(changes)
        write_json(OMNIVOICE_SETUP_FILE, OMNIVOICE_SETUP)


def _load_omnivoice_setup():
    saved = read_json(OMNIVOICE_SETUP_FILE, {})
    if isinstance(saved, dict):
        OMNIVOICE_SETUP.update(saved)
    if omnivoice_ready():
        _set_omnivoice_setup(status="ready", progress=100, message="OmniVoice cargado y listo para clonar voces.", error="")
    return dict(OMNIVOICE_SETUP)


def _install_omnivoice():
    global OMNIVOICE_INSTALL_ACTIVE
    if omnivoice_ready():
        _set_omnivoice_setup(status="ready", progress=100, message="OmniVoice ya está listo.", error="")
        with OMNIVOICE_SETUP_LOCK:
            OMNIVOICE_INSTALL_ACTIVE = False
        return
    try:
        _set_omnivoice_setup(status="installing", progress=2, message="Preparando el motor nativo de FeymanField…", error="")
        interpreter = ROOT / "vendor" / "python" / "cpython-3.10.20-linux-x86_64-gnu" / "bin" / "python3.10"
        site_packages = ENGINE_APP_DIR / "env" / "lib" / "python3.10" / "site-packages"
        script = ROOT / "scripts" / "install_omnivoice.py"
        if not interpreter.is_file() or not site_packages.is_dir():
            raise RuntimeError("No encuentro el runtime Python local de FeymanField para instalar OmniVoice.")
        env = os.environ.copy()
        env.update({
            "FEYMAN_OMNIVOICE_RUNTIME": str(OMNIVOICE_RUNTIME_DIR),
            "FEYMAN_OMNIVOICE_MODEL_DIR": str(OMNIVOICE_MODEL_DIR),
            "FEYMAN_ENGINE_SITE_PACKAGES": str(site_packages),
            "HF_HUB_DISABLE_TELEMETRY": "1",
        })
        process = subprocess.Popen(
            [str(interpreter), str(script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, env=env,
        )
        logs = []
        download_started = False
        if process.stdout:
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                logs.append(line)
                if "snapshot_download" in line or "Downloading" in line or "Fetching" in line:
                    download_started = True
                if download_started:
                    _set_omnivoice_setup(status="downloading", progress=68, message="Descargando OmniVoice por primera vez…")
                elif "transformers" in line.lower():
                    _set_omnivoice_setup(status="installing", progress=28, message="Instalando dependencias del motor…")
        result = process.wait(timeout=7200)
        if result != 0:
            raise RuntimeError(" | ".join(logs[-8:]) or "Falló la instalación de OmniVoice.")
        if not omnivoice_ready():
            raise RuntimeError("La instalación terminó, pero no se validaron el entorno y los pesos de OmniVoice.")
        _set_omnivoice_setup(status="ready", progress=100, message="OmniVoice descargado y listo.", error="")
    except Exception as exc:
        _set_omnivoice_setup(status="failed", progress=0, message="No se pudo instalar OmniVoice.", error=str(exc))
    finally:
        with OMNIVOICE_SETUP_LOCK:
            OMNIVOICE_INSTALL_ACTIVE = False


def start_omnivoice_install():
    global OMNIVOICE_INSTALL_ACTIVE
    if omnivoice_ready():
        _set_omnivoice_setup(status="ready", progress=100, message="OmniVoice ya está listo.", error="")
        return dict(OMNIVOICE_SETUP)
    with OMNIVOICE_SETUP_LOCK:
        if not OMNIVOICE_INSTALL_ACTIVE:
            OMNIVOICE_INSTALL_ACTIVE = True
            OMNIVOICE_SETUP.update(status="queued", progress=1, message="Preparando la descarga de OmniVoice…", error="")
            write_json(OMNIVOICE_SETUP_FILE, OMNIVOICE_SETUP)
            spawn_user_task(_install_omnivoice)
    return dict(OMNIVOICE_SETUP)


def audio_job_public(job):
    if not job:
        return None
    return {key: job[key] for key in (
        "id", "owner", "profile_id", "model_id", "model_name", "voice_type", "text", "language",
        "design_prompt", "status", "phase", "progress", "message", "error", "output_url",
        "output_path", "duration_seconds", "created_at", "completed_at",
    ) if key in job}


def parse_audio_multipart(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0 or length > 120 * 1024 * 1024:
        raise ValueError("El archivo de referencia está vacío o supera el límite de 120 MB.")
    content_type = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in content_type.lower():
        raise ValueError("La carga de audio debe usar multipart/form-data.")
    raw = handler.rfile.read(length)
    message = BytesParser(policy=email_policy.default).parsebytes(
        f"MIME-Version: 1.0\r\nContent-Type: {content_type}\r\n\r\n".encode() + raw
    )
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") != "file":
            continue
        filename = Path(part.get_filename() or "referencia-audio").name
        payload = part.get_payload(decode=True) or b""
        suffix = Path(filename).suffix.lower()
        if suffix not in {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".opus", ".webm"}:
            raise ValueError("Formato no admitido. Usa MP3, WAV, FLAC, M4A, OGG, AAC u OPUS.")
        if not payload:
            raise ValueError("El archivo de audio está vacío.")
        return filename, suffix, payload
    raise ValueError("No llegó el archivo de audio.")


def parse_local_video_multipart(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    if length <= 0 or length > 250 * 1024 * 1024:
        raise ValueError("El video está vacío o supera el límite de 250 MB.")
    content_type = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in content_type.lower():
        raise ValueError("La carga del video debe usar multipart/form-data.")
    raw = handler.rfile.read(length)
    message = BytesParser(policy=email_policy.default).parsebytes(
        f"MIME-Version: 1.0\r\nContent-Type: {content_type}\r\n\r\n".encode() + raw
    )
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") != "file":
            continue
        filename = Path(part.get_filename() or "video").name
        suffix = Path(filename).suffix.lower()
        payload = part.get_payload(decode=True) or b""
        if suffix not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"} or not payload:
            raise ValueError("Selecciona un video MP4, MOV, WebM, MKV o AVI válido.")
        return filename, suffix, payload
    raise ValueError("No llegó el archivo de video.")


def owned_voice_reference(owner, reference_id):
    if not re.fullmatch(r"[a-f0-9]{32}", str(reference_id or "")):
        return None
    directory = (VOICE_REFERENCE_ROOT / str(owner)).resolve()
    matches = list(directory.glob(reference_id + ".*")) if directory.is_dir() else []
    return matches[0] if matches and matches[0].is_file() else None


def system_metrics():
    gpu = {"usage": 0, "vram_used": 0, "vram_total": 0}
    gpu_id = ACTIVE_GPU.get()
    gpu_active = False
    try:
        if gpu_id in _active_gpu_ids() and gpu_id in GPU_ENGINE_URLS:
            query = "index,utilization.gpu,memory.used,memory.total"
            result = subprocess.run(["nvidia-smi", f"--query-gpu={query}", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2, check=True)
            for line in result.stdout.strip().splitlines():
                p = [x.strip() for x in line.split(",")]
                if len(p) >= 4 and int(p[0]) == gpu_id:
                    assigned_gpu = {"usage": float(p[1]), "vram_used": float(p[2]), "vram_total": float(p[3])}
                    station = urlparse(GPU_ENGINE_URLS[gpu_id])
                    port = station.port or (443 if station.scheme == "https" else 80)
                    with socket.create_connection((station.hostname, port), timeout=0.5):
                        gpu = assigned_gpu
                        gpu_active = True
                    break
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    mem = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        mem[key] = int(value.strip().split()[0])
    total = mem.get("MemTotal", 0)
    available = mem.get("MemAvailable", 0)
    used = total - available
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0
    cpu_count = os.cpu_count() or 1
    return {
        "gpu_id": gpu_id,
        "gpu_active": gpu_active,
        "gpu_percent": round(gpu.get("usage", 0), 1),
        "vram_used_gb": round(gpu.get("vram_used", 0) / 1024, 1),
        "vram_total_gb": round(gpu.get("vram_total", 0) / 1024, 1),
        "cpu_percent": round(min(100, max(0, load * 100 / cpu_count)), 1),
        "ram_percent": round(100 * used / max(1, total), 1),
        "ram_used_gb": round(used / 1024 / 1024, 1),
        "ram_total_gb": round(total / 1024 / 1024, 1),
    }


def engine_resolution(preset, ratio):
    height = {"480p": 480, "580p": 580, "720p": 720, "1080p": 1080, "2K": 1440, "4K": 2160}.get(str(preset), 720)
    if ratio == "9:16":
        width = height
        height = round(width * 16 / 9)
    elif ratio == "1:1":
        width = height
    elif ratio == "4:5":
        width = round(height * 4 / 5)
    else:
        width = round(height * 16 / 9)
    return f"{width}x{height}"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


_assign_legacy_data()


def get_models():
    remote = engine_image_models()
    remote_video = engine_video_models()
    remote_audio = engine_audio_models()
    if remote or remote_video or remote_audio:
        demos = [dict(item) for item in DEFAULT_MODELS]
        result = demos + remote + [minimax_h3_dwd_catalog_entry()] + remote_video + remote_audio
        result.append(ltx25_msr_catalog_entry())
        result.append(krea3_external_catalog_entry())
        try:
            downloads = engine_request("/api/v1/models/downloads/status", timeout=5).get("downloads", {})
        except Exception:
            downloads = {}
        # Consultar el catálogo nunca debe iniciar descargas. Los modelos se
        # descargan únicamente desde una acción explícita del usuario; disparar
        # el endpoint de descarga aquí llenó el volumen compartido con modelos
        # que sólo debían mostrarse como no instalados.
        try:
            catalog = engine_request("/api/v1/models", timeout=10).get("models", [])
        except Exception:
            catalog = []
        engine_ready_types = {
            str(m.get("model_type") or "")
            for m in catalog
            if m.get("is_downloaded")
        }
        for item in result:
            if item.get("provider") != "maestro":
                continue
            model_type = item.get("maestro_model_type")
            if model_type in engine_ready_types:
                item["status"] = "ready"
                item.pop("error", None)
            else:
                download = downloads.get(model_type, {})
                download_status = download.get("status")
                if download_status in {"downloading", "cancelling"}:
                    item["status"] = "downloading"
                elif download_status in {"failed", "error"}:
                    item["status"] = "error"
                    item["error"] = str(download.get("error") or "Falló la descarga del modelo.")
        return result
    with LOCK:
        current = read_json(MODEL_FILE, None)
        if current is None:
            write_json(MODEL_FILE, DEFAULT_MODELS)
            return [dict(item) for item in DEFAULT_MODELS] + [ltx25_msr_catalog_entry()]
        return [item for item in current if item.get("id") != "ltx25-msr-lora"] + [ltx25_msr_catalog_entry()]


def krea3_external_catalog_entry():
    return {
        "id": "external:krea3",
        "name": "Krea 3 · Fal API",
        "kind": "image",
        "provider": "external",
        "status": "api-required",
        "size": "servicio alojado",
        "destination": "fal.ai · nube",
        "description": "Modelo de imagen alojado; no está incluido en Feyman Engine. Requiere integrar y configurar una clave API de fal.ai.",
    }


def minimax_h3_dwd_catalog_entry():
    ready = (
        (MINIMAX_H3_DWD_CKPTS / "minimax_h3_fused_refdelta_r1024_turbo8_mystic07_int8_convrot.safetensors").is_file()
        and (MINIMAX_H3_DWD_CKPTS / "pi-H3/pi_h3_4step_dwd_adapter/diffusion_pytorch_model.safetensors").is_file()
    )
    return {
        "id": "maestro:minimax_h3_dwd",
        "maestro_model_type": "minimax_h3_dwd",
        "name": "⚡ MiniMax H3 DWD · 4 pasos (0% Video VAE · 9.7×)",
        "kind": "video",
        "family": "minimax_h3",
        "provider": "maestro",
        "status": "ready" if ready else "not-installed",
        "size": "20B INT8 + SolH3 589M",
        "supports_start_frame": True,
        "supports_end_frame": True,
        "frames_options": {"supports_end_frame": True, "any_audio_prompt": False},
        "default_steps": 4,
        "fps": 24,
        "description": "MiniMax-H3 Pruned 20B INT8 + SolH3DWDHead oficial (0% Video VAE Decoder, ~9s en 720p, audio H3 sincronizado).",
    }


def ltx25_msr_catalog_entry():
    ready = LTX25_MSR_PATH.is_file() and LTX25_MSR_PATH.stat().st_size > 1_000_000_000
    status = "ready" if ready else LTX25_MSR_DOWNLOAD.get("status", "not-installed")
    return {
        "id": "ltx25-msr-lora",
        "name": "LTX-2.5 Licon MSR V1 (LoRA)",
        "kind": "adapter",
        "provider": "hf-asset",
        "status": status,
        "size": "1.31 GB",
        "destination": str(LTX25_MSR_PATH),
        "description": "Adaptador de referencias múltiples LTX-2.5; hasta cinco imágenes. Se usa con el modo LTX-2.5 MSR.",
    }


def download_ltx25_msr_asset():
    temp_target = LTX25_MSR_PATH.with_suffix(LTX25_MSR_PATH.suffix + ".part")
    try:
        LTX25_MSR_PATH.parent.mkdir(parents=True, exist_ok=True)
        request = Request(LTX25_MSR_URL, headers={"User-Agent": "FeymanField/1.0"})
        with urlopen(request, timeout=60) as response, temp_target.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)
        if temp_target.stat().st_size < 1_000_000_000:
            raise RuntimeError("La descarga terminó incompleta; el archivo debe superar 1 GB.")
        temp_target.replace(LTX25_MSR_PATH)
        LTX25_MSR_DOWNLOAD.update(status="ready", error="")
    except Exception as exc:
        temp_target.unlink(missing_ok=True)
        LTX25_MSR_DOWNLOAD.update(status="error", error=str(exc))


def now():
    return datetime.now(timezone.utc).isoformat()


def _live_generation_display(job, status):
    """Keep an in-progress generation below 100% and its phase clock current."""
    try:
        progress = int(float(status.get("progress", job.get("progress", 0)) or 0))
    except (TypeError, ValueError, OverflowError):
        progress = int(job.get("progress", 0) or 0)
    progress = max(0, min(99, progress))

    message = str(status.get("message") or job.get("message") or "Generando con Feyman Engine…").strip()
    phase = message.split("|", 1)[0].strip() or message
    started_at = job.get("phase_started_at")
    try:
        started_at = float(started_at)
    except (TypeError, ValueError, OverflowError):
        started_at = 0.0
    if job.get("reported_phase") != phase or started_at <= 0:
        started_at = time.time()

    if "|" in message:
        elapsed = max(0, int(time.time() - started_at))
        message = f"{phase} | {elapsed // 60}m {elapsed % 60:02d}s"

    return {
        "progress": progress,
        "message": message,
        "reported_phase": phase,
        "phase_started_at": started_at,
    }


def _video_stream_info(path):
    """Return decoded video stream metadata needed to align Retake stitching."""
    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
    if not probe.is_file():
        probe = Path(shutil.which("ffprobe") or "")
    if not probe.is_file():
        raise RuntimeError("No se encontró FFprobe para validar el resultado de Retake.")
    result = subprocess.run(
        [str(probe), "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,nb_frames,nb_read_frames,duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    streams = json.loads(result.stdout).get("streams", [])
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    if not video:
        raise RuntimeError("El resultado de Retake no contiene una pista de video válida.")
    try:
        fps = float(Fraction(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"))
        frames = int(video.get("nb_read_frames") or video.get("nb_frames") or 0)
        if frames <= 0 and fps > 0:
            frames = round(float(video.get("duration") or 0) * fps)
        width, height = int(video["width"]), int(video["height"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        raise RuntimeError("No se pudieron leer los fotogramas del resultado de Retake.") from exc
    if not math.isfinite(fps) or fps <= 0 or frames <= 0 or width <= 0 or height <= 0:
        raise RuntimeError("Los metadatos de video de Retake no son válidos.")
    return {"fps": fps, "frames": frames, "width": width, "height": height,
            "has_audio": any(item.get("codec_type") == "audio" for item in streams)}


def _ffprobe_binary():
    """Return bundled FFprobe when available, otherwise the system executable."""
    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
    if not probe.is_file():
        probe = Path(shutil.which("ffprobe") or "")
    return probe if probe.is_file() else None


def _ffmpeg_binary():
    """Return bundled FFmpeg when available, otherwise the system executable."""
    ffmpeg = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffmpeg"
    if not ffmpeg.is_file():
        ffmpeg = Path(shutil.which("ffmpeg") or "")
    return ffmpeg if ffmpeg.is_file() else None


def _restore_retake_source_duration(maestro_output, job):
    """Serialize worker/recovery post-processing for each Retake job."""
    job_id = str(job.get("id") or "")
    with RETAKE_LOCKS_LOCK:
        lock = RETAKE_LOCKS.setdefault(job_id, threading.Lock())
    with lock:
        existing_name = str(job.get("retake_output_file") or "")
        existing = DATA_DIR / "outputs" / Path(existing_name).name if existing_name else None
        if existing and existing.is_file():
            info = _video_stream_info(existing)
            source = Path(str(job.get("retake_video") or "")).resolve(strict=True)
            source_info = _video_stream_info(source)
            if info["frames"] == source_info["frames"]:
                return existing
        return _restore_retake_source_duration_locked(maestro_output, job)


def _restore_retake_source_duration_locked(maestro_output, job):
    """Align the generated retake interval to the source frame count.

    Feyman Engine's LTX native retake can round a requested interval down to its
    temporal latent lattice. Rebuild the result from the original before/after
    segments and time-stretch only the generated interval to its requested
    source frame count. The original soundtrack is mapped intact.
    """
    source = Path(str(job.get("retake_video") or "")).resolve(strict=True)
    generated = Path(maestro_output).resolve(strict=True)
    source_info = _video_stream_info(source)
    output_info = _video_stream_info(generated)
    fps = source_info["fps"]
    if abs(output_info["fps"] - fps) > 0.01:
        raise RuntimeError("Feyman Engine cambió los FPS del video de origen durante Retake.")
    source_frames = source_info["frames"]
    start_frame = max(0, int(float(job.get("retake_start_time", 0)) * fps))
    end_frame = min(source_frames, int(float(job.get("retake_end_time", 0)) * fps))
    target_frames = end_frame - start_frame
    if target_frames <= 0:
        raise RuntimeError("El rango de Retake no corresponde a fotogramas válidos.")
    if output_info["frames"] == source_frames:
        return generated
    retake_frames = output_info["frames"] - (source_frames - target_frames)
    if retake_frames <= 0 or start_frame + retake_frames > output_info["frames"]:
        raise RuntimeError("No se pudo aislar el rango regenerado para restaurar la duración original.")
    ffmpeg = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffmpeg"
    if not ffmpeg.is_file():
        ffmpeg = Path(shutil.which("ffmpeg") or "")
    if not ffmpeg.is_file():
        raise RuntimeError("No se encontró FFmpeg para ensamblar la salida completa de Retake.")
    output_dir = DATA_DIR / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    restored = output_dir / f"feymanfield-retake-{job['id']}.mp4"
    temporary = restored.with_name(restored.stem + ".tmp.mp4")
    temporary.unlink(missing_ok=True)
    middle = restored.with_name(restored.stem + ".middle.mp4")
    middle.unlink(missing_ok=True)
    ratio = ((target_frames - 1) / (retake_frames - 1)
             if target_frames > 1 and retake_frames > 1 else 1.0)
    middle_filter = (
        f"fps={fps},trim=start_frame={start_frame}:end_frame={start_frame + retake_frames},"
        f"setpts=PTS-STARTPTS,setpts=PTS*{ratio:.12f},"
        f"tpad=stop_mode=clone:stop={target_frames},trim=end_frame={target_frames}"
    )
    filters, segments = [], []
    if start_frame:
        filters.append(f"[0:v]fps={fps},trim=start_frame=0:end_frame={start_frame},setpts=PTS-STARTPTS[before]")
        segments.append("[before]")
    segments.append("[1:v]")
    if end_frame < source_frames:
        filters.append(f"[0:v]fps={fps},trim=start_frame={end_frame}:end_frame={source_frames},setpts=PTS-STARTPTS[after]")
        segments.append("[after]")
    filters.append("".join(segments) + f"concat=n={len(segments)}:v=1:a=0[outv]")
    try:
        subprocess.run([
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(generated),
            "-vf", middle_filter, "-an", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(fps), "-frames:v",
            str(target_frames), str(middle),
        ], capture_output=True, text=True, timeout=120, check=True)
        middle_info = _video_stream_info(middle)
        if middle_info["frames"] != target_frames:
            raise RuntimeError(f"Retake generó {middle_info['frames']} fotogramas en el rango; se requieren {target_frames}.")
        subprocess.run([
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-i", str(middle),
            "-filter_complex", ";".join(filters), "-map", "[outv]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-r", str(fps), "-frames:v", str(source_frames), "-c:a", "copy",
            "-movflags", "+faststart", str(temporary),
        ], capture_output=True, text=True, timeout=180, check=True)
        final_info = _video_stream_info(temporary)
        if final_info["frames"] != source_frames:
            raise RuntimeError(f"Retake ensambló {final_info['frames']} fotogramas; el origen tiene {source_frames}.")
        if source_info["has_audio"] and not final_info["has_audio"]:
            raise RuntimeError("El ensamblado de Retake no conservó el audio de origen.")
        os.replace(temporary, restored)
        register_output(restored, job.get("owner"))
        job["retake_output_file"] = restored.name
        job["retake_source_frames"] = source_frames
        job["retake_generated_frames"] = retake_frames
        job["retake_final_frames"] = final_info["frames"]
        middle.unlink(missing_ok=True)
        return restored
    except Exception:
        temporary.unlink(missing_ok=True)
        middle.unlink(missing_ok=True)
        restored.unlink(missing_ok=True)
        raise


def model_by_id(model_id):
    return next((m for m in get_models() if m["id"] == model_id), None)


def update_job(job_id, **changes):
    with LOCK:
        jobs = read_json(JOB_FILE, [])
        for item in jobs:
            if item["id"] == job_id:
                item.update(changes)
                break
        write_json(JOB_FILE, jobs)


def run_pi_h3_job(job):
    """Run PI-H3 through LakonLab directly; Feyman Engine is never contacted."""
    output = DATA_DIR / "outputs" / f"pi_h3_{job['id']}.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    update_job(job["id"], status="running", progress=4, message="Cargando PI-H3 DWD…")
    env = os.environ.copy()
    env.update({"FEYMAN_PI_H3_MODELS": str(PI_H3_MODELS), "FEYMAN_PI_H3_BASE": PI_H3_BASE, "PYTHONPATH": f"{PI_H3_SITE}{os.pathsep}{PI_H3_BASE_SITE}{os.pathsep}{env.get('PYTHONPATH', '')}"})
    short_side = {"480p": 480, "580p": 580, "720p": 720, "1080p": 1080, "2K": 1440, "4K": 2160}.get(str(job.get("resolution") or "720p"), 720)
    ratio_width, ratio_height = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5)}.get(str(job.get("ratio") or "16:9"), (16, 9))
    if ratio_width >= ratio_height:
        height = short_side
        width = round(short_side * ratio_width / ratio_height)
    else:
        width = short_side
        height = round(short_side * ratio_height / ratio_width)
    width = max(16, round(width / 16) * 16)
    height = max(16, round(height / 16) * 16)
    command = [str(PI_H3_PYTHON), str(PI_H3_WORKER), "--prompt", str(job.get("prompt") or ""), "--output", str(output), "--steps", str(job.get("pi_h3_steps", 4)), "--duration", str(job.get("duration", 5)), "--width", str(width), "--height", str(height)]
    if job.get("seed") is not None:
        command += ["--seed", str(job["seed"])]
    if job.get("image_start"):
        command += ["--first-frame", str(job["image_start"])]
    if job.get("image_end"):
        command += ["--last-frame", str(job["image_end"])]
    try:
        subprocess.run(command, env=env, check=True, timeout=3600)
        if not output.is_file():
            raise RuntimeError("PI-H3 terminó sin crear el MP4 de salida.")
        register_output(output, job.get("owner"))
        update_job(job["id"], status="completed", progress=100, message="PI-H3 listo · DWD sin VAE decoder", completed_at=now(), output_url=f"/api/outputs/{quote(output.name)}", output_files=[output.name], error="")
    except Exception as exc:
        output.unlink(missing_ok=True)
        update_job(job["id"], status="error", progress=0, message="PI-H3 no pudo completar la generación.", error=str(exc), completed_at=now())
        refund_job_credits(job, "Reembolso por generación PI-H3 fallida")


def _h3_dwd_dimensions(resolution: str, ratio: str) -> tuple[int, int]:
    """Resolve H3-safe 32px-aligned (width, height) dimensions for MiniMax H3 DWD."""
    presets = {
        ("480p", "16:9"): (864, 480),
        ("480p", "9:16"): (480, 864),
        ("480p", "1:1"): (640, 640),
        ("480p", "4:5"): (544, 672),
        ("580p", "16:9"): (1024, 576),
        ("580p", "9:16"): (576, 1024),
        ("580p", "1:1"): (768, 768),
        ("580p", "4:5"): (640, 800),
        ("720p", "16:9"): (1280, 704),
        ("720p", "9:16"): (704, 1280),
        ("720p", "1:1"): (960, 960),
        ("720p", "4:5"): (768, 960),
    }
    if (resolution, ratio) in presets:
        return presets[(resolution, ratio)]
    short_side = {"480p": 480, "580p": 576, "720p": 704}.get(str(resolution or "720p"), 704)
    rw, rh = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5)}.get(str(ratio or "16:9"), (16, 9))
    if rw >= rh:
        h = short_side
        w = round(short_side * rw / rh)
    else:
        w = short_side
        h = round(short_side * rh / rw)
    return max(256, round(w / 32) * 32), max(256, round(h / 32) * 32)


def run_minimax_h3_dwd_job(job):
    """Execute MiniMax-H3 Pruned DWD (0% Video VAE via SolH3DWDHead) + optional NVIDIA RTX VSR."""
    output = DATA_DIR / "outputs" / f"minimax_h3_dwd_{job['id']}.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    job_id = job["id"]
    rtx_scale_str = str(job.get("rtx_video_super_resolution") or "").strip()
    rtx_scale = RTX_VIDEO_UPSCALE_METHODS.get(f"rtx_vsr_{rtx_scale_str}") if rtx_scale_str else None
    rtx_quality = str(job.get("rtx_vsr_quality") or "ULTRA").upper()
    if rtx_quality not in {"ULTRA", "HIGH", "MEDIUM", "LOW"}:
        rtx_quality = "ULTRA"

    def _is_cancelled() -> bool:
        if job.get("cancel_requested"):
            return True
        with LOCK:
            cur = next((item for item in read_json(JOB_FILE, []) if item.get("id") == job_id), None)
        return bool(cur and (cur.get("cancel_requested") or cur.get("status") == "cancelled"))

    width, height = _h3_dwd_dimensions(str(job.get("resolution") or "720p"), str(job.get("ratio") or "16:9"))
    steps = max(2, min(12, int(job.get("h3_dwd_steps") or 4)))
    duration = max(5.0, min(15.0, float(job.get("duration") or 5.0)))
    color_cal = bool(job.get("h3_dwd_color_calibration", True))

    update_job(
        job_id,
        status="running",
        progress=2,
        phase="preparing",
        message="Cargando modelo MiniMax H3…",
    )

    process = None
    try:
        with H3_DWD_LOCK:
            if _is_cancelled():
                raise RuntimeError("Generación cancelada por el usuario.")
            if not FEYMAN_ENGINE_PYTHON.is_file():
                raise RuntimeError(f"No se encontró el Python de Feyman Engine: {FEYMAN_ENGINE_PYTHON}")
            if not MINIMAX_H3_DWD_WORKER.is_file():
                raise RuntimeError(f"No se encontró el worker MiniMax H3 DWD: {MINIMAX_H3_DWD_WORKER}")

            # Release resident model in Feyman Engine so H3 Pruned DWD gets full 12 GB VRAM
            release_engine_model()

            env = os.environ.copy()
            wrapper_dir = ENGINE_APP_DIR / "ffmpeg_wrappers"
            env["PATH"] = f"{wrapper_dir}{os.pathsep}{env.get('PATH', '')}"
            env["FFMPEG_BINARY"] = str(wrapper_dir / "ffmpeg")
            env["FFPROBE_BINARY"] = str(wrapper_dir / "ffprobe")
            env["CUDA_VISIBLE_DEVICES"] = str(int(job.get("gpu_id", 0) or 0))
            env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
            env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
            env["PYTHONUNBUFFERED"] = "1"

            face_lock_on = bool(job.get("h3_dwd_face_lock", True))
            face_work_dir = Path(tempfile.mkdtemp(prefix=f"h3dwd_job_{job_id[:10]}_"))
            face_note = ""
            try:
                resolved_start, refs_json_path, face_note = _prepare_h3_dwd_face_lock_refs(
                    job_stub={"id": job_id, "gpu_id": int(job.get("gpu_id", 0) or 0)},
                    work_dir=face_work_dir,
                    first_frame=str(job.get("image_start") or ""),
                    face_ref=str(job.get("face_ref") or ""),
                    face_lock=face_lock_on,
                    force_fallback=bool(face_lock_on and (job.get("face_ref") or job.get("image_start"))),
                )
                if face_note:
                    update_job(
                        job_id,
                        status="running",
                        progress=4,
                        phase="face_standardize",
                        message="Estandarizando rostro HD…",
                    )
                def _direct_window_progress(index, count, pct, message):
                    video_pct = min(89 if rtx_scale else 98,
                                    3 + int((86 if rtx_scale else 95) * (index + max(0, min(100, pct)) / 100) / max(1, count)))
                    update_job(job_id, status="running", progress=max(2, video_pct),
                               phase="window", window=index + 1, total_windows=count,
                               message=message)

                _run_h3_dwd_window_sequence(
                    job_id=job_id, gpu_id=int(job.get("gpu_id", 0) or 0),
                    prompt=str(job.get("prompt") or ""), output_path=output,
                    width=width, height=height, duration=duration, steps=steps,
                    seed=job.get("seed"), color_calibration=color_cal,
                    first_frame=resolved_start, last_frame=str(job.get("image_end") or ""),
                    refs_json_path=refs_json_path, env=env,
                    is_cancelled=_is_cancelled, on_progress=_direct_window_progress,
                )
                done_summary = {"windows": max(1, int(math.ceil(duration / 5.0))),
                                "window_seconds": 5.0}
            finally:
                shutil.rmtree(face_work_dir, ignore_errors=True)
            if not output.is_file():
                raise RuntimeError("MiniMax H3 DWD terminó sin ensamblar la salida.")

            rtx_warning = ""
            if rtx_scale:
                if _is_cancelled():
                    raise RuntimeError("Generación cancelada por el usuario.")
                try:
                    _apply_nvidia_rtx_vsr(output, rtx_scale, job, media_type="video", quality=rtx_quality)
                except Exception as rtx_exc:
                    rtx_warning = f"RTX VSR {rtx_scale_str}× no pudo aplicarse ({rtx_exc}); se conservó el video DWD original."

        register_output(output, job.get("owner"))
        dwd_s = done_summary.get("dwd_decode_s")
        decode_tag = f"SolH3 {dwd_s:.1f}s" if isinstance(dwd_s, (int, float)) else "SolH3 0% VAE"
        windows_tag = f" · {done_summary.get('windows')} ventanas de 5 s" if done_summary.get("windows", 1) > 1 else ""
        if rtx_scale and not rtx_warning:
            final_msg = f"Video listo{windows_tag} · RTX VSR {rtx_scale_str}×"
        elif rtx_warning:
            final_msg = f"Video listo{windows_tag} · {rtx_warning}"
        else:
            final_msg = f"Video listo{windows_tag}"
        changes = {
            "status": "completed",
            "progress": 100,
            "phase": "completed",
            "message": final_msg,
            "completed_at": now(),
            "output_url": f"/api/outputs/{quote(output.name)}",
            "output_files": [output.name],
            "h3_dwd_summary": done_summary,
            "error": "",
        }
        if rtx_warning:
            changes["finishing_warnings"] = [rtx_warning]
        update_job(job_id, **changes)
    except Exception as exc:
        if process is not None and process.poll() is None:
            with contextlib.suppress(Exception):
                process.kill()
                process.wait(timeout=5)
        output.unlink(missing_ok=True)
        err_msg = str(exc)
        cancelled = "cancelada" in err_msg.lower()
        update_job(
            job_id,
            status="cancelled" if cancelled else "error",
            progress=0,
            message="MiniMax H3 DWD cancelado." if cancelled else "MiniMax H3 DWD no pudo completar la generación.",
            error="" if cancelled else err_msg,
            completed_at=now(),
        )
        refund_job_credits(job, "Reembolso por generación MiniMax H3 DWD cancelada/fallida")


def run_flow_hd_job(job):
    """Execute Flow HD automatic pipeline: RTX 1080p refs -> Face 1080p -> Qwen Keyframe HD -> H3 720p -> RTX VSR."""
    outputs_dir = DATA_DIR / "outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    uploads_dir = DATA_DIR / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    engine_outputs_dir = ENGINE_APP_DIR / "outputs"
    try:
        res = run_flow_hd_pipeline(
            job,
            engine_request_fn=engine_request,
            rtx_vsr_fn=lambda *a, **kw: _apply_nvidia_rtx_vsr(*a, **kw),
            update_job_fn=update_job,
            register_output_fn=register_output,
            outputs_dir=outputs_dir,
            engine_outputs_dir=engine_outputs_dir,
            uploads_dir=uploads_dir,
            models_dir=MODELS_DIR,
        )
        final_name = res["output_name"]
        vid_name = str((job.get("flow_hd") or {}).get("video_model_name") or "H3 720p")
        update_job(
            job["id"],
            status="completed",
            progress=100,
            phase="completed",
            message=f"Flow HD listo · Refs 1080p → Keyframe HD → {vid_name} → RTX VSR",
            completed_at=now(),
            output_url=res["output_url"],
            output_files=[final_name],
            keyframe_url=res.get("keyframe_url"),
            flow_hd_summary=res.get("summary"),
            error="",
        )
    except Exception as exc:
        update_job(
            job["id"],
            status="error",
            progress=0,
            message="Flow HD no pudo completar la generación.",
            error=str(exc),
            completed_at=now(),
        )
        refund_job_credits(job, "Reembolso por generación Flow HD fallida")


def reconcile_engine_job(job):
    upstream_id = job.get("upstream_job_id")
    if not upstream_id or job.get("status") not in {"queued", "downloading", "running"}:
        return job
    try:
        status = engine_request(f"/api/v1/status/{upstream_id}", timeout=5)
        if status.get("status") == "completed":
            if job.get("rtx_video_super_resolution") and job.get("rtx_postprocess_status") not in {"completed", "warning"}:
                held = {"status": "running", "progress": 99, "message": job.get("message") or "Preparando NVIDIA RTX VSR…"}
                job.update(held)
                update_job(job["id"], **held)
                return job
            outputs = [Path(str(item)).name for item in status.get("output_files", [])]
            if job.get("mode") in {"Repaint","Recast"}:
                outputs=[_final_scail_output(outputs)]
            retake_output = None
            if job.get("mode") in {"Retake", "PromptEdit"}:
                existing_retake = DATA_DIR / "outputs" / Path(str(job.get("retake_output_file") or "")).name
                if job.get("retake_output_file") and existing_retake.is_file():
                    retake_output = existing_retake
                    outputs = [existing_retake.name]
                else:
                    base_video = _find_engine_output(outputs)
                    if not base_video:
                        return job
                    retake_output = _restore_retake_source_duration(base_video, job)
                    outputs = [retake_output.name]
            title_output = None
            if job.get("mode") == "Titles" and not job.get("title_output_file"):
                base_video = _find_engine_output(outputs)
                if not base_video:
                    return job
                title_output = _apply_video_title_overlay(base_video, job)
                outputs = [title_output.name]
            output_url = f"/api/outputs/{quote(title_output.name)}" if title_output else (f"/api/outputs/{quote(retake_output.name)}" if retake_output else (f"/api/maestro-output/{quote(outputs[0])}" if outputs else None))
            release_engine_model()
            warning = job.get("rtx_postprocess_warning")
            message = "Video listo; se conservó el original porque falló el escalado RTX." if warning else "Generación completada"
            if title_output:
                message = "Título integrado · video listo"
            if retake_output:
                message = "Edición Prompt Edit lista · video completo conservado" if job.get("mode") == "PromptEdit" else "Sección regenerada · video completo conservado"
            changes = {"status": "completed", "progress": 100, "message": message, "completed_at": now(), "output_url": output_url, "output_files": outputs, "error": "", "title_output_file": title_output.name if title_output else job.get("title_output_file", ""), "retake_output_file": retake_output.name if retake_output else job.get("retake_output_file", "")}
            if warning:
                changes["finishing_warnings"] = [warning]
            update_job(job["id"], **changes)
            job.update(changes)
        elif status.get("status") in {"failed", "cancelled"}:
            error = status.get("error") or f"Feyman Engine terminó en estado {status.get('status')}"
            release_engine_model()
            update_job(job["id"], status="error", error=error, completed_at=now())
            job.update(status="error", error=error)
            refund_job_credits(job, "Reembolso por generación fallida")
        else:
            job.update(_live_generation_display(job, status))
    except Exception:
        pass
    return job


def _apply_nvidia_rtx_vsr(media_path, scale, job, media_type="video", quality="ULTRA"):
    source = Path(media_path).resolve()
    is_image = media_type == "image"
    temporary = source.with_name(source.stem + ".rtx_vsr_tmp" + (".png" if is_image else source.suffix))
    temporary.unlink(missing_ok=True)
    if not RTX_VSR_PYTHON.is_file():
        raise RuntimeError(f"No se encontró el entorno RTX VFX de ComfyUI: {RTX_VSR_PYTHON}")
    if not RTX_VSR_WORKER.is_file():
        raise RuntimeError("No se encontró el procesador NVIDIA RTX VSR de FeymanField.")
    env = os.environ.copy()
    wrapper_dir = ENGINE_APP_DIR / "ffmpeg_wrappers"
    env.setdefault("FFMPEG_BINARY", str(wrapper_dir / "ffmpeg"))
    env.setdefault("FFPROBE_BINARY", str(wrapper_dir / "ffprobe"))
    # The selected physical GPU is exposed to the worker as CUDA device 0.
    env["CUDA_VISIBLE_DEVICES"] = str(int(job.get("gpu_id", 0) or 0))
    env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    clean_quality = str(quality or "ULTRA").upper()
    if clean_quality not in {"ULTRA", "HIGH", "MEDIUM", "LOW"}:
        clean_quality = "ULTRA"
    command = [str(RTX_VSR_PYTHON), str(RTX_VSR_WORKER), "--input", str(source),
               "--output", str(temporary), "--scale", str(float(scale)), "--quality", clean_quality]
    if is_image:
        command.append("--image")
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, bufsize=1, env=env)
    phase_started = time.time()
    video_operation_id = job.get("video_operation_id")
    if video_operation_id:
        _update_video(video_operation_id, phase="rtx_upscaling", message="NVIDIA RTX VSR · preparando segmento…")
    else:
        update_job(job["id"], rtx_postprocess_status="running", upstream_job_id=None,
                   status="running", progress=90, reported_phase="NVIDIA RTX VSR",
                   phase_started_at=phase_started, phase="NVIDIA RTX VSR",
                   message=f"NVIDIA RTX VSR | Preparando {'imagen' if is_image else 'video'}…")
    job.update(rtx_postprocess_status="running", upstream_job_id=None, status="running",
               progress=90, reported_phase="NVIDIA RTX VSR", phase_started_at=phase_started,
               phase="NVIDIA RTX VSR", message=f"NVIDIA RTX VSR | Preparando {'imagen' if is_image else 'video'}…")
    output_lines = []
    try:
        assert process.stdout is not None
        for line in process.stdout:
            line = line.strip()
            if line:
                output_lines.append(line)
                output_lines = output_lines[-12:]
            if line.startswith("RTX_PROGRESS "):
                try:
                    _, current, total = line.split()
                    current, total = int(current), int(total)
                except (ValueError, TypeError):
                    continue
                fraction = min(1.0, current / total) if total > 0 else 0.0
                message = f"NVIDIA RTX VSR | {current}/{total} fotogramas"
                if video_operation_id:
                    statuses = job.get("video_operation_clip_statuses") or []
                    clip_index = int(job.get("video_operation_clip_index", 0))
                    clip_count = max(1, int(job.get("video_operation_total_clips", 1)))
                    if 0 <= clip_index < len(statuses):
                        statuses[clip_index] = {**statuses[clip_index], "status":"upscaling", "progress":int(fraction*100), "message":message, "rtx_postprocess_status":"running"}
                    overall = int(((clip_index + fraction) / clip_count) * 80)
                    _update_video(video_operation_id, progress=overall, message=message, current_clip=clip_index+1, total_clips=clip_count, clip_statuses=statuses, phase="rtx_upscaling")
                else:
                    update_job(job["id"], progress=min(99, 90 + int(9 * fraction)), message=message,
                               step=current, total_steps=total)
                job.update(progress=min(99, 90 + int(9 * fraction)), message=message,
                           step=current, total_steps=total)
        return_code = process.wait()
        if return_code != 0 or not temporary.is_file():
            raise RuntimeError(" ".join(output_lines[-8:]) or f"RTX VSR terminó con código {return_code}")
        if is_image and source.suffix.lower() != ".png":
            destination = source.with_suffix(".png")
            source.unlink(missing_ok=True)
            os.replace(temporary, destination)
            return destination
        os.replace(temporary, source)
        return source if is_image else None
    except Exception:
        if process.poll() is None:
            process.kill()
            process.wait()
        temporary.unlink(missing_ok=True)
        raise


def _apply_short_rtx_vsr_with_fallback(video_path, scale, frame_size, job, attempts=3):
    """Retry transient NvVFX failures, then keep a Short dimension-compatible."""
    errors = []
    for attempt in range(1, max(1, int(attempts)) + 1):
        try:
            _apply_nvidia_rtx_vsr(video_path, scale, job)
            return ""
        except Exception as exc:
            errors.append(str(exc))
            if attempt < attempts:
                operation_id = job.get("video_operation_id")
                if operation_id:
                    _update_video(
                        operation_id,
                        phase="rtx_upscaling",
                        message=f"RTX VSR no respondió; reintento {attempt + 1}/{attempts}…",
                    )
                time.sleep(3)

    source = Path(video_path).resolve()
    width, height = frame_size
    target_width = max(2, int(round(width * float(scale))) // 2 * 2)
    target_height = max(2, int(round(height * float(scale))) // 2 * 2)
    temporary = source.with_name(source.stem + ".rtx_fallback_tmp" + source.suffix)
    temporary.unlink(missing_ok=True)
    try:
        ffmpeg = _ffmpeg_binary()
        if not ffmpeg:
            raise RuntimeError("No se encontró FFmpeg para el fallback de RTX VSR.")
        subprocess.run(
            [
                str(ffmpeg), "-y", "-i", str(source), "-an",
                "-vf", f"scale={target_width}:{target_height}:flags=lanczos",
                "-r", "24", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-preset", "veryfast", str(temporary),
            ],
            capture_output=True, text=True, timeout=600, check=True,
        )
        os.replace(temporary, source)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return f"RTX VSR no estuvo disponible después de {attempts} intentos; se aplicó escalado Lanczos compatible. " + errors[-1]


def _apply_video_title_overlay(source_path, job):
    source = Path(source_path).resolve(strict=True)
    title = str(job.get("title_text") or "").strip()
    position = str(job.get("title_position") or "bottom").lower()
    if not title or len(title) > 80 or position not in {"top", "center", "bottom"}:
        raise ValueError("El texto o la posición del título no son válidos.")
    fonts = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"),
    )
    font = next((candidate for candidate in fonts if candidate.is_file()), None)
    if not font:
        raise RuntimeError("No se encontró una fuente compatible para renderizar el título.")
    wrapper = ENGINE_APP_DIR / "ffmpeg_wrappers"
    ffmpeg = wrapper / "ffmpeg"
    ffprobe = wrapper / "ffprobe"
    if not ffmpeg.is_file():
        ffmpeg = Path(shutil.which("ffmpeg") or "")
    if not ffprobe.is_file():
        ffprobe = Path(shutil.which("ffprobe") or "")
    if not ffmpeg.is_file() or not ffprobe.is_file():
        raise RuntimeError("FFmpeg y FFprobe son necesarios para integrar el título al video.")
    output_dir = DATA_DIR / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"feymanfield-title-{job['id']}.mp4"
    title_file = output.with_suffix(".txt")
    title_file.write_text(title, encoding="utf-8")
    def escape_filter_path(path):
        return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    y = {"top": "h*0.12", "center": "(h-text_h)/2", "bottom": "h-text_h-h*0.12"}[position]
    drawtext = (
        f"drawtext=fontfile='{escape_filter_path(font)}':textfile='{escape_filter_path(title_file)}':"
        f"fontsize='max(30,min(64,h*0.10))':fontcolor=white:borderw=3:bordercolor=black@0.95:"
        f"box=1:boxcolor=black@0.38:boxborderw=18:x=(w-text_w)/2:y={y}"
    )
    try:
        subprocess.run([
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
            "-map", "0:v:0", "-map", "0:a?", "-vf", drawtext, "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy",
            "-movflags", "+faststart", str(output),
        ], check=True, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        output.unlink(missing_ok=True)
        raise RuntimeError(f"No se pudo renderizar el título sobre el video: {exc}") from exc
    finally:
        title_file.unlink(missing_ok=True)
    try:
        probe = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(output)], capture_output=True, text=True, timeout=20, check=True)
        streams = json.loads(probe.stdout).get("streams", [])
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as exc:
        output.unlink(missing_ok=True)
        raise RuntimeError(f"El video con título no se pudo validar: {exc}") from exc
    if not output.is_file() or output.stat().st_size == 0 or not any(stream.get("codec_type") == "video" for stream in streams):
        output.unlink(missing_ok=True)
        raise RuntimeError("FFmpeg no produjo un video con título válido.")
    register_output(output, job.get("owner"))
    return output


def run_engine_job(job, model, progress_callback=None):
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0) or 0))
    try:
        if job.get("cancel_requested"):
            raise RuntimeError("Generación cancelada por el usuario.")
        model_type = model["maestro_model_type"]
        is_ltx25_msr = str(job.get("mode") or "") == "LTX25MSR"
        is_retake = str(job.get("mode") or "") == "Retake"
        is_prompt_edit = str(job.get("mode") or "") == "PromptEdit"
        is_video_outpaint = str(job.get("mode") or "") == "Outpaint"
        is_repaint = str(job.get("mode") or "") == "Repaint"
        is_recast = str(job.get("mode") or "") == "Recast"
        is_film_grain = str(job.get("mode") or "") == "FilmGrain"
        is_image_inpaint = str(job.get("mode") or "") == "ImageInpaint"
        is_image_outpaint = str(job.get("mode") or "") == "ImageOutpaint"
        if is_ltx25_msr:
            references = [str(path) for path in job.get("references", []) if path]
            if model_type not in {"ltx2_25", "ltx2_25_dev"}:
                raise ValueError("LTX-2.5 MSR necesita el modelo LTX-2.5 Distilled o Dev.")
            if not 1 <= len(references) <= 5:
                raise ValueError("LTX-2.5 MSR necesita de 1 a 5 imágenes de referencia.")
            if not LTX25_MSR_PATH.is_file() or LTX25_MSR_PATH.stat().st_size < 1_000_000_000:
                raise ValueError("Descarga primero LTX-2.5 Licon MSR V1 desde la vista Modelos.")
        downloaded = next((m for m in engine_image_models() + engine_video_models() + engine_audio_models() if m.get("maestro_model_type") == model_type), None)
        if not is_film_grain and (not downloaded or downloaded.get("status") != "ready"):
            update_job(job["id"], status="downloading", message="Descargando modelo en la carpeta compartida…")
            engine_request(f"/api/v1/models/{model_type}/download", method="POST", timeout=15)
            deadline = time.time() + 3600
            while time.time() < deadline:
                status = engine_request("/api/v1/models/downloads/status", timeout=10).get("downloads", {}).get(model_type, {})
                if status.get("status") == "failed":
                    raise RuntimeError(status.get("error") or "La descarga del modelo falló")
                if status.get("status") == "completed":
                    break
                time.sleep(2)
        update_job(job["id"], status="running", message="Aplicando grano cinematográfico…" if is_film_grain else "Generando con Feyman Engine…")
        resolution = engine_resolution(job.get("resolution", "720p"), job.get("ratio", "16:9"))
        if model_type == "ltx2_25" and job.get("ratio") == "9:16" and job.get("resolution", "720p") == "720p":
            # Feyman Engine's native two-stage LTX-2.5 profile is 704x1280 for
            # portrait 720p; 720x1280 creates a non-native workload.
            resolution = "704x1280"
        elif model_type == "ltx2_25" and job.get("ratio") == "16:9" and job.get("resolution", "720p") == "720p":
            resolution = "1280x704"
        elif model_type == "ltx2_22B_10eros_v14_gguf_q4_k_m":
            res_preset = str(job.get("resolution", "720p")).strip().lower()
            ratio_val = str(job.get("ratio", "16:9")).strip()
            if ratio_val == "9:16":
                resolution = "512x896" if res_preset == "480p" else ("704x1280" if res_preset == "720p" else resolution)
            elif ratio_val == "16:9":
                resolution = "896x512" if res_preset == "480p" else ("1280x704" if res_preset == "720p" else resolution)
        default_steps = 8 if "turbo" in model_type or "schnell" in model_type else 20
        custom_steps = job.get("steps")
        steps = int(custom_steps) if (isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50) else default_steps
        references = [str(path) for path in job.get("references", []) if path]
        is_video = job.get("kind") == "video"
        is_audio = job.get("kind") == "audio"
        upstream_payload = {
            "model_type": model_type,
            "generation_mode": "audio" if is_audio else ("video" if is_video else "image"),
            "image_mode": 0 if (is_video or is_audio) else (2 if (is_image_inpaint or is_image_outpaint) else 1),
            "video_prompt_type": "VAG" if is_image_inpaint else ("V" if is_image_outpaint else ("I" if references else "")),
            "prompt": job["prompt"],
            "negative_prompt": job.get("negative_prompt", ""),
            "resolution": resolution,
            "batch_size": 1,
            "num_inference_steps": steps,
            "_client_submission_id": f"aurora-{job['id']}",
        }
        if model_type == "krea2_turbo_edit" and references:
            upstream_payload["video_prompt_type"] = "KI"
            upstream_payload["guidance_scale"] = 0
            upstream_payload["negative_prompt"] = ""
            upstream_payload["krea2_ref_boost"] = 1.0
            upstream_payload["krea2_ref_boost_a"] = 1.0
            upstream_payload["krea2_grounding_px"] = 768
        if (
            str(job.get("mode") or "").lower() == "audio+imagen2video"
            and model.get("omni_reference")
        ):
            # The image is carried in minimax_h3_references for Ref2VA;
            # don't ask Feyman Engine's generic video path for image_refs.
            upstream_payload["video_prompt_type"] = ""
        selected_loras = [] if is_film_grain else list(job.get("loras") or [])
        if selected_loras:
            available_loras = set(engine_request(f"/api/v1/loras/{model_type}", timeout=10).get("loras", []))
            for lora in selected_loras:
                if lora.get("name") not in available_loras or lora.get("name") == LTX25_MSR_FILENAME:
                    raise ValueError(f"La LoRA {lora.get('name', '')} no está disponible para {model_type}.")
        active_loras = [lora["name"] for lora in selected_loras]
        lora_multipliers = [str(lora["strength"]) for lora in selected_loras]
        if is_ltx25_msr:
            active_loras = [name for name in active_loras if name != LTX25_MSR_FILENAME]
            lora_multipliers = [str(lora["strength"]) for lora in selected_loras if lora["name"] != LTX25_MSR_FILENAME]
            active_loras.append(LTX25_MSR_FILENAME)
            lora_multipliers.append("1.0")
        if active_loras:
            upstream_payload["activated_loras"] = active_loras
            upstream_payload["loras_multipliers"] = lora_multipliers
        if is_ltx25_msr:
            upstream_payload["custom_settings"] = {
                "ltx25_msr_enabled": True,
                "ltx25_msr_images": references,
                "ltx25_msr_lora_path": str(LTX25_MSR_PATH),
                "ltx25_msr_reference_frames": 33,
            }
        if is_image_outpaint:
            upstream_payload["video_guide_outpainting"] = " ".join(str(value) for value in job["outpainting_dims"])
        if is_audio:
            upstream_payload.update({
                "duration_seconds": max(1, round(float(job.get("duration", 5)))),
                "video_length": 0,
                "audio_prompt_type": job.get("audio_prompt_type") or ("A" if job.get("audio_guide") else ""),
                "audio_guide": job.get("audio_guide", ""),
                "audio_guide2": job.get("audio_guide2", ""),
                "alt_prompt": job.get("alt_prompt", ""),
                "model_mode": job.get("model_mode", ""),
                "temperature": job.get("temperature"),
                "top_p": job.get("top_p"),
                "top_k": job.get("top_k"),
                "repeat_generation": 1,
            })
        if job.get("seed") is not None:
            upstream_payload["seed"] = int(job["seed"])
        if str(job.get("precision") or "auto").lower() in {"int8", "fp8", "bf16", "fp16"}:
            upstream_payload["precision"] = str(job["precision"]).lower()
        if model_type == "minimax_h3_fused_turbo" and job.get("profile_id") == "h3_fused_4step":
            upstream_payload.update({
                "num_inference_steps": int(custom_steps) if (isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50) else 4,
                "override_attention": "sdpa",
            })
        if not is_video and model_type.startswith("qwen_image") and job.get("denoising_strength") is not None:
            # Qwen Image edit exposes denoising strength as its source fidelity
            # control. Keep this optional so existing image workflows retain
            # their Feyman Engine defaults.
            upstream_payload["denoising_strength"] = job["denoising_strength"]
        if is_video:
            # LTX-2.5 generates at 24 fps, LTX-2.2/2.3 at 25 fps, H3 at 24 fps,
            # while other video models retain their existing 16 fps default.
            if model_type.startswith("ltx2_25") or model_type == "ltx2_22B_10eros_v14_gguf_q4_k_m":
                video_fps = 24
            elif model_type.startswith("ltx2_"):
                video_fps = 25
            elif model_type.startswith("minimax_h3"):
                video_fps = 24
            else:
                video_fps = 16
            is_audio_image2video = str(job.get("mode") or "").lower() == "audio+imagen2video"
            audio_duration_seconds = float(job.get("audio_duration_seconds") or 0) if is_audio_image2video else 0
            if is_audio_image2video and audio_duration_seconds > 0:
                duration_cap = float(job.get("duration", 30) or 30)
                if audio_duration_seconds > duration_cap + 0.05:
                    raise ValueError(f"El audio dura {audio_duration_seconds:.1f} s y excede la duración seleccionada de {duration_cap:.0f} s.")
                # A2V frame count follows the soundtrack so LTX does not crop
                # the conditioning latents and then mux the longer original audio.
                upstream_payload["video_length"] = max(1, round(audio_duration_seconds * video_fps))
            else:
                raw_video_frames = max(1, round(float(job.get("duration", 5)) * video_fps))
                if model_type == "ltx2_22B_10eros_v14_gguf_q4_k_m":
                    # Snap to LTX-2.3 8k+1 frame steps (min 17 frames) so 10s@24fps -> 241 frames.
                    raw_video_frames = max(17, ((raw_video_frames - 1 + 4) // 8) * 8 + 1)
                upstream_payload["video_length"] = raw_video_frames
            window_seconds = float(job.get("window_size_seconds") or 0)
            if model_type.startswith("ltx"):
                # Sliding Window de 5s útiles para todos los modelos LTX (LTX-2 / 2.3 / 2.5 / 10Eros):
                # se suma overlap (9) + discard (8) = 17 frames de solapamiento/borde al tamaño de ventana
                # para que el avance neto sea >= 5s exactos: 5s->1, 10s->2, 15s->3, 20s->4, 30s->6 ventanas.
                target_win_seconds = window_seconds if window_seconds > 0 else 5.0
                ltx_overlap = 9
                ltx_discard = 8
                net_win_frames = max(41, round(target_win_seconds * video_fps))
                raw_win_frames = net_win_frames + ltx_overlap + ltx_discard
                ltx_win_frames = ((raw_win_frames - 1 + 7) // 8) * 8 + 1
                upstream_payload["sliding_window_size"] = ltx_win_frames
                upstream_payload["sliding_window_overlap"] = ltx_overlap
                upstream_payload["sliding_window_discard_last_frames"] = ltx_discard
            elif window_seconds > 0:
                upstream_payload["sliding_window_size"] = max(81, round(window_seconds * video_fps))
            if model_type.startswith("ltx2_25"):
                upstream_payload["fps"] = 24
                # Use the selected decoder for LTX-2.5 (default: fast conv).
                upstream_payload["ltx25_video_vae"] = job.get("ltx25_video_vae", "fast")
            elif model_type in {"ltx2_22B_10eros_ltx", "ltx2_22B_10eros_v14_gguf_q4_k_m"}:
                # 10Eros LTX / v1.4 GGUF Q4_K_M (DMD r256 2-stage reference pipeline: 9 steps, CFG 1.0, 24 fps)
                upstream_payload["fps"] = 24
                upstream_payload["ltx25_video_vae"] = job.get("ltx25_video_vae", "fast")
                upstream_payload["reference_pipeline"] = True
                upstream_payload["guidance_scale"] = 1.0
                upstream_payload["audio_guidance_scale"] = 1.0
                upstream_payload["num_inference_steps"] = (
                    int(custom_steps)
                    if (isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50)
                    else 9
                )
            elif model_type in {"ltx2_22B_10eros", "ltx2_22B_10eros_v14"}:
                # 10Eros uses the LTX-2.3 video timing, but accepts the same
                # selectable decoder used by the local Comfy pipeline.
                upstream_payload["ltx25_video_vae"] = job.get("ltx25_video_vae", "fast")
            if model_type.startswith("minimax_h3"):
                h3_dir = MODELS_DIR / "minimax_h3"
                if (
                    (h3_dir / "qwen3vl-32B-MiniMax-H3-Q2_K.gguf").is_file()
                    and not (h3_dir / "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors").is_file()
                ):
                    upstream_payload.setdefault("minimax_h3_text_encoder", "gguf_q2_k")
            if (
                model_type.startswith("minimax_h3")
                and "fasth3" not in model_type
                and "viggle" not in model_type
                and float(job.get("duration", 5) or 5) > 5.0
            ):
                # All H3 video requests longer than five seconds use native
                # continuation windows. FL2VA uses its 124-frame (~5.17 s)
                # minimum; Ref2VA uses the dedicated reference-sequence mode
                # so image/audio conditioning remains attached to each window.
                if model.get("omni_reference"):
                    upstream_payload.update({
                        "sliding_window_size": 124,
                        "minimax_h3_reference_sequence": True,
                        "minimax_h3_sequence_clip_frames": 124,
                        "minimax_h3_sequence_continuity": True,
                        "minimax_h3_sequence_prompt_mode": "auto",
                    })
                elif upstream_payload.get("video_length", 0) > 124:
                    upstream_payload["sliding_window_size"] = 124
                    upstream_payload["minimax_h3_multi_window"] = True
        if job.get("minimax_h3_references"):
            if not model.get("omni_reference"):
                raise ValueError("El modelo H3 seleccionado no acepta referencias multimodales. Elige H3 Singularity — References o H3 Omni.")
            upstream_payload["minimax_h3_references"] = job["minimax_h3_references"]
        if job.get("video_source"):
            # Feyman Engine native Extend contract: source video + V mode.
            upstream_payload["video_source"] = job["video_source"]
            upstream_payload["image_prompt_type"] = "V"
            upstream_payload["image_mode"] = 0
        if str(job.get("mode") or "") == "Frames":
            frame_flags = ("S" if job.get("image_start") else "") + ("E" if job.get("image_end") else "")
            if frame_flags:
                upstream_payload["image_prompt_type"] = frame_flags
            if job.get("audio_guide"):
                upstream_payload["audio_prompt_type"] = "A"
            elif job.get("video_guide"):
                upstream_payload["audio_prompt_type"] = "K"
        for key in ("image_start", "image_end", "audio_guide", "video_guide"):
            if job.get(key):
                upstream_payload[key] = job[key]
        if job.get("audio_guide") and not upstream_payload.get("audio_prompt_type"):
            upstream_payload["audio_prompt_type"] = "A"
        if job.get("video_guide"):
            upstream_payload["video_prompt_type"] = "VG"
        if references and not (
            str(job.get("mode") or "").lower() == "audio+imagen2video"
            and model.get("omni_reference")
        ):
            if is_image_inpaint:
                upstream_payload["image_guide"] = references[0]
                upstream_payload["image_mask"] = job["image_mask"]
            elif is_image_outpaint:
                upstream_payload["image_guide"] = references[0]
            # LTX-2.5 exposes start/end-frame conditioning, but does not
            # support Feyman Engine's generic multi-reference image_refs contract.
            # Passing image_refs here reaches an unsafe native path and can
            # segfault the Feyman Engine process. Use the first uploaded image as
            # the start frame; models with true reference-image support keep
            # receiving the full image_refs list.
            if is_image_inpaint or is_image_outpaint:
                pass
            elif (str(job.get("mode") or "") == "Image2Video" and model.get("supports_start_frame")) or model_type.startswith(("ltx2_", "ltxv_")) or model_type in {"minimax_h3_fused_turbo", "minimax_h3_dwd"} or (
                str(job.get("mode") or "") == "Audio+Imagen2Video"
                and model.get("supports_start_frame")
                and not model.get("supports_ref_images")
            ):
                upstream_payload["image_start"] = references[0]
                upstream_payload["image_prompt_type"] = "S"
                upstream_payload["video_prompt_type"] = ""
            else:
                upstream_payload["image_refs"] = references
        if is_retake:
            upstream = engine_request("/api/v1/retake", method="POST", timeout=30, payload={
                "video_path": job["retake_video"],
                "start_time": job["retake_start_time"],
                "end_time": job["retake_end_time"],
                "prompt": job["prompt"],
                "negative_prompt": job.get("negative_prompt", ""),
                "model_type": model_type,
                "seed": job.get("seed") if job.get("seed") is not None else -1,
                "guidance_scale": 3.0,
                "num_inference_steps": 8 if model_type == "ltx2_25" else 20,
                "retake_strength": job["retake_strength"],
                "retake_engine": "native",
                "regenerate_audio": False,
                "resolution": job.get("resolution", "480p"),
                "activated_loras": active_loras,
                "loras_multipliers": " ".join(lora_multipliers),
            })
        elif is_prompt_edit:
            if model_type != "ltx2_22B_distilled_gguf_q4_k_m":
                raise ValueError("Prompt Edit usa el perfil LTX-2.3 Distilled GGUF Q4.")
            upstream = engine_request("/api/v1/edit-anything", method="POST", timeout=30, payload={
                "video_path": job["prompt_edit_video"],
                "prompt": job["prompt"],
                "negative_prompt": job.get("negative_prompt", ""),
                "model_type": model_type,
                "start_time": job["retake_start_time"],
                "end_time": job["retake_end_time"],
                "lora_strength": job["prompt_edit_lora_strength"],
                "seed": job.get("seed") if job.get("seed") is not None else -1,
                "guidance_scale": 1.0,
                "num_inference_steps": 8,
                "retake_strength": job["retake_strength"],
                "activated_loras": active_loras,
                "loras_multipliers": " ".join(lora_multipliers),
                "resolution": job.get("resolution", "480p"),
            })
        elif is_video_outpaint:
            pads = job.get("video_outpaint_pads") or [0, 0, 0, 0]
            upstream = engine_request("/api/v1/outpaint", method="POST", timeout=30, payload={
                "video_path": job["video_outpaint"],
                "prompt": job["prompt"],
                "negative_prompt": job.get("negative_prompt", ""),
                "model_type": model_type,
                "pad_top": pads[0],
                "pad_bottom": pads[1],
                "pad_left": pads[2],
                "pad_right": pads[3],
                "resolution_preset": "auto",
                "preserve_source_audio": True,
                "mask_preserving_outpaint": True,
                "seed": job.get("seed") if job.get("seed") is not None else -1,
            })
        elif is_repaint:
            upstream = engine_request("/api/v1/repaint", method="POST", timeout=30, payload={
                "video_path": job["repaint_video"],
                "target_frame_path": job["repaint_target_frame"],
                "model_type": model_type,
                "prompt": job["prompt"],
                "resolution_profile": "480p",
            })
        elif is_recast:
            upstream = engine_request("/api/v1/recast", method="POST", timeout=30, payload={
                "video_path": job["recast_video"],
                "ref_image_path": job["recast_reference"],
                "target": job["recast_target"],
                "prompt": job.get("prompt") or job["recast_target"],
                "model_type": model_type,
                "resolution_profile": "480p",
                "preserve_bystanders": bool(job.get("recast_preserve_bystanders", True)),
            })
        elif is_film_grain:
            upstream = engine_request("/api/v1/tools/film-grain", method="POST", timeout=30, payload={
                "video_path": job["film_grain_video"],
                "intensity": job["film_grain_intensity"],
                "saturation": job["film_grain_saturation"],
            })
        else:
            upstream = engine_request("/api/v1/generate", method="POST", timeout=30, payload=upstream_payload)
        upstream_id = upstream.get("job_id")
        if not upstream_id:
            raise RuntimeError("Feyman Engine no devolvió un job_id")
        job["upstream_job_id"] = upstream_id
        update_job(job["id"], upstream_job_id=upstream_id, message="Generando con Feyman Engine…")
        status_timeouts = 0
        while True:
            if job.get("cancel_requested"):
                with contextlib.suppress(Exception):
                    engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                raise RuntimeError("Generación cancelada por el usuario.")
            try:
                # Feyman Engine can spend longer than a normal polling interval in
                # the final VAE decode while the status response is produced.
                # Do not turn that temporary silence into a failed Aurora job.
                status = engine_request(f"/api/v1/status/{upstream_id}", timeout=60)
                status_timeouts = 0
            except (TimeoutError, URLError, OSError) as exc:
                status_timeouts += 1
                if status_timeouts >= 10:
                    raise RuntimeError(f"Feyman Engine no respondió al consultar el estado: {exc}") from exc
                update_job(
                    job["id"],
                    message=f"Esperando respuesta de Feyman Engine durante VAE… ({status_timeouts}/10)",
                )
                time.sleep(2)
                continue
            if status.get("status") in {"completed", "failed", "cancelled"}:
                if status.get("status") != "completed":
                    raise RuntimeError(status.get("error") or f"Feyman Engine terminó en estado {status.get('status')}")
                outputs = _final_ltx_output(status.get("output_files", []), model_type) if is_video else [Path(str(item)).name for item in status.get("output_files", [])]
                if is_repaint or is_recast:
                    outputs=[_final_scail_output(outputs)]
                retake_output = None
                if is_retake or is_prompt_edit:
                    base_video = _find_engine_output(outputs)
                    if not base_video:
                        raise RuntimeError("Feyman Engine terminó la edición de video sin entregar un archivo.")
                    update_job(job["id"], progress=99, message="Ajustando el intervalo y conservando el video completo…")
                    retake_output = _restore_retake_source_duration(base_video, job)
                    outputs = [retake_output.name]
                if not job.get("keep_model_loaded_after_generation"):
                    release_engine_model()
                rtx_scale = job.get("rtx_video_super_resolution") if (is_video or job.get("kind") == "image") else None
                rtx_media_type = "video" if is_video else "image"
                rtx_warning = None
                rtx_local_output = None
                if rtx_scale and outputs:
                    media_path = _find_engine_output(outputs)
                    if not media_path:
                        media_path = _download_engine_output(outputs[0])
                        rtx_local_output = media_path
                    valid_suffixes = {".mp4", ".mkv", ".webm"} if is_video else {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
                    if media_path and media_path.suffix.lower() in valid_suffixes:
                        try:
                            processed_path = _apply_nvidia_rtx_vsr(media_path, rtx_scale, job, rtx_media_type)
                            if rtx_media_type == "image" and processed_path:
                                outputs = [processed_path.name]
                                if rtx_local_output:
                                    rtx_local_output = processed_path
                            job["rtx_postprocess_status"] = "completed"
                        except Exception as rtx_error:
                            rtx_warning = f"NVIDIA RTX VSR no pudo terminar; se conservó el archivo original. {str(rtx_error).strip()}"
                            print(f"[RTX VSR] {rtx_warning}")
                            job["rtx_postprocess_status"] = "warning"
                            job["rtx_postprocess_warning"] = rtx_warning
                            update_job(job["id"], rtx_postprocess_status="warning", rtx_postprocess_warning=rtx_warning)
                    else:
                        rtx_warning = "NVIDIA RTX VSR no encontró el archivo de imagen/video; se conservó el original."
                        job["rtx_postprocess_status"] = "warning"
                        job["rtx_postprocess_warning"] = rtx_warning
                        update_job(job["id"], rtx_postprocess_status="warning", rtx_postprocess_warning=rtx_warning)
                if rtx_local_output:
                    register_output(rtx_local_output, job.get("owner"))
                    outputs = [rtx_local_output.name]
                elif rtx_scale and not outputs:
                    rtx_warning = "Feyman Engine terminó sin entregar un archivo de video para NVIDIA RTX VSR."
                    job["rtx_postprocess_status"] = "warning"
                    job["rtx_postprocess_warning"] = rtx_warning
                    update_job(job["id"], rtx_postprocess_status="warning", rtx_postprocess_warning=rtx_warning)
                title_output = None
                if job.get("mode") == "Titles":
                    base_video = _find_engine_output(outputs)
                    if not base_video:
                        raise RuntimeError("Feyman Engine terminó sin entregar un video para integrar el título.")
                    update_job(job["id"], progress=99, message="Integrando el título y preparando el MP4…")
                    title_output = _apply_video_title_overlay(base_video, job)
                    outputs = [title_output.name]
                # Keep finished artifacts in FeymanField's data directory so
                # they remain available independently of Feyman Engine's workspace.
                outputs = [_persist_generation_output(name) for name in outputs]
                output_url = f"/api/outputs/{quote(outputs[0])}" if outputs else None
                for output_name in outputs:
                    register_output(output_name, job.get("owner"))
                message = "Video listo; se conservó el original porque falló el escalado RTX." if rtx_warning else ("Título integrado · video listo" if title_output else (("Edición Prompt Edit lista · video completo conservado" if is_prompt_edit else "Sección regenerada · video completo conservado") if retake_output else ("Generación completada · NVIDIA RTX VSR" if rtx_scale else "Generación completada")))
                changes = {"status": "completed", "progress": 100, "message": message,
                           "completed_at": now(), "output_url": output_url, "output_files": outputs,
                           "error": "",
                           "rtx_postprocess_status": job.get("rtx_postprocess_status", ""),
                           "rtx_postprocess_warning": job.get("rtx_postprocess_warning"),
                           "title_output_file": title_output.name if title_output else "",
                           "retake_output_file": retake_output.name if retake_output else ""}
                if rtx_warning:
                    changes["finishing_warnings"] = [rtx_warning]
                update_job(job["id"], **changes)
                job.update(changes)
                return
            display = _live_generation_display(job, status)
            update_job(job["id"], **display)
            job.update(display)
            if progress_callback:
                progress_callback(display["progress"], display["message"])
            time.sleep(2)
    except Exception as exc:
        release_engine_model()
        error_message = _upstream_error_detail(exc) if isinstance(exc, HTTPError) else str(exc)
        update_job(job["id"], status="error", error=error_message, completed_at=now())
        job.update(status="error", error=error_message, completed_at=now())
        refund_job_credits(job, "Reembolso por generación fallida")
    finally:
        ACTIVE_GPU.reset(gpu_token)


def run_engine_image_upscale(job_id):
    """Run Feyman Engine's standalone image upscaler and persist its actual output."""
    job = next((item for item in read_json(JOB_FILE, []) if item.get("id") == job_id), None)
    if not job:
        return
    try:
        update_job(job_id, status="running", progress=1, message="Enviando imagen al procesador…")
        result = engine_request("/api/v1/tools/upscale", method="POST", timeout=30,
            payload={"media_path": job["references"][0], "media_type": "image", "method": job["upscale_method"]})
        upstream_id = result.get("job_id")
        if not upstream_id:
            raise RuntimeError("Feyman Engine no devolvió el identificador de escalado.")
        update_job(job_id, upstream_job_id=upstream_id, status="running", message="Procesando imagen…")
        deadline = time.time() + 900
        while time.time() < deadline:
            status = engine_request(f"/api/v1/status/{upstream_id}", timeout=10)
            phase = str(status.get("phase") or status.get("message") or "Escalando imagen…")
            if status.get("status") == "completed":
                outputs = [Path(str(item)).name for item in status.get("output_files", [])]
                output = _find_engine_output(outputs)
                if not output and outputs:
                    output = _download_engine_output(outputs[0])
                if not outputs or not output or output.stat().st_size <= 0:
                    raise RuntimeError("Feyman Engine terminó sin entregar una imagen de salida válida.")
                register_output(output, job.get("owner"))
                changes = {"status": "completed", "progress": 100, "message": "Escalado completado", "completed_at": now(), "output_files": outputs, "output_url": f"/api/maestro-output/{quote(outputs[0])}"}
                update_job(job_id, **changes)
                return
            if status.get("status") in {"failed", "cancelled"}:
                raise RuntimeError(status.get("error") or f"Feyman Engine terminó en estado {status.get('status')}.")
            progress = max(1, min(99, int(status.get("progress") or 1)))
            update_job(job_id, status="running", progress=progress, message=phase)
            time.sleep(1)
        raise TimeoutError("El escalado excedió 15 minutos.")
    except Exception as exc:
        update_job(job_id, status="error", error=str(exc), message=str(exc), completed_at=now())
        refund_job_credits(job, "Reembolso por escalado fallido")



def run_local_image_upscale(job_id):
    """Apply NVIDIA RTX Super Resolution to an uploaded image locally."""
    job = next((item for item in read_json(JOB_FILE, []) if item.get("id") == job_id), None)
    if not job:
        return
    work_copy = None
    final_output = None
    try:
        from PIL import Image
        source = Path(job["references"][0]).resolve(strict=True)
        with Image.open(source) as src_img:
            src_w, src_h = src_img.size
        scale = RTX_VIDEO_UPSCALE_METHODS.get(str(job.get("upscale_method") or "rtx_vsr_2"))
        if not scale:
            raise RuntimeError("Selecciona un factor válido de NVIDIA RTX Super Resolution.")
        output_dir = DATA_DIR / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        work_copy = output_dir / f"feymanfield-rtx-super-resolution-{job_id[:12]}{source.suffix.lower() or '.png'}"
        shutil.copy2(source, work_copy)
        update_job(job_id, status="running", progress=10,
                   message=f"NVIDIA RTX Super Resolution · {scale:g}× · procesando en GPU…")
        final_output = _apply_nvidia_rtx_vsr(work_copy, scale, job, media_type="image")
        if not final_output or not final_output.is_file() or final_output.stat().st_size <= 0:
            raise RuntimeError("NVIDIA RTX Super Resolution no entregó una imagen de salida válida.")
        with Image.open(final_output) as out_img:
            out_w, out_h = out_img.size
        if out_w <= src_w or out_h <= src_h:
            raise RuntimeError("La imagen de salida no aumentó la resolución.")
        register_output(final_output, job.get("owner"))
        update_job(job_id, status="completed", progress=100,
                   message="NVIDIA RTX Super Resolution completado",
                   completed_at=now(), output_files=[final_output.name],
                   output_url=f"/api/outputs/{quote(final_output.name)}",
                   output_metadata={"width": out_w, "height": out_h})
    except Exception as exc:
        if work_copy is not None:
            work_copy.unlink(missing_ok=True)
        if final_output is not None:
            final_output.unlink(missing_ok=True)
        update_job(job_id, status="error", error=str(exc), message=str(exc), completed_at=now())
        refund_job_credits(job, "Reembolso por escalado local fallido")


def run_local_video_upscale(job_id):
    """Apply NVIDIA RTX Video Super Resolution to an uploaded clip locally."""
    job = next((item for item in read_json(JOB_FILE, []) if item.get("id") == job_id), None)
    if not job:
        return
    output = None
    try:
        source = Path(job["references"][0]).resolve(strict=True)
        source_info = _video_stream_info(source)
        output_dir = DATA_DIR / "outputs"
        output_dir.mkdir(parents=True, exist_ok=True)
        output = output_dir / f"feymanfield-rtx-super-resolution-{job_id[:12]}.mp4"

        def progress(percent, message):
            update_job(job_id, status="running", progress=max(1, min(99, int(percent))), message=message)

        scale = RTX_VIDEO_UPSCALE_METHODS.get(str(job.get("upscale_method") or "rtx_vsr_2"))
        if not scale:
            raise RuntimeError("Selecciona NVIDIA RTX Super Resolution 2×.")
        shutil.copy2(source, output)
        progress(3, f"NVIDIA RTX Super Resolution · {scale:g}× · procesando en GPU…")
        _apply_nvidia_rtx_vsr(output, scale, job)
        output_info = _video_stream_info(output)
        if abs(output_info["frames"] / output_info["fps"] - source_info["frames"] / source_info["fps"]) > 1.0:
            raise RuntimeError("El escalado alteró demasiado la duración del video.")
        if output_info["width"] <= source_info["width"] or output_info["height"] <= source_info["height"]:
            raise RuntimeError("El archivo de salida no aumentó la resolución.")
        if source_info["has_audio"] and not output_info["has_audio"]:
            raise RuntimeError("El video escalado perdió la pista de audio original.")
        register_output(output, job.get("owner"))
        update_job(job_id, status="completed", progress=100, message="NVIDIA RTX Super Resolution completado",
                   completed_at=now(), output_files=[output.name],
                   output_url=f"/api/outputs/{quote(output.name)}", output_metadata=output_info)
    except Exception as exc:
        if output is not None:
            output.unlink(missing_ok=True)
        update_job(job_id, status="error", error=str(exc), message=str(exc), completed_at=now())
        refund_job_credits(job, "Reembolso por escalado local fallido")


def render_demo(job):
    time.sleep(0.35)
    hue = int(hashlib.sha256(job["prompt"].encode()).hexdigest()[:6], 16) % 360
    out_dir = DATA_DIR / "outputs"
    out_dir.mkdir(exist_ok=True)
    output = out_dir / f"{job['id']}.svg"
    prompt = re.sub(r"[<>]", "", job["prompt"])[:180]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
        f'<defs><linearGradient id="g"><stop stop-color="hsl({hue},75%,22%)"/>'
        f'<stop offset="1" stop-color="hsl({(hue + 110) % 360},75%,62%)"/></linearGradient></defs>'
        '<rect width="1280" height="720" fill="url(#g)"/>'
        '<circle cx="1030" cy="120" r="190" fill="white" opacity=".12"/>'
        f'<text x="72" y="106" fill="white" font-family="Arial" font-size="28">FEYMANFILD / {job["kind"].upper()} DEMO</text>'
        f'<text x="72" y="560" fill="white" font-family="Arial" font-size="42">{prompt}</text>'
        f'<text x="72" y="625" fill="white" font-family="Arial" font-size="22">{job["model_id"]} · {job["ratio"]}</text></svg>'
    )
    output.write_text(svg, encoding="utf-8")
    register_output(output, job.get("owner"))
    with LOCK:
        jobs = read_json(JOB_FILE, [])
        for item in jobs:
            if item["id"] == job["id"]:
                item.update(status="completed", completed_at=now(), output_url=f"/api/outputs/{output.name}")
        write_json(JOB_FILE, jobs)


def _final_scail_output(output_files):
    """Keep only Feyman Engine's last SCAIL artifact (the assembled full clip)."""
    outputs=[Path(str(item)).name for item in output_files or [] if Path(str(item)).name]
    if not outputs:
        raise RuntimeError("Feyman Engine no entregó el archivo final de SCAIL.")
    # SCAIL emits intermediate sliding-window clips before its assembled
    # output. Feyman Engine preserves their creation order in output_files.
    return outputs[-1]


def _final_ltx_output(output_files, model_type):
    """Keep LTX and MiniMax H3 complete rolling-window artifact as the public result."""
    outputs = [Path(str(item)).name for item in output_files or [] if Path(str(item)).name]
    if str(model_type or "").lower().startswith(("ltx2_", "minimax_h3")) and len(outputs) > 1:
        # Feyman Engine reports cumulative sliding-window artifacts in creation
        # order. The first one is only the first window; the last one contains
        # the complete requested timeline.
        return [outputs[-1]]
    return outputs



def _find_engine_output(output_files):
    roots = [ENGINE_APP_DIR / "outputs", DATA_DIR / "outputs"]
    for raw in output_files or []:
        candidate = Path(str(raw))
        if candidate.is_file():
            return candidate
        for root in roots:
            possible = root / candidate.name
            if possible.is_file():
                return possible
    return None


def _persist_generation_output(output_name):
    """Copy a completed Feyman Engine artifact into FeymanField's managed outputs."""
    name = str(output_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name in {".", ".."}:
        raise RuntimeError("Feyman Engine devolvió un nombre de salida no válido.")
    output_dir = DATA_DIR / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / name
    source = _find_engine_output([name])
    if not source:
        raise RuntimeError(f"No se encontró el archivo generado: {name}")
    if source.resolve() == target.resolve():
        return target.name
    temporary = target.with_name(target.name + ".copying")
    temporary.unlink(missing_ok=True)
    try:
        shutil.copy2(source, temporary)
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise RuntimeError("No se pudo guardar una copia válida del archivo generado.")
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target.name


def _download_engine_output(output_name):
    """Persist a Feyman Engine output locally when its workspace is outside our fixed roots."""
    name = str(output_name or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not name or name in {".", ".."}:
        raise RuntimeError("Feyman Engine devolvió un nombre de salida no válido.")
    output_dir = DATA_DIR / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / name
    temporary = target.with_name(target.name + ".download")
    temporary.unlink(missing_ok=True)
    request = Request(f"{engine_url()}/api/v1/file/{quote(name, safe='')}")
    try:
        with urlopen(request, timeout=180) as response, temporary.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
        if not temporary.is_file() or temporary.stat().st_size <= 0:
            raise RuntimeError("Feyman Engine entregó un archivo vacío.")
        os.replace(temporary, target)
        return target
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _update_narration(operation_id, **changes):
    with NARRATION_LOCK:
        NARRATION_OPS.setdefault(operation_id, {}).update(changes)


def _run_voice_synthesis(job_id):
    with VOICE_JOB_LOCK:
        job = dict(VOICE_JOBS.get(job_id) or next((item for item in read_json(VOICE_JOBS_FILE, []) if item.get("id") == job_id), {}))
    if not job:
        return
    user_token = ACTIVE_USER.set(job.get("owner"))
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
    output = DATA_DIR / "outputs" / f"{job_id}_voice.wav"
    work_dir = DATA_DIR / "audio_voice_jobs" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    uses_maestro = False
    try:
        if _voice_cancelled(job_id):
            raise RuntimeError("Cancelado por solicitud del usuario.")
        voice_type = str(job.get("voice_type") or "clone")
        _update_voice_job(job_id, status="running", progress=3, phase="preparing", message="Preparando el diseño de voz…" if voice_type == "design" else "Preparando la referencia de voz…")
        model_id = str(job.get("model_id") or "omnivoice")
        if model_id == "omnivoice":
            if not omnivoice_ready():
                raise RuntimeError("OmniVoice aún no está instalado. Descárgalo desde el selector de modelo.")
            text_file = work_dir / "text.txt"
            text_file.write_text(job["text"], encoding="utf-8")
            if voice_type == "design":
                instruction_file = work_dir / "voice_design.txt"
                instruction_file.write_text(str(job.get("design_prompt") or ""), encoding="utf-8")
                command = [
                    str(OMNIVOICE_RUNTIME_DIR / ".venv" / "bin" / "python"),
                    str(ROOT / "scripts" / "omnivoice_design_worker.py"),
                    "--model-dir", str(OMNIVOICE_MODEL_DIR), "--instruction-file", str(instruction_file),
                    "--text-file", str(text_file), "--language", str(job.get("language") or "Spanish"),
                    "--seed", str(int(job.get("seed") or 0)), "--output", str(output),
                ]
            else:
                command = [
                    str(OMNIVOICE_RUNTIME_DIR / ".venv" / "bin" / "python"),
                    str(ROOT / "scripts" / "omnivoice_clone_worker.py"),
                    "--model-dir", str(OMNIVOICE_MODEL_DIR),
                    "--reference", job["reference_path"],
                    "--reference-text", str(job.get("reference_text") or ""),
                    "--text-file", str(text_file), "--language", str(job.get("language") or "Spanish"),
                    "--output", str(output),
                ]
                target_dur = float(job.get("target_duration") or 0)
                if target_dur > 0:
                    command.extend(["--target-duration", str(target_dur)])
            env = os.environ.copy()
            env.update({"CUDA_VISIBLE_DEVICES": str(int(job.get("gpu_id", 0))), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
            with VOICE_JOB_LOCK:
                VOICE_PROCESSES[job_id] = process
                cancel_now = job_id in VOICE_CANCEL_REQUESTS
            if cancel_now and process.poll() is None:
                process.terminate()
            logs = []
            if process.stdout:
                for line in process.stdout:
                    line = line.strip()
                    if line:
                        logs.append(line)
                        match = re.search(r"FEYMAN_PROGRESS\s+(\d+)\s+(.*)", line)
                        if match:
                            _update_voice_job(job_id, progress=int(match.group(1)), phase="synthesizing", message=match.group(2))
            result = process.wait(timeout=3600)
            if result != 0:
                raise RuntimeError(" | ".join(logs[-6:]) or "OmniVoice no pudo sintetizar el audio.")
        else:
            uses_maestro = True
            allowed = {item["id"] for item in audio_clone_models() if item.get("provider") == "maestro"}
            if model_id not in allowed:
                raise RuntimeError("El modelo elegido no admite clonación de voz.")
            model_type = model_id.removeprefix("maestro:")
            catalog_model = next((item for item in engine_audio_models() if item.get("maestro_model_type") == model_type), None)
            if not catalog_model:
                raise RuntimeError("El modelo ya no está disponible en el catálogo local de Feyman Engine.")
            if catalog_model.get("status") != "ready":
                _update_voice_job(job_id, phase="downloading", progress=8, message=f"Descargando {catalog_model['name']} en Feyman Engine…")
                engine_request(f"/api/v1/models/{model_type}/download", method="POST", timeout=20)
                deadline = time.time() + 3600
                while time.time() < deadline:
                    state = engine_request("/api/v1/models/downloads/status", timeout=10).get("downloads", {}).get(model_type, {})
                    if state.get("status") == "failed":
                        raise RuntimeError(state.get("error") or f"No se pudo descargar {catalog_model['name']}.")
                    if state.get("status") == "completed":
                        break
                    time.sleep(2)
            duration = max(3, min(3600, int(len(job["text"].split()) / 2.4) + 2))
            payload = {
                "model_type": model_type, "generation_mode": "audio", "image_mode": 0,
                "prompt": job["text"], "audio_prompt_type": "A", "audio_guide": job["reference_path"],
                "audio_guide2": "", "model_mode": ("es" if model_type == "chatterbox" and str(job.get("language") or "").lower().startswith("spanish") else "en" if model_type == "chatterbox" else str(job.get("language") or "auto").lower()),
                "duration_seconds": duration, "video_length": 0, "repeat_generation": 1,
                "tts_voice_count": 0, "seed": -1, "_client_submission_id": f"feymanfield-clone-{job_id}",
            }
            _update_voice_job(job_id, progress=18, phase="synthesizing", message=f"Sintetizando con {catalog_model['name']}…")
            submitted = engine_request("/api/v1/generate", method="POST", payload=payload, timeout=60)
            upstream_id = submitted.get("job_id")
            if not upstream_id:
                raise RuntimeError("Feyman Engine no devolvió un trabajo de audio.")
            _update_voice_job(job_id, upstream_job_id=upstream_id, progress=20, message="La voz se está generando…")
            while True:
                if _voice_cancelled(job_id):
                    with contextlib.suppress(Exception):
                        engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                    raise RuntimeError("Cancelado por solicitud del usuario.")
                state = engine_request(f"/api/v1/status/{upstream_id}", timeout=60)
                if state.get("status") in {"completed", "failed", "cancelled"}:
                    break
                _update_voice_job(job_id, progress=min(90, 20 + int(state.get("progress") or 0) * 0.7), message=state.get("message") or "La voz se está generando…")
                time.sleep(2)
            if state.get("status") != "completed":
                raise RuntimeError(state.get("error") or "Feyman Engine no pudo sintetizar el audio.")
            source = _find_engine_output(state.get("output_files"))
            if not source:
                raise RuntimeError("Feyman Engine terminó, pero no se encontró el archivo de audio.")
            subprocess.run(["ffmpeg", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(output)], capture_output=True, text=True, timeout=180, check=True)
            release_engine_model()
        if not output.is_file() or output.stat().st_size < 44:
            raise RuntimeError("No se creó un archivo de audio válido.")
        if model_id == "omnivoice":
            try:
                with wave.open(str(output), "rb") as generated:
                    duration = generated.getnframes() / max(1, generated.getframerate())
            except (OSError, wave.Error) as exc:
                raise RuntimeError("OmniVoice no produjo un WAV legible.") from exc
        else:
            probe = _ffprobe_binary()
            if not probe:
                raise RuntimeError("No se encontró FFprobe para validar el audio generado.")
            duration = float(subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(output)], capture_output=True, text=True, timeout=30, check=True).stdout.strip())
        register_output(output, job.get("owner"))
        _update_voice_job(job_id, status="completed", phase="completed", progress=100, message="Audio listo.", output_url=f"/api/outputs/{output.name}", output_path=str(output), duration_seconds=duration, completed_at=now())
    except Exception as exc:
        if uses_maestro:
            with contextlib.suppress(Exception):
                release_engine_model()
        if int(job.get("credit_cost", 0) or 0) and not job.get("credit_refunded"):
            change_credits(job.get("owner"), int(job["credit_cost"]), f"refund:audio:{job_id}", "Reembolso por síntesis de voz fallida")
            job["credit_refunded"] = True
        cancelled = _voice_cancelled(job_id)
        if cancelled:
            output.unlink(missing_ok=True)
        _update_voice_job(job_id, status="cancelled" if cancelled else "failed", phase="cancelled" if cancelled else "failed", progress=0,
                          message="Cancelado por solicitud del usuario." if cancelled else "La síntesis no terminó.",
                          error="" if cancelled else str(exc), completed_at=now(), credit_refunded=bool(job.get("credit_refunded")))
    finally:
        with VOICE_JOB_LOCK:
            VOICE_PROCESSES.pop(job_id, None)
            VOICE_CANCEL_REQUESTS.discard(job_id)
        ACTIVE_USER.reset(user_token)
        ACTIVE_GPU.reset(gpu_token)


def _run_music_generation(job_id):
    with MUSIC_JOB_LOCK:
        job = dict(MUSIC_JOBS.get(job_id) or next(
            (item for item in read_json(MUSIC_JOBS_FILE, []) if item.get("id") == job_id), {}
        ))
    if not job:
        return
    user_token = ACTIVE_USER.set(job.get("owner"))
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
    source = None
    output = None
    temporary = None
    try:
        _update_music_job(job_id, status="running", phase="synthesizing", progress=10,
                          message="Componiendo la música con ACE-Step…")
        payload = {
            "model_type": MUSIC_MODEL_ID,
            "style": job["prompt"],
            "lyrics": job["lyrics"] or "[Instrumental]",
            "instrumental": bool(job["instrumental"]),
            "duration_seconds": int(job["duration_requested"]),
            "seed": int(job["seed"]),
            "progress_id": f"ffmusic_{job_id}",
        }
        result = engine_request("/api/v1/director/generate-music", method="POST", payload=payload, timeout=1800)
        source = _find_engine_output([result.get("audio_path", ""), result.get("filename", "")])
        if not source:
            raise RuntimeError("Feyman Engine terminó, pero no devolvió un archivo de música descargable.")
        source = source.resolve(strict=True)
        allowed_roots = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
        if not any(root == source.parent or root in source.parents for root in allowed_roots):
            raise RuntimeError("La ruta de salida de Feyman Engine está fuera del almacenamiento de resultados permitido.")
        suffix = source.suffix.lower()
        if suffix not in {".wav", ".mp3", ".flac", ".ogg", ".m4a"}:
            raise RuntimeError("Feyman Engine devolvió un formato de audio no admitido.")
        output = DATA_DIR / "outputs" / f"{job_id}_music.wav"
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(f"{job_id}_music.normalizing.wav")
        ffmpeg = _ffmpeg_binary()
        if not ffmpeg:
            raise RuntimeError("No se encontró FFmpeg para normalizar la música generada.")
        subprocess.run(
            [str(ffmpeg), "-y", "-v", "error", "-i", str(source), "-vn",
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
             "-c:a", "pcm_s16le", str(temporary)],
            capture_output=True, text=True, timeout=180, check=True,
        )
        if not temporary.is_file() or temporary.stat().st_size < 128:
            raise RuntimeError("La música generada está vacía o incompleta.")
        os.replace(temporary, output)
        probe = _ffprobe_binary()
        if not probe:
            raise RuntimeError("No se encontró FFprobe para validar la música generada.")
        checked = subprocess.run(
            [str(probe), "-v", "error", "-select_streams", "a:0", "-show_entries",
             "stream=codec_type,sample_rate,channels:format=duration", "-of", "json", str(output)],
            capture_output=True, text=True, timeout=30, check=True,
        )
        metadata = json.loads(checked.stdout)
        streams = metadata.get("streams", [])
        duration = float(metadata.get("format", {}).get("duration") or 0)
        if (not streams or streams[0].get("codec_type") != "audio" or duration < 1
                or duration > int(job["duration_requested"]) + 1):
            raise RuntimeError("La salida de música no contiene una pista de audio con duración válida.")
        register_output(output, job.get("owner"))
        _update_music_job(job_id, status="completed", phase="completed", progress=100,
                          message="Música lista.", output_url=f"/api/outputs/{output.name}",
                          output_path=str(output), duration_seconds=duration, completed_at=now())
    except Exception as exc:
        if output:
            output.unlink(missing_ok=True)
        if temporary:
            temporary.unlink(missing_ok=True)
        if int(job.get("credit_cost", 0) or 0):
            change_credits(job.get("owner"), int(job["credit_cost"]),
                           f"refund:music:{job_id}", "Reembolso por generación de música fallida")
        _update_music_job(job_id, status="failed", phase="failed", progress=0,
                          message="No se pudo generar la música.", error=str(exc), completed_at=now())
    finally:
        with contextlib.suppress(Exception):
            release_engine_model()
        ACTIVE_USER.reset(user_token)
        ACTIVE_GPU.reset(gpu_token)


def _run_sound_effect_job(job_id):
    with SFX_JOB_LOCK:
        job = dict(SFX_JOBS.get(job_id) or next(
            (item for item in read_json(SFX_JOBS_FILE, []) if item.get("id") == job_id), {}
        ))
    if not job:
        return
    user_token = ACTIVE_USER.set(job.get("owner"))
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
    raw_path = DATA_DIR / "outputs" / f"{job_id}_sfx-source{'.mp4' if job.get('video_guide') else '.wav'}"
    output = DATA_DIR / "outputs" / f"{job_id}_sfx.wav"
    video_output = DATA_DIR / "outputs" / f"{job_id}_sfx-video.mp4"
    temporary = DATA_DIR / "outputs" / f"{job_id}_sfx.normalizing.wav"
    try:
        _update_sfx_job(job_id, status="running", phase="submitting", progress=2,
                        message="Enviando la solicitud de efectos a MMAudio…")
        payload = {
            "model_type": "mmaudio_sfx",
            "sfx_mode": True,
            "_mmaudio_variant": "v2",
            "generation_mode": "audio",
            "image_mode": 0,
            "prompt": job["prompt"],
            "MMAudio_prompt": job["prompt"],
            "MMAudio_neg_prompt": job.get("negative_prompt", ""),
            "duration_seconds": float(job["duration_requested"]),
            "seed": int(job["seed"]),
            "guidance_scale": float(job.get("guidance_scale", 4.5)),
            "num_inference_steps": 25,
            "_client_submission_id": f"ffsfx_{job_id}",
        }
        if job.get("video_guide"):
            payload["video_guide"] = job["video_guide"]
        submitted = engine_request("/api/v1/generate", method="POST", timeout=60, payload=payload)
        upstream_id = str(submitted.get("job_id") or "")
        if not upstream_id:
            raise RuntimeError("Feyman Engine no devolvió un identificador de trabajo para los efectos.")
        _update_sfx_job(job_id, upstream_job_id=upstream_id, phase="processing", progress=4,
                        message="MMAudio está preparando el modelo o generando el sonido…")
        timeouts = 0
        while True:
            try:
                status = engine_request(f"/api/v1/status/{quote(upstream_id)}", timeout=60)
                timeouts = 0
            except (TimeoutError, URLError, OSError) as exc:
                timeouts += 1
                if timeouts >= 10:
                    raise RuntimeError(f"Feyman Engine no respondió al consultar el progreso de MMAudio: {exc}") from exc
                time.sleep(2)
                continue
            upstream_status = str(status.get("status") or "").lower()
            if upstream_status in {"failed", "cancelled"}:
                raise RuntimeError(status.get("error") or status.get("message") or f"MMAudio terminó en estado {upstream_status}.")
            if upstream_status == "completed":
                output_files = status.get("output_files") or []
                wanted = ".mp4" if job.get("video_guide") else ".wav"
                filename = next((Path(str(item)).name for item in output_files if Path(str(item)).suffix.lower() == wanted), None)
                if not filename:
                    raise RuntimeError("MMAudio terminó sin entregar el archivo de sonido esperado.")
                _update_sfx_job(job_id, phase="validating", progress=92, message="Validando y preparando el audio…")
                request = Request(f"{engine_url()}/api/v1/file/{quote(filename, safe='')}")
                with urlopen(request, timeout=120) as response:
                    raw_bytes = response.read(256 * 1024 * 1024 + 1)
                if len(raw_bytes) > 256 * 1024 * 1024:
                    raise RuntimeError("La salida de MMAudio excede el límite de descarga de 256 MB.")
                if len(raw_bytes) < 128:
                    raise RuntimeError("MMAudio devolvió un archivo vacío o incompleto.")
                raw_path.parent.mkdir(parents=True, exist_ok=True)
                raw_path.write_bytes(raw_bytes)
                ffmpeg = _ffmpeg_binary()
                probe = _ffprobe_binary()
                if not ffmpeg or not probe:
                    raise RuntimeError("No están disponibles FFmpeg y FFprobe para validar el audio generado.")
                if job.get("video_guide"):
                    source_for_audio = raw_path
                    audio_input_args = ["-i", str(source_for_audio)]
                else:
                    source_for_audio = raw_path
                    audio_input_args = ["-i", str(source_for_audio)]
                subprocess.run(
                    [str(ffmpeg), "-y", "-v", "error", *audio_input_args, "-vn",
                     "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
                     "-c:a", "pcm_s16le", str(temporary)],
                    capture_output=True, text=True, timeout=180, check=True,
                )
                if not temporary.is_file() or temporary.stat().st_size < 128:
                    raise RuntimeError("FFmpeg no produjo una pista de efectos válida.")
                probe_result = subprocess.run(
                    [str(probe), "-v", "error", "-select_streams", "a:0", "-show_entries",
                     "stream=codec_type,sample_rate,channels:format=duration", "-of", "json", str(temporary)],
                    capture_output=True, text=True, timeout=30, check=True,
                )
                metadata = json.loads(probe_result.stdout)
                streams = metadata.get("streams", [])
                audio_duration = float(metadata.get("format", {}).get("duration") or 0)
                target_duration = float(job.get("source_duration") or job["duration_requested"])
                if (not streams or streams[0].get("codec_type") != "audio" or audio_duration < 0.5
                        or audio_duration > target_duration + 1.0):
                    raise RuntimeError("La pista de efectos no tiene una duración o un stream de audio válidos.")
                os.replace(temporary, output)
                register_output(output, job.get("owner"))
                video_url = None
                if job.get("video_guide"):
                    subprocess.run(
                        [str(ffmpeg), "-y", "-v", "error", "-i", str(raw_path),
                         "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy",
                         "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                         "-movflags", "+faststart", str(video_output)],
                        capture_output=True, text=True, timeout=180, check=True,
                    )
                    if not video_output.is_file() or video_output.stat().st_size < 1024:
                        raise RuntimeError("La salida sincronizada de video está vacía.")
                    video_probe = subprocess.run(
                        [str(probe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                         "stream=codec_type,width,height:format=duration", "-of", "json", str(video_output)],
                        capture_output=True, text=True, timeout=30, check=True,
                    )
                    video_info = json.loads(video_probe.stdout)
                    if not video_info.get("streams") or float(video_info.get("format", {}).get("duration") or 0) < audio_duration - 0.1:
                        raise RuntimeError("El MP4 sincronizado no contiene un video de duración válida.")
                    register_output(video_output, job.get("owner"))
                    video_url = f"/api/outputs/{video_output.name}"
                _update_sfx_job(job_id, status="completed", phase="completed", progress=100,
                                message="Efectos de sonido listos.", output_url=f"/api/outputs/{output.name}",
                                video_url=video_url, output_path=str(output), video_output_path=str(video_output) if video_url else None,
                                duration_seconds=audio_duration, completed_at=now())
                return
            display = _live_generation_display(job, status)
            _update_sfx_job(job_id, phase=display.get("reported_phase", "processing"),
                            progress=display["progress"], message=display["message"])
            time.sleep(2)
    except Exception as exc:
        for path in (raw_path, output, video_output, temporary):
            path.unlink(missing_ok=True)
        if int(job.get("credit_cost", 0) or 0):
            change_credits(job.get("owner"), int(job["credit_cost"]), f"refund:sfx:{job_id}", "Reembolso por generación de efectos fallida")
        _update_sfx_job(job_id, status="failed", phase="failed", progress=0,
                        message="No se pudieron generar los efectos de sonido.", error=str(exc), completed_at=now())
    finally:
        ACTIVE_USER.reset(user_token)
        ACTIVE_GPU.reset(gpu_token)


def _run_revoice_job(job_id):
    job = _get_revoice_job(job_id, next((item.get("owner") for item in read_json(REVOICE_JOBS_FILE, []) if item.get("id") == job_id), None))
    if not job:
        with REVOICE_JOB_LOCK:
            job = dict(REVOICE_JOBS.get(job_id) or {})
    if not job:
        return
    user_token = ACTIVE_USER.set(job.get("owner"))
    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
    output = DATA_DIR / "outputs" / f"{job_id}_revoiced.mp4"
    try:
        _update_revoice_job(job_id, status="running", phase="submitting", progress=2,
                            message="Enviando el video a SeedVC…")
        submitted = engine_request("/api/v1/tools/revoice", method="POST", timeout=60, payload={
            "video_path": job["video_path"], "voice_ref_paths": [job["voice_ref_path"]],
            "mode": "single", "diffusion_steps": int(job["diffusion_steps"]),
            "cfg_rate": float(job["cfg_rate"]),
        })
        upstream_id = str(submitted.get("job_id") or "")
        if not upstream_id:
            raise RuntimeError("Feyman Engine no devolvió un identificador para Revoice.")
        _update_revoice_job(job_id, upstream_job_id=upstream_id, phase="processing", progress=4,
                            message="SeedVC está preparando el modelo y convirtiendo la voz…")
        timeouts = 0
        while True:
            current = _get_revoice_job(job_id, job.get("owner")) or {}
            if current.get("cancel_requested"):
                try:
                    engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                except Exception:
                    pass
            try:
                state = engine_request(f"/api/v1/status/{quote(upstream_id)}", timeout=30)
                timeouts = 0
            except (TimeoutError, URLError, OSError) as exc:
                timeouts += 1
                if timeouts >= 10:
                    raise RuntimeError(f"Feyman Engine no responde al consultar Revoice: {exc}") from exc
                time.sleep(2)
                continue
            status = str(state.get("status") or "").lower()
            if status == "completed":
                files = state.get("output_files") or []
                filename = next((Path(str(item)).name for item in files if Path(str(item)).suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}), None)
                if not filename:
                    raise RuntimeError("SeedVC terminó sin entregar un video de salida.")
                _update_revoice_job(job_id, phase="validating", progress=92, message="Validando el video con la voz convertida…")
                request = Request(f"{engine_url()}/api/v1/file/{quote(filename, safe='')}")
                with urlopen(request, timeout=120) as response:
                    content = response.read(512 * 1024 * 1024 + 1)
                if len(content) > 512 * 1024 * 1024 or len(content) < 1024:
                    raise RuntimeError("El video convertido está vacío o supera el límite de 512 MB.")
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(content)
                probe = _ffprobe_binary()
                if not probe:
                    raise RuntimeError("FFprobe no está disponible para validar el video revoiceado.")
                result = subprocess.run([str(probe), "-v", "error", "-show_entries", "stream=codec_type,width,height,codec_name:format=duration", "-of", "json", str(output)], capture_output=True, text=True, timeout=30, check=True)
                media = json.loads(result.stdout)
                streams = media.get("streams", [])
                video = next((item for item in streams if item.get("codec_type") == "video"), None)
                audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
                duration = float(media.get("format", {}).get("duration") or 0)
                if not video or not audio or not math.isfinite(duration) or duration <= 0:
                    raise RuntimeError("El resultado no contiene pistas de video y audio válidas.")
                register_output(output.name, job.get("owner"))
                _update_revoice_job(job_id, status="completed", phase="completed", progress=100,
                                    message="La voz del video está lista.", output_url=f"/api/outputs/{output.name}",
                                    duration_seconds=duration, completed_at=now())
                return
            if status in {"failed", "cancelled"}:
                if status == "cancelled":
                    _update_revoice_job(job_id, cancel_requested=True)
                raise RuntimeError(state.get("error") or state.get("message") or f"SeedVC terminó en estado {status}.")
            _update_revoice_job(job_id, phase=state.get("phase") or "processing",
                                progress=max(4, min(90, int(state.get("progress", 5) or 5))),
                                message=state.get("message") or "SeedVC está convirtiendo la voz…")
            time.sleep(2)
    except Exception as exc:
        output.unlink(missing_ok=True)
        current = _get_revoice_job(job_id, job.get("owner")) or {}
        if int(job.get("credit_cost", 0) or 0) and not current.get("refunded"):
            change_credits(job.get("owner"), int(job["credit_cost"]), f"refund:revoice:{job_id}", "Reembolso por Revoice fallido")
        _update_revoice_job(job_id, status="cancelled" if current.get("cancel_requested") else "failed",
                            phase="failed", progress=0, message="No se pudo cambiar la voz del video.",
                            error=str(exc), refunded=True, completed_at=now())
    finally:
        ACTIVE_USER.reset(user_token)
        ACTIVE_GPU.reset(gpu_token)


def _update_video(operation_id, **changes):
    with VIDEO_LOCK:
        VIDEO_OPS.setdefault(operation_id, {}).update({**changes, "updated_at": time.time()})
        write_json(VIDEO_JOB_FILE, list(VIDEO_OPS.values()))


def _load_video_ops():
    with VIDEO_LOCK:
        for item in read_json(VIDEO_JOB_FILE, []):
            if item.get("id"):
                VIDEO_OPS[item["id"]] = item


def _video_file_response(operation_id, filename):
    root = (DATA_DIR / "video_jobs" / operation_id).resolve()
    target = (root / Path(filename).name).resolve()
    if root not in target.parents or not target.is_file():
        return None
    return target


def _short_clip_durations(audio_duration_seconds, fps=24, seconds_per_clip=10):
    """Allocate frame-aligned ~10s shots whose total matches narration."""
    duration = float(audio_duration_seconds)
    if not math.isfinite(duration) or duration < 3:
        raise ValueError("La narración debe durar al menos 3 segundos para crear el video.")
    # Round up to a frame so the video can never end before its audio.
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
        raise ValueError("No se pudo repartir la duración entre clips válidos de 3 a 20 segundos.")
    durations = [count / fps for count in frames]
    durations[-1] += total_frames / fps - sum(durations)
    return durations


def _run_short_video(operation_id, clips, narration_audio_path, duration, long_form=False, video_backend="h3"):
    if operation_id in VIDEO_ACTIVE:
        return
    VIDEO_ACTIVE.add(operation_id)
    work_dir = DATA_DIR / "video_jobs" / operation_id
    work_dir.mkdir(parents=True, exist_ok=True)
    normalized = []
    saved = VIDEO_OPS.get(operation_id, {})
    video_backend = str(saved.get("video_backend") or video_backend or "h3").strip().lower()
    clip_statuses = list(saved.get("clip_statuses") or [{"status": "pending", "progress": 0} for _ in clips])
    while len(clip_statuses) < len(clips):
        clip_statuses.append({"status": "pending", "progress": 0})
    try:
        if not Path(narration_audio_path).is_file():
            raise RuntimeError("No se encontró la narración clonada")
        measured_duration = _measure_audio_duration(narration_audio_path)
        clip_durations = _short_clip_durations(measured_duration)
        if len(clips) != len(clip_durations):
            raise RuntimeError("Las imágenes no coinciden con la duración de la narración. Vuelve a generar las instrucciones después del audio.")
        clips = [{**clip, "duration": clip_duration} for clip, clip_duration in zip(clips, clip_durations)]
        long_form = bool(long_form or saved.get("long_form"))
        model_type = str(saved.get("video_model") or ("ltx2_25" if video_backend == "ltx25" else ("minimax_h3_dwd" if video_backend == "h3_dwd" else "minimax_h3_fused_turbo")))
        is_ltx_model = model_type.lower().startswith("ltx")
        resolution = str(saved.get("resolution") or ("720p" if is_ltx_model else "480p"))
        frame_size = ((1280, 720) if (is_ltx_model or resolution == "720p") else (848, 480)) if long_form else ((720, 1280) if resolution == "720p" else (480, 864))
        aspect_ratio = "16:9" if long_form else "9:16"
        _update_video(operation_id, long_form=long_form, duration=measured_duration, audio_duration_seconds=measured_duration, clips=clips)
        model_id = f"maestro:{model_type}"
        model = model_by_id(model_id)
        if not model:
            raise RuntimeError("LTX-2.5 Distilled no está disponible en Feyman Engine" if video_backend == "ltx25" else "H3 Fused 4-Step no está disponible en Feyman Engine")
        model_name = model.get("name") or ("LTX-2.5 Distilled" if video_backend == "ltx25" else "H3 Fused 4-Step")
        selected_loras = list(saved.get("selected_loras") or [])
        rtx_scale = RTX_VIDEO_UPSCALE_METHODS.get(f"rtx_vsr_{saved.get('rtx_video_super_resolution')}") if saved.get("rtx_video_super_resolution") else None
        for index, clip in enumerate(clips):
            if VIDEO_OPS.get(operation_id, {}).get("cancel_requested"):
                raise RuntimeError("Generación cancelada por el usuario.")
            normalized_path = work_dir / f"clip_{index + 1:02d}.mp4"
            if normalized_path.is_file() and clip_statuses[index].get("status") == "completed":
                normalized.append(normalized_path)
                continue
            image = _find_engine_output([clip.get("image_path")])
            if not image:
                raise RuntimeError(f"No se encontró la imagen del clip {index + 1}")
            video_job = {
                "id": f"{operation_id}-clip-{index + 1}", "prompt": str(clip.get("video_prompt") or clip.get("prompt") or ""),
                "model_id": model_id, "model_name": model_name, "kind": "video",
                "profile_id": "h3_fused_4step" if model_type == "minimax_h3_fused_turbo" else "", "mode": "Image2Video",
                "ltx25_video_vae": saved.get("ltx25_video_vae", "nad"), "ratio": aspect_ratio, "resolution": resolution, "duration": max(1, float(clip.get("duration", 10))),
                "references": [str(image)], "loras": selected_loras, "status": "queued", "progress": 0, "created_at": now(),
                "keep_model_loaded_after_generation": not bool(rtx_scale),
            }
            clip_started_at = time.time()
            clip_statuses[index] = {"status": "running", "progress": 0, "started_at": clip_started_at, "elapsed_seconds": 0}
            engine_label = model.get("name") or model_type
            _update_video(operation_id, phase="generating_video", message=f"Generando clip {index + 1}/{len(clips)} con {engine_label}…", progress=int(index * 80 / max(1, len(clips))), current_clip=index + 1, total_clips=len(clips), clip_statuses=clip_statuses)
            def report_clip(progress, message, clip_index=index):
                clip_progress = int(progress or 0)
                window_match = re.search(r"Sliding Window\s+(\d+)\s*/\s*(\d+)", str(message or ""), re.IGNORECASE)
                if window_match:
                    window_index = int(window_match.group(1))
                    window_total = max(1, int(window_match.group(2)))
                    clip_progress = max(clip_progress, int((window_index - 1) * 100 / window_total))
                clip_statuses[clip_index] = {"status": "running", "progress": clip_progress, "message": message, "started_at": clip_started_at, "elapsed_seconds": max(0, time.time() - clip_started_at)}
                overall = int(((clip_index + min(1, float(clip_progress) / 100)) / max(1, len(clips))) * 80)
                _update_video(operation_id, progress=overall, current_clip=clip_index + 1, total_clips=len(clips), clip_statuses=clip_statuses, message=message)
            output = None
            last_clip_err = None
            for clip_attempt in range(3):
                if VIDEO_OPS.get(operation_id, {}).get("cancel_requested"):
                    raise RuntimeError("Generación cancelada por el usuario.")
                if clip_attempt > 0:
                    video_job.update({"status": "queued", "progress": 0, "error": None, "output_files": []})
                    _update_video(operation_id, phase="generating_video", message=f"Reintentando clip {index + 1}/{len(clips)} (intento {clip_attempt + 1}/3)…", current_clip=index + 1, total_clips=len(clips))
                    with contextlib.suppress(Exception):
                        release_engine_model()
                    time.sleep(3)
                with VIDEO_JOB_TASKS_LOCK:
                    VIDEO_JOB_TASKS[video_job["id"]] = video_job
                try:
                    run_engine_job(video_job, model, progress_callback=report_clip)
                finally:
                    with VIDEO_JOB_TASKS_LOCK:
                        VIDEO_JOB_TASKS.pop(video_job["id"], None)
                if VIDEO_OPS.get(operation_id, {}).get("cancel_requested"):
                    raise RuntimeError("Generación cancelada por el usuario.")
                if video_job.get("status") == "completed" and video_job.get("output_files"):
                    output = _find_engine_output(video_job["output_files"])
                    if output:
                        break
                last_clip_err = video_job.get("error") or f"No se encontró el MP4 del clip {index + 1}"
            if not output:
                raise RuntimeError(last_clip_err or f"Falló el clip {index + 1}")
            exact_duration = float(clip["duration"])
            width, height = frame_size
            vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop_duration={exact_duration:.6f},trim=duration={exact_duration:.6f},setpts=PTS-STARTPTS"
            clip_fps = "24" if (model_type.startswith("ltx2_25") or model_type == "ltx2_22B_10eros_v14_gguf_q4_k_m" or not is_ltx_model) else "25"
            subprocess.run(["ffmpeg", "-y", "-i", str(output), "-an", "-vf", vf, "-t", f"{exact_duration:.6f}", "-r", clip_fps, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(normalized_path)], capture_output=True, text=True, timeout=300, check=True)
            if rtx_scale:
                clip_statuses[index].update({"status": "upscaling", "progress": 0, "message": "Preparando RTX Super Resolution…", "rtx_postprocess_status": "running"})
                _update_video(operation_id, clip_statuses=clip_statuses, current_clip=index + 1,
                              total_clips=len(clips), message=f"Aplicando RTX Super Resolution al segmento {index + 1}/{len(clips)}…")
                _update_video(operation_id, phase="rtx_upscaling", message=f"Aplicando RTX Super Resolution {rtx_scale:g}× al segmento {index + 1}/{len(clips)}…")
                rtx_warning = _apply_short_rtx_vsr_with_fallback(normalized_path, rtx_scale, frame_size, {
                    "id":f"{operation_id}-rtx-{index+1}", "gpu_id":saved.get("gpu_id", 0),
                    "video_operation_id":operation_id, "video_operation_clip_index":index,
                    "video_operation_total_clips":len(clips), "video_operation_clip_statuses":clip_statuses,
                })
            else:
                rtx_warning = ""
            normalized.append(normalized_path)
            clip_elapsed = max(0, time.time() - clip_started_at)
            clip_statuses[index].update({"status":"completed", "progress":100, "completed_at": time.time(), "elapsed_seconds": clip_elapsed, "output_url":f"/api/youtube/shorts/video/{operation_id}/clip_{index + 1:02d}.mp4", "rtx_postprocess_status":"fallback" if rtx_warning else ("completed" if rtx_scale else "disabled")})
            if rtx_warning:
                clip_statuses[index]["rtx_postprocess_warning"] = rtx_warning
            _update_video(operation_id, clip_statuses=clip_statuses)
        if VIDEO_OPS.get(operation_id, {}).get("cancel_requested"):
            raise RuntimeError("Generación cancelada por el usuario.")
        release_engine_model()
        if saved.get("defer_assembly") and not long_form:
            _update_video(
                operation_id, status="awaiting_approval", phase="awaiting_approval",
                message="Clips listos para revisar. Acepta cuando quieras ensamblar el Short final.",
                progress=90, clips=clips, clip_statuses=clip_statuses,
            )
            return
        _update_video(operation_id, phase="assembling", message="Uniendo clips y narración…", progress=85)
        concat_list = work_dir / "clips.txt"
        concat_list.write_text("".join(f"file '{path}'\n" for path in normalized), encoding="utf-8")
        joined = work_dir / "joined.mp4"
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(joined)], capture_output=True, text=True, timeout=300, check=True)
        final = DATA_DIR / "outputs" / f"{operation_id}_{'long' if long_form else 'short'}_final.mp4"
        final.parent.mkdir(parents=True, exist_ok=True)
        # Never alter voice speed; if concatenated video runs longer than audio,
        # trim excess video to fit the audio (keeping a 1-frame safety margin).
        mux_cmd = ["ffmpeg", "-y", "-i", str(joined), "-i", str(narration_audio_path), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{measured_duration + 0.042:.6f}", str(final)]
        subprocess.run(mux_cmd, capture_output=True, text=True, timeout=300, check=True)
        final_probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration", "-of", "json", str(final)], capture_output=True, text=True, timeout=30, check=True)
        final_media = json.loads(final_probe.stdout or "{}")
        streams = final_media.get("streams", [])
        video_stream = next((item for item in streams if item.get("codec_type") == "video"), None)
        audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), None)
        video_duration = float((video_stream or {}).get("duration") or final_media.get("format", {}).get("duration") or 0)
        audio_duration = float((audio_stream or {}).get("duration") or 0)
        if not video_stream or not audio_stream or video_duration + 0.01 < measured_duration or audio_duration + 0.02 < measured_duration:
            raise RuntimeError(f"El MP4 truncó la narración: video={video_duration:.3f}s, audio={audio_duration:.3f}s, esperado={measured_duration:.3f}s.")
        clean_backup = DATA_DIR / "outputs" / f"{operation_id}_{'long' if long_form else 'short'}_clean.mp4"
        try:
            shutil.copy2(final, clean_backup)
        except Exception:
            pass
        lt_cfg = normalize_lower_third_config(saved.get("lower_third"))
        if lt_cfg.get("enabled"):
            _update_video(operation_id, phase="assembling", message="Aplicando Lower Third animado (CPU)…", progress=96)
            ffmpeg_bin = str(_ffmpeg_binary() or "ffmpeg")
            ffprobe_bin = str(_ffprobe_binary() or "ffprobe")
            apply_lower_third_to_video(clean_backup if clean_backup.is_file() else final, final, lt_cfg, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin)
        register_output(final, saved.get("owner"))
        _update_video(operation_id, status="completed", phase="completed", message="Video final listo", progress=100, output_url=f"/api/outputs/{final.name}", output_path=str(final), clean_output_path=str(clean_backup))
    except Exception as exc:
        saved = VIDEO_OPS.get(operation_id, {})
        if int(saved.get("credit_cost", 0) or 0) > 0 and not saved.get("credit_refunded"):
            refund_attempt = int(saved.get("credit_attempt", 0) or 0)
            refund_suffix = f":{refund_attempt}" if refund_attempt else ""
            change_credits(saved.get("owner"), int(saved["credit_cost"]), f"refund:short-video:{operation_id}{refund_suffix}", "Reembolso por video fallido")
            _update_video(operation_id, credit_refunded=True)
        cancelled = bool(saved.get("cancel_requested"))
        failed_statuses = list(saved.get("clip_statuses") or clip_statuses)
        failed_index = max(0, min(len(failed_statuses) - 1, int(saved.get("current_clip", 1) or 1) - 1)) if failed_statuses else -1
        if failed_index >= 0 and failed_statuses[failed_index].get("status") in {"running", "upscaling"}:
            failed_statuses[failed_index] = {**failed_statuses[failed_index], "status":"failed", "progress":0, "message":"Falló este segmento.", "error":str(exc)}
        for index in range(failed_index + 1, len(failed_statuses)):
            if failed_statuses[index].get("status") == "pending":
                failed_statuses[index] = {**failed_statuses[index], "status":"skipped", "message":"No se inició porque falló un segmento anterior."}
        _update_video(operation_id, status="cancelled" if cancelled else "failed", phase="cancelled" if cancelled else "failed",
                      message="Cancelado por solicitud del usuario." if cancelled else "Falló la generación del video",
                      progress=0 if cancelled else int(saved.get("progress", 0) or 0), error="" if cancelled else str(exc), clip_statuses=failed_statuses)
    finally:
        VIDEO_ACTIVE.discard(operation_id)


def _run_short_recovery_queue():
    """Resume explicitly requested failed Shorts one at a time after restart."""
    while True:
        candidates = sorted(
            (
                operation for operation in list(VIDEO_OPS.values())
                if operation.get("recovery_requested")
                and operation.get("status") not in {"completed", "cancelled"}
            ),
            key=lambda operation: int(operation.get("recovery_order", 0) or 0),
        )
        if not candidates:
            return
        if VIDEO_ACTIVE:
            time.sleep(5)
            continue
        operation = candidates[0]
        operation_id = operation["id"]
        attempts = int(operation.get("recovery_attempts", 0) or 0) + 1
        statuses = list(operation.get("clip_statuses") or [])
        work_dir = DATA_DIR / "video_jobs" / operation_id
        for index, status in enumerate(statuses):
            clip_path = work_dir / f"clip_{index + 1:02d}.mp4"
            if status.get("status") != "completed" or not clip_path.is_file():
                statuses[index] = {"status": "pending", "progress": 0}
        _update_video(
            operation_id,
            status="queued", phase="queued", progress=0, error="",
            message=f"Recuperando Short incompleto · intento {attempts}…",
            cancel_requested=False, recovery_attempts=attempts,
            clip_statuses=statuses,
        )
        _run_short_video(
            operation_id,
            operation.get("clips") or [],
            operation.get("narration_audio_path") or "",
            operation.get("duration", 90),
            operation.get("long_form", False),
            operation.get("video_backend", "h3"),
        )
        current = VIDEO_OPS.get(operation_id, {})
        if current.get("status") == "completed":
            _update_video(operation_id, recovery_requested=False, recovery_completed_at=now())
        elif attempts >= 5:
            _update_video(
                operation_id, recovery_requested=False,
                recovery_exhausted=True,
                message="La recuperación automática agotó 5 intentos.",
            )
        else:
            time.sleep(10)


def _run_long_video_clip(operation_id, image_path, prompt, duration, video_backend="h3"):
    VIDEO_ACTIVE.add(operation_id)
    work_dir = DATA_DIR / "video_jobs" / operation_id
    work_dir.mkdir(parents=True, exist_ok=True)
    output = work_dir / "clip_01.mp4"
    try:
        image = _find_engine_output([image_path])
        if not image:
            raise RuntimeError("No se encontró la imagen de esta escena.")
        video_backend = str(VIDEO_OPS.get(operation_id, {}).get("video_backend") or video_backend or "h3").strip().lower()
        model_id = "maestro:ltx2_25" if video_backend == "ltx25" else ("maestro:minimax_h3_dwd" if video_backend == "h3_dwd" else "maestro:minimax_h3_fused_turbo")
        model = model_by_id(model_id)
        if not model:
            raise RuntimeError("LTX-2.5 Distilled no está disponible en Feyman Engine." if video_backend == "ltx25" else ("MiniMax H3 DWD no está disponible." if video_backend == "h3_dwd" else "H3 Fused 4-Step no está disponible en Feyman Engine."))
        model_name = model.get("name") or ("LTX-2.5 Distilled" if video_backend == "ltx25" else ("MiniMax H3 DWD · 0% VAE" if video_backend == "h3_dwd" else "H3 Fused 4-Step"))
        resolution = "720p" if video_backend in {"ltx25", "h3_dwd"} else "480p"
        engine_label = "LTX-2.5 Distilled" if video_backend == "ltx25" else ("MiniMax H3 DWD · 0% VAE" if video_backend == "h3_dwd" else "H3 Fused 4-Step")
        clip_statuses = [{"status": "running", "progress": 0}]
        _update_video(operation_id, phase="generating_video", message=f"Generando clip individual con {engine_label}…", progress=5, current_clip=1, total_clips=1, clip_statuses=clip_statuses)
        job = {
            "id": f"{operation_id}-clip-1", "prompt": prompt,
            "model_id": model_id, "model_name": model_name,
            "kind": "video", "profile_id": "h3_fused_4step" if video_backend == "h3" else "", "mode": "Image2Video",
            "ltx25_video_vae": "fast", "ratio": "16:9", "resolution": resolution, "duration": duration, "references": [str(image)],
            "status": "queued", "progress": 0, "created_at": now(),
        }
        def report_clip(progress, message):
            clip_statuses[0] = {"status": "running", "progress": int(progress or 0), "message": message}
            _update_video(operation_id, progress=max(5, min(90, int(progress or 0))), message=message or f"{engine_label} genera el clip…", clip_statuses=clip_statuses)
        run_engine_job(job, model, progress_callback=report_clip)
        if job.get("status") != "completed" or not job.get("output_files"):
            raise RuntimeError(job.get("error") or "H3 no produjo el clip.")
        source = _find_engine_output(job["output_files"])
        if not source:
            raise RuntimeError("H3 terminó, pero no se encontró el MP4 del clip.")
        ffmpeg = _ffmpeg_binary()
        if not ffmpeg:
            raise RuntimeError("No se encontró FFmpeg para preparar el clip horizontal.")
        width, height = (1280, 720) if video_backend in {"ltx25", "h3_dwd"} else (848, 480)
        vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop_duration={duration:.6f},trim=duration={duration:.6f},setpts=PTS-STARTPTS"
        subprocess.run([str(ffmpeg), "-y", "-i", str(source), "-an", "-vf", vf, "-t", f"{duration:.6f}", "-r", "24", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(output)], capture_output=True, text=True, timeout=300, check=True)
        ffprobe = _ffprobe_binary()
        probe = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "stream=codec_type,width,height,duration", "-of", "json", str(output)], capture_output=True, text=True, timeout=30, check=True)
        video = next((stream for stream in json.loads(probe.stdout or "{}").get("streams", []) if stream.get("codec_type") == "video"), None)
        if not video or int(video.get("width", 0)) != width or int(video.get("height", 0)) != height:
            raise RuntimeError("El clip individual no pasó la validación de resolución horizontal.")
        clip_url = f"/api/youtube/shorts/video/{operation_id}/clip_01.mp4"
        clip_statuses[0] = {"status": "completed", "progress": 100, "output_url": clip_url}
        _update_video(operation_id, status="completed", phase="completed", message=f"Clip {engine_label} listo · 16:9", progress=100, clip_statuses=clip_statuses, output_url=clip_url, output_path=str(output))
    except Exception as exc:
        saved = VIDEO_OPS.get(operation_id, {})
        if int(saved.get("credit_cost", 0) or 0) and not saved.get("credit_refunded"):
            change_credits(saved.get("owner"), int(saved["credit_cost"]), f"refund:long-video-clip:{operation_id}", "Reembolso por clip de video fallido")
            _update_video(operation_id, credit_refunded=True)
        output.unlink(missing_ok=True)
        _update_video(operation_id, status="failed", phase="failed", message="No se pudo generar el clip de video.", progress=100, error=str(exc), clip_statuses=[{"status": "failed", "progress": 0, "error": str(exc)}])
    finally:
        VIDEO_ACTIVE.discard(operation_id)


def _assemble_short_video_output(operation_id):
    saved = VIDEO_OPS.get(operation_id, {})
    clips = list(saved.get("clips") or [])
    narration = str(saved.get("narration_audio_path") or "")
    work_dir = DATA_DIR / "video_jobs" / operation_id
    paths = [work_dir / f"clip_{index + 1:02d}.mp4" for index in range(len(clips))]
    if not clips or not Path(narration).is_file() or any(not path.is_file() for path in paths):
        raise RuntimeError("Faltan clips o narración para volver a ensamblar el Short.")
    concat = work_dir / "clips_regenerated.txt"
    concat.write_text("".join(f"file '{path}'\n" for path in paths), encoding="utf-8")
    joined = work_dir / "joined_regenerated.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(joined)], capture_output=True, text=True, timeout=600, check=True)
    final = DATA_DIR / "outputs" / f"{operation_id}_short_final.mp4"
    temporary = DATA_DIR / "outputs" / f"{operation_id}_short_final_rebuilt.mp4"
    temporary.parent.mkdir(parents=True, exist_ok=True)
    expected = _measure_audio_duration(narration)
    subprocess.run(["ffmpeg", "-y", "-i", str(joined), "-i", narration, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{expected + 0.042:.6f}", str(temporary)], capture_output=True, text=True, timeout=600, check=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration", "-of", "json", str(temporary)], capture_output=True, text=True, timeout=45, check=True)
    streams = json.loads(probe.stdout or "{}").get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    if not video or not audio or float(video.get("duration") or 0) + .01 < expected or float(audio.get("duration") or 0) + .02 < expected:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("El video reconstruido no cubre toda la narración.")
    os.replace(temporary, final)
    clean_backup = DATA_DIR / "outputs" / f"{operation_id}_short_clean.mp4"
    try:
        shutil.copy2(final, clean_backup)
    except Exception:
        pass
    lt_cfg = normalize_lower_third_config(saved.get("lower_third"))
    if lt_cfg.get("enabled"):
        _update_video(operation_id, phase="assembling", message="Aplicando Lower Third animado (CPU)…", progress=97)
        ffmpeg_bin = str(_ffmpeg_binary() or "ffmpeg")
        ffprobe_bin = str(_ffprobe_binary() or "ffprobe")
        apply_lower_third_to_video(clean_backup if clean_backup.is_file() else final, final, lt_cfg, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin)
    register_output(final, saved.get("owner"))
    output_url = f"/api/outputs/{final.name}"
    _update_video(operation_id, status="completed", phase="completed", message="Video final actualizado", progress=100, output_url=output_url, output_path=str(final), clean_output_path=str(clean_backup), rebuilt_at=now())
    return output_url


def _run_approved_short_assembly(operation_id):
    if operation_id in VIDEO_ACTIVE:
        return
    VIDEO_ACTIVE.add(operation_id)
    try:
        _update_video(operation_id, status="assembling", phase="assembling", message="Ensamblando el Short aprobado…", progress=95, error="")
        _assemble_short_video_output(operation_id)
    except Exception as exc:
        _update_video(operation_id, status="awaiting_approval", phase="awaiting_approval", message="No se pudo ensamblar. Revisa los clips y vuelve a aceptar.", error=str(exc), progress=90)
    finally:
        VIDEO_ACTIVE.discard(operation_id)


def _run_short_clip_regeneration(operation_id, source_operation_id, clip_index, image_path, prompt, duration):
    VIDEO_ACTIVE.add(operation_id)
    work_dir = DATA_DIR / "video_jobs" / operation_id
    work_dir.mkdir(parents=True, exist_ok=True)
    temporary_clip = work_dir / "clip_regenerated.mp4"
    clip_committed = False
    try:
        original = VIDEO_OPS.get(source_operation_id, {})
        video_backend = str(original.get("video_backend") or "h3")
        model_type = str(original.get("video_model") or ("ltx2_25" if video_backend == "ltx25" else ("minimax_h3_dwd" if video_backend == "h3_dwd" else "minimax_h3_fused_turbo")))
        model_id = f"maestro:{model_type}"
        model = model_by_id(model_id)
        model_name = model.get("name") if model else model_type
        resolution = str(original.get("resolution") or ("720p" if video_backend == "ltx25" else "480p"))
        width, height = (720, 1280) if resolution == "720p" else (480, 864)
        image = _find_engine_output([image_path])
        if not image or not model:
            raise RuntimeError(f"No se encontró la imagen de referencia o {model_name}.")
        statuses = [{"status": "running", "progress": 0}]
        _update_video(operation_id, phase="generating_video", message=f"Regenerando clip vertical con {model_name}…", progress=3, current_clip=1, total_clips=1, clip_statuses=statuses)
        job = {"id": f"{operation_id}-clip-1", "prompt": prompt, "model_id": model_id, "model_name": model_name, "kind": "video", "profile_id": "h3_fused_4step" if model_type == "minimax_h3_fused_turbo" else "", "mode": "Image2Video", "ltx25_video_vae": original.get("ltx25_video_vae", "nad"), "ratio": "9:16", "resolution": resolution, "duration": duration, "references": [str(image)], "loras":list(original.get("selected_loras") or []), "status": "queued", "progress": 0, "created_at": now()}
        def report_clip(progress, message):
            statuses[0] = {"status": "running", "progress": int(progress or 0), "message": message}
            _update_video(operation_id, progress=max(3, min(85, int(progress or 0))), message=message or "H3 genera el clip…", clip_statuses=statuses)
        run_engine_job(job, model, progress_callback=report_clip)
        if job.get("status") != "completed" or not job.get("output_files"):
            raise RuntimeError(job.get("error") or "H3 no produjo el clip regenerado.")
        source = _find_engine_output(job["output_files"])
        ffmpeg, ffprobe = _ffmpeg_binary(), _ffprobe_binary()
        if not source or not ffmpeg or not ffprobe:
            raise RuntimeError("No se encontró el MP4 o FFmpeg/FFprobe para validarlo.")
        vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,tpad=stop_mode=clone:stop_duration={duration:.6f},trim=duration={duration:.6f},setpts=PTS-STARTPTS"
        subprocess.run([str(ffmpeg), "-y", "-i", str(source), "-an", "-vf", vf, "-t", f"{duration:.6f}", "-r", "24", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(temporary_clip)], capture_output=True, text=True, timeout=300, check=True)
        rtx_scale=RTX_VIDEO_UPSCALE_METHODS.get(f"rtx_vsr_{original.get('rtx_video_super_resolution')}") if original.get("rtx_video_super_resolution") else None
        if rtx_scale:
            _update_video(operation_id,phase="rtx_upscaling",message=f"Aplicando RTX Super Resolution {rtx_scale:g}× al clip regenerado…")
            _apply_nvidia_rtx_vsr(temporary_clip,rtx_scale,{"id":f"{operation_id}-rtx","gpu_id":original.get("gpu_id",0),"video_operation_id":operation_id,"video_operation_clip_index":0,"video_operation_total_clips":1,"video_operation_clip_statuses":statuses})
        probe = subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "stream=codec_type,width,height,duration", "-of", "json", str(temporary_clip)], capture_output=True, text=True, timeout=45, check=True)
        video = next((stream for stream in json.loads(probe.stdout or "{}").get("streams", []) if stream.get("codec_type") == "video"), None)
        if not video or int(video.get("width", 0)) < width or int(video.get("height", 0)) < height or float(video.get("duration", 0)) + .05 < duration:
            raise RuntimeError("El clip regenerado no pasó la validación vertical 9:16.")
        clips = list(original.get("clips") or [])
        statuses = list(original.get("clip_statuses") or [])
        if not 0 <= clip_index < len(clips) or len(statuses) < len(clips):
            raise RuntimeError("La escena ya no coincide con el Short original.")
        target = DATA_DIR / "video_jobs" / source_operation_id / f"clip_{clip_index + 1:02d}.mp4"
        os.replace(temporary_clip, target)
        clip_committed = True
        clips[clip_index] = {**clips[clip_index], "image_path": str(image_path), "video_prompt": prompt}
        statuses[clip_index] = {**statuses[clip_index], "status": "completed", "progress": 100, "output_url": f"/api/youtube/shorts/video/{source_operation_id}/clip_{clip_index + 1:02d}.mp4", "regenerated_at": now()}
        deferred = bool(original.get("defer_assembly"))
        _update_video(
            source_operation_id, clips=clips, clip_statuses=statuses,
            status="awaiting_approval" if deferred else "assembling",
            phase="awaiting_approval" if deferred else "assembling",
            message=f"Clip {clip_index + 1} listo para revisar." if deferred else f"Actualizando video con el clip {clip_index + 1}…",
            progress=90 if deferred else 95,
        )
        final_url = None if deferred else _assemble_short_video_output(source_operation_id)
        clip_url = f"/api/youtube/shorts/video/{source_operation_id}/clip_{clip_index + 1:02d}.mp4"
        changes = {"status": "completed", "phase": "completed", "message": f"Clip {clip_index + 1} regenerado; revisa y acepta el ensamblado final." if deferred else f"Clip {clip_index + 1} regenerado; video final actualizado.", "progress": 100, "clip_url": clip_url}
        if final_url:
            changes.update(final_output_url=final_url, output_url=final_url, output_path=str(DATA_DIR / "outputs" / Path(final_url).name))
        _update_video(operation_id, **changes)
    except Exception as exc:
        saved = VIDEO_OPS.get(operation_id, {})
        if not clip_committed and int(saved.get("credit_cost", 0) or 0) > 0 and not saved.get("credit_refunded"):
            change_credits(saved.get("owner"), int(saved["credit_cost"]), f"refund:short-clip-regeneration:{operation_id}", "Reembolso por regeneración de clip fallida")
            _update_video(operation_id, credit_refunded=True)
        if clip_committed:
            original = VIDEO_OPS.get(source_operation_id, {})
            waiting = bool(original.get("defer_assembly"))
            _update_video(source_operation_id, status="awaiting_approval" if waiting else "completed", phase="awaiting_approval" if waiting else "completed", message="Clip regenerado; revisa antes de aceptar el ensamblado." if waiting else "Clip regenerado; el ensamblado final necesita reintento.", output_stale=not waiting)
        _update_video(operation_id, status="failed", phase="failed", message="No se pudo regenerar el clip.", error=str(exc), progress=100)
    finally:
        VIDEO_ACTIVE.discard(operation_id)


def _spanish_cardinal(number):
    number = int(number)
    units = ("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve")
    teens = {10: "diez", 11: "once", 12: "doce", 13: "trece", 14: "catorce", 15: "quince", 16: "dieciséis", 17: "diecisiete", 18: "dieciocho", 19: "diecinueve", 20: "veinte", 21: "veintiuno", 22: "veintidós", 23: "veintitrés", 24: "veinticuatro", 25: "veinticinco", 26: "veintiséis", 27: "veintisiete", 28: "veintiocho", 29: "veintinueve"}
    tens = {30: "treinta", 40: "cuarenta", 50: "cincuenta", 60: "sesenta", 70: "setenta", 80: "ochenta", 90: "noventa"}
    hundreds = {1: "ciento", 2: "doscientos", 3: "trescientos", 4: "cuatrocientos", 5: "quinientos", 6: "seiscientos", 7: "setecientos", 8: "ochocientos", 9: "novecientos"}
    if number < 10:
        return units[number]
    if number < 30:
        return teens[number]
    if number < 100:
        base = number // 10 * 10
        return tens[base] if number == base else f"{tens[base]} y {units[number % 10]}"
    if number == 100:
        return "cien"
    if number < 1000:
        base, rest = divmod(number, 100)
        return hundreds[base] if not rest else f"{hundreds[base]} { _spanish_cardinal(rest)}"
    if number < 1000000:
        thousands, rest = divmod(number, 1000)
        prefix = "mil" if thousands == 1 else f"{_spanish_cardinal(thousands)} mil"
        return prefix if not rest else f"{prefix} {_spanish_cardinal(rest)}"
    return str(number)


def _spell_spanish_dates(script):
    months = {"01": "enero", "02": "febrero", "03": "marzo", "04": "abril", "05": "mayo", "06": "junio", "07": "julio", "08": "agosto", "09": "septiembre", "10": "octubre", "11": "noviembre", "12": "diciembre"}

    def date_words(day, month, year, prefix=""):
        try:
            datetime(int(year), int(month), int(day))
        except ValueError:
            return f"{prefix}{day} de {months.get(str(month).zfill(2), month)} de {year}"
        day_words = "primero" if int(day) == 1 else _spanish_cardinal(day)
        return f"{prefix}{day_words} de {months[str(month).zfill(2)]} de {_spanish_cardinal(year)}"

    text = str(script or "")
    # ISO dates and numeric day/month/year dates, kept unambiguous as Spanish dates.
    text = re.sub(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: date_words(m.group(3), m.group(2), m.group(1)), text)
    text = re.sub(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", lambda m: date_words(m.group(1), m.group(2), m.group(3)), text)
    month_names = "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre"
    text = re.sub(
        rf"\b(el\s+)?(\d{{1,2}})\s+de\s+({month_names})\s+del?\s+(\d{{4}})\b",
        lambda m: f"{m.group(1) or ''}{'primero' if int(m.group(2)) == 1 else _spanish_cardinal(m.group(2))} de {m.group(3)} de {_spanish_cardinal(m.group(4))}",
        text, flags=re.IGNORECASE,
    )
    # Standalone years are commonly spoken as digit strings by the current TTS.
    text = re.sub(r"\b(1[0-9]{3}|20[0-9]{2})\b", lambda m: _spanish_cardinal(m.group(1)), text)
    return text


YOUTUBE_SPOKEN_WPS = 3.15
VOICE_PACE_CACHE_FILE = DATA_DIR / "voice_pace_cache.json"
VOICE_PACE_LOCK = threading.Lock()


def _resolve_youtube_spoken_wps(value=None):
    try:
        wps = float(value) if value is not None else YOUTUBE_SPOKEN_WPS
    except (TypeError, ValueError):
        wps = YOUTUBE_SPOKEN_WPS
    if not math.isfinite(wps) or wps <= 0:
        return YOUTUBE_SPOKEN_WPS
    return max(2.0, min(4.0, wps))


def _youtube_script_word_budget(duration_seconds, spoken_wps=None):
    wps = _resolve_youtube_spoken_wps(spoken_wps)
    duration_val = max(10.0, float(duration_seconds or 90))
    target_words = max(80, int(round(duration_val * wps)))
    min_words = max(70, int(round(target_words * 0.90)))
    max_words = max(min_words + 20, int(round(target_words * 1.12)))
    return target_words, min_words, max_words


def _format_mmss(seconds):
    total = max(0, int(round(float(seconds or 0))))
    return f"{total // 60}:{total % 60:02d}"


def _effective_speech_duration_wav(wav_path):
    """Estimate OmniVoice-aligned active speech duration (capping silences like remove_silence)."""
    import struct
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        nframes = wf.getnframes()
        sampwidth = wf.getsampwidth()
        if rate <= 0 or nframes <= 0 or sampwidth != 2:
            return 0.0
        raw = wf.readframes(nframes)
    total_samples = len(raw) // 2
    if total_samples <= 0:
        return 0.0
    raw_duration = total_samples / rate
    samples = struct.unpack(f"<{total_samples}h", raw[: total_samples * 2])
    win = max(1, int(rate * 0.02))  # 20 ms windows
    rms_list = []
    for start in range(0, total_samples, win):
        chunk = samples[start : start + win]
        if not chunk:
            continue
        rms = math.sqrt(sum(s * s for s in chunk) / len(chunk)) / 32768.0
        rms_list.append(rms)
    if not rms_list:
        return raw_duration
    peak = max(rms_list)
    if peak < 1e-4:
        return raw_duration
    # Threshold mirrors pydub/OmniVoice silence removal (~ -32 dB below peak, floor 0.008)
    threshold = max(0.008, peak * 0.04)
    active = [r >= threshold for r in rms_list]
    if not any(active):
        return raw_duration
    first_speech = active.index(True)
    last_speech = len(active) - 1 - active[::-1].index(True)
    # Cap leading/trailing silence at 100/200ms and mid-silences at 200ms (10 windows)
    kept_windows = min(first_speech, 5) + min(len(active) - 1 - last_speech, 10)
    silent_run = 0
    for is_speech in active[first_speech : last_speech + 1]:
        if is_speech:
            if silent_run:
                kept_windows += min(silent_run, 10)
                silent_run = 0
            kept_windows += 1
        else:
            silent_run += 1
    effective = kept_windows * (win / rate)
    return max(min(raw_duration, 1.5), min(raw_duration, effective))


def _resolve_owned_voice_source(owner, voice_reference_path="", voice_reference_id=""):
    if voice_reference_id:
        ref = owned_voice_reference(owner, voice_reference_id)
        if ref and ref.is_file():
            return ref
    raw = str(voice_reference_path or "").strip()
    if raw:
        candidate = Path(raw).expanduser()
        if candidate.is_file():
            resolved = candidate.resolve()
            allowed_roots = [
                (ENGINE_APP_DIR / "uploads").resolve(),
                (DATA_DIR / "uploads").resolve(),
                (VOICE_REFERENCE_ROOT / str(owner)).resolve(),
            ]
            if any(resolved.is_relative_to(root) for root in allowed_roots):
                return resolved
    return None


def _measure_voice_reference_pace(audio_path):
    """Measure real speaking rate (WPS / WPM) of a voice reference on CPU, cached by file fingerprint."""
    fallback = {
        "spoken_wps": YOUTUBE_SPOKEN_WPS,
        "wpm": int(round(YOUTUBE_SPOKEN_WPS * 60)),
        "chars_per_sec": round(YOUTUBE_SPOKEN_WPS * 6.2, 2),
        "measured": False,
    }
    path = Path(audio_path)
    if not path.is_file():
        return fallback
    try:
        stat = path.stat()
        hasher = hashlib.sha256()
        hasher.update(str(stat.st_size).encode("ascii"))
        with path.open("rb") as fh:
            hasher.update(fh.read(2 * 1024 * 1024))
        cache_key = hasher.hexdigest()
    except OSError:
        return fallback
    with VOICE_PACE_LOCK:
        cache = read_json(VOICE_PACE_CACHE_FILE, {})
        if isinstance(cache, dict) and isinstance(cache.get(cache_key), dict):
            cached = dict(cache[cache_key])
            cached["spoken_wps"] = _resolve_youtube_spoken_wps(cached.get("spoken_wps"))
            cached["wpm"] = int(round(cached["spoken_wps"] * 60))
            return cached
    ffmpeg = _ffmpeg_binary()
    if not ffmpeg:
        return fallback
    work_dir = DATA_DIR / "tmp_voice_pace" / cache_key[:16]
    try:
        work_dir.mkdir(parents=True, exist_ok=True)
        sample_wav = work_dir / "sample_10s.wav"
        subprocess.run(
            [str(ffmpeg), "-y", "-i", str(path), "-t", "10", "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(sample_wav)],
            capture_output=True, text=True, timeout=60, check=True,
        )
        speech_seconds = _effective_speech_duration_wav(sample_wav)
        if speech_seconds < 2.0:
            return fallback
        whisper_model = _find_photo_whisper_model()
        whisper = subprocess.run(
            [str(ENGINE_APP_DIR / "env" / "bin" / "python"), str(ROOT / "scripts" / "transcribe_voice_reference.py"), "--audio", str(sample_wav), "--model-dir", str(whisper_model)],
            capture_output=True, text=True, timeout=120, check=True,
        )
        ref_text = str(json.loads(whisper.stdout).get("text") or "").strip()
        ref_words = len(ref_text.split())
        ref_chars = len(ref_text)
        if ref_words < 4 or ref_chars < 15:
            return fallback
        wps_words = ref_words / speech_seconds
        wps_chars = (ref_chars / 6.2) / speech_seconds
        spoken_wps = round(_resolve_youtube_spoken_wps(0.5 * wps_words + 0.5 * wps_chars), 3)
        result = {
            "spoken_wps": spoken_wps,
            "wpm": int(round(spoken_wps * 60)),
            "chars_per_sec": round(ref_chars / speech_seconds, 2),
            "speech_seconds": round(speech_seconds, 2),
            "ref_words": ref_words,
            "measured": True,
        }
        with VOICE_PACE_LOCK:
            cache = read_json(VOICE_PACE_CACHE_FILE, {})
            if not isinstance(cache, dict):
                cache = {}
            cache[cache_key] = result
            if len(cache) > 200:
                for old_key in list(cache.keys())[:-200]:
                    cache.pop(old_key, None)
            write_json(VOICE_PACE_CACHE_FILE, cache)
        return result
    except Exception:
        return fallback
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _run_cloned_narration(operation_id, script, duration, voice_reference_path, long_form=False):
    work_dir = DATA_DIR / "narration_jobs" / operation_id
    work_dir.mkdir(parents=True, exist_ok=True)
    long_audio_output = None
    try:
        use_clone = bool(voice_reference_path)
        if use_clone:
            script = _spell_spanish_dates(script)
            if not omnivoice_ready():
                raise RuntimeError("OmniVoice no está listo. La narración se detuvo para evitar generar audio con otro motor.")
        _update_narration(operation_id, phase="generating_narration", message="Preparando narración continua con OmniVoice…" if use_clone else "Generando narración base con Feyman Engine…", progress=5, engine="OmniVoice" if use_clone else "")
        if not use_clone:
            script_file = work_dir / "script.txt"
            audio_output = DATA_DIR / "outputs" / f"{operation_id}_narration_standalone.wav"
            script_file.write_text(script, encoding="utf-8")
            _update_narration(operation_id, phase="generating_narration", message="Generando TTS standalone con Qwen3 CustomVoice en CUDA…", progress=10)
            release_engine_model()
            command = [
                str(ENGINE_APP_DIR / "env" / "bin" / "python"),
                str(ROOT / "scripts" / "qwen_standalone_tts.py"),
                "--script-file", str(script_file),
                "--model-dir", str(MODELS_DIR / "qwen3_tts_customvoice_standalone"),
                "--output", str(audio_output),
                "--speaker", "aiden",
                "--language", "Spanish",
            ]
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            logs = []
            while True:
                line = process.stdout.readline() if process.stdout else ""
                if line:
                    logs.append(line.rstrip())
                    match = re.search(r"chunk\s+(\d+)/(\d+)", line, re.I)
                    if match:
                        current, total = int(match.group(1)), max(1, int(match.group(2)))
                        _update_narration(operation_id, message=f"Generando bloque TTS {current}/{total}…", progress=min(95, 10 + int(current / total * 85)))
                elif process.poll() is not None:
                    break
            return_code = process.wait(timeout=30)
            if return_code != 0:
                raise RuntimeError("Qwen standalone falló: " + " | ".join(logs[-5:]))
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_output)], capture_output=True, text=True, timeout=30, check=True)
            duration_seconds = float((probe.stdout or "0").strip() or 0)
            register_output(audio_output)
            _update_narration(operation_id, status="completed", phase="completed", message="TTS standalone listo", progress=100, audio_url=f"/api/outputs/{audio_output.name}", audio_path=str(audio_output), duration_seconds=duration_seconds)
            release_engine_model()
            return
        if use_clone:
            release_engine_model()
            script_file = work_dir / "script_spoken.txt"
            script_file.write_text(script, encoding="utf-8")
            audio_output = DATA_DIR / "outputs" / f"{operation_id}_narration_omnivoice.wav"
            long_audio_output = audio_output
            audio_output.parent.mkdir(parents=True, exist_ok=True)
            reference_audio = work_dir / "voice_reference_10s.wav"
            ffmpeg = _ffmpeg_binary()
            if not ffmpeg:
                raise RuntimeError("No se encontró FFmpeg para preparar la muestra corta de voz.")
            subprocess.run([str(ffmpeg), "-y", "-i", str(voice_reference_path), "-t", "10", "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(reference_audio)], capture_output=True, text=True, timeout=90, check=True)
            probe_reference = _ffprobe_binary()
            reference_probe = subprocess.run([str(probe_reference), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(reference_audio)], capture_output=True, text=True, timeout=30, check=True)
            reference_duration = float((reference_probe.stdout or "0").strip() or 0)
            if reference_duration < 3:
                raise RuntimeError("La referencia de voz dura menos de tres segundos; sube una muestra limpia de entre tres y diez segundos.")
            _update_narration(operation_id, phase="preparing_reference", message="Transcribiendo una muestra de voz de hasta diez segundos…", progress=12, engine="OmniVoice")
            whisper_model = _find_photo_whisper_model()
            whisper = subprocess.run(
                [str(ENGINE_APP_DIR / "env" / "bin" / "python"), str(ROOT / "scripts" / "transcribe_voice_reference.py"), "--audio", str(reference_audio), "--model-dir", str(whisper_model)],
                capture_output=True, text=True, timeout=300, check=True,
            )
            reference_text = str(json.loads(whisper.stdout).get("text") or "").strip()
            if not reference_text:
                raise RuntimeError("No se pudo transcribir la muestra de voz para iniciar OmniVoice.")
            _update_narration(operation_id, phase="generating_narration", message="Generando narración continua con OmniVoice…", progress=20, engine="OmniVoice")
            command = [
                str(OMNIVOICE_RUNTIME_DIR / ".venv" / "bin" / "python"),
                str(ROOT / "scripts" / "omnivoice_clone_worker.py"),
                "--model-dir", str(OMNIVOICE_MODEL_DIR), "--reference", str(reference_audio),
                "--reference-text", reference_text, "--text-file", str(script_file),
                "--language", "Spanish", "--output", str(audio_output),
                "--target-duration", str(float(duration)),
            ]
            env = os.environ.copy()
            env.update({"CUDA_VISIBLE_DEVICES": str(int(ACTIVE_GPU.get())), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
            logs = []
            while True:
                line = process.stdout.readline() if process.stdout else ""
                if line:
                    line = line.strip()
                    if line:
                        logs.append(line)
                        if line.startswith("FEYMAN_PROGRESS"):
                            parts = line.split(maxsplit=2)
                            try:
                                progress = int(parts[1])
                            except (IndexError, ValueError):
                                progress = 25
                            prog_msg = parts[2] if len(parts) > 2 else "Generando una sola pista continua con OmniVoice…"
                            _update_narration(operation_id, progress=min(95, max(20, progress)), message=prog_msg)
                elif process.poll() is not None:
                    break
            return_code = process.wait(timeout=30)
            if return_code != 0 or not audio_output.is_file():
                raise RuntimeError("OmniVoice falló: " + " | ".join(logs[-5:]))
            worker_meta = {}
            for raw_line in reversed(logs):
                if raw_line.startswith("{") and raw_line.endswith("}"):
                    try:
                        worker_meta = json.loads(raw_line)
                        break
                    except ValueError:
                        pass
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_output)], capture_output=True, text=True, timeout=30, check=True)
            duration_seconds = float((probe.stdout or "0").strip() or 0)
            if long_form and (not 180 <= duration_seconds <= 1080 or abs(duration_seconds - duration) > max(45, duration * 0.2)):
                raise RuntimeError(f"La narración OmniVoice mide {duration_seconds / 60:.1f} minutos; el guion pide {duration / 60:g}. Ajusta el guion para acercarlo al tiempo seleccionado.")
            expected_text_duration = min(float(duration), len(script.split()) * 60.0 / 200.0)
            if duration_seconds < expected_text_duration * 0.65:
                raise RuntimeError(f"OmniVoice generó {duration_seconds:.1f}s, menos del 65% de los {expected_text_duration:.0f}s estimados por el texto. No se publicará el audio incompleto.")
            duration_warning = ""
            deviation = abs(duration_seconds - float(duration))
            if deviation > max(12.0, float(duration) * 0.12):
                actual_wps = _resolve_youtube_spoken_wps(len(script.split()) / max(1.0, duration_seconds))
                _, min_w, max_w = _youtube_script_word_budget(duration, actual_wps)
                script_words = len(script.split())
                duration_warning = (
                    f"La narración duró {_format_mmss(duration_seconds)} ({duration_seconds:.1f} s, ~{int(round(actual_wps * 60))} ppm) "
                    f"frente al objetivo {_format_mmss(duration)} porque el guion tiene {script_words} palabras "
                    f"(con esta voz se necesitan ~{min_w}–{max_w} palabras para {_format_mmss(duration)} a velocidad 100% natural)."
                )
            register_output(audio_output)
            _update_narration(
                operation_id,
                status="completed",
                phase="completed",
                message="Narración continua lista · OmniVoice",
                progress=100,
                audio_url=f"/api/outputs/{audio_output.name}",
                audio_path=str(audio_output),
                duration_seconds=duration_seconds,
                target_duration=float(duration),
                applied_speed=worker_meta.get("applied_speed"),
                natural_estimated_duration=worker_meta.get("natural_estimated_duration"),
                duration_warning=duration_warning,
                engine="OmniVoice",
            )
            return
    except Exception as exc:
        if long_audio_output:
            Path(long_audio_output).unlink(missing_ok=True)
        saved = NARRATION_OPS.get(operation_id, {})
        if int(saved.get("credit_cost", 0) or 0) > 0 and not saved.get("credit_refunded"):
            change_credits(saved.get("owner"), int(saved["credit_cost"]), f"refund:audio:{operation_id}", "Reembolso por generación de audio fallida")
            _update_narration(operation_id, credit_refunded=True)
        _update_narration(operation_id, status="failed", phase="failed", message="Falló la narración clonada", error=str(exc), progress=100)
    finally:
        # Covers cloned TTS, standalone TTS failures, cancellation and
        # post-processing errors. The release endpoint is idempotent.
        release_engine_model()


def install_background(model, source_url):
    target_dir = MODELS_DIR / model["id"]
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / (Path(urlparse(source_url).path).name or "download.bin")
    try:
        request = Request(source_url, headers={"User-Agent": "AuroraStudio/0.1"})
        with urlopen(request, timeout=30) as response, target.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)
        model["status"] = "installed"
        model["size_bytes"] = target.stat().st_size
    except Exception as exc:
        model["status"] = "error"
        model["error"] = str(exc)
    write_json(MODEL_FILE, get_models())


def _resolve_photo_narration_audio(path_value):
    candidate = Path(str(path_value or "")).expanduser()
    outputs_root = (DATA_DIR / "outputs").resolve()
    try:
        resolved = candidate.resolve(strict=True)
        safe = resolved.is_relative_to(outputs_root)
    except (OSError, RuntimeError, AttributeError):
        safe = False
        resolved = candidate
    if not safe or not resolved.is_file():
        raise ValueError("La narración TTS no está disponible en la carpeta de salidas.")
    return resolved


def _measure_audio_duration(audio_path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    duration = float((result.stdout or "0").strip() or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("ffprobe no devolvió una duración válida para la narración.")
    return duration


def _find_photo_whisper_model():
    snapshot_roots = (
        MODELS_DIR / "whisper" / "models--Systran--faster-whisper-small" / "snapshots",
        MODELS_DIR / "whisper" / "models--Systran--faster-whisper-small" / "snapshots",
    )
    candidates = [
        item for snapshots in snapshot_roots if snapshots.is_dir()
        for item in snapshots.iterdir()
        if item.is_dir() and (item / "model.bin").is_file() and (item / "config.json").is_file()
    ]
    if not candidates:
        raise FileNotFoundError("No se encontró el modelo local faster-whisper-small en models/whisper ni en Feyman Engine ckpts/whisper.")
    return max(candidates, key=lambda item: item.stat().st_mtime_ns)


def _align_photo_narration(audio_path, duration_seconds):
    model_dir = _find_photo_whisper_model()
    interpreter = ENGINE_APP_DIR / "env" / "bin" / "python"
    worker = ROOT / "scripts" / "align_photo_narration.py"
    result = subprocess.run(
        [str(interpreter), str(worker), "--audio", str(audio_path), "--model-dir", str(model_dir), "--duration-seconds", str(duration_seconds)],
        capture_output=True, text=True, timeout=900,
    )
    if result.returncode != 0:
        detail = " | ".join((result.stderr or "").splitlines()[-5:])
        raise RuntimeError(f"No se pudo alinear la narración localmente: {detail or 'faster-whisper terminó con error'}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError("El alineador no devolvió JSON válido.") from exc
    words = data.get("words") if isinstance(data, dict) else None
    if not isinstance(words, list) or not words:
        raise RuntimeError("El alineador no encontró palabras con marcas de tiempo.")
    return words


class Handler(BaseHTTPRequestHandler):
    server_version = "FeymanField/0.1"

    def log_message(self, fmt, *args):
        print(fmt % args)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        token = getattr(self, "_refresh_session_cookie", None)
        if token:
            self.send_header("Set-Cookie", f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # El navegador puede cancelar una petición multimedia al cambiar
            # de clip. Eso no significa que FeymanField o Feyman Engine hayan caído.
            return

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        return json.loads(raw or b"{}")

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_HEAD(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            return
        if path.startswith("/assets/"):
            asset = ROOT / "frontend" / path.removeprefix("/assets/")
        else:
            asset = ROOT / "frontend" / "index.html"
        if not asset.exists() or not asset.is_file():
            asset = ROOT / "frontend" / "index.html"
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(asset.name)[0] or "text/html")
        self.send_header("Content-Length", str(asset.stat().st_size))
        self.end_headers()

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        session = _session_user(self)
        if path.startswith("/api/") and path not in {"/api/health", "/api/auth/session", "/api/auth/setup-status"} and not session:
            return self.send_json({"detail": "Inicia sesión para continuar."}, 401)
        if path in {"/", "/app", "/index.html"} and not session:
            return self.file_response(ROOT / "frontend" / "landing.html")
        if path in {"/", "/app", "/index.html"} and session:
            return self.file_response(ROOT / "frontend" / "index.html")
        if path == "/api/auth/setup-status":
            return self.send_json({"setup_required": not bool(read_json(AUTH_FILE, {}))}, 200)
        if path == "/api/auth/session":
            account = {"username": session["username"], "display_name": session["display_name"], "gpu_id": session["gpu_id"], "is_admin": session.get("is_admin", False)} if session else None
            credits = credit_snapshot(session["username"]) if session else None
            return self.send_json({"authenticated": bool(session), "user": account, "credits": credits})
        if path == "/api/credits":
            return self.send_json(credit_snapshot(ACTIVE_USER.get()))
        if path == "/api/admin/credits":
            if not session.get("is_admin"):
                return self.send_json({"detail": "No tienes permiso para administrar créditos."}, 403)
            accounts = read_json(AUTH_FILE, {})
            balances = {name: credit_snapshot(name) for name in accounts}
            return self.send_json({"accounts": [{"username": name, "display_name": account.get("display_name", name), **balances[name]} for name, account in accounts.items()]})
        if path == "/api/health":
            engine_ready = False
            try:
                engine_request("/api/v1/models", timeout=2)
                engine_ready = True
            except Exception:
                pass
            return self.send_json({"status": "ok", "service": "feymanfield", "version": "0.2.0", "models_dir": str(MODELS_DIR), "engine_url": engine_url(), "engine_ready": engine_ready})
        if path.startswith("/api/loras/"):
            model_type = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", model_type):
                return self.send_json({"detail": "Identificador de modelo no válido."}, 400)
            if not model_by_id(f"maestro:{model_type}"):
                return self.send_json({"detail": "Modelo no encontrado en el catálogo de Feyman Engine."}, 404)
            try:
                result = engine_request(f"/api/v1/loras/{model_type}", timeout=10)
                return self.send_json({"model_type": model_type, "loras": result.get("loras", [])})
            except Exception as exc:
                return self.send_json({"detail": f"No se pudieron consultar las LoRAs: {exc}"}, 502)
        if path.startswith("/api/model-options/"):
            model_type = path.rsplit("/", 1)[-1]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", model_type):
                return self.send_json({"detail": "Identificador de modelo no válido."}, 400)
            if not model_by_id(f"maestro:{model_type}"):
                return self.send_json({"detail": "Modelo no encontrado en el catálogo de Feyman Engine."}, 404)
            try:
                options = engine_request(f"/api/v1/model-options/{model_type}", timeout=10)
                defaults = engine_request(f"/api/v1/defaults/{model_type}", timeout=10)
                return self.send_json({**options, "defaults": defaults})
            except Exception as exc:
                return self.send_json({"detail": f"No se pudieron consultar las capacidades del modelo: {exc}"}, 502)
        if path == "/api/models":
            return self.send_json({"models": get_models(), "models_dir": str(MODELS_DIR)})
        if path == "/api/audio/models":
            return self.send_json({"models": audio_clone_models(), "omnivoice": _load_omnivoice_setup()})
        if path == "/api/audio/music/model":
            return self.send_json(music_model_status())
        if path == "/api/audio/music/jobs":
            jobs = [music_job_public(item) for item in read_json(MUSIC_JOBS_FILE, []) if item.get("owner") == ACTIVE_USER.get()]
            return self.send_json({"jobs": jobs})
        if path.startswith("/api/audio/music/jobs/"):
            job = _get_music_job(path.rsplit("/", 1)[-1], ACTIVE_USER.get())
            return self.send_json(music_job_public(job) or {"detail": "Generación de música no encontrada."}, 200 if job else 404)
        if path == "/api/audio/sfx/model":
            try:
                return self.send_json(engine_request("/api/v1/tools/sound-effects/status", timeout=10))
            except Exception as exc:
                state = sound_effects_model_status()
                state.update(status="unavailable", message=f"El motor local no está disponible: {exc}")
                return self.send_json(state)
        if path == "/api/audio/revoice/model":
            try:
                return self.send_json(engine_request("/api/v1/tools/revoice/status", timeout=10))
            except Exception as exc:
                return self.send_json({"status": "unavailable", "available": False, "message": f"El motor local no está disponible: {exc}"}, 503)
        if path == "/api/audio/revoice/jobs":
            jobs = [revoice_job_public(item) for item in read_json(REVOICE_JOBS_FILE, []) if item.get("owner") == ACTIVE_USER.get()]
            return self.send_json({"jobs": jobs})
        if path.startswith("/api/audio/revoice/jobs/"):
            job = _get_revoice_job(path.rsplit("/", 1)[-1], ACTIVE_USER.get())
            return self.send_json(revoice_job_public(job) or {"detail": "Trabajo Revoice no encontrado."}, 200 if job else 404)
        if path == "/api/audio/sfx/jobs":
            jobs = [sfx_job_public(item) for item in read_json(SFX_JOBS_FILE, []) if item.get("owner") == ACTIVE_USER.get()]
            return self.send_json({"jobs": jobs})
        if path.startswith("/api/audio/sfx/jobs/"):
            job = _get_sfx_job(path.rsplit("/", 1)[-1], ACTIVE_USER.get())
            return self.send_json(sfx_job_public(job) or {"detail": "Generación de efectos no encontrada."}, 200 if job else 404)
        if path == "/api/audio/mixer/status":
            return self.send_json({"available": bool(_ffmpeg_binary() and _ffprobe_binary()), "max_tracks": 4, "max_duration_seconds": 60, "format": "wav"})
        if path == "/api/audio/omnivoice/status":
            return self.send_json(_load_omnivoice_setup())
        if path == "/api/audio/profiles":
            profiles = []
            for item in _voice_profiles(ACTIVE_USER.get()):
                profiles.append({
                    "id": item["id"], "name": item.get("name", "Voz sin nombre"),
                    "model_id": item.get("model_id", "omnivoice"), "language": item.get("language", "Spanish"),
                    "created_at": item.get("created_at"),
                    "voice_type": item.get("voice_type", "clone"),
                    "design_prompt": item.get("design_prompt", ""),
                    "voice_details": item.get("voice_details", {}),
                    "voice_description": item.get("voice_description", ""),
                    "reference_url": f"/api/audio/profiles/{item['id']}/reference",
                    "avatar_url": f"/api/audio/profiles/{item['id']}/avatar" if item.get("avatar_name") else "",
                })
            return self.send_json({"profiles": profiles})
        if path.startswith("/api/audio/references/"):
            reference = owned_voice_reference(ACTIVE_USER.get(), path.rsplit("/", 1)[-1])
            return self.file_response(reference) if reference else self.send_json({"detail": "Referencia de voz no encontrada."}, 404)
        if path.startswith("/api/audio/profiles/") and path.endswith("/reference"):
            profile_id = path.split("/")[-2]
            profile = next((item for item in _voice_profiles(ACTIVE_USER.get()) if item.get("id") == profile_id), None)
            reference = owned_voice_reference(ACTIVE_USER.get(), profile.get("reference_id")) if profile else None
            return self.file_response(reference) if reference else self.send_json({"detail": "Referencia de voz no encontrada."}, 404)
        if path.startswith("/api/audio/profiles/") and path.endswith("/avatar"):
            profile_id = path.split("/")[-2]
            avatar = owned_voice_avatar(ACTIVE_USER.get(), profile_id)
            return self.file_response(avatar) if avatar else self.send_json({"detail": "Avatar de perfil no encontrado."}, 404)
        if path.startswith("/api/audio/transcriptions/"):
            transcription = _get_voice_transcription(path.rsplit("/", 1)[-1], ACTIVE_USER.get())
            return self.send_json(transcription or {"detail": "Transcripción no encontrada."}, 200 if transcription else 404)
        if path == "/api/audio/jobs":
            jobs = [audio_job_public(item) for item in read_json(VOICE_JOBS_FILE, []) if item.get("owner") == ACTIVE_USER.get()]
            return self.send_json({"jobs": jobs})
        if path.startswith("/api/audio/jobs/"):
            job = _get_voice_job(path.rsplit("/", 1)[-1], ACTIVE_USER.get())
            return self.send_json(audio_job_public(job) or {"detail": "Síntesis de voz no encontrada."}, 200 if job else 404)
        if path == "/api/system":
            return self.send_json(system_metrics())
        if path == "/api/youtube/shorts/lower-thirds/profiles":
            return self.send_json({"profiles": lt_load_profiles()})
        if path.startswith("/api/youtube/shorts/lower-thirds/logos/"):
            logo_name = Path(path.rsplit("/", 1)[-1]).name
            logo_path = LT_LOGOS_DIR / logo_name
            if not logo_name or not logo_path.is_file():
                return self.send_json({"detail": "Logo no encontrado."}, 404)
            return self.file_response(logo_path)
        if path.startswith("/api/youtube/shorts/narration/"):
            operation_id = path.rsplit("/", 1)[-1]
            with NARRATION_LOCK:
                operation = dict(NARRATION_OPS.get(operation_id) or {})
            if operation.get("owner") != ACTIVE_USER.get():
                operation = {}
            return self.send_json(operation or {"detail": "Operación de narración no encontrada."}, 200 if operation else 404)
        if path == "/api/youtube/shorts/video/active":
            with VIDEO_LOCK:
                user_operations = [item for item in VIDEO_OPS.values() if item.get("owner") == ACTIVE_USER.get()]
                operation = next((dict(item) for item in reversed(user_operations) if item.get("status") in {"queued", "running"}), None)
                if operation is None:
                    completed = [item for item in user_operations if item.get("status") == "completed" and item.get("output_url") and not item.get("hidden_from_latest")]
                    if completed:
                        def video_updated_at(item):
                            if item.get("updated_at") is not None:
                                return float(item["updated_at"])
                            output = Path(str(item.get("output_path") or ""))
                            try:
                                return output.stat().st_mtime
                            except OSError:
                                return 0
                        operation = dict(max(completed, key=video_updated_at))
                    else:
                        operation = {}
            return self.send_json(operation or {"id": None})
        if path == "/api/youtube/shorts/video/history":
            with VIDEO_LOCK:
                completed = [
                    dict(item) for item in VIDEO_OPS.values()
                    if item.get("owner") == ACTIVE_USER.get()
                    and item.get("status") == "completed"
                    and item.get("output_url")
                    and not item.get("long_form")
                    and not item.get("hidden_from_latest")
                ]
            completed.sort(key=lambda item: float(item.get("updated_at", 0) or 0), reverse=True)
            return self.send_json({"operations": completed[:100]})
        if path.startswith("/api/youtube/shorts/video/"):
            parts = path.split("/")
            if len(parts) > 6:
                operation_id = parts[5]
                operation = VIDEO_OPS.get(operation_id, {})
                if operation.get("owner") != ACTIVE_USER.get():
                    return self.send_json({"detail": "Clip no encontrado."}, 404)
                clip_path = _video_file_response(operation_id, parts[6])
                return self.file_response(clip_path) if clip_path else self.send_json({"detail": "Clip no encontrado."}, 404)
            operation_id = parts[-1]
            with VIDEO_LOCK:
                operation = dict(VIDEO_OPS.get(operation_id) or next((item for item in read_json(VIDEO_JOB_FILE, []) if item.get("id") == operation_id and item.get("owner") == ACTIVE_USER.get()), {}))
            if operation.get("owner") != ACTIVE_USER.get():
                operation = {}
            return self.send_json(operation or {"detail": "Operación de video no encontrada."}, 200 if operation else 404)
        if path == "/api/generations":
            generations = [job for job in read_json(JOB_FILE, []) if job.get("owner") == ACTIVE_USER.get()]
            for job in generations[:20]:
                if job.get("model_id") in {"local:video-upscale", "local:image-upscale"}:
                    continue
                gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", ACTIVE_GPU.get())))
                try:
                    reconcile_engine_job(job)
                finally:
                    ACTIVE_GPU.reset(gpu_token)
            return self.send_json({"generations": [job for job in read_json(JOB_FILE, []) if job.get("owner") == ACTIVE_USER.get()]})
        if path.startswith("/api/generations/"):
            job_id = path.rsplit("/", 1)[-1]
            job = next((j for j in read_json(JOB_FILE, []) if j["id"] == job_id and j.get("owner") == ACTIVE_USER.get()), None)
            return self.send_json(job or {"detail": "Generación no encontrada"}, 200 if job else 404)
        if path == "/api/vision-prompt/status":
            return self.send_json(QWEN3_VL_MANAGER.status(), 200)
        if path == "/api/settings":
            if not session.get("is_admin"):
                return self.send_json({"detail": "Solo una cuenta administradora puede cambiar los ajustes."}, 403)
            return self.send_json(public_settings(), 200)
        if path == "/api/agent/settings":
            from agent_chat import get_agent_settings
            return self.send_json(get_agent_settings(ENGINE_APP_DIR), 200)
        if path == "/api/agent/job-status":
            qs = parse_qs(urlparse(self.path).query)
            job_id = str((qs.get("job_id") or [""])[0]).strip()
            kind = str((qs.get("kind") or ["generation"])[0]).strip().lower()
            if not job_id:
                return self.send_json({"detail": "Falta job_id."}, 400)
            if kind == "audio":
                job = _get_voice_job(job_id, ACTIVE_USER.get())
                if job:
                    return self.send_json(voice_job_public(job), 200)
            if kind == "music":
                job = _get_music_job(job_id, ACTIVE_USER.get())
                if job:
                    return self.send_json(music_job_public(job), 200)
            job = next((j for j in read_json(JOB_FILE, []) if j["id"] == job_id and j.get("owner") == ACTIVE_USER.get()), None)
            if job:
                return self.send_json(job, 200)
            try:
                st = engine_request(f"/api/v1/status/{job_id}", timeout=8)
                outs = st.get("output_files") or []
                out_url = f"/api/maestro-output/{quote(Path(str(outs[0])).name)}" if outs else ""
                return self.send_json({
                    "id": job_id,
                    "status": st.get("status") or "running",
                    "progress": st.get("progress") or 0,
                    "message": st.get("message") or "",
                    "output_files": [Path(str(o)).name for o in outs],
                    "output_url": out_url,
                    "error": st.get("error") or "",
                }, 200)
            except Exception:
                return self.send_json({"detail": "Trabajo no encontrado"}, 404)
        if path == "/api/gpus":
            gpus = _list_gpu_inventory()
            return self.send_json({
                "default": "auto",
                "active_gpus": sum(1 for g in gpus if g.get("available")) or 1,
                "gpus": gpus,
            })
        if path == "/api/queue-status":
            stations = []
            running_count = 0
            queued_count = 0
            max_station_eta = 0
            for gid in _active_gpu_ids():
                station_url = GPU_ENGINE_URLS.get(gid, ENGINE_URL)
                st_running = 0
                st_queued = 0
                st_eta = 0
                try:
                    req = Request(f"{station_url}/api/v1/jobs")
                    with urlopen(req, timeout=2) as resp:
                        jobs = json.loads(resp.read().decode("utf-8")).get("jobs", [])
                    for jb in jobs:
                        jst = str(jb.get("status") or "").lower()
                        eta_val = jb.get("project_eta_seconds") or jb.get("generation_eta_seconds") or jb.get("clip_eta_seconds")
                        if eta_val is not None:
                            try:
                                job_eta = max(5, int(round(float(eta_val))))
                            except (TypeError, ValueError):
                                job_eta = 45
                        else:
                            out_type = str(((jb.get("performance_plan") or {}).get("output_type")) or "").lower()
                            job_eta = 180 if out_type == "video" else 25
                        if jst == "running":
                            st_running += 1
                            st_eta += job_eta
                        elif jst in {"queued", "pending"}:
                            st_queued += 1
                            st_eta += job_eta
                except Exception:
                    pass
                running_count += st_running
                queued_count += st_queued
                if st_eta > max_station_eta:
                    max_station_eta = st_eta
                stations.append({
                    "gpu_id": gid,
                    "label": f"GPU {gid + 1}",
                    "running": st_running,
                    "queued": st_queued,
                    "eta_seconds": st_eta,
                    "busy": (st_running + st_queued) > 0,
                })
            # Best estimated wait across stations (pick the fastest-freeing GPU if 2+ GPUs exist)
            if stations:
                est_wait = min(s["eta_seconds"] for s in stations) if len(stations) > 1 and any(not s["busy"] for s in stations) else min(s["eta_seconds"] for s in stations)
            else:
                est_wait = 0
            return self.send_json({
                "active_gpus": len(stations) or 1,
                "running_count": running_count,
                "queued_count": queued_count,
                "total_in_flight": running_count + queued_count,
                "estimated_wait_seconds": est_wait,
                "max_queue_eta_seconds": max_station_eta,
                "my_gpu_id": ACTIVE_GPU.get(),
                "stations": stations,
            })
        if path == "/api/h3/identities":
            return self.send_json({
                "profiles": H3_IDENTITIES.list_profiles(ACTIVE_USER.get()),
                "status": H3_IDENTITIES.tool_status(),
            })
        if path.startswith("/api/h3/identities/") and "/file/" in path:
            parts = path[len("/api/h3/identities/"):].split("/file/", 1)
            if len(parts) == 2:
                fpath = H3_IDENTITIES.resolve_file(ACTIVE_USER.get(), unquote(parts[0]), unquote(parts[1]))
                if fpath:
                    return self.file_response(fpath)
            return self.send_json({"detail": "Archivo de personaje no encontrado."}, 404)
        if path == "/api/kdp-books/catalog":
            return self.send_json(kdp_catalog())
        if path == "/api/kdp-books":
            return self.send_json({"books": KDP_BOOKS.list_books(ACTIVE_USER.get())})
        if path.startswith("/api/kdp-books/"):
            parts = path.split("/")
            if len(parts) == 6 and parts[4] == "file":
                book_id, filename = parts[3], unquote(parts[5])
                target = KDP_BOOKS.resolve_file(book_id, ACTIVE_USER.get(), filename)
                if not target:
                    return self.send_json({"detail": "Archivo KDP no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 4 and parts[3]:
                book = KDP_BOOKS.get_book(parts[3], ACTIVE_USER.get())
                return self.send_json(book or {"detail": "Libro KDP no encontrado."}, 200 if book else 404)
        if path == "/api/courses/catalog":
            return self.send_json(course_catalog())
        if path == "/api/courses/brand-logo":
            logo_path = AI_COURSES.resolve_brand_logo(ACTIVE_USER.get())
            if not logo_path:
                return self.send_json({"detail": "Logo no configurado."}, 404)
            return self.file_response(logo_path)
        if path == "/api/courses":
            return self.send_json({"courses": AI_COURSES.list_courses(ACTIVE_USER.get())})
        if path.startswith("/api/courses/"):
            parts = path.split("/")
            if len(parts) == 6 and parts[4] == "file":
                course_id, filename = parts[3], unquote(parts[5])
                target = AI_COURSES.resolve_file(course_id, ACTIVE_USER.get(), filename)
                if not target:
                    return self.send_json({"detail": "Archivo de curso no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 4 and parts[3]:
                course = AI_COURSES.get_course(parts[3], ACTIVE_USER.get())
                return self.send_json(course or {"detail": "Curso no encontrado."}, 200 if course else 404)
        if path == "/api/audiobooks/catalog":
            return self.send_json(audiobook_catalog())
        if path == "/api/audiobooks":
            return self.send_json({"jobs": AUDIOBOOK_STUDIO.list_jobs(ACTIVE_USER.get())})
        if path.startswith("/api/audiobooks/"):
            parts = path.split("/")
            if len(parts) == 6 and parts[4] == "file":
                target = AUDIOBOOK_STUDIO.resolve_file(parts[3], ACTIVE_USER.get(), unquote(parts[5]))
                if not target:
                    return self.send_json({"detail": "Archivo de audiolibro no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 4 and parts[3]:
                job = AUDIOBOOK_STUDIO.get_job(parts[3], ACTIVE_USER.get())
                return self.send_json(job or {"detail": "Audiolibro no encontrado."}, 200 if job else 404)
        if path == "/api/novels/catalog":
            return self.send_json(novel_catalog())
        if path == "/api/novels":
            return self.send_json({"novels": NOVEL_STUDIO.list_novels(ACTIVE_USER.get())})
        if path.startswith("/api/novels/"):
            parts = path.split("/")
            if len(parts) == 6 and parts[4] == "file":
                target = NOVEL_STUDIO.resolve_export_file(parts[3], ACTIVE_USER.get(), unquote(parts[5]))
                if not target:
                    return self.send_json({"detail": "Archivo de novela no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 4 and parts[3]:
                nov = NOVEL_STUDIO.get_novel(parts[3], ACTIVE_USER.get())
                return self.send_json(nov or {"detail": "Novela no encontrada."}, 200 if nov else 404)
        if path == "/api/influencer/catalog":
            return self.send_json(influencer_catalog())
        if path == "/api/influencer/profiles":
            return self.send_json({"profiles": INFLUENCER_STUDIO.list_profiles(ACTIVE_USER.get())})
        if path.startswith("/api/influencer/profiles/") and path.endswith("/face"):
            parts = path.split("/")
            if len(parts) == 6:
                target = INFLUENCER_STUDIO.resolve_profile_face(parts[4], ACTIVE_USER.get())
                if not target:
                    return self.send_json({"detail": "Imagen de rostro no encontrada."}, 404)
                return self.file_response(target)
        if path.startswith("/api/influencer/profiles/") and path.endswith("/album"):
            parts = path.split("/")
            if len(parts) == 6:
                album = INFLUENCER_STUDIO.get_profile_album(parts[4], ACTIVE_USER.get())
                return self.send_json(album or {"detail": "Influencer no encontrada."}, 200 if album else 404)
        if path.startswith("/api/influencer/profiles/") and path.endswith("/album/zip"):
            parts = path.split("/")
            if len(parts) == 7:
                zpath = INFLUENCER_STUDIO.build_profile_album_zip(parts[4], ACTIVE_USER.get())
                if not zpath:
                    return self.send_json({"detail": "Este álbum aún no tiene fotos ni videos."}, 404)
                return self.file_response(zpath)
        if path == "/api/influencer/projects":
            return self.send_json({"projects": INFLUENCER_STUDIO.list_projects(ACTIVE_USER.get())})
        if path.startswith("/api/influencer/projects/"):
            parts = path.split("/")
            if len(parts) == 7 and parts[5] == "file":
                target = INFLUENCER_STUDIO.resolve_project_file(parts[4], ACTIVE_USER.get(), unquote(parts[6]))
                if not target:
                    return self.send_json({"detail": "Archivo no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 5 and parts[4]:
                proj = INFLUENCER_STUDIO.get_project(parts[4], ACTIVE_USER.get())
                return self.send_json(proj or {"detail": "Proyecto no encontrado."}, 200 if proj else 404)
        if path == "/api/sfx-studio/catalog":
            return self.send_json(SFX_STUDIO.catalog())
        if path == "/api/sfx-studio/library":
            return self.send_json({"items": SFX_STUDIO.list_library(ACTIVE_USER.get())})
        if path.startswith("/api/sfx-studio/file/"):
            fname = unquote(path[len("/api/sfx-studio/file/"):])
            target = SFX_STUDIO.get_file(ACTIVE_USER.get(), fname)
            if not target:
                return self.send_json({"detail": "Efecto no encontrado."}, 404)
            return self.file_response(target)
        if path == "/api/video-storyboard/pro/catalog":
            return self.send_json(FILM_STORYBOARD_PRO.catalog())
        if path == "/api/video-storyboard/projects":
            return self.send_json({"projects": FILM_STORYBOARD_PRO.list_projects(ACTIVE_USER.get())})
        if path.startswith("/api/video-storyboard/projects/"):
            parts = path.split("/")
            if len(parts) == 7 and parts[5] == "file":
                target = FILM_STORYBOARD_PRO.get_project_file(ACTIVE_USER.get(), parts[4], unquote(parts[6]))
                if not target:
                    return self.send_json({"detail": "Archivo de proyecto no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 5 and parts[4]:
                proj = FILM_STORYBOARD_PRO.get_project(ACTIVE_USER.get(), parts[4])
                return self.send_json(proj or {"detail": "Proyecto no encontrado."}, 200 if proj else 404)
        if path == "/api/podcast/catalog":
            return self.send_json(podcast_catalog())
        if path == "/api/podcast/hosts":
            return self.send_json({"hosts": PODCAST_STUDIO.list_hosts(ACTIVE_USER.get())})
        if path.startswith("/api/podcast/hosts/") and "/camera/" in path:
            parts = path.split("/")
            if len(parts) == 7:
                try:
                    cam_idx = int(parts[6])
                except ValueError:
                    cam_idx = 0
                target = PODCAST_STUDIO.get_host_camera_path(ACTIVE_USER.get(), parts[4], cam_idx)
                if not target:
                    return self.send_json({"detail": "Imagen de cámara no encontrada."}, 404)
                return self.file_response(target)
        if path == "/api/podcast/projects":
            return self.send_json({"projects": PODCAST_STUDIO.list_projects(ACTIVE_USER.get())})
        if path.startswith("/api/podcast/projects/"):
            parts = path.split("/")
            if len(parts) == 7 and parts[5] == "file":
                target = PODCAST_STUDIO.get_project_file(ACTIVE_USER.get(), parts[4], unquote(parts[6]))
                if not target:
                    return self.send_json({"detail": "Archivo de podcast no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 5 and parts[4]:
                proj = PODCAST_STUDIO.get_project(ACTIVE_USER.get(), parts[4])
                return self.send_json(proj or {"detail": "Proyecto de podcast no encontrado."}, 200 if proj else 404)
        if path == "/api/inpaint-capas/assets":
            return self.send_json({"assets": inpaint_capas.list_assets(ACTIVE_USER.get())})
        if path.startswith("/api/inpaint-capas/assets/file/"):
            fname = Path(unquote(path[len("/api/inpaint-capas/assets/file/"):])).name
            target = (inpaint_capas.CAPAS_ASSETS_DIR / fname).resolve()
            if not target.is_file():
                return self.send_json({"detail": "Asset no encontrado."}, 404)
            return self.file_response(target)
        if path == "/api/react/projects":
            return self.send_json({"projects": _load_react_projects(ACTIVE_USER.get())})
        if path == "/api/documentaries/config":
            return self.send_json(DOCU_STUDIO.public_config())
        if path == "/api/documentaries":
            return self.send_json({"projects": DOCU_STUDIO.list_projects(ACTIVE_USER.get())})
        if path.startswith("/api/documentaries/"):
            parts = path.split("/")
            doc_id = parts[3] if len(parts) > 3 else ""
            if len(parts) >= 6 and parts[4] == "media":
                rel_path = unquote("/".join(parts[5:]))
                target = DOCU_STUDIO.resolve_media_file(doc_id, ACTIVE_USER.get(), rel_path)
                if not target:
                    return self.send_json({"detail": "Archivo de documental no encontrado."}, 404)
                return self.file_response(target)
            if len(parts) == 4 and doc_id:
                proj = DOCU_STUDIO.get_project(doc_id, ACTIVE_USER.get())
                return self.send_json(proj or {"detail": "Documental no encontrado."}, 200 if proj else 404)
        if path == "/api/canvas/projects":
            return self.send_json({"projects": [project for project in read_json(CANVAS_FILE, []) if project.get("owner") == ACTIVE_USER.get()]})
        if path == "/docs":
            return self.send_json({"service": "FeymanField API", "endpoints": ["/api/health", "/api/models", "/api/generations", "/api/canvas/projects"], "message": "Use estos endpoints con JSON. La UI está en /."})
        if path.startswith("/api/outputs/"):
            name = Path(path.rsplit("/", 1)[-1]).name
            if not output_belongs_to(name, ACTIVE_USER.get()):
                return self.send_json({"detail": "Archivo no encontrado."}, 404)
            return self.file_response(DATA_DIR / "outputs" / name)
        if path.startswith("/api/maestro-output/"):
            name = Path(path.rsplit("/", 1)[-1]).name
            if not any(job.get("owner") == ACTIVE_USER.get() and name in job.get("output_files", []) for job in read_json(JOB_FILE, [])):
                return self.send_json({"detail": "Archivo no encontrado."}, 404)
            try:
                request = Request(f"{engine_url()}/api/v1/file/{quote(name)}")
                with urlopen(request, timeout=30) as response:
                    body = response.read()
                    self.send_response(200)
                    self.send_header("Content-Type", response.headers.get_content_type())
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
            except Exception as exc:
                return self.send_json({"detail": f"No se pudo leer la salida de Feyman Engine: {exc}"}, 502)
        if path.startswith("/api/"):
            return self.send_json({"detail": "Ruta no encontrada"}, 404)
        if path.startswith("/assets/"):
            asset = ROOT / "frontend" / path.removeprefix("/assets/")
        else:
            asset = ROOT / "frontend" / ("index.html" if session else "landing.html")
        try:
            safe = asset.resolve().is_relative_to((ROOT / "frontend").resolve())
        except AttributeError:
            safe = (ROOT / "frontend").resolve() in asset.resolve().parents
        if not asset.exists() or not asset.is_file() or not safe:
            asset = ROOT / "frontend" / "index.html"
        return self.file_response(asset)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        session = _session_user(self)
        if path not in {"/api/auth/login", "/api/auth/logout", "/api/auth/bootstrap"} and path.startswith("/api/") and not session:
            return self.send_json({"detail": "Inicia sesión para continuar."}, 401)
        credit_exempt_paths = {"/api/auth/login", "/api/auth/logout", "/api/credits/acknowledge", "/api/admin/credits", "/api/settings", "/api/uploads", "/api/youtube/shorts/loras/upload", "/api/youtube/shorts/voice-pace", "/api/local-video-upscale/upload", "/api/audio/references", "/api/audio/profiles", "/api/audio/transcriptions", "/api/audio/models/omnivoice/download", "/api/audio/music/models/download", "/api/audio/music/generate", "/api/audio/sfx/models/download", "/api/audio/sfx/generate", "/api/audio/mixer/generate", "/api/youtube/shorts/reset", "/api/canvas/projects", "/api/courses/ideas", "/api/courses/plan", "/api/courses/brand-logo", "/api/influencer/profiles", "/api/influencer/ideas", "/api/influencer/plan"}
        credit_exempt = (path in credit_exempt_paths or path.startswith("/api/canvas/projects/") and (path.endswith("/nodes") or path.endswith("/edges") or path.endswith("/save"))
                         or path.startswith("/api/audio/profiles/") and path.endswith("/delete")
                         or path.startswith("/api/audio/jobs/") and path.endswith("/cancel")
                         or path.startswith("/api/audio/revoice/jobs/") and path.endswith("/cancel")
                         or path.startswith("/api/generations/") and path.endswith(("/delete", "/cancel"))
                         or path.startswith("/api/youtube/shorts/video/") and path.endswith("/cancel")
                         or path.startswith("/api/youtube/shorts/video/") and path.endswith("/assemble")
                         or path.startswith("/api/youtube/shorts/video/") and path.endswith("/apply-lower-third")
                         or path.startswith("/api/youtube/shorts/lower-thirds/")
                         or path.startswith("/api/courses/") and path.endswith(("/update", "/cancel", "/delete", "/quizzes"))
                         or path == "/api/novels" or path.startswith("/api/novels/")
                         or path == "/api/audiobooks" or path.startswith("/api/audiobooks/")
                         or path.startswith("/api/influencer/profiles/") and path.endswith("/delete")
                         or path.startswith("/api/influencer/projects/") and path.endswith(("/update", "/cancel", "/delete"))
                         or path in {"/api/podcast/hosts", "/api/podcast/plan", "/api/podcast/plan-audio", "/api/video-storyboard/projects", "/api/video-storyboard/pro/voice-line", "/api/video-storyboard/pro/assemble", "/api/sfx-studio/library", "/api/sfx-studio/apply"}
                         or path.startswith("/api/sfx-studio/library/") and path.endswith("/delete")
                         or path.startswith("/api/video-storyboard/projects/") and path.endswith(("/music", "/delete"))
                         or path.startswith("/api/podcast/hosts/") and path.endswith("/delete")
                         or path == "/api/h3/identities"
                         or path.startswith("/api/h3/identities/")
                         or path.startswith("/api/podcast/projects/") and path.endswith(("/update", "/regenerate", "/keyframe", "/cancel", "/delete"))
                         or path == "/api/documentaries" or path.startswith("/api/documentaries/")
                         or path.startswith("/api/inpaint-capas/")
                         or path.startswith("/api/react/"))
        if path.startswith("/api/") and not credit_exempt and session:
            credits = credit_snapshot(session["username"])
            if credits["balance"] <= 0:
                return self.send_json({"detail": "Te quedaste sin Fotons. Se desbloqueará al recibir una recarga o comprar más.", "credits": credits}, 402)
        if path == "/api/auth/bootstrap":
            if self.client_address[0] not in {"127.0.0.1", "::1"}:
                return self.send_json({"detail": "La creación inicial debe hacerse desde el equipo donde está instalada FeymanField."}, 403)
            try:
                data = self.body(); username = str(data.get("username", "")).strip().lower(); password = str(data.get("password", "")); display = str(data.get("display_name", "")).strip()
                if not re.fullmatch(r"[a-z0-9_.-]{3,32}", username): return self.send_json({"detail": "Usuario inválido: usa 3–32 letras, números, punto, guion o guion bajo."}, 400)
                if len(password) < 12: return self.send_json({"detail": "Usa una contraseña de al menos 12 caracteres."}, 400)
                if len(display) > 80: return self.send_json({"detail": "El nombre visible supera 80 caracteres."}, 400)
                if not _write_initial_admin(username, password, display): return self.send_json({"detail": "La cuenta inicial ya fue configurada."}, 409)
                return self.send_json({"ok": True}, 201)
            except (ValueError, TypeError, json.JSONDecodeError): return self.send_json({"detail": "Datos de cuenta no válidos."}, 400)
        if path == "/api/auth/login":
            try:
                data = self.body()
                username = str(data.get("username", "")).strip().lower()
                password = str(data.get("password", ""))
                accounts = read_json(AUTH_FILE, {})
                record = accounts.get(username)
                if not record or not hmac.compare_digest(_password_digest(password, record["salt"]), record["password_hash"]):
                    return self.send_json({"detail": "Usuario o contraseña incorrectos."}, 401)
                with SESSION_LOCK:
                    for expired in [key for key, value in SESSIONS.items() if value["expires"] <= time.time()]:
                        SESSIONS.pop(expired, None)
                    prior_sessions = [(key, value) for key, value in SESSIONS.items() if value["username"] == username]
                    active_gpus = _active_gpu_ids() or [0]
                    # Multi-user concurrent login: prefer a free GPU first (for 2-GPU setups),
                    # otherwise share the GPU with the fewest active sessions so jobs queue cleanly.
                    session_counts = {gid: 0 for gid in active_gpus}
                    for value in SESSIONS.values():
                        if value["username"] != username and value["gpu_id"] in session_counts:
                            session_counts[value["gpu_id"]] += 1
                    prior_gpu = prior_sessions[0][1]["gpu_id"] if prior_sessions else None
                    if prior_gpu in session_counts and session_counts[prior_gpu] == 0:
                        gpu_id = prior_gpu
                    else:
                        gpu_id = min(active_gpus, key=lambda gid: (session_counts[gid], gid))
                    ACTIVE_GPU.set(gpu_id)
                    try:
                        engine_request("/api/v1/models", timeout=2)
                    except Exception:
                        return self.send_json({"detail": f"La estación de render {gpu_id + 1} todavía está iniciando. Intenta de nuevo en un momento."}, 503)
                    # Mantener cookie estable sin rotarla ni tumbar sesiones activas (navegador + Hermes).
                    existing_cookie = next(
                        (part.strip().split("=", 1)[1] for part in self.headers.get("Cookie", "").split(";") if part.strip().startswith(SESSION_COOKIE + "=")),
                        "",
                    )
                    if existing_cookie and existing_cookie in SESSIONS and SESSIONS[existing_cookie].get("username") == username:
                        token = existing_cookie
                    elif prior_sessions:
                        token = prior_sessions[0][0]
                    else:
                        token = secrets.token_urlsafe(32)
                    SESSIONS[token] = {"username": username, "display_name": record["display_name"], "gpu_id": gpu_id, "is_admin": bool(record.get("is_admin")), "expires": time.time() + SESSION_TTL}
                    _save_persisted_sessions()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Set-Cookie", f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}")
                response_body = json.dumps({"authenticated": True, "user": {"username": username, "display_name": record["display_name"], "gpu_id": gpu_id, "is_admin": bool(record.get("is_admin"))}, "credits": credit_snapshot(username)}).encode()
                self.send_header("Content-Length", str(len(response_body)))
                self.end_headers()
                self.wfile.write(response_body)
                return
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send_json({"detail": "Solicitud de acceso no válida."}, 400)
        if path == "/api/auth/logout":
            found = _cookie_session(self)
            if found:
                with SESSION_LOCK:
                    SESSIONS.pop(found[0], None)
                    _save_persisted_sessions()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        if path == "/api/credits/acknowledge":
            return self.send_json(acknowledge_credit_welcome(session["username"]))
        if path == "/api/admin/credits":
            if not session.get("is_admin"):
                return self.send_json({"detail": "No tienes permiso para administrar créditos."}, 403)
            try:
                data = self.body()
                username = str(data.get("username", "")).strip().lower()
                amount = int(data.get("amount", 0))
                accounts = read_json(AUTH_FILE, {})
                if username not in accounts or not 1 <= amount <= 20000:
                    return self.send_json({"detail": "Elige una cuenta y una recarga entre 1 y 20,000 Fotons."}, 400)
                credits = change_credits(username, amount, f"manual:{uuid.uuid4().hex}", f"Recarga asignada por {session['username']}")
                return self.send_json({"username": username, "credits": credits}, 200)
            except (ValueError, TypeError, json.JSONDecodeError):
                return self.send_json({"detail": "Datos de recarga no válidos."}, 400)
        if path == "/api/youtube/shorts/reset":
            with VIDEO_LOCK:
                user_operations = [item for item in VIDEO_OPS.values() if item.get("owner") == ACTIVE_USER.get()]
                if any(item.get("status") in {"queued", "running"} for item in user_operations):
                    return self.send_json({"detail": "Hay una generación de video en curso. Espera a que termine antes de reiniciar el flujo."}, 409)
                for item in user_operations:
                    item["hidden_from_latest"] = True
                    item["updated_at"] = time.time()
                write_json(VIDEO_JOB_FILE, list(VIDEO_OPS.values()))
            return self.send_json({"status": "reset"})
        try:
            if path.startswith("/api/audio/jobs/") and path.endswith("/cancel"):
                job_id = path[len("/api/audio/jobs/"):-len("/cancel")].strip("/")
                job = _get_voice_job(job_id, session["username"])
                if not job:
                    return self.send_json({"detail": "Síntesis de voz no encontrada."}, 404)
                if job.get("status") in {"completed", "failed", "cancelled"}:
                    return self.send_json({"id": job_id, "status": job.get("status"), "already_finished": True})
                with VOICE_JOB_LOCK:
                    VOICE_CANCEL_REQUESTS.add(job_id)
                    process = VOICE_PROCESSES.get(job_id)
                if process and process.poll() is None:
                    with contextlib.suppress(Exception):
                        process.terminate()
                upstream_id = str(job.get("upstream_job_id") or "")
                if upstream_id:
                    gpu_token = ACTIVE_GPU.set(int(job.get("gpu_id", 0)))
                    try:
                        with contextlib.suppress(Exception):
                            engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                    finally:
                        ACTIVE_GPU.reset(gpu_token)
                _update_voice_job(job_id, status="cancelling", message="Cancelando síntesis de voz…")
                return self.send_json({"id": job_id, "status": "cancelling"}, 202)
            if path == "/api/audio/models/omnivoice/download":
                return self.send_json(start_omnivoice_install(), 202)
            if path == "/api/audio/music/models/download":
                state = music_model_status()
                if state.get("status") == "unavailable":
                    return self.send_json({"detail": state.get("message")}, 503)
                if state.get("status") == "ready":
                    return self.send_json(state)
                try:
                    result = engine_request(f"/api/v1/models/{MUSIC_MODEL_ID}/download", method="POST", timeout=20)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo iniciar la descarga ACE-Step: {exc}"}, 502)
                return self.send_json(result, 202)
            if path == "/api/audio/music/generate":
                data = self.body()
                prompt = str(data.get("prompt") or "").strip()
                lyrics = str(data.get("lyrics") or "").strip()
                instrumental = data.get("instrumental") is True
                if not prompt or len(prompt) > 2000:
                    return self.send_json({"detail": "Describe el estilo musical (hasta 2,000 caracteres)."}, 400)
                if len(lyrics) > 5000:
                    return self.send_json({"detail": "La letra no puede superar 5,000 caracteres."}, 400)
                if not instrumental and not lyrics:
                    return self.send_json({"detail": "Escribe la letra o activa el modo instrumental."}, 400)
                try:
                    duration = int(data.get("duration_seconds", 5))
                except (TypeError, ValueError, OverflowError):
                    return self.send_json({"detail": "Elige una duración válida de 5, 10 o 15 segundos."}, 400)
                if duration not in {5, 10, 15}:
                    return self.send_json({"detail": "La duración debe ser de 5, 10 o 15 segundos."}, 400)
                try:
                    seed = int(data.get("seed", -1))
                except (TypeError, ValueError, OverflowError):
                    return self.send_json({"detail": "La semilla debe ser un número entero."}, 400)
                if seed < -1 or seed > 2147483647:
                    return self.send_json({"detail": "La semilla debe estar entre 0 y 2,147,483,647."}, 400)
                model_state = music_model_status()
                if model_state.get("status") == "unavailable":
                    return self.send_json({"detail": model_state.get("message")}, 503)
                if model_state.get("status") != "ready":
                    return self.send_json({"detail": "ACE-Step todavía no está listo. Descarga el modelo desde este panel.", "model": model_state}, 409)
                job_id = uuid.uuid4().hex
                cost = 1
                credits = change_credits(ACTIVE_USER.get(), -cost, f"music:{job_id}", "Generación musical ACE-Step")
                if not credits:
                    return self.send_json({"detail": "Esta generación requiere 1 Foton y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                job = {
                    "id": job_id, "owner": ACTIVE_USER.get(), "gpu_id": ACTIVE_GPU.get(),
                    "model_id": MUSIC_MODEL_ID, "prompt": prompt, "lyrics": lyrics,
                    "instrumental": instrumental, "duration_requested": duration, "seed": seed,
                    "status": "queued", "phase": "queued", "progress": 0,
                    "message": "En espera de la GPU…", "credit_cost": cost, "created_at": now(),
                }
                with MUSIC_JOB_LOCK:
                    MUSIC_JOBS[job_id] = job
                    jobs = read_json(MUSIC_JOBS_FILE, [])
                    jobs.insert(0, job)
                    write_json(MUSIC_JOBS_FILE, jobs[:1000])
                spawn_user_task(_run_music_generation, job_id)
                return self.send_json({"id": job_id, "status": "queued", "model_id": MUSIC_MODEL_ID,
                                       "credit_cost": cost, "credits": credits}, 202)
            if path == "/api/audio/sfx/models/download":
                try:
                    state = engine_request("/api/v1/tools/sound-effects/prepare", method="POST", timeout=30)
                except HTTPError as exc:
                    try:
                        payload = json.loads(exc.read().decode("utf-8"))
                    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                        payload = {}
                    return self.send_json({"detail": payload.get("detail") or "Feyman Engine rechazó la preparación del modelo."}, exc.code)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo preparar MMAudio: {exc}"}, 502)
                return self.send_json(state, 202 if state.get("status") == "downloading" else 200)
            if path == "/api/audio/sfx/generate":
                data = self.body()
                prompt = str(data.get("prompt") or "").strip()
                negative_prompt = str(data.get("negative_prompt") or "").strip()
                if not prompt or len(prompt) > 2000:
                    return self.send_json({"detail": "Describe el efecto de sonido (hasta 2,000 caracteres)."}, 400)
                if len(negative_prompt) > 1000:
                    return self.send_json({"detail": "La lista de sonidos a evitar no puede superar 1,000 caracteres."}, 400)
                try:
                    duration = int(data.get("duration_seconds", 5))
                except (TypeError, ValueError, OverflowError):
                    return self.send_json({"detail": "Elige una duración válida de 3, 5, 10, 15 o 20 segundos."}, 400)
                if duration not in {3, 5, 10, 15, 20}:
                    return self.send_json({"detail": "La duración debe ser 3, 5, 10, 15 o 20 segundos."}, 400)
                try:
                    seed = int(data.get("seed", -1))
                except (TypeError, ValueError, OverflowError):
                    return self.send_json({"detail": "La semilla debe ser un número entero."}, 400)
                if seed < -1 or seed > 2147483647:
                    return self.send_json({"detail": "La semilla debe estar entre 0 y 2,147,483,647."}, 400)
                try:
                    model = engine_request("/api/v1/tools/sound-effects/status", timeout=10)
                except Exception as exc:
                    return self.send_json({"detail": f"El motor local no está disponible: {exc}"}, 503)
                if model.get("status") != "ready":
                    return self.send_json({"detail": "Prepara MMAudio antes de generar. La preparación del modelo no consume Fotons.", "model": model}, 409)
                video_path = ""
                source_duration = None
                raw_video = str(data.get("video_guide") or "").strip()
                if raw_video:
                    try:
                        source = Path(raw_video).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source = None
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    if not source or not source.is_file() or not source.is_relative_to(upload_root):
                        return self.send_json({"detail": "Sube un video válido para sincronizar los efectos."}, 400)
                    if not upload_belongs_to(source, ACTIVE_USER.get()):
                        return self.send_json({"detail": "El video de referencia no pertenece a esta sesión."}, 403)
                    if source.suffix.lower() not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}:
                        return self.send_json({"detail": "Sound Effects acepta MP4, MOV, WebM, MKV o AVI."}, 400)
                    probe = _ffprobe_binary()
                    if not probe:
                        return self.send_json({"detail": "No se encontró FFprobe para validar el video."}, 503)
                    try:
                        result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        media = json.loads(result.stdout)
                        source_duration = float(media.get("format", {}).get("duration") or 0)
                        has_video = any(item.get("codec_type") == "video" for item in media.get("streams", []))
                    except (OSError, subprocess.SubprocessError, ValueError, TypeError, json.JSONDecodeError):
                        return self.send_json({"detail": "El video de referencia está dañado o no se puede leer."}, 400)
                    if not has_video or not math.isfinite(source_duration) or not 0 < source_duration <= 20:
                        return self.send_json({"detail": "El video debe tener una pista válida y durar hasta 20 segundos."}, 400)
                    video_path = str(source)
                job_id = uuid.uuid4().hex
                cost = 1
                credits = change_credits(ACTIVE_USER.get(), -cost, f"audio:sfx:{job_id}", "Generación de efectos MMAudio")
                if not credits:
                    return self.send_json({"detail": "Esta generación requiere 1 Foton y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                job = {
                    "id": job_id, "owner": ACTIVE_USER.get(), "gpu_id": ACTIVE_GPU.get(),
                    "prompt": prompt, "negative_prompt": negative_prompt, "seed": seed,
                    "duration_requested": source_duration or duration, "video_guide": video_path,
                    "video_guided": bool(video_path), "source_duration": source_duration,
                    "status": "queued", "phase": "queued", "progress": 0,
                    "message": "En espera de MMAudio…", "credit_cost": cost, "created_at": now(),
                }
                _update_sfx_job(job_id, **job)
                spawn_user_task(_run_sound_effect_job, job_id)
                return self.send_json({"id": job_id, "status": "queued", "credit_cost": cost, "credits": credits}, 202)
            if path.startswith("/api/audio/revoice/jobs/") and path.endswith("/cancel"):
                job_id = path.split("/")[-2]
                job = _get_revoice_job(job_id, session["username"])
                if not job:
                    return self.send_json({"detail": "Trabajo Revoice no encontrado."}, 404)
                if job.get("status") in {"completed", "failed", "cancelled"}:
                    return self.send_json({"detail": "El trabajo ya terminó."}, 409)
                _update_revoice_job(job_id, cancel_requested=True, message="Cancelando Revoice…")
                upstream_id = str(job.get("upstream_job_id") or "")
                if upstream_id:
                    try:
                        engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                    except Exception:
                        pass
                return self.send_json({"id": job_id, "status": "cancelling"}, 202)
            if path == "/api/audio/revoice/generate":
                data = self.body()
                video_value = str(data.get("video_path") or "").strip()
                reference_value = str(data.get("voice_ref_path") or "").strip()
                if not upload_belongs_to(video_value, session["username"]):
                    return self.send_json({"detail": "Sube un video válido desde esta sesión."}, 400)
                video_path = Path(video_value).resolve(strict=True)
                if video_path.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}:
                    return self.send_json({"detail": "Revoice acepta videos MP4, MOV, MKV, WebM, AVI o M4V."}, 400)
                if not upload_belongs_to(reference_value, session["username"]):
                    return self.send_json({"detail": "Sube una referencia de voz válida desde esta sesión."}, 400)
                reference_path = Path(reference_value).resolve(strict=True)
                if reference_path.suffix.lower() not in {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus"}:
                    return self.send_json({"detail": "La referencia debe ser audio compatible."}, 400)
                if video_path.stat().st_size > 500 * 1024 * 1024 or reference_path.stat().st_size > 120 * 1024 * 1024:
                    return self.send_json({"detail": "Video: máximo500 MB; referencia: máximo120 MB."}, 413)
                probe = _ffprobe_binary()
                if not probe:
                    return self.send_json({"detail": "FFprobe no está disponible para validar los archivos."}, 503)
                try:
                    video_info = json.loads(subprocess.run([str(probe), "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(video_path)], capture_output=True, text=True, timeout=25, check=True).stdout)
                    voice_info = json.loads(subprocess.run([str(probe), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(reference_path)], capture_output=True, text=True, timeout=25, check=True).stdout)
                    duration = float(video_info.get("format", {}).get("duration") or 0)
                    voice_duration = float(voice_info.get("format", {}).get("duration") or 0)
                    if not any(item.get("codec_type") == "video" for item in video_info.get("streams", [])) or not any(item.get("codec_type") == "audio" for item in video_info.get("streams", [])):
                        raise ValueError("El video debe contener pistas de audio y video.")
                    if not voice_info.get("streams"):
                        raise ValueError("La referencia no contiene audio válido.")
                    if not math.isfinite(duration) or not 0 < duration <= 30:
                        raise ValueError("El video debe durar hasta30 segundos.")
                    if not math.isfinite(voice_duration) or not 0.5 <= voice_duration <= 25:
                        raise ValueError("La muestra de voz debe durar entre0.5 y25 segundos.")
                except (OSError, subprocess.SubprocessError, TypeError, ValueError, json.JSONDecodeError) as exc:
                    return self.send_json({"detail": str(exc) or "No se pudieron leer los archivos de audio/video."}, 400)
                try:
                    steps = int(data.get("diffusion_steps", 12))
                    cfg_rate = float(data.get("cfg_rate", 0.5))
                except (TypeError, ValueError, OverflowError):
                    return self.send_json({"detail": "Los parámetros de SeedVC no son válidos."}, 400)
                if not 4 <= steps <= 25 or not math.isfinite(cfg_rate) or not 0.1 <= cfg_rate <= 1.5:
                    return self.send_json({"detail": "Pasos SeedVC:4–25; CFG:0.1–1.5."}, 400)
                job_id = uuid.uuid4().hex
                cost = 5
                credits = change_credits(session["username"], -cost, f"audio:revoice:{job_id}", "Conversión de voz en video")
                if not credits:
                    return self.send_json({"detail": "Revoice requiere5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(session["username"])}, 402)
                job = {"id": job_id, "owner": session["username"], "gpu_id": session.get("gpu_id", 0),
                       "video_path": str(video_path), "voice_ref_path": str(reference_path),
                       "source_name": video_path.name, "duration_requested": duration,
                       "diffusion_steps": steps, "cfg_rate": cfg_rate, "credit_cost": cost,
                       "status": "queued", "phase": "queued", "progress": 0,
                       "message": "En espera de SeedVC…", "created_at": now()}
                _update_revoice_job(job_id, **job)
                spawn_user_task(_run_revoice_job, job_id)
                return self.send_json({"id": job_id, "status": "queued", "credit_cost": cost, "credits": credits}, 202)
            if path == "/api/audio/mixer/generate":
                data = self.body()
                tracks = data.get("tracks") if isinstance(data.get("tracks"), list) else []
                if not 2 <= len(tracks) <= 4:
                    return self.send_json({"detail": "Selecciona entre 2 y 4 pistas de audio."}, 400)
                ffmpeg, ffprobe = _ffmpeg_binary(), _ffprobe_binary()
                if not ffmpeg or not ffprobe:
                    return self.send_json({"detail": "FFmpeg y FFprobe deben estar disponibles para mezclar audio."}, 503)
                inputs, gains = [], []
                try:
                    for track in tracks:
                        if not isinstance(track, dict):
                            raise ValueError("Formato de pista no válido.")
                        path_value = str(track.get("path") or "")
                        if not upload_belongs_to(path_value, session["username"]):
                            raise ValueError("Una pista no pertenece a tu sesión o ya no está disponible.")
                        source = Path(path_value).resolve(strict=True)
                        if source.stat().st_size > 100 * 1024 * 1024:
                            raise ValueError("Cada pista debe pesar como máximo 100 MB.")
                        probe = subprocess.run([str(ffprobe), "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        if not (probe.stdout or "").strip():
                            raise ValueError("Una entrada no contiene una pista de audio válida.")
                        duration = float(subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(source)], capture_output=True, text=True, timeout=20, check=True).stdout.strip())
                        if not math.isfinite(duration) or duration <= 0 or duration > 60:
                            raise ValueError("Cada pista debe durar entre 0 y 60 segundos.")
                        gain = float(track.get("gain", 1))
                        if not math.isfinite(gain) or not 0 <= gain <= 2:
                            raise ValueError("El nivel de cada pista debe estar entre 0 y 200 %.")
                        inputs.append(source); gains.append(gain)
                except (OSError, subprocess.SubprocessError, TypeError, ValueError, OverflowError) as exc:
                    return self.send_json({"detail": str(exc) or "No se pudo validar una pista de audio."}, 400)
                output_name = f"audio-mix-{uuid.uuid4().hex}.wav"
                output_path = DATA_DIR / "outputs" / output_name
                output_path.parent.mkdir(parents=True, exist_ok=True)
                filters = "".join(f"[{i}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={gain:.3f}[a{i}];" for i, gain in enumerate(gains))
                filters += "".join(f"[a{i}]" for i in range(len(inputs))) + f"amix=inputs={len(inputs)}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95[out]"
                command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y"]
                for source in inputs:
                    command += ["-i", str(source)]
                command += ["-filter_complex", filters, "-map", "[out]", "-c:a", "pcm_s16le", "-ar", "48000", str(output_path)]
                try:
                    subprocess.run(command, capture_output=True, text=True, timeout=120, check=True)
                    result_duration = float(subprocess.run([str(ffprobe), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(output_path)], capture_output=True, text=True, timeout=20, check=True).stdout.strip())
                    if not output_path.is_file() or output_path.stat().st_size <= 44 or not math.isfinite(result_duration) or result_duration <= 0:
                        raise RuntimeError("La mezcla generada está vacía o no es válida.")
                    register_output(output_name, session["username"])
                except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as exc:
                    output_path.unlink(missing_ok=True)
                    return self.send_json({"detail": f"No se pudo mezclar el audio: {exc}"}, 500)
                return self.send_json({"status": "completed", "output": f"/api/outputs/{output_name}", "duration_seconds": result_duration, "size_bytes": output_path.stat().st_size, "sample_rate": 48000, "channels": 2})
            if path == "/api/faymanlive/render":
                if __package__:
                    from .faymanlive import render_reply
                else:
                    from faymanlive import render_reply
                return render_reply(self, ACTIVE_GPU.get())
            if path == "/api/audio/transcriptions":
                data = self.body()
                reference = owned_voice_reference(ACTIVE_USER.get(), data.get("reference_id"))
                if not reference:
                    return self.send_json({"detail": "Sube primero un audio de referencia válido."}, 400)
                transcription_id = uuid.uuid4().hex
                transcription = {
                    "id": transcription_id, "owner": ACTIVE_USER.get(), "gpu_id": ACTIVE_GPU.get(),
                    "audio_path": str(reference), "status": "queued", "progress": 0,
                    "message": "Preparando el transcriptor local…", "created_at": now(),
                }
                _update_voice_transcription(transcription_id, **transcription)
                spawn_user_task(_run_voice_transcription, transcription_id)
                return self.send_json({"id": transcription_id, "status": "queued"}, 202)
            if path == "/api/audio/references":
                try:
                    filename, suffix, payload = parse_audio_multipart(self)
                    reference_id = uuid.uuid4().hex
                    owner_dir = VOICE_REFERENCE_ROOT / ACTIVE_USER.get()
                    owner_dir.mkdir(parents=True, exist_ok=True)
                    reference_path = owner_dir / f"{reference_id}{suffix}"
                    reference_path.write_bytes(payload)
                    return self.send_json({
                        "reference_id": reference_id, "name": filename,
                        "size_bytes": len(payload), "url": f"/api/audio/references/{reference_id}",
                    }, 201)
                except (ValueError, subprocess.TimeoutExpired) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
            if path == "/api/local-video-upscale/upload":
                try:
                    filename, suffix, payload = parse_local_video_multipart(self)
                    owner_key = hashlib.sha256(session["username"].encode("utf-8")).hexdigest()
                    upload_dir = DATA_DIR / "uploads" / "local-video-upscale" / owner_key
                    upload_dir.mkdir(parents=True, exist_ok=True)
                    destination = upload_dir / f"{uuid.uuid4().hex}{suffix}"
                    destination.write_bytes(payload)
                    return self.send_json({"path": str(destination), "filename": filename, "size": len(payload)}, 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
            if path == "/api/audio/profiles":
                data = self.body()
                name = str(data.get("name") or "").strip()[:80]
                voice_type = str(data.get("voice_type") or "clone")
                reference_id = str(data.get("reference_id") or "")
                requested_profile_id = str(data.get("profile_id") or "")
                existing_profile = next((item for item in _voice_profiles(ACTIVE_USER.get()) if item.get("id") == requested_profile_id and item.get("voice_type") == "design"), None) if requested_profile_id else None
                if requested_profile_id and not existing_profile:
                    return self.send_json({"detail": "El perfil de diseño ya no está disponible."}, 404)
                profile_id = existing_profile["id"] if existing_profile else uuid.uuid4().hex
                if not name:
                    return self.send_json({"detail": "Escribe un nombre para el perfil."}, 400)
                model_id = str(data.get("model_id") or "omnivoice")
                if voice_type == "design":
                    design_prompt = str(data.get("design_prompt") or "").strip()[:5000]
                    voice_description = str(data.get("voice_description") or "").strip()[:1000]
                    voice_details = data.get("voice_details") if isinstance(data.get("voice_details"), dict) else {}
                    if not design_prompt and not voice_description and not voice_details:
                        return self.send_json({"detail": "Describe las características de la voz para guardar el perfil."}, 400)
                    if model_id != "omnivoice":
                        return self.send_json({"detail": "Los perfiles de voz diseñada se guardan con OmniVoice."}, 400)
                    profile = {
                        "id": profile_id, "owner": ACTIVE_USER.get(), "name": name,
                        "voice_type": "design", "reference_id": "", "reference_name": "",
                        "reference_text": "", "design_prompt": design_prompt,
                        "voice_description": voice_description,
                        "voice_details": voice_details,
                        "model_id": model_id, "language": str(data.get("language") or "Spanish")[:40],
                        "seed": int(data.get("seed") or 0), "created_at": (existing_profile or {}).get("created_at", now()),
                        "updated_at": now(),
                    }
                else:
                    reference = owned_voice_reference(ACTIVE_USER.get(), reference_id)
                    if not reference:
                        return self.send_json({"detail": "La referencia de voz ya no está disponible."}, 404)
                    if model_id not in {item["id"] for item in audio_clone_models()}:
                        return self.send_json({"detail": "Selecciona un modelo de clonación disponible."}, 400)
                    profile = {
                        "id": uuid.uuid4().hex, "owner": ACTIVE_USER.get(), "name": name,
                        "voice_type": "clone", "reference_id": reference_id,
                        "reference_name": Path(reference.name).name,
                        "reference_text": str(data.get("reference_text") or "").strip()[:5000],
                        "design_prompt": "", "voice_description": "", "voice_details": {},
                        "model_id": model_id, "language": str(data.get("language") or "Spanish")[:40],
                        "created_at": now(),
                    }
                avatar_data = str(data.get("avatar") or "")
                if not avatar_data and existing_profile and existing_profile.get("avatar_name"):
                    profile["avatar_name"] = existing_profile["avatar_name"]
                if avatar_data:
                    match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)", avatar_data)
                    if not match:
                        return self.send_json({"detail": "El avatar debe ser PNG, JPG o WebP."}, 400)
                    try:
                        avatar_bytes = base64.b64decode(match.group(2), validate=True)
                    except (ValueError, base64.binascii.Error):
                        return self.send_json({"detail": "El avatar no se pudo leer."}, 400)
                    if not avatar_bytes or len(avatar_bytes) > 5 * 1024 * 1024:
                        return self.send_json({"detail": "El avatar debe pesar menos de 5 MB."}, 400)
                    extension = {"png": ".png", "jpeg": ".jpg", "webp": ".webp"}[match.group(1)]
                    avatar_path = VOICE_REFERENCE_ROOT / ACTIVE_USER.get() / "avatars" / f"{profile['id']}{extension}"
                    avatar_path.parent.mkdir(parents=True, exist_ok=True)
                    avatar_path.write_bytes(avatar_bytes)
                    profile["avatar_name"] = avatar_path.name
                _save_voice_profile(profile)
                sample_job_id = str(data.get("sample_job_id") or "")
                if voice_type == "design" and sample_job_id:
                    sample_job = _get_voice_job(sample_job_id, ACTIVE_USER.get())
                    if sample_job and sample_job.get("voice_type") == "design" and sample_job.get("status") == "completed":
                        _update_voice_job(sample_job_id, profile_id=profile["id"])
                return self.send_json({
                    "id": profile["id"], "name": profile["name"], "model_id": profile["model_id"],
                    "language": profile["language"], "reference_url": f"/api/audio/profiles/{profile['id']}/reference",
                    "voice_type": profile.get("voice_type", "clone"),
                    "design_prompt": profile.get("design_prompt", ""),
                    "voice_details": profile.get("voice_details", {}),
                    "voice_description": profile.get("voice_description", ""),
                    "avatar_url": f"/api/audio/profiles/{profile['id']}/avatar" if profile.get("avatar_name") else "",
                }, 201)
            if path.startswith("/api/audio/profiles/") and path.endswith("/delete"):
                profile_id = path.split("/")[-2]
                avatar = owned_voice_avatar(ACTIVE_USER.get(), profile_id)
                with VOICE_PROFILE_LOCK:
                    profiles = read_json(VOICE_PROFILES_FILE, [])
                    before = len(profiles)
                    profiles = [item for item in profiles if not (item.get("id") == profile_id and item.get("owner") == ACTIVE_USER.get())]
                    if len(profiles) == before:
                        return self.send_json({"detail": "Perfil de voz no encontrado."}, 404)
                    write_json(VOICE_PROFILES_FILE, profiles)
                if avatar:
                    avatar.unlink(missing_ok=True)
                return self.send_json({"deleted": True})
            if path == "/api/audio/synthesize":
                data = self.body()
                text_to_speak = str(data.get("text") or "").strip()
                if data.get("spell_dates") is True:
                    text_to_speak = _spell_spanish_dates(text_to_speak)
                if not text_to_speak or len(text_to_speak) > 20000:
                    return self.send_json({"detail": "Escribe un texto de hasta 20,000 caracteres."}, 400)
                profile_id = str(data.get("profile_id") or "")
                profile = next((item for item in _voice_profiles(ACTIVE_USER.get()) if item.get("id") == profile_id), None) if profile_id else None
                voice_type = str((profile or {}).get("voice_type") or data.get("voice_type") or "clone")
                reference = None
                design_prompt = ""
                if voice_type == "design":
                    design_prompt = str((profile or {}).get("design_prompt") or data.get("design_prompt") or "").strip()[:5000]
                else:
                    reference_id = str(profile.get("reference_id") if profile else data.get("reference_id") or "")
                    reference = owned_voice_reference(ACTIVE_USER.get(), reference_id)
                    if not reference:
                        return self.send_json({"detail": "Selecciona un perfil guardado o carga una referencia de voz."}, 400)
                model_id = str(data.get("model_id") or (profile or {}).get("model_id") or "omnivoice")
                if model_id == "omnivoice" and not omnivoice_ready():
                    return self.send_json({"detail": "OmniVoice necesita descargarse antes del primer uso.", "omnivoice": _load_omnivoice_setup()}, 409)
                model = (
                    {"id": "omnivoice", "name": "OmniVoice · local FeymanField"}
                    if model_id == "omnivoice"
                    else next((item for item in audio_clone_models() if item["id"] == model_id), None)
                )
                if not model:
                    return self.send_json({"detail": "El modelo seleccionado no está disponible para clonar voz."}, 400)
                if voice_type == "design" and model_id != "omnivoice":
                    return self.send_json({"detail": "DisenarVoz usa el pipeline nativo de OmniVoice."}, 400)
                job_id = uuid.uuid4().hex
                cost = 1
                credits = change_credits(ACTIVE_USER.get(), -cost, f"audio:synthesis:{job_id}", "Síntesis de voz clonada")
                if not credits:
                    return self.send_json({"detail": "Esta síntesis requiere 1 Foton y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                try:
                    raw_target_duration = float(data.get("target_duration") or 0)
                except (TypeError, ValueError):
                    raw_target_duration = 0.0
                target_duration = raw_target_duration if (math.isfinite(raw_target_duration) and 10 <= raw_target_duration <= 1080) else 0.0
                job = {
                    "id": job_id, "owner": ACTIVE_USER.get(), "gpu_id": ACTIVE_GPU.get(),
                    "profile_id": profile_id or None, "model_id": model_id, "model_name": model["name"],
                    "voice_type": voice_type, "design_prompt": design_prompt,
                    "seed": int(data.get("seed") or (profile or {}).get("seed") or 0),
                    "reference_path": str(reference) if reference else "", "reference_text": str((profile or {}).get("reference_text") or data.get("reference_text") or "")[:5000],
                    "text": text_to_speak, "language": str(data.get("language") or (profile or {}).get("language") or "Spanish")[:40],
                    "target_duration": target_duration,
                    "status": "queued", "phase": "queued", "progress": 0, "message": "En espera de la GPU…",
                    "credit_cost": cost, "created_at": now(),
                }
                with VOICE_JOB_LOCK:
                    VOICE_JOBS[job_id] = job
                    jobs = read_json(VOICE_JOBS_FILE, [])
                    jobs.insert(0, job)
                    write_json(VOICE_JOBS_FILE, jobs[:1000])
                spawn_user_task(_run_voice_synthesis, job_id)
                return self.send_json({"id": job_id, "status": "queued", "credits": credits}, 202)
            if path == "/api/youtube/shorts/loras/upload":
                model_type = parse_qs(urlparse(self.path).query).get("model_type", [""])[0]
                model_dirs = {"minimax_h3_fused_turbo":"minimax_h3", "ltx2_25":"ltx2"}
                if model_type not in model_dirs or not model_by_id(f"maestro:{model_type}"):
                    return self.send_json({"detail":"El modelo elegido no permite cargar una LoRA aquí."}, 400)
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length < 1 or length > 2_147_483_648:
                    return self.send_json({"detail":"La LoRA debe pesar menos de 2 GiB."}, 413)
                content_type = self.headers.get("Content-Type", "")
                if not content_type.lower().startswith("multipart/form-data;"):
                    return self.send_json({"detail":"Selecciona un archivo LoRA para cargar."}, 400)
                raw_body = self.rfile.read(length)
                envelope = BytesParser(policy=email_policy).parsebytes(
                    b"Content-Type: " + content_type.encode("ascii", errors="ignore") + b"\r\nMIME-Version: 1.0\r\n\r\n" + raw_body
                )
                part = next((item for item in envelope.iter_parts() if item.get_filename()), None)
                if part is None:
                    return self.send_json({"detail":"No se encontró el archivo en la carga."}, 400)
                filename = Path(str(part.get_filename())).name
                if Path(filename).suffix.lower() not in {".safetensors", ".sft"}:
                    return self.send_json({"detail":"Solo se aceptan archivos .safetensors o .sft."}, 400)
                file_bytes = part.get_payload(decode=True) or b""
                if len(file_bytes) < 1024:
                    return self.send_json({"detail":"El archivo LoRA está vacío o incompleto."}, 400)
                lora_root = ENGINE_LORAS_DIR.resolve()
                destination_dir = (ENGINE_LORAS_DIR / model_dirs[model_type]).resolve()
                if not destination_dir.is_relative_to(lora_root):
                    return self.send_json({"detail":"La carpeta de LoRAs del modelo no es válida."}, 500)
                destination_dir.mkdir(parents=True, exist_ok=True)
                destination = destination_dir / filename
                if destination.exists():
                    return self.send_json({"detail":"Ya existe una LoRA con ese nombre para este modelo."}, 409)
                staging = destination.with_name(f".{filename}.{uuid.uuid4().hex}.upload")
                try:
                    staging.write_bytes(file_bytes)
                    os.replace(staging, destination)
                    available = set(engine_request(f"/api/v1/loras/{model_type}", timeout=15).get("loras", []))
                    if filename not in available:
                        destination.unlink(missing_ok=True)
                        return self.send_json({"detail":"El archivo se guardó temporalmente, pero Feyman Engine no lo reconoce como compatible con este modelo."}, 400)
                except Exception as exc:
                    staging.unlink(missing_ok=True)
                    destination.unlink(missing_ok=True)
                    return self.send_json({"detail":f"No se pudo guardar o verificar la LoRA: {exc}"}, 502)
                return self.send_json({"status":"saved", "name":filename, "model_type":model_type})
            if path.startswith("/api/h3/identities/") and path.endswith("/upload"):
                profile_id = path[len("/api/h3/identities/"):-len("/upload")].strip("/")
                qs = parse_qs(parsed.query)
                slot = (qs.get("slot") or ["main"])[0]
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 700 * 1024 * 1024:
                    return self.send_json({"detail": "Archivo vacío o demasiado grande."}, 400)
                raw = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "")
                filename = "upload.bin"
                payload_bytes = b""
                if "multipart/form-data" in ctype.lower():
                    from email.parser import BytesParser
                    from email.policy import default as email_default
                    msg = BytesParser(policy=email_default).parsebytes(
                        f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + raw
                    )
                    for part in msg.iter_parts():
                        if part.get_content_disposition() == "form-data":
                            pname = part.get_param("name", header="content-disposition")
                            if pname == "slot":
                                slot = (part.get_content() or slot).strip()
                            elif pname == "file":
                                filename = part.get_filename() or filename
                                payload_bytes = part.get_payload(decode=True) or b""
                else:
                    payload_bytes = raw
                if not payload_bytes:
                    return self.send_json({"detail": "No se recibió el archivo."}, 400)
                try:
                    updated = H3_IDENTITIES.add_asset(
                        ACTIVE_USER.get(), profile_id, slot, filename, payload_bytes, register_upload_fn=register_upload
                    )
                    return self.send_json({"profile": updated, "status": H3_IDENTITIES.tool_status()}, 200)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error al guardar archivo de personaje: {exc}"}, 500)
            if path == "/api/uploads":
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                request = Request(
                    f"{engine_url()}/api/v1/upload",
                    data=body,
                    method="POST",
                    headers={
                        "Content-Type": self.headers.get("Content-Type", "multipart/form-data"),
                        "Content-Length": str(len(body)),
                    },
                )
                with urlopen(request, timeout=60) as response:
                    uploaded = json.loads(response.read().decode("utf-8"))
                    if response.status < 300:
                        uploaded["path"] = register_upload(uploaded.get("path"), session["username"])
                    return self.send_json(uploaded, response.status)
            data = self.body()
            if path == "/api/h3/identities":
                try:
                    profile = H3_IDENTITIES.upsert_profile(ACTIVE_USER.get(), data)
                    return self.send_json({"profile": profile, "status": H3_IDENTITIES.tool_status()}, 200)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
            if path.startswith("/api/h3/identities/") and path.endswith("/delete"):
                profile_id = path[len("/api/h3/identities/"):-len("/delete")].strip("/")
                deleted = H3_IDENTITIES.delete_profile(ACTIVE_USER.get(), profile_id)
                if not deleted:
                    return self.send_json({"detail": "Perfil de personaje no encontrado."}, 404)
                return self.send_json({"deleted": True, "id": profile_id}, 200)
            if path in {"/api/youtube/shorts/narration", "/api/youtube/photo-videos/narration"}:
                script = str(data.get("script") or "").strip()
                long_form = path == "/api/youtube/shorts/narration" and data.get("long_form") is True
                voice_reference_path = str(data.get("voice_reference_path") or "").strip()
                if not script:
                    return self.send_json({"detail": "El guion de narración está vacío."}, 400)
                if "photo-videos" not in path and (not voice_reference_path or not Path(voice_reference_path).is_file()):
                    return self.send_json({"detail": "Sube primero una referencia de voz válida."}, 400)
                try:
                    if long_form:
                        raw_duration = data.get("duration", 0)
                        duration = int(raw_duration)
                        if float(raw_duration) != duration or duration not in {225, 300, 420, 540, 660}:
                            return self.send_json({"detail": "LongVideos4YouTube acepta duraciones de 3:45, 5, 7, 9 o 11 minutos."}, 400)
                    else:
                        duration = max(60, min(600 if "photo-videos" in path else 115, int(data.get("duration", 90))))
                except (TypeError, ValueError):
                    if long_form:
                        return self.send_json({"detail": "La duración debe ser 3:45, 5, 7, 9 o 11 minutos."}, 400)
                    duration = 90
                operation_id = uuid.uuid4().hex
                wallet = change_credits(ACTIVE_USER.get(), -1, f"audio:{operation_id}", "Generación de audio")
                if wallet is None:
                    return self.send_json({"detail": "Esta creación de audio requiere 1 Foton y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                _update_narration(operation_id, owner=ACTIVE_USER.get(), gpu_id=ACTIVE_GPU.get(), credit_cost=1, status="queued", phase="queued", message="Preparando narración con OmniVoice…", progress=0)
                spawn_user_task(_run_cloned_narration, operation_id, script, duration, voice_reference_path, long_form)
                return self.send_json({"operation_id": operation_id}, 202)
            if path == "/api/youtube/long-videos/clip":
                if data.get("long_form") is not True:
                    return self.send_json({"detail": "Esta ruta solo está disponible para clips LongVideos4YouTube."}, 400)
                video_backend = str(data.get("video_backend") or "h3").strip().lower()
                if video_backend not in {"h3", "h3_dwd", "ltx25"}:
                    return self.send_json({"detail": "Selecciona MiniMax H3 DWD, H3 Fused o LTX-2.5."}, 400)
                image_path = str(data.get("image_path") or "").strip()
                image_name = Path(image_path).name
                if not image_path or not output_belongs_to(image_name, ACTIVE_USER.get()):
                    return self.send_json({"detail": "La imagen de esta escena no pertenece a tu cuenta."}, 403)
                image = _find_engine_output([image_path])
                image_roots = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
                if not image or not any(image.resolve().is_relative_to(root) for root in image_roots):
                    return self.send_json({"detail": "No se encontró la imagen para generar el clip."}, 400)
                prompt = str(data.get("video_prompt") or "").strip()
                if not prompt:
                    return self.send_json({"detail": "Escribe el prompt de movimiento del clip."}, 400)
                try:
                    duration = float(data.get("duration", 0))
                except (TypeError, ValueError):
                    return self.send_json({"detail": "La duración del clip debe ser un número."}, 400)
                if not math.isfinite(duration) or not 3 <= duration <= 20:
                    return self.send_json({"detail": "La duración de cada clip debe estar entre 3 y 20 segundos."}, 400)
                with VIDEO_LOCK:
                    active_video = next((item for item in VIDEO_OPS.values() if item.get("owner") == ACTIVE_USER.get() and item.get("status") in {"queued", "running"}), None)
                if active_video:
                    return self.send_json({"detail": "Ya hay una generación de video activa. Espera a que termine antes de regenerar otro clip."}, 409)
                operation_id = uuid.uuid4().hex
                if change_credits(ACTIVE_USER.get(), -5, f"long-video-clip:{operation_id}", "Regeneración de clip LongVideos") is None:
                    return self.send_json({"detail": "Este clip requiere 5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                engine_label = "LTX-2.5 Distilled" if video_backend == "ltx25" else ("MiniMax H3 DWD · 0% VAE" if video_backend == "h3_dwd" else "H3 Fused 4-Step")
                _update_video(operation_id, id=operation_id, owner=ACTIVE_USER.get(), gpu_id=ACTIVE_GPU.get(), long_form=True, single_clip=True, video_backend=video_backend, credit_cost=5, status="queued", phase="queued", message=f"Preparando clip {engine_label} individual…", progress=0, image_path=image_path, video_prompt=prompt, duration=duration, clip_statuses=[{"status": "pending", "progress": 0}], total_clips=1)
                spawn_user_task(_run_long_video_clip, operation_id, image_path, prompt, duration, video_backend)
                return self.send_json({"operation_id": operation_id}, 202)
            if path == "/api/youtube/shorts/clip/regenerate":
                source_operation_id = str(data.get("video_operation_id") or "").strip()
                source_operation = VIDEO_OPS.get(source_operation_id) or next((item for item in read_json(VIDEO_JOB_FILE, []) if item.get("id") == source_operation_id), {})
                if source_operation.get("owner") != ACTIVE_USER.get() or source_operation.get("status") not in {"completed", "awaiting_approval"} or source_operation.get("long_form"):
                    return self.send_json({"detail": "El Short original no está listo para regenerar escenas."}, 409)
                try:
                    clip_index = int(data.get("clip_index"))
                except (TypeError, ValueError):
                    return self.send_json({"detail": "El número de escena no es válido."}, 400)
                clips = source_operation.get("clips") if isinstance(source_operation.get("clips"), list) else []
                if not 0 <= clip_index < len(clips):
                    return self.send_json({"detail": "La escena no pertenece a este Short."}, 400)
                image_path = str(data.get("image_path") or "").strip()
                image_name = Path(image_path).name
                if not image_path or not output_belongs_to(image_name, ACTIVE_USER.get()):
                    return self.send_json({"detail": "La imagen de la escena no pertenece a tu cuenta."}, 403)
                image = _find_engine_output([image_path])
                image_roots = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
                if not image or not any(image.resolve().is_relative_to(root) for root in image_roots):
                    return self.send_json({"detail": "No se encontró la imagen de la escena."}, 400)
                prompt = str(data.get("video_prompt") or "").strip()
                if not prompt:
                    return self.send_json({"detail": "Escribe el prompt de movimiento para regenerar el clip."}, 400)
                try:
                    clip_duration = float(clips[clip_index].get("duration", 0))
                except (TypeError, ValueError):
                    return self.send_json({"detail": "La duración original del clip no es válida."}, 400)
                if not math.isfinite(clip_duration) or not 3 <= clip_duration <= 20:
                    return self.send_json({"detail": "La duración del clip debe estar entre 3 y 20 segundos."}, 400)
                with VIDEO_LOCK:
                    active_video = next((item for item in VIDEO_OPS.values() if item.get("owner") == ACTIVE_USER.get() and item.get("status") in {"queued", "running"}), None)
                if active_video:
                    return self.send_json({"detail": "Espera a que termine la cola antes de regenerar un clip."}, 409)
                operation_id = uuid.uuid4().hex
                if change_credits(ACTIVE_USER.get(), -5, f"short-clip-regeneration:{operation_id}", "Regeneración de clip Short") is None:
                    return self.send_json({"detail": "Regenerar un clip requiere 5 Fotons.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                _update_video(operation_id, id=operation_id, owner=ACTIVE_USER.get(), gpu_id=ACTIVE_GPU.get(), status="queued", phase="queued", message=f"Preparando regeneración de escena {clip_index + 1}…", progress=0, credit_cost=5, source_operation_id=source_operation_id, clip_index=clip_index, clip_statuses=[{"status": "pending", "progress": 0}])
                spawn_user_task(_run_short_clip_regeneration, operation_id, source_operation_id, clip_index, image_path, prompt, clip_duration)
                return self.send_json({"operation_id": operation_id}, 202)
            if path.startswith("/api/youtube/shorts/video/") and path.endswith("/cancel"):
                operation_id = path[len("/api/youtube/shorts/video/"):-len("/cancel")].strip("/")
                with VIDEO_LOCK:
                    operation = VIDEO_OPS.get(operation_id)
                    if not operation or operation.get("owner") != ACTIVE_USER.get():
                        return self.send_json({"detail": "Short no encontrado."}, 404)
                    if operation.get("status") in {"completed", "failed", "cancelled"}:
                        return self.send_json({"operation_id": operation_id, "status": operation.get("status"), "already_finished": True})
                    operation["cancel_requested"] = True
                    operation["message"] = "Cancelando generación del Short…"
                    operation["updated_at"] = time.time()
                    write_json(VIDEO_JOB_FILE, list(VIDEO_OPS.values()))
                    gpu_id = int(operation.get("gpu_id", 0))
                with VIDEO_JOB_TASKS_LOCK:
                    tasks = [task for task_id, task in VIDEO_JOB_TASKS.items() if task_id.startswith(f"{operation_id}-clip-")]
                    for task in tasks:
                        task["cancel_requested"] = True
                gpu_token = ACTIVE_GPU.set(gpu_id)
                try:
                    for task in tasks:
                        upstream_id = str(task.get("upstream_job_id") or "")
                        if upstream_id:
                            with contextlib.suppress(Exception):
                                engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                finally:
                    ACTIVE_GPU.reset(gpu_token)
                if operation_id not in VIDEO_ACTIVE:
                    _update_video(operation_id, status="cancelled", phase="cancelled", message="Cancelado por solicitud del usuario.", error="", progress=0)
                return self.send_json({"operation_id": operation_id, "status": "cancelling"}, 202)
            if path.startswith("/api/youtube/shorts/video/") and path.endswith("/assemble"):
                operation_id = path[len("/api/youtube/shorts/video/"):-len("/assemble")].strip("/")
                with VIDEO_LOCK:
                    operation = dict(VIDEO_OPS.get(operation_id) or {})
                    if operation.get("owner") != ACTIVE_USER.get():
                        return self.send_json({"detail": "Short no encontrado."}, 404)
                    if not operation.get("defer_assembly") or operation.get("long_form"):
                        return self.send_json({"detail": "Esta operación no espera aprobación de ensamblado."}, 409)
                    if operation.get("status") == "assembling" or operation_id in VIDEO_ACTIVE:
                        return self.send_json({"detail": "El ensamblado ya está en curso."}, 409)
                    if operation.get("status") != "awaiting_approval":
                        return self.send_json({"detail": "El Short aún no está listo para ensamblar."}, 409)
                    clips = operation.get("clips") or []
                    statuses = operation.get("clip_statuses") or []
                    review_paths = data.get("review_image_paths") if isinstance(data.get("review_image_paths"), list) else []
                    if not clips or len(statuses) != len(clips) or any(item.get("status") != "completed" for item in statuses):
                        return self.send_json({"detail": "Revisa que todos los clips estén listos antes de ensamblar."}, 409)
                    if len(review_paths) != len(clips) or any(Path(str(review_paths[index])).name != Path(str(clip.get("image_path") or "")).name for index, clip in enumerate(clips)):
                        return self.send_json({"detail": "Hay imágenes que cambiaron después de generar los clips. Regenera esos clips antes de ensamblar."}, 409)
                    if data.get("lower_third") is not None:
                        VIDEO_OPS[operation_id]["lower_third"] = normalize_lower_third_config(data.get("lower_third"))
                    VIDEO_OPS[operation_id].update(status="assembling", phase="assembling", message="Ensamblando el Short aprobado…", progress=95, error="", updated_at=time.time())
                    write_json(VIDEO_JOB_FILE, list(VIDEO_OPS.values()))
                spawn_user_task(_run_approved_short_assembly, operation_id)
                return self.send_json({"operation_id": operation_id, "status": "assembling"}, 202)
            if path == "/api/youtube/shorts/lower-thirds/profiles":
                entry = lt_upsert_profile(data if isinstance(data, dict) else {})
                return self.send_json({"profile": entry, "profiles": lt_load_profiles()}, 200)
            if path.startswith("/api/youtube/shorts/lower-thirds/profiles/") and path.endswith("/delete"):
                pid = path[len("/api/youtube/shorts/lower-thirds/profiles/"):-len("/delete")].strip("/")
                deleted = lt_delete_profile(pid)
                return self.send_json({"deleted": deleted, "profiles": lt_load_profiles()}, 200 if deleted else 404)
            if path == "/api/youtube/shorts/lower-thirds/logo":
                try:
                    saved_logo = lt_save_logo_from_data_url(data.get("data_url") or "", str(data.get("filename") or "logo.png"))
                    return self.send_json(saved_logo, 200)
                except Exception as exc:
                    return self.send_json({"detail": str(exc) or "No se pudo guardar el logo."}, 400)
            if path.startswith("/api/youtube/shorts/video/") and path.endswith("/apply-lower-third"):
                operation_id = path[len("/api/youtube/shorts/video/"):-len("/apply-lower-third")].strip("/")
                with VIDEO_LOCK:
                    operation = dict(VIDEO_OPS.get(operation_id) or {})
                if operation.get("owner") != ACTIVE_USER.get():
                    return self.send_json({"detail": "Short no encontrado."}, 404)
                if operation.get("status") != "completed":
                    return self.send_json({"detail": "Espera a que el Short termine antes de aplicar el Lower Third."}, 409)
                final_path = Path(str(operation.get("output_path") or (DATA_DIR / "outputs" / f"{operation_id}_short_final.mp4")))
                if not final_path.is_file():
                    return self.send_json({"detail": "No se encontró el archivo MP4 final de este Short."}, 404)
                clean_path = Path(str(operation.get("clean_output_path") or (DATA_DIR / "outputs" / f"{operation_id}_{'long' if operation.get('long_form') else 'short'}_clean.mp4")))
                if not clean_path.is_file():
                    shutil.copy2(final_path, clean_path)
                lt_cfg = normalize_lower_third_config(data.get("lower_third") if isinstance(data.get("lower_third"), dict) else data)
                try:
                    ffmpeg_bin = str(_ffmpeg_binary() or "ffmpeg")
                    ffprobe_bin = str(_ffprobe_binary() or "ffprobe")
                    apply_lower_third_to_video(clean_path, final_path, lt_cfg, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin)
                    v_stamp = int(time.time())
                    out_url = f"/api/outputs/{final_path.name}?v={v_stamp}"
                    _update_video(operation_id, lower_third=lt_cfg, output_url=out_url, clean_output_path=str(clean_path), lower_third_applied_at=now())
                    return self.send_json({"ok": True, "operation_id": operation_id, "output_url": out_url, "lower_third": lt_cfg}, 200)
                except Exception as exc:
                    return self.send_json({"detail": f"Error aplicando Lower Third: {exc}"}, 500)
            if path == "/api/youtube/shorts/video":
                long_form = data.get("long_form") is True
                requested_video_model = str(data.get("video_model") or "").strip()
                legacy_backend = str(data.get("video_backend") or "h3").strip().lower()
                legacy_models = {"h3": "minimax_h3_fused_turbo", "h3_dwd": "minimax_h3_dwd", "ltx25": "ltx2_25"}
                video_model_type = requested_video_model or legacy_models.get(legacy_backend, "")
                video_model = model_by_id(f"maestro:{video_model_type}") if video_model_type else None
                if not video_model or video_model.get("provider") != "maestro" or video_model.get("kind") != "video":
                    return self.send_json({"detail": "El modelo de video no está disponible en Feyman Engine."}, 400)
                video_backend = "ltx25" if video_model_type in {"ltx2_25", "ltx2_25_dev"} else ("h3_dwd" if video_model_type == "minimax_h3_dwd" else ("h3" if video_model_type == "minimax_h3_fused_turbo" else video_model_type))
                resolution = str(data.get("resolution") or ("720p" if video_backend == "ltx25" else "480p")).strip().lower()
                if resolution not in {"480p", "720p"}:
                    return self.send_json({"detail": "Selecciona resolución estándar 480p o alta 720p."}, 400)
                rtx_video_super_resolution = str(data.get("rtx_video_super_resolution") or "").strip().lower().replace("×", "").replace("x", "").strip()
                if rtx_video_super_resolution in {"1.50"}:
                    rtx_video_super_resolution = "1.5"
                elif rtx_video_super_resolution in {"2.0"}:
                    rtx_video_super_resolution = "2"
                elif rtx_video_super_resolution in {"3.0"}:
                    rtx_video_super_resolution = "3"
                if rtx_video_super_resolution not in {"", "1.5", "2", "3"}:
                    return self.send_json({"detail": "Selecciona NVIDIA RTX Super Resolution 1.5×, 2×, 3× o desactívalo."}, 400)
                ltx25_video_vae = str(data.get("ltx25_video_vae") or "fast").lower()
                if ltx25_video_vae not in {"fast", "nad"}:
                    return self.send_json({"detail": "Selecciona NAD Diffusion o Fast Conv."}, 400)
                raw_loras = data.get("loras") or []
                if not isinstance(raw_loras, list) or len(raw_loras) > 1:
                    return self.send_json({"detail": "Selecciona como máximo una LoRA compatible."}, 400)
                selected_loras = []
                if raw_loras:
                    lora = raw_loras[0]
                    if not isinstance(lora, dict):
                        return self.send_json({"detail": "La selección de LoRA no es válida."}, 400)
                    name = Path(str(lora.get("name") or "")).name
                    try:
                        strength = float(lora.get("strength", 1))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La intensidad de LoRA no es válida."}, 400)
                    model_type = video_model_type
                    if not name or not math.isfinite(strength) or not 0 <= strength <= 2:
                        return self.send_json({"detail": "La intensidad de LoRA debe estar entre 0 y 2."}, 400)
                    try:
                        available_loras = set(engine_request(f"/api/v1/loras/{model_type}", timeout=10).get("loras", []))
                    except Exception as exc:
                        return self.send_json({"detail": f"No se pudo verificar la compatibilidad de la LoRA: {exc}"}, 502)
                    if name not in available_loras:
                        return self.send_json({"detail": "La LoRA seleccionada no es compatible con el modelo elegido."}, 400)
                    selected_loras.append({"name": name, "strength": strength})
                clips = data.get("clips") if isinstance(data.get("clips"), list) else []
                narration_audio_path = str(data.get("narration_audio_path") or "").strip()
                if not clips:
                    return self.send_json({"detail": "Genera primero las imágenes de los clips."}, 400)
                if not narration_audio_path or not Path(narration_audio_path).is_file():
                    return self.send_json({"detail": "La narración clonada no está disponible."}, 400)
                try:
                    narration_audio_path = str(_resolve_photo_narration_audio(narration_audio_path))
                    duration = _measure_audio_duration(narration_audio_path)
                    if long_form:
                        raw_target_duration = data.get("duration", 0)
                        target_duration = int(raw_target_duration)
                        if float(raw_target_duration) != target_duration or target_duration not in {225, 300, 420, 540, 660}:
                            return self.send_json({"detail": "Elige una duración de 3:45, 5, 7, 9 o 11 minutos."}, 400)
                        if abs(duration - target_duration) > max(45, target_duration * 0.2):
                            return self.send_json({"detail": f"La narración mide {duration / 60:.1f} minutos y no coincide con el objetivo de {target_duration / 60:g} minutos. Ajusta el guion y vuelve a generar la voz."}, 400)
                    if long_form and not 180 <= duration <= 1080:
                        return self.send_json({"detail": f"La narración dura {duration / 60:.1f} minutos; LongVideos4YouTube admite narraciones de 3:45 a 15 minutos."}, 400)
                    clip_durations = _short_clip_durations(duration)
                    if len(clips) != len(clip_durations):
                        return self.send_json({"detail": f"La narración dura {duration:.2f} s y requiere {len(clip_durations)} clips. Vuelve a generar las instrucciones después de crear el audio."}, 400)
                    clips = [{**clip, "duration": clip_duration} for clip, clip_duration in zip(clips, clip_durations)]
                except (TypeError, ValueError) as exc:
                    return self.send_json({"detail": str(exc) or "No se pudo medir la narración."}, 400)
                with VIDEO_LOCK:
                    existing = next((item for item in VIDEO_OPS.values() if item.get("owner") == ACTIVE_USER.get() and item.get("status") in {"queued", "running"}), None)
                if existing:
                    if bool(existing.get("long_form")) != long_form:
                        return self.send_json({"detail": "Ya hay otra generación de video activa en esta cuenta. Espera a que termine antes de iniciar LongVideos4YouTube o Shorts4YouTube."}, 409)
                    return self.send_json({"operation_id": existing["id"], "resumed": True}, 202)
                operation_id = uuid.uuid4().hex
                credit_cost = len(clips) * 5
                wallet = change_credits(ACTIVE_USER.get(), -credit_cost, f"short-video:{operation_id}", f"Generación de {len(clips)} clips de video")
                if wallet is None:
                    return self.send_json({"detail": f"Este video requiere {credit_cost} Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                engine_label = video_model.get("name") or video_model_type
                lower_third_cfg = normalize_lower_third_config(data.get("lower_third"))
                _update_video(operation_id, id=operation_id, owner=ACTIVE_USER.get(), gpu_id=ACTIVE_GPU.get(), long_form=long_form, video_backend=video_backend, video_model=video_model_type, selected_loras=selected_loras, resolution=resolution, ltx25_video_vae=ltx25_video_vae, rtx_video_super_resolution=rtx_video_super_resolution, lower_third=lower_third_cfg, credit_cost=credit_cost, status="queued", phase="queued", message=f"Preparando {engine_label}…", progress=0, clips=clips, narration_audio_path=narration_audio_path, duration=duration, audio_duration_seconds=duration, defer_assembly=bool(data.get("defer_assembly")) and not long_form, clip_statuses=[{"status": "pending", "progress": 0} for _ in clips], total_clips=len(clips))
                spawn_user_task(_run_short_video, operation_id, clips, narration_audio_path, duration, long_form, video_backend)
                return self.send_json({"operation_id": operation_id}, 202)
            if path == "/api/kdp-books/spec":
                return self.send_json(compute_kdp_spec(
                    num_illustrations=int(data.get("num_illustrations") or 20),
                    single_sided=bool(data.get("single_sided", True)),
                    trim_size=str(data.get("trim_size") or "8.5x11"),
                    bleed=bool(data.get("bleed", False)),
                    include_title_page=bool(data.get("include_title_page", True)),
                    include_belongs_to=bool(data.get("include_belongs_to", True)),
                    include_copyright=bool(data.get("include_copyright", True)),
                    include_color_test=bool(data.get("include_color_test", True)),
                ))
            if path == "/api/kdp-books/plan":
                try:
                    book = KDP_BOOKS.plan_book(ACTIVE_USER.get(), data)
                    return self.send_json(book)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo planificar el libro KDP: {exc}"}, 502)
            if path.startswith("/api/kdp-books/"):
                parts = path.split("/")
                if len(parts) == 5:
                    book_id, action = parts[3], parts[4]
                    try:
                        if action == "start":
                            return self.send_json(KDP_BOOKS.start_generation(book_id, ACTIVE_USER.get(), data), 202)
                        if action == "cancel":
                            return self.send_json(KDP_BOOKS.cancel_generation(book_id, ACTIVE_USER.get()))
                        if action == "regenerate-page":
                            idx = int(data.get("page_index", -1))
                            return self.send_json(KDP_BOOKS.regenerate_page(book_id, ACTIVE_USER.get(), idx, data.get("scene_en")))
                        if action == "export":
                            return self.send_json(KDP_BOOKS.export_book(book_id, ACTIVE_USER.get()))
                    except KeyError as exc:
                        return self.send_json({"detail": str(exc)}, 404)
                    except (ValueError, RuntimeError) as exc:
                        return self.send_json({"detail": str(exc)}, 400)
                    except Exception as exc:
                        return self.send_json({"detail": f"Error en Libros KDP: {exc}"}, 502)
            if path == "/api/courses/brand-logo":
                try:
                    return self.send_json(AI_COURSES.save_brand_logo(ACTIVE_USER.get(), data.get("image_data") or ""))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar el logo: {exc}"}, 502)
            if path == "/api/courses/ideas":
                try:
                    return self.send_json(AI_COURSES.develop_ideas(ACTIVE_USER.get(), data))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudieron desarrollar ideas: {exc}"}, 502)
            if path == "/api/courses/plan":
                try:
                    return self.send_json(AI_COURSES.plan_course(ACTIVE_USER.get(), data))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo planificar el curso: {exc}"}, 502)
            if path.startswith("/api/courses/"):
                parts = path.split("/")
                if len(parts) == 5:
                    course_id, action = parts[3], parts[4]
                    try:
                        if action == "update":
                            return self.send_json(AI_COURSES.update_plan_fields(course_id, ACTIVE_USER.get(), data))
                        if action == "start":
                            return self.send_json(AI_COURSES.start_production(course_id, ACTIVE_USER.get(), data), 202)
                        if action == "cancel":
                            return self.send_json(AI_COURSES.cancel_production(course_id, ACTIVE_USER.get()))
                        if action == "quizzes":
                            return self.send_json(AI_COURSES.generate_quizzes_and_tests(course_id, ACTIVE_USER.get()))
                        if action == "delete":
                            ok = AI_COURSES.delete_course(course_id, ACTIVE_USER.get())
                            return self.send_json({"deleted": ok}, 200 if ok else 404)
                    except KeyError as exc:
                        return self.send_json({"detail": str(exc)}, 404)
                    except (ValueError, RuntimeError) as exc:
                        return self.send_json({"detail": str(exc)}, 400)
                    except Exception as exc:
                        return self.send_json({"detail": f"Error en Cursos IA: {exc}"}, 502)
            if path == "/api/audiobooks/plan":
                try:
                    return self.send_json(AUDIOBOOK_STUDIO.plan_script(data.get("text") or "", str(data.get("default_voice") or "")))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error al analizar guion: {exc}"}, 502)
            if path == "/api/audiobooks/import":
                try:
                    return self.send_json(AUDIOBOOK_STUDIO.import_document(str(data.get("filename") or "libro.txt"), str(data.get("file_data") or "")))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo importar el documento: {exc}"}, 502)
            if path == "/api/audiobooks/cover":
                try:
                    return self.send_json(AUDIOBOOK_STUDIO.save_cover(ACTIVE_USER.get(), str(data.get("image_data") or "")))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar la portada: {exc}"}, 502)
            if path == "/api/audiobooks/generate":
                try:
                    return self.send_json(AUDIOBOOK_STUDIO.start_render(ACTIVE_USER.get(), data), 202)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error al iniciar audiolibro: {exc}"}, 502)
            if path.startswith("/api/audiobooks/"):
                parts = path.split("/")
                if len(parts) == 5:
                    jid, act = parts[3], parts[4]
                    try:
                        if act == "cancel":
                            return self.send_json(AUDIOBOOK_STUDIO.cancel_job(jid, ACTIVE_USER.get()))
                        if act == "delete":
                            ok = AUDIOBOOK_STUDIO.delete_job(jid, ACTIVE_USER.get())
                            return self.send_json({"deleted": ok}, 200 if ok else 404)
                    except KeyError as exc:
                        return self.send_json({"detail": str(exc)}, 404)
            if path == "/api/novels":
                try:
                    return self.send_json(NOVEL_STUDIO.create_novel(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo crear la novela: {exc}"}, 502)
            if path.startswith("/api/novels/"):
                parts = path.split("/")
                novel_id = parts[3] if len(parts) > 3 else ""
                try:
                    if len(parts) == 5 and parts[4] == "update":
                        return self.send_json(NOVEL_STUDIO.update_novel(novel_id, ACTIVE_USER.get(), data))
                    if len(parts) == 5 and parts[4] == "episodes":
                        return self.send_json(NOVEL_STUDIO.upsert_episode(novel_id, ACTIVE_USER.get(), data))
                    if len(parts) == 5 and parts[4] == "propose-sheet":
                        return self.send_json(NOVEL_STUDIO.propose_episode_sheet(novel_id, ACTIVE_USER.get(), data))
                    if len(parts) == 5 and parts[4] == "export":
                        return self.send_json(
                            NOVEL_STUDIO.export_book(
                                novel_id,
                                ACTIVE_USER.get(),
                                season=data.get("season"),
                                episode_id=str(data.get("episode_id") or ""),
                            )
                        )
                    if len(parts) == 7 and parts[4] == "episodes":
                        ep_id, ep_action = parts[5], parts[6]
                        if ep_action == "write":
                            return self.send_json(NOVEL_STUDIO.start_write_episode(novel_id, ep_id, ACTIVE_USER.get(), data), 202)
                        if ep_action == "audit":
                            return self.send_json(NOVEL_STUDIO.audit_episode_now(novel_id, ep_id, ACTIVE_USER.get(), str(data.get("llm_model") or "")))
                        if ep_action == "approve":
                            return self.send_json(NOVEL_STUDIO.approve_episode_canon(novel_id, ep_id, ACTIVE_USER.get(), bool(data.get("apply_suggestions", True))))
                        if ep_action == "audio":
                            return self.send_json(NOVEL_STUDIO.generate_episode_audio(novel_id, ep_id, ACTIVE_USER.get(), str(data.get("voice_profile_id") or "")), 202)
                except KeyError as exc:
                    return self.send_json({"detail": str(exc)}, 404)
                except (ValueError, RuntimeError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en Estudio de Novelas: {exc}"}, 502)
            if path == "/api/influencer/profiles":
                try:
                    return self.send_json(INFLUENCER_STUDIO.create_profile(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar el perfil: {exc}"}, 502)
            if path.startswith("/api/influencer/profiles/") and path.endswith("/delete"):
                pid = path.split("/")[-2]
                ok = INFLUENCER_STUDIO.delete_profile(pid, ACTIVE_USER.get())
                return self.send_json({"deleted": ok}, 200 if ok else 404)
            if path == "/api/influencer/ideas":
                try:
                    return self.send_json(INFLUENCER_STUDIO.develop_ideas(ACTIVE_USER.get(), data))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudieron desarrollar ideas: {exc}"}, 502)
            if path == "/api/influencer/plan":
                try:
                    return self.send_json(INFLUENCER_STUDIO.plan_session(ACTIVE_USER.get(), data))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo planificar la sesión: {exc}"}, 502)
            if path.startswith("/api/influencer/projects/"):
                parts = path.split("/")
                if len(parts) == 6:
                    project_id, action = parts[4], parts[5]
                    try:
                        if action == "update":
                            return self.send_json(INFLUENCER_STUDIO.update_prompts(project_id, ACTIVE_USER.get(), data))
                        if action == "start":
                            return self.send_json(INFLUENCER_STUDIO.start_production(project_id, ACTIVE_USER.get(), data), 202)
                        if action == "cancel":
                            return self.send_json(INFLUENCER_STUDIO.cancel_production(project_id, ACTIVE_USER.get()))
                        if action == "delete":
                            ok = INFLUENCER_STUDIO.delete_project(project_id, ACTIVE_USER.get())
                            return self.send_json({"deleted": ok}, 200 if ok else 404)
                    except KeyError as exc:
                        return self.send_json({"detail": str(exc)}, 404)
                    except (ValueError, RuntimeError) as exc:
                        return self.send_json({"detail": str(exc)}, 400)
                    except Exception as exc:
                        return self.send_json({"detail": f"Error en Influencer Studio: {exc}"}, 502)
            if path == "/api/sfx-studio/library":
                try:
                    return self.send_json(SFX_STUDIO.save_to_library(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar en biblioteca SFX: {exc}"}, 502)
            if path.startswith("/api/sfx-studio/library/") and path.endswith("/delete"):
                item_id = path.split("/")[-2]
                ok = SFX_STUDIO.delete_item(ACTIVE_USER.get(), item_id)
                return self.send_json({"deleted": ok}, 200 if ok else 404)
            if path == "/api/sfx-studio/apply":
                try:
                    return self.send_json(SFX_STUDIO.apply_sfx_mix(ACTIVE_USER.get(), data), 201)
                except (ValueError, RuntimeError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error mezclando efectos: {exc}"}, 502)
            if path == "/api/video-storyboard/projects":
                try:
                    return self.send_json(FILM_STORYBOARD_PRO.save_project(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error guardando película: {exc}"}, 502)
            if path.startswith("/api/video-storyboard/projects/") and path.endswith("/music"):
                pid = path.split("/")[-2]
                try:
                    return self.send_json(FILM_STORYBOARD_PRO.upload_music(ACTIVE_USER.get(), pid, data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo subir música: {exc}"}, 502)
            if path.startswith("/api/video-storyboard/projects/") and path.endswith("/delete"):
                pid = path.split("/")[-2]
                ok = FILM_STORYBOARD_PRO.delete_project(ACTIVE_USER.get(), pid)
                return self.send_json({"deleted": ok}, 200 if ok else 404)
            if path == "/api/video-storyboard/pro/voice-line":
                try:
                    return self.send_json(FILM_STORYBOARD_PRO.synthesize_line(ACTIVE_USER.get(), data), 201)
                except (ValueError, RuntimeError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en OmniVoice: {exc}"}, 502)
            if path == "/api/video-storyboard/pro/assemble":
                try:
                    return self.send_json(FILM_STORYBOARD_PRO.assemble_pro(ACTIVE_USER.get(), data), 201)
                except (ValueError, RuntimeError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en ensamblaje Pro: {exc}"}, 502)
            if path == "/api/react/projects":
                owner = ACTIVE_USER.get()
                projects = _load_react_projects(owner)
                name = str(data.get("name") or f"Proyecto {len(projects) + 1}").strip()[:80]
                proj = {
                    "id": f"rp_{uuid.uuid4().hex[:10]}",
                    "name": name,
                    "created_at": now(),
                    "updated_at": now(),
                    "items": [],
                }
                projects.insert(0, proj)
                _save_react_projects(owner, projects)
                return self.send_json({"project": proj}, 201)
            if path.startswith("/api/react/projects/"):
                parts = path.split("/")
                if len(parts) == 6:
                    pid, action = parts[4], parts[5]
                    owner = ACTIVE_USER.get()
                    projects = _load_react_projects(owner)
                    proj = next((p for p in projects if p.get("id") == pid), None)
                    if not proj:
                        return self.send_json({"detail": "Proyecto no encontrado."}, 404)
                    if action == "add-item":
                        url = str(data.get("url") or "").strip()
                        if not url:
                            return self.send_json({"detail": "Falta url."}, 400)
                        items = proj.setdefault("items", [])
                        if not any(it.get("url") == url for it in items):
                            items.insert(0, {
                                "url": url,
                                "kind": str(data.get("kind") or "image"),
                                "prompt": str(data.get("prompt") or "")[:300],
                                "created_at": now(),
                            })
                        proj["updated_at"] = now()
                        _save_react_projects(owner, projects)
                        return self.send_json({"project": proj}, 200)
                    if action == "rename":
                        proj["name"] = str(data.get("name") or proj["name"]).strip()[:80] or proj["name"]
                        proj["updated_at"] = now()
                        _save_react_projects(owner, projects)
                        return self.send_json({"project": proj}, 200)
                    if action == "delete":
                        projects = [p for p in projects if p.get("id") != pid]
                        _save_react_projects(owner, projects)
                        return self.send_json({"deleted": True}, 200)
            if path == "/api/inpaint-capas/assets/save":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    asset = inpaint_capas.extract_asset(
                        ACTIVE_USER.get(),
                        src,
                        mask_b64=str(data.get("mask_b64") or ""),
                        name=str(data.get("name") or "Asset"),
                        project_id=str(data.get("project_id") or ""),
                    )
                    return self.send_json({"asset": asset}, 201)
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error guardando asset: {exc}"}, 502)
            if path == "/api/inpaint-capas/assets/delete":
                ok = inpaint_capas.delete_asset(ACTIVE_USER.get(), str(data.get("asset_id") or ""))
                return self.send_json({"deleted": ok}, 200 if ok else 404)
            if path == "/api/inpaint-capas/assets/insert":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    res = inpaint_capas.insert_asset_into_layer(
                        ACTIVE_USER.get(),
                        src,
                        mask_b64=str(data.get("mask_b64") or ""),
                        asset_id=str(data.get("asset_id") or ""),
                        blend_ai=bool(data.get("blend_ai", True)),
                        protect_face=bool(data.get("protect_face", True)),
                        face_masks_b64=list(data.get("face_masks_b64") or []),
                        model_id=str(data.get("model_id") or ""),
                        preclean=bool(data.get("preclean", False)),
                    )
                    _record_capas_history(ACTIVE_USER.get(), res["filename"], "Asset insertado en Inpaint Capas", mode="InpaintCapasAsset")
                    return self.send_json(res, 200)
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error insertando asset: {exc}"}, 502)
            if path == "/api/inpaint-capas/detect-text":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    return self.send_json(inpaint_capas.detect_text_layers(src))
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error detectando texto (OCR): {exc}"}, 502)
            if path == "/api/inpaint-capas/edit-text":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    res = inpaint_capas.replace_text_exact(
                        src,
                        mask_b64=str(data.get("mask_b64") or ""),
                        new_text=str(data.get("new_text") or ""),
                        old_text=str(data.get("old_text") or ""),
                        quad=data.get("quad"),
                        text_color=str(data.get("text_color") or "#ffffff"),
                        glow_color=str(data.get("glow_color") or "#ffaa44"),
                        use_glow=bool(data.get("use_glow", True)),
                        remove_only=bool(data.get("remove_only", False)),
                        match_style_ai=bool(data.get("match_style_ai", True)),
                    )
                    _record_capas_history(ACTIVE_USER.get(), res["filename"], data.get("new_text") or "Edición de texto OCR", mode="InpaintCapasText")
                    return self.send_json(res, 200)
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error editando texto: {exc}"}, 502)
            if path == "/api/inpaint-capas/detect":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    return self.send_json(inpaint_capas.detect_layers(src, force=bool(data.get("force"))))
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error detectando capas: {exc}"}, 502)
            if path == "/api/inpaint-capas/segment-point":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    return self.send_json(inpaint_capas.segment_point(src, data.get("x", 0), data.get("y", 0), label=str(data.get("label") or "Selección")))
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en segmentación puntual: {exc}"}, 502)
            if path == "/api/inpaint-capas/edit":
                try:
                    src = str(data.get("image_url") or data.get("image_b64") or "").strip()
                    res = inpaint_capas.edit_layer_crop_stitch(
                        src,
                        mask_b64=str(data.get("mask_b64") or ""),
                        prompt=str(data.get("prompt") or ""),
                        denoise=float(data.get("denoise", 0.78)),
                        dilation=int(data.get("dilation", 8)),
                        feather=int(data.get("feather", 10)),
                        protect_face=bool(data.get("protect_face", True)),
                        face_masks_b64=list(data.get("face_masks_b64") or []),
                        model_id=str(data.get("model_id") or ""),
                        preclean=bool(data.get("preclean", False)),
                    )
                    _record_capas_history(ACTIVE_USER.get(), res["filename"], data.get("prompt") or "Inpaint Capas IA", mode="InpaintCapas")
                    return self.send_json(res, 200)
                except (ValueError, FileNotFoundError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en Inpaint Capas: {exc}"}, 502)
            if path == "/api/inpaint-capas/save":
                try:
                    img_b64 = str(data.get("image_b64") or "").strip()
                    if not img_b64.startswith("data:image/"):
                        return self.send_json({"detail": "Falta la imagen en base64 para guardar."}, 400)
                    raw_bytes = base64.b64decode(img_b64.split(",", 1)[1])
                    fname = f"capas_save_{uuid.uuid4().hex[:12]}.png"
                    inpaint_capas.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                    (inpaint_capas.OUTPUT_DIR / fname).write_bytes(raw_bytes)
                    _record_capas_history(ACTIVE_USER.get(), fname, "Edición de color en Inpaint Capas", mode="InpaintCapasColor")
                    return self.send_json({"output_url": f"/api/outputs/{fname}", "filename": fname}, 201)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar la imagen: {exc}"}, 500)
            if path == "/api/podcast/hosts":
                try:
                    return self.send_json(PODCAST_STUDIO.create_host(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo guardar el presentador: {exc}"}, 502)
            if path.startswith("/api/podcast/hosts/") and path.endswith("/delete"):
                hid = path.split("/")[-2]
                ok = PODCAST_STUDIO.delete_host(ACTIVE_USER.get(), hid)
                return self.send_json({"deleted": ok}, 200 if ok else 404)
            if path == "/api/podcast/plan":
                try:
                    return self.send_json(PODCAST_STUDIO.create_plan(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo generar el guion del podcast: {exc}"}, 502)
            if path == "/api/podcast/plan-audio":
                try:
                    return self.send_json(PODCAST_STUDIO.create_plan_from_audio(ACTIVE_USER.get(), data), 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo seccionar el audio del podcast: {exc}"}, 502)
            if path.startswith("/api/podcast/projects/"):
                parts = path.split("/")
                if len(parts) == 6:
                    project_id, action = parts[4], parts[5]
                    try:
                        if action == "update":
                            return self.send_json(PODCAST_STUDIO.update_project(ACTIVE_USER.get(), project_id, data))
                        if action == "regenerate":
                            return self.send_json(PODCAST_STUDIO.regenerate_plan(ACTIVE_USER.get(), project_id, data))
                        if action == "keyframe":
                            return self.send_json(PODCAST_STUDIO.generate_keyframe_preview(ACTIVE_USER.get(), project_id))
                        if action == "produce":
                            return self.send_json(PODCAST_STUDIO.start_production(ACTIVE_USER.get(), project_id, data), 202)
                        if action == "cancel":
                            return self.send_json(PODCAST_STUDIO.cancel_production(ACTIVE_USER.get(), project_id))
                        if action == "delete":
                            ok = PODCAST_STUDIO.delete_project(ACTIVE_USER.get(), project_id)
                            return self.send_json({"deleted": ok}, 200 if ok else 404)
                    except (ValueError, RuntimeError) as exc:
                        return self.send_json({"detail": str(exc)}, 400)
                    except Exception as exc:
                        return self.send_json({"detail": f"Error en Podcast Studio: {exc}"}, 502)
            if path == "/api/documentaries/config":
                return self.send_json(DOCU_STUDIO.save_config(data))
            if path == "/api/documentaries/prepare":
                try:
                    topic = str(data.get("topic") or "").strip()
                    if len(topic) < 3:
                        return self.send_json({"detail": "Escribe un tema de al menos 3 caracteres."}, 400)
                    proj = DOCU_STUDIO.create_and_prepare(
                        owner=ACTIVE_USER.get(),
                        topic=topic,
                        target_minutes=int(data.get("target_minutes") or 12),
                        style=str(data.get("style") or "Documental cinematográfico de investigación"),
                        language=str(data.get("language") or "es"),
                        voice_id=str(data.get("voice_id") or ""),
                        video_percent=int(data.get("video_percent") if data.get("video_percent") is not None else 70),
                        sources=data.get("sources") if isinstance(data.get("sources"), list) else None,
                        resolution=str(data.get("resolution") or "1080p"),
                    )
                    return self.send_json(proj, 202)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo iniciar el documental: {exc}"}, 502)
            if path.startswith("/api/documentaries/"):
                parts = path.split("/")
                doc_id = parts[3] if len(parts) > 3 else ""
                try:
                    if len(parts) == 5:
                        action = parts[4]
                        if action == "update":
                            return self.send_json(DOCU_STUDIO.update_project_fields(doc_id, ACTIVE_USER.get(), data))
                        if action == "assemble":
                            return self.send_json(DOCU_STUDIO.start_assemble(doc_id, ACTIVE_USER.get()), 202)
                        if action == "cancel":
                            res = DOCU_STUDIO.cancel_project(doc_id, ACTIVE_USER.get())
                            return self.send_json(res or {"detail": "Documental no encontrado."}, 200 if res else 404)
                        if action == "delete":
                            ok = DOCU_STUDIO.delete_project(doc_id, ACTIVE_USER.get())
                            return self.send_json({"deleted": ok}, 200 if ok else 404)
                    if len(parts) == 7 and parts[4] == "scenes":
                        scene_id, action = parts[5], parts[6]
                        if action == "search-videos":
                            q = str(data.get("query") or "").strip()
                            if not q:
                                return self.send_json({"detail": "Escribe una búsqueda."}, 400)
                            cands = DOCU_STUDIO.search_scene_videos(doc_id, ACTIVE_USER.get(), scene_id, q)
                            return self.send_json({"candidates": cands})
                        if action == "select-candidate":
                            cand = data.get("candidate")
                            if not isinstance(cand, dict) or not cand.get("download_url"):
                                return self.send_json({"detail": "Candidato inválido."}, 400)
                            return self.send_json(DOCU_STUDIO.select_scene_candidate(doc_id, ACTIVE_USER.get(), scene_id, cand))
                        if action == "regen-image":
                            return self.send_json(DOCU_STUDIO.regen_scene_image(
                                doc_id,
                                ACTIVE_USER.get(),
                                scene_id,
                                data.get("image_prompt"),
                                image_ref_data_url=data.get("image_ref_data_url"),
                                clear_ref=bool(data.get("clear_ref")),
                            ))
                        if action == "regen-audio":
                            return self.send_json(DOCU_STUDIO.regen_scene_audio(doc_id, ACTIVE_USER.get(), scene_id, data.get("narration")))
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error en DocuStudio: {exc}"}, 502)
            if path == "/api/youtube/shorts/voice-pace":
                voice_source = _resolve_owned_voice_source(
                    ACTIVE_USER.get(),
                    voice_reference_path=data.get("voice_reference_path") or "",
                    voice_reference_id=data.get("voice_reference_id") or "",
                )
                if not voice_source:
                    return self.send_json({"detail": "No se encontró la referencia de voz para medir su ritmo."}, 400)
                pace = _measure_voice_reference_pace(voice_source)
                return self.send_json(pace)
            if path == "/api/youtube/shorts/plan":
                idea = str(data.get("idea") or "").strip()
                adjust_script = str(data.get("adjust_script") or "").strip()
                long_form = data.get("long_form") is True
                if not idea and not adjust_script:
                    return self.send_json({"detail": "Escribe una idea para el Short."}, 400)
                if not idea:
                    idea = adjust_script[:400]
                try:
                    if long_form:
                        raw_duration = data.get("duration", 0)
                        duration = int(raw_duration)
                        if float(raw_duration) != duration or duration not in {225, 300, 420, 540, 660}:
                            return self.send_json({"detail": "LongVideos4YouTube acepta duraciones de 3:45, 5, 7, 9 o 11 minutos."}, 400)
                    else:
                        duration = max(60, min(115, int(data.get("duration", 90))))
                except (TypeError, ValueError):
                    if long_form:
                        return self.send_json({"detail": "La duración debe ser 3:45, 5, 7, 9 o 11 minutos."}, 400)
                    duration = 90
                spoken_wps = None
                pace_measured = False
                if data.get("spoken_wps") is not None:
                    spoken_wps = _resolve_youtube_spoken_wps(data.get("spoken_wps"))
                voice_source = _resolve_owned_voice_source(
                    ACTIVE_USER.get(),
                    voice_reference_path=data.get("voice_reference_path") or "",
                    voice_reference_id=data.get("voice_reference_id") or "",
                )
                if voice_source:
                    pace = _measure_voice_reference_pace(voice_source)
                    if pace.get("measured"):
                        spoken_wps = _resolve_youtube_spoken_wps(pace.get("spoken_wps"))
                        pace_measured = True
                spoken_wps = _resolve_youtube_spoken_wps(spoken_wps)
                plan_payload = {
                    "idea": idea,
                    "planner_backend": "openai",
                    "planner_model": "gpt-4o-mini",
                    "target_duration": duration,
                    "target_scenes": math.ceil(duration / 10),
                    "long_form": long_form,
                    "narration_only": True,
                    "spoken_wps": spoken_wps,
                }
                if adjust_script:
                    plan_payload["script"] = adjust_script
                    plan_payload["adjust_duration"] = True
                try:
                    from llm_planners import plan_short_youtube
                    result = plan_short_youtube(plan_payload, engine_app_dir=ENGINE_APP_DIR)
                    developed = str(result.get("script", ""))
                    if long_form:
                        developed = _spell_spanish_dates(developed)
                    word_count = len(developed.split())
                    target_words, min_words, max_words = _youtube_script_word_budget(duration, spoken_wps)
                    estimated_seconds = round(word_count / spoken_wps, 1)
                    return self.send_json({
                        "idea": idea,
                        "duration": duration,
                        "scene_count": len(result.get("clip_plans", []) or []),
                        "developed": developed,
                        "spoken_wps": spoken_wps,
                        "wpm": int(round(spoken_wps * 60)),
                        "pace_measured": pace_measured,
                        "word_count": word_count,
                        "target_words": target_words,
                        "min_words": min_words,
                        "max_words": max_words,
                        "estimated_seconds": estimated_seconds,
                        "planner_model": result.get("planner_model", "gpt-4o-mini"),
                    })
                except HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")
                    return self.send_json({"detail": f"OpenAI/Feyman Engine no pudo desarrollar la idea: {detail}"}, 502)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo desarrollar la idea: {exc}"}, 502)
            if path == "/api/youtube/photo-videos/plan":
                idea = str(data.get("idea") or "").strip()
                if not idea:
                    return self.send_json({"detail": "Escribe un tema para PhotoVideos."}, 400)
                try:
                    from llm_planners import write_photo_video_script
                    written = write_photo_video_script({"idea": idea, "planner_model": "gpt-4o-mini"}, engine_app_dir=ENGINE_APP_DIR)
                    script = str(written.get("script") or written.get("enhanced") or "").strip()
                    if not script:
                        return self.send_json({"detail": "OpenAI no devolvió un guion."}, 502)
                    return self.send_json({
                        "idea": idea,
                        "duration": 600,
                        "word_count": len(script.split()),
                        "developed": script,
                        "planner_model": written.get("planner_model", "gpt-4o-mini"),
                    })
                except HTTPError as exc:
                    return self.send_json({"detail": f"No se pudo crear el guion largo: {exc.read().decode('utf-8', errors='replace')}"}, 502)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo crear el guion largo: {exc}"}, 502)
            if path == "/api/youtube/photo-videos/prompts":
                script = str(data.get("script") or "").strip()
                visual_direction = str(data.get("visual_direction") or "").strip()
                if not script:
                    return self.send_json({"detail": "El guion está vacío."}, 400)
                try:
                    narration_audio_path = _resolve_photo_narration_audio(data.get("narration_audio_path"))
                    duration_seconds = _measure_audio_duration(narration_audio_path)
                    words = _align_photo_narration(narration_audio_path, duration_seconds)
                    segments = build_photo_segments(duration_seconds, words, max_seconds=25.0)
                    validate_photo_timeline(segments, duration_seconds, max_seconds=25.0)
                    planned = engine_request(
                        "/api/v1/photo-videos/visual-prompts",
                        method="POST",
                        payload={"script": script, "visual_direction": visual_direction, "segments": segments, "planner_model": "gpt-4o-mini"},
                        timeout=900,
                    )
                    raw_plans = planned.get("segments") if isinstance(planned, dict) else None
                    if not isinstance(raw_plans, list) or len(raw_plans) != len(segments):
                        raise RuntimeError("OpenAI no devolvió exactamente un prompt por segmento narrado.")
                    clip_plans = []
                    for expected, generated in zip(segments, raw_plans):
                        if not isinstance(generated, dict) or generated.get("sequence") != expected["sequence"]:
                            raise RuntimeError("La secuencia de prompts no coincide con la narración.")
                        image_prompt = str(generated.get("image_prompt") or "").strip()
                        if len(image_prompt) < 8:
                            raise RuntimeError(f"Falta el prompt visual del segmento {expected['sequence']}.")
                        if abs(float(generated.get("start", -1)) - expected["start"]) > 0.001 or abs(float(generated.get("end", -1)) - expected["end"]) > 0.001:
                            raise RuntimeError(f"Los tiempos del segmento {expected['sequence']} cambiaron durante la planificación.")
                        clip_plans.append({**expected, "image_prompt": image_prompt})
                    return self.send_json({
                        "duration_seconds": duration_seconds,
                        "image_count": len(clip_plans),
                        "clips": segments,
                        "clip_plans": clip_plans,
                        "planner_model": planned.get("planner_model", "gpt-4o-mini"),
                    })
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")
                    return self.send_json({"detail": f"Feyman Engine/OpenAI no pudo crear prompts visuales: {detail}"}, 502)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudieron alinear narración y prompts: {exc}"}, 502)
            if path == "/api/youtube/photo-videos/assemble":
                images = data.get("images") if isinstance(data.get("images"), list) else []
                try:
                    if not images:
                        raise ValueError("Faltan imágenes para ensamblar PhotoVideos.")
                    narration_audio_path = _resolve_photo_narration_audio(data.get("narration_audio_path"))
                    narration_duration = _measure_audio_duration(narration_audio_path)
                    if any(not isinstance(item, dict) for item in images):
                        raise ValueError("La lista de imágenes contiene segmentos inválidos.")
                    validate_photo_timeline(images, narration_duration, max_seconds=25.0)
                    allowed_roots = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
                    resolved_images = []
                    for index, item in enumerate(images, 1):
                        source = _find_engine_output([item.get("image_path")])
                        if not source:
                            raise ValueError(f"No se encontró la imagen {index}.")
                        source = source.resolve(strict=True)
                        if not any(source.is_relative_to(root) for root in allowed_roots):
                            raise ValueError(f"La imagen {index} está fuera de las carpetas de salida permitidas.")
                        resolved_images.append(source)
                except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    return self.send_json({"detail": f"No se puede ensamblar con esta narración y timeline: {exc}"}, 400)
                if not images or not narration_audio_path or not Path(narration_audio_path).is_file():
                    return self.send_json({"detail": "Faltan imágenes o narración para ensamblar PhotoVideos."}, 400)
                operation_id = uuid.uuid4().hex
                work_dir = DATA_DIR / "photo_video_jobs" / operation_id
                work_dir.mkdir(parents=True, exist_ok=True)
                try:
                    segments = []
                    for index, (item, source) in enumerate(zip(images, resolved_images)):
                        segment = work_dir / f"image_{index + 1:02d}.mp4"
                        seconds = float(item["duration_seconds"])
                        frame_count = photo_video_frame_count(seconds, fps=24)
                        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-framerate", "24", "-i", str(source), "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2", "-frames:v", str(frame_count), "-r", "24", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", str(segment)], capture_output=True, text=True, timeout=300, check=True)
                        segments.append(segment)
                    concat = work_dir / "images.txt"
                    concat.write_text("".join(f"file '{item}'\n" for item in segments), encoding="utf-8")
                    joined = work_dir / "joined.mp4"
                    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", str(joined)], capture_output=True, text=True, timeout=300, check=True)
                    final = DATA_DIR / "outputs" / f"{operation_id}_photo_final.mp4"
                    # Keep the final 24-fps still frame. `-shortest` can drop a
                    # frame whose timestamp is just before the AAC audio end,
                    # leaving the video track short of the full narration.
                    subprocess.run(["ffmpeg", "-y", "-i", str(joined), "-i", str(narration_audio_path), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", str(final)], capture_output=True, text=True, timeout=300, check=True)
                    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration", "-of", "json", str(final)], capture_output=True, text=True, timeout=30, check=True)
                    media = json.loads(probe.stdout or "{}")
                    streams = media.get("streams", [])
                    video_stream = next((item for item in streams if item.get("codec_type") == "video"), None)
                    audio_stream = next((item for item in streams if item.get("codec_type") == "audio"), None)
                    if not video_stream or not audio_stream:
                        raise RuntimeError("El MP4 final no contiene video y audio.")
                    video_duration = float(video_stream.get("duration") or media.get("format", {}).get("duration") or 0)
                    audio_duration = float(audio_stream.get("duration") or media.get("format", {}).get("duration") or 0)
                    if video_duration + 0.01 < narration_duration or audio_duration + 0.02 < narration_duration:
                        raise RuntimeError(f"El MP4 truncó la narración: audio={audio_duration:.3f}s, video={video_duration:.3f}s, esperado={narration_duration:.3f}s.")
                    register_output(final)
                    return self.send_json({"status": "completed", "output_url": f"/api/outputs/{final.name}", "duration_seconds": narration_duration}, 201)
                except Exception as exc:
                    final.unlink(missing_ok=True)
                    return self.send_json({"detail": f"No se pudo ensamblar PhotoVideos: {exc}"}, 500)
            if path == "/api/youtube/shorts/prompts":
                script = str(data.get("script") or "").strip()
                long_form = data.get("long_form") is True
                if not script:
                    return self.send_json({"detail": "Aprueba primero una idea desarrollada."}, 400)
                try:
                    narration_audio_path = str(_resolve_photo_narration_audio(data.get("narration_audio_path")))
                    duration = _measure_audio_duration(narration_audio_path)
                    if long_form and not 180 <= duration <= 1080:
                        return self.send_json({"detail": f"La narración dura {duration / 60:.1f} minutos; se esperaba entre 3:45 y 15 minutos."}, 400)
                    if long_form and data.get("duration"):
                        raw_target_duration = data["duration"]
                        target_duration = int(raw_target_duration)
                        if float(raw_target_duration) != target_duration or target_duration not in {225, 300, 420, 540, 660} or abs(duration - target_duration) > max(45, target_duration * 0.2):
                            return self.send_json({"detail": "La duración real de la narración no coincide con la opción seleccionada. Genera de nuevo la voz para ese tiempo."}, 400)
                    target_scenes = len(_short_clip_durations(duration))
                except (TypeError, ValueError) as exc:
                    return self.send_json({"detail": str(exc) or "Primero genera una narración válida."}, 400)
                try:
                    from llm_planners import plan_short_youtube
                    result = plan_short_youtube({
                        "idea": script,
                        "script": script,
                        "planner_backend": "openai",
                        "planner_model": "gpt-4o-mini",
                        "target_duration": math.ceil(duration),
                        "target_scenes": target_scenes,
                        "visual_context": str(data.get("visual_context") or "").strip(),
                        "long_form": long_form,
                        "voiceover_only": not long_form,
                    }, engine_app_dir=ENGINE_APP_DIR)
                    plans = result.get("clip_plans", []) or []
                    if len(plans) != target_scenes:
                        raise RuntimeError(f"El planificador LLM ({result.get('planner_model', 'Gemini/OpenAI')}) devolvió {len(plans)} instrucciones y se necesitan {target_scenes} para cubrir el audio.")
                    clip_durations = _short_clip_durations(duration)
                    plans = [{**plan, "sequence": index + 1, "duration_seconds": clip_duration} for index, (plan, clip_duration) in enumerate(zip(plans, clip_durations))]
                    return self.send_json({
                        "duration": math.ceil(duration),
                        "duration_seconds": duration,
                        "clip_count": len(plans),
                        "clip_plans": plans,
                        "planner_model": result.get("planner_model", "gpt-4o-mini"),
                    })
                except HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")
                    return self.send_json({"detail": f"OpenAI/Feyman Engine no pudo crear los prompts: {detail}"}, 502)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudieron crear los prompts: {exc}"}, 502)
            if path == "/api/video-storyboard/plan":
                idea = str(data.get("idea") or "").strip()
                if not idea:
                    return self.send_json({"detail": "Escribe la idea de tu historia."}, 400)
                try:
                    style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    duration = max(10, min(600, int(data.get("duration", 60))))
                    target_scenes = max(2, min(30, int(data.get("target_scenes", max(2, duration // 10)))))
                    planned = engine_request(
                        "/api/v1/video-storyboard/plan",
                        method="POST",
                        payload={
                            "screenplay": idea,
                            "visual_style": style["description"],
                            "target_duration": duration,
                            "target_scenes": target_scenes,
                            "planner_model": "gpt-4o-mini",
                        },
                        timeout=600,
                    )
                    plans = planned.get("clip_plans", []) if isinstance(planned, dict) else []
                    if not isinstance(plans, list) or not plans:
                        raise RuntimeError("El planificador no devolvió planos para la historia.")
                    styled_plans = []
                    for plan in plans:
                        if not isinstance(plan, dict):
                            raise RuntimeError("El plan contiene un plano inválido.")
                        styled_plans.append({
                            **plan,
                            "image_prompt": enforce_storyboard_style(plan.get("image_prompt"), style),
                            "video_prompt": enforce_storyboard_style(plan.get("video_prompt"), style),
                            "visual_style": style["id"],
                            "style_directive": style["directive"],
                        })
                    return self.send_json({
                        "story_description": idea,
                        "duration": duration,
                        "style": style,
                        "clips": planned.get("clips", []),
                        "clip_plans": styled_plans,
                    })
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except HTTPError as exc:
                    detail = exc.read().decode("utf-8", errors="replace")
                    try:
                        upstream = json.loads(detail)
                        detail = str(upstream.get("detail") or detail) if isinstance(upstream, dict) else detail
                    except json.JSONDecodeError:
                        pass
                    return self.send_json({"detail": f"No se pudo planear el StoryBoard: {detail}"}, exc.code if 400 <= exc.code < 600 else 502)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo planear el StoryBoard: {exc}"}, 502)
            if path == "/api/video-storyboard/develop-idea":
                idea = str(data.get("idea") or "").strip()
                if not idea:
                    return self.send_json({"detail": "Escribe primero tu idea."}, 400)
                try:
                    style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    duration = max(10, min(600, int(data.get("duration", 60))))
                    result = engine_request(
                        "/api/v1/video-storyboard/develop-idea",
                        method="POST",
                        payload={"idea": idea, "target_duration": duration, "visual_style": style["description"], "planner_model": "gpt-4o-mini"},
                        timeout=300,
                    )
                    story = str(result.get("story") or "").strip()
                    if not story:
                        raise RuntimeError("OpenAI no devolvió una historia.")
                    return self.send_json({"story": story, "duration": duration, "style": style, "planner_model": result.get("planner_model", "gpt-4o-mini")})
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo desarrollar la idea con OpenAI: {exc}"}, 502)
            if path == "/api/video-storyboard/screenplay":
                story = str(data.get("story") or "").strip()
                if not story:
                    return self.send_json({"detail": "Falta la historia aprobada."}, 400)
                try:
                    style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    duration = max(10, min(600, int(data.get("duration", 60))))
                    result = engine_request(
                        "/api/v1/video-storyboard/screenplay",
                        method="POST",
                        payload={
                            "story": story,
                            "target_duration": duration,
                            "visual_style": style["description"],
                            "planner_model": "gpt-4o-mini",
                        },
                        timeout=600,
                    )
                    screenplay = str(result.get("screenplay") or "").strip()
                    if not screenplay:
                        raise RuntimeError("OpenAI no devolvió el guion.")
                    return self.send_json({"screenplay": screenplay, "duration": duration, "style": style, "planner_model": result.get("planner_model", "gpt-4o-mini")})
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo escribir el guion con OpenAI: {exc}"}, 502)
            if path == "/api/video-storyboard/assets":
                screenplay = str(data.get("screenplay") or "").strip()
                if not screenplay:
                    return self.send_json({"detail": "El guion está vacío."}, 400)
                try:
                    style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    result = engine_request(
                        "/api/v1/video-storyboard/assets",
                        method="POST",
                        payload={"screenplay": screenplay, "visual_style": style["description"], "planner_model": "gpt-4o-mini"},
                        timeout=600,
                    )
                    era_context = " ".join(str(result.get("era_context") or "").split())[:1500]
                    era_identity = ", ".join(part.strip() for part in era_context.split(",")[:3] if part.strip())
                    category_locks = {
                        "characters": (f"CANDADO DE ÉPOCA DEL PERSONAJE: {era_context}. Respeta el rol y la descripción propios de este personaje para su ropa, cabello, calzado y accesorios; incluye armadura o armas solo si su descripción específica las requiere. Conserva su edad, rostro, complexión, cabello, vestuario y rol; no reutilices el diseño de otro personaje. Sin anacronismos. Muestra solo al personaje principal seleccionado." if era_context else "CANDADO SOLO DEL PERSONAJE: respeta su rol y descripción propios; no reutilices el diseño de otro personaje. Muestra solo al personaje principal seleccionado."),
                        "locations": (f"CANDADO DE UBICACIÓN VACÍA: {era_identity}. Muestra únicamente la arquitectura, el terreno, la vegetación, los materiales y la iluminación propios de este lugar, en una vista general sin habitantes. Sin personas, soldados, ropa, armaduras, estatuas, esculturas figurativas ni rasgos de otros lugares. Solo incluye tiendas si el lugar es un campamento." if era_identity else "CANDADO DE UBICACIÓN VACÍA: muestra únicamente la arquitectura y el terreno de este lugar, en una vista general sin personas, ropa, estatuas, esculturas ni rasgos de otros lugares."),
                        "props": (f"CANDADO DE FOTOGRAFÍA AISLADA DEL OBJETO: {era_identity}. Representa únicamente el objeto indicado, completo, centrado y grande en el encuadre, sobre un fondo de estudio liso y neutro; conserva materiales y manufactura propios de la época. Sin personas, manos, partes del cuerpo, ropa puesta, habitaciones, ventanas, paisajes, arquitectura, muebles, escenas narrativas, usos del objeto ni objetos adicionales." if era_identity else "CANDADO DE FOTOGRAFÍA AISLADA DEL OBJETO: representa únicamente el objeto indicado, completo, centrado y grande en el encuadre, aislado sobre un fondo de estudio liso y neutro. Sin personas, manos, partes del cuerpo, ropa puesta, habitaciones, ventanas, paisajes, arquitectura, muebles, escenas narrativas, usos del objeto ni objetos adicionales."),
                    }
                    normalized = {}
                    for category, maximum in (("characters", 5), ("locations", 8), ("props", 30)):
                        items = result.get(category, [])
                        if not isinstance(items, list):
                            raise RuntimeError(f"La respuesta no contiene una lista válida de {category}.")
                        normalized[category] = [{
                            **item,
                            "image_prompt": enforce_storyboard_style(
                                category_locks[category] + "\n\n" + (
                                    re.sub(r"\b(estatuas?|esculturas?|statues?|sculptures?)\b", "ornamentación geométrica no figurativa", str(item.get("image_prompt") or ""), flags=re.I)
                                    if category == "locations" else str(item.get("image_prompt") or "")
                                ),
                                style,
                            ),
                            "visual_style": style["id"],
                            "style_directive": style["directive"],
                        } for item in items[:maximum] if isinstance(item, dict) and item.get("name") and item.get("image_prompt")]
                    return self.send_json({**normalized, "style": style, "era_context": era_context, "planner_model": result.get("planner_model", "gpt-4o-mini")})
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudieron analizar los assets con OpenAI: {exc}"}, 502)
            if path == "/api/video-storyboard/assemble":
                job_ids = data.get("job_ids") if isinstance(data.get("job_ids"), list) else []
                if not 1 <= len(job_ids) <= 30 or any(not re.fullmatch(r"[a-f0-9]{32}", str(item)) for item in job_ids):
                    return self.send_json({"detail": "Selecciona entre 1 y 30 clips de StoryBoard válidos."}, 400)
                try:
                    style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    jobs = read_json(JOB_FILE, [])
                    resolved = []
                    for job_id in job_ids:
                        item = next((job for job in jobs if job.get("id") == job_id), None)
                        if not item or item.get("status") != "completed" or item.get("kind") != "video":
                            raise ValueError("Todos los clips deben estar terminados antes del ensamblado.")
                        job_style = item.get("visual_style") or {}
                        if job_style.get("id") != style["id"] or job_style.get("description") != style["description"]:
                            raise ValueError("Los clips no comparten el estilo visual seleccionado.")
                        source = _find_engine_output(item.get("output_files", []))
                        if not source or source.suffix.lower() not in {".mp4", ".mov", ".webm"}:
                            raise ValueError("No se encontró el video de uno de los clips.")
                        source = source.resolve(strict=True)
                        allowed = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
                        if not any(source.is_relative_to(root) for root in allowed):
                            raise ValueError("Un clip está fuera de las carpetas de salida permitidas.")
                        resolved.append(source)
                    operation_id = uuid.uuid4().hex
                    work_dir = DATA_DIR / "storyboard_exports" / operation_id
                    work_dir.mkdir(parents=True, exist_ok=True)
                    manifest = work_dir / "clips.txt"
                    manifest.write_text("".join(f"file '{item.as_posix()}'\n" for item in resolved), encoding="utf-8")
                    output = DATA_DIR / "outputs" / f"{operation_id}_storyboard.mp4"
                    try:
                        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(manifest), "-c", "copy", "-movflags", "+faststart", str(output)], capture_output=True, text=True, timeout=900, check=True)
                    except subprocess.CalledProcessError:
                        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(manifest), "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(output)], capture_output=True, text=True, timeout=900, check=True)
                    register_output(output)
                    return self.send_json({"status": "completed", "output_url": f"/api/outputs/{output.name}", "visual_style": style}, 201)
                except ValueError as exc:
                    return self.send_json({"detail": str(exc)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"No se pudo ensamblar el video final: {exc}"}, 500)
            if path.startswith("/api/generations/") and path.endswith("/cancel"):
                job_id = path[len("/api/generations/"):-len("/cancel")].strip("/")
                if not job_id or "/" in job_id:
                    return self.send_json({"detail": "Generación no válida."}, 400)
                job = next((item for item in read_json(JOB_FILE, [])
                            if item.get("id") == job_id and item.get("owner") == ACTIVE_USER.get()), None)
                if not job:
                    return self.send_json({"detail": "Generación no encontrada."}, 404)
                if job.get("status") not in {"queued", "downloading", "running", "processing"}:
                    return self.send_json({"id": job_id, "status": job.get("status"), "already_finished": True})
                upstream_id = str(job.get("upstream_job_id") or "")
                if upstream_id:
                    try:
                        engine_request(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
                    except Exception as exc:
                        return self.send_json({"detail": f"Feyman Engine no confirmó la cancelación: {exc}"}, 502)
                update_job(job_id, cancel_requested=True, message="Cancelación solicitada…")
                return self.send_json({"id": job_id, "status": "cancelling"}, 202)
            if path.startswith("/api/generations/") and path.endswith("/delete"):
                job_id = path[len("/api/generations/"):-len("/delete")].strip("/")
                if not job_id or "/" in job_id:
                    return self.send_json({"detail": "Generación no válida."}, 400)
                with LOCK:
                    jobs = read_json(JOB_FILE, [])
                    job = next((item for item in jobs
                                if item.get("id") == job_id
                                and item.get("owner") == ACTIVE_USER.get()), None)
                    if not job:
                        return self.send_json({"detail": "Generación no encontrada."}, 404)
                    if job.get("status") in {"queued", "downloading", "running", "processing"}:
                        return self.send_json({"detail": "No se puede borrar una generación que sigue activa."}, 409)

                    def output_names(record):
                        names = set()
                        for raw in (record.get("output_files") or []) + (record.get("cleanup_files") or []):
                            name = Path(str(raw)).name
                            if name and name not in {".", ".."}:
                                names.add(name)
                        raw_url = record.get("output_url")
                        if raw_url:
                            parsed_path = unquote(urlparse(str(raw_url)).path)
                            if parsed_path.startswith(("/api/outputs/", "/api/maestro-output/")):
                                name = Path(parsed_path).name
                                if name and name not in {".", ".."}:
                                    names.add(name)
                        return names

                    names = output_names(job)
                    other_names = set().union(*(output_names(item) for item in jobs if item is not job)) if len(jobs) > 1 else set()
                    roots = [(ENGINE_APP_DIR / "outputs").resolve(), (DATA_DIR / "outputs").resolve()]
                    removed_files = []
                    with OUTPUT_OWNER_LOCK:
                        output_owners = read_json(OUTPUT_OWNER_FILE, {})
                        for name in names - other_names:
                            registered_owner = output_owners.get(name)
                            if registered_owner and registered_owner != ACTIVE_USER.get():
                                continue
                            for root in roots:
                                candidate = root / name
                                try:
                                    resolved = candidate.resolve(strict=False)
                                    if resolved.is_relative_to(root) and candidate.is_file():
                                        candidate.unlink()
                                        removed_files.append(name)
                                        break
                                except OSError:
                                    continue
                            if output_owners.get(name) == ACTIVE_USER.get():
                                output_owners.pop(name, None)
                        write_json(OUTPUT_OWNER_FILE, output_owners)
                    jobs = [item for item in jobs if item.get("id") != job_id]
                    write_json(JOB_FILE, jobs)
                return self.send_json({"deleted": True, "files_deleted": len(removed_files)})
            if path in {"/api/video/repaint/generate", "/api/video/recast/generate"}:
                is_repaint = path.endswith("/repaint/generate")
                username = session["username"]
                model_type = "scail2_14B_fast" if is_repaint else "scail2_14B_recast_fast"
                model_id = "maestro:" + model_type
                model = model_by_id(model_id)
                if not model or model.get("provider") != "maestro":
                    return self.send_json({"detail": "El modelo SCAIL requerido no aparece en el catálogo de Feyman Engine."}, 503)
                if model.get("status") != "ready":
                    return self.send_json({"detail": "Instala el modelo SCAIL solicitado antes de generar."}, 409)
                upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                def owned_upload(raw, allowed):
                    try:
                        source = Path(str(raw or "")).resolve(strict=True)
                    except (OSError, RuntimeError):
                        return None
                    if not source.is_file() or not source.is_relative_to(upload_root) or not upload_belongs_to(source, username):
                        return None
                    if source.suffix.lower() not in allowed:
                        return None
                    return source
                video_path = owned_upload(data.get("video_path"), {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"})
                if not video_path:
                    return self.send_json({"detail": "Sube un video propio válido (MP4, MOV, WebM, MKV o AVI)."}, 400)
                try:
                    video_info = _video_stream_info(video_path)
                    duration = video_info["frames"] / video_info["fps"]
                except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError):
                    return self.send_json({"detail": "El video está dañado o no se puede decodificar."}, 400)
                if not 0 < duration <= 10:
                    return self.send_json({"detail": "SCAIL admite videos de hasta 10 segundos."}, 400)
                if is_repaint:
                    image_path = owned_upload(data.get("target_frame_path"), {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})
                    prompt = str(data.get("prompt") or "").strip()[:2000]
                    if not image_path or not prompt:
                        return self.send_json({"detail": "Repaint requiere un fotograma editado propio y una instrucción."}, 400)
                    try:
                        from PIL import Image
                        with Image.open(image_path) as image:
                            image.verify()
                        with Image.open(image_path) as image:
                            target_width, target_height = image.size
                    except (OSError, ValueError):
                        return self.send_json({"detail": "El fotograma de Repaint no es una imagen válida."}, 400)
                    if abs((target_width / target_height) / (video_info["width"] / video_info["height"]) - 1) > 0.025:
                        return self.send_json({"detail": "El fotograma editado debe conservar la relación de aspecto del video (±2.5 %)."}, 400)
                    reference = image_path
                    target = ""
                else:
                    image_path = owned_upload(data.get("ref_image_path"), {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"})
                    target = str(data.get("target") or "").strip()[:200]
                    prompt = str(data.get("prompt") or target).strip()[:2000]
                    if not image_path or not target:
                        return self.send_json({"detail": "Recast requiere una imagen propia de referencia y describir a quién reemplazar."}, 400)
                    try:
                        from PIL import Image
                        with Image.open(image_path) as image:
                            image.verify()
                    except (OSError, ValueError):
                        return self.send_json({"detail": "La referencia de Recast no es una imagen válida."}, 400)
                    reference = image_path
                job_id = uuid.uuid4().hex
                credit_cost = 5
                wallet = change_credits(username, -credit_cost, f"generation:{job_id}", "Generación de video")
                if wallet is None:
                    return self.send_json({"detail": "Esta creación requiere 5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(username)}, 402)
                job = {
                    "id": job_id, "owner": username, "credit_owner": username, "credit_cost": credit_cost,
                    "gpu_id": session.get("gpu_id", 0), "prompt": prompt, "negative_prompt": "",
                    "model_id": model_id, "model_name": model["name"], "kind": "video",
                    "mode": "Repaint" if is_repaint else "Recast", "profile_id": "standard",
                    "ratio": "source", "resolution": "480p", "duration": duration, "references": [str(reference)],
                    "repaint_video": str(video_path) if is_repaint else "",
                    "repaint_target_frame": str(image_path) if is_repaint else "",
                    "recast_video": str(video_path) if not is_repaint else "",
                    "recast_reference": str(image_path) if not is_repaint else "",
                    "recast_target": target, "recast_preserve_bystanders": bool(data.get("preserve_bystanders", True)),
                    "status": "queued", "progress": 0, "message": "Preparando SCAIL…", "created_at": now(),
                }
                with LOCK:
                    jobs = read_json(JOB_FILE, [])
                    jobs.insert(0, job)
                    write_json(JOB_FILE, jobs[:100])
                spawn_user_task(run_engine_job, job, model)
                return self.send_json(job, 202)
            if path == "/api/video-upscale":
                raw_path=data.get("video_path")
                method=str(data.get("method") or "rtx_vsr_2")
                if method not in {"rtx_vsr_2"}:
                    return self.send_json({"detail":"Método de escalado de video no disponible."},400)
                owner_key = hashlib.sha256(session["username"].encode("utf-8")).hexdigest()
                upload_root=(DATA_DIR/"uploads"/"local-video-upscale"/owner_key).resolve()
                try:
                    source=Path(str(raw_path or "")).resolve(strict=True)
                except (OSError,RuntimeError):
                    source=None
                if not source or not source.is_file() or not source.is_relative_to(upload_root):
                    return self.send_json({"detail":"Sube un video propio válido para escalar."},400)
                if not source.is_relative_to(upload_root):
                    return self.send_json({"detail":"El video no pertenece a esta sesión."},403)
                if source.suffix.lower() not in {".avi",".m4v",".mkv",".mov",".mp4",".webm"}:
                    return self.send_json({"detail":"Upscale de video admite MP4, MOV, WebM, MKV o AVI."},400)
                try:
                    info=_video_stream_info(source)
                    duration=info["frames"]/info["fps"]
                except (OSError,RuntimeError,subprocess.SubprocessError,ValueError,KeyError):
                    return self.send_json({"detail":"El video está dañado o no se puede decodificar."},400)
                if not 0<duration<=30:
                    return self.send_json({"detail":"El video de prueba puede durar hasta 30 segundos."},400)
                username=session["username"];cost=5;job_id=uuid.uuid4().hex
                if change_credits(username,-cost,f"generation:{job_id}","Escalado de video") is None:
                    return self.send_json({"detail":"Esta creación requiere 5 Fotons y tu saldo es insuficiente.","credits":credit_snapshot(username)},402)
                local_method_name = "NVIDIA RTX Super Resolution · 2×"
                job={"id":job_id,"owner":username,"credit_owner":username,"credit_cost":cost,"gpu_id":session.get("gpu_id",0),
                    "prompt":"Escalado de video local","model_id":"local:video-upscale","model_name":local_method_name,
                    "kind":"video","mode":"Upscale","upscale_method":method,"references":[str(source)],
                    "status":"queued","progress":0,"message":"Preparando escalado local de video…","created_at":now()}
                with LOCK:
                    jobs=read_json(JOB_FILE,[]);jobs.insert(0,job);write_json(JOB_FILE,jobs[:100])
                spawn_user_task(run_local_video_upscale,job_id)
                return self.send_json(job,202)
            if path == "/api/image-upscale":
                raw_path = data.get("image_path")
                method = str(data.get("method") or "rtx_vsr_2")
                is_rtx_method = method in RTX_VIDEO_UPSCALE_METHODS
                if not is_rtx_method and method not in {"lanczos1.5", "lanczos2", "lanczos3"}:
                    return self.send_json({"detail": "Método de escalado no disponible en esta instalación."}, 400)
                upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                try:
                    source = Path(str(raw_path or "")).resolve(strict=True)
                except (OSError, RuntimeError):
                    source = None
                if not source or not source.is_file() or not source.is_relative_to(upload_root):
                    return self.send_json({"detail": "La imagen ya no está disponible; vuelve a subirla."}, 400)
                if not upload_belongs_to(source, ACTIVE_USER.get()):
                    return self.send_json({"detail": "La imagen no pertenece a esta sesión; vuelve a subirla."}, 403)
                if source.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                    return self.send_json({"detail": "Upscale solo acepta imágenes compatibles."}, 400)
                try:
                    from PIL import Image
                    with Image.open(source) as image:
                        image.verify()
                except (OSError, ValueError):
                    return self.send_json({"detail": "La imagen no contiene un archivo válido."}, 400)
                cost = 1
                credits = credit_snapshot(session["username"])
                if credits["balance"] < cost:
                    return self.send_json({"detail": "No tienes Fotons suficientes para escalar esta imagen.", "credits": credits}, 402)
                job_id = uuid.uuid4().hex
                if is_rtx_method:
                    scale = RTX_VIDEO_UPSCALE_METHODS[method]
                    model_id = "local:image-upscale"
                    model_name = f"NVIDIA RTX Super Resolution · {scale:g}×"
                    initial_message = f"Preparando NVIDIA RTX Super Resolution · {scale:g}×…"
                else:
                    model_id = "maestro:tool-upscale"
                    model_name = "Feyman Engine Lanczos"
                    initial_message = "Preparando escalado…"
                job = {"id": job_id, "owner": session["username"], "credit_owner": session["username"], "credit_cost": cost, "gpu_id": session.get("gpu_id", 0), "prompt": "Escalado de imagen", "model_id": model_id, "model_name": model_name, "kind": "image", "mode": "Upscale", "upscale_method": method, "references": [str(source)], "status": "queued", "progress": 0, "message": initial_message, "created_at": now()}
                if change_credits(session["username"], -cost, f"generation:{job_id}", "Escalado de imagen") is None:
                    return self.send_json({"detail": "No tienes Fotons suficientes para escalar esta imagen."}, 402)
                with LOCK:
                    jobs = read_json(JOB_FILE, [])
                    jobs.insert(0, job)
                    write_json(JOB_FILE, jobs[:500])
                spawn_user_task(run_local_image_upscale if is_rtx_method else run_engine_image_upscale, job_id)
                return self.send_json(job, 202)
            if path == "/api/prompt-enhance-xxx":
                source_prompt = str(data.get("prompt") or "").strip()
                if not source_prompt:
                    return self.send_json({"detail": "Escribe primero un prompt para mejorar."}, 400)
                try:
                    enhanced = enhance_adult_video_prompt(source_prompt)
                except Exception as exc:
                    return self.send_json({"detail": str(exc)}, 503)
                return self.send_json({"prompt": enhanced, "model": "Dolphin 3.0 8B · CPU"}, 200)
            if path == "/api/prompt-enhance-flux":
                source_prompt = str(data.get("prompt") or "").strip()
                if not source_prompt:
                    return self.send_json({"detail": "Escribe primero un prompt para mejorar."}, 400)
                try:
                    enhanced = enhance_flux_image_prompt(source_prompt)
                except Exception as exc:
                    return self.send_json({"detail": str(exc)}, 503)
                return self.send_json({"prompt": enhanced, "model": "Flux Prompt · CPU"}, 200)
            if path == "/api/vision-prompt/unload":
                unloaded = QWEN3_VL_MANAGER.unload()
                return self.send_json({"ok": True, "unloaded": unloaded, **QWEN3_VL_MANAGER.status()}, 200)
            if path == "/api/vision-prompt/analyze":
                mode = str(data.get("mode") or "exact_image").strip().lower()
                if mode not in {"exact_image", "video_prompt", "structured"}:
                    mode = "exact_image"
                language = str(data.get("language") or "en").strip().lower()
                if language not in {"en", "es"}:
                    language = "en"
                detail = str(data.get("detail") or "ultra").strip().lower()
                if detail not in {"ultra", "fast"}:
                    detail = "ultra"
                extra_notes = str(data.get("extra_notes") or "").strip()[:400]

                image_path_str = str(data.get("image_path") or "").strip()
                image_data_url = str(data.get("image_data_url") or "").strip()
                temp_file: Path | None = None
                resolved_img = ""

                try:
                    if image_data_url:
                        match = re.fullmatch(r"data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)", image_data_url)
                        if not match:
                            return self.send_json({"detail": "La imagen debe ser PNG, JPG o WebP."}, 400)
                        try:
                            raw_bytes = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
                        except Exception:
                            return self.send_json({"detail": "No se pudo decodificar la imagen."}, 400)
                        if not raw_bytes or len(raw_bytes) > 20 * 1024 * 1024:
                            return self.send_json({"detail": "La imagen debe pesar menos de 20 MB."}, 400)
                        ext = ".jpg" if match.group(1) in {"jpeg", "jpg"} else f".{match.group(1)}"
                        VISION_PROMPT_TMP_DIR.mkdir(parents=True, exist_ok=True)
                        temp_file = VISION_PROMPT_TMP_DIR / f"vp_{uuid.uuid4().hex[:12]}{ext}"
                        temp_file.write_bytes(raw_bytes)
                        resolved_img = str(temp_file)
                    elif image_path_str:
                        owned = resolve_owned_upload(image_path_str, ACTIVE_USER.get())
                        if not owned or not Path(owned).is_file():
                            return self.send_json({"detail": "Imagen no encontrada o sin permiso."}, 404)
                        resolved_img = str(owned)
                    else:
                        return self.send_json({"detail": "Sube o pega una imagen primero."}, 400)

                    def _release_only_engine():
                        try:
                            engine_request("/api/v1/system/release-model", method="POST", timeout=20)
                        except Exception:
                            pass

                    result = QWEN3_VL_MANAGER.analyze(
                        resolved_img,
                        mode=mode,
                        language=language,
                        detail=detail,
                        extra_notes=extra_notes,
                        gpu_busy_fn=_is_gpu_render_active,
                        release_vram_fn=_release_only_engine,
                    )
                    return self.send_json(result, 200)
                except Exception as exc:
                    return self.send_json({"detail": str(exc)}, 503)
                finally:
                    if temp_file and temp_file.exists():
                        try:
                            temp_file.unlink()
                        except Exception:
                            pass
            if path == "/api/settings":
                if not session.get("is_admin"):
                    return self.send_json({"detail": "Solo una cuenta administradora puede cambiar los ajustes."}, 403)
                try:
                    return self.send_json(save_public_settings(data), 200)
                except (ValueError, OSError) as exc:
                    return self.send_json({"detail": str(exc)}, 400)
            if path == "/api/agent/settings":
                from agent_chat import save_agent_settings
                return self.send_json(save_agent_settings(data, ENGINE_APP_DIR), 200)
            if path == "/api/agent/reset":
                session_id = str(data.get("session_id") or ACTIVE_USER.get() or "default").strip()
                from agent_chat import reset_agent_session
                reset_agent_session(f"{ACTIVE_USER.get()}:{session_id}")
                return self.send_json({"ok": True})
            if path == "/api/agent/chat":
                message = str(data.get("message") or "").strip()
                session_id = str(data.get("session_id") or "default").strip()
                attachment_path = str(data.get("attachment_path") or "").strip()
                if not message:
                    return self.send_json({"detail": "Escribe una instrucción para el agente."}, 400)
                try:
                    from agent_chat import run_agent_turn
                    res = run_agent_turn(
                        session_id=f"{ACTIVE_USER.get()}:{session_id}",
                        user_message=message,
                        attachment_path=attachment_path,
                        base_url=f"http://127.0.0.1:{self.server.server_port}",
                        cookie_header=str(self.headers.get("Cookie") or ""),
                        engine_app_dir=ENGINE_APP_DIR,
                    )
                    return self.send_json(res, 200)
                except ValueError as verr:
                    return self.send_json({"detail": str(verr)}, 400)
                except Exception as exc:
                    return self.send_json({"detail": f"Error del agente: {exc}"}, 502)
            if path == "/api/generations":
                if str(data.get("mode") or "") == "FlowHD":
                    prompt = str(data.get("prompt") or "").strip()[:4000]
                    if not prompt:
                        return self.send_json({"detail": "Escribe un prompt para describir la escena y acción."}, 400)
                    cfg = data.get("flow_hd") or {}
                    if not isinstance(cfg, dict):
                        return self.send_json({"detail": "Configuración Flow HD no válida."}, 400)
                    allowed_roots = [
                        (ENGINE_APP_DIR / "uploads").resolve(),
                        (DATA_DIR / "uploads").resolve(),
                        (DATA_DIR / "h3_identities").resolve(),
                    ]
                    img_exts = {".bmp", ".jpeg", ".jpg", ".png", ".webp"}

                    def _validate_flow_img(raw_path: str, label: str) -> Path:
                        if not raw_path:
                            raise ValueError(f"Falta la imagen de {label}.")
                        try:
                            resolved = Path(raw_path).resolve(strict=True)
                        except (OSError, RuntimeError):
                            raise ValueError(f"La imagen de {label} ya no está disponible.")
                        if not resolved.is_file() or resolved.suffix.lower() not in img_exts:
                            raise ValueError(f"La imagen de {label} no es un formato de imagen válido.")
                        if not any(resolved.is_relative_to(r) for r in allowed_roots):
                            raise ValueError(f"Ruta no permitida para {label}.")
                        return resolved

                    try:
                        scene_resolved = _validate_flow_img(str(cfg.get("scene_path") or ""), "Escenario (<Picture 1>)")
                        raw_persons = cfg.get("person_paths") or []
                        if isinstance(raw_persons, str):
                            raw_persons = [raw_persons]
                        if not isinstance(raw_persons, list) or not raw_persons:
                            raise ValueError("Debes subir al menos una imagen de Persona (<Picture 2>).")
                        person_resolved = [
                            str(_validate_flow_img(str(p), f"Persona {i+1}"))
                            for i, p in enumerate(raw_persons[:2])
                            if str(p or "").strip()
                        ]
                        if not person_resolved:
                            raise ValueError("Debes subir al menos una imagen de Persona (<Picture 2>).")
                    except ValueError as verr:
                        return self.send_json({"detail": str(verr)}, 400)

                    ratio = str(data.get("ratio") or "16:9")
                    if ratio not in {"16:9", "9:16", "1:1", "4:5"}:
                        ratio = "16:9"
                    resolution = str(data.get("resolution") or "720p")
                    if resolution not in {"480p", "580p", "720p", "1080p"}:
                        resolution = "720p"
                    try:
                        duration = max(2.0, min(120.0, float(data.get("duration", 5) or 5)))
                    except (TypeError, ValueError):
                        duration = 5.0
                    raw_seed = data.get("seed")
                    try:
                        seed = None if raw_seed in (None, "", -1, "-1") else int(raw_seed)
                    except (TypeError, ValueError):
                        seed = None
                    raw_steps = data.get("steps")
                    try:
                        custom_steps = None if raw_steps in (None, "", 0, "0") else max(1, min(60, int(raw_steps)))
                    except (TypeError, ValueError):
                        custom_steps = None
                    precision = str(data.get("precision") or "auto").lower()
                    if precision not in {"auto", "int8", "fp8", "bf16", "fp16"}:
                        precision = "auto"
                    ltx25_video_vae = str(data.get("ltx25_video_vae") or "fast").lower()
                    if ltx25_video_vae not in {"fast", "nad"}:
                        ltx25_video_vae = "fast"

                    # Allow choosing ANY downloaded H3 or LTX video model in Flow HD
                    requested_model_id = str(data.get("model_id") or "maestro:minimax_h3_ref2va_fused_turbo").strip()
                    resolved_model = model_by_id(requested_model_id)
                    if resolved_model and resolved_model.get("provider") == "maestro" and resolved_model.get("kind") == "video":
                        video_model_type = str(resolved_model.get("maestro_model_type") or "minimax_h3_ref2va_fused_turbo")
                        video_model_name = str(resolved_model.get("name") or video_model_type)
                        resolved_model_id = str(resolved_model.get("id") or requested_model_id)
                    elif requested_model_id.startswith("maestro:"):
                        video_model_type = requested_model_id.split("maestro:", 1)[1]
                        video_model_name = video_model_type
                        resolved_model_id = requested_model_id
                    else:
                        video_model_type = "minimax_h3_ref2va_fused_turbo"
                        video_model_name = "H3 Fused 4-Step — References"
                        resolved_model_id = "maestro:minimax_h3_ref2va_fused_turbo"
                    if not video_model_type.lower().startswith(("minimax_h3", "ltx2_", "ltxv_")):
                        return self.send_json({"detail": "Flow HD admite modelos MiniMax H3 y todos los modelos LTX descargados."}, 400)

                    # Parse user-selected LoRAs (for LTX or extra H3 LoRAs)
                    raw_loras = data.get("loras") or []
                    parsed_loras = []
                    if isinstance(raw_loras, list):
                        for item in raw_loras[:8]:
                            if isinstance(item, dict):
                                lname = Path(str(item.get("name") or "")).name
                                try:
                                    lstrength = max(0.0, min(2.0, float(item.get("strength", 1.0))))
                                except (TypeError, ValueError):
                                    lstrength = 1.0
                                if lname:
                                    parsed_loras.append({"name": lname, "strength": lstrength})

                    final_rtx_scale = str(cfg.get("final_rtx_scale", "1.5") or "").strip()
                    if final_rtx_scale not in {"", "1.5", "2", "3"}:
                        final_rtx_scale = "1.5"
                    try:
                        realism_strength = max(0.0, min(1.5, float(cfg.get("realism_strength", 0.65))))
                    except (TypeError, ValueError):
                        realism_strength = 0.65
                    try:
                        crossview_strength = max(0.0, min(1.5, float(cfg.get("crossview_strength", 0.75))))
                    except (TypeError, ValueError):
                        crossview_strength = 0.75

                    selected_gpu = _pick_best_gpu(data.get("gpu_id"))
                    job_id = uuid.uuid4().hex
                    if change_credits(ACTIVE_USER.get(), -5, f"generation:{job_id}", "Generación Flow HD") is None:
                        return self.send_json({"detail": "Esta creación requiere 5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)

                    job = {
                        "id": job_id,
                        "credit_owner": ACTIVE_USER.get(),
                        "credit_cost": 5,
                        "owner": ACTIVE_USER.get(),
                        "gpu_id": selected_gpu,
                        "prompt": prompt,
                        "negative_prompt": str(data.get("negative_prompt") or "").strip()[:2000],
                        "model_id": resolved_model_id,
                        "model_name": f"Flow HD · Keyframe Qwen + {video_model_name} + RTX VSR",
                        "mode": "FlowHD",
                        "kind": "video",
                        "ratio": ratio,
                        "resolution": resolution,
                        "duration": duration,
                        "seed": seed,
                        "steps": custom_steps,
                        "precision": precision,
                        "ltx25_video_vae": ltx25_video_vae,
                        "loras": parsed_loras,
                        "flow_hd": {
                            "scene_path": str(scene_resolved),
                            "person_paths": person_resolved,
                            "video_model_type": video_model_type,
                            "video_model_name": video_model_name,
                            "generate_keyframe": bool(cfg.get("generate_keyframe", True)),
                            "auto_face_crop": bool(cfg.get("auto_face_crop", True)),
                            "realism_lora": bool(cfg.get("realism_lora", True)),
                            "realism_strength": realism_strength,
                            "crossview_lora": bool(cfg.get("crossview_lora", False)),
                            "crossview_strength": crossview_strength,
                            "final_rtx_scale": final_rtx_scale,
                        },
                        "status": "queued",
                        "progress": 0,
                        "message": "Preparando pipeline automático Flow HD…",
                        "created_at": now(),
                    }
                    with LOCK:
                        jobs = read_json(JOB_FILE, [])
                        jobs.insert(0, job)
                        write_json(JOB_FILE, jobs[:100])
                    spawn_user_task(run_flow_hd_job, job)
                    return self.send_json(job, 202)
                if str(data.get("mode") or "") == "MiniMaxH3DWD":
                    prompt = str(data.get("prompt") or "").strip()[:4000]
                    if not prompt:
                        return self.send_json({"detail": "prompt es obligatorio"}, 400)
                    try:
                        steps = int(data.get("h3_dwd_steps") or data.get("steps") or 4)
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "Pasos no válidos para MiniMax H3 DWD."}, 400)
                    if not 2 <= steps <= 12:
                        return self.send_json({"detail": "MiniMax H3 DWD admite entre 2 y 12 pasos (recomendado: 4)."}, 400)
                    try:
                        duration = float(data.get("duration", 5))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La duración no es válida."}, 400)
                    if not 5 <= duration <= 15:
                        return self.send_json({"detail": "MiniMax H3 DWD admite duraciones entre 5 y 15 segundos."}, 400)
                    ratio = str(data.get("ratio") or "16:9")
                    resolution = str(data.get("resolution") or "720p")
                    if ratio not in {"16:9", "9:16", "1:1", "4:5"}:
                        return self.send_json({"detail": "Relación de aspecto no válida."}, 400)
                    if resolution not in {"480p", "580p", "720p"}:
                        return self.send_json({"detail": "MiniMax H3 DWD genera nativamente en 480p, 580p o 720p (usa RTX VSR para escalar a 1080p/1440p/4K)."}, 400)
                    rtx_vsr = str(data.get("rtx_video_super_resolution") or "").strip().lower()
                    if rtx_vsr not in {"", "1.5", "2", "3"}:
                        return self.send_json({"detail": "Factor de NVIDIA RTX Super Resolution VSR no válido."}, 400)
                    rtx_quality = str(data.get("rtx_vsr_quality") or "ULTRA").strip().upper()
                    if rtx_quality not in {"ULTRA", "HIGH", "MEDIUM", "LOW"}:
                        rtx_quality = "ULTRA"
                    color_calibration = bool(data.get("h3_dwd_color_calibration", True))
                    face_lock = bool(data.get("h3_dwd_face_lock", True))
                    references = []
                    allowed_upload_roots = [
                        (ENGINE_APP_DIR / "uploads").resolve(),
                        (DATA_DIR / "uploads").resolve(),
                        (DATA_DIR / "h3_identities").resolve(),
                    ]
                    resolved_frames = {"image_start": "", "image_end": "", "face_ref": ""}
                    for field in ("image_start", "image_end", "face_ref"):
                        raw = str(data.get(field) or "").strip()
                        if not raw:
                            continue
                        try:
                            source = Path(raw).resolve(strict=True)
                        except (OSError, RuntimeError):
                            return self.send_json({"detail": "El frame de MiniMax H3 DWD ya no está disponible."}, 400)
                        if (
                            not source.is_file()
                            or not any(source.is_relative_to(r) for r in allowed_upload_roots)
                            or not upload_belongs_to(source, ACTIVE_USER.get())
                            or source.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".webp"}
                        ):
                            return self.send_json({"detail": "Los frames de MiniMax H3 DWD deben ser imágenes propias válidas."}, 400)
                        resolved_frames[field] = str(source)
                        references.append(str(source))
                    raw_seed = data.get("seed")
                    try:
                        seed = None if raw_seed in (None, "", -1, "-1") else int(raw_seed)
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La seed debe ser un entero."}, 400)
                    selected_gpu = _pick_best_gpu(data.get("gpu_id"))
                    job_id = uuid.uuid4().hex
                    if change_credits(ACTIVE_USER.get(), -5, f"generation:{job_id}", "Generación MiniMax H3 DWD") is None:
                        return self.send_json({"detail": "Esta creación requiere 5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                    rtx_label = f" + RTX VSR {rtx_vsr}×" if rtx_vsr else ""
                    job = {
                        "id": job_id,
                        "credit_owner": ACTIVE_USER.get(),
                        "credit_cost": 5,
                        "owner": ACTIVE_USER.get(),
                        "gpu_id": selected_gpu,
                        "prompt": prompt,
                        "model_id": "local:minimax-h3-dwd",
                        "model_name": f"MiniMax H3 DWD · 0% VAE{rtx_label}",
                        "mode": "MiniMaxH3DWD",
                        "kind": "video",
                        "ratio": ratio,
                        "resolution": resolution,
                        "duration": duration,
                        "h3_dwd_steps": steps,
                        "h3_dwd_color_calibration": color_calibration,
                        "h3_dwd_face_lock": face_lock,
                        "rtx_video_super_resolution": rtx_vsr,
                        "rtx_vsr_quality": rtx_quality,
                        "seed": seed,
                        "image_start": resolved_frames["image_start"],
                        "image_end": resolved_frames["image_end"],
                        "face_ref": resolved_frames["face_ref"],
                        "references": references,
                        "status": "queued",
                        "progress": 0,
                        "phase": "queued",
                        "message": "Iniciando MiniMax H3…",
                        "created_at": now(),
                    }
                    with LOCK:
                        jobs = read_json(JOB_FILE, [])
                        jobs.insert(0, job)
                        write_json(JOB_FILE, jobs[:100])
                    spawn_user_task(run_minimax_h3_dwd_job, job)
                    return self.send_json(job, 202)
                if str(data.get("mode") or "") == "PIH3NoVae":
                    prompt = str(data.get("prompt") or "").strip()[:4000]
                    if not prompt:
                        return self.send_json({"detail": "prompt es obligatorio"}, 400)
                    try:
                        steps = int(data.get("pi_h3_steps", 4))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "PI-H3 solo admite 2 o 4 pasos."}, 400)
                    if steps not in {2, 4}:
                        return self.send_json({"detail": "PI-H3 solo admite 2 o 4 pasos."}, 400)
                    try:
                        duration = float(data.get("duration", 5))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La duración no es válida."}, 400)
                    if not 1 <= duration <= 300:
                        return self.send_json({"detail": "La duración debe estar entre 1 y 300 segundos."}, 400)
                    ratio = str(data.get("ratio") or "16:9")
                    resolution = str(data.get("resolution") or "720p")
                    if ratio not in {"16:9", "9:16", "1:1", "4:5"}:
                        return self.send_json({"detail": "Relación de aspecto no válida."}, 400)
                    if resolution not in {"480p", "580p", "720p", "1080p", "2K", "4K"}:
                        return self.send_json({"detail": "Resolución no válida."}, 400)
                    references = []
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    for field in ("image_start", "image_end"):
                        raw = str(data.get(field) or "")
                        if not raw:
                            continue
                        try:
                            source = Path(raw).resolve(strict=True)
                        except (OSError, RuntimeError):
                            return self.send_json({"detail": "El frame de PI-H3 ya no está disponible."}, 400)
                        if not source.is_file() or not source.is_relative_to(upload_root) or not upload_belongs_to(source, ACTIVE_USER.get()) or source.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".webp"}:
                            return self.send_json({"detail": "Los frames de PI-H3 deben ser imágenes propias válidas."}, 400)
                        references.append(str(source))
                    raw_seed = data.get("seed")
                    try:
                        seed = None if raw_seed in (None, "", -1, "-1") else int(raw_seed)
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La seed debe ser un entero."}, 400)
                    job_id = uuid.uuid4().hex
                    if change_credits(ACTIVE_USER.get(), -5, f"generation:{job_id}", "Generación PI-H3") is None:
                        return self.send_json({"detail": "Esta creación requiere 5 Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                    job = {"id": job_id, "credit_owner": ACTIVE_USER.get(), "credit_cost": 5, "owner": ACTIVE_USER.get(), "gpu_id": ACTIVE_GPU.get(), "prompt": prompt, "model_id": "local:pi-h3", "model_name": "PI-H3 · DWD · sin VAE decoder", "mode": "PIH3NoVae", "kind": "video", "ratio": ratio, "resolution": resolution, "duration": duration, "pi_h3_steps": steps, "seed": seed, "image_start": str(data.get("image_start") or ""), "image_end": str(data.get("image_end") or ""), "references": references, "status": "queued", "progress": 0, "message": "Preparando pipeline PI-H3…", "created_at": now()}
                    with LOCK:
                        jobs = read_json(JOB_FILE, [])
                        jobs.insert(0, job)
                        write_json(JOB_FILE, jobs[:100])
                    spawn_user_task(run_pi_h3_job, job)
                    return self.send_json(job, 202)
                model = model_by_id(data.get("model_id", "demo-image"))
                if not model:
                    return self.send_json({"detail": "Modelo no encontrado"}, 404)
                prompt = str(data.get("prompt", "")).strip()
                if not prompt:
                    return self.send_json({"detail": "prompt es obligatorio"}, 400)
                storyboard_style = None
                if data.get("visual_style"):
                    storyboard_style = storyboard_style_contract(data.get("visual_style"), data.get("custom_style", ""))
                    prompt = enforce_storyboard_style(prompt, storyboard_style)
                negative_prompt = str(data.get("negative_prompt") or "").strip()[:4000]
                kind = str(data.get("kind", "image"))
                # 10 HERO MAX is a video-only pipeline. Normalize stale
                # frontend requests before validating post-processing options.
                if model.get("provider") == "maestro" and model.get("maestro_model_type") in {"ltx2_22B_10eros", "ltx2_22B_10eros_v14", "ltx2_22B_10eros_ltx", "ltx2_22B_10eros_v14_gguf_q4_k_m"}:
                    kind = "video"
                rtx_video_super_resolution = str(data.get("rtx_video_super_resolution") or "").lower()
                if rtx_video_super_resolution not in {"", "1.5", "2", "3"}:
                    return self.send_json({"detail": "Factor de NVIDIA RTX VSR no válido."}, 400)
                if rtx_video_super_resolution and kind not in {"image", "video"}:
                    return self.send_json({"detail": "NVIDIA RTX VSR solo se puede aplicar a imágenes o videos."}, 400)
                try:
                    duration = float(data.get("duration", 5))
                except (TypeError, ValueError):
                    return self.send_json({"detail": "duration debe ser un número"}, 400)
                if not 1 <= duration <= 300:
                    return self.send_json({"detail": "duration debe estar entre 1 y 300 segundos"}, 400)
                try:
                    window_size_seconds = float(data.get("window_size_seconds") or 0)
                except (TypeError, ValueError):
                    return self.send_json({"detail": "window_size_seconds debe ser un número"}, 400)
                if window_size_seconds and not 1 <= window_size_seconds <= 120:
                    return self.send_json({"detail": "window_size_seconds debe estar entre 1 y 120 segundos"}, 400)
                raw_steps = data.get("steps")
                custom_steps = None
                if raw_steps not in (None, "", "auto", "Auto", 0, "0"):
                    try:
                        custom_steps = int(raw_steps)
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "steps debe ser un entero entre 1 y 50"}, 400)
                    if not 1 <= custom_steps <= 50:
                        return self.send_json({"detail": "steps debe estar entre 1 y 50"}, 400)
                if kind not in {"image", "video", "audio"}:
                    return self.send_json({"detail": "kind debe ser image, video o audio"}, 400)
                if model.get("provider") == "maestro" and kind != model.get("kind"):
                    return self.send_json({"detail": f"El modelo seleccionado solo admite {model.get('kind')}"}, 400)
                mode = str(data.get("mode") or "Text2Image")
                retake_video_path = ""
                retake_start_time = 0.0
                retake_end_time = 0.0
                retake_strength = 0.85
                prompt_edit_lora_strength = 1.0
                if mode == "Retake":
                    retake_model_type = str(model.get("maestro_model_type") or "")
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or retake_model_type not in {"ltx2_25", "ltx2_25_dev"}:
                        return self.send_json({"detail": "Retake requiere un modelo LTX-2.5 Feyman Engine listo."}, 400)
                    if not prompt:
                        return self.send_json({"detail": "Describe qué debe cambiar en la sección del video."}, 400)
                    try:
                        retake_start_time = float(data.get("retake_start_time"))
                        retake_end_time = float(data.get("retake_end_time"))
                        retake_strength = float(data.get("retake_strength", 0.85))
                    except (TypeError, ValueError, OverflowError):
                        return self.send_json({"detail": "El rango y la fuerza de Retake deben ser numéricos."}, 400)
                    if not all(math.isfinite(value) for value in (retake_start_time, retake_end_time, retake_strength)) or retake_start_time < 0 or retake_end_time <= retake_start_time or not 0.1 <= retake_strength <= 1.0:
                        return self.send_json({"detail": "El rango debe ser creciente y la fuerza debe estar entre 0.1 y 1."}, 400)
                    raw_retake_video = data.get("retake_video")
                    try:
                        source = Path(str(raw_retake_video or "")).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source = None
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    if not source or not source.is_file() or not source.is_relative_to(upload_root):
                        return self.send_json({"detail": "Sube un video de origen válido para Retake."}, 400)
                    if not upload_belongs_to(source, ACTIVE_USER.get()):
                        return self.send_json({"detail": "El video de Retake no pertenece a esta sesión."}, 403)
                    if source.suffix.lower() not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}:
                        return self.send_json({"detail": "El video de Retake debe ser MP4, MOV, WebM, MKV o AVI."}, 400)
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    if not probe.is_file():
                        return self.send_json({"detail": "No se encontró FFprobe para validar el video de Retake."}, 503)
                    try:
                        probe_result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        info = json.loads(probe_result.stdout)
                        source_duration = float(info.get("format", {}).get("duration") or 0)
                        source_streams = info.get("streams", [])
                    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError, TypeError):
                        return self.send_json({"detail": "El video de Retake está dañado o no se puede leer."}, 400)
                    if not any(stream.get("codec_type") == "video" for stream in source_streams) or not math.isfinite(source_duration) or not 0 < source_duration <= 30:
                        return self.send_json({"detail": "El video debe tener una pista válida y durar como máximo 30 segundos."}, 400)
                    if retake_end_time > source_duration:
                        return self.send_json({"detail": f"El final del rango supera la duración del video ({source_duration:.2f} s)."}, 400)
                    retake_video_path = str(source)
                elif any(data.get(field) for field in ("retake_video", "retake_start_time", "retake_end_time", "retake_strength")):
                    return self.send_json({"detail": "Los parámetros de retake solo se admiten en el modo Retake."}, 400)
                prompt_edit_video_path = ""
                if mode == "PromptEdit":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or model.get("maestro_model_type") != "ltx2_22B_distilled_gguf_q4_k_m":
                        return self.send_json({"detail": "Prompt Edit requiere LTX-2.3 Distilled GGUF Q4 listo."}, 409)
                    if not prompt_edit_lora_ready(model["maestro_model_type"]):
                        return self.send_json({"detail": "Prompt Edit necesita que el adaptador LTX-2.3 Edit Anything esté instalado en Feyman Engine."}, 409)
                    if not prompt:
                        return self.send_json({"detail": "Describe el cambio que quieres hacer en el video."}, 400)
                    try:
                        retake_start_time = float(data.get("prompt_edit_start_time"))
                        retake_end_time = float(data.get("prompt_edit_end_time"))
                        prompt_edit_lora_strength = float(data.get("prompt_edit_lora_strength", 1.0))
                    except (TypeError, ValueError, OverflowError):
                        return self.send_json({"detail": "El rango y la fuerza de LoRA deben ser numéricos."}, 400)
                    if not all(math.isfinite(value) for value in (retake_start_time, retake_end_time, prompt_edit_lora_strength)) or retake_start_time < 0 or retake_end_time <= retake_start_time or not 0.1 <= prompt_edit_lora_strength <= 1.5:
                        return self.send_json({"detail": "El rango debe crecer y la fuerza de LoRA estar entre 0.1 y 1.5."}, 400)
                    try:
                        source = Path(str(data.get("prompt_edit_video") or "")).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source = None
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    if not source or not source.is_file() or not source.is_relative_to(upload_root):
                        return self.send_json({"detail": "Sube un video de origen válido para Prompt Edit."}, 400)
                    if not upload_belongs_to(source, ACTIVE_USER.get()):
                        return self.send_json({"detail": "El video de Prompt Edit no pertenece a esta sesión."}, 403)
                    if source.suffix.lower() not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}:
                        return self.send_json({"detail": "Prompt Edit admite MP4, MOV, WebM, MKV o AVI."}, 400)
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    if not probe.is_file():
                        return self.send_json({"detail": "No se encontró FFprobe para validar Prompt Edit."}, 503)
                    try:
                        probe_result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        info = json.loads(probe_result.stdout)
                        source_duration = float(info.get("format", {}).get("duration") or 0)
                        source_streams = info.get("streams", [])
                    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError, TypeError):
                        return self.send_json({"detail": "El video de Prompt Edit está dañado o no se puede leer."}, 400)
                    if not any(stream.get("codec_type") == "video" for stream in source_streams) or not math.isfinite(source_duration) or not 0 < source_duration <= 30:
                        return self.send_json({"detail": "El video de Prompt Edit debe contener una pista de video y durar hasta 30 segundos."}, 400)
                    if retake_end_time > source_duration:
                        return self.send_json({"detail": f"El intervalo supera la duración del video ({source_duration:.2f} s)."}, 400)
                    prompt_edit_video_path = str(source)
                    retake_video_path = str(source)
                    retake_strength = 1.0
                elif any(data.get(field) for field in ("prompt_edit_video", "prompt_edit_start_time", "prompt_edit_end_time", "prompt_edit_lora_strength")):
                    return self.send_json({"detail": "Los parámetros de Prompt Edit solo se admiten en ese modo."}, 400)
                raw_h3_references = data.get("h3_references") or []
                title_text = str(data.get("title_text") or "").strip()
                title_position = str(data.get("title_position") or "bottom").strip().lower()
                if mode == "Titles":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready":
                        return self.send_json({"detail": "Titles requiere un modelo Feyman Engine de video listo."}, 400)
                    if not title_text or len(title_text) > 80:
                        return self.send_json({"detail": "Escribe un título de entre 1 y 80 caracteres."}, 400)
                    if title_position not in {"top", "center", "bottom"}:
                        return self.send_json({"detail": "La posición del título debe ser top, center o bottom."}, 400)
                elif title_text or data.get("title_position"):
                    return self.send_json({"detail": "Las opciones de título solo se aceptan en el modo Titles."}, 400)
                h3_references = []
                if mode == "References":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or not model.get("omni_reference"):
                        return self.send_json({"detail": "References requiere un modelo H3 Feyman Engine listo con referencias multimodales."}, 400)
                    if not isinstance(raw_h3_references, list) or not any(isinstance(item, dict) and item.get("type") in {"image", "video"} for item in raw_h3_references):
                        return self.send_json({"detail": "References requiere al menos una imagen o video de referencia."}, 400)
                if mode == "Avatar":
                    # Un modelo Omni compatible puede descargarse en el worker
                    # al enviar la generación; no lo filtres por is_downloaded aquí.
                    if kind != "video" or model.get("provider") != "maestro" or not model.get("omni_reference"):
                        return self.send_json({"detail": "Avatar requiere un modelo H3 Feyman Engine compatible con referencias multimodales."}, 400)
                    if not prompt:
                        return self.send_json({"detail": "Avatar requiere una descripción de la animación."}, 400)
                    if not isinstance(raw_h3_references, list) or not any(isinstance(item, dict) and item.get("type") == "image" for item in raw_h3_references) or not any(isinstance(item, dict) and item.get("type") == "audio" for item in raw_h3_references):
                        return self.send_json({"detail": "Avatar requiere una imagen del avatar y una referencia de voz."}, 400)
                if mode == "Animate":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or not model.get("omni_reference"):
                        return self.send_json({"detail": "Animate requiere un modelo H3 Feyman Engine listo con referencias multimodales."}, 400)
                    if not prompt:
                        return self.send_json({"detail": "Animate requiere una descripción del movimiento."}, 400)
                    if not isinstance(raw_h3_references, list) or sum(1 for item in raw_h3_references if isinstance(item, dict) and item.get("type") == "image") != 1 or sum(1 for item in raw_h3_references if isinstance(item, dict) and item.get("type") == "video") != 1 or any(isinstance(item, dict) and item.get("type") == "audio" for item in raw_h3_references):
                        return self.send_json({"detail": "Animate requiere exactamente una imagen del sujeto y un video de movimiento, sin audio adicional."}, 400)
                if mode == "Blend":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or not model.get("omni_reference"):
                        return self.send_json({"detail": "Blend requiere un modelo H3 Feyman Engine listo con referencias multimodales."}, 400)
                    if not prompt:
                        return self.send_json({"detail": "Blend requiere una descripción de la combinación."}, 400)
                    if not isinstance(raw_h3_references, list) or sum(1 for item in raw_h3_references if isinstance(item, dict) and item.get("type") == "image") != 2:
                        return self.send_json({"detail": "Blend requiere exactamente dos imágenes de referencia."}, 400)
                if raw_h3_references:
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or not model.get("omni_reference"):
                        return self.send_json({"detail": "Este modelo no admite referencias H3 Omni. Selecciona H3 Singularity — References (Experimental) o H3 Omni."}, 400)
                    if not isinstance(raw_h3_references, list) or len(raw_h3_references) > 12:
                        return self.send_json({"detail": "H3 Omni acepta hasta 12 referencias combinadas."}, 400)
                    limits = {"image": 9, "video": 3, "audio": 3}
                    extensions = {
                        "image": {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"},
                        "video": {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"},
                        "audio": {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"},
                    }
                    counts = {key: 0 for key in limits}
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    for reference in raw_h3_references:
                        if not isinstance(reference, dict):
                            return self.send_json({"detail": "Formato de referencia H3 no válido."}, 400)
                        ref_type = str(reference.get("type") or "").lower()
                        if ref_type not in limits:
                            return self.send_json({"detail": "Los tipos de referencia H3 permitidos son imagen, video y audio."}, 400)
                        counts[ref_type] += 1
                        if counts[ref_type] > limits[ref_type]:
                            return self.send_json({"detail": f"H3 Omni acepta hasta {limits[ref_type]} referencias de {ref_type}."}, 400)
                        if ref_type == "audio":
                            ref_path = owned_voice_reference(ACTIVE_USER.get(), reference.get("reference_id"))
                        else:
                            try:
                                ref_path = Path(str(reference.get("path") or "")).resolve(strict=True)
                            except (OSError, RuntimeError):
                                ref_path = None
                            if ref_path and not ref_path.is_relative_to(upload_root):
                                ref_path = None
                        if not ref_path or not ref_path.is_file():
                            return self.send_json({"detail": "Una referencia H3 ya no está disponible; vuelve a subirla."}, 400)
                        if ref_type != "audio" and not upload_belongs_to(ref_path, ACTIVE_USER.get()):
                            return self.send_json({"detail": "Una referencia H3 no pertenece a esta sesión; vuelve a subirla."}, 403)
                        if ref_path.suffix.lower() not in extensions[ref_type]:
                            return self.send_json({"detail": f"Formato de {ref_type} no compatible con H3 Omni: {ref_path.suffix or 'sin extensión'}."}, 400)
                        if ref_type == "image":
                            try:
                                from PIL import Image
                                with Image.open(ref_path) as reference_image:
                                    reference_image.verify()
                            except (OSError, ValueError):
                                return self.send_json({"detail": "Una referencia H3 no contiene una imagen válida."}, 400)
                        elif ref_type == "video":
                            probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                            if not probe.is_file():
                                probe = Path(shutil.which("ffprobe") or "")
                            if not probe.is_file():
                                return self.send_json({"detail": "No se encontró FFprobe para validar el video de referencia."}, 503)
                            try:
                                result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(ref_path)], capture_output=True, text=True, timeout=20, check=True)
                                video_info = json.loads(result.stdout)
                                streams = video_info.get("streams", [])
                                video_duration = float(video_info.get("format", {}).get("duration") or 0)
                            except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
                                return self.send_json({"detail": "Una referencia H3 de video está dañada o no se puede decodificar."}, 400)
                            if not any(stream.get("codec_type") == "video" for stream in streams) or not math.isfinite(video_duration) or not 0 < video_duration <= 30:
                                return self.send_json({"detail": "El video de referencia debe incluir video decodificable y durar como máximo 30 segundos."}, 400)
                        item = {"type": ref_type, "path": str(ref_path)}
                        if ref_type == "image":
                            if mode == "Blend":
                                image_intent = "identity" if counts["image"] == 1 else "scene"
                            else:
                                image_intent = str(reference.get("image_intent") or "identity").lower()
                                if image_intent not in {"identity", "object", "scene", "style", "composition"}:
                                    return self.send_json({"detail": "image_intent debe ser identity, object, scene, style o composition."}, 400)
                            item.update(image_intent=image_intent, remove_background=False)
                        elif ref_type == "audio":
                            item["audio_intent"] = "voice"
                        else:
                            item.update(video_intent="motion", video_audio_role="ignore")
                        h3_references.append(item)
                    if counts["image"] + counts["video"] == 0:
                        return self.send_json({"detail": "H3 Omni necesita al menos una referencia visual; añade una imagen o un video."}, 400)
                image_mask_path = ""
                outpainting_dims = []
                outpaint_source_path = ""
                video_source_path = ""
                resolved_media = {}
                a2v_audio_path = ""
                a2v_image_path = ""
                a2v_audio_duration_seconds = 0.0
                frames_audio_duration_seconds = 0.0
                if mode != "Video2Extend" and data.get("video_source"):
                    return self.send_json({"detail": "video_source solo se admite en el modo Extender video."}, 400)
                if mode not in {"Video2Extend", "Frames"} and any(data.get(field) for field in ("image_start", "image_end", "video_guide")):
                    return self.send_json({"detail": "Los fotogramas y el video de control solo se admiten en Frames o Extender video."}, 400)
                if mode not in {"Video2Extend", "Frames", "Audio+Imagen2Video"} and data.get("audio_guide"):
                    return self.send_json({"detail": "El audio guía solo se admite en Frames, Audio + imagen a video o Extender video."}, 400)
                if mode == "Video2Extend":
                    if kind != "video":
                        return self.send_json({"detail": "Extender video requiere una tarea de video."}, 400)
                    model_type = str(model.get("maestro_model_type") or "")
                    if model.get("provider") != "maestro" or not model_type or model.get("status") != "ready":
                        return self.send_json({"detail": "Extender video requiere un modelo local de Feyman Engine."}, 400)
                    try:
                        capabilities = engine_request(f"/api/v1/model-options/{model_type}", timeout=10)
                    except Exception:
                        return self.send_json({"detail": "No se pudieron comprobar las capacidades de continuación del modelo."}, 502)
                    if not capabilities.get("video_continuation"):
                        return self.send_json({"detail": "El modelo seleccionado no admite continuar videos."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    media_types = {
                        "video_source": ({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}, "video"),
                        "image_start": ({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}, "image"),
                        "image_end": ({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}, "image"),
                        "audio_guide": ({".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}, "audio"),
                        "video_guide": ({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}, "video"),
                    }
                    resolved_media = {}
                    for field, (extensions, expected_type) in media_types.items():
                        raw_path = data.get(field)
                        if not raw_path and field == "video_source":
                            return self.send_json({"detail": "Selecciona el video que quieres extender."}, 400)
                        if not raw_path:
                            continue
                        try:
                            media_path = Path(str(raw_path)).resolve(strict=True)
                        except (OSError, RuntimeError):
                            media_path = None
                        if not media_path or not media_path.is_file() or not media_path.is_relative_to(upload_root):
                            return self.send_json({"detail": "Uno de los archivos de extensión ya no está disponible; vuelve a subirlo."}, 400)
                        if not upload_belongs_to(media_path, ACTIVE_USER.get()):
                            return self.send_json({"detail": "Uno de los archivos de extensión no pertenece a esta sesión."}, 403)
                        if media_path.suffix.lower() not in extensions:
                            return self.send_json({"detail": f"El archivo {field} tiene un formato incompatible."}, 400)
                        probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                        if not probe.is_file():
                            probe = Path(shutil.which("ffprobe") or "")
                        if not probe.is_file():
                            return self.send_json({"detail": "No se encontró FFprobe para validar el archivo multimedia."}, 503)
                        try:
                            probe_result = subprocess.run(
                                [str(probe), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(media_path)],
                                capture_output=True, text=True, timeout=20, check=True,
                            )
                            streams = json.loads(probe_result.stdout).get("streams", [])
                        except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
                            return self.send_json({"detail": f"El archivo {field} está dañado o no se puede decodificar."}, 400)
                        if not any(item.get("codec_type") == expected_type for item in streams):
                            return self.send_json({"detail": f"El archivo {field} no contiene una pista {expected_type} válida."}, 400)
                        resolved_media[field] = str(media_path)
                    video_source_path = resolved_media["video_source"]
                if mode == "Frames":
                    if kind != "video":
                        return self.send_json({"detail": "Frames requiere una tarea de video."}, 400)
                    model_type = str(model.get("maestro_model_type") or "")
                    if model.get("provider") != "maestro" or not model_type or model.get("status") != "ready":
                        return self.send_json({"detail": "Frames requiere un modelo de video Feyman Engine listo."}, 400)
                    try:
                        capabilities = engine_request(f"/api/v1/model-options/{model_type}", timeout=10)
                    except Exception:
                        return self.send_json({"detail": "No se pudieron comprobar las capacidades del modelo para Frames."}, 502)
                    raw_media = {field: data.get(field) for field in ("image_start", "image_end", "audio_guide", "video_guide")}
                    if data.get("references"):
                        return self.send_json({"detail": "Frames usa controles de primer/último fotograma, audio o video dedicados; no referencias generales."}, 400)
                    if not any(raw_media.values()):
                        return self.send_json({"detail": "Añade al menos un fotograma, audio o video de control."}, 400)
                    if raw_media["image_start"] and not (model.get("supports_start_frame") or model_type in {"ltx2_25", "ltx2_25_dev", "minimax_h3_fused_turbo"}):
                        return self.send_json({"detail": "El modelo seleccionado no admite un fotograma inicial."}, 400)
                    if raw_media["image_end"] and not capabilities.get("supports_end_frame"):
                        return self.send_json({"detail": "El modelo seleccionado no admite un fotograma final."}, 400)
                    if raw_media["audio_guide"] and not (capabilities.get("any_audio_prompt") or model.get("supports_audio_input")):
                        return self.send_json({"detail": "El modelo seleccionado no admite audio de control."}, 400)
                    audio_choices = capabilities.get("audio_prompt_type_sources", {}).get("selection", [])
                    if raw_media["video_guide"] and "K" not in audio_choices:
                        return self.send_json({"detail": "El modelo seleccionado no admite video de control con su audio."}, 400)
                    if raw_media["audio_guide"] and raw_media["video_guide"]:
                        return self.send_json({"detail": "Usa un audio guía o un video de control con su audio, no ambos."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    media_types = {
                        "image_start": ({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}, "image"),
                        "image_end": ({".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}, "image"),
                        "audio_guide": ({".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}, "audio"),
                        "video_guide": ({".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}, "video"),
                    }
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    for field, raw_path in raw_media.items():
                        if not raw_path:
                            continue
                        extensions, expected_type = media_types[field]
                        try:
                            media_path = Path(str(raw_path)).resolve(strict=True)
                        except (OSError, RuntimeError):
                            media_path = None
                        if not media_path or not media_path.is_file() or not media_path.is_relative_to(upload_root):
                            return self.send_json({"detail": f"El archivo {field} ya no está disponible; vuelve a subirlo."}, 400)
                        if not upload_belongs_to(media_path, ACTIVE_USER.get()):
                            return self.send_json({"detail": f"El archivo {field} no pertenece a esta sesión."}, 403)
                        if media_path.suffix.lower() not in extensions:
                            return self.send_json({"detail": f"El archivo {field} tiene un formato incompatible."}, 400)
                        if expected_type == "image":
                            try:
                                from PIL import Image
                                with Image.open(media_path) as image_file:
                                    image_file.verify()
                            except (OSError, ValueError):
                                return self.send_json({"detail": f"El archivo {field} no contiene una imagen válida."}, 400)
                        else:
                            if not probe.is_file():
                                return self.send_json({"detail": "No se encontró FFprobe para validar los medios de control."}, 503)
                            try:
                                probe_result = subprocess.run(
                                    [str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(media_path)],
                                    capture_output=True, text=True, timeout=20, check=True,
                                )
                                media_info = json.loads(probe_result.stdout)
                                streams = media_info.get("streams", [])
                                media_duration = float(media_info.get("format", {}).get("duration") or 0)
                            except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
                                return self.send_json({"detail": f"El archivo {field} está dañado o no se puede decodificar."}, 400)
                            if not any(item.get("codec_type") == expected_type for item in streams):
                                return self.send_json({"detail": f"El archivo {field} no contiene una pista {expected_type} válida."}, 400)
                            if field == "video_guide" and not any(item.get("codec_type") == "audio" for item in streams):
                                return self.send_json({"detail": "El video de control debe incluir audio para el modo K del modelo."}, 400)
                            if not math.isfinite(media_duration) or media_duration <= 0 or media_duration > 30:
                                return self.send_json({"detail": f"El medio {field} debe durar entre 0 y 30 segundos."}, 400)
                            if media_duration > duration + 0.05:
                                return self.send_json({"detail": f"El medio {field} dura {media_duration:.1f} s y excede la duración seleccionada."}, 400)
                            if field in {"audio_guide", "video_guide"}:
                                frames_audio_duration_seconds = media_duration
                        resolved_media[field] = str(media_path)
                video_outpaint_path = ""
                video_outpaint_pads = [0, 0, 0, 0]
                if mode == "Outpaint":
                    if kind != "video" or model.get("provider") != "maestro" or model.get("status") != "ready" or model.get("maestro_model_type") != "ltx2_22B_distilled_gguf_q4_k_m":
                        return self.send_json({"detail": "Outpaint de video requiere LTX-2.3 Distilled GGUF Q4 listo en Feyman Engine."}, 409)
                    if not prompt:
                        return self.send_json({"detail": "Describe cómo debe continuar la escena en el espacio añadido."}, 400)
                    raw_pads = data.get("video_outpaint_pads")
                    if not isinstance(raw_pads, list) or len(raw_pads) != 4:
                        return self.send_json({"detail": "Indica los píxeles que quieres añadir arriba, abajo, a la izquierda y a la derecha."}, 400)
                    try:
                        parsed_pads = [float(value) for value in raw_pads]
                    except (TypeError, ValueError, OverflowError):
                        return self.send_json({"detail": "Los márgenes de Outpaint deben ser números enteros."}, 400)
                    if any(not math.isfinite(value) or not value.is_integer() or value < 0 or value > 512 for value in parsed_pads) or not any(parsed_pads):
                        return self.send_json({"detail": "Añade entre 1 y 512 píxeles en al menos un lado."}, 400)
                    video_outpaint_pads = [int(value) for value in parsed_pads]
                    try:
                        source = Path(str(data.get("video_outpaint") or "")).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source = None
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    if not source or not source.is_file() or not source.is_relative_to(upload_root):
                        return self.send_json({"detail": "Sube un video de origen válido para Outpaint."}, 400)
                    if not upload_belongs_to(source, ACTIVE_USER.get()):
                        return self.send_json({"detail": "El video de Outpaint no pertenece a esta sesión."}, 403)
                    if source.suffix.lower() not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}:
                        return self.send_json({"detail": "Outpaint admite MP4, MOV, WebM, MKV o AVI."}, 400)
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    if not probe.is_file():
                        return self.send_json({"detail": "No se encontró FFprobe para validar el video de Outpaint."}, 503)
                    try:
                        probe_result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        info = json.loads(probe_result.stdout)
                        source_duration = float(info.get("format", {}).get("duration") or 0)
                        source_streams = info.get("streams", [])
                    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError, TypeError):
                        return self.send_json({"detail": "El video de Outpaint está dañado o no se puede leer."}, 400)
                    if not any(stream.get("codec_type") == "video" for stream in source_streams) or not math.isfinite(source_duration) or not 0 < source_duration <= 30:
                        return self.send_json({"detail": "El video de Outpaint debe contener una pista válida y durar como máximo 30 segundos."}, 400)
                    video_outpaint_path = str(source)
                elif any(data.get(field) for field in ("video_outpaint", "video_outpaint_pads")):
                    return self.send_json({"detail": "Los parámetros de video Outpaint solo se admiten en el modo Outpaint."}, 400)
                film_grain_video_path = ""
                film_grain_intensity = 0.035
                film_grain_saturation = 0.5
                if mode == "FilmGrain":
                    if kind != "video":
                        return self.send_json({"detail": "Film Grain requiere un video."}, 400)
                    try:
                        film_grain_intensity = float(data.get("film_grain_intensity", 0.035))
                        film_grain_saturation = float(data.get("film_grain_saturation", 0.5))
                    except (TypeError, ValueError, OverflowError):
                        return self.send_json({"detail": "La intensidad y saturación de Film Grain deben ser numéricas."}, 400)
                    if not math.isfinite(film_grain_intensity) or not 0 < film_grain_intensity <= 0.15:
                        return self.send_json({"detail": "La intensidad del grano debe estar entre 0.005 y 0.15."}, 400)
                    if not math.isfinite(film_grain_saturation) or not 0 <= film_grain_saturation <= 1:
                        return self.send_json({"detail": "La saturación del grano debe estar entre 0 y 1."}, 400)
                    try:
                        source = Path(str(data.get("film_grain_video") or "")).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source = None
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    if not source or not source.is_file() or not source.is_relative_to(upload_root):
                        return self.send_json({"detail": "Sube un video válido para aplicar Film Grain."}, 400)
                    if not upload_belongs_to(source, ACTIVE_USER.get()):
                        return self.send_json({"detail": "El video de Film Grain no pertenece a esta sesión."}, 403)
                    if source.suffix.lower() not in {".avi", ".m4v", ".mkv", ".mov", ".mp4", ".webm"}:
                        return self.send_json({"detail": "Film Grain acepta MP4, MOV, WebM, MKV o AVI."}, 400)
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    if not probe.is_file():
                        return self.send_json({"detail": "No se encontró FFprobe para validar el video."}, 503)
                    try:
                        probe_result = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=20, check=True)
                        info = json.loads(probe_result.stdout)
                        source_duration = float(info.get("format", {}).get("duration") or 0)
                        streams = info.get("streams", [])
                    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError, TypeError):
                        return self.send_json({"detail": "El video de Film Grain está dañado o no se puede leer."}, 400)
                    if not any(stream.get("codec_type") == "video" for stream in streams) or not math.isfinite(source_duration) or not 0 < source_duration <= 30:
                        return self.send_json({"detail": "El video debe contener una pista válida y durar como máximo 30 segundos."}, 400)
                    film_grain_video_path = str(source)
                elif any(data.get(field) for field in ("film_grain_video", "film_grain_intensity", "film_grain_saturation")):
                    return self.send_json({"detail": "Los controles Film Grain solo se admiten en ese modo."}, 400)
                if mode == "ImageOutpaint":
                    raw_references = data.get("references")
                    if not isinstance(raw_references, list) or len(raw_references) != 1:
                        return self.send_json({"detail": "Outpaint requiere una imagen de origen."}, 400)
                    if model.get("provider") != "maestro" or not model.get("supports_image_outpaint"):
                        return self.send_json({"detail": "El modelo seleccionado no admite outpainting de imagen."}, 400)
                    raw_dims = data.get("outpainting_dims")
                    if not isinstance(raw_dims, list) or len(raw_dims) != 4:
                        return self.send_json({"detail": "Indica los porcentajes de expansión arriba, abajo, izquierda y derecha."}, 400)
                    try:
                        outpainting_dims = [float(value) for value in raw_dims]
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "Los porcentajes de outpainting deben ser números."}, 400)
                    if any(not math.isfinite(value) or value < 0 or value > 50 for value in outpainting_dims) or not any(outpainting_dims):
                        return self.send_json({"detail": "Usa porcentajes entre 0 y 50 y expande al menos un lado."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    try:
                        source_path = Path(str(raw_references[0])).resolve(strict=True)
                    except (OSError, RuntimeError):
                        source_path = None
                    if not source_path or not source_path.is_file() or not source_path.is_relative_to(upload_root):
                        return self.send_json({"detail": "La imagen de origen ya no está disponible; vuelve a subirla."}, 400)
                    if not upload_belongs_to(source_path, ACTIVE_USER.get()):
                        return self.send_json({"detail": "La imagen de origen no pertenece a esta sesión; vuelve a subirla."}, 403)
                    if source_path.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                        return self.send_json({"detail": "Outpaint solo acepta imágenes compatibles."}, 400)
                    try:
                        from PIL import Image
                        with Image.open(source_path) as source_image:
                            source_image.load()
                            normalized_source = source_path.with_name(f"{source_path.stem}-rgb-{uuid.uuid4().hex[:10]}.png")
                            source_image.convert("RGB").save(normalized_source, format="PNG")
                        outpaint_source_path = register_upload(normalized_source, ACTIVE_USER.get())
                    except (OSError, ValueError):
                        return self.send_json({"detail": "La imagen no contiene un archivo válido."}, 400)
                if mode == "ImageInpaint":
                    raw_references = data.get("references")
                    if not isinstance(raw_references, list) or len(raw_references) != 1:
                        return self.send_json({"detail": "Inpaint requiere una imagen de origen."}, 400)
                    if model.get("provider") != "maestro" or not model.get("supports_image_inpaint"):
                        return self.send_json({"detail": "El modelo seleccionado no admite inpainting de imagen."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    paths = []
                    for raw_path in [raw_references[0], data.get("image_mask")]:
                        try:
                            resolved = Path(str(raw_path or "")).resolve(strict=True)
                        except (OSError, RuntimeError):
                            resolved = None
                        if not resolved or not resolved.is_file() or not resolved.is_relative_to(upload_root):
                            return self.send_json({"detail": "La imagen o máscara ya no está disponible; vuelve a subirlas."}, 400)
                        if not upload_belongs_to(resolved, ACTIVE_USER.get()):
                            return self.send_json({"detail": "La imagen o máscara no pertenece a esta sesión; vuelve a subirla."}, 403)
                        if resolved.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                            return self.send_json({"detail": "Inpaint solo acepta imágenes compatibles."}, 400)
                        paths.append(resolved)
                    try:
                        from PIL import Image, ImageChops
                        with Image.open(paths[0]) as src_img:
                            src_img.verify()
                        with Image.open(paths[0]) as src_img, Image.open(paths[1]) as mask_img:
                            src_size = src_img.size
                            mask_img.load()
                            if mask_img.size != src_size:
                                return self.send_json({"detail": "La máscara debe tener las mismas dimensiones que la imagen."}, 400)
                            if ImageChops.difference(mask_img.convert("L"), Image.new("L", mask_img.size, 0)).getbbox() is None:
                                return self.send_json({"detail": "Pinta al menos una zona que quieras regenerar."}, 400)
                            # Feyman Engine's video mask preprocessor thresholds single-channel or RGB
                            # masks, but an RGBA PNG reaches np.where as an extra axis and fails
                            # to broadcast. Normalize a private copy and preserve the upload.
                            normalized_mask = paths[1].with_name(f"{paths[1].stem}-gray-{uuid.uuid4().hex[:10]}.png")
                            mask_img.convert("L").save(normalized_mask, format="PNG")
                        register_upload(normalized_mask, ACTIVE_USER.get())
                    except (OSError, ValueError):
                        return self.send_json({"detail": "La imagen o máscara no contiene un archivo de imagen válido."}, 400)
                    image_mask_path = str(normalized_mask)
                if mode == "Image2Image":
                    raw_references = data.get("references")
                    if not isinstance(raw_references, list) or not raw_references:
                        return self.send_json({"detail": "Imagen a imagen requiere al menos una imagen de origen."}, 400)
                    if len(raw_references) > 10:
                        return self.send_json({"detail": "Imagen a imagen acepta hasta 10 imágenes de origen."}, 400)
                    if model.get("provider") != "maestro" or not model.get("supports_image_edit"):
                        return self.send_json({"detail": "El modelo seleccionado no admite edición de imagen."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    for raw_reference in raw_references:
                        try:
                            ref_path = Path(str(raw_reference)).resolve(strict=True)
                        except (OSError, RuntimeError):
                            ref_path = None
                        if not ref_path or not ref_path.is_file() or not ref_path.is_relative_to(upload_root):
                            return self.send_json({"detail": "Una imagen de origen ya no está disponible; vuelve a subirla."}, 400)
                        if not upload_belongs_to(ref_path, ACTIVE_USER.get()):
                            return self.send_json({"detail": "La imagen de origen no pertenece a esta sesión; vuelve a subirla."}, 403)
                        if ref_path.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                            return self.send_json({"detail": "Imagen a imagen solo acepta archivos de imagen compatibles."}, 400)
                if mode == "Image2Video":
                    raw_references = data.get("references")
                    if not isinstance(raw_references, list) or len(raw_references) != 1:
                        return self.send_json({"detail": "Imagen a video requiere exactamente una imagen de origen."}, 400)
                    model_type = str(model.get("maestro_model_type") or "")
                    if model.get("provider") != "maestro" or not (
                        model.get("supports_start_frame") is True
                        or model_type in {"ltx2_25", "ltx2_25_dev", "ltx2_22B_10eros", "ltx2_22B_10eros_v14", "ltx2_22B_10eros_ltx", "ltx2_22B_10eros_v14_gguf_q4_k_m"}
                    ):
                        return self.send_json({"detail": "El modelo seleccionado no admite un fotograma inicial para imagen a video."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    try:
                        ref_path = Path(str(raw_references[0])).resolve(strict=True)
                    except (OSError, RuntimeError):
                        ref_path = None
                    if not ref_path or not ref_path.is_file() or not ref_path.is_relative_to(upload_root):
                        return self.send_json({"detail": "La imagen de origen ya no está disponible; vuelve a subirla."}, 400)
                    if not upload_belongs_to(ref_path, ACTIVE_USER.get()):
                        return self.send_json({"detail": "La imagen de origen no pertenece a esta sesión; vuelve a subirla."}, 403)
                    if ref_path.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                        return self.send_json({"detail": "Imagen a video solo acepta archivos de imagen compatibles."}, 400)
                    try:
                        from PIL import Image
                        with Image.open(ref_path) as source_image:
                            source_image.verify()
                    except (OSError, ValueError):
                        return self.send_json({"detail": "La imagen de origen no contiene una imagen válida."}, 400)
                if mode == "LTX25MSR":
                    raw_references = data.get("references")
                    if not isinstance(raw_references, list) or not 1 <= len(raw_references) <= 5:
                        return self.send_json({"detail": "LTX-2.5 MSR requiere de 1 a 5 imágenes de referencia."}, 400)
                    model_type = str(model.get("maestro_model_type") or "")
                    if model.get("provider") != "maestro" or model_type not in {"ltx2_25", "ltx2_25_dev"}:
                        return self.send_json({"detail": "LTX-2.5 MSR requiere el modelo LTX-2.5 Distilled o Dev."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    for raw_reference in raw_references:
                        try:
                            ref_path = Path(str(raw_reference)).resolve(strict=True)
                        except (OSError, RuntimeError):
                            ref_path = None
                        if not ref_path or not ref_path.is_file() or not ref_path.is_relative_to(upload_root):
                            return self.send_json({"detail": "Una imagen de referencia ya no está disponible; vuelve a subirla."}, 400)
                        if not upload_belongs_to(ref_path, ACTIVE_USER.get()):
                            return self.send_json({"detail": "Una imagen de referencia no pertenece a esta sesión; vuelve a subirla."}, 403)
                        if ref_path.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                            return self.send_json({"detail": "LTX-2.5 MSR solo acepta imágenes compatibles."}, 400)
                        try:
                            from PIL import Image
                            with Image.open(ref_path) as reference_image:
                                reference_image.verify()
                        except (OSError, ValueError):
                            return self.send_json({"detail": "Una referencia no contiene una imagen válida."}, 400)
                if str(data.get("mode") or "") == "Audio+Imagen2Video" and not model.get("supports_audio_image2video"):
                    return self.send_json({"detail": "El modelo debe admitir imagen inicial y audio de entrada para Audio + imagen a video."}, 400)
                if mode == "Audio+Imagen2Video":
                    raw_references = data.get("references")
                    raw_audio_path = data.get("audio_guide")
                    if not isinstance(raw_references, list) or len(raw_references) != 1 or not raw_audio_path:
                        return self.send_json({"detail": "Selecciona una imagen inicial y un archivo de audio para sincronizar."}, 400)
                    upload_root = (ENGINE_APP_DIR / "uploads").resolve()
                    try:
                        image_path = Path(str(raw_references[0])).resolve(strict=True)
                        audio_path = Path(str(raw_audio_path)).resolve(strict=True)
                    except (OSError, RuntimeError):
                        return self.send_json({"detail": "La imagen o el audio ya no está disponible; vuelve a subirlos."}, 400)
                    if not image_path.is_file() or not image_path.is_relative_to(upload_root) or not audio_path.is_file() or not audio_path.is_relative_to(upload_root):
                        return self.send_json({"detail": "La imagen y el audio deben estar en las cargas de esta sesión."}, 400)
                    if not upload_belongs_to(image_path, ACTIVE_USER.get()) or not upload_belongs_to(audio_path, ACTIVE_USER.get()):
                        return self.send_json({"detail": "La imagen o el audio no pertenece a esta sesión."}, 403)
                    if image_path.suffix.lower() not in {".bmp", ".jpeg", ".jpg", ".png", ".tif", ".tiff", ".webp"}:
                        return self.send_json({"detail": "La imagen inicial tiene un formato incompatible."}, 400)
                    if audio_path.suffix.lower() not in {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"}:
                        return self.send_json({"detail": "El audio guía tiene un formato incompatible."}, 400)
                    try:
                        from PIL import Image
                        with Image.open(image_path) as image_file:
                            image_file.verify()
                    except (OSError, ValueError):
                        return self.send_json({"detail": "La imagen inicial no contiene una imagen válida."}, 400)
                    probe = ENGINE_APP_DIR / "ffmpeg_wrappers" / "ffprobe"
                    if not probe.is_file():
                        probe = Path(shutil.which("ffprobe") or "")
                    if not probe.is_file():
                        return self.send_json({"detail": "No se encontró FFprobe para validar el audio."}, 503)
                    try:
                        probe_result = subprocess.run(
                            [str(probe), "-v", "error", "-show_entries", "format=duration:stream=codec_type,duration", "-of", "json", str(audio_path)],
                            capture_output=True, text=True, timeout=20, check=True,
                        )
                        audio_metadata = json.loads(probe_result.stdout)
                        if not any(item.get("codec_type") == "audio" for item in audio_metadata.get("streams", [])):
                            raise ValueError("No contiene una pista de audio.")
                        a2v_audio_duration_seconds = float(audio_metadata.get("format", {}).get("duration") or next(item.get("duration") for item in audio_metadata["streams"] if item.get("codec_type") == "audio"))
                    except (OSError, subprocess.SubprocessError, TypeError, ValueError, KeyError, StopIteration, json.JSONDecodeError):
                        return self.send_json({"detail": "El audio guía está dañado o no tiene una duración/pista legible."}, 400)
                    if not math.isfinite(a2v_audio_duration_seconds) or not 0 < a2v_audio_duration_seconds <= 30:
                        return self.send_json({"detail": "El audio guía debe durar entre 0 y 30 segundos."}, 400)
                    if a2v_audio_duration_seconds > duration + 0.05:
                        return self.send_json({"detail": f"El audio dura {a2v_audio_duration_seconds:.1f} s; selecciona una duración igual o mayor."}, 400)
                    a2v_image_path, a2v_audio_path = str(image_path), str(audio_path)
                if model.get("provider") == "external":
                    return self.send_json({"detail": "Krea 3 está disponible como servicio externo de fal.ai, pero FeymanField todavía no tiene configurada esa integración. Krea 2 Turbo ya está disponible localmente."}, 503)
                if model.get("provider") == "demo" and kind == "audio":
                    return self.send_json({"detail": "Los modelos demo no producen audio real"}, 400)
                profile_id = str(data.get("profile_id", "standard"))
                if profile_id not in {"standard", "h3_fused_4step"}:
                    return self.send_json({"detail": "Perfil de generación no válido"}, 400)
                if profile_id == "h3_fused_4step" and model.get("maestro_model_type") != "minimax_h3_fused_turbo":
                    return self.send_json({"detail": "El perfil rápido requiere H3 Fused 4-Step"}, 400)
                if model.get("provider") == "maestro":
                    with LOCK:
                        active = read_json(JOB_FILE, [])
                    duplicate = next((item for item in active if item.get("owner") == ACTIVE_USER.get() and item.get("status") in {"queued", "downloading", "running"} and item.get("model_id") == model["id"] and item.get("prompt") == prompt and item.get("profile_id", "standard") == profile_id and item.get("ratio") == data.get("ratio", "16:9") and item.get("resolution") == data.get("resolution", "720p") and str(item.get("rtx_video_super_resolution", "")) == rtx_video_super_resolution), None)
                    if duplicate:
                        return self.send_json(duplicate, 202)
                raw_loras = data.get("loras", []) or []
                if not isinstance(raw_loras, list) or len(raw_loras) > 8:
                    return self.send_json({"detail": "Selecciona hasta ocho LoRAs."}, 400)
                selected_loras = []
                for item in raw_loras:
                    if not isinstance(item, dict):
                        return self.send_json({"detail": "Formato de LoRA no válido."}, 400)
                    lora_name = Path(str(item.get("name") or "")).name
                    try:
                        strength = float(item.get("strength", 1.0))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La fuerza de LoRA debe ser numérica."}, 400)
                    if not lora_name or not 0 <= strength <= 2:
                        return self.send_json({"detail": "La fuerza de LoRA debe estar entre 0 y 2."}, 400)
                    selected_loras.append({"name": lora_name, "strength": strength})
                if model.get("provider") != "maestro" and selected_loras:
                    return self.send_json({"detail": "Las LoRAs requieren un modelo de Feyman Engine."}, 400)
                ltx25_video_vae = str(data.get("ltx25_video_vae") or "fast").lower()
                if ltx25_video_vae not in {"fast", "nad"}:
                    return self.send_json({"detail": "Decodificador VAE no válido."}, 400)
                precision = str(data.get("precision") or "auto").strip().lower()
                if precision not in {"auto", "int8", "fp8", "bf16", "fp16"}:
                    return self.send_json({"detail": "Precisión de modelo no válida."}, 400)
                raw_seed = data.get("seed")
                try:
                    seed = None if raw_seed in (None, "", -1, "-1") else int(raw_seed)
                except (TypeError, ValueError):
                    return self.send_json({"detail": "La seed debe ser un entero."}, 400)
                if seed is not None and not 0 <= seed <= 2147483647:
                    return self.send_json({"detail": "La seed debe estar entre 0 y 2147483647."}, 400)
                denoising_strength = data.get("denoising_strength")
                if denoising_strength is not None:
                    denoising_strength = float(denoising_strength)
                    if not 0.0 < denoising_strength <= 1.0:
                        return self.send_json({"detail": "denoising_strength debe estar entre 0 y 1"}, 400)
                job_id = uuid.uuid4().hex
                credit_cost = {"image": 1, "video": 5, "audio": 1}[kind]
                wallet = change_credits(ACTIVE_USER.get(), -credit_cost, f"generation:{job_id}", f"Generación de {kind}")
                if wallet is None:
                    return self.send_json({"detail": f"Esta creación requiere {credit_cost} Fotons y tu saldo es insuficiente.", "credits": credit_snapshot(ACTIVE_USER.get())}, 402)
                job_references = [outpaint_source_path] if mode == "ImageOutpaint" else [a2v_image_path] if mode == "Audio+Imagen2Video" else data.get("references", [])
                target_gpu_id = _pick_best_gpu(data.get("gpu_id"))
                job = {"id": job_id, "credit_owner": ACTIVE_USER.get(), "credit_cost": credit_cost, "owner": ACTIVE_USER.get(), "gpu_id": target_gpu_id, "gpu_selection": str(data.get("gpu_id") or "auto"), "precision": precision, "prompt": prompt, "negative_prompt": negative_prompt, "model_id": model["id"], "model_name": "Film Grain · Feyman Engine local" if mode == "FilmGrain" else model["name"], "mode": data.get("mode", "Text2Image"), "kind": kind, "profile_id": profile_id, "ratio": data.get("ratio", "16:9"), "resolution": data.get("resolution", "720p"), "duration": duration, "steps": custom_steps, "window_size_seconds": window_size_seconds or None, "references": job_references, "image_mask": image_mask_path, "outpainting_dims": outpainting_dims, "minimax_h3_references": h3_references, "loras": selected_loras, "ltx25_video_vae": ltx25_video_vae, "rtx_video_super_resolution": rtx_video_super_resolution, "rtx_postprocess_status": "pending" if rtx_video_super_resolution else "", "seed": seed, "denoising_strength": denoising_strength, "video_source": video_source_path or data.get("video_source", ""), "retake_video": retake_video_path, "retake_start_time": retake_start_time, "retake_end_time": retake_end_time, "retake_strength": retake_strength, "prompt_edit_video": prompt_edit_video_path, "prompt_edit_lora_strength": prompt_edit_lora_strength, "video_outpaint": video_outpaint_path, "video_outpaint_pads": video_outpaint_pads, "film_grain_video": film_grain_video_path, "film_grain_intensity": film_grain_intensity, "film_grain_saturation": film_grain_saturation, "image_start": resolved_media.get("image_start", data.get("image_start", "")) if mode in {"Video2Extend", "Frames"} else data.get("image_start", ""), "image_end": resolved_media.get("image_end", data.get("image_end", "")) if mode in {"Video2Extend", "Frames"} else data.get("image_end", ""), "audio_guide": a2v_audio_path if mode == "Audio+Imagen2Video" else resolved_media.get("audio_guide", data.get("audio_guide", "")) if mode in {"Video2Extend", "Frames"} else data.get("audio_guide", ""), "audio_guide2": data.get("audio_guide2", ""), "audio_prompt_type": ("K" if mode == "Frames" and resolved_media.get("video_guide") else ("A" if mode == "Frames" and resolved_media.get("audio_guide") else data.get("audio_prompt_type", ""))), "audio_duration_seconds": a2v_audio_duration_seconds if mode == "Audio+Imagen2Video" else frames_audio_duration_seconds if mode == "Frames" else float(data.get("audio_duration_seconds") or 0), "alt_prompt": data.get("alt_prompt", ""), "model_mode": data.get("model_mode", ""), "temperature": data.get("temperature"), "top_p": data.get("top_p"), "top_k": data.get("top_k"), "video_guide": resolved_media.get("video_guide", data.get("video_guide", "")) if mode in {"Video2Extend", "Frames"} else data.get("video_guide", ""), "visual_style": storyboard_style, "title_text": title_text, "title_position": title_position, "status": "queued", "progress": 0, "message": "Preparando pipeline…", "created_at": now()}
                with LOCK:
                    jobs = read_json(JOB_FILE, [])
                    jobs.insert(0, job)
                    write_json(JOB_FILE, jobs[:100])
                if model.get("provider") == "maestro":
                    spawn_user_task(run_engine_job, job, model)
                else:
                    threading.Thread(target=render_demo, args=(job,), daemon=True).start()
                return self.send_json(job, 202)
            if path.startswith("/api/models/") and path.endswith("/install"):
                model_id = path.split("/")[-2]
                model = model_by_id(model_id)
                if model and model.get("provider") == "maestro":
                    result = engine_request(f"/api/v1/models/{model['maestro_model_type']}/download", method="POST", timeout=15)
                    return self.send_json({"status": result.get("status", "downloading"), "model": model}, 202)
                if model and model.get("provider") == "hf-asset" and model_id == "ltx25-msr-lora":
                    if LTX25_MSR_PATH.is_file() and LTX25_MSR_PATH.stat().st_size > 1_000_000_000:
                        return self.send_json({"status": "ready", "model": ltx25_msr_catalog_entry()}, 200)
                    if LTX25_MSR_DOWNLOAD.get("status") == "downloading":
                        return self.send_json({"status": "downloading", "model": ltx25_msr_catalog_entry()}, 202)
                    LTX25_MSR_DOWNLOAD.update(status="downloading", error="")
                    threading.Thread(target=download_ltx25_msr_asset, daemon=True).start()
                    return self.send_json({"status": "downloading", "model": ltx25_msr_catalog_entry()}, 202)
                source = data.get("source_url", "")
                parsed = urlparse(source)
                if not model:
                    return self.send_json({"detail": "Modelo no encontrado"}, 404)
                if parsed.scheme != "https" or not parsed.netloc:
                    return self.send_json({"detail": "Solo se permiten URLs HTTPS válidas"}, 400)
                model.update(status="downloading", source_url=source, local_path=str(MODELS_DIR / model_id))
                write_json(MODEL_FILE, get_models())
                threading.Thread(target=install_background, args=(model, source), daemon=True).start()
                return self.send_json({"status": "queued", "model": model}, 202)
            if path == "/api/canvas/projects":
                name = data.get("name", "Nuevo proyecto")
                if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
                    return self.send_json({"detail": "El nombre debe tener entre 1 y 80 caracteres."}, 400)
                project = {"id": uuid.uuid4().hex, "owner": ACTIVE_USER.get(), "name": name.strip(), "created_at": now(), "nodes": [], "edges": []}
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    projects.insert(0, project)
                    write_json(CANVAS_FILE, projects)
                return self.send_json(project, 201)
            if path.startswith("/api/canvas/projects/") and path.endswith("/edges"):
                project_id = path.split("/")[-2]
                source_id, target_id = data.get("source"), data.get("target")
                if not isinstance(source_id, str) or not isinstance(target_id, str) or source_id == target_id:
                    return self.send_json({"detail": "Selecciona dos nodos distintos para conectarlos."}, 400)
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    project = next((p for p in projects if p["id"] == project_id and p.get("owner") == ACTIVE_USER.get()), None)
                    if not project:
                        return self.send_json({"detail": "Proyecto no encontrado"}, 404)
                    node_ids = {node.get("id") for node in project.get("nodes", [])}
                    if source_id not in node_ids or target_id not in node_ids:
                        return self.send_json({"detail": "Los nodos seleccionados no pertenecen al proyecto."}, 400)
                    edge = next((item for item in project.setdefault("edges", []) if item.get("source") == source_id and item.get("target") == target_id), None)
                    if edge:
                        return self.send_json(edge, 200)
                    edge = {"id": uuid.uuid4().hex, "source": source_id, "target": target_id}
                    project["edges"].append(edge)
                    write_json(CANVAS_FILE, projects)
                return self.send_json(edge, 201)
            if path.startswith("/api/canvas/projects/") and "/nodes/" in path and path.endswith("/save"):
                parts = path.split("/")
                project_id, node_id = parts[4], parts[6]
                node_data = data.get("data")
                if not isinstance(node_data, dict) or len(json.dumps(node_data, ensure_ascii=False)) > 16384:
                    return self.send_json({"detail": "Los datos del nodo no son válidos o exceden el límite."}, 400)
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    project = next((p for p in projects if p["id"] == project_id and p.get("owner") == ACTIVE_USER.get()), None)
                    if not project:
                        return self.send_json({"detail": "Proyecto no encontrado"}, 404)
                    node = next((item for item in project.get("nodes", []) if item.get("id") == node_id), None)
                    if not node:
                        return self.send_json({"detail": "Nodo no encontrado"}, 404)
                    node["data"] = node_data
                    write_json(CANVAS_FILE, projects)
                return self.send_json(node)
            if path.startswith("/api/canvas/projects/") and path.endswith("/nodes"):
                project_id = path.split("/")[-2]
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    project = next((p for p in projects if p["id"] == project_id and p.get("owner") == ACTIVE_USER.get()), None)
                    if not project:
                        return self.send_json({"detail": "Proyecto no encontrado"}, 404)
                    node_type = data.get("type", "prompt")
                    if node_type not in {"prompt", "model", "image", "video", "audio"}:
                        return self.send_json({"detail": "Tipo de nodo no válido."}, 400)
                    try:
                        x, y = float(data.get("x", 120)), float(data.get("y", 120))
                    except (TypeError, ValueError):
                        return self.send_json({"detail": "La posición del nodo debe ser numérica."}, 400)
                    if not math.isfinite(x) or not math.isfinite(y) or not 0 <= x <= 10000 or not 0 <= y <= 10000:
                        return self.send_json({"detail": "La posición del nodo debe estar entre 0 y 10000."}, 400)
                    node_data = data.get("data", {})
                    if not isinstance(node_data, dict) or len(json.dumps(node_data, ensure_ascii=False)) > 16384:
                        return self.send_json({"detail": "Los datos del nodo no son válidos o exceden el límite."}, 400)
                    node = {"id": uuid.uuid4().hex, "type": node_type, "x": x, "y": y, "data": node_data}
                    project["nodes"].append(node)
                    write_json(CANVAS_FILE, projects)
                return self.send_json(node, 201)
            return self.send_json({"detail": "Ruta no encontrada"}, 404)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return self.send_json({"detail": str(exc)}, 400)

    def file_response(self, path):
        if not path.exists() or not path.is_file():
            return self.send_json({"detail": "Archivo no encontrado"}, 404)
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        cache_policy = "public, max-age=86400" if path_is_static_asset(path) else "no-store"
        self.send_header("Cache-Control", cache_policy)
        token = getattr(self, "_refresh_session_cookie", None)
        if token:
            self.send_header("Set-Cookie", f"{SESSION_COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}")
        self.end_headers()
        self.wfile.write(body)


def path_is_static_asset(path):
    return path.parent == ROOT / "frontend" and path.name != "index.html" and path.name != "landing.html"


def run(host="127.0.0.1", port=8787):
    _load_video_ops()
    _load_omnivoice_setup()
    if OMNIVOICE_SETUP.get("status") in {"queued", "installing", "downloading"} and not omnivoice_ready():
        _set_omnivoice_setup(status="failed", progress=0, message="La instalación anterior se interrumpió. Puedes volver a iniciarla.", error="")
    with VOICE_JOB_LOCK:
        for item in read_json(VOICE_JOBS_FILE, []):
            if item.get("id"):
                VOICE_JOBS[item["id"]] = item
    for operation_id, operation in list(VIDEO_OPS.items()):
        if not operation.get("recovery_requested") and operation.get("status") in {"queued", "running"} and operation.get("clips") and operation.get("narration_audio_path"):
            threading.Thread(target=_run_short_video, args=(operation_id, operation["clips"], operation["narration_audio_path"], operation.get("duration", 90), operation.get("long_form", False)), daemon=True).start()
    if any(operation.get("recovery_requested") for operation in VIDEO_OPS.values()):
        threading.Thread(target=_run_short_recovery_queue, daemon=True).start()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"FeymanField escuchando en http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("AURORA_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("AURORA_PORT", "8787")))
    args = parser.parse_args()
    run(args.host, args.port)
