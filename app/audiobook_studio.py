"""Audiobook Studio Manager powered by VoiceStudio's audiobook engine for FeymanField.

Bridges FeymanField's Voice Library and Novel Studio with VoiceStudio's exact
audiobook pipeline (parse_audiobook_script, normalize_for_tts, synthesize_chapter,
SegmentCache, OmniVoice cached-ref synthesis at speed=1.0, ACX/Podcast loudness,
and chapterized M4B/MP3 muxing with cover art).
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from PIL import Image

VOICESTUDIO_PYTHON = Path(os.getenv("FEYMAN_VOICESTUDIO_PYTHON", ""))
VOICESTUDIO_BACKEND = Path(os.getenv("FEYMAN_VOICESTUDIO_BACKEND", ""))


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(name or "").strip())
    return cleaned.strip("._") or "audiobook"


def audiobook_catalog() -> dict[str, Any]:
    return {
        "engine_available": VOICESTUDIO_PYTHON.is_file() and VOICESTUDIO_BACKEND.is_dir(),
        "engine_name": "VoiceStudio OmniVoice Pro (Cached-Ref · speed=1.0 · SegmentCache)",
        "formats": [
            {"id": "m4b", "label": "M4B Audiolibro (Capítulos navegables + Portada · Apple Books / Audible)"},
            {"id": "mp3", "label": "MP3 Universal (Compatible con cualquier reproductor)"},
        ],
        "loudness_presets": [
            {"id": "acx", "label": "ACX / Audible (-20 LUFS · Estándar profesional de audiolibro)"},
            {"id": "podcast", "label": "Podcast (-16 LUFS · Más volumen para móvil/auto)"},
            {"id": "off", "label": "Natural (Sin compresión adicional)"},
        ],
        "bitrates": ["128k", "192k", "96k"],
        "languages": ["Spanish", "English", "Auto"],
    }


class AudiobookStudioManager:
    """Manages audiobook planning, EPUB/PDF/TXT/MD import, cover art, and VoiceStudio rendering."""

    def __init__(
        self,
        root_dir: Path,
        data_dir: Path,
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        active_gpu_fn: Callable[[], int],
    ):
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.audiobooks_dir = self.data_dir / "audiobooks"
        self.audiobooks_dir.mkdir(parents=True, exist_ok=True)
        self.covers_dir = self.audiobooks_dir / "covers"
        self.covers_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_file = self.data_dir / "audiobooks_jobs.json"
        self.worker_script = self.root_dir / "scripts" / "audiobook_voicestudio_worker.py"
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.active_gpu_fn = active_gpu_fn
        self._lock = threading.RLock()
        self._procs: dict[str, subprocess.Popen] = {}

    def _python_bin(self) -> str:
        if not VOICESTUDIO_PYTHON.is_file():
            raise RuntimeError(f"No se encontró el entorno Python de VoiceStudio en {VOICESTUDIO_PYTHON}")
        return str(VOICESTUDIO_PYTHON)

    # ---------- Persistence ----------

    def _read_all(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.jobs_file.is_file():
                return []
            try:
                data = json.loads(self.jobs_file.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def _write_all(self, items: list[dict[str, Any]]) -> None:
        with self._lock:
            tmp = self.jobs_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.jobs_file)

    def _save_job(self, job: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            items = self._read_all()
            job["updated_at"] = _now_iso()
            replaced = False
            for idx, existing in enumerate(items):
                if existing.get("id") == job.get("id"):
                    items[idx] = job
                    replaced = True
                    break
            if not replaced:
                items.insert(0, job)
            self._write_all(items[:100])
        return job

    def _update_job(self, job_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            items = self._read_all()
            for idx, item in enumerate(items):
                if item.get("id") == job_id:
                    item.update(fields)
                    item["updated_at"] = _now_iso()
                    items[idx] = item
                    self._write_all(items)
                    return item
        return None

    def list_jobs(self, owner: str) -> list[dict[str, Any]]:
        return [j for j in self._read_all() if j.get("owner") == owner]

    def get_job(self, job_id: str, owner: str) -> dict[str, Any] | None:
        for j in self._read_all():
            if j.get("id") == job_id and j.get("owner") == owner:
                return j
        return None

    def delete_job(self, job_id: str, owner: str) -> bool:
        with self._lock:
            items = self._read_all()
            kept = [j for j in items if not (j.get("id") == job_id and j.get("owner") == owner)]
            if len(kept) == len(items):
                return False
            self._write_all(kept)
            return True

    def cancel_job(self, job_id: str, owner: str) -> dict[str, Any]:
        job = self.get_job(job_id, owner)
        if not job:
            raise KeyError("Trabajo de audiolibro no encontrado.")
        proc = self._procs.get(job_id)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        return self._update_job(job_id, status="cancelled", phase="cancelled", message="Cancelado por el usuario.") or job

    def resolve_file(self, job_id: str, owner: str, filename: str) -> Path | None:
        job = self.get_job(job_id, owner)
        if not job:
            return None
        safe = Path(filename).name
        root = (self.audiobooks_dir / _safe_filename(job_id)).resolve()
        target = (root / safe).resolve()
        if not target.is_file() or root not in target.parents:
            return None
        return target

    # ---------- Plan & Import (via VoiceStudio worker) ----------

    def plan_script(self, text: str, default_voice: str = "") -> dict[str, Any]:
        raw = str(text or "").strip()
        if not raw:
            raise ValueError("Escribe o importa primero el texto del audiolibro.")
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as tf:
            tf.write(raw)
            tmp_path = Path(tf.name)
        try:
            cmd = [self._python_bin(), str(self.worker_script), "--action", "plan", "--input-file", str(tmp_path)]
            if default_voice:
                cmd += ["--default-voice", default_voice]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            last_line = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else "{}"
            data = json.loads(last_line)
            if proc.returncode != 0 or not data.get("ok"):
                raise RuntimeError(data.get("error") or proc.stderr or "No se pudo analizar el guion.")
            return data["plan"]
        finally:
            tmp_path.unlink(missing_ok=True)

    def import_document(self, filename: str, file_data_b64: str) -> dict[str, Any]:
        raw_str = str(file_data_b64 or "").strip()
        if not raw_str:
            raise ValueError("No se recibió ningún archivo para importar.")
        if "," in raw_str and raw_str.startswith("data:"):
            raw_str = raw_str.split(",", 1)[1]
        raw_bytes = base64.b64decode(raw_str)
        if len(raw_bytes) > 64 * 1024 * 1024:
            raise ValueError("El archivo supera el límite de 64 MB.")
        ext = Path(filename or "libro.txt").suffix.lower() or ".txt"
        with tempfile.NamedTemporaryFile("wb", suffix=ext, delete=False) as tf:
            tf.write(raw_bytes)
            tmp_path = Path(tf.name)
        try:
            cmd = [
                self._python_bin(),
                str(self.worker_script),
                "--action", "import",
                "--input-file", str(tmp_path),
                "--original-name", str(filename or "libro.txt"),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            last_line = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else "{}"
            data = json.loads(last_line)
            if proc.returncode != 0 or not data.get("ok"):
                raise RuntimeError(data.get("error") or proc.stderr or "No se pudo importar el documento.")
            return data
        finally:
            tmp_path.unlink(missing_ok=True)

    def save_cover(self, owner: str, image_data_url: str) -> dict[str, Any]:
        raw_str = str(image_data_url or "").strip()
        if not raw_str:
            raise ValueError("No se recibió imagen de portada.")
        if "," in raw_str and raw_str.startswith("data:"):
            raw_str = raw_str.split(",", 1)[1]
        raw_bytes = base64.b64decode(raw_str)
        img = Image.open(BytesIO(raw_bytes)).convert("RGB")
        img.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        cover_id = f"{uuid.uuid4().hex[:12]}.jpg"
        dest = self.covers_dir / cover_id
        img.save(dest, "JPEG", quality=92)
        return {"ok": True, "cover_id": cover_id}

    # ---------- Voice Resolution + Render ----------

    def _resolve_profile_dict(self, owner: str, profile: dict[str, Any] | None) -> dict[str, Any]:
        if not profile:
            return {"ref_audio": None, "ref_text": None, "instruct": None}
        vtype = str(profile.get("voice_type") or "clone")
        if vtype == "design":
            return {
                "ref_audio": None,
                "ref_text": None,
                "instruct": str(profile.get("design_prompt") or "warm clear Spanish audiobook narrator"),
            }
        ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile.get("reference_id") or "")
        return {
            "ref_audio": str(ref_path) if ref_path and ref_path.is_file() else None,
            "ref_text": str(profile.get("reference_text") or "").strip() or None,
            "instruct": None,
        }

    def start_render(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ValueError("El guion del audiolibro está vacío.")
        title = str(payload.get("title") or "Audiolibro FeymanField").strip()[:140]
        author = str(payload.get("author") or owner or "Autor").strip()[:100]
        narrator = str(payload.get("narrator") or "").strip()[:100]
        fmt = "mp3" if str(payload.get("format") or "m4b").lower() == "mp3" else "m4b"
        bitrate = str(payload.get("bitrate") or "128k")
        loudness = str(payload.get("loudness") or "acx").lower()
        language = str(payload.get("language") or "Spanish")

        profiles = self.voice_profiles_fn(owner)
        by_id = {p.get("id"): p for p in profiles if p.get("id")}
        default_vid = str(payload.get("default_voice_id") or "").strip()
        default_prof = by_id.get(default_vid) or (profiles[0] if profiles else None)
        if not narrator and default_prof:
            narrator = str(default_prof.get("name") or "")

        voices_resolved: dict[str, dict[str, Any]] = {
            "__default__": self._resolve_profile_dict(owner, default_prof)
        }
        voice_map = payload.get("voice_map") if isinstance(payload.get("voice_map"), dict) else {}
        for char_name, prof_id in voice_map.items():
            prof = by_id.get(str(prof_id))
            if prof:
                voices_resolved[str(char_name)] = self._resolve_profile_dict(owner, prof)

        cover_path = None
        cover_id = Path(str(payload.get("cover_id") or "")).name
        if cover_id and (self.covers_dir / cover_id).is_file():
            cover_path = str(self.covers_dir / cover_id)

        job_id = f"ab_{uuid.uuid4().hex[:10]}"
        job_dir = self.audiobooks_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        out_name = f"{_safe_filename(title)}.{fmt}"
        out_path = job_dir / out_name

        worker_cfg = {
            "text": text,
            "work_dir": str(job_dir / "work"),
            "output_path": str(out_path),
            "format": fmt,
            "bitrate": bitrate,
            "loudness": loudness,
            "language": language,
            "default_voice": "__default__",
            "voices": voices_resolved,
            "cover_path": cover_path,
            "line_gap_ms": int(payload.get("line_gap_ms", 180)),
            "paragraph_gap_ms": int(payload.get("paragraph_gap_ms", 350)),
            "trim_edges": bool(payload.get("trim_edges", True)),
            "num_step": int(payload.get("num_step") or 32),
            "guidance_scale": float(payload.get("guidance_scale") or 2.0),
            "postprocess_output": True,
            "metadata": {
                "title": title,
                "author": author,
                "narrator": narrator,
                "year": time.strftime("%Y"),
                "genre": "Audiobook",
            },
        }
        cfg_file = job_dir / "render_config.json"
        cfg_file.write_text(json.dumps(worker_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        job = {
            "id": job_id,
            "owner": owner,
            "title": title,
            "author": author,
            "narrator": narrator or "Voz por defecto",
            "format": fmt,
            "loudness": loudness,
            "language": language,
            "status": "running",
            "phase": "starting",
            "progress": 2,
            "message": "Iniciando motor VoiceStudio OmniVoice Pro…",
            "output_file": "",
            "duration_seconds": 0,
            "chapters": 0,
            "error": "",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        self._save_job(job)

        gpu_id = int(self.active_gpu_fn())
        t = threading.Thread(
            target=self._render_worker_thread,
            args=(job_id, cfg_file, out_name, gpu_id),
            daemon=True,
        )
        t.start()
        return job

    def _render_worker_thread(self, job_id: str, cfg_file: Path, out_name: str, gpu_id: int) -> None:
        env = os.environ.copy()
        env.update({"CUDA_VISIBLE_DEVICES": str(gpu_id), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})
        cmd = [self._python_bin(), str(self.worker_script), "--action", "render", "--config-file", str(cfg_file)]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
            self._procs[job_id] = proc
            done_payload = None
            err_msg = ""
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                etype = ev.get("event")
                if etype == "progress":
                    self._update_job(
                        job_id,
                        phase=ev.get("phase") or "synthesizing",
                        progress=int(ev.get("progress") or 10),
                        chapters=int(ev.get("total_chapters") or 0),
                        message=str(ev.get("message") or ""),
                    )
                elif etype == "done":
                    done_payload = ev
                elif etype == "error":
                    err_msg = str(ev.get("error") or "Error en renderizado")
            rc = proc.wait()
            stderr_tail = (proc.stderr.read() if proc.stderr else "").strip().splitlines()[-4:]
            cur = self._read_all()
            my_job = next((j for j in cur if j.get("id") == job_id), None)
            if my_job and my_job.get("status") == "cancelled":
                return
            if rc == 0 and done_payload and done_payload.get("ok"):
                dur = float(done_payload.get("duration_seconds") or 0)
                self._update_job(
                    job_id,
                    status="completed",
                    phase="completed",
                    progress=100,
                    output_file=out_name,
                    duration_seconds=dur,
                    chapters=int(done_payload.get("chapters") or 1),
                    message=f"¡Audiolibro listo! ({int(dur // 60)}m {int(dur % 60):02d}s · {out_name})",
                )
            else:
                self._update_job(
                    job_id,
                    status="failed",
                    phase="failed",
                    error=err_msg or " | ".join(stderr_tail) or f"Worker terminó con código {rc}",
                    message=f"Error: {err_msg or ' | '.join(stderr_tail) or 'Fallo al renderizar'}",
                )
        except Exception as exc:
            self._update_job(job_id, status="failed", phase="failed", error=str(exc), message=f"Error: {exc}")
        finally:
            self._procs.pop(job_id, None)
