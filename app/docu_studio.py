from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_slug(text: str, fallback: str = "documental") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text or "").strip().lower()).strip("_")
    return (cleaned[:48] or fallback)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(text[start:end + 1])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    hdrs = {"User-Agent": "FeymanField-DocuStudio/1.0 (+https://feymanfield.local)"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _download_file(url: str, dest: Path, headers: dict[str, str] | None = None, timeout: int = 90) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    hdrs = {"User-Agent": "FeymanField-DocuStudio/1.0 (+https://feymanfield.local)"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    if not tmp.is_file() or tmp.stat().st_size < 4096:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("El archivo descargado está vacío o corrupto.")
    os.replace(tmp, dest)
    return dest


def _format_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    rem = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


class DocuStudioManager:
    """Orquestador de documentales largos con búsqueda de clips en internet, imágenes IA, OmniVoice y Timeline interactivo."""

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
        register_output_fn: Callable[[Path, str | None], None] | None = None,
        record_history_fn: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.docs_dir = self.data_dir / "documentaries"
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        self.config_file = self.data_dir / "docu_config.json"
        self.engine_url_fn = engine_url_fn
        self.engine_request_fn = engine_request_fn
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.register_output_fn = register_output_fn
        self.record_history_fn = record_history_fn
        self._lock = threading.RLock()
        self._cancel_flags: dict[str, threading.Event] = {}

    # ── Binarios y configuración ─────────────────────────────────────────────

    def _ffmpeg_bin(self) -> str:
        wrappers = self.engine_app_dir / "ffmpeg_wrappers"
        cand = wrappers / "ffmpeg"
        if cand.is_file():
            return str(cand)
        return shutil.which("ffmpeg") or "ffmpeg"

    def _ffprobe_bin(self) -> str:
        wrappers = self.engine_app_dir / "ffmpeg_wrappers"
        cand = wrappers / "ffprobe"
        if cand.is_file():
            return str(cand)
        return shutil.which("ffprobe") or "ffprobe"

    def _ytdlp_bin(self) -> str | None:
        local = self.root_dir / "vendor" / "bin" / "yt-dlp"
        if local.is_file():
            return str(local)
        return shutil.which("yt-dlp")

    def _probe_duration(self, path: Path) -> float:
        if not path.is_file():
            return 0.0
        try:
            proc = subprocess.run(
                [
                    self._ffprobe_bin(), "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                capture_output=True, text=True, timeout=20,
            )
            val = float((proc.stdout or "").strip() or 0.0)
            return val if val > 0 else 0.0
        except Exception:
            return 0.0

    def get_config(self) -> dict[str, Any]:
        cfg = {"pexels_api_key": "", "pixabay_api_key": ""}
        if self.config_file.is_file():
            try:
                loaded = json.loads(self.config_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:
                pass
        return cfg

    def save_config(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cfg = self.get_config()
            for key in ("pexels_api_key", "pixabay_api_key"):
                if key in data:
                    cfg[key] = str(data.get(key) or "").strip()
            self.config_file.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            return {
                "has_pexels": bool(cfg.get("pexels_api_key")),
                "has_pixabay": bool(cfg.get("pixabay_api_key")),
                "has_ytdlp": bool(self._ytdlp_bin()),
            }

    def public_config(self) -> dict[str, Any]:
        cfg = self.get_config()
        return {
            "has_pexels": bool(cfg.get("pexels_api_key")),
            "has_pixabay": bool(cfg.get("pixabay_api_key")),
            "has_ytdlp": bool(self._ytdlp_bin()),
        }

    # ── Persistencia de proyectos ────────────────────────────────────────────

    def _project_dir(self, doc_id: str) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{6,64}", str(doc_id or "")):
            raise ValueError("Identificador de documental no válido.")
        return self.docs_dir / doc_id

    def _project_file(self, doc_id: str) -> Path:
        return self._project_dir(doc_id) / "project.json"

    def _read_project(self, doc_id: str) -> dict[str, Any] | None:
        pf = self._project_file(doc_id)
        if not pf.is_file():
            return None
        try:
            return json.loads(pf.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_project(self, doc_id: str, project: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            pdir = self._project_dir(doc_id)
            pdir.mkdir(parents=True, exist_ok=True)
            project["updated_at"] = _now_iso()
            tmp = pdir / "project.json.tmp"
            tmp.write_text(json.dumps(project, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, pdir / "project.json")
            return project

    def _update_project(self, doc_id: str, **updates: Any) -> dict[str, Any] | None:
        with self._lock:
            proj = self._read_project(doc_id)
            if not proj:
                return None
            proj.update(updates)
            return self._write_project(doc_id, proj)

    def _update_scene(self, doc_id: str, scene_id: str, **updates: Any) -> dict[str, Any] | None:
        with self._lock:
            proj = self._read_project(doc_id)
            if not proj:
                return None
            for sc in proj.get("scenes") or []:
                if sc.get("id") == scene_id:
                    sc.update(updates)
                    break
            return self._write_project(doc_id, proj)

    def list_projects(self, owner: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for pdir in self.docs_dir.iterdir():
            if not pdir.is_dir():
                continue
            pf = pdir / "project.json"
            if not pf.is_file():
                continue
            try:
                proj = json.loads(pf.read_text(encoding="utf-8"))
                if proj.get("owner") != owner:
                    continue
                scenes = proj.get("scenes") or []
                total_dur = sum(float(s.get("duration_sec") or 0.0) for s in scenes)
                items.append({
                    "id": proj.get("id"),
                    "title": proj.get("title"),
                    "topic": proj.get("topic"),
                    "status": proj.get("status"),
                    "progress": proj.get("progress", 0),
                    "message": proj.get("message", ""),
                    "scene_count": len(scenes),
                    "total_duration_sec": round(total_dur, 1),
                    "output_url": proj.get("output_url"),
                    "created_at": proj.get("created_at"),
                    "updated_at": proj.get("updated_at"),
                })
            except Exception:
                continue
        items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
        return items

    def get_project(self, doc_id: str, owner: str) -> dict[str, Any] | None:
        proj = self._read_project(doc_id)
        if not proj or proj.get("owner") != owner:
            return None
        return proj

    def delete_project(self, doc_id: str, owner: str) -> bool:
        proj = self.get_project(doc_id, owner)
        if not proj:
            return False
        ev = self._cancel_flags.get(doc_id)
        if ev:
            ev.set()
        shutil.rmtree(self._project_dir(doc_id), ignore_errors=True)
        return True

    def cancel_project(self, doc_id: str, owner: str) -> dict[str, Any] | None:
        proj = self.get_project(doc_id, owner)
        if not proj:
            return None
        ev = self._cancel_flags.get(doc_id)
        if ev:
            ev.set()
        return self._update_project(doc_id, status="ready_for_review", message="Proceso detenido por el usuario.")

    def resolve_media_file(self, doc_id: str, owner: str, rel_path: str) -> Path | None:
        proj = self.get_project(doc_id, owner)
        if not proj:
            return None
        pdir = self._project_dir(doc_id).resolve()
        candidate = (pdir / rel_path).resolve()
        if not candidate.is_relative_to(pdir) or not candidate.is_file():
            return None
        return candidate

    # ── OpenAI / LLM ─────────────────────────────────────────────────────────

    def _resolve_openai_key(self) -> tuple[str, str, str]:
        try:
            from app.llm_planners import _resolve_openai_key as resolve_planner_key
        except ImportError:
            from llm_planners import _resolve_openai_key as resolve_planner_key
        return resolve_planner_key(self.engine_app_dir)

    def _call_openai_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 16000) -> dict[str, Any] | None:
        try:
            from app.llm_planners import _chat_completion
        except ImportError:
            from llm_planners import _chat_completion
        api_key, base_url, default_model = self._resolve_openai_key()
        if not api_key:
            return None
        candidate_models = [m for m in (default_model, "gpt-4.1", "gpt-4o-mini") if m]
        # Avoid duplicates while preserving order
        seen: set[str] = set()
        models = [m for m in candidate_models if not (m in seen or seen.add(m))]
        for model in models:
            try:
                content = _chat_completion(
                    [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    model=model,
                    engine_app_dir=self.engine_app_dir,
                    temperature=0.72,
                    max_tokens=max_tokens,
                    timeout=180,
                    json_mode=True,
                )
                parsed = _extract_json_object(content)
                if parsed:
                    return parsed
            except Exception as exc:
                print(f"[docu_studio] LLM error ({model} @ {base_url}): {exc}", flush=True)
                continue
        return None

    def _plan_documentary_script(
        self,
        *,
        topic: str,
        target_minutes: int,
        style: str,
        language: str,
        video_percent: int,
    ) -> tuple[str, list[dict[str, Any]]]:
        target_minutes = max(3, min(60, int(target_minutes or 15)))
        # ~9.5 s promedio por escena => ~6 escenas/minuto (acotado para mantener JSON manejable)
        target_scenes = max(8, min(140, int(round(target_minutes * 5.5))))
        words_per_scene = 26  # ~9-11 s en voz natural OmniVoice
        num_chapters = max(2, min(10, int(round(target_minutes / 3.5))))
        system_prompt = (
            "Eres un guionista y director de documentales cinematográficos estilo YouTube/Netflix. "
            "Responde exclusivamente en JSON válido con la estructura: "
            '{"title": "...", "chapters": [{"title": "...", "scenes": [{"narration": "...", "visual_type": "video"|"image", "search_query": "...", "image_prompt": "...", "ken_burns": "zoom_in"|"zoom_out"|"pan_left"|"pan_right"}]}]}. '
            "Reglas estrictas:\n"
            f"- Idioma de title, chapter.title y narration: {'español' if language == 'es' else 'inglés'}.\n"
            "- search_query SIEMPRE en inglés conciso (3 a 6 palabras concretas para buscar video stock o archivo real).\n"
            "- image_prompt SIEMPRE en inglés cinematográfico descriptivo (16:9, sin texto ni marcas de agua).\n"
            f"- Aproximadamente {video_percent}% de escenas con visual_type='video' y {100 - video_percent}% con visual_type='image'.\n"
            f"- Cada narration debe tener entre 20 y 34 palabras fluidas y documentales (sin etiquetas ni acotaciones).\n"
            "- Usa 'image' para reconstrucciones históricas, diagramas, escenas épicas imposibles de grabar; usa 'video' para acción real, naturaleza, tecnología, lugares o material de archivo."
        )
        user_prompt = (
            f"Tema del documental: {topic}\n"
            f"Estilo / enfoque: {style}\n"
            f"Duración objetivo: {target_minutes} minutos (~{target_scenes} escenas en {num_chapters} capítulos, ~{words_per_scene} palabras por escena).\n"
            "Genera el guion completo con ritmo narrativo atractivo, datos reales y continuidad."
        )
        parsed = self._call_openai_json(system_prompt, user_prompt, max_tokens=16000)
        scenes: list[dict[str, Any]] = []
        title = topic[:80]
        if parsed and isinstance(parsed.get("chapters"), list):
            title = str(parsed.get("title") or title).strip()
            idx = 0
            for ch_idx, ch in enumerate(parsed["chapters"]):
                if not isinstance(ch, dict):
                    continue
                ch_title = str(ch.get("title") or f"Capítulo {ch_idx + 1}").strip()
                for sc in ch.get("scenes") or []:
                    if not isinstance(sc, dict):
                        continue
                    narr = str(sc.get("narration") or "").strip()
                    if not narr:
                        continue
                    vtype = "image" if str(sc.get("visual_type") or "").lower() == "image" else "video"
                    kb = str(sc.get("ken_burns") or "zoom_in")
                    if kb not in {"zoom_in", "zoom_out", "pan_left", "pan_right", "static"}:
                        kb = "zoom_in"
                    idx += 1
                    scenes.append({
                        "id": f"sc_{idx:03d}_{uuid.uuid4().hex[:6]}",
                        "index": idx - 1,
                        "chapter_index": ch_idx,
                        "chapter_title": ch_title,
                        "narration": narr,
                        "visual_type": vtype,
                        "search_query": str(sc.get("search_query") or topic).strip(),
                        "image_prompt": str(sc.get("image_prompt") or f"Cinematic documentary still of {topic}, dramatic lighting, 8k").strip(),
                        "ken_burns": kb,
                        "duration_sec": 9.0,
                        "audio_rel": "",
                        "audio_url": "",
                        "media_rel": "",
                        "media_url": "",
                        "media_source": "",
                        "media_meta": {},
                        "candidates": [],
                        "status": "pending",
                        "error": "",
                    })
        if len(scenes) < max(12, int(target_scenes * 0.65)) and target_scenes > 20:
            # Expandir capítulo por capítulo para alcanzar la duración objetivo real
            outline_prompt = (
                f"Tema del documental: {topic}\nEstilo: {style}\n"
                f"Crea una estructura de {num_chapters} capítulos para un documental de {target_minutes} minutos. "
                'Responde SOLO JSON: {"title": "...", "chapters": [{"title": "...", "focus": "..."}]}'
            )
            outline = self._call_openai_json(
                f"Eres director de documentales. Responde en JSON válido en {'español' if language == 'es' else 'inglés'}.",
                outline_prompt,
                max_tokens=2000,
            )
            if outline and isinstance(outline.get("chapters"), list) and outline["chapters"]:
                title = str(outline.get("title") or title).strip()
                ch_list = [c for c in outline["chapters"] if isinstance(c, dict)][:num_chapters]
                per_ch = max(6, min(22, int(round(target_scenes / max(1, len(ch_list))))))
                expanded_scenes: list[dict[str, Any]] = []
                idx = 0
                for ch_idx, ch in enumerate(ch_list):
                    ch_title = str(ch.get("title") or f"Capítulo {ch_idx + 1}").strip()
                    ch_focus = str(ch.get("focus") or ch_title).strip()
                    ch_user_prompt = (
                        f"Documental: {title} ({topic})\n"
                        f"Capítulo {ch_idx + 1}/{len(ch_list)}: {ch_title}\n"
                        f"Enfoque del capítulo: {ch_focus}\n"
                        f"Genera EXACTAMENTE {per_ch} escenas detalladas para este capítulo (~{words_per_scene} palabras por escena).\n"
                        'Responde SOLO JSON: {"scenes": [{"narration": "...", "visual_type": "video"|"image", "search_query": "...", "image_prompt": "...", "ken_burns": "zoom_in"|"zoom_out"|"pan_left"|"pan_right"}]}'
                    )
                    ch_parsed = self._call_openai_json(system_prompt, ch_user_prompt, max_tokens=8000)
                    for sc in (ch_parsed or {}).get("scenes") or []:
                        if not isinstance(sc, dict):
                            continue
                        narr = str(sc.get("narration") or "").strip()
                        if not narr:
                            continue
                        vtype = "image" if str(sc.get("visual_type") or "").lower() == "image" else "video"
                        kb = str(sc.get("ken_burns") or "zoom_in")
                        if kb not in {"zoom_in", "zoom_out", "pan_left", "pan_right", "static"}:
                            kb = "zoom_in"
                        idx += 1
                        expanded_scenes.append({
                            "id": f"sc_{idx:03d}_{uuid.uuid4().hex[:6]}",
                            "index": idx - 1,
                            "chapter_index": ch_idx,
                            "chapter_title": ch_title,
                            "narration": narr,
                            "visual_type": vtype,
                            "search_query": str(sc.get("search_query") or topic).strip(),
                            "image_prompt": str(sc.get("image_prompt") or f"Cinematic documentary still of {topic}, dramatic lighting, 8k").strip(),
                            "ken_burns": kb,
                            "duration_sec": 9.0,
                            "audio_rel": "",
                            "audio_url": "",
                            "media_rel": "",
                            "media_url": "",
                            "media_source": "",
                            "media_meta": {},
                            "candidates": [],
                            "status": "pending",
                            "error": "",
                        })
                if len(expanded_scenes) > len(scenes):
                    scenes = expanded_scenes

        if not scenes:
            # Fallback mínimo si no hay API key
            scenes = [
                {
                    "id": f"sc_001_{uuid.uuid4().hex[:6]}",
                    "index": 0,
                    "chapter_index": 0,
                    "chapter_title": "Introducción",
                    "narration": f"Hoy exploramos en profundidad la historia, evolución y secretos detrás de {topic}.",
                    "visual_type": "video" if video_percent >= 50 else "image",
                    "search_query": topic,
                    "image_prompt": f"Cinematic documentary opening shot about {topic}, atmospheric lighting, 16:9",
                    "ken_burns": "zoom_in",
                    "duration_sec": 8.0,
                    "audio_rel": "",
                    "audio_url": "",
                    "media_rel": "",
                    "media_url": "",
                    "media_source": "",
                    "media_meta": {},
                    "candidates": [],
                    "status": "pending",
                    "error": "",
                }
            ]
        return title, scenes

    # ── OmniVoice (siempre speed = 1.0) ──────────────────────────────────────

    def _synthesize_scene_audio(self, doc_id: str, owner: str, scene: dict[str, Any], voice_id: str, language: str) -> tuple[str, float]:
        pdir = self._project_dir(doc_id)
        audio_dir = pdir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        out_wav = audio_dir / f"{scene['id']}.wav"
        txt_file = audio_dir / f"{scene['id']}.txt"
        text = str(scene.get("narration") or "").strip()
        if not text:
            raise RuntimeError("La narración de la escena está vacía.")
        txt_file.write_text(text, encoding="utf-8")

        profiles = self.voice_profiles_fn(owner)
        profile = next((p for p in profiles if p.get("id") == voice_id), None)
        if not profile and profiles:
            profile = profiles[0]
        if not profile:
            profile = {
                "kind": "design",
                "instruction": "male, middle-aged, low pitch",
                "seed": 42,
            }

        omni_py = str(self.omnivoice_runtime_dir / ".venv" / "bin" / "python")
        if not Path(omni_py).is_file():
            omni_py = str(self.root_dir / "vendor" / "python" / "cpython-3.10.20-linux-x86_64-gnu" / "bin" / "python3.10")

        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.omnivoice_runtime_dir)
        lang = "es" if str(language or "es").startswith("es") else "en"

        if profile.get("kind") == "design":
            inst_file = audio_dir / f"{scene['id']}.inst.txt"
            inst_file.write_text(str(profile.get("instruction") or ""), encoding="utf-8")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--instruction-file", str(inst_file),
                "--text-file", str(txt_file),
                "--language", lang,
                "--seed", str(int(profile.get("seed") or 42)),
                "--output", str(out_wav),
            ]
        else:
            ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile.get("reference_id") or "")
            if not ref_path or not ref_path.is_file():
                raise RuntimeError("No se encontró el archivo de referencia de voz.")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--reference", str(ref_path),
                "--reference-text", str(profile.get("reference_text") or ""),
                "--text-file", str(txt_file),
                "--language", lang,
                "--output", str(out_wav),
            ]

        last_err = ""
        for _ in range(3):
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=240, env=env)
            if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 4096:
                dur = self._probe_duration(out_wav) or max(4.0, len(text.split()) / 2.8)
                rel = f"audio/{out_wav.name}"
                return rel, round(dur, 2)
            last_err = (proc.stderr or proc.stdout or "error OmniVoice").strip()[-300:]
            time.sleep(2.0)
        raise RuntimeError(f"OmniVoice falló: {last_err}")

    # ── Búsqueda de videos en internet ───────────────────────────────────────

    def _search_pexels(self, query: str, api_key: str, limit: int = 4) -> list[dict[str, Any]]:
        if not api_key:
            return []
        url = f"https://api.pexels.com/videos/search?query={urllib.parse.quote(query)}&per_page={limit}&orientation=landscape"
        data = _http_get_json(url, headers={"Authorization": api_key}, timeout=15)
        out = []
        for v in data.get("videos") or []:
            files = [f for f in (v.get("video_files") or []) if f.get("link") and (f.get("file_type") or "").startswith("video/")]
            if not files:
                continue
            files.sort(key=lambda f: abs((int(f.get("height") or 0)) - 1080))
            best = files[0]
            out.append({
                "id": f"pexels:{v.get('id')}",
                "source": "pexels",
                "title": f"Pexels #{v.get('id')} ({query})",
                "duration": float(v.get("duration") or 10),
                "thumb": v.get("image") or "",
                "download_url": best["link"],
                "page_url": v.get("url") or "",
            })
        return out

    def _search_pixabay(self, query: str, api_key: str, limit: int = 4) -> list[dict[str, Any]]:
        if not api_key:
            return []
        url = f"https://pixabay.com/api/videos/?key={urllib.parse.quote(api_key)}&q={urllib.parse.quote(query)}&per_page={limit}"
        data = _http_get_json(url, timeout=15)
        out = []
        for hit in data.get("hits") or []:
            vids = hit.get("videos") or {}
            best = vids.get("large") or vids.get("medium") or vids.get("small") or {}
            if not best.get("url"):
                continue
            out.append({
                "id": f"pixabay:{hit.get('id')}",
                "source": "pixabay",
                "title": str(hit.get("tags") or f"Pixabay #{hit.get('id')}")[:70],
                "duration": float(hit.get("duration") or 10),
                "thumb": best.get("thumbnail") or (vids.get("tiny") or {}).get("thumbnail") or (f"https://i.vimeocdn.com/video/{hit.get('picture_id')}_295x166.jpg" if hit.get("picture_id") else ""),
                "download_url": best["url"],
                "page_url": hit.get("pageURL") or "",
            })
        return out

    def _search_archive(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        q = urllib.parse.quote(f"({query}) AND mediatype:(movies)")
        url = f"https://archive.org/advancedsearch.php?q={q}&fl[]=identifier,title&rows={limit}&output=json"
        data = _http_get_json(url, timeout=15)
        docs = ((data.get("response") or {}).get("docs") or [])
        out = []
        for doc in docs:
            ident = doc.get("identifier")
            if not ident:
                continue
            try:
                meta = _http_get_json(f"https://archive.org/metadata/{urllib.parse.quote(ident)}", timeout=12)
                files = meta.get("files") or []
                mp4s = [f for f in files if str(f.get("name") or "").lower().endswith(".mp4") and int(f.get("size") or 0) < 250_000_000]
                if not mp4s:
                    continue
                mp4 = mp4s[0]
                fname = urllib.parse.quote(str(mp4["name"]))
                out.append({
                    "id": f"archive:{ident}",
                    "source": "archive",
                    "title": str(doc.get("title") or ident)[:70],
                    "duration": float(mp4.get("length") or 30),
                    "thumb": f"https://archive.org/services/img/{urllib.parse.quote(ident)}",
                    "download_url": f"https://archive.org/download/{urllib.parse.quote(ident)}/{fname}",
                    "page_url": f"https://archive.org/details/{urllib.parse.quote(ident)}",
                })
            except Exception:
                continue
        return out

    def _search_wikimedia(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        url = (
            "https://commons.wikimedia.org/w/api.php?action=query&format=json"
            f"&generator=search&gsrnamespace=6&gsrsearch={urllib.parse.quote(query + ' filetype:video')}&gsrlimit={limit}"
            "&prop=imageinfo&iiprop=url|mime|size"
        )
        data = _http_get_json(url, timeout=15)
        pages = ((data.get("query") or {}).get("pages") or {}).values()
        out = []
        for p in pages:
            ii = (p.get("imageinfo") or [{}])[0]
            vurl = ii.get("url") or ""
            mime = str(ii.get("mime") or "")
            if not vurl or not mime.startswith("video/"):
                continue
            out.append({
                "id": f"wikimedia:{p.get('pageid')}",
                "source": "wikimedia",
                "title": str(p.get("title") or "").replace("File:", "")[:70],
                "duration": 20.0,
                "thumb": "",
                "download_url": vurl,
                "page_url": ii.get("descriptionurl") or vurl,
            })
        return out

    def _pick_ytdlp_segment(self, info: dict[str, Any], wanted_sec: float, query: str) -> tuple[float, float]:
        dur = float(info.get("duration") or 60.0)
        wanted = max(5.0, min(25.0, wanted_sec))
        if dur <= wanted + 4.0:
            return 0.0, max(wanted, dur)
        # 1. Buscar en capítulos
        q_words = [w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", query)]
        for ch in info.get("chapters") or []:
            ctitle = str(ch.get("title") or "").lower()
            if any(w in ctitle for w in q_words):
                s = float(ch.get("start_time") or 0.0)
                return max(0.0, s), min(dur, s + wanted)
        # 2. Heatmap (zona más vista)
        heatmap = info.get("heatmap") or []
        if heatmap:
            best = max(heatmap, key=lambda h: float(h.get("value") or 0.0))
            s = max(0.0, min(dur - wanted, float(best.get("start_time") or 0.0)))
            return s, min(dur, s + wanted)
        # 3. Zona segura (22%..75%) para saltar intros/outros
        s = min(max(5.0, dur * 0.25), max(0.0, dur - wanted - 3.0))
        return round(s, 1), round(min(dur, s + wanted), 1)

    def _search_ytdlp(self, query: str, wanted_sec: float, limit: int = 3) -> list[dict[str, Any]]:
        ytdlp = self._ytdlp_bin()
        if not ytdlp:
            return []
        try:
            proc = subprocess.run(
                [
                    ytdlp, f"ytsearch{limit}:{query}",
                    "--dump-json", "--no-playlist", "--skip-download",
                    "--match-filter", "duration > 15 & duration < 900",
                ],
                capture_output=True, text=True, timeout=30,
            )
            out = []
            for line in (proc.stdout or "").splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    info = json.loads(line)
                except Exception:
                    continue
                vid = info.get("id")
                webpage = info.get("webpage_url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
                if not webpage:
                    continue
                start_s, end_s = self._pick_ytdlp_segment(info, wanted_sec, query)
                out.append({
                    "id": f"ytdlp:{vid}",
                    "source": "ytdlp",
                    "title": str(info.get("title") or query)[:70],
                    "duration": float(info.get("duration") or 60),
                    "thumb": info.get("thumbnail") or "",
                    "download_url": webpage,
                    "page_url": webpage,
                    "start_sec": start_s,
                    "end_sec": end_s,
                })
            return out
        except Exception:
            return []

    def _filter_candidates_with_vision(
        self,
        topic: str,
        scene: dict[str, Any],
        candidates: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Filtra miniaturas candidatas con Gemini Vision para descartar clips sin relación al tema."""
        if not candidates:
            return candidates
        api_key, _, default_model = self._resolve_openai_key()
        if not api_key:
            return candidates

        import base64
        try:
            from app.llm_planners import _chat_completion
        except ImportError:
            from llm_planners import _chat_completion

        indexed_thumbs: list[tuple[int, dict[str, Any], str, str]] = []
        for idx, cand in enumerate(candidates[:6]):
            thumb_url = str(cand.get("thumb") or "").strip()
            if not thumb_url.startswith("http"):
                continue
            try:
                req = urllib.request.Request(thumb_url, headers={"User-Agent": "FeymanField/1.0"})
                with urllib.request.urlopen(req, timeout=6) as resp:
                    raw = resp.read(600_000)
                    ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
                if not raw or not ctype.startswith("image/"):
                    continue
                b64 = base64.b64encode(raw).decode("ascii")
                indexed_thumbs.append((idx, cand, ctype, b64))
            except Exception:
                continue

        if not indexed_thumbs:
            return candidates

        desc_lines = [
            f"[{i}] fuente={c.get('source')} título={str(c.get('title') or '')[:80]}"
            for i, c, _, _ in indexed_thumbs
        ]
        user_content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"Tema del documental: {topic}\n"
                    f"Narración de esta escena: {str(scene.get('narration') or '')[:220]}\n"
                    f"Búsqueda usada: {scene.get('search_query') or ''}\n\n"
                    "Candidatos (en el mismo orden que las imágenes adjuntas):\n"
                    + "\n".join(desc_lines)
                    + "\n\nDevuelve SOLO JSON válido: {\"valid_indices\": [lista de índices originales entre corchetes que SÍ son visualmente relevantes al tema/escena]}. "
                    "Descarta imágenes genéricas sin relación (basureros, tazas de café, oficinas modernas, paisajes aleatorios). "
                    "Si ninguna tiene relación clara, devuelve {\"valid_indices\": []}."
                ),
            }
        ]
        for _, _, ctype, b64 in indexed_thumbs:
            user_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{ctype};base64,{b64}"},
            })

        try:
            raw_resp = _chat_completion(
                [
                    {"role": "system", "content": "Eres un supervisor visual estricto para documentales. Responde solo JSON."},
                    {"role": "user", "content": user_content},
                ],
                model=default_model or "gemini-3.5-flash-lite",
                engine_app_dir=self.engine_app_dir,
                temperature=0.1,
                max_tokens=300,
                timeout=30,
                json_mode=True,
            )
            parsed = _extract_json_object(raw_resp)
            if parsed is None or "valid_indices" not in parsed:
                return candidates
            valid_set = {int(x) for x in (parsed.get("valid_indices") or []) if str(x).isdigit()}
            filtered = [c for idx, c in enumerate(candidates) if idx in valid_set]
            print(f"[docu_studio] Vision filter: {len(filtered)}/{len(candidates)} válidos para '{scene.get('search_query')}'", flush=True)
            return filtered
        except Exception as exc:
            print(f"[docu_studio] Vision filter omitido por error: {exc}", flush=True)
            return candidates

    def search_video_candidates(self, query: str, wanted_sec: float = 9.0, sources: list[str] | None = None) -> list[dict[str, Any]]:
        cfg = self.get_config()
        allowed = set(sources or ["ytdlp", "wikimedia", "archive", "pixabay", "pexels"])
        results: list[dict[str, Any]] = []
        # Orden prioritario para documentales reales: YouTube -> Wikimedia -> Archive -> Pixabay/Pexels
        if "ytdlp" in allowed:
            try:
                results.extend(self._search_ytdlp(query, wanted_sec, limit=3))
            except Exception:
                pass
        if "wikimedia" in allowed and len(results) < 5:
            try:
                results.extend(self._search_wikimedia(query, limit=3))
            except Exception:
                pass
        if "archive" in allowed and len(results) < 6:
            try:
                results.extend(self._search_archive(query, limit=3))
            except Exception:
                pass
        if "pixabay" in allowed and cfg.get("pixabay_api_key") and len(results) < 4:
            try:
                results.extend(self._search_pixabay(query, cfg["pixabay_api_key"], limit=3))
            except Exception:
                pass
        if "pexels" in allowed and cfg.get("pexels_api_key") and len(results) < 4:
            try:
                results.extend(self._search_pexels(query, cfg["pexels_api_key"], limit=3))
            except Exception:
                pass
        return results[:8]

    def _acquire_video_candidate(self, doc_id: str, scene_id: str, candidate: dict[str, Any], target_dur: float) -> Path:
        pdir = self._project_dir(doc_id)
        media_dir = pdir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        raw_out = media_dir / f"{scene_id}_raw.mp4"
        if candidate.get("source") == "ytdlp":
            ytdlp = self._ytdlp_bin()
            if not ytdlp:
                raise RuntimeError("yt-dlp no está disponible.")
            start_s = float(candidate.get("start_sec") or 0.0)
            end_s = float(candidate.get("end_sec") or (start_s + max(5.0, target_dur + 1.0)))
            if end_s <= start_s:
                end_s = start_s + max(6.0, target_dur + 1.0)
            section = f"*{start_s:.1f}-{end_s:.1f}"
            tmpl = str(media_dir / f"{scene_id}_yt.%(ext)s")
            for p in media_dir.glob(f"{scene_id}_yt.*"):
                p.unlink(missing_ok=True)
            proc = subprocess.run(
                [
                    ytdlp,
                    "--download-sections", section,
                    "--force-keyframes-at-cuts",
                    "--ffmpeg-location", str(Path(self._ffmpeg_bin()).parent),
                    "-f", "bv*[height<=1080][ext=mp4]/b[height<=1080][ext=mp4]/bv*[height<=1080]/b",
                    "--no-playlist",
                    "-o", tmpl,
                    str(candidate["download_url"]),
                ],
                capture_output=True, text=True, timeout=120,
            )
            dl_files = list(media_dir.glob(f"{scene_id}_yt.*"))
            if proc.returncode != 0 or not dl_files:
                raise RuntimeError((proc.stderr or proc.stdout or "yt-dlp no pudo descargar el fragmento.")[-300:])
            os.replace(dl_files[0], raw_out)
            return raw_out
        else:
            dl = _download_file(str(candidate["download_url"]), media_dir / f"{scene_id}_dl.mp4", timeout=90)
            os.replace(dl, raw_out)
            return raw_out

    # ── Generación de imagen con Qwen Image ──────────────────────────────────

    def _generate_scene_image(self, doc_id: str, scene: dict[str, Any]) -> Path:
        pdir = self._project_dir(doc_id)
        media_dir = pdir / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        out_png = media_dir / f"{scene['id']}_img.png"

        prompt_txt = str(scene.get("image_prompt") or scene.get("search_query") or "cinematic documentary still").strip()
        ref_rel = str(scene.get("ref_image_rel") or "").strip()
        ref_path = (pdir / ref_rel) if ref_rel else None

        if ref_path and ref_path.is_file():
            if "image 1" not in prompt_txt.lower():
                prompt_txt = f"Using the exact subject, shape, proportions and details from Image 1, {prompt_txt}"
            payload = {
                "model_type": "krea2_turbo_edit",
                "generation_mode": "image",
                "image_mode": 1,
                "video_prompt_type": "KI",
                "prompt": prompt_txt,
                "negative_prompt": "",
                "resolution": "1280x720",
                "width": 1280,
                "height": 720,
                "batch_size": 1,
                "num_inference_steps": 8,
                "guidance_scale": 0,
                "image_refs": [str(ref_path)],
                "krea2_ref_boost": 1.0,
                "krea2_ref_boost_a": 1.0,
                "krea2_grounding_px": 768,
            }
        else:
            payload = {
                "model_type": "qwen_image_21_7B_turbo",
                "generation_mode": "image",
                "image_mode": 1,
                "video_prompt_type": "",
                "prompt": prompt_txt,
                "negative_prompt": "text, watermark, logo, signature, collage, split screen, blurry, low quality",
                "resolution": "1280x720",
                "batch_size": 1,
                "num_inference_steps": 8,
            }
        res = self.engine_request_fn("/api/v1/generate", method="POST", payload=payload, timeout=30)
        job_id = res.get("job_id")
        if not job_id:
            raise RuntimeError("El motor local no devolvió job_id para la imagen.")

        deadline = time.time() + 300
        while time.time() < deadline:
            st = self.engine_request_fn(f"/api/v1/status/{urllib.parse.quote(job_id)}", timeout=15)
            status = str(st.get("status") or "").lower()
            if status == "completed":
                files = st.get("output_files") or []
                if not files:
                    raise RuntimeError("Qwen Image completó sin archivo de salida.")
                src_name = Path(str(files[0])).name
                candidates = [
                    self.data_dir / "outputs" / src_name,
                    self.engine_app_dir / "outputs" / src_name,
                ]
                src = next((c for c in candidates if c.is_file()), None)
                if not src:
                    raise RuntimeError(f"No se encontró la imagen generada: {src_name}")
                shutil.copy2(src, out_png)
                return out_png
            if status in {"error", "failed", "cancelled"}:
                raise RuntimeError(str(st.get("error") or st.get("message") or "Fallo generando imagen."))
            time.sleep(1.5)
        raise RuntimeError("Tiempo de espera agotado generando imagen con Qwen.")

    # ── Flujo Automático: Preparar para Supervisión ──────────────────────────

    def create_and_prepare(
        self,
        *,
        owner: str,
        topic: str,
        target_minutes: int = 12,
        style: str = "Documental cinematográfico de investigación",
        language: str = "es",
        voice_id: str = "",
        video_percent: int = 70,
        sources: list[str] | None = None,
        resolution: str = "1080p",
    ) -> dict[str, Any]:
        doc_id = uuid.uuid4().hex[:12]
        project = {
            "id": doc_id,
            "owner": owner,
            "title": topic[:80],
            "topic": topic,
            "style": style,
            "language": language,
            "voice_id": voice_id,
            "target_minutes": int(target_minutes),
            "video_percent": int(video_percent),
            "sources": list(sources or ["pexels", "pixabay", "archive", "wikimedia", "ytdlp"]),
            "resolution": resolution if resolution in {"720p", "1080p"} else "1080p",
            "status": "planning",
            "progress": 5,
            "message": "Escribiendo guion largo por capítulos con Gemini…",
            "scenes": [],
            "subtitles_enabled": True,
            "music_volume": 0.16,
            "output_url": "",
            "output_path": "",
            "srt_url": "",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        self._write_project(doc_id, project)
        cancel_ev = threading.Event()
        self._cancel_flags[doc_id] = cancel_ev

        threading.Thread(
            target=self._run_prepare_worker,
            args=(doc_id, cancel_ev),
            daemon=True,
        ).start()
        return project

    def _run_prepare_worker(self, doc_id: str, cancel_ev: threading.Event) -> None:
        try:
            proj = self._read_project(doc_id)
            if not proj:
                return
            owner = proj["owner"]
            title, scenes = self._plan_documentary_script(
                topic=proj["topic"],
                target_minutes=proj["target_minutes"],
                style=proj["style"],
                language=proj["language"],
                video_percent=proj["video_percent"],
            )
            if cancel_ev.is_set():
                return
            self._update_project(
                doc_id,
                title=title,
                scenes=scenes,
                status="synthesizing_audio",
                progress=15,
                message=f"Guion listo ({len(scenes)} escenas). Clonando voz con OmniVoice (speed=1.0)…",
            )

            total = max(1, len(scenes))
            # 1. Sintetizar voz escena por escena
            for i, sc in enumerate(scenes):
                if cancel_ev.is_set():
                    return
                try:
                    rel_wav, dur = self._synthesize_scene_audio(doc_id, owner, sc, proj["voice_id"], proj["language"])
                    self._update_scene(
                        doc_id, sc["id"],
                        audio_rel=rel_wav,
                        audio_url=f"/api/documentaries/{doc_id}/media/{rel_wav}",
                        duration_sec=dur,
                        status="audio_ready",
                    )
                except Exception as exc:
                    self._update_scene(doc_id, sc["id"], status="audio_error", error=str(exc))
                pct = 15 + int(30 * (i + 1) / total)
                self._update_project(doc_id, progress=pct, message=f"Voz OmniVoice {i + 1}/{total}…")

            # 2. Recolectar clips de internet e imágenes IA
            self._update_project(doc_id, status="collecting_media", progress=45, message="Buscando clips en internet y generando imágenes clave…")
            used_clip_ids: set[str] = set()
            proj_fresh = self._read_project(doc_id) or proj
            scenes_fresh = proj_fresh.get("scenes") or []
            sources = proj_fresh.get("sources") or ["pexels", "pixabay", "archive", "wikimedia", "ytdlp"]

            for i, sc in enumerate(scenes_fresh):
                if cancel_ev.is_set():
                    return
                sid = sc["id"]
                dur_sec = float(sc.get("duration_sec") or 9.0)
                vtype = sc.get("visual_type") or "video"
                done_media = False

                if vtype == "video":
                    cands = self.search_video_candidates(sc.get("search_query") or proj["topic"], wanted_sec=dur_sec, sources=sources)
                    cands = self._filter_candidates_with_vision(proj["topic"], sc, cands)
                    self._update_scene(doc_id, sid, candidates=cands)
                    ordered = [c for c in cands if c["id"] not in used_clip_ids] + [c for c in cands if c["id"] in used_clip_ids]
                    for cand in ordered[:3]:
                        try:
                            raw_path = self._acquire_video_candidate(doc_id, sid, cand, dur_sec)
                            rel = f"media/{raw_path.name}"
                            used_clip_ids.add(cand["id"])
                            self._update_scene(
                                doc_id, sid,
                                media_rel=rel,
                                media_url=f"/api/documentaries/{doc_id}/media/{rel}?t={int(time.time())}",
                                media_source=cand["source"],
                                media_meta=cand,
                                status="ready",
                                error="",
                            )
                            done_media = True
                            break
                        except Exception:
                            continue

                if not done_media:
                    # Fallback automático a Qwen Image si era imagen o no hubo video válido
                    try:
                        img_path = self._generate_scene_image(doc_id, sc)
                        rel = f"media/{img_path.name}"
                        self._update_scene(
                            doc_id, sid,
                            visual_type="image",
                            media_rel=rel,
                            media_url=f"/api/documentaries/{doc_id}/media/{rel}?t={int(time.time())}",
                            media_source="qwen_image",
                            status="ready",
                            error="",
                        )
                    except Exception as exc:
                        self._update_scene(doc_id, sid, status="media_error", error=str(exc))

                pct = 45 + int(52 * (i + 1) / total)
                self._update_project(doc_id, progress=pct, message=f"Preparando escena {i + 1}/{total}…")

            self._update_project(
                doc_id,
                status="ready_for_review",
                progress=100,
                message="Todo armado y listo para tu supervisión en el Timeline. Revisa, cambia lo que quieras y pulsa Ensamblar.",
            )
        except Exception as exc:
            self._update_project(doc_id, status="error", message=f"Error preparando documental: {exc}")

    # ── Acciones interactivas del Timeline ───────────────────────────────────

    def search_scene_videos(self, doc_id: str, owner: str, scene_id: str, query: str) -> list[dict[str, Any]]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        sc = next((s for s in proj.get("scenes") or [] if s.get("id") == scene_id), None)
        if not sc:
            raise ValueError("Escena no encontrada.")
        cands = self.search_video_candidates(query, wanted_sec=float(sc.get("duration_sec") or 9.0), sources=proj.get("sources"))
        self._update_scene(doc_id, scene_id, search_query=query, candidates=cands)
        return cands

    def select_scene_candidate(self, doc_id: str, owner: str, scene_id: str, candidate: dict[str, Any]) -> dict[str, Any]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        sc = next((s for s in proj.get("scenes") or [] if s.get("id") == scene_id), None)
        if not sc:
            raise ValueError("Escena no encontrada.")
        raw_path = self._acquire_video_candidate(doc_id, scene_id, candidate, float(sc.get("duration_sec") or 9.0))
        rel = f"media/{raw_path.name}"
        updated = self._update_scene(
            doc_id, scene_id,
            visual_type="video",
            media_rel=rel,
            media_url=f"/api/documentaries/{doc_id}/media/{rel}?t={int(time.time())}",
            media_source=str(candidate.get("source") or "custom"),
            media_meta=candidate,
            status="ready",
            error="",
        )
        return updated or {}

    def regen_scene_image(
        self,
        doc_id: str,
        owner: str,
        scene_id: str,
        prompt: str | None = None,
        image_ref_data_url: str | None = None,
        clear_ref: bool = False,
    ) -> dict[str, Any]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        sc = next((s for s in proj.get("scenes") or [] if s.get("id") == scene_id), None)
        if not sc:
            raise ValueError("Escena no encontrada.")
        if clear_ref:
            sc["ref_image_rel"] = ""
            self._update_scene(doc_id, scene_id, ref_image_rel="")
        if image_ref_data_url and isinstance(image_ref_data_url, str) and "base64," in image_ref_data_url:
            import base64
            raw_b64 = image_ref_data_url.split("base64,", 1)[1]
            pdir = self._project_dir(doc_id)
            media_dir = pdir / "media"
            media_dir.mkdir(parents=True, exist_ok=True)
            ref_file = media_dir / f"{scene_id}_ref.png"
            ref_file.write_bytes(base64.b64decode(raw_b64))
            sc["ref_image_rel"] = f"media/{ref_file.name}"
            self._update_scene(doc_id, scene_id, ref_image_rel=sc["ref_image_rel"])
        if prompt is not None and prompt.strip():
            sc["image_prompt"] = prompt.strip()
            self._update_scene(doc_id, scene_id, image_prompt=sc["image_prompt"])
        img_path = self._generate_scene_image(doc_id, sc)
        rel = f"media/{img_path.name}"
        src_label = "krea2_ref" if sc.get("ref_image_rel") else "qwen_image"
        updated = self._update_scene(
            doc_id, scene_id,
            visual_type="image",
            media_rel=rel,
            media_url=f"/api/documentaries/{doc_id}/media/{rel}?t={int(time.time())}",
            media_source=src_label,
            status="ready",
            error="",
        )
        return updated or {}

    def regen_scene_audio(self, doc_id: str, owner: str, scene_id: str, narration: str | None = None) -> dict[str, Any]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        sc = next((s for s in proj.get("scenes") or [] if s.get("id") == scene_id), None)
        if not sc:
            raise ValueError("Escena no encontrada.")
        if narration is not None and narration.strip():
            sc["narration"] = narration.strip()
            self._update_scene(doc_id, scene_id, narration=sc["narration"])
        rel_wav, dur = self._synthesize_scene_audio(doc_id, owner, sc, proj.get("voice_id") or "", proj.get("language") or "es")
        updated = self._update_scene(
            doc_id, scene_id,
            audio_rel=rel_wav,
            audio_url=f"/api/documentaries/{doc_id}/media/{rel_wav}?t={int(time.time())}",
            duration_sec=dur,
        )
        return updated or {}

    def update_project_fields(self, doc_id: str, owner: str, data: dict[str, Any]) -> dict[str, Any]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        with self._lock:
            proj = self._read_project(doc_id) or proj
            if "title" in data:
                proj["title"] = str(data["title"] or proj["title"]).strip()
            if "resolution" in data and data["resolution"] in {"720p", "1080p"}:
                proj["resolution"] = data["resolution"]
            if "subtitles_enabled" in data:
                proj["subtitles_enabled"] = bool(data["subtitles_enabled"])
            if "scenes" in data and isinstance(data["scenes"], list):
                # Actualizar campos editables preservando media/audio si no vienen vacíos
                by_id = {s["id"]: s for s in proj.get("scenes") or []}
                new_scenes = []
                for idx, item in enumerate(data["scenes"]):
                    sid = str(item.get("id") or "")
                    base = dict(by_id.get(sid) or item)
                    for k in ("chapter_title", "narration", "visual_type", "search_query", "image_prompt", "ken_burns"):
                        if k in item:
                            base[k] = item[k]
                    base["index"] = idx
                    new_scenes.append(base)
                proj["scenes"] = new_scenes
            return self._write_project(doc_id, proj)

    # ── Ensamblado Final (CPU / FFmpeg) ──────────────────────────────────────

    def start_assemble(self, doc_id: str, owner: str) -> dict[str, Any]:
        proj = self.get_project(doc_id, owner)
        if not proj:
            raise ValueError("Documental no encontrado.")
        if not (proj.get("scenes") or []):
            raise ValueError("El documental no tiene escenas.")
        cancel_ev = threading.Event()
        self._cancel_flags[doc_id] = cancel_ev
        self._update_project(doc_id, status="assembling", progress=5, message="Normalizando clips e imágenes Ken Burns en FFmpeg…")
        threading.Thread(target=self._run_assemble_worker, args=(doc_id, cancel_ev), daemon=True).start()
        return self._read_project(doc_id) or proj

    def _run_assemble_worker(self, doc_id: str, cancel_ev: threading.Event) -> None:
        try:
            proj = self._read_project(doc_id)
            if not proj:
                return
            pdir = self._project_dir(doc_id)
            out_dir = pdir / "output"
            out_dir.mkdir(parents=True, exist_ok=True)
            ffmpeg = self._ffmpeg_bin()
            res = proj.get("resolution") or "1080p"
            w, h = (1920, 1080) if res == "1080p" else (1280, 720)
            fps = 24
            scenes = proj.get("scenes") or []
            total = max(1, len(scenes))
            rendered_clips: list[Path] = []
            srt_entries: list[str] = []
            cursor_sec = 0.0

            for i, sc in enumerate(scenes):
                if cancel_ev.is_set():
                    return
                audio_path = pdir / str(sc.get("audio_rel") or "")
                media_path = pdir / str(sc.get("media_rel") or "")
                dur = self._probe_duration(audio_path) if audio_path.is_file() else float(sc.get("duration_sec") or 8.0)
                dur = max(2.0, dur)
                clip_out = out_dir / f"seg_{i:03d}.mp4"

                if not media_path.is_file():
                    raise RuntimeError(f"Falta el archivo visual de la escena {i + 1}.")

                is_image = str(sc.get("visual_type") or "") == "image" or media_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
                n_frames = max(48, int(math.ceil(dur * fps)))

                if is_image:
                    kb = str(sc.get("ken_burns") or "zoom_in")
                    if kb == "zoom_out":
                        z_expr = "if(lte(zoom,1.0),1.14,max(1.0,zoom-0.0007))"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif kb == "pan_left":
                        z_expr = "1.12"
                        x_expr = f"max(0,(iw-iw/zoom)*(1-on/{n_frames}))"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif kb == "pan_right":
                        z_expr = "1.12"
                        x_expr = f"min(iw-iw/zoom,(iw-iw/zoom)*(on/{n_frames}))"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif kb == "static":
                        z_expr = "1.0"
                        x_expr = "0"
                        y_expr = "0"
                    else:  # zoom_in
                        z_expr = "min(zoom+0.0007,1.14)"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"

                    vf = (
                        f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
                        f"crop={w * 2}:{h * 2},"
                        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={w}x{h}:fps={fps},"
                        f"format=yuv420p"
                    )
                    cmd = [ffmpeg, "-y", "-loop", "1", "-i", str(media_path)]
                else:
                    vf = (
                        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                        f"crop={w}:{h},fps={fps},format=yuv420p"
                    )
                    cmd = [ffmpeg, "-y", "-stream_loop", "-1", "-i", str(media_path)]

                if audio_path.is_file():
                    cmd += ["-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"]
                else:
                    cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]

                cmd += ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-t", f"{dur:.3f}", str(clip_out)]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if proc.returncode != 0 or not clip_out.is_file():
                    raise RuntimeError(f"FFmpeg falló en escena {i + 1}: {(proc.stderr or '')[-300:]}")

                rendered_clips.append(clip_out)
                srt_entries.append(
                    f"{i + 1}\n{_format_srt_ts(cursor_sec)} --> {_format_srt_ts(cursor_sec + dur)}\n{str(sc.get('narration') or '').strip()}\n"
                )
                cursor_sec += dur
                pct = 5 + int(80 * (i + 1) / total)
                self._update_project(doc_id, progress=pct, message=f"Renderizando escena {i + 1}/{total} ({res})…")

            concat_file = out_dir / "concat.txt"
            concat_file.write_text("".join(f"file '{c}'\n" for c in rendered_clips), encoding="utf-8")
            srt_file = out_dir / f"{doc_id}_subtitulos.srt"
            srt_file.write_text("\n".join(srt_entries), encoding="utf-8")

            final_name = f"{doc_id}_{_safe_slug(proj.get('title') or 'documental')}_docu_final.mp4"
            final_path = self.data_dir / "outputs" / final_name
            final_path.parent.mkdir(parents=True, exist_ok=True)

            self._update_project(doc_id, progress=92, message="Concatenando documental final…")
            proc = subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(final_path)],
                capture_output=True, text=True, timeout=600,
            )
            if proc.returncode != 0 or not final_path.is_file():
                raise RuntimeError(f"Error concatenando documental: {(proc.stderr or '')[-300:]}")

            if self.register_output_fn:
                self.register_output_fn(final_path, proj.get("owner"))

            output_url = f"/api/outputs/{final_name}"
            if self.record_history_fn:
                self.record_history_fn({
                    "id": doc_id,
                    "owner": proj.get("owner"),
                    "prompt": f"Documental ({int(round(cursor_sec / 60))} min · {len(scenes)} escenas): {proj.get('title')}",
                    "kind": "video",
                    "mode": "DocuStudio",
                    "model_id": "docu-studio",
                    "model_name": f"Documentales · {res}",
                    "status": "completed",
                    "progress": 100,
                    "output_url": output_url,
                    "output_files": [final_name],
                    "created_at": _now_iso(),
                })

            self._update_project(
                doc_id,
                status="completed",
                progress=100,
                message=f"Documental listo ({int(round(cursor_sec))} s).",
                output_url=output_url,
                output_path=str(final_path),
                srt_url=f"/api/documentaries/{doc_id}/media/output/{srt_file.name}",
            )
        except Exception as exc:
            self._update_project(doc_id, status="ready_for_review", progress=100, message=f"Error al ensamblar: {exc}")
