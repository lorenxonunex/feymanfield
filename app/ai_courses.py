"""AI Course Factory (Color KDP Manual + Hybrid 1080p Video) for FeymanField.

Creates sellable online courses (from zero to expert, focused on office AI or
any custom topic) with:
- Idea expansion ("Desarrollar ideas") from a short topic seed.
- Full structured syllabus, office examples, copy-paste prompts, exercises, and
  duration-calibrated narration script (targeting 10+ min at natural voice PPM).
- 300 DPI Color KDP PDFs: wrap-around cover, interior manual, full digital PDF,
  bonus prompt cheat-sheet PDF, and web sales copy.
- Hybrid Pro 1080p video: crisp animated slides for readable prompts/formulas +
  cinematic B-roll clips rendered with the user-selected Feyman Engine video model +
  OmniVoice narration (speed=1.0) + synchronized SRT subtitles.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont, ImageOps

DPI = 300
KDP_BLEED_IN = 0.125
SPINE_PER_PAGE_COLOR_IN = 0.002347  # Amazon KDP Premium/Standard Color paper

COURSE_LEVELS: list[dict[str, str]] = [
    {"id": "beginner", "label": "Principiante — TensorAmateur ($119 MXN · Desde cero)"},
    {"id": "intermediate", "label": "Intermedio — TensorBuilder ($219 MXN · Aplicación práctica)"},
    {"id": "advanced", "label": "Avanzado / Certificado — TensorMaster ($399 MXN · Sistemas pro)"},
    {"id": "zero_to_expert", "label": "De Cero a Experto (Ruta Completa · Todos los niveles)"},
]

COURSE_FOCUS_AREAS: list[dict[str, str]] = [
    {"id": "ia_esencial", "label": "IA Esencial y Vida Diaria (Office, Android, PCs, Productividad)"},
    {"id": "perfiles_profesionales", "label": "IA por Perfil Profesional (Estudiantes, Educadores, Negocios, Salud, Empleo)"},
    {"id": "ia_generativa_agentes", "label": "IA Generativa y Agentes (Prompts, Agentes, Imagen/Video, IA Local)"},
    {"id": "datos_programacion", "label": "Datos y Programación (Python, Análisis de Datos, SQL, ML y Deep Learning)"},
    {"id": "ciberseguridad_nube", "label": "Ciberseguridad, Nube y Web (Protección Digital, Redes, VPS Linux/HTTPS)"},
    {"id": "complementos_carrera", "label": "Complementos de Carrera (Inglés Técnico TI, Ética y Gobernanza IA)"},
]

COURSE_VIDEO_MODES: list[dict[str, str]] = [
    {
        "id": "hybrid_pro",
        "label": "Híbrido Pro (Diapositivas nítidas + Clips del modelo de video) — Recomendado",
    },
    {
        "id": "slides_only",
        "label": "Solo Diapositivas Pro 1080p (Ultra rápido, sin clips de video GPU)",
    },
    {
        "id": "video_heavy",
        "label": "Visual IA Extendido (Más clips del modelo de video + tarjetas clave)",
    },
]

COURSE_TRIM_SIZES: dict[str, dict[str, Any]] = {
    "8.5x11": {"id": "8.5x11", "label": '8.5 × 11" (Manual de Oficina / Escritorio)', "w_in": 8.5, "h_in": 11.0},
    "6x9": {"id": "6x9", "label": '6 × 9" (Libro Editorial Clásico KDP)', "w_in": 6.0, "h_in": 9.0},
    "7x10": {"id": "7x10", "label": '7 × 10" (Guía Práctica / Cuaderno Pro)', "w_in": 7.0, "h_in": 10.0},
}

COURSE_COLOR_THEMES: dict[str, dict[str, Any]] = {
    "tensortech_obsidian": {
        "id": "tensortech_obsidian",
        "label": "TensorTech Obsidiana & Cian (Marca Oficial)",
        "primary": (9, 13, 22),
        "accent": (56, 189, 248),
        "soft_bg": (240, 249, 255),
        "prompt_bg": (15, 23, 42),
        "prompt_fg": (224, 242, 254),
        "tip_bg": (238, 242, 255),
        "tip_border": (79, 70, 229),
        "slide_bg": (9, 13, 22),
        "slide_card": (21, 28, 46),
    },
    "executive_blue": {
        "id": "executive_blue",
        "label": "Azul Ejecutivo & Cian (Oficina Moderna)",
        "primary": (18, 49, 98),
        "accent": (14, 148, 214),
        "soft_bg": (239, 246, 255),
        "prompt_bg": (20, 32, 54),
        "prompt_fg": (232, 244, 255),
        "tip_bg": (232, 250, 245),
        "tip_border": (16, 155, 118),
        "slide_bg": (12, 20, 38),
        "slide_card": (22, 34, 60),
    },
    "emerald_office": {
        "id": "emerald_office",
        "label": "Verde Productividad (Ideal Excel & Datos)",
        "primary": (14, 79, 59),
        "accent": (16, 168, 116),
        "soft_bg": (236, 252, 245),
        "prompt_bg": (15, 38, 33),
        "prompt_fg": (230, 252, 242),
        "tip_bg": (240, 249, 255),
        "tip_border": (14, 132, 200),
        "slide_bg": (10, 26, 23),
        "slide_card": (19, 44, 38),
    },
    "midnight_violet": {
        "id": "midnight_violet",
        "label": "Índigo & Violeta IA (Tecnología Premium)",
        "primary": (48, 27, 94),
        "accent": (124, 77, 255),
        "soft_bg": (245, 242, 255),
        "prompt_bg": (26, 20, 48),
        "prompt_fg": (240, 236, 255),
        "tip_bg": (236, 250, 252),
        "tip_border": (14, 155, 178),
        "slide_bg": (17, 13, 34),
        "slide_card": (30, 24, 58),
    },
    "warm_editorial": {
        "id": "warm_editorial",
        "label": "Grafito & Ámbar Editorial (Negocios)",
        "primary": (38, 42, 52),
        "accent": (217, 119, 6),
        "soft_bg": (255, 249, 238),
        "prompt_bg": (28, 31, 38),
        "prompt_fg": (250, 245, 236),
        "tip_bg": (242, 247, 255),
        "tip_border": (37, 99, 235),
        "slide_bg": (20, 22, 28),
        "slide_card": (34, 38, 48),
    },
}

DEFAULT_COURSE_COVER_MODEL = "qwen_image_21_7B_turbo"
FALLBACK_COURSE_COVER_MODELS = ["qwen_image_21_7B_turbo", "krea2_turbo"]
DEFAULT_ACADEMY_NAME = "TensorTech Academy"


def course_catalog() -> dict[str, Any]:
    return {
        "levels": COURSE_LEVELS,
        "focus_areas": COURSE_FOCUS_AREAS,
        "video_modes": COURSE_VIDEO_MODES,
        "trim_sizes": list(COURSE_TRIM_SIZES.values()),
        "color_themes": [
            {"id": k, "label": v["label"]} for k, v in COURSE_COLOR_THEMES.items()
        ],
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(name or "").strip())
    return cleaned.strip("._") or "course"


def _load_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if mono:
        candidates = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        ]
    elif bold:
        candidates = [
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, max(10, int(size)))
            except Exception:
                pass
    return ImageFont.load_default()


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for raw_para in str(text or "").splitlines():
        para = raw_para.strip()
        if not para:
            lines.append("")
            continue
        words = para.split()
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if bbox[2] - bbox[0] <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int],
    max_width: int,
    line_spacing: float = 1.32,
    max_lines: int | None = None,
) -> int:
    lines = _wrap_text(draw, text, font, max_width)
    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
        if lines:
            lines[-1] = lines[-1].rstrip(".,;: ") + "…"
    sample = draw.textbbox((0, 0), "Ag", font=font)
    line_h = max(14, int((sample[3] - sample[1]) * line_spacing))
    cy = y
    for line in lines:
        if line:
            draw.text((x, cy), line, font=font, fill=fill)
            cy += line_h
        else:
            cy += int(line_h * 0.55)
    return cy


def _extract_json_block(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _format_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h = ms // 3_600_000
    ms %= 3_600_000
    m = ms // 60_000
    ms %= 60_000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _probe_duration(path: Path) -> float:
    try:
        out = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=25,
            check=True,
        )
        return max(0.0, float((out.stdout or "0").strip() or 0.0))
    except Exception:
        return 0.0


class AiCourseManager:
    """Manages AI Course ideation, planning, Color KDP PDFs, and Hybrid 1080p video."""

    def __init__(
        self,
        root_dir: Path,
        data_dir: Path,
        engine_url_fn: Callable[[], str],
        engine_request_fn: Callable[..., Any],
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        measure_voice_pace_fn: Callable[[Path], dict[str, Any]],
        omnivoice_runtime_dir: Path,
        omnivoice_model_dir: Path,
        engine_app_dir: Path,
        active_gpu_fn: Callable[[], int],
    ):
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.courses_dir = self.data_dir / "courses"
        self.courses_dir.mkdir(parents=True, exist_ok=True)
        self.brand_dir = self.data_dir / "courses_brand_logos"
        self.brand_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_file = self.data_dir / "courses_jobs.json"
        self.engine_url_fn = engine_url_fn
        self.engine_request_fn = engine_request_fn
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.measure_voice_pace_fn = measure_voice_pace_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.active_gpu_fn = active_gpu_fn
        self._lock = threading.RLock()
        self._cancel_flags: set[str] = set()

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

    def _save_course(self, course: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            items = self._read_all()
            course["updated_at"] = _now_iso()
            replaced = False
            for idx, existing in enumerate(items):
                if existing.get("id") == course.get("id"):
                    items[idx] = course
                    replaced = True
                    break
            if not replaced:
                items.insert(0, course)
            self._write_all(items[:120])
        return course

    def _update_course(self, course_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            items = self._read_all()
            for idx, item in enumerate(items):
                if item.get("id") == course_id:
                    item.update(fields)
                    item["updated_at"] = _now_iso()
                    items[idx] = item
                    self._write_all(items)
                    return item
        return None

    def list_courses(self, owner: str) -> list[dict[str, Any]]:
        return [c for c in self._read_all() if c.get("owner") == owner]

    def get_course(self, course_id: str, owner: str) -> dict[str, Any] | None:
        for c in self._read_all():
            if c.get("id") == course_id and c.get("owner") == owner:
                return c
        return None

    def delete_course(self, course_id: str, owner: str) -> bool:
        with self._lock:
            items = self._read_all()
            kept = [c for c in items if not (c.get("id") == course_id and c.get("owner") == owner)]
            if len(kept) == len(items):
                return False
            self._write_all(kept)
            return True

    def resolve_file(self, course_id: str, owner: str, filename: str) -> Path | None:
        course = self.get_course(course_id, owner)
        if not course:
            return None
        safe_name = Path(filename).name
        target = (self.courses_dir / course_id / safe_name).resolve()
        root = (self.courses_dir / course_id).resolve()
        if not target.is_file() or root not in target.parents:
            return None
        return target

    # ---------- Brand Logo (PC Plus Academy / Custom Upload) ----------

    def resolve_brand_logo(self, owner: str) -> Path | None:
        safe_owner = _safe_filename(owner or "default")
        custom = self.brand_dir / f"{safe_owner}_logo.png"
        if custom.is_file():
            return custom
        default_logo = self.brand_dir / "pcplus_academy_default.png"
        if default_logo.is_file():
            return default_logo
        return None

    def save_brand_logo(self, owner: str, image_data_url: str) -> dict[str, Any]:
        import base64
        from io import BytesIO

        raw_str = str(image_data_url or "").strip()
        if not raw_str:
            raise ValueError("No se recibió ninguna imagen de logo.")
        if "," in raw_str and raw_str.startswith("data:"):
            raw_str = raw_str.split(",", 1)[1]
        try:
            raw_bytes = base64.b64decode(raw_str)
            img = Image.open(BytesIO(raw_bytes)).convert("RGBA")
        except Exception as exc:
            raise ValueError(f"Imagen de logo inválida: {exc}") from exc
        img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        safe_owner = _safe_filename(owner or "default")
        dest = self.brand_dir / f"{safe_owner}_logo.png"
        img.save(dest, "PNG")
        return {
            "ok": True,
            "has_logo": True,
            "logo_url": f"/api/courses/brand-logo?t={int(time.time())}",
        }

    # ---------- OpenAI Helper (uses existing Feyman Engine/env key without restarting Feyman Engine) ----------

    def _resolve_openai_config(self) -> tuple[str, str]:
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
        cfg_path = self.engine_app_dir / "wgp_config.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                services = cfg.get("services") if isinstance(cfg, dict) else {}
                if isinstance(services, dict):
                    if not api_key:
                        api_key = str(
                            services.get("openai_api_key")
                            or services.get("llm_openai_api_key")
                            or ""
                        ).strip()
                    remote_url = str(services.get("llm_remote_url") or "").strip().rstrip("/")
                    if remote_url:
                        base_url = remote_url if remote_url.endswith("/v1") else f"{remote_url}/v1"
            except Exception:
                pass
        if not base_url.endswith("/v1"):
            base_url = f"{base_url}/v1"
        return api_key, base_url

    def _call_llm_json(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 3800,
        temperature: float = 0.75,
        model: str = "gpt-4o-mini",
    ) -> dict[str, Any] | None:
        api_key, base_url = self._resolve_openai_config()
        if not api_key:
            return None
        body = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        req = Request(
            f"{base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        content = str(((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
        return _extract_json_block(content)

    # ---------- Step 1: Develop Ideas ----------

    def develop_ideas(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        seed = str(payload.get("topic_seed") or payload.get("idea") or "").strip()[:400]
        if not seed:
            raise ValueError("Escribe una idea o tema base (ejemplo: 'Usar IA con Excel').")
        level = str(payload.get("level") or "zero_to_expert").strip()
        focus = str(payload.get("focus") or "office").strip()
        duration_min = max(10, min(60, int(payload.get("duration_minutes") or 12)))
        language = "en" if str(payload.get("language") or "es").lower() == "en" else "es"

        level_label = next((x["label"] for x in COURSE_LEVELS if x["id"] == level), level)
        focus_label = next((x["label"] for x in COURSE_FOCUS_AREAS if x["id"] == focus), focus)
        lang_name = "Spanish" if language == "es" else "English"

        system_prompt = (
            "You are an expert instructional designer and online course strategist specializing in "
            "practical AI training for office workers who start from zero and want to become experts. "
            "Return ONLY valid JSON with no markdown fences."
        )
        user_prompt = (
            f"A creator wants to sell online courses (Color KDP Manual PDF + {duration_min}+ min video) "
            f"based on this seed topic: '{seed}'.\n"
            f"- Level: {level_label}\n"
            f"- Area: {focus_label}\n"
            f"- Language for all fields: {lang_name}\n\n"
            "Generate 6 distinct, high-converting course ideas so the creator can pick one to build.\n"
            "Return JSON with exact structure:\n"
            "{\n"
            '  "ideas": [\n'
            "    {\n"
            '      "id": "idea_1",\n'
            '      "title": "Catchy commercial course title",\n'
            '      "subtitle": "Clear benefit-driven subtitle",\n'
            '      "angle": "Short tag like Práctico paso a paso / Automatización / Casos reales",\n'
            '      "target_audience": "Who buys this (e.g. Administrativos, analistas, oficinistas desde cero)",\n'
            '      "promise": "Concrete outcome after finishing the course (1 sentence)",\n'
            '      "module_titles": ["Módulo 1: ...", "Módulo 2: ...", "Módulo 3: ...", "Módulo 4: ...", "Módulo 5: ...", "Módulo 6: ..."],\n'
            '      "bonus_idea": "Downloadable bonus included (e.g. 25 prompts listos para copiar)"\n'
            "    }\n"
            "  ]\n"
            "}\n"
        )
        parsed = None
        try:
            parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=2400, temperature=0.82)
        except Exception:
            parsed = None

        ideas = (parsed or {}).get("ideas") if isinstance(parsed, dict) else None
        if not isinstance(ideas, list) or not ideas:
            ideas = self._fallback_ideas(seed, level_label, duration_min)
        cleaned: list[dict[str, Any]] = []
        for idx, item in enumerate(ideas[:6], start=1):
            if not isinstance(item, dict):
                continue
            cleaned.append({
                "id": str(item.get("id") or f"idea_{idx}"),
                "title": str(item.get("title") or f"{seed}: Guía Práctica {idx}").strip(),
                "subtitle": str(item.get("subtitle") or f"De cero a experto en {seed} para oficina").strip(),
                "angle": str(item.get("angle") or "Paso a paso").strip(),
                "target_audience": str(item.get("target_audience") or "Profesionales de oficina desde cero").strip(),
                "promise": str(item.get("promise") or f"Domina {seed} con IA y ahorra horas cada semana.").strip(),
                "module_titles": [str(m).strip() for m in (item.get("module_titles") or []) if str(m).strip()][:8],
                "bonus_idea": str(item.get("bonus_idea") or "Banco de prompts listos para copiar y pegar").strip(),
            })
        return {"topic_seed": seed, "ideas": cleaned}

    def _fallback_ideas(self, seed: str, level_label: str, duration_min: int) -> list[dict[str, Any]]:
        base = seed.strip().rstrip(".")
        templates = [
            ("De Cero a Experto", "Guía completa paso a paso para dominar {b} en la oficina sin experiencia previa", "Ruta Completa"),
            ("Ahorra 5 Horas a la Semana", "Flujos prácticos y prompts listos para aplicar {b} hoy mismo en tu trabajo", "Productividad Express"),
            ("Casos Reales de Oficina", "Resuelve reportes, correos, tablas y tareas reales usando {b} con IA", "Casos Reales"),
            ("Sin Tecnicismos ni Código", "Aprende {b} con explicaciones claras para administrativos, asistentes y equipos", "Cero Tecnicismos"),
            ("Automatización Inteligente", "Convierte tareas repetitivas de {b} en procesos automáticos con IA", "Automatización"),
            ("Kit Profesional + Plantillas", "Manual práctico con prompts copiables y ejercicios guiados de {b}", "Kit Práctico"),
        ]
        out = []
        for idx, (suffix, sub, angle) in enumerate(templates, start=1):
            out.append({
                "id": f"idea_{idx}",
                "title": f"{base}: {suffix}",
                "subtitle": sub.format(b=base),
                "angle": angle,
                "target_audience": f"Personas de oficina ({level_label})",
                "promise": f"Aplicar {base} con IA desde el primer día con resultados profesionales en {duration_min}+ min.",
                "module_titles": [
                    f"Módulo 1: Fundamentos de {base} con IA desde cero",
                    "Módulo 2: La fórmula exacta para pedirle resultados a la IA",
                    f"Módulo 3: Flujos diarios de oficina aplicando {base}",
                    "Módulo 4: Ejemplos avanzados, limpieza de errores y verificación",
                    "Módulo 5: Plantillas reutilizables y prompts maestros",
                    "Módulo 6: Plan de acción de experto para tu semana laboral",
                ],
                "bonus_idea": f"Hoja de trucos con 15 prompts de {base} listos para copiar",
            })
        return out

    # ---------- Step 2: Plan Full Course ----------

    def _resolve_voice_info(self, owner: str, voice_profile_id: str) -> dict[str, Any]:
        profiles = self.voice_profiles_fn(owner)
        profile = next((p for p in profiles if p.get("id") == voice_profile_id), None)
        if not profile:
            return {"profile": None, "wps": 2.65, "ppm": 159}
        wps = 2.65
        if profile.get("voice_type") != "design" and profile.get("reference_id"):
            ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile["reference_id"])
            if ref_path and ref_path.is_file():
                try:
                    pace = self.measure_voice_pace_fn(ref_path)
                    measured_wps = float(pace.get("spoken_wps") or 0)
                    if 1.6 <= measured_wps <= 4.2:
                        wps = measured_wps
                except Exception:
                    pass
        return {"profile": profile, "wps": round(wps, 3), "ppm": int(round(wps * 60))}

    def plan_course(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title") or payload.get("topic_seed") or "").strip()[:180]
        if not title:
            raise ValueError("Selecciona una idea o escribe un título para el curso.")
        subtitle = str(payload.get("subtitle") or "").strip()[:240]
        topic_seed = str(payload.get("topic_seed") or title).strip()[:400]
        level = str(payload.get("level") or "zero_to_expert").strip()
        focus = str(payload.get("focus") or "office").strip()
        duration_minutes = max(10, min(45, int(payload.get("duration_minutes") or 12)))
        num_modules = max(4, min(8, int(payload.get("num_modules") or 6)))
        voice_profile_id = str(payload.get("voice_profile_id") or "").strip()
        video_model = str(payload.get("video_model") or "").strip()
        video_mode = str(payload.get("video_mode") or "hybrid_pro").strip()
        if video_mode not in {"hybrid_pro", "slides_only", "video_heavy"}:
            video_mode = "hybrid_pro"
        trim_size = str(payload.get("trim_size") or "8.5x11").strip()
        if trim_size not in COURSE_TRIM_SIZES:
            trim_size = "8.5x11"
        color_theme = str(payload.get("color_theme") or "executive_blue").strip()
        if color_theme not in COURSE_COLOR_THEMES:
            color_theme = "executive_blue"
        cover_model = str(payload.get("cover_model") or DEFAULT_COURSE_COVER_MODEL).strip()
        author = str(payload.get("author") or DEFAULT_ACADEMY_NAME).strip()[:100]
        language = "en" if str(payload.get("language") or "es").lower() == "en" else "es"
        requested_modules = payload.get("module_titles") if isinstance(payload.get("module_titles"), list) else []

        voice_info = self._resolve_voice_info(owner, voice_profile_id)
        spoken_wps = voice_info["wps"]
        target_total_words = int(round(duration_minutes * 60 * spoken_wps * 0.94))
        words_per_module = max(210, int(round(target_total_words / num_modules)))

        level_label = next((x["label"] for x in COURSE_LEVELS if x["id"] == level), level)
        focus_label = next((x["label"] for x in COURSE_FOCUS_AREAS if x["id"] == focus), focus)
        lang_name = "Spanish" if language == "es" else "English"

        system_prompt = (
            "You are a world-class instructional designer, Amazon KDP bestselling non-fiction author, "
            "and video course scriptwriter. You design practical, zero-jargon AI courses for office workers "
            "that go from complete beginner to confident expert. Return ONLY valid JSON with no markdown fences."
        )
        mod_hint = ""
        if requested_modules:
            mod_hint = "- Suggested module progression: " + " | ".join(str(m) for m in requested_modules[:num_modules]) + "\n"

        user_prompt = (
            f"Create a complete, sellable online course package (Color KDP Manual + {duration_minutes}-minute Video Script).\n"
            f"- Course Title: {title}\n"
            + (f"- Subtitle: {subtitle}\n" if subtitle else "")
            + f"- Core Topic: {topic_seed}\n"
            f"- Level: {level_label}\n"
            f"- Area: {focus_label}\n"
            f"- Exact number of modules: {num_modules}\n"
            f"- Language for all student-facing text: {lang_name}\n"
            f"- Narration length target: ~{words_per_module} spoken words per module (total ~{target_total_words} words for ~{duration_minutes} minutes of natural narration).\n"
            + mod_hint
            + "\nReturn JSON with this exact structure:\n"
            "{\n"
            '  "title": "Refined commercial course title",\n'
            '  "subtitle": "Strong benefit-driven subtitle",\n'
            '  "tagline": "Short punchy badge phrase (max 8 words)",\n'
            '  "description": "2 persuasive paragraphs for the online store sales page and Amazon KDP",\n'
            '  "back_blurb": "2 concise sentences for the KDP back cover",\n'
            '  "learning_outcomes": ["5 concrete skills the student will master"],\n'
            '  "keywords": ["7 SEO/KDP search phrases"],\n'
            '  "cover_scene_en": "Purely visual textless 3D isometric art or bright editorial photography of a modern workspace with glowing abstract geometric glass charts, light rays, and sleek hardware, ABSOLUTELY NO BOOKS, NO UI CARDS, NO READABLE SCREENS, NO TEXT",\n'
            '  "modules": [\n'
            "    {\n"
            '      "index": 1,\n'
            '      "title": "Module title",\n'
            '      "objective": "1 clear learning objective",\n'
            '      "summary": "2-3 rich educational paragraphs explaining the concept in plain office language for the KDP manual",\n'
            '      "key_points": ["3 to 4 crisp actionable bullet points"],\n'
            '      "office_example": "Concrete before/after office example (e.g. exact Excel formula, real email scenario, or report workflow)",\n'
            '      "prompt_title": "Short label for the copy-paste prompt",\n'
            '      "prompt_box": "Complete ready-to-copy AI prompt with [BRACKET] placeholders the student can paste into ChatGPT/Gemini/Copilot",\n'
            '      "pro_tip": "Practical expert tip or common mistake to avoid",\n'
            '      "exercise": "Hands-on 5-minute office exercise for the student",\n'
            '      "video_broll_prompt_en": "Cinematic 5-second visual scene in English illustrating this office AI module, modern bright office, sleek aesthetic, NO TEXT",\n'
            f'      "narration_script": "Full natural spoken narration (~{words_per_module} words) written to be spoken aloud clearly by a friendly instructor. No stage directions, no markdown asterisks.",\n'
            '      "slides": [\n'
            '        {\n'
            '          "kind": "concept | key_points | office_case | prompt | action",\n'
            '          "kicker": "Short uppercase section label",\n'
            '          "title": "Crisp slide headline (max 9 words)",\n'
            '          "bullets": ["2 to 4 concise on-screen bullets (empty list when kind is prompt)"],\n'
            '          "code_box": "Exact copy-paste prompt ONLY when kind is prompt, otherwise empty string",\n'
            '          "badge": "Short 1-2 word badge (e.g. CONCEPTO, CLAVES, CASO REAL, COPIA Y PEGA, ACCIÓN)",\n'
            '          "narration": "Exact natural spoken narration for THIS slide ONLY, talking strictly about what is shown on this slide. No markdown, no stage directions."\n'
            '        }\n'
            '      ]\n'
            "    }\n"
            "  ],\n"
            '  "cheat_sheet_prompts": [\n'
            '    {"category": "Excel / Correos / Informes / etc.", "title": "Prompt name", "prompt": "Ready-to-copy prompt with [PLACEHOLDERS]"}\n'
            "  ]\n"
            "}\n"
            f"CRITICAL: Include exactly {num_modules} modules, each with 5 synchronized slides (concept, key_points, office_case, prompt, action), and at least 8 cheat_sheet_prompts. "
            f"The combined words of the 5 slides' narration per module MUST total ~{words_per_module} words so the video reaches {duration_minutes}+ minutes with 1:1 slide-to-voice sync."
        )

        parsed = None
        try:
            parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=7500, temperature=0.72)
        except Exception:
            parsed = None

        if not isinstance(parsed, dict) or not isinstance(parsed.get("modules"), list) or not parsed["modules"]:
            parsed = self._fallback_plan(title, subtitle, topic_seed, num_modules, words_per_module)

        # Ensure every module has rich narration close to target words if LLM wrote it too short
        modules_clean: list[dict[str, Any]] = []
        for idx, raw_mod in enumerate(parsed.get("modules", [])[:num_modules], start=1):
            if not isinstance(raw_mod, dict):
                continue
            mod_title = str(raw_mod.get("title") or f"Módulo {idx}: Aplicación práctica").strip()
            summary = str(raw_mod.get("summary") or "").strip()
            key_points = [str(k).strip() for k in (raw_mod.get("key_points") or []) if str(k).strip()][:5]
            office_example = str(raw_mod.get("office_example") or "").strip()
            prompt_title = str(raw_mod.get("prompt_title") or f"Prompt maestro — Módulo {idx}").strip()
            prompt_box = str(raw_mod.get("prompt_box") or "").strip()
            pro_tip = str(raw_mod.get("pro_tip") or "").strip()
            exercise = str(raw_mod.get("exercise") or "").strip()
            narration = re.sub(r"[*_#`]+", "", str(raw_mod.get("narration_script") or "")).strip()

            mod_obj: dict[str, Any] = {
                "index": idx,
                "title": mod_title,
                "objective": str(raw_mod.get("objective") or f"Dominar {mod_title} en tu trabajo diario.").strip(),
                "summary": summary or f"En este módulo aprenderás paso a paso cómo aplicar {mod_title} en tareas reales de oficina sin conocimientos técnicos previos.",
                "key_points": key_points or [
                    "Cómo estructurar tu solicitud para obtener respuestas exactas",
                    "Aplicación directa en tareas reales de oficina",
                    "Verificación rápida para evitar errores antes de entregar tu trabajo",
                ],
                "office_example": office_example or "Caso práctico: transforma una tarea manual de 45 minutos en un flujo asistido por IA de menos de 5 minutos.",
                "prompt_title": prompt_title,
                "prompt_box": prompt_box or f"Actúa como un especialista en productividad de oficina. Necesito ayuda con {mod_title}. Mi contexto es [DESCRIBE TU TAREA]. Dame una solución paso a paso en formato de tabla clara.",
                "pro_tip": pro_tip or "Nunca pegues datos confidenciales de clientes; reemplaza nombres o montos sensibles con etiquetas genéricas antes de consultar a la IA.",
                "exercise": exercise or f"Toma una tarea real de tu semana relacionada con {mod_title}, aplica el prompt de este módulo y compara el tiempo que te ahorraste.",
                "video_broll_prompt_en": str(
                    raw_mod.get("video_broll_prompt_en")
                    or f"Modern bright corporate office desk, professional working calmly with laptop and clean data visuals on screen, warm natural sunlight, cinematic shallow depth of field, no text"
                ).strip(),
                "narration_script": narration,
            }
            tagline_tmp = str(parsed.get("tagline") or "CURSO IA").strip()
            slides_norm = self._normalize_slides_list(raw_mod.get("slides"), mod_obj, num_modules, tagline_tmp)
            if slides_norm:
                mod_obj["slides"] = slides_norm
                mod_obj["narration_script"] = " ".join(s["narration"] for s in slides_norm).strip()
            else:
                # Expand short narration automatically with the structured module content so duration reaches 10+ min
                if len(narration.split()) < int(words_per_module * 0.72):
                    narration = self._expand_narration(
                        mod_title, summary, key_points, office_example, prompt_box, pro_tip, exercise, narration, words_per_module
                    )
                    mod_obj["narration_script"] = narration
            modules_clean.append(mod_obj)

        total_words = sum(len(m["narration_script"].split()) for m in modules_clean)
        est_minutes = round(total_words / max(1.0, spoken_wps * 60.0), 1)

        course_id = uuid.uuid4().hex[:12]
        course_dir = self.courses_dir / course_id
        course_dir.mkdir(parents=True, exist_ok=True)

        course = {
            "id": course_id,
            "owner": owner,
            "status": "planned",
            "phase": "planned",
            "progress": 0,
            "message": f"Plan listo ({len(modules_clean)} módulos · ~{est_minutes} min estimados). Revisa y pulsa Generar Curso.",
            "error": "",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "topic_seed": topic_seed,
            "level": level,
            "focus": focus,
            "language": language,
            "author": author,
            "duration_minutes": duration_minutes,
            "estimated_minutes": est_minutes,
            "total_words": total_words,
            "spoken_wps": spoken_wps,
            "spoken_ppm": voice_info["ppm"],
            "voice_profile_id": voice_profile_id,
            "voice_name": (voice_info["profile"] or {}).get("name", "Sin voz seleccionada"),
            "video_model": video_model,
            "cover_model": cover_model,
            "video_mode": video_mode,
            "trim_size": trim_size,
            "color_theme": color_theme,
            "title": str(parsed.get("title") or title).strip(),
            "subtitle": str(parsed.get("subtitle") or subtitle or "Guía práctica de IA para oficina desde cero a experto").strip(),
            "tagline": str(parsed.get("tagline") or "DE CERO A EXPERTO · EDICIÓN A COLOR").strip(),
            "description": str(parsed.get("description") or "").strip(),
            "back_blurb": str(parsed.get("back_blurb") or "").strip(),
            "learning_outcomes": [str(x).strip() for x in (parsed.get("learning_outcomes") or []) if str(x).strip()][:6],
            "keywords": [str(x).strip() for x in (parsed.get("keywords") or []) if str(x).strip()][:7],
            "cover_scene_en": str(
                parsed.get("cover_scene_en")
                or "Minimalist modern editorial illustration of a sleek glowing workspace with floating clean geometric charts, laptop, and warm light rays, vibrant executive blue and cyan palette, professional book cover art, no text"
            ).strip(),
            "modules": modules_clean,
            "cheat_sheet_prompts": [
                {
                    "category": str(p.get("category") or "Oficina").strip(),
                    "title": str(p.get("title") or "Prompt práctico").strip(),
                    "prompt": str(p.get("prompt") or "").strip(),
                }
                for p in (parsed.get("cheat_sheet_prompts") or [])
                if isinstance(p, dict) and str(p.get("prompt") or "").strip()
            ][:12],
            "files": {},
        }
        (course_dir / "plan.json").write_text(json.dumps(course, ensure_ascii=False, indent=2), encoding="utf-8")
        return self._save_course(course)

    def _expand_narration(
        self,
        title: str,
        summary: str,
        key_points: list[str],
        example: str,
        prompt_box: str,
        pro_tip: str,
        exercise: str,
        existing: str,
        target_words: int,
    ) -> str:
        parts = [existing] if existing else [f"Bienvenido a {title}."]
        if summary and summary[:40].lower() not in existing.lower():
            parts.append(summary)
        if key_points:
            parts.append("Para dominarlo desde cero, enfócate en estos puntos clave: " + ". ".join(key_points) + ".")
        if example:
            parts.append(f"Veamos un caso real de oficina. {example}")
        if prompt_box:
            parts.append(f"Aquí tienes el prompt exacto que puedes copiar, adaptar y reutilizar hoy mismo: {prompt_box}")
        if pro_tip:
            parts.append(f"Un consejo profesional muy importante: {pro_tip}")
        if exercise:
            parts.append(f"Antes de pasar al siguiente módulo, te dejo un ejercicio práctico de cinco minutos: {exercise}")
        joined = " ".join(p.strip() for p in parts if p and p.strip())
        if len(joined.split()) < int(target_words * 0.72):
            joined += (
                " Recuerda que la diferencia entre un usuario principiante y un experto en inteligencia artificial "
                "para oficina no está en memorizar comandos complicados, sino en dar contexto claro, revisar el resultado "
                "con criterio profesional y guardar los prompts que mejor te funcionen en tu biblioteca personal de trabajo."
            )
        return joined

    def _fallback_plan(
        self,
        title: str,
        subtitle: str,
        topic_seed: str,
        num_modules: int,
        words_per_module: int,
    ) -> dict[str, Any]:
        default_titles = [
            f"Fundamentos de {topic_seed} desde cero",
            "La fórmula de 4 pasos para pedirle resultados perfectos a la IA",
            f"Aplicaciones diarias de {topic_seed} en la oficina",
            "Fórmulas, tablas, correos e informes en minutos",
            "Verificación de calidad, privacidad y errores comunes",
            "Flujo de experto: plantillas y automatización semanal",
            "Casos avanzados para ahorrar horas cada mes",
            "Plan de implementación inmediata en tu equipo",
        ]
        modules = []
        for idx in range(1, num_modules + 1):
            mt = default_titles[(idx - 1) % len(default_titles)]
            summary = (
                f"En este módulo abordamos {mt} de forma clara y directa, pensado para personas que trabajan en oficina "
                f"y desean pasar de cero experiencia a resultados profesionales con {topic_seed}."
            )
            prompt = (
                f"Actúa como un consultor experto en productividad de oficina especializado en {topic_seed}. "
                f"Necesito resolver [DESCRIBE TU TAREA] para [TU PÚBLICO O JEFE]. "
                "Dame una respuesta clara, paso a paso, con un ejemplo listo para usar y una lista de verificación."
            )
            modules.append({
                "index": idx,
                "title": f"Módulo {idx}: {mt}",
                "objective": f"Aplicar {mt} de manera práctica en tareas cotidianas de oficina.",
                "summary": summary,
                "key_points": [
                    "Define el rol, contexto, tarea exacta y formato de salida",
                    "Usa ejemplos reales de tu trabajo diario para acelerar el aprendizaje",
                    "Itera en dos pasos: borrador rápido y refinamiento profesional",
                ],
                "office_example": f"Ejemplo práctico: automatizar un reporte semanal de {topic_seed} reduciendo el trabajo de 60 minutos a menos de 8 minutos.",
                "prompt_title": f"Prompt listo para usar — Módulo {idx}",
                "prompt_box": prompt,
                "pro_tip": "Pide siempre a la IA que te haga 3 preguntas aclaratorias antes de redactar el entregable final.",
                "exercise": f"Aplica el prompt de este módulo con una tarea real de tu oficina sobre {topic_seed} y guarda tu mejor versión.",
                "video_broll_prompt_en": "Modern corporate office workspace, warm daylight, clean laptop screen with soft glowing productivity charts, calm professional atmosphere, cinematic 4k, no text",
                "narration_script": self._expand_narration(
                    f"Módulo {idx}: {mt}", summary, [], "", prompt, "", "", "", words_per_module
                ),
            })
        return {
            "title": title,
            "subtitle": subtitle or f"Manual práctico y videocurso de {topic_seed} para oficina",
            "tagline": "DE CERO A EXPERTO · EDICIÓN A COLOR",
            "description": f"Aprende {topic_seed} con inteligencia artificial desde cero y conviértete en el referente de productividad de tu oficina. Incluye manual a color estilo KDP, prompts listos para copiar y videocurso paso a paso.",
            "back_blurb": f"Domina {topic_seed} con IA sin conocimientos técnicos previos. Ahorra horas cada semana con prompts probados y casos reales de oficina.",
            "learning_outcomes": [
                f"Dominar {topic_seed} con IA desde cero sin tecnicismos",
                "Escribir prompts profesionales con la fórmula de 4 pasos",
                "Acelerar correos, reportes, tablas y presentaciones diarias",
                "Evitar errores frecuentes y proteger la privacidad en la oficina",
                "Construir tu propio banco reutilizable de plantillas IA",
            ],
            "keywords": [
                "inteligencia artificial oficina",
                f"curso {topic_seed.lower()}",
                "IA desde cero a experto",
                "prompts para oficina",
                "productividad con IA",
                "excel y oficina con IA",
                "manual practico inteligencia artificial",
            ],
            "cover_scene_en": "Sleek modern editorial illustration of a bright organized office workspace with subtle glowing AI data cards and warm sunlight, executive blue and cyan palette, clean book cover illustration, no text",
            "modules": modules,
            "cheat_sheet_prompts": [
                {"category": "Excel y Datos", "title": "Generador de fórmulas en español", "prompt": "Necesito una fórmula de Excel que [DESCRIBE QUÉ QUIERES CALCULAR] usando la columna A ([DATO]) y columna B ([DATO]). Explícamela paso a paso y dime qué error evitar."},
                {"category": "Correos", "title": "Respuesta ejecutiva diplomática", "prompt": "Redacta un correo profesional, cordial y firme respondiendo a este mensaje: [PEGA EL CORREO]. Objetivo: [TU OBJETIVO]. Máximo 120 palabras."},
                {"category": "Reuniones", "title": "Acta y acuerdos en 1 minuto", "prompt": "Resume estas notas de reunión en: 1) Decisiones tomadas, 2) Tabla de tareas con responsable y fecha límite, 3) Pendientes críticos. Notas: [PEGA NOTAS]."},
                {"category": "Informes", "title": "Resumen ejecutivo para dirección", "prompt": "Convierte este texto en un resumen ejecutivo de 1 página con 3 hallazgos clave, riesgos y recomendaciones accionables: [PEGA TEXTO]."},
                {"category": "Presentaciones", "title": "Estructura de 8 diapositivas", "prompt": "Crea el guion de una presentación de 8 diapositivas sobre [TEMA] para [AUDIENCIA]. Para cada diapositiva dame título, 3 bullets cortos y una sugerencia visual."},
                {"category": "Limpieza de Datos", "title": "Ordenar tabla desordenada", "prompt": "Tengo estos datos pegados en texto plano. Conviértelos en una tabla limpia lista para copiar a Excel con columnas estandarizadas: [PEGA DATOS]."},
                {"category": "Automatización", "title": "Checklist de proceso semanal", "prompt": "Diseña un procedimiento paso a paso repetible para hacer [TAREA SEMANAL] en la mitad de tiempo usando IA, indicando qué parte hace la IA y qué reviso yo."},
                {"category": "Aprendizaje", "title": "Tutor personal de oficina", "prompt": "Explícame cómo funciona [HERRAMIENTA O CONCEPTO] como si nunca lo hubiera usado antes, usando un ejemplo sencillo de oficina y un ejercicio corto."},
            ],
        }

    # ---------- Step 3: Production (PDF KDP Color + OmniVoice + Hybrid 1080p Video) ----------

    def update_plan_fields(self, course_id: str, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        course = self.get_course(course_id, owner)
        if not course:
            raise KeyError("Curso no encontrado.")
        for key in ("title", "subtitle", "tagline", "author", "video_model", "cover_model", "video_mode", "voice_profile_id", "trim_size", "color_theme"):
            if key in payload and payload[key] is not None:
                course[key] = str(payload[key]).strip()
        if "duration_minutes" in payload and payload["duration_minutes"] is not None:
            course["duration_minutes"] = max(10, min(45, int(payload["duration_minutes"])))
        if "voice_profile_id" in payload:
            vinfo = self._resolve_voice_info(owner, course["voice_profile_id"])
            course["voice_name"] = (vinfo["profile"] or {}).get("name", "Sin voz seleccionada")
            course["spoken_wps"] = vinfo["wps"]
            course["spoken_ppm"] = vinfo["ppm"]
        if isinstance(payload.get("modules"), list) and payload["modules"]:
            course["modules"] = payload["modules"]
        total_words = sum(len(str(m.get("narration_script") or "").split()) for m in course.get("modules", []))
        course["total_words"] = total_words
        course["estimated_minutes"] = round(total_words / max(1.0, float(course.get("spoken_wps") or 2.65) * 60.0), 1)
        return self._save_course(course)

    def cancel_production(self, course_id: str, owner: str) -> dict[str, Any]:
        course = self.get_course(course_id, owner)
        if not course:
            raise KeyError("Curso no encontrado.")
        self._cancel_flags.add(course_id)
        updated = self._update_course(course_id, status="cancelled", phase="cancelled", message="Cancelación solicitada por el usuario.")
        return updated or course

    def start_production(self, course_id: str, owner: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        course = self.get_course(course_id, owner)
        if not course:
            raise KeyError("Curso no encontrado.")
        if course.get("status") == "running":
            return course
        if payload:
            course = self.update_plan_fields(course_id, owner, payload)
        self._cancel_flags.discard(course_id)
        gpu_id = self.active_gpu_fn()
        course = self._update_course(
            course_id,
            status="running",
            phase="starting",
            progress=2,
            error="",
            message="Iniciando producción del curso (PDF KDP a color + Video 1080p)…",
        ) or course
        thread = threading.Thread(
            target=self._run_production_worker,
            args=(course_id, owner, gpu_id, bool((payload or {}).get("skip_video", False))),
            daemon=True,
        )
        thread.start()
        return course

    def _is_cancelled(self, course_id: str) -> bool:
        return course_id in self._cancel_flags

    def _run_production_worker(self, course_id: str, owner: str, gpu_id: int, skip_video: bool = False) -> None:
        course = self.get_course(course_id, owner)
        if not course:
            return
        course_dir = self.courses_dir / course_id
        course_dir.mkdir(parents=True, exist_ok=True)
        try:
            # 1) Generate Color Cover Illustration via Feyman Engine (Qwen Image 2.1 Turbo / Krea fallback)
            self._update_course(course_id, phase="cover_art", progress=6, message="Generando ilustración de portada a color del curso en Feyman Engine…")
            cover_art_path = self._generate_cover_art(course_id, course, course_dir)
            if self._is_cancelled(course_id):
                return

            # 2) Expand each module into a deep 8-page professional chapter (rich text, 2 office cases, tables, 6 gift prompts)
            self._update_course(course_id, phase="expanding_manual", progress=12, message="Redactando capítulos completos de 8 páginas por módulo (texto profundo, tablas, casos reales y prompts)…")
            course = self._expand_modules_for_manual(course_id, course, course_dir)
            if self._is_cancelled(course_id):
                return

            # 2b) Generate 2 bespoke color editorial illustrations per module via Feyman Engine
            self._update_course(course_id, phase="module_art", progress=20, message="Generando ilustraciones editoriales a color para cada capítulo (2 imágenes por módulo)…")
            module_art_map = self._generate_module_illustrations(course_id, course, course_dir)
            if self._is_cancelled(course_id):
                return

            # 3) Build 300 DPI Color KDP PDFs + Web Sales Copy (with PC Plus Academy / custom brand logo + chapter illustrations)
            self._update_course(course_id, phase="building_pdf", progress=30, message="Maquetando Manual PDF KDP a color (300 DPI, 8 págs llenas/módulo + ilustraciones + Logo)…")
            brand_logo_path = self.resolve_brand_logo(owner)
            pdf_files = self._build_kdp_color_pdfs(
                course,
                course_dir,
                cover_art_path,
                brand_logo_path=brand_logo_path,
                module_art_map=module_art_map,
            )
            course = self._update_course(course_id, files=pdf_files, progress=36, message="PDFs KDP a color listos. Preparando narración de voz…") or course
            if self._is_cancelled(course_id):
                return

            if skip_video:
                self._update_course(
                    course_id,
                    status="completed",
                    phase="completed",
                    progress=100,
                    files=pdf_files,
                    message="Manual PDF KDP a color generado correctamente.",
                )
                return

            # 3) Synthesize OmniVoice narration per slide (speed=1.0, frame-locked 1:1 sync)
            self._update_course(course_id, phase="synthesizing_voice", progress=40, message="Sincronizando guion por diapositiva y narrando con OmniVoice (speed=1.0)…")
            module_audios, srt_path, total_audio_sec = self._synthesize_course_audio(course_id, owner, course, course_dir, gpu_id)
            if self._is_cancelled(course_id):
                return

            # 4) Generate Hybrid Pro Video (1080p frame-locked slides + chapter illustrations + Feyman Engine B-roll)
            self._update_course(course_id, phase="rendering_video", progress=68, message="Renderizando diapositivas 1080p sincronizadas al frame con el audio…")
            video_path = self._assemble_hybrid_video(
                course_id,
                course,
                course_dir,
                cover_art_path,
                module_audios,
                module_art_map=module_art_map,
                brand_logo_path=brand_logo_path,
            )
            if self._is_cancelled(course_id):
                return

            files = dict(pdf_files)
            if srt_path and srt_path.is_file():
                files["subtitulos_srt"] = srt_path.name
            if video_path and video_path.is_file():
                files["curso_video_mp4"] = video_path.name

            final_min = round(total_audio_sec / 60.0, 2)
            self._update_course(
                course_id,
                status="completed",
                phase="completed",
                progress=100,
                actual_video_minutes=final_min,
                files=files,
                message=f"¡Curso completo listo! PDF KDP a color + Video 1080p ({final_min:.1f} min).",
            )
        except Exception as exc:
            self._update_course(
                course_id,
                status="failed",
                phase="failed",
                error=str(exc),
                message=f"Error en producción: {exc}",
            )

    # ---------- Feyman Engine Media Helpers ----------

    def _engine_generate_and_wait(self, payload: dict[str, Any], course_id: str, timeout_sec: int = 900) -> Path | None:
        resp = self.engine_request_fn("/api/v1/generate", method="POST", payload=payload, timeout=30)
        job_id = str((resp or {}).get("job_id") or "")
        if not job_id:
            return None
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if self._is_cancelled(course_id):
                try:
                    self.engine_request_fn(f"/api/v1/cancel/{quote(job_id)}", method="POST", payload={}, timeout=15)
                except Exception:
                    pass
                return None
            time.sleep(2.5)
            try:
                job = self.engine_request_fn(f"/api/v1/status/{quote(job_id)}", timeout=30) or {}
            except Exception:
                continue
            st = str(job.get("status") or "").lower()
            if st in {"failed", "error", "cancelled"}:
                return None
            if st in {"completed", "done", "succeeded"}:
                outputs = job.get("output_files") or []
                if not outputs:
                    return None
                filename = Path(str(outputs[-1])).name
                req = Request(f"{self.engine_url_fn()}/api/v1/file/{quote(filename)}")
                with urlopen(req, timeout=60) as f_resp:
                    raw = f_resp.read()
                out_path = self.courses_dir / course_id / f"maestro_{uuid.uuid4().hex[:8]}_{_safe_filename(filename)}"
                out_path.write_bytes(raw)
                return out_path
        return None

    @staticmethod
    def _sanitize_textless_visual_prompt(raw: str, fallback: str) -> str:
        """Strip words/quotes that cause image models to draw books, UI cards, or garbled text."""
        txt = str(raw or "").strip()
        if not txt or len(txt) < 20:
            txt = fallback
        # Remove quoted strings (titles/labels that models try to spell)
        txt = re.sub(r"['\"«»“”][^'\"«»“”]{2,120}['\"«»“”]", " ", txt)
        # Remove nouns that trigger fake text, book mockups, or UI lists
        ban_re = re.compile(
            r"\b(book\s*cover|book\s*mockup|book\s*illustration|magazine\s*cover|poster|flyer|infographic|"
            r"typography|headline|title|subtitle|bullet\s*points?|ui\s*cards?|menu\s*cards?|email\s*list|"
            r"written\s*words?|labels?|captions?|paragraphs?|spreadsheet\s*cells?|text\s*box(?:es)?)\b",
            flags=re.I,
        )
        txt = ban_re.sub("abstract geometric visual", txt)
        txt = re.sub(r"\s{2,}", " ", txt).strip(" ,.-")
        return txt or fallback

    def _generate_cover_art(self, course_id: str, course: dict[str, Any], course_dir: Path) -> Path | None:
        existing = course_dir / "cover_art.png"
        if existing.is_file() and existing.stat().st_size > 20_000 and course.get("reuse_existing_cover_art"):
            return existing
        fallback_scene = (
            "Sleek futuristic 3D isometric glass sculpture of glowing emerald and sapphire geometric bar charts, "
            "floating luminous crystalline data prisms and light ribbons above a minimalist modern executive desk, "
            "warm sunlit bokeh studio lighting, pure visual art"
        )
        scene = self._sanitize_textless_visual_prompt(str(course.get("cover_scene_en") or ""), fallback_scene)
        prompt = (
            f"{scene}, pure visual 3D editorial artwork, vibrant harmonious emerald and tech-blue lighting, "
            "clean minimalist composition, completely textless image, zero typography, zero letters, zero words, "
            "no books, no signs, no UI panels, no watermarks"
        )
        preferred = str(course.get("cover_model") or DEFAULT_COURSE_COVER_MODEL).strip()
        candidates: list[str] = []
        for m in [preferred, *FALLBACK_COURSE_COVER_MODELS]:
            if m and m not in candidates:
                candidates.append(m)

        for model_id in candidates:
            try:
                steps = 4 if "krea" in model_id.lower() else 8
                payload = {
                    "model_type": model_id,
                    "prompt": prompt,
                    "negative_prompt": "text, words, letters, numbers, typography, book, book cover, magazine, poster, UI, menu, list, cards, bullet points, labels, captions, watermark, signature, logo, blurry, lowres, distorted",
                    "resolution": "1024x1024",
                    "image_mode": 1,
                    "video_length": 1,
                    "num_inference_steps": steps,
                    "guidance_scale": 1.0,
                    "seed": -1,
                }
                art = self._engine_generate_and_wait(payload, course_id, timeout_sec=360)
                if art and art.is_file():
                    dest = course_dir / "cover_art.png"
                    Image.open(art).convert("RGB").save(dest, "PNG")
                    return dest
            except Exception:
                continue
        return None

    def _generate_module_illustrations(
        self,
        course_id: str,
        course: dict[str, Any],
        course_dir: Path,
    ) -> dict[tuple[int, int], Path]:
        """Generate 2 bespoke textless color editorial illustrations per module via Feyman Engine."""
        art_map: dict[tuple[int, int], Path] = {}
        modules = list(course.get("modules") or [])
        total_imgs = max(1, len(modules) * 2)
        preferred = str(course.get("cover_model") or DEFAULT_COURSE_COVER_MODEL).strip()
        candidates: list[str] = []
        for m in [preferred, *FALLBACK_COURSE_COVER_MODELS]:
            if m and m not in candidates:
                candidates.append(m)

        done = 0
        for mod in modules:
            m_idx = int(mod.get("index") or 1)
            chap = mod.get("deep_chapter") if isinstance(mod.get("deep_chapter"), dict) else {}
            fallback_1 = (
                "Bright modern architectural office photography with a smiling business professional at a sleek desk, "
                "abstract glowing 3D emerald and cyan glass geometric bars and luminous light spheres floating in soft depth of field, "
                "warm natural daylight, purely visual scene"
            )
            fallback_2 = (
                "Cinematic editorial photograph of two office colleagues collaborating calmly over a sleek silver laptop "
                "seen from an artistic side angle with soft glowing abstract color waves, indoor plants, warm sunlit glass office, "
                "shallow depth of field, purely visual scene"
            )
            prompts_spec = [
                (
                    1,
                    self._sanitize_textless_visual_prompt(
                        str(chap.get("illustration_1_prompt_en") or mod.get("video_broll_prompt_en") or ""),
                        fallback_1,
                    ),
                ),
                (
                    2,
                    self._sanitize_textless_visual_prompt(
                        str(chap.get("illustration_2_prompt_en") or ""),
                        fallback_2,
                    ),
                ),
            ]
            for art_idx, clean_scene in prompts_spec:
                if self._is_cancelled(course_id):
                    return art_map
                dest = course_dir / f"mod_{m_idx}_art_{art_idx}.png"
                if dest.is_file() and dest.stat().st_size > 15_000:
                    art_map[(m_idx, art_idx)] = dest
                    done += 1
                    continue
                pct = 20 + int(9 * done / total_imgs)
                self._update_course(
                    course_id,
                    phase="module_art",
                    progress=pct,
                    message=f"Ilustrando capítulo {m_idx}/{len(modules)} (imagen {art_idx}/2)…",
                )
                prompt = (
                    f"{clean_scene}, cinematic editorial photography and clean 3D glass art, vibrant balanced daylight, "
                    "shallow depth of field, completely textless pure visual image, zero letters, zero words, "
                    "no screens with readable text, no UI cards, no menus, no books, no watermarks"
                )
                for model_id in candidates:
                    try:
                        steps = 4 if "krea" in model_id.lower() else 8
                        payload = {
                            "model_type": model_id,
                            "prompt": prompt,
                            "negative_prompt": "text, words, letters, numbers, gibberish, typography, UI cards, menu, list, buttons, readable screen, document, book, poster, infographic, labels, watermark, signature, logo, blurry, distorted",
                            "resolution": "1152x640",
                            "image_mode": 1,
                            "video_length": 1,
                            "num_inference_steps": steps,
                            "guidance_scale": 1.0,
                            "seed": -1,
                        }
                        art = self._engine_generate_and_wait(payload, course_id, timeout_sec=240)
                        if art and art.is_file():
                            Image.open(art).convert("RGB").save(dest, "PNG")
                            art_map[(m_idx, art_idx)] = dest
                            break
                    except Exception:
                        continue
                done += 1
        return art_map

    # ---------- Deep 8-Page Module Writer (OpenAI per module) ----------

    def _expand_modules_for_manual(self, course_id: str, course: dict[str, Any], course_dir: Path) -> dict[str, Any]:
        modules = list(course.get("modules") or [])
        total = max(1, len(modules))
        changed = False
        for idx, mod in enumerate(modules):
            if self._is_cancelled(course_id):
                return course
            dc = mod.get("deep_chapter")
            if isinstance(dc, dict) and int(dc.get("editorial_version") or 0) >= 5 and len(dc.get("gift_prompts") or []) >= 6:
                continue
            pct = 12 + int(8 * idx / total)
            self._update_course(
                course_id,
                phase="expanding_manual",
                progress=pct,
                message=f"Redactando capítulo completo ({idx + 1}/{total}): {mod.get('title', '')[:48]}…",
            )
            mod["deep_chapter"] = self._expand_single_module(course, mod)
            changed = True
        if changed:
            course["modules"] = modules
            (course_dir / "plan.json").write_text(json.dumps(course, ensure_ascii=False, indent=2), encoding="utf-8")
            self._save_course(course)
        return course

    def _expand_single_module(self, course: dict[str, Any], mod: dict[str, Any]) -> dict[str, Any]:
        lang_name = "Spanish" if str(course.get("language") or "es").lower() != "en" else "English"
        course_title = str(course.get("title") or course.get("topic_seed") or "IA para Oficina")
        topic_seed = str(course.get("topic_seed") or course_title)
        mod_title = str(mod.get("title") or f"Módulo {mod.get('index', 1)}")
        mod_obj = str(mod.get("objective") or "")

        system_prompt = (
            "You are a distinguished university curriculum designer (Caltech/Harvard CS50/MIT clarity) AND senior AI practitioner "
            "writing a flagship publication-grade course manual for TensorTech Academy. "
            "CRITICAL PEDAGOGICAL RULES (v6 DEEP AI-FIRST + FULL EXPLANATION PER POINT): "
            "1. Adapt 100% to the ACTUAL course topic (whether Office/Excel, Android/mobile, AI Agents, Cybersecurity, Healthcare, "
            "Education, Small Business, Python, Data Analysis, Cloud/VPS, or Machine Learning) — NEVER force irrelevant spreadsheet jargon into non-Excel topics. "
            "2. Explain EVERY SINGLE sub-topic and point inside the module with crystal-clear, university-grade depth: WHAT it is, WHY it works that way, "
            "WHICH exact modern AI tools/apps/workflows to use (ChatGPT, Claude, Gemini, Copilot, local models, or topic-specific tools), "
            "HOW to apply it step-by-step from scratch, HOW to verify outputs in 30 seconds, and HOW to complete a real hands-on project. "
            "3. Never teach obsolete manual menus when modern AI solves the task faster and better. "
            "Write DEEP, DENSE, PUBLICATION-GRADE chapters (~2,800+ words). "
            "Return ONLY valid JSON with no markdown fences."
        )
        user_prompt = (
            f"Write the full 8-page publication-grade DEEP manual chapter for this module.\n"
            f"- Course Title: {course_title}\n"
            f"- Core Topic: {topic_seed}\n"
            f"- Module {mod.get('index', 1)}: {mod_title}\n"
            f"- Module Objective: {mod_obj}\n"
            f"- Existing summary hint: {mod.get('summary', '')}\n"
            f"- Key Points to cover IN FULL DEPTH: {json.dumps(mod.get('key_points', []), ensure_ascii=False)}\n"
            f"- Language for ALL student-facing fields: {lang_name} (except illustration prompts which MUST be in English)\n\n"
            "STRICT RULES:\n"
            "1. Adapt every tool, example, case study, and table strictly to THIS course topic ({topic_seed}).\n"
            "2. EVERY concept section, EVERY Case Study, and the Workshop MUST thoroughly explain every sub-point: (a) foundational concept and why it matters, (b) exact modern AI tools and inputs to prepare safely, (c) exact prompt/workflow step-by-step, (d) concrete deliverable produced, and (e) human verification and safety check.\n\n"
            "Return JSON with this EXACT structure and rich, concrete depth:\n"
            "{\n"
            '  "illustration_1_prompt_en": "Purely visual, textless editorial photography or 3D isometric glass art directly representing this module topic with sleek cobalt/cyan lighting (NEVER describe UI cards, menus, lists, books, documents, or any readable screen text)",\n'
            '  "illustration_1_caption": "Concise 1-sentence caption in student language explaining Figure 1",\n'
            '  "illustration_2_prompt_en": "Purely visual, textless cinematic photograph of a real person applying this technology calmly in a bright modern setting with subtle glowing data light accents (NO readable screens, NO UI cards, NO text)",\n'
            '  "illustration_2_caption": "Concise 1-sentence caption in student language explaining Figure 2",\n'
            '  "intro_paragraphs": [\n'
            '    "Rich paragraph 1 (90-115 words) explaining the real-world problem this module solves and why mastering it transforms daily work or study",\n'
            '    "Rich paragraph 2 (90-115 words) explaining the deep conceptual mental model behind this topic in clear human language (Feynman clarity: zero fluff, real understanding)",\n'
            '    "Rich paragraph 3 (85-105 words) previewing the exact tools, step-by-step workflows, practical cases, and final project of this chapter"\n'
            "  ],\n"
            '  "workflow_diagram": [\n'
            '    {"step": "1", "title": "Preparar Entrada", "detail": "Define objetivo y datos seguros"},\n'
            '    {"step": "2", "title": "Elegir Herramienta", "detail": "Abre la IA o app adecuada"},\n'
            '    {"step": "3", "title": "Ejecutar Flujo", "detail": "Aplica el prompt/paso a paso"},\n'
            '    {"step": "4", "title": "Validar y Aplicar", "detail": "Verifica calidad y guarda"}\n'
            "  ],\n"
            '  "concept_sections": [\n'
            "    {\n"
            '      "heading": "Deep conceptual & practical section 1 title specific to this module",\n'
            '      "paragraphs": [\n'
            '        "Detailed explanation paragraph 1 (95-120 words) breaking down the core concept and mechanics so even a beginner truly understands how it works under the hood",\n'
            '        "Detailed explanation paragraph 2 (95-120 words) walking through the exact modern AI tools/apps and how to apply them safely to real tasks in this topic",\n'
            '        "Detailed explanation paragraph 3 (80-105 words) explaining how to refine and iterate in 1-2 follow-up instructions until the result is publication/work ready"\n'
            "      ],\n"
            '      "steps": [\n'
            '        "Write 2 concrete sentences for Step 1 tailored to this exact topic.",\n'
            '        "Write 2 concrete sentences for Step 2 with exact tool/action details.",\n'
            '        "Write 2 concrete sentences for Step 3 showing the exact prompt or configuration structure.",\n'
            '        "Write 2 concrete sentences for Step 4 on inspecting and testing the AI output.",\n'
            '        "Write 2 concrete sentences for Step 5 on verifying accuracy and privacy.",\n'
            '        "Write 2 concrete sentences for Step 6 on saving the workflow as a reusable template."\n'
            "      ],\n"
            '      "implementation_note": "Practical 3-sentence golden rule explaining security, privacy, and best-practice judgment for this topic"\n'
            "    },\n"
            "    {\n"
            '      "heading": "Deep section 2 title (auditing outputs, avoiding pitfalls, and scaling this workflow into a repeatable system)",\n'
            '      "paragraphs": [\n'
            '        "Detailed explanation paragraph 1 (90-115 words) on auditing results, spotting subtle AI errors/hallucinations, and validating critical facts",\n'
            '        "Detailed explanation paragraph 2 (90-115 words) on turning this skill into a permanent reusable asset (Custom GPT, Gemini Gem, Claude Project, checklist, or automation)"\n'
            "      ],\n"
            '      "steps": ["Concrete step 1...", "Concrete step 2...", "Concrete step 3...", "Concrete step 4..."]\n'
            "    }\n"
            "  ],\n"
            '  "comparison_table": [\n'
            '    {"task": "Specific topic task 1", "manual": "Traditional slow/error-prone way", "with_ai": "Modern AI-First workflow with concrete time/quality gain"},\n'
            '    {"task": "Specific topic task 2", "manual": "...", "with_ai": "..."},\n'
            '    {"task": "Specific topic task 3", "manual": "...", "with_ai": "..."},\n'
            '    {"task": "Specific topic task 4", "manual": "...", "with_ai": "..."},\n'
            '    {"task": "Specific topic task 5", "manual": "...", "with_ai": "..."}\n'
            "  ],\n"
            '  "common_mistakes": [\n'
            '    {"mistake": "Common real-world mistake 1 in this topic (15-25 words)", "fix": "Concrete actionable fix 1 (20-32 words)"},\n'
            '    {"mistake": "Common real-world mistake 2", "fix": "Concrete actionable fix 2"},\n'
            '    {"mistake": "Common real-world mistake 3", "fix": "Concrete actionable fix 3"},\n'
            '    {"mistake": "Common real-world mistake 4", "fix": "Concrete actionable fix 4"}\n'
            "  ],\n"
            '  "case_study_1": {\n'
            '    "title": "Real-World Practical Case #1 directly relevant to this course topic",\n'
            '    "scenario": "Realistic everyday/professional situation with concrete constraints solved using this module workflow (90-115 words)",\n'
            '    "input_example": "Exact concrete input, scenario data, or file/prompt setup used",\n'
            '    "steps": ["Concrete step 1...", "Concrete step 2...", "Concrete step 3...", "Concrete step 4...", "Concrete step 5..."],\n'
            '    "formula_or_solution": "EXACT COPY-PASTE PROMPT OR SOLUTION TEMPLATE + EXPECTED DELIVERABLE",\n'
            '    "formula_breakdown": "Clear 50-70 word explanation of why every piece works and how to verify the output in 30 seconds",\n'
            '    "result": "Concrete measurable outcome (35-55 words comparing before vs. after)"\n'
            "  },\n"
            '  "case_study_2": {\n'
            '    "title": "Advanced Real-World Practical Case #2 directly relevant to this course topic",\n'
            '    "scenario": "Second distinct realistic scenario showing deeper mastery of this module (90-115 words)",\n'
            '    "input_example": "Exact input/context structure",\n'
            '    "sample_table_headers": ["Col 1", "Col 2", "Col 3", "Col 4"],\n'
            '    "sample_table_rows": [\n'
            '      ["Val 1A", "Val 1B", "Val 1C", "Val 1D"],\n'
            '      ["Val 2A", "Val 2B", "Val 2C", "Val 2D"],\n'
            '      ["Val 3A", "Val 3B", "Val 3C", "Val 3D"]\n'
            "    ],\n"
            '    "steps": ["Concrete step 1...", "Concrete step 2...", "Concrete step 3...", "Concrete step 4...", "Concrete step 5..."],\n'
            '    "formula_or_solution": "EXACT COPY-PASTE PROMPT OR TECHNICAL SOLUTION FOR CASE 2",\n'
            '    "formula_breakdown": "Clear 50-70 word breakdown of what the AI/system returns and how to apply it cleanly",\n'
            '    "result": "Concrete measurable impact (35-55 words)",\n'
            '    "adaptation_tip": "Practical 35-50 word tip on adapting this exact workflow to other real situations"\n'
            "  },\n"
            '  "workshop": {\n'
            '    "title": "Proyecto Práctico Integrador del Módulo (15-20 minutos)",\n'
            '    "duration": "20 minutos",\n'
            '    "objective": "Construir y validar un entregable real aplicando todos los puntos clave de este módulo",\n'
            '    "steps": ["Hands-on step 1...", "Hands-on step 2...", "Hands-on step 3...", "Hands-on step 4...", "Hands-on step 5...", "Hands-on step 6..."],\n'
            '    "checklist": ["Verification check 1", "Verification check 2", "Verification check 3", "Verification check 4", "Verification check 5"],\n'
            '    "pro_tips": ["Detailed 2-sentence insider tip 1", "Detailed tip 2", "Detailed tip 3", "Detailed tip 4", "Detailed tip 5"],\n'
            '    "challenge_24h": "Concrete 3-sentence 24-hour real-world challenge telling the student exactly what to apply tomorrow and how to measure success"\n'
            "  },\n"
            '  "gift_prompts": [\n'
            '    {"title": "Gift Prompt 1 name", "when_to_use": "Exact moment to use this prompt", "prompt": "Complete detailed copy-paste prompt (65-100 words) with [BRACKETS]", "expected_output": "Exact ready-to-use deliverable"},\n'
            '    {"title": "Gift Prompt 2 name", "when_to_use": "...", "prompt": "...", "expected_output": "..."},\n'
            '    {"title": "Gift Prompt 3 name", "when_to_use": "...", "prompt": "...", "expected_output": "..."},\n'
            '    {"title": "Gift Prompt 4 name", "when_to_use": "...", "prompt": "...", "expected_output": "..."},\n'
            '    {"title": "Gift Prompt 5 name", "when_to_use": "...", "prompt": "...", "expected_output": "..."},\n'
            '    {"title": "Gift Prompt 6 name", "when_to_use": "...", "prompt": "...", "expected_output": "..."}\n'
            "  ],\n"
            '  "takeaways": ["Key mastery takeaway 1", "Key takeaway 2", "Key takeaway 3", "Key takeaway 4", "Key takeaway 5"]\n'
            "}\n"
            "CRITICAL: Write rich, substantial, deeply explained Spanish prose (NEVER echo word-count labels or 'Paso 1:' prefixes inside step strings) targeting ~2,800+ words total across the chapter so all 8 pages are completely full and every single point is thoroughly explained."
        )
        parsed = None
        for llm_model in ("gpt-4.1", "gpt-4o-mini"):
            try:
                parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=7600, temperature=0.6, model=llm_model)
                if isinstance(parsed, dict) and parsed.get("concept_sections") and parsed.get("gift_prompts"):
                    break
            except Exception:
                parsed = None

        if not isinstance(parsed, dict) or not parsed.get("concept_sections") or not parsed.get("gift_prompts"):
            fb = self._fallback_deep_chapter(course_title, topic_seed, mod)
            fb["editorial_version"] = 5
            return fb
        parsed["editorial_version"] = 5
        return parsed

    def _fallback_deep_chapter(self, course_title: str, topic_seed: str, mod: dict[str, Any]) -> dict[str, Any]:
        mt = str(mod.get("title") or "Módulo práctico")
        return {
            "intro_paragraphs": [
                f"En {mt} aprenderás a transformar procesos manuales repetitivos de {topic_seed} en flujos profesionales asistidos por inteligencia artificial, diseñados específicamente para el ritmo real de una oficina moderna.",
                "A diferencia de tutoriales teóricos, aquí trabajaremos con estructura clara: contexto de negocio, datos ordenados, instrucciones exactas y validación de resultados antes de compartir cualquier archivo con tu equipo o dirección.",
                "Al terminar estas 8 páginas contarás con dos casos reales resueltos paso a paso, un taller guiado de 15 minutos y 6 prompts regalados listos para copiar y pegar hoy mismo.",
            ],
            "concept_sections": [
                {
                    "heading": f"1. Fundamentos prácticos de {mt}",
                    "paragraphs": [
                        f"El secreto para dominar {topic_seed} con IA desde cero consiste en dividir cada necesidad de oficina en tres capas: datos de entrada limpios, lógica de cálculo o análisis, y formato de presentación final.",
                        "Cuando explicas a la IA el encabezado exacto de tus columnas y el resultado que esperas, eliminas la ambigüedad y obtienes soluciones precisas al primer intento.",
                    ],
                    "steps": [
                        "Identifica la tarea repetitiva y define qué columnas o datos intervienen.",
                        "Limpia encabezados y reemplaza datos confidenciales por etiquetas de prueba.",
                        "Redacta el prompt con Rol + Contexto + Regla exacta + Formato de salida.",
                        "Prueba la fórmula o plantilla en una copia de trabajo antes de aplicarla al archivo maestro.",
                        "Documenta el flujo exitoso en tu biblioteca personal de oficina.",
                    ],
                },
                {
                    "heading": "2. Metodología de precisión y control en la oficina",
                    "paragraphs": [
                        "Un profesional experto nunca copia a ciegas el resultado de la IA: siempre valida dos filas de muestra con cálculo manual para confirmar que los totales, signos y rangos coinciden al 100%.",
                        "Esta disciplina convierte a la IA en un copiloto confiable que multiplica tu velocidad sin arriesgar tu reputación ante clientes ni gerencia.",
                    ],
                    "steps": [
                        "Verifica rangos fijos ($A$2:$D$500) y separadores regionales (, o ;).",
                        "Comprueba casos borde: celdas vacías, duplicados y textos con espacios extra.",
                        "Pide a la IA que te explique cada parte de la fórmula o procedimiento.",
                        "Guarda una plantilla reutilizable para próximas semanas.",
                    ],
                },
            ],
            "comparison_table": [
                {"task": "Limpieza y ordenamiento de tablas", "manual": "45-60 min revisando fila por fila", "with_ai": "4 min con fórmula/guía automatizada"},
                {"task": "Creación de fórmulas complejas", "manual": "30 min buscando tutoriales y corrigiendo #VALOR!", "with_ai": "2 min con fórmula lista y explicada"},
                {"task": "Resumen ejecutivo para gerencia", "manual": "40 min redactando hallazgos manuales", "with_ai": "5 min estructurado con KPIs clave"},
                {"task": "Documentación de procesos", "manual": "Se pospone por falta de tiempo", "with_ai": "3 min con checklist reutilizable"},
            ],
            "common_mistakes": [
                {"mistake": "Pedir soluciones genéricas sin indicar encabezados ni formato de tus columnas.", "fix": "Describe siempre el nombre exacto de cada columna (A, B, C...) y un ejemplo de 2 filas."},
                {"mistake": "Pegar datos confidenciales de nómina o clientes reales en chats públicos.", "fix": "Usa datos ficticios con la misma estructura para generar la fórmula o plantilla."},
                {"mistake": "No especificar tu idioma y versión de software (Excel en español vs. inglés).", "fix": "Indica siempre: 'Dame la fórmula para Excel en español con separador de coma/punto y coma'."},
            ],
            "case_study_1": {
                "title": f"Caso Práctico #1: Automatización operativa en {mt}",
                "scenario": f"Un equipo administrativo necesita consolidar semanalmente registros de {topic_seed} provenientes de varias áreas, detectando inconsistencias y calculando totales por categoría sin errores manuales.",
                "input_example": "Col A: Fecha | Col B: Departamento | Col C: Concepto | Col D: Monto | Col E: Estado (Pagado/Pendiente)",
                "steps": [
                    "Estandarizar nombres de departamentos y formatos de fecha.",
                    "Solicitar a la IA la fórmula exacta en español para sumar montos filtrando por departamento y estado.",
                    "Añadir manejo de errores con SI.ERROR para mantener el reporte limpio.",
                    "Validar el resultado comparando 3 registros contra la suma manual.",
                ],
                "formula_or_solution": '=SI.ERROR(SUMAR.SI.CONJUNTO($D$2:$D$500, $B$2:$B$500, "Ventas", $E$2:$E$500, "Pagado"), 0)',
                "result": "Reducción de 55 minutos semanales a menos de 6 minutos, con reporte listo para enviar a gerencia.",
            },
            "case_study_2": {
                "title": f"Caso Práctico #2: Análisis ejecutivo y diagnóstico en {mt}",
                "scenario": f"La dirección solicita un diagnóstico rápido de variaciones mensuales y detección de alertas en {topic_seed} para presentar en la reunión de lunes a primera hora.",
                "input_example": "Tabla comparativa: Mes Anterior vs. Mes Actual por Sucursal, Meta y Variación %",
                "steps": [
                    "Calcular variación porcentual segura evitando divisiones por cero.",
                    "Clasificar automáticamente cada fila en 'En Meta', 'Atención' o 'Crítico'.",
                    "Pedir a la IA un resumen ejecutivo de 3 hallazgos y 3 acciones concretas.",
                    "Integrar el resumen junto al tablero principal.",
                ],
                "formula_or_solution": '=SI(B2=0, 0, (C2-B2)/B2)  |  =SI(D2>=0, "En Meta", SI(D2>=-0.1, "Atención", "Crítico"))',
                "result": "Presentación directiva preparada en 10 minutos con alertas visuales claras y cero errores de cálculo.",
            },
            "workshop": {
                "title": f"Taller Práctico Guiado: Aplica {mt} en tu trabajo real",
                "duration": "15 minutos",
                "objective": f"Construir y validar tu primera solución reutilizable de {topic_seed} lista para usar cada semana.",
                "steps": [
                    "Elige un archivo o tarea real que hagas cada semana en tu oficina.",
                    "Anota sus columnas o pasos actuales en una hoja aparte (sin datos confidenciales).",
                    "Copia uno de los prompts regalados de las siguientes páginas y rellena los [CORCHETES].",
                    "Aplica la solución en una hoja de prueba y verifica 3 casos distintos.",
                    "Guarda el resultado como plantilla maestra con fecha y versión.",
                ],
                "checklist": [
                    "Las fórmulas o pasos funcionan sin errores (#REF!, #VALOR!, #N/D).",
                    "Verifiqué al menos 3 filas contra cálculo manual.",
                    "No expuse datos confidenciales ni nombres reales de clientes.",
                    "Guardé mi prompt personalizado para reutilizarlo la próxima semana.",
                ],
                "pro_tips": [
                    "Pide siempre a la IA que te entregue primero la lógica paso a paso y luego la fórmula lista para copiar.",
                    "Si una fórmula te da error en tu computadora, pega el mensaje exacto del error y tu idioma de Excel.",
                    "Crea una pestaña llamada 'Prompts_Oficina' en tus libros clave para tener tus comandos siempre a mano.",
                ],
            },
            "gift_prompts": [
                {"title": "Generador de Fórmula Exacta en Español", "when_to_use": "Cuando sabes qué quieres calcular pero no recuerdas la función exacta.", "prompt": f"Actúa como experto senior en {topic_seed} para oficina. Tengo una tabla con columnas [COL A], [COL B], [COL C]. Necesito calcular [OBJETIVO EXACTO]. Dame la fórmula exacta para Excel en español, explícame cada argumento en lenguaje sencillo y dime qué error común evitar.", "expected_output": "Fórmula lista para pegar + explicación clara + validación de errores."},
                {"title": "Depurador Instantáneo de Errores", "when_to_use": "Cuando tu hoja muestra #N/D, #VALOR!, #REF! o resultados inesperados.", "prompt": "Actúa como auditor de hojas de cálculo. Esta fórmula me está dando el error [TIPO DE ERROR]: [PEGA TU FÓRMULA]. Mis datos tienen este formato: [DESCRIBE DATOS]. Dime por qué falla, dame la versión corregida con SI.ERROR y cómo comprobar que quedó bien.", "expected_output": "Diagnóstico preciso + fórmula corregida y protegida."},
                {"title": "Limpiador Profesional de Datos Desordenados", "when_to_use": "Al recibir listados copiados de PDF, correos o sistemas antiguos.", "prompt": "Tengo una columna con datos desordenados (espacios extra, mayúsculas mezcladas y fechas inconsistentes): [PEGA 3 EJEMPLOS]. Dame las fórmulas o pasos exactos en Excel para limpiar y estandarizar toda la columna en menos de 2 minutos.", "expected_output": "Secuencia limpia (ESPACIOS, NOMPROPIO, dividir texto o Power Query)."},
                {"title": "Arquitecto de Reporte Ejecutivo", "when_to_use": "Antes de presentar números a tu jefe, clientes o dirección.", "prompt": f"Actúa como analista financiero y experto en {topic_seed}. Con estos indicadores resumidos: [PEGA TOTALES ANONIMIZADOS], redacta un resumen ejecutivo de máximo 150 palabras con 3 hallazgos clave, 2 riesgos y 3 recomendaciones accionables.", "expected_output": "Texto ejecutivo claro, directo y listo para correo o diapositiva."},
                {"title": "Diseñador de Tabla Dinámica Paso a Paso", "when_to_use": "Cuando necesitas cruzar miles de filas en segundos sin fórmulas manuales.", "prompt": "Tengo una base de datos con las columnas [LISTA DE COLUMNAS]. Quiero responder estas 3 preguntas de negocio: [PREGUNTAS]. Indícame exactamente qué campo arrastrar a Filas, Columnas, Valores y Filtros en una Tabla Dinámica de Excel.", "expected_output": "Mapa exacto de configuración de Tabla Dinámica + gráfico sugerido."},
                {"title": "Creador de Plantilla Reutilizable Semanal", "when_to_use": "Para dejar de rehacer el mismo reporte cada lunes.", "prompt": f"Diseña la estructura completa de una plantilla reutilizable de {topic_seed} para controlar [PROCESO SEMANAL]. Indica qué pestañas crear (Datos, Cálculos, Tablero), qué columnas incluir y las 3 fórmulas principales para automatizarla.", "expected_output": "Arquitectura completa de plantilla lista para implementar en oficina."},
            ],
            "takeaways": [
                f"Dominas la estructura profesional para aplicar {mt} sin tecnicismos.",
                "Sabes transformar necesidades de oficina en prompts precisos con contexto y validación.",
                "Tienes 2 casos reales resueltos y 6 prompts regalados listos para tu trabajo diario.",
                "Aplicas buenas prácticas de verificación y privacidad antes de entregar cualquier reporte.",
            ],
        }

    # ---------- 300 DPI Color KDP PDF Builder (8 Full Visual Pages per Module) ----------

    def _build_kdp_color_pdfs(
        self,
        course: dict[str, Any],
        course_dir: Path,
        cover_art_path: Path | None,
        brand_logo_path: Path | None = None,
        module_art_map: dict[tuple[int, int], Path] | None = None,
    ) -> dict[str, str]:
        module_art_map = module_art_map or {}
        theme = COURSE_COLOR_THEMES.get(course.get("color_theme") or "executive_blue", COURSE_COLOR_THEMES["executive_blue"])
        trim = COURSE_TRIM_SIZES.get(course.get("trim_size") or "8.5x11", COURSE_TRIM_SIZES["8.5x11"])
        pw = int(round(trim["w_in"] * DPI))
        ph = int(round(trim["h_in"] * DPI))
        margin_x = int(round(0.68 * DPI))
        margin_y = int(round(0.65 * DPI))
        content_w = pw - 2 * margin_x

        primary = theme["primary"]
        accent = theme["accent"]
        soft_bg = theme["soft_bg"]
        prompt_bg = theme["prompt_bg"]
        prompt_fg = theme["prompt_fg"]
        tip_bg = theme["tip_bg"]
        tip_border = theme["tip_border"]
        ink = (28, 34, 46)
        muted = (96, 108, 126)
        warn_bg = (255, 245, 242)
        warn_border = (210, 76, 56)

        f_h1 = _load_font(int(pw * 0.040), bold=True)
        f_h2 = _load_font(int(pw * 0.027), bold=True)
        f_h3 = _load_font(int(pw * 0.0205), bold=True)
        f_body = _load_font(int(pw * 0.0185), bold=False)
        f_body_b = _load_font(int(pw * 0.0185), bold=True)
        f_small = _load_font(int(pw * 0.0145), bold=False)
        f_small_b = _load_font(int(pw * 0.0145), bold=True)
        f_mono = _load_font(int(pw * 0.0152), bold=False, mono=True)

        academy_name = str(course.get("author") or DEFAULT_ACADEMY_NAME).strip()
        interior_pages: list[Image.Image] = []

        def new_page(page_num: int | None = None, header_text: str = "") -> tuple[Image.Image, ImageDraw.ImageDraw]:
            img = Image.new("RGB", (pw, ph), (255, 255, 255))
            dr = ImageDraw.Draw(img)
            dr.rectangle([0, 0, pw, int(DPI * 0.13)], fill=primary)
            dr.rectangle([0, int(DPI * 0.13), pw, int(DPI * 0.17)], fill=accent)
            if header_text:
                dr.text((margin_x, int(DPI * 0.27)), header_text[:92], font=f_small_b, fill=muted)
                ab = dr.textbbox((0, 0), academy_name.upper(), font=f_small_b)
                dr.text((pw - margin_x - (ab[2] - ab[0]), int(DPI * 0.27)), academy_name.upper(), font=f_small_b, fill=accent)
                dr.line([margin_x, int(DPI * 0.49), pw - margin_x, int(DPI * 0.49)], fill=(224, 231, 240), width=3)
            if page_num is not None:
                dr.line([margin_x, ph - int(DPI * 0.52), pw - margin_x, ph - int(DPI * 0.52)], fill=(224, 231, 240), width=3)
                dr.text((margin_x, ph - int(DPI * 0.42)), f"{academy_name} · {course['title'][:52]}", font=f_small, fill=muted)
                num_str = str(page_num)
                nb = dr.textbbox((0, 0), num_str, font=f_small_b)
                dr.text((pw - margin_x - (nb[2] - nb[0]), ph - int(DPI * 0.42)), num_str, font=f_small_b, fill=primary)
            return img, dr

        def draw_step_list(dr: ImageDraw.ImageDraw, x: int, y: int, steps: list[str], width: int, max_y: int, max_items: int = 6) -> int:
            cy = y
            for s_idx, st in enumerate(steps[:max_items], start=1):
                if cy > max_y:
                    break
                clean_st = re.sub(r"^(?:Paso|Step)\s*\d+\s*(?:\([^)]*\))?\s*[:.-]\s*", "", str(st or "").strip(), flags=re.I)
                r = 21
                dr.ellipse([x, cy + 4, x + 2 * r, cy + 4 + 2 * r], fill=accent)
                num_s = str(s_idx)
                nb = dr.textbbox((0, 0), num_s, font=f_small_b)
                dr.text((x + r - (nb[2] - nb[0]) // 2, cy + 4 + r - (nb[3] - nb[1]) // 2 - 3), num_s, font=f_small_b, fill=(255, 255, 255))
                cy = _draw_wrapped(dr, x + 60, cy, clean_st, f_body, ink, width - 60, line_spacing=1.28, max_lines=3) + 18
            return cy

        def draw_illustration_frame(
            page_img: Image.Image,
            dr: ImageDraw.ImageDraw,
            art_path: Path | None,
            x: int,
            y: int,
            width: int,
            height: int,
            caption: str,
        ) -> int:
            if not art_path or not art_path.is_file():
                return y
            try:
                cap_h = 56
                img_h = max(180, height - cap_h)
                art = ImageOps.fit(Image.open(art_path).convert("RGB"), (width - 8, img_h - 8), method=Image.Resampling.LANCZOS)
                dr.rounded_rectangle([x, y, x + width, y + height], radius=22, fill=soft_bg, outline=accent, width=4)
                page_img.paste(art, (x + 4, y + 4))
                dr.rectangle([x + 4, y + img_h - 2, x + width - 4, y + height - 4], fill=soft_bg)
                _draw_wrapped(dr, x + 24, y + img_h + 10, caption, f_small_b, primary, width - 48, max_lines=1)
                return y + height + 24
            except Exception:
                return y

        def draw_workflow_diagram(
            dr: ImageDraw.ImageDraw,
            x: int,
            y: int,
            width: int,
            stages: list[dict[str, Any]],
        ) -> int:
            items = stages[:4]
            if len(items) < 4:
                defaults = [
                    {"step": "1", "title": "Datos Limpios", "detail": "Prepara columnas y contexto claro"},
                    {"step": "2", "title": "Prompt R-C-E-F", "detail": "Rol, columnas, exactitud y formato"},
                    {"step": "3", "title": "Validación", "detail": "Verifica 3 filas contra cálculo manual"},
                    {"step": "4", "title": "Plantilla Pro", "detail": "Guarda y reutiliza cada semana"},
                ]
                while len(items) < 4:
                    items.append(defaults[len(items)])
            gap = 34
            box_w = int((width - 3 * gap) / 4)
            box_h = 242
            for i, stg in enumerate(items):
                bx = x + i * (box_w + gap)
                dr.rounded_rectangle([bx, y, bx + box_w, y + box_h], radius=18, fill=soft_bg, outline=accent, width=3)
                dr.rounded_rectangle([bx, y, bx + box_w, y + 52], radius=18, fill=primary)
                dr.rectangle([bx, y + 32, bx + box_w, y + 52], fill=primary)
                dr.text((bx + 18, y + 12), f"PASO {stg.get('step', i + 1)}", font=f_small_b, fill=accent)
                _draw_wrapped(dr, bx + 16, y + 64, str(stg.get("title") or f"Etapa {i + 1}"), f_small_b, primary, box_w - 32, max_lines=2)
                _draw_wrapped(dr, bx + 16, y + 122, str(stg.get("detail") or ""), f_small, ink, box_w - 32, line_spacing=1.18, max_lines=3)
                if i < 3:
                    ax = bx + box_w + 4
                    ay = y + box_h // 2
                    dr.line([ax, ay, ax + gap - 12, ay], fill=accent, width=6)
                    dr.polygon([(ax + gap - 14, ay - 11), (ax + gap - 2, ay), (ax + gap - 14, ay + 11)], fill=accent)
            return y + box_h + 26

        def draw_sample_table(
            dr: ImageDraw.ImageDraw,
            x: int,
            y: int,
            width: int,
            headers: list[str],
            rows: list[list[str]],
        ) -> int:
            hdrs = [str(h) for h in (headers or []) if str(h).strip()][:5]
            if not hdrs:
                hdrs = ["Col A: Fecha", "Col B: Área", "Col C: Indicador", "Col D: Resultado"]
            rws = [list(r) for r in (rows or []) if isinstance(r, list)][:3]
            if not rws:
                rws = [
                    ["01/11/2026", "Ventas", "$18,450", "En Meta"],
                    ["08/11/2026", "Operaciones", "$14,200", "Atención"],
                    ["15/11/2026", "Finanzas", "$22,900", "En Meta"],
                ]
            n_cols = len(hdrs)
            col_w = int(width / n_cols)
            hdr_h = 58
            dr.rectangle([x, y, x + width, y + hdr_h], fill=primary)
            for ci, h in enumerate(hdrs):
                _draw_wrapped(dr, x + ci * col_w + 14, y + 14, h, f_small_b, (255, 255, 255), col_w - 24, max_lines=1)
            cy = y + hdr_h
            row_h = 62
            for ri, row in enumerate(rws):
                bg = soft_bg if ri % 2 == 0 else (255, 255, 255)
                dr.rectangle([x, cy, x + width, cy + row_h], fill=bg, outline=(210, 220, 232), width=2)
                for ci in range(n_cols):
                    val = str(row[ci]) if ci < len(row) else ""
                    if ci > 0:
                        dr.line([x + ci * col_w, cy, x + ci * col_w, cy + row_h], fill=(210, 220, 232), width=2)
                    _draw_wrapped(dr, x + ci * col_w + 14, cy + 16, val, f_small, ink, col_w - 24, max_lines=1)
                cy += row_h
            return cy + 22

        def draw_prompt_card(
            dr: ImageDraw.ImageDraw,
            x: int,
            y: int,
            width: int,
            height: int,
            num: int,
            item: dict[str, Any],
        ) -> None:
            dr.rounded_rectangle([x, y, x + width, y + height], radius=24, fill=prompt_bg, outline=accent, width=4)
            badge_text = f"PROMPT REGALADO #{num}"
            bb_p = dr.textbbox((0, 0), badge_text, font=f_small_b)
            badge_w = (bb_p[2] - bb_p[0]) + 44
            dr.rounded_rectangle([x + 30, y + 24, x + 30 + badge_w, y + 74], radius=14, fill=accent)
            dr.text((x + 52, y + 34), badge_text, font=f_small_b, fill=(255, 255, 255))
            title_x = x + 30 + badge_w + 24
            _draw_wrapped(dr, title_x, y + 30, str(item.get("title") or f"Prompt #{num}"), f_body_b, (255, 255, 255), x + width - title_x - 32, max_lines=1)
            when_str = str(item.get("when_to_use") or "Úsalo directamente en tu flujo diario de oficina.")
            cy = _draw_wrapped(dr, x + 32, y + 88, f"Cuándo usarlo: {when_str}", f_small, (175, 224, 206), width - 64, max_lines=2) + 12
            dr.line([x + 32, cy, x + width - 32, cy], fill=(42, 74, 68), width=2)
            cy += 14
            prompt_max_lines = max(4, int((y + height - cy - 74) / 46))
            _draw_wrapped(dr, x + 32, cy, str(item.get("prompt") or ""), f_mono, prompt_fg, width - 64, line_spacing=1.32, max_lines=prompt_max_lines)
            exp = str(item.get("expected_output") or "Resultado estructurado listo para aplicar en tu oficina.")
            dr.text((x + 32, y + height - 54), f"Resultado esperado: {exp[:108]}", font=f_small, fill=(140, 214, 192))

        # Page 1: Title Page (with brand logo)
        p_title, dr = new_page()
        dr.rounded_rectangle([margin_x, int(ph * 0.11), pw - margin_x, int(ph * 0.165)], radius=24, fill=soft_bg, outline=accent, width=4)
        dr.text((margin_x + 48, int(ph * 0.126)), course.get("tagline", "DE CERO A EXPERTO · EDICIÓN A COLOR").upper(), font=f_h3, fill=primary)
        cy = _draw_wrapped(dr, margin_x, int(ph * 0.21), course["title"], f_h1, primary, content_w, line_spacing=1.2)
        cy = _draw_wrapped(dr, margin_x, cy + 36, course["subtitle"], f_h2, muted, content_w, line_spacing=1.28)
        dr.rectangle([margin_x, cy + 44, margin_x + int(content_w * 0.34), cy + 58], fill=accent)

        footer_y = int(ph * 0.72)
        if brand_logo_path and brand_logo_path.is_file():
            try:
                logo_im = Image.open(brand_logo_path).convert("RGBA")
                logo_sz = int(pw * 0.16)
                logo_im.thumbnail((logo_sz, logo_sz), Image.Resampling.LANCZOS)
                box_x, box_y = margin_x, footer_y
                dr.rounded_rectangle([box_x, box_y, box_x + logo_sz + 24, box_y + logo_sz + 24], radius=24, fill=(10, 22, 36), outline=accent, width=4)
                p_title.paste(logo_im, (box_x + 12 + (logo_sz - logo_im.width) // 2, box_y + 12 + (logo_sz - logo_im.height) // 2), logo_im)
                text_x = box_x + logo_sz + 64
            except Exception:
                text_x = margin_x
        else:
            text_x = margin_x

        _draw_wrapped(
            dr,
            text_x,
            footer_y + 24,
            f"Academia / Autor: {academy_name}\nManual Oficial del Curso · Edición a Color 300 DPI\n8 páginas completas por módulo con ilustraciones y diagramas\nIncluye 6 Prompts Regalados por módulo + Banco Feyman Engine",
            f_body,
            ink,
            pw - margin_x - text_x,
            line_spacing=1.42,
        )
        interior_pages.append(p_title)

        # Page 2: Table of Contents & Learning Outcomes
        p_toc, dr = new_page(page_num=2, header_text="ÍNDICE DEL CURSO Y OBJETIVOS DE DOMINIO")
        cy = margin_y + 26
        cy = _draw_wrapped(dr, margin_x, cy, "Lo que vas a dominar en este manual", f_h2, primary, content_w) + 18
        for outcome in course.get("learning_outcomes", [])[:6]:
            dr.ellipse([margin_x, cy + 12, margin_x + 24, cy + 36], fill=accent)
            cy = _draw_wrapped(dr, margin_x + 44, cy, outcome, f_body, ink, content_w - 44, max_lines=2) + 10
        cy += 22
        dr.line([margin_x, cy, pw - margin_x, cy], fill=(220, 226, 236), width=4)
        cy += 28
        cy = _draw_wrapped(dr, margin_x, cy, "Estructura Completa del Manual (8 páginas ilustradas por módulo)", f_h2, primary, content_w) + 20
        toc_page = 3
        mods_list = course.get("modules", [])
        row_h_toc = 104 if len(mods_list) <= 6 else 88
        row_gap_toc = 16 if len(mods_list) <= 6 else 12
        for mod in mods_list:
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + row_h_toc], radius=16, fill=soft_bg)
            dr.rectangle([margin_x, cy, margin_x + 18, cy + row_h_toc], fill=accent)
            _draw_wrapped(dr, margin_x + 38, cy + 14, mod["title"], f_body_b, primary, content_w - 230, max_lines=2)
            pg_lbl = f"Págs. {toc_page}–{toc_page + 7}"
            pb = dr.textbbox((0, 0), pg_lbl, font=f_small_b)
            dr.text((pw - margin_x - 28 - (pb[2] - pb[0]), cy + (row_h_toc - 30) // 2), pg_lbl, font=f_small_b, fill=accent)
            toc_page += 8
            cy += row_h_toc + row_gap_toc
            if cy > ph - margin_y - 120:
                break
        interior_pages.append(p_toc)

        # Module Chapters: 8 Full Visual Editorial Pages per Module
        page_counter = 3
        for mod in course.get("modules", []):
            chap = mod.get("deep_chapter") if isinstance(mod.get("deep_chapter"), dict) else self._fallback_deep_chapter(course["title"], course.get("topic_seed", course["title"]), mod)
            m_idx = int(mod.get("index") or 1)
            m_title = str(mod.get("title") or f"Módulo {m_idx}")
            intro_paras = list(chap.get("intro_paragraphs") or [])
            sections = list(chap.get("concept_sections") or [])
            wf_stages = list(chap.get("workflow_diagram") or [])
            comp_rows = list(chap.get("comparison_table") or [])
            mistakes = list(chap.get("common_mistakes") or [])
            cs1 = chap.get("case_study_1") if isinstance(chap.get("case_study_1"), dict) else {}
            cs2 = chap.get("case_study_2") if isinstance(chap.get("case_study_2"), dict) else {}
            workshop = chap.get("workshop") if isinstance(chap.get("workshop"), dict) else {}
            gift_prompts = list(chap.get("gift_prompts") or [])
            takeaways = list(chap.get("takeaways") or [])
            art1 = module_art_map.get((m_idx, 1))
            art2 = module_art_map.get((m_idx, 2))
            cap1 = str(chap.get("illustration_1_caption") or f"Figura {m_idx}.1 — Esquema visual aplicado de {m_title} en la oficina moderna.")
            cap2 = str(chap.get("illustration_2_caption") or f"Figura {m_idx}.2 — Flujo real de resolución del Caso Práctico #1 asistido por IA.")

            # --- MODULE PAGE 1: Chapter Opener + Illustration #1 + Deep Intro + Competencies ---
            p1, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · INTRODUCCIÓN Y FUNDAMENTOS")
            page_counter += 1
            banner_top = margin_y + 12
            banner_h = int(ph * 0.11)
            dr.rounded_rectangle([margin_x, banner_top, pw - margin_x, banner_top + banner_h], radius=24, fill=primary)
            dr.text((margin_x + 44, banner_top + 26), f"MÓDULO {m_idx} · GUÍA PROFESIONAL PASO A PASO", font=f_small_b, fill=accent)
            _draw_wrapped(dr, margin_x + 44, banner_top + 74, m_title, f_h2, (255, 255, 255), content_w - 88, max_lines=2)

            cy = banner_top + banner_h + 24
            if art1 and art1.is_file():
                cy = draw_illustration_frame(p1, dr, art1, margin_x, cy, content_w, int(ph * 0.245), cap1)

            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + 150], radius=18, fill=soft_bg, outline=accent, width=3)
            dr.text((margin_x + 30, cy + 18), "OBJETIVO DE DOMINIO", font=f_small_b, fill=accent)
            _draw_wrapped(dr, margin_x + 30, cy + 52, str(mod.get("objective") or ""), f_body_b, primary, content_w - 60, max_lines=2)
            cy += 174

            cy = _draw_wrapped(dr, margin_x, cy, "Panorama profesional y por qué domina tu productividad", f_h3, primary, content_w) + 14
            for para in intro_paras[:3]:
                if cy > ph - margin_y - 420:
                    break
                cy = _draw_wrapped(dr, margin_x, cy, str(para), f_body, ink, content_w, line_spacing=1.30, max_lines=6) + 18

            comp_bottom = ph - margin_y - 18
            if comp_bottom - cy > 210:
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, comp_bottom], radius=20, fill=tip_bg, outline=tip_border, width=4)
                dr.text((margin_x + 34, cy + 22), "MAPA DE COMPETENCIAS QUE DOMINARÁS EN ESTE CAPÍTULO", font=f_h3, fill=tip_border)
                ky = cy + 76
                for kp in (mod.get("key_points") or takeaways)[:5]:
                    if ky > comp_bottom - 52:
                        break
                    dr.rectangle([margin_x + 34, ky + 12, margin_x + 52, ky + 30], fill=tip_border)
                    ky = _draw_wrapped(dr, margin_x + 70, ky, str(kp), f_body, ink, content_w - 104, max_lines=2) + 12
            interior_pages.append(p1)

            # --- MODULE PAGE 2: Deep Explanation Part 1 + Visual Workflow Diagram + 6 Detailed Steps + Golden Rule ---
            p2, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · EXPLICACIÓN PROFUNDA (PARTE 1)")
            page_counter += 1
            sec1 = sections[0] if len(sections) > 0 and isinstance(sections[0], dict) else {"heading": "Metodología paso a paso", "paragraphs": [mod.get("summary", "")], "steps": mod.get("key_points", [])}
            cy = margin_y + 18
            cy = _draw_wrapped(dr, margin_x, cy, str(sec1.get("heading") or "1. Fundamentos Técnicos"), f_h2, primary, content_w, max_lines=2) + 12
            dr.rectangle([margin_x, cy, margin_x + 280, cy + 10], fill=accent)
            cy += 30
            for para in (sec1.get("paragraphs") or [])[:3]:
                cy = _draw_wrapped(dr, margin_x, cy, str(para), f_body, ink, content_w, line_spacing=1.30, max_lines=6) + 18

            # Visual 4-Stage Workflow Diagram
            cy = draw_workflow_diagram(dr, margin_x, cy + 4, content_w, wf_stages)

            # Step-by-step box sized cleanly above the Golden Rule box
            note_h = 300
            steps_bottom = ph - margin_y - note_h - 36
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, steps_bottom], radius=22, fill=soft_bg, outline=accent, width=3)
            dr.text((margin_x + 36, cy + 24), "PROCEDIMIENTO DETALLADO PASO A PASO EN LA OFICINA", font=f_h3, fill=primary)
            draw_step_list(dr, margin_x + 36, cy + 80, list(sec1.get("steps") or []), content_w - 72, steps_bottom - 56, max_items=6)

            # Bottom Golden Implementation Note
            note_top = steps_bottom + 22
            note_text = str(
                sec1.get("implementation_note")
                or "Regla de oro de oficina: antes de automatizar o delegar un cálculo a la IA, estandariza tus encabezados, valida el primer resultado contra una muestra real y documenta tu prompt ganador para reutilizarlo cada semana sin empezar desde cero."
            )
            dr.rounded_rectangle([margin_x, note_top, pw - margin_x, ph - margin_y - 18], radius=20, fill=tip_bg, outline=tip_border, width=4)
            dr.text((margin_x + 34, note_top + 22), "REGLA DE ORO DE IMPLEMENTACIÓN EN OFICINA", font=f_small_b, fill=tip_border)
            _draw_wrapped(dr, margin_x + 34, note_top + 60, note_text, f_body, ink, content_w - 68, line_spacing=1.26, max_lines=4)
            interior_pages.append(p2)

            # --- MODULE PAGE 3: Section 2 + 5-Row Before/After Table + 4 Common Mistakes ---
            p3, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · FLUJO PROFESIONAL Y ERRORES COMUNES")
            page_counter += 1
            sec2 = sections[1] if len(sections) > 1 and isinstance(sections[1], dict) else {"heading": "Aplicación en oficina y buenas prácticas", "paragraphs": [mod.get("summary", "")], "steps": []}
            cy = margin_y + 18
            cy = _draw_wrapped(dr, margin_x, cy, str(sec2.get("heading") or "2. Aplicación Avanzada"), f_h2, primary, content_w, max_lines=2) + 18
            for para in (sec2.get("paragraphs") or [])[:2]:
                cy = _draw_wrapped(dr, margin_x, cy, str(para), f_body, ink, content_w, line_spacing=1.30, max_lines=6) + 16

            # Comparison table: Before vs With AI (up to 5 rows)
            cy += 10
            dr.text((margin_x, cy), "COMPARATIVA REAL: MÉTODO TRADICIONAL VS. CON IA", font=f_h3, fill=primary)
            cy += 50
            col1_w = int(content_w * 0.28)
            col2_w = int(content_w * 0.36)
            col3_w = content_w - col1_w - col2_w
            hdr_h = 62
            dr.rectangle([margin_x, cy, pw - margin_x, cy + hdr_h], fill=primary)
            dr.text((margin_x + 18, cy + 16), "TAREA DE OFICINA", font=f_small_b, fill=(255, 255, 255))
            dr.text((margin_x + col1_w + 18, cy + 16), "MÉTODO MANUAL", font=f_small_b, fill=(255, 255, 255))
            dr.text((margin_x + col1_w + col2_w + 18, cy + 16), "CON IA + FLUJO PRO", font=f_small_b, fill=accent)
            cy += hdr_h
            for r_idx, row in enumerate(comp_rows[:5]):
                row_h = 138
                bg = soft_bg if r_idx % 2 == 0 else (255, 255, 255)
                dr.rectangle([margin_x, cy, pw - margin_x, cy + row_h], fill=bg, outline=(215, 224, 236), width=2)
                _draw_wrapped(dr, margin_x + 16, cy + 12, str(row.get("task") or ""), f_small_b, primary, col1_w - 28, line_spacing=1.20, max_lines=3)
                _draw_wrapped(dr, margin_x + col1_w + 16, cy + 12, str(row.get("manual") or ""), f_small, muted, col2_w - 28, line_spacing=1.20, max_lines=3)
                _draw_wrapped(dr, margin_x + col1_w + col2_w + 16, cy + 12, str(row.get("with_ai") or ""), f_small_b, ink, col3_w - 28, line_spacing=1.20, max_lines=3)
                cy += row_h

            # Common Mistakes box (up to 4)
            cy += 26
            err_bottom = ph - margin_y - 18
            if err_bottom - cy > 220:
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, err_bottom], radius=22, fill=warn_bg, outline=warn_border, width=4)
                dr.text((margin_x + 34, cy + 22), "ERRORES COMUNES EN OFICINA Y CÓMO EVITARLOS", font=f_h3, fill=warn_border)
                ey = cy + 76
                for mk in mistakes[:4]:
                    if ey > err_bottom - 88:
                        break
                    ey = _draw_wrapped(dr, margin_x + 34, ey, f"Error frecuente: {mk.get('mistake', '')}", f_body_b, warn_border, content_w - 68, max_lines=2) + 4
                    ey = _draw_wrapped(dr, margin_x + 54, ey, f"Solución pro: {mk.get('fix', '')}", f_body, ink, content_w - 88, max_lines=2) + 16
            interior_pages.append(p3)

            # --- MODULE PAGE 4: Real Office Case Study #1 + Illustration #2 + Formula Breakdown ---
            p4, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · CASO REAL DE OFICINA #1")
            page_counter += 1
            cy = margin_y + 14
            cs_tag = "CASO REAL DE OFICINA #1"
            cs_bb = dr.textbbox((0, 0), cs_tag, font=f_small_b)
            cs_w = (cs_bb[2] - cs_bb[0]) + 52
            dr.rounded_rectangle([margin_x, cy, margin_x + cs_w, cy + 54], radius=14, fill=accent)
            dr.text((margin_x + 26, cy + 12), cs_tag, font=f_small_b, fill=(255, 255, 255))
            cy += 68
            cy = _draw_wrapped(dr, margin_x, cy, str(cs1.get("title") or "Caso Práctico #1"), f_h2, primary, content_w, max_lines=2) + 16

            if art2 and art2.is_file():
                cy = draw_illustration_frame(p4, dr, art2, margin_x, cy, content_w, int(ph * 0.21), cap2)

            # Scenario box
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + 320], radius=18, fill=soft_bg, outline=accent, width=3)
            dr.text((margin_x + 30, cy + 18), "ESCENARIO REAL DE OFICINA", font=f_small_b, fill=primary)
            _draw_wrapped(dr, margin_x + 30, cy + 54, str(cs1.get("scenario") or ""), f_body, ink, content_w - 60, line_spacing=1.24, max_lines=4)
            cy += 340

            # Input Data bar
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + 132], radius=16, fill=(244, 247, 252), outline=(186, 198, 218), width=3)
            dr.text((margin_x + 30, cy + 16), "ESTRUCTURA DE DATOS / COLUMNAS DE ENTRADA", font=f_small_b, fill=muted)
            _draw_wrapped(dr, margin_x + 30, cy + 50, str(cs1.get("input_example") or ""), f_mono, ink, content_w - 60, max_lines=2)
            cy += 152

            # Steps
            cy = _draw_wrapped(dr, margin_x, cy, "Resolución paso a paso", f_h3, primary, content_w) + 12
            cy = draw_step_list(dr, margin_x, cy, list(cs1.get("steps") or []), content_w, ph - margin_y - 540, max_items=5)
            cy += 12

            # Prompt + AI Deliverable dark card
            sol_h = 330
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + sol_h], radius=20, fill=prompt_bg, outline=accent, width=4)
            dr.text((margin_x + 30, cy + 18), "PROMPT EXACTO A LA IA + RESULTADO QUE TE ENTREGA", font=f_small_b, fill=accent)
            f_end = _draw_wrapped(dr, margin_x + 30, cy + 56, str(cs1.get("formula_or_solution") or ""), f_mono, prompt_fg, content_w - 60, line_spacing=1.26, max_lines=4)
            bd1 = str(cs1.get("formula_breakdown") or "Cada instrucción indica a la IA exactamente qué limpiar, calcular y entregarte listo para usar.")
            _draw_wrapped(dr, margin_x + 30, f_end + 12, f"Cómo funciona y qué verificar: {bd1}", f_small, (175, 224, 206), content_w - 60, line_spacing=1.24, max_lines=3)
            cy += sol_h + 20

            # Result banner filling cleanly to bottom
            res_bottom = ph - margin_y - 18
            if res_bottom - cy > 110:
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, res_bottom], radius=18, fill=tip_bg, outline=tip_border, width=4)
                dr.text((margin_x + 30, cy + 18), "RESULTADO E IMPACTO MEDIBLE EN LA OFICINA", font=f_small_b, fill=tip_border)
                _draw_wrapped(dr, margin_x + 30, cy + 54, str(cs1.get("result") or ""), f_body_b, ink, content_w - 60, max_lines=3)
            interior_pages.append(p4)

            # --- MODULE PAGE 5: Real Office Case Study #2 + Visual Excel Sample Table + Breakdown + Adaptation ---
            p5, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · CASO REAL DE OFICINA #2")
            page_counter += 1
            cy = margin_y + 14
            cs_tag2 = "CASO REAL DE OFICINA #2 (INTERMEDIO A EXPERTO)"
            cs_bb2 = dr.textbbox((0, 0), cs_tag2, font=f_small_b)
            cs_w2 = (cs_bb2[2] - cs_bb2[0]) + 52
            dr.rounded_rectangle([margin_x, cy, margin_x + cs_w2, cy + 54], radius=14, fill=accent)
            dr.text((margin_x + 26, cy + 12), cs_tag2, font=f_small_b, fill=(255, 255, 255))
            cy += 68
            cy = _draw_wrapped(dr, margin_x, cy, str(cs2.get("title") or "Caso Práctico #2"), f_h2, primary, content_w, max_lines=2) + 16

            # Scenario box
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + 350], radius=18, fill=soft_bg, outline=accent, width=3)
            dr.text((margin_x + 30, cy + 18), "ESCENARIO EJECUTIVO REAL", font=f_small_b, fill=primary)
            _draw_wrapped(dr, margin_x + 30, cy + 54, str(cs2.get("scenario") or ""), f_body, ink, content_w - 60, line_spacing=1.24, max_lines=5)
            cy += 372

            # Visual Sample Data Table
            dr.text((margin_x, cy), "TABLA DE DATOS DE MUESTRA (ESTRUCTURA REAL)", font=f_small_b, fill=muted)
            cy += 40
            cy = draw_sample_table(
                dr,
                margin_x,
                cy,
                content_w,
                list(cs2.get("sample_table_headers") or []),
                list(cs2.get("sample_table_rows") or []),
            )

            # Steps
            cy = _draw_wrapped(dr, margin_x, cy, "Resolución paso a paso", f_h3, primary, content_w) + 12
            cy = draw_step_list(dr, margin_x, cy, list(cs2.get("steps") or []), content_w, ph - margin_y - 720, max_items=5)
            cy += 14

            # Prompt + AI Deliverable dark card
            sol_h2 = 330
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + sol_h2], radius=20, fill=prompt_bg, outline=accent, width=4)
            dr.text((margin_x + 30, cy + 18), "PROMPT EXACTO A LA IA + ENTREGABLE AUTOMATIZADO", font=f_small_b, fill=accent)
            f_end2 = _draw_wrapped(dr, margin_x + 30, cy + 56, str(cs2.get("formula_or_solution") or ""), f_mono, prompt_fg, content_w - 60, line_spacing=1.26, max_lines=4)
            bd2 = str(cs2.get("formula_breakdown") or "La IA procesa el archivo subido y te entrega el resultado listo para descargar o pegar en Excel en segundos.")
            _draw_wrapped(dr, margin_x + 30, f_end2 + 12, f"Qué te entrega la IA y cómo aplicarlo: {bd2}", f_small, (175, 224, 206), content_w - 60, line_spacing=1.24, max_lines=3)
            cy += sol_h2 + 20

            # Result banner
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + 165], radius=18, fill=tip_bg, outline=tip_border, width=4)
            dr.text((margin_x + 30, cy + 16), "RESULTADO E IMPACTO EN EL NEGOCIO", font=f_small_b, fill=tip_border)
            _draw_wrapped(dr, margin_x + 30, cy + 50, str(cs2.get("result") or ""), f_body_b, ink, content_w - 60, max_lines=2)
            cy += 185

            # Adaptation Tip filling cleanly to bottom
            adapt_bottom = ph - margin_y - 18
            if adapt_bottom - cy > 110:
                adapt_txt = str(
                    cs2.get("adaptation_tip")
                    or "Cómo adaptarlo a tu área: reemplaza únicamente los nombres de columnas y criterios de filtro por tus indicadores de Ventas, Finanzas, RRHH o Logística manteniendo intacta la lógica."
                )
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, adapt_bottom], radius=18, fill=soft_bg, outline=primary, width=3)
                dr.text((margin_x + 30, cy + 18), "CÓMO ADAPTAR ESTE CASO A TU DEPARTAMENTO", font=f_small_b, fill=primary)
                _draw_wrapped(dr, margin_x + 30, cy + 52, adapt_txt, f_body, ink, content_w - 60, line_spacing=1.28, max_lines=3)
            interior_pages.append(p5)

            # --- MODULE PAGE 6: Guided Workshop + 5-Item Checklist + 5 Pro Tips + 24h Challenge ---
            p6, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · TALLER PRÁCTICO, PRO TIPS Y RETO 24H")
            page_counter += 1
            cy = margin_y + 16
            ws_dur = str(workshop.get("duration") or "20 minutos")
            cy = _draw_wrapped(dr, margin_x, cy, str(workshop.get("title") or f"Taller Práctico — Módulo {m_idx}"), f_h2, primary, content_w, max_lines=2) + 10
            dr.text((margin_x, cy), f"Duración: {ws_dur} · Entregable: {str(workshop.get('objective') or '')[:86]}", font=f_small_b, fill=accent)
            cy += 48
            cy = draw_step_list(dr, margin_x, cy, list(workshop.get("steps") or []), content_w, int(ph * 0.43), max_items=6)
            cy += 16

            # Checklist (5 items)
            chk_items = list(workshop.get("checklist") or [])[:5]
            chk_h = min(430, 88 + len(chk_items) * 68)
            dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + chk_h], radius=20, fill=soft_bg, outline=primary, width=4)
            dr.text((margin_x + 34, cy + 20), "CHECKLIST DE VERIFICACIÓN ANTES DE ENTREGAR", font=f_h3, fill=primary)
            ky = cy + 74
            for chk in chk_items:
                if ky > cy + chk_h - 48:
                    break
                dr.rectangle([margin_x + 34, ky + 8, margin_x + 64, ky + 38], outline=accent, width=4)
                ky = _draw_wrapped(dr, margin_x + 82, ky, str(chk), f_body, ink, content_w - 116, max_lines=2) + 10
            cy += chk_h + 22

            # 5 Pro Tips (snug above 24h Challenge box)
            chal_h = 250
            tip_bottom = ph - margin_y - chal_h - 32
            if tip_bottom - cy > 220:
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, tip_bottom], radius=20, fill=tip_bg, outline=tip_border, width=4)
                dr.text((margin_x + 34, cy + 20), "CONSEJOS DE EXPERTO (PRO TIPS DE OFICINA)", font=f_h3, fill=tip_border)
                ty = cy + 74
                for tip in (workshop.get("pro_tips") or [mod.get("pro_tip", "")])[:5]:
                    if ty > tip_bottom - 56:
                        break
                    dr.ellipse([margin_x + 34, ty + 12, margin_x + 52, ty + 30], fill=tip_border)
                    ty = _draw_wrapped(dr, margin_x + 68, ty, str(tip), f_body, ink, content_w - 102, line_spacing=1.26, max_lines=3) + 12

            # 24-Hour Office Challenge box filling cleanly to bottom
            chal_top = tip_bottom + 20
            chal_txt = str(
                workshop.get("challenge_24h")
                or f"Mañana a primera hora abre un archivo real relacionado con {m_title}, aplica uno de los 6 prompts regalados de las páginas siguientes y cronometra cuántos minutos ahorraste frente a tu método anterior."
            )
            dr.rounded_rectangle([margin_x, chal_top, pw - margin_x, ph - margin_y - 18], radius=20, fill=primary, outline=accent, width=4)
            dr.text((margin_x + 34, chal_top + 22), "RETO DE APLICACIÓN INMEDIATA EN 24 HORAS", font=f_small_b, fill=accent)
            _draw_wrapped(dr, margin_x + 34, chal_top + 60, chal_txt, f_body, (255, 255, 255), content_w - 68, line_spacing=1.30, max_lines=4)
            interior_pages.append(p6)

            # --- MODULE PAGE 7: Gift Prompts 1–3 ---
            p7, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · PROMPTS REGALADOS PARA OFICINA (1–3)")
            page_counter += 1
            cy = margin_y + 16
            cy = _draw_wrapped(dr, margin_x, cy, f"Prompts Regalados — Módulo {m_idx} (Parte 1 de 2)", f_h2, primary, content_w) + 10
            dr.text((margin_x, cy), "Copia, reemplaza los campos en [CORCHETES] y pega directamente en ChatGPT, Gemini o Copilot.", font=f_small, fill=muted)
            cy += 52
            avail_h = ph - margin_y - cy - 18
            card_gap = 26
            card_h = int((avail_h - 2 * card_gap) / 3)
            for p_i in range(3):
                item = gift_prompts[p_i] if p_i < len(gift_prompts) else {"title": f"Prompt de Oficina #{p_i + 1}", "prompt": mod.get("prompt_box", "")}
                draw_prompt_card(dr, margin_x, cy, content_w, card_h, p_i + 1, item)
                cy += card_h + card_gap
            interior_pages.append(p7)

            # --- MODULE PAGE 8: Gift Prompts 4–6 + Module Mastery Summary ---
            p8, dr = new_page(page_num=page_counter, header_text=f"MÓDULO {m_idx} · PROMPTS REGALADOS (4–6) Y RESUMEN")
            page_counter += 1
            cy = margin_y + 16
            cy = _draw_wrapped(dr, margin_x, cy, f"Prompts Regalados — Módulo {m_idx} (Parte 2 de 2)", f_h2, primary, content_w) + 18
            card_h2 = 635
            for p_i in range(3, 6):
                item = gift_prompts[p_i] if p_i < len(gift_prompts) else {"title": f"Prompt de Oficina #{p_i + 1}", "prompt": mod.get("prompt_box", "")}
                draw_prompt_card(dr, margin_x, cy, content_w, card_h2, p_i + 1, item)
                cy += card_h2 + 22

            sum_bottom = ph - margin_y - 18
            if sum_bottom - cy > 200:
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, sum_bottom], radius=20, fill=soft_bg, outline=accent, width=4)
                dr.text((margin_x + 34, cy + 20), f"RESUMEN EJECUTIVO DE DOMINIO · MÓDULO {m_idx}", font=f_h3, fill=primary)
                sy = cy + 72
                for tk in takeaways[:5]:
                    if sy > sum_bottom - 48:
                        break
                    dr.ellipse([margin_x + 34, sy + 10, margin_x + 52, sy + 28], fill=accent)
                    sy = _draw_wrapped(dr, margin_x + 68, sy, str(tk), f_small_b, ink, content_w - 102, max_lines=2) + 8
            interior_pages.append(p8)

        # Bonus Cheat Sheet Pages (both inside the manual and as standalone bonus PDF)
        cheat_pages: list[Image.Image] = []
        prompts = list(course.get("cheat_sheet_prompts") or [])
        per_page = 4
        for chunk_idx in range(0, max(1, len(prompts)), per_page):
            chunk = prompts[chunk_idx : chunk_idx + per_page]
            p_cs, dr = new_page(page_num=page_counter, header_text="ANEXO · BANCO MAESTRO DE PROMPTS REGALADOS")
            page_counter += 1
            cy = margin_y + 24
            if chunk_idx == 0:
                cy = _draw_wrapped(dr, margin_x, cy, "Anexo Bonus: Banco Feyman Engine de Prompts Regalados", f_h2, primary, content_w) + 26
            for item in chunk:
                card_h = int((ph - margin_y - cy - 100) / max(1, len(chunk)))
                card_h = max(340, min(520, card_h))
                dr.rounded_rectangle([margin_x, cy, pw - margin_x, cy + card_h - 24], radius=22, fill=soft_bg, outline=accent, width=3)
                dr.text((margin_x + 34, cy + 22), f"[{item.get('category', 'Oficina').upper()}]  {item.get('title', '')}", font=f_body_b, fill=primary)
                _draw_wrapped(dr, margin_x + 34, cy + 84, item.get("prompt", ""), f_mono, ink, content_w - 68, line_spacing=1.35, max_lines=5)
                cy += card_h
            interior_pages.append(p_cs)
            cheat_pages.append(p_cs)

        # Pad to even page count for KDP print
        if len(interior_pages) % 2 == 1:
            p_notes, dr = new_page(page_num=page_counter, header_text="NOTAS DEL ESTUDIANTE")
            cy = margin_y + 40
            cy = _draw_wrapped(dr, margin_x, cy, "Tus notas y prompts propios de oficina", f_h2, primary, content_w) + 40
            while cy < ph - margin_y - 80:
                dr.line([margin_x, cy, pw - margin_x, cy], fill=(215, 222, 232), width=3)
                cy += 95
            interior_pages.append(p_notes)

        # Front Cover (with PC Plus Academy Logo + Course Topic Artwork)
        front_cover = self._render_front_cover(course, pw, ph, theme, cover_art_path, brand_logo_path=brand_logo_path)
        front_web_path = course_dir / "portada_web.png"
        front_cover.resize((1200, int(1200 * ph / pw)), Image.Resampling.LANCZOS).save(front_web_path, "PNG")

        # Full KDP Wrap-Around Cover (Back + Spine + Front + 0.125" bleed)
        total_pages = len(interior_pages)
        spine_in = max(0.06, total_pages * SPINE_PER_PAGE_COLOR_IN)
        bleed_px = int(round(KDP_BLEED_IN * DPI))
        spine_px = int(round(spine_in * DPI))
        wrap_w = bleed_px + pw + spine_px + pw + bleed_px
        wrap_h = bleed_px + ph + bleed_px
        wrap_img = Image.new("RGB", (wrap_w, wrap_h), primary)
        wrap_img.paste(front_cover, (bleed_px + pw + spine_px, bleed_px))
        back_cover = self._render_back_cover(course, pw, ph, theme, brand_logo_path=brand_logo_path)
        wrap_img.paste(back_cover, (bleed_px, bleed_px))

        # Save PDFs
        interior_pdf = course_dir / "manual_curso_kdp_300dpi.pdf"
        cover_pdf = course_dir / "portada_kdp_300dpi.pdf"
        complete_pdf = course_dir / "libro_completo_300dpi.pdf"
        prompts_pdf = course_dir / "hoja_prompts_oficina.pdf"
        sales_txt = course_dir / "copy_venta_web.txt"

        interior_pages[0].save(interior_pdf, "PDF", resolution=DPI, save_all=True, append_images=interior_pages[1:])
        wrap_img.save(cover_pdf, "PDF", resolution=DPI)
        front_cover.save(complete_pdf, "PDF", resolution=DPI, save_all=True, append_images=interior_pages)
        if cheat_pages:
            cheat_pages[0].save(prompts_pdf, "PDF", resolution=DPI, save_all=True, append_images=cheat_pages[1:])

        sales_content = (
            f"TÍTULO: {course['title']}\n"
            f"SUBTÍTULO: {course['subtitle']}\n"
            f"ACADEMIA: {academy_name}\n"
            f"NIVEL: {course['level']} | FORMATO: Manual PDF KDP a Color ({total_pages} págs, 8 págs/módulo) + Videocurso 1080p ({course['duration_minutes']}+ min)\n\n"
            f"=== DESCRIPCIÓN PARA PÁGINA DE VENTA / AMAZON KDP ===\n{course.get('description', '')}\n\n"
            f"=== LO QUE APRENDERÁS ===\n"
            + "\n".join(f"- {o}" for o in course.get("learning_outcomes", []))
            + "\n\n=== TEMARIO ===\n"
            + "\n".join(f"{m['index']}. {m['title']} — {m['objective']}" for m in course.get("modules", []))
            + "\n\n=== PALABRAS CLAVE SEO / KDP ===\n"
            + ", ".join(course.get("keywords", []))
            + "\n"
        )
        sales_txt.write_text(sales_content, encoding="utf-8")

        quiz_files = {}
        try:
            quiz_files = self._build_quizzes_and_tests_files(course, course_dir)
        except Exception as exc:
            print(f"[ai_courses] Warning generating quizzes/tests: {exc}")

        return {
            "portada_web_png": front_web_path.name,
            "manual_kdp_pdf": interior_pdf.name,
            "portada_kdp_pdf": cover_pdf.name,
            "libro_completo_pdf": complete_pdf.name,
            "hoja_prompts_pdf": prompts_pdf.name if prompts_pdf.is_file() else "",
            "copy_venta_txt": sales_txt.name,
            **quiz_files,
        }

    def generate_quizzes_and_tests(self, course_id: str, owner: str) -> dict[str, Any]:
        course = self.get_course(course_id, owner)
        if not course:
            raise KeyError("Curso no encontrado")
        course_dir = self.courses_dir / course_id
        course_dir.mkdir(parents=True, exist_ok=True)
        quiz_files = self._build_quizzes_and_tests_files(course, course_dir)
        files = dict(course.get("files") or {})
        files.update(quiz_files)
        course["files"] = files
        self._save_course(course)
        return course

    def _build_quizzes_and_tests_files(self, course: dict[str, Any], course_dir: Path) -> dict[str, str]:
        lang_name = "Spanish" if str(course.get("language") or "es").lower() != "en" else "English"
        course_title = str(course.get("title") or course.get("topic_seed") or "Curso IA")
        modules = course.get("modules") or []

        mods_summary = []
        for m in modules:
            mods_summary.append({
                "index": m.get("index"),
                "title": m.get("title"),
                "objective": m.get("objective"),
                "key_points": (m.get("key_points") or [])[:4],
                "office_example": m.get("office_example", ""),
            })

        system_prompt = (
            "You are an expert instructional designer creating challenging, thought-provoking practical assessments "
            "for TensorTech Academy. The goal is to make the student THINK, ANALYZE REAL SCENARIOS, and APPLY what they learned "
            "(NOT trivial memorization!). Return ONLY valid JSON with no markdown fences."
        )
        user_prompt = (
            f"Create a complete assessment & practical test package in {lang_name} for this course:\n"
            f"- Course Title: {course_title}\n"
            f"- Modules: {json.dumps(mods_summary, ensure_ascii=False)}\n\n"
            "Return JSON with this EXACT structure:\n"
            "{\n"
            '  "passing_score_pct": 70,\n'
            '  "module_quizzes": [\n'
            "    {\n"
            '      "module_index": 1,\n'
            '      "module_title": "Module title",\n'
            '      "questions": [\n'
            "        {\n"
            '          "question": "Scenario-based critical thinking question testing real application",\n'
            '          "options": ["Option A", "Option B", "Option C", "Option D"],\n'
            '          "correct_index": 0,\n'
            '          "explanation": "Clear 2-sentence explanation of WHY this option is right and why the others fail"\n'
            "        }\n"
            "      ],\n"
            '      "practical_form": {\n'
            '        "title": "Formulario Práctico: Caso Real del Módulo",\n'
            '        "scenario": "Realistic problem the student must solve by writing their own prompt, plan, or decision (45-70 words)",\n'
            '        "prompt_question": "What exact steps, prompt, or solution would you write here?",\n'
            '        "rubric": ["Self-check criterion 1", "Self-check criterion 2", "Self-check criterion 3"],\n'
            '        "model_solution": "Strong example solution the student can compare against AFTER writing their own answer"\n'
            "      }\n"
            "    }\n"
            "  ]\n"
            "}\n"
            "RULES: Generate 1 entry in module_quizzes for EVERY module listed above, with EXACTLY 3 thought-provoking multiple-choice questions "
            "and 1 open-response practical_form per module. Vary correct_index across 0, 1, 2, 3."
        )

        quiz_data = None
        for llm_model in ("gpt-4.1", "gpt-4o-mini"):
            try:
                parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=6500, temperature=0.55, model=llm_model)
                if isinstance(parsed, dict) and parsed.get("module_quizzes"):
                    quiz_data = parsed
                    break
            except Exception:
                quiz_data = None

        if not quiz_data:
            quiz_data = {
                "passing_score_pct": 70,
                "module_quizzes": [
                    {
                        "module_index": m.get("index", i + 1),
                        "module_title": str(m.get("title") or f"Módulo {i + 1}"),
                        "questions": [
                            {
                                "question": f"En '{m.get('title', 'este módulo')}', ¿cuál es el paso más importante antes de usar la salida de una IA en un entorno real?",
                                "options": [
                                    "Copiar y pegar sin revisar porque la IA nunca se equivoca",
                                    "Validar 2–3 datos clave, proteger información confidencial y verificar el resultado",
                                    "Evitar dar contexto para que la IA adivine",
                                    "Usar el mismo prompt genérico sin mencionar el formato esperado"
                                ],
                                "correct_index": 1,
                                "explanation": "Toda salida de IA debe validarse brevemente y proteger siempre los datos sensibles antes de aplicarla."
                            }
                        ],
                        "practical_form": {
                            "title": f"Reto Práctico — {m.get('title', f'Módulo {i + 1}')}",
                            "scenario": str(m.get("exercise") or f"Aplica lo visto en {m.get('title', 'este módulo')} a un caso real de tu trabajo o día a día."),
                            "prompt_question": "Redacta el prompt exacto o plan paso a paso que aplicarías:",
                            "rubric": ["Define rol y contexto claros", "Indica el formato de salida exacto", "Incluye un paso de verificación humana"],
                            "model_solution": str(m.get("prompt_box") or "Define Rol + Contexto + Tarea + Formato y valida 2 cifras antes de entregar.")
                        }
                    }
                    for i, m in enumerate(modules)
                ]
            }

        quiz_json_path = course_dir / "cuestionarios_test.json"
        quiz_json_path.write_text(json.dumps(quiz_data, ensure_ascii=False, indent=2), encoding="utf-8")

        # Build self-contained interactive HTML Quiz + Practical Test Form
        import html as _html
        quiz_json_inline = json.dumps(quiz_data, ensure_ascii=False).replace("</", "<\\/")
        safe_title = _html.escape(course_title)
        eval_html = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Evaluación y Test Práctico — {safe_title}</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #090D16; color: #F8FAFC; line-height: 1.6; padding: 32px 20px 80px; }}
    .wrap {{ max-width: 860px; margin: 0 auto; }}
    .hero {{ background: #151C2E; border: 1px solid rgba(56,189,248,0.3); border-radius: 18px; padding: 28px; margin-bottom: 24px; }}
    .kicker {{ color: #38BDF8; font-size: 11px; font-weight: 800; letter-spacing: 2px; text-transform: uppercase; margin-bottom: 6px; }}
    h1 {{ font-size: 24px; margin-bottom: 8px; }}
    .meta {{ color: #94A3B8; font-size: 13.5px; display: flex; flex-wrap: wrap; gap: 18px; margin-top: 10px; }}
    .mod-card {{ background: #151C2E; border: 1px solid rgba(148,163,184,0.16); border-radius: 16px; padding: 24px; margin-bottom: 22px; }}
    .mod-title {{ font-size: 18px; font-weight: 800; color: #38BDF8; margin-bottom: 16px; border-bottom: 1px solid rgba(148,163,184,0.14); padding-bottom: 10px; }}
    .q-block {{ margin-bottom: 20px; padding: 16px; background: #0B1120; border-radius: 12px; border: 1px solid rgba(148,163,184,0.12); }}
    .q-text {{ font-weight: 700; margin-bottom: 10px; font-size: 14.5px; }}
    .opt {{ display: flex; align-items: flex-start; gap: 10px; padding: 9px 12px; border-radius: 9px; margin-bottom: 6px; cursor: pointer; border: 1px solid transparent; transition: all 0.15s; font-size: 13.5px; color: #CBD5E1; }}
    .opt:hover {{ background: rgba(56,189,248,0.08); border-color: rgba(56,189,248,0.25); }}
    .opt.correct {{ background: rgba(16,185,129,0.16); border-color: #10B981; color: #A7F3D0; }}
    .opt.wrong {{ background: rgba(239,68,68,0.14); border-color: #EF4444; color: #FCA5A5; }}
    .exp {{ margin-top: 10px; padding: 10px 12px; border-radius: 8px; background: rgba(56,189,248,0.09); border-left: 3px solid #38BDF8; font-size: 13px; color: #E2E8F0; display: none; }}
    .form-box {{ margin-top: 18px; padding: 18px; background: linear-gradient(145deg, #10182C, #0B1120); border: 1px solid rgba(129,140,248,0.32); border-radius: 12px; }}
    .form-box h4 {{ color: #818CF8; font-size: 14.5px; margin-bottom: 8px; }}
    textarea {{ width: 100%; background: #090D16; border: 1px solid rgba(148,163,184,0.25); color: #F8FAFC; border-radius: 10px; padding: 12px; font-family: inherit; font-size: 13.5px; margin: 10px 0; }}
    .rubric {{ margin: 10px 0; font-size: 13px; color: #CBD5E1; }}
    .rubric label {{ display: flex; align-items: center; gap: 8px; margin-bottom: 5px; cursor: pointer; }}
    .sol-box {{ display: none; margin-top: 12px; padding: 12px; background: rgba(16,185,129,0.1); border: 1px solid rgba(16,185,129,0.35); border-radius: 9px; font-size: 13px; color: #D1FAE5; white-space: pre-wrap; }}
    .btn {{ display: inline-flex; align-items: center; gap: 8px; padding: 11px 20px; border-radius: 10px; font-weight: 700; font-size: 14px; border: none; cursor: pointer; }}
    .btn-primary {{ background: linear-gradient(135deg, #4F46E5, #0284C7); color: #fff; }}
    .btn-sec {{ background: #1E293B; color: #E2E8F0; border: 1px solid rgba(148,163,184,0.25); font-size: 12.5px; padding: 7px 13px; }}
    .result-bar {{ display: none; margin-top: 24px; padding: 24px; border-radius: 16px; background: #151C2E; border: 2px solid #38BDF8; text-align: center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="hero">
      <div class="kicker">TensorTech Academy · Evaluación y Formularios Prácticos</div>
      <h1>{safe_title}</h1>
      <p style="color:#94A3B8;font-size:14px;">Resuelve cada pregunta pensando en escenarios reales y completa los formularios prácticos para comprobar tu dominio.</p>
      <div class="meta">
        <span>🎯 Mínimo aprobatorio: <strong>{int(quiz_data.get('passing_score_pct') or 70)}%</strong></span>
        <span>⏱ Tiempo transcurrido: <strong id="clock">0m 00s</strong></span>
      </div>
    </div>
    <div id="quizRoot"></div>
    <div style="text-align:center;margin-top:24px;">
      <button class="btn btn-primary" onclick="gradeQuiz()">Calificar Evaluación y Ver Retroalimentación</button>
    </div>
    <div id="resultBar" class="result-bar"></div>
  </div>
  <script>
    const DATA = {quiz_json_inline};
    let secs = 0;
    setInterval(() => {{
      secs++;
      const m = Math.floor(secs / 60), s = secs % 60;
      document.getElementById('clock').textContent = m + 'm ' + String(s).padStart(2,'0') + 's';
    }}, 1000);

    const root = document.getElementById('quizRoot');
    DATA.module_quizzes.forEach((mq, mi) => {{
      const card = document.createElement('div');
      card.className = 'mod-card';
      let html = `<div class="mod-title">Módulo ${{mq.module_index}}: ${{mq.module_title}}</div>`;
      (mq.questions || []).forEach((q, qi) => {{
        const qid = `q_${{mi}}_${{qi}}`;
        html += `<div class="q-block" id="${{qid}}"><div class="q-text">${{qi + 1}}. ${{q.question}}</div>`;
        (q.options || []).forEach((opt, oi) => {{
          html += `<label class="opt" id="${{qid}}_o_${{oi}}"><input type="radio" name="${{qid}}" value="${{oi}}" /><span>${{opt}}</span></label>`;
        }});
        html += `<div class="exp" id="${{qid}}_exp"><strong>Explicación:</strong> ${{q.explanation || ''}}</div></div>`;
      }});
      if (mq.practical_form) {{
        const pf = mq.practical_form;
        const sid = `sol_${{mi}}`;
        html += `<div class="form-box">
          <h4>✍️ ${{pf.title || 'Formulario Práctico'}}</h4>
          <p style="font-size:13.5px;color:#CBD5E1;margin-bottom:8px;">${{pf.scenario || ''}}</p>
          <p style="font-size:13px;font-weight:700;color:#38BDF8;">${{pf.prompt_question || 'Escribe tu solución:'}}</p>
          <textarea rows="4" placeholder="Escribe aquí tu respuesta, análisis o prompt antes de ver la solución modelo..."></textarea>
          <div class="rubric"><strong>Autoevaluación (marca lo que incluiste):</strong>${{(pf.rubric || []).map(r => `<label><input type="checkbox" /> <span>${{r}}</span></label>`).join('')}}</div>
          <button type="button" class="btn btn-sec" onclick="const e=document.getElementById('${{sid}}'); e.style.display=e.style.display==='block'?'none':'block';">Ver solución modelo de referencia</button>
          <div class="sol-box" id="${{sid}}">${{pf.model_solution || ''}}</div>
        </div>`;
      }}
      card.innerHTML = html;
      root.appendChild(card);
    }});

    function gradeQuiz() {{
      let total = 0, right = 0;
      DATA.module_quizzes.forEach((mq, mi) => {{
        (mq.questions || []).forEach((q, qi) => {{
          total++;
          const qid = `q_${{mi}}_${{qi}}`;
          const chosen = document.querySelector(`input[name="${{qid}}"]:checked`);
          (q.options || []).forEach((_, oi) => {{
            const el = document.getElementById(`${{qid}}_o_${{oi}}`);
            el.classList.remove('correct', 'wrong');
            if (oi === q.correct_index) el.classList.add('correct');
            else if (chosen && Number(chosen.value) === oi) el.classList.add('wrong');
          }});
          if (chosen && Number(chosen.value) === q.correct_index) right++;
          document.getElementById(`${{qid}}_exp`).style.display = 'block';
        }});
      }});
      const pct = total ? Math.round((right / total) * 100) : 0;
      const pass = pct >= (DATA.passing_score_pct || 70);
      const bar = document.getElementById('resultBar');
      bar.style.display = 'block';
      bar.style.borderColor = pass ? '#10B981' : '#F59E0B';
      bar.innerHTML = `<h2 style="color:${{pass ? '#34D399' : '#FBBF24'}};margin-bottom:8px;">${{pass ? '🎉 ¡Evaluación Aprobada!' : '📚 Sigue practicando'}} — ${{pct}}%</h2>
        <p style="color:#CBD5E1;">Aciertos: <strong>${{right}} de ${{total}}</strong> · Tiempo: <strong>${{document.getElementById('clock').textContent}}</strong></p>
        <p style="color:#94A3B8;font-size:13px;margin-top:8px;">Revisa las explicaciones arriba y compara tus formularios prácticos con la solución modelo.</p>`;
      bar.scrollIntoView({{ behavior: 'smooth' }});
    }}
  </script>
</body>
</html>"""

        eval_html_path = course_dir / "evaluacion_interactiva.html"
        eval_html_path.write_text(eval_html, encoding="utf-8")
        return {
            "evaluacion_html": eval_html_path.name,
            "cuestionarios_json": quiz_json_path.name,
        }

    def _render_front_cover(
        self,
        course: dict[str, Any],
        pw: int,
        ph: int,
        theme: dict[str, Any],
        cover_art_path: Path | None,
        brand_logo_path: Path | None = None,
    ) -> Image.Image:
        primary = theme["primary"]
        accent = theme["accent"]
        academy_name = str(course.get("author") or DEFAULT_ACADEMY_NAME).strip()
        img = Image.new("RGB", (pw, ph), primary)
        dr = ImageDraw.Draw(img)
        margin = int(pw * 0.075)

        f_badge = _load_font(int(pw * 0.022), bold=True)
        f_brand = _load_font(int(pw * 0.028), bold=True)
        f_title = _load_font(int(pw * 0.052), bold=True)
        f_sub = _load_font(int(pw * 0.026), bold=False)
        f_author = _load_font(int(pw * 0.024), bold=True)
        f_small = _load_font(int(pw * 0.018), bold=True)

        # Top Brand Header Band (PC Plus Academy Logo + Badge)
        header_h = int(ph * 0.145)
        dr.rectangle([0, 0, pw, header_h], fill=(9, 20, 34))
        dr.rectangle([0, header_h - 10, pw, header_h], fill=accent)

        logo_end_x = margin
        if brand_logo_path and brand_logo_path.is_file():
            try:
                logo_im = Image.open(brand_logo_path).convert("RGBA")
                logo_box = int(header_h * 0.78)
                logo_im.thumbnail((logo_box, logo_box), Image.Resampling.LANCZOS)
                lx = margin
                ly = (header_h - 10 - logo_im.height) // 2
                # Subtle glowing frame behind logo
                dr.rounded_rectangle([lx - 10, ly - 10, lx + logo_im.width + 10, ly + logo_im.height + 10], radius=22, fill=(10, 22, 36), outline=accent, width=4)
                img.paste(logo_im, (lx, ly), logo_im)
                logo_end_x = lx + logo_im.width + 46
            except Exception:
                logo_end_x = margin

        dr.text((logo_end_x, int(header_h * 0.22)), academy_name.upper(), font=f_brand, fill=(255, 255, 255))
        dr.text((logo_end_x, int(header_h * 0.54)), course.get("tagline", "DE CERO A EXPERTO · EDICIÓN A COLOR").upper(), font=f_badge, fill=accent)

        # Title & Subtitle
        cy = _draw_wrapped(dr, margin, header_h + int(ph * 0.038), course["title"], f_title, (255, 255, 255), pw - 2 * margin, line_spacing=1.15, max_lines=3)
        _draw_wrapped(dr, margin, cy + 28, course["subtitle"], f_sub, (220, 236, 248), pw - 2 * margin, line_spacing=1.24, max_lines=3)

        # Center Course-Specific Artwork Frame (the former green hollow box)
        art_top = int(ph * 0.42)
        art_bottom = int(ph * 0.855)
        art_w = pw - 2 * margin
        art_h = art_bottom - art_top
        if cover_art_path and cover_art_path.is_file():
            try:
                art = ImageOps.fit(Image.open(cover_art_path).convert("RGB"), (art_w, art_h), method=Image.Resampling.LANCZOS)
                # Rounded mask for sleek editorial look
                mask = Image.new("L", (art_w, art_h), 0)
                mdr = ImageDraw.Draw(mask)
                mdr.rounded_rectangle([0, 0, art_w, art_h], radius=34, fill=255)
                img.paste(art, (margin, art_top), mask)
                dr.rounded_rectangle([margin, art_top, pw - margin, art_bottom], radius=34, outline=accent, width=10)
            except Exception:
                dr.rounded_rectangle([margin, art_top, pw - margin, art_bottom], radius=34, fill=theme["slide_card"], outline=accent, width=10)
        else:
            dr.rounded_rectangle([margin, art_top, pw - margin, art_bottom], radius=34, fill=theme["slide_card"], outline=accent, width=10)

        # Bottom Footer Band with PC Plus Academy stamp & Bonus badge
        foot_top = int(ph * 0.895)
        dr.rectangle([0, foot_top, pw, ph], fill=(9, 20, 34))
        dr.rectangle([0, foot_top, pw, foot_top + 8], fill=accent)
        dr.text((margin, foot_top + int((ph - foot_top) * 0.30)), f"{academy_name} · Manual Oficial", font=f_author, fill=(255, 255, 255))
        bonus_lbl = "8 PÁGS/MÓDULO · +36 PROMPTS REGALADOS"
        bb = dr.textbbox((0, 0), bonus_lbl, font=f_small)
        dr.text((pw - margin - (bb[2] - bb[0]), foot_top + int((ph - foot_top) * 0.36)), bonus_lbl, font=f_small, fill=accent)
        return img

    def _render_back_cover(
        self,
        course: dict[str, Any],
        pw: int,
        ph: int,
        theme: dict[str, Any],
        brand_logo_path: Path | None = None,
    ) -> Image.Image:
        primary = theme["primary"]
        accent = theme["accent"]
        academy_name = str(course.get("author") or DEFAULT_ACADEMY_NAME).strip()
        img = Image.new("RGB", (pw, ph), primary)
        dr = ImageDraw.Draw(img)
        margin = int(pw * 0.09)
        f_h2 = _load_font(int(pw * 0.036), bold=True)
        f_body = _load_font(int(pw * 0.022), bold=False)
        f_small = _load_font(int(pw * 0.017), bold=False)

        dr.rectangle([0, 0, pw, int(DPI * 0.22)], fill=(9, 20, 34))
        dr.rectangle([0, int(DPI * 0.22), pw, int(DPI * 0.26)], fill=accent)

        if brand_logo_path and brand_logo_path.is_file():
            try:
                logo_im = Image.open(brand_logo_path).convert("RGBA")
                sz = int(pw * 0.14)
                logo_im.thumbnail((sz, sz), Image.Resampling.LANCZOS)
                lx = pw - margin - logo_im.width
                ly = int(ph * 0.055)
                dr.rounded_rectangle([lx - 10, ly - 10, lx + logo_im.width + 10, ly + logo_im.height + 10], radius=20, fill=(10, 22, 36), outline=accent, width=4)
                img.paste(logo_im, (lx, ly), logo_im)
            except Exception:
                pass

        cy = _draw_wrapped(dr, margin, int(ph * 0.10), course["title"], f_h2, (255, 255, 255), pw - 2 * margin - int(pw * 0.18), max_lines=3)
        cy = _draw_wrapped(dr, margin, cy + 44, course.get("back_blurb") or course.get("description", ""), f_body, (226, 236, 250), pw - 2 * margin, max_lines=7)
        cy += 48
        dr.text((margin, cy), "INCLUYE:", font=f_h2, fill=accent)
        cy += 90
        for outcome in course.get("learning_outcomes", [])[:5]:
            dr.ellipse([margin, cy + 12, margin + 22, cy + 34], fill=accent)
            cy = _draw_wrapped(dr, margin + 42, cy, outcome, f_body, (240, 246, 255), pw - 2 * margin - 42, max_lines=2) + 18

        dr.text((margin, ph - margin - 60), f"{academy_name} · Edición a Color 300 DPI", font=f_small, fill=(210, 228, 244))

        # KDP ISBN Barcode Safe Zone (bottom-right of back cover)
        bw, bh = int(2.0 * DPI), int(1.2 * DPI)
        bx = pw - margin - bw
        by = ph - margin - bh
        dr.rectangle([bx, by, bx + bw, by + bh], fill=(255, 255, 255))
        dr.text((bx + 40, by + bh // 2 - 20), "ISBN / KDP BARCODE", font=f_small, fill=(140, 140, 140))
        return img

    # ---------- Synchronized Slide Deck + OmniVoice Narration (speed=1.0) + SRT ----------

    def _build_default_module_slides(
        self,
        mod: dict[str, Any],
        total_mods: int,
        tagline: str = "CURSO IA",
    ) -> list[dict[str, Any]]:
        m_idx = int(mod.get("index") or 1)
        title = str(mod.get("title") or f"Módulo {m_idx}").strip()
        objective = str(mod.get("objective") or f"Dominar {title} en tu trabajo diario.").strip()
        summary = str(mod.get("summary") or f"En este módulo aprenderás paso a paso cómo aplicar {title} en tareas reales de oficina.").strip()
        key_points = [str(k).strip() for k in (mod.get("key_points") or []) if str(k).strip()][:4]
        if len(key_points) < 3:
            key_points = [
                "Qué herramientas de IA usar hoy (ChatGPT, Claude, Gemini o Copilot) según el tipo de archivo",
                "Cómo subir o pegar datos anonimizados y pedirle a la IA ideas de análisis, fórmulas o macros",
                "Cómo aplicar el resultado en tu hoja o documento y verificarlo en menos de 30 segundos",
                "Errores típicos que debes evitar para no entregar datos incorrectos",
            ]
        office_example = str(mod.get("office_example") or "Transforma una tarea manual repetitiva en un flujo asistido por IA en pocos minutos.").strip()
        prompt_title = str(mod.get("prompt_title") or "Prompt Feyman Engine").strip()
        prompt_box = str(mod.get("prompt_box") or "").strip()
        pro_tip = str(mod.get("pro_tip") or "Protege siempre los datos confidenciales de tu empresa antes de pegarlos en cualquier herramienta de IA.").strip()
        exercise = str(mod.get("exercise") or f"Toma una tarea real de esta semana relacionada con {title} y aplica el prompt de este módulo.").strip()

        kp_spoken = ". ".join(key_points)
        slides = [
            {
                "kind": "concept",
                "kicker": f"MÓDULO {m_idx} DE {total_mods}",
                "title": title,
                "bullets": [
                    f"Objetivo práctico: {objective}",
                    summary[:175],
                    "Enfoque IA-First: delega lo repetitivo a la IA y enfócate en validar y decidir",
                ],
                "code_box": "",
                "badge": tagline[:24] or "CONCEPTO",
                "narration": (
                    f"Bienvenido al módulo {m_idx}: {title}. En esta clase no nos vamos a quedar en teoría ni en resúmenes rápidos; "
                    f"vamos a ver exactamente cómo funciona esto en el día a día. Nuestro objetivo es concreto: {objective} "
                    f"{summary} La idea central es que dejes de hacer trabajo mecánico paso por paso y aprendas a usar la inteligencia artificial como tu analista personal."
                ),
            },
            {
                "kind": "tools_workflow",
                "kicker": f"MÓDULO {m_idx} · HERRAMIENTAS Y CÓMO USARLAS",
                "title": "Herramientas reales y flujo paso a paso",
                "bullets": [
                    "ChatGPT / Claude / Gemini: sube tu archivo .xlsx o .csv y pide limpieza, análisis o fórmulas",
                    "Microsoft 365 Copilot y complementos IA: úsalos directo dentro de la hoja para generar columnas y resúmenes",
                    "Paso 1 a 3: anonimiza datos sensibles, pide ideas de análisis y solicita el entregable listo",
                    "Verificación rápida: revisa totales, filas muestra y formato antes de compartir",
                ],
                "code_box": "",
                "badge": "PASO A PASO",
                "narration": (
                    f"¿Qué herramientas concretas puedes usar para {title} y cómo se aplican? Tienes dos caminos principales. "
                    f"Primero, los asistentes externos como ChatGPT con análisis de datos, Claude o Gemini: simplemente subes tu archivo de Excel o CSV con datos anonimizados, "
                    f"le explicas qué columnas tienes y le pides tanto ideas de análisis como las fórmulas, gráficos o macros ya construidas. "
                    f"Segundo, los complementos integrados como Microsoft 365 Copilot o extensiones de IA directamente dentro de Excel, que te permiten pedir resúmenes, "
                    f"clasificaciones y nuevas columnas sin salir de tu hoja. Siempre sigue tres pasos: prepara y limpia encabezados, da contexto claro a la IA, y verifica tres resultados al azar antes de entregar."
                ),
            },
            {
                "kind": "key_points",
                "kicker": f"MÓDULO {m_idx} · APLICACIÓN PRÁCTICA",
                "title": f"Cómo aplicarlo sin errores en {title}"[:68],
                "bullets": key_points,
                "code_box": "",
                "badge": "CLAVES",
                "narration": (
                    f"Para que la inteligencia artificial te dé ideas realmente útiles y resultados exactos en lugar de respuestas genéricas, "
                    f"aplica estas claves prácticas: {kp_spoken}. Recuerda que si le pides primero a la IA que te proponga tres formas distintas de analizar tu tabla, "
                    f"ella misma te dará ideas de indicadores, alertas y gráficos que quizá no habías considerado."
                ),
            },
            {
                "kind": "office_case",
                "kicker": f"MÓDULO {m_idx} · CASO REAL DE OFICINA",
                "title": "Ejemplo completo: Antes vs. Con IA",
                "bullets": [
                    office_example[:180],
                    "Entrada: archivo real de oficina con columnas desordenadas o repetitivas",
                    "Salida con IA: tabla limpia, fórmula verificada y resumen listo para dirección",
                ],
                "code_box": "",
                "badge": "CASO REAL",
                "narration": (
                    f"Veamos cómo se aplica todo esto en un caso real de oficina de principio a fin. {office_example} "
                    f"Fíjate en la diferencia: en lugar de perder una hora buscando menús escondidos o peleando con errores de sintaxis, "
                    f"le entregas el contexto a la IA, le pides que te explique paso a paso qué fórmula o macro genera y obtienes un entregable listo en minutos."
                ),
            },
            {
                "kind": "prompt",
                "kicker": f"MÓDULO {m_idx} · PROMPT LISTO PARA COPIAR",
                "title": prompt_title,
                "bullets": [],
                "code_box": prompt_box,
                "badge": "COPIA Y PEGA",
                "narration": (
                    f"En pantalla tienes el prompt exacto que puedes copiar y pegar hoy mismo para {prompt_title}. "
                    f"Fíjate en su estructura: primero le asignas un rol experto, luego describes tus columnas y tu objetivo, y al final le pides un formato concreto de salida. "
                    f"Solo reemplaza lo que está entre corchetes con tus propios datos: {prompt_box}"
                ) if prompt_box else f"Recuerda guardar la plantilla de {prompt_title} para reutilizarla cada semana adaptando tus columnas y objetivos.",
            },
            {
                "kind": "action",
                "kicker": f"MÓDULO {m_idx} · CONSEJO PRO Y RETO PRÁCTICO",
                "title": "Aplícalo hoy mismo en tu oficina",
                "bullets": [
                    f"Pro Tip: {pro_tip}",
                    f"Reto guiado (5 min): {exercise}",
                    "Guarda tus mejores prompts en una biblioteca personal para reutilizarlos cada semana",
                ],
                "code_box": "",
                "badge": "ACCIÓN",
                "narration": (
                    f"Para cerrar este módulo y asegurarte de que este conocimiento se convierta en hábito, guarda este consejo profesional: {pro_tip} "
                    f"Y ahora te propongo un reto práctico de cinco minutos que puedes hacer hoy mismo: {exercise} "
                    f"Al terminar, guarda el prompt que mejor te funcionó para reutilizarlo cada semana."
                ),
            },
        ]
        return slides

    def _normalize_slides_list(
        self,
        raw_slides: Any,
        mod: dict[str, Any],
        total_mods: int,
        tagline: str = "CURSO IA",
    ) -> list[dict[str, Any]]:
        if not isinstance(raw_slides, list) or len(raw_slides) < 3:
            return []
        m_idx = int(mod.get("index") or 1)
        valid_kinds = {"concept", "tools_workflow", "key_points", "office_case", "prompt", "action"}
        cleaned: list[dict[str, Any]] = []
        for s_idx, raw in enumerate(raw_slides[:8], start=1):
            if not isinstance(raw, dict):
                continue
            narration = re.sub(r"[*_#`]+", "", str(raw.get("narration") or "")).strip()
            narration = re.sub(r"\s+", " ", narration).strip()
            if len(narration.split()) < 18:
                continue
            kind = str(raw.get("kind") or "").strip().lower()
            if kind not in valid_kinds:
                kind = "prompt" if str(raw.get("code_box") or "").strip() else "concept"
            title = str(raw.get("title") or mod.get("title") or f"Módulo {m_idx} · Parte {s_idx}").strip()[:110]
            kicker = str(raw.get("kicker") or f"MÓDULO {m_idx} DE {total_mods}").strip()[:72]
            bullets = [
                re.sub(r"[*_#`]+", "", str(b)).strip()
                for b in (raw.get("bullets") or [])
                if str(b).strip()
            ][:5]
            code_box = str(raw.get("code_box") or "").strip()
            if kind == "prompt" and not code_box:
                code_box = str(mod.get("prompt_box") or "").strip()
            if not code_box and len(bullets) < 2:
                # Never allow a sparse 1-bullet slide; enrich from module metadata
                fallback_extra = [
                    str(mod.get("objective") or "").strip(),
                    str(mod.get("summary") or "").strip()[:170],
                    str(mod.get("pro_tip") or "").strip()[:170],
                ]
                for ex in fallback_extra:
                    if ex and ex not in bullets and len(bullets) < 3:
                        bullets.append(ex)
            badge = str(raw.get("badge") or (tagline[:22] if s_idx == 1 else "CLAVE")).strip()[:26]
            cleaned.append({
                "kind": kind,
                "kicker": kicker,
                "title": title,
                "bullets": [] if code_box else (bullets or [str(mod.get("objective") or title)]),
                "code_box": code_box,
                "badge": badge,
                "narration": narration,
            })
        return cleaned if len(cleaned) >= 4 else []

    def _split_module_into_synced_slides(
        self,
        course: dict[str, Any],
        mod: dict[str, Any],
        total_mods: int,
    ) -> list[dict[str, Any]]:
        m_idx = int(mod.get("index") or 1)
        lang_name = "Spanish" if course.get("language") != "en" else "English"
        existing_script = str(mod.get("narration_script") or "").strip()
        # Rich, deeply explanatory target: ~760 words per module (~4.0-4.5 min of natural teaching)
        target_words = max(720, len(existing_script.split())) if existing_script else 760
        tagline = str(course.get("tagline") or "CURSO IA").strip()

        # Pull rich teaching material from the already-expanded 8-page manual chapter (deep_chapter)!
        expanded = mod.get("deep_chapter") if isinstance(mod.get("deep_chapter"), dict) else (
            mod.get("expanded_manual") if isinstance(mod.get("expanded_manual"), dict) else {}
        )
        manual_context = ""
        if expanded:
            ctx_parts = []
            if expanded.get("intro_paragraphs"):
                ctx_parts.append("Intro: " + " ".join(str(x) for x in expanded["intro_paragraphs"][:3])[:950])
            if expanded.get("workflow_diagram"):
                ctx_parts.append("Workflow Steps: " + json.dumps(expanded["workflow_diagram"][:5], ensure_ascii=False)[:1000])
            if expanded.get("concept_sections"):
                ctx_parts.append("Deep Concepts: " + json.dumps(expanded["concept_sections"][:2], ensure_ascii=False)[:1600])
            if expanded.get("case_study_1"):
                ctx_parts.append("Real Case 1: " + json.dumps(expanded["case_study_1"], ensure_ascii=False)[:1100])
            if expanded.get("common_mistakes"):
                ctx_parts.append("Common Mistakes: " + json.dumps(expanded["common_mistakes"][:4], ensure_ascii=False)[:750])
            if expanded.get("workshop"):
                ctx_parts.append("Workshop: " + json.dumps(expanded["workshop"], ensure_ascii=False)[:850])
            if expanded.get("gift_prompts"):
                ctx_parts.append("Prompts: " + json.dumps(expanded["gift_prompts"][:2], ensure_ascii=False)[:850])
            manual_context = "\n".join(ctx_parts)

        topic_seed = str(course.get("topic_seed") or course.get("title") or "IA Aplicada")
        system_prompt = (
            "You are a master university-grade practical instructor (Feynman clarity) and video course director for TensorTech Academy "
            "creating a deeply explanatory, hands-on video lesson (NOT a superficial summary!). "
            f"Stay 100% faithful to the actual course topic ({topic_seed}). Explain EVERY point inside the module clearly: "
            "WHAT it is, WHY it works, WHICH exact modern AI tools/apps to open, HOW to execute step-by-step, "
            "HOW to apply it to a concrete real-world scenario, and HOW to verify results safely. "
            "Every visual slide must align 1:1 with the exact spoken narration. Return ONLY valid JSON with no markdown fences."
        )
        user_prompt = (
            f"Create an in-depth, practical 6-slide video lesson for Module {m_idx} of {total_mods} in {lang_name}.\n"
            f"- Course Title: {course.get('title', '')}\n"
            f"- Module Title: {mod.get('title', '')}\n"
            f"- Objective: {mod.get('objective', '')}\n"
            f"- Summary: {mod.get('summary', '')}\n"
            f"- Key Points: {json.dumps(mod.get('key_points', []), ensure_ascii=False)}\n"
            f"- Office Example: {mod.get('office_example', '')}\n"
            f"- Prompt Title: {mod.get('prompt_title', '')}\n"
            f"- Prompt Box: {mod.get('prompt_box', '')}\n"
            f"- Pro Tip: {mod.get('pro_tip', '')}\n"
            f"- Exercise: {mod.get('exercise', '')}\n"
            + (f"\n- FULL EXPANDED MANUAL CHAPTER MATERIAL (use these concrete tools, steps, cases and details!):\n{manual_context}\n" if manual_context else "")
            + f"\n- Target combined narration length across all 6 slides: ~{target_words} to {target_words + 140} spoken words (~115–155 words PER SLIDE!).\n\n"
            "Return JSON with this exact structure (EXACTLY 6 slides):\n"
            "{\n"
            '  "slides": [\n'
            '    {"kind": "concept", "kicker": "MÓDULO X DE Y · CONCEPTO", "title": "...", "bullets": ["bullet 1", "bullet 2", "bullet 3"], "code_box": "", "badge": "CONCEPTO", "narration": "115-145 words deeply explaining WHAT this is, WHY it matters, and the real problem it solves."},\n'
            '    {"kind": "tools_workflow", "kicker": "MÓDULO X · HERRAMIENTAS Y PASO A PASO", "title": "...", "bullets": ["Paso 1: ...", "Paso 2: ...", "Paso 3: ...", "Paso 4: ..."], "code_box": "", "badge": "PASO A PASO", "narration": "130-165 words naming WHICH exact AI tools/add-ins to use, HOW to open/upload files or activate them, and walking through each step concretely."},\n'
            '    {"kind": "key_points", "kicker": "MÓDULO X · CÓMO APLICARLO CON IA", "title": "...", "bullets": ["bullet 1", "bullet 2", "bullet 3", "bullet 4"], "code_box": "", "badge": "CLAVES IA", "narration": "125-155 words teaching HOW to ask the AI for ideas, formulas, charts or automation, and HOW to verify the output without errors."},\n'
            '    {"kind": "office_case", "kicker": "MÓDULO X · CASO REAL DE OFICINA", "title": "...", "bullets": ["Situación inicial: ...", "Qué se le pide a la IA: ...", "Resultado aplicado: ...", "Ahorro real: ..."], "code_box": "", "badge": "CASO REAL", "narration": "130-165 words walking through a concrete real-world office example with specific columns/data, exact AI interaction, and final result."},\n'
            '    {"kind": "prompt", "kicker": "MÓDULO X · PROMPT LISTO PARA USAR", "title": "...", "bullets": [], "code_box": "EXACT COMPLETE COPY-PASTE PROMPT WITH [PLACEHOLDERS]", "badge": "COPIA Y PEGA", "narration": "115-145 words reading/explaining WHY each part of this prompt works, what to replace in the brackets, and what output you will get."},\n'
            '    {"kind": "action", "kicker": "MÓDULO X · ERRORES, PRO TIPS Y RETO", "title": "...", "bullets": ["Error común a evitar: ...", "Pro Tip experto: ...", "Reto práctico (5 min): ..."], "code_box": "", "badge": "ACCIÓN", "narration": "110-140 words warning about real mistakes, giving an insider tip, and guiding the student through a 5-minute hands-on practice."}\n'
            "  ]\n"
            "}\n"
            "STRICT PEDAGOGICAL RULES:\n"
            "1. NEVER write vague 1-sentence summaries like 'Aprender a integrar herramientas de IA en Excel'. EXPLAIN HOW IT ACTUALLY WORKS.\n"
            "2. Every non-prompt slide MUST have 3 to 4 concrete, informative bullets (never 1 sparse bullet!).\n"
            "3. Each slide's 'narration' MUST be 110–165 spoken words, talking strictly about what is on THAT slide in warm, natural, clear spoken Spanish (or course language). NO markdown (*, #, `), NO stage directions.\n"
            "4. Mention real tools and workflows (ChatGPT, Claude, Gemini, Microsoft 365 Copilot, Excel add-ins/formulas/VBA) and explain how to ask the AI for ideas and apply them."
        )
        for model_name in ("gpt-4.1", "gpt-4o-mini"):
            try:
                parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=5400, temperature=0.55, model=model_name)
                slides = self._normalize_slides_list((parsed or {}).get("slides"), mod, total_mods, tagline)
                if slides and len(slides) >= 5:
                    return slides
            except Exception:
                continue
        return self._build_default_module_slides(mod, total_mods, tagline)

    def _ensure_module_slides(
        self,
        course: dict[str, Any],
        mod: dict[str, Any],
        total_mods: int,
    ) -> list[dict[str, Any]]:
        tagline = str(course.get("tagline") or "CURSO IA").strip()
        existing_slides = self._normalize_slides_list(mod.get("slides"), mod, total_mods, tagline)
        is_v2_deep = int(mod.get("video_slides_version") or 0) >= 3
        avg_words = (
            sum(len(str(s.get("narration") or "").split()) for s in existing_slides) / max(1, len(existing_slides))
            if existing_slides else 0
        )
        if existing_slides and is_v2_deep and avg_words >= 75:
            # Check if the user manually edited narration_script so it diverged from stored slides
            joined = re.sub(r"\s+", " ", " ".join(s["narration"] for s in existing_slides)).strip()
            current_script = re.sub(r"\s+", " ", str(mod.get("narration_script") or "")).strip()
            if not current_script or current_script == joined:
                mod["slides"] = existing_slides
                return existing_slides
        slides = self._split_module_into_synced_slides(course, mod, total_mods)
        mod["slides"] = slides
        mod["video_slides_version"] = 3
        mod["narration_script"] = " ".join(s["narration"] for s in slides).strip()
        return slides

    def _pad_wav_to_exact_duration(self, src_wav: Path, out_wav: Path, exact_dur: float) -> None:
        cmd = [
            "ffmpeg", "-y",
            "-i", str(src_wav),
            "-af", f"apad,atrim=0:{exact_dur:.6f}",
            "-ar", "44100",
            "-ac", "2",
            "-c:a", "pcm_s16le",
            str(out_wav),
        ]
        subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=True)

    def _synthesize_course_audio(
        self,
        course_id: str,
        owner: str,
        course: dict[str, Any],
        course_dir: Path,
        gpu_id: int,
    ) -> tuple[list[dict[str, Any]], Path, float]:
        profiles = self.voice_profiles_fn(owner)
        profile = next((p for p in profiles if p.get("id") == course.get("voice_profile_id")), None)
        if not profile:
            profile = profiles[0] if profiles else None
        if not profile:
            raise RuntimeError("No hay ninguna voz guardada en tu Biblioteca de Voces. Clona y guarda una voz primero.")

        voice_type = str(profile.get("voice_type") or "clone")
        ref_path = None
        ref_text = str(profile.get("reference_text") or "").strip()
        if voice_type != "design":
            ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile.get("reference_id") or "")
            if not ref_path or not ref_path.is_file():
                raise RuntimeError(f"La referencia de audio de la voz '{profile.get('name')}' no se encontró.")

        audio_dir = course_dir / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        modules = course.get("modules", [])
        total_mods = max(1, len(modules))

        # Ensure every module has 1:1 synchronized slides before synthesizing audio
        self._update_course(
            course_id,
            phase="synthesizing_voice",
            progress=40,
            message="Alineando guiones por diapositiva para sincronización exacta 1:1…",
        )
        all_module_slides: list[list[dict[str, Any]]] = []
        for idx, mod in enumerate(modules):
            if self._is_cancelled(course_id):
                return [], course_dir / "subtitulos.srt", 0.0
            slides = self._ensure_module_slides(course, mod, total_mods)
            all_module_slides.append(slides)

        # Persist synchronized slides back to course & plan.json
        total_words = sum(len(str(m.get("narration_script") or "").split()) for m in modules)
        course["modules"] = modules
        course["total_words"] = total_words
        self._update_course(course_id, modules=modules, total_words=total_words)
        try:
            (course_dir / "plan.json").write_text(json.dumps(course, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

        total_slides = max(1, sum(len(s) for s in all_module_slides))
        done_slides = 0

        results: list[dict[str, Any]] = []
        srt_entries: list[str] = []
        srt_idx = 1
        cursor_sec = 0.0

        omni_py = str(self.omnivoice_runtime_dir / ".venv" / "bin" / "python")
        env = os.environ.copy()
        env.update({"CUDA_VISIBLE_DEVICES": str(int(gpu_id)), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})

        for idx, (mod, slides) in enumerate(zip(modules, all_module_slides)):
            if self._is_cancelled(course_id):
                return results, course_dir / "subtitulos.srt", cursor_sec
            slide_audios: list[dict[str, Any]] = []
            mod_exact_dur = 0.0

            for s_idx, slide in enumerate(slides, start=1):
                if self._is_cancelled(course_id):
                    return results, course_dir / "subtitulos.srt", cursor_sec
                pct = 41 + int(25 * done_slides / total_slides)
                self._update_course(
                    course_id,
                    phase="synthesizing_voice",
                    progress=pct,
                    message=f"Narrando Módulo {idx + 1}/{total_mods} · Diapositiva {s_idx}/{len(slides)} con OmniVoice ({profile.get('name')}, speed=1.0)…",
                )
                script = str(slide.get("narration") or "").strip()
                txt_file = audio_dir / f"mod_{idx + 1:02d}_s{s_idx:02d}.txt"
                raw_wav = audio_dir / f"mod_{idx + 1:02d}_s{s_idx:02d}.wav"
                sync_wav = audio_dir / f"mod_{idx + 1:02d}_s{s_idx:02d}_sync.wav"
                prev_script = txt_file.read_text(encoding="utf-8") if txt_file.is_file() else ""
                reuse_existing = (
                    prev_script == script
                    and raw_wav.is_file()
                    and raw_wav.stat().st_size > 10000
                    and _probe_duration(raw_wav) > 0.3
                )
                txt_file.write_text(script, encoding="utf-8")

                if not reuse_existing:
                    if voice_type == "design":
                        inst_file = audio_dir / f"mod_{idx + 1:02d}_s{s_idx:02d}_inst.txt"
                        inst_file.write_text(str(profile.get("design_prompt") or "clear warm Spanish narrator"), encoding="utf-8")
                        cmd = [
                            omni_py,
                            str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                            "--model-dir", str(self.omnivoice_model_dir),
                            "--instruction-file", str(inst_file),
                            "--text-file", str(txt_file),
                            "--language", str(profile.get("language") or "Spanish"),
                            "--seed", str(int(profile.get("seed") or 42)),
                            "--output", str(raw_wav),
                        ]
                    else:
                        cmd = [
                            omni_py,
                            str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                            "--model-dir", str(self.omnivoice_model_dir),
                            "--reference", str(ref_path),
                            "--reference-text", ref_text,
                            "--text-file", str(txt_file),
                            "--language", str(profile.get("language") or "Spanish"),
                            "--output", str(raw_wav),
                        ]

                    last_err = ""
                    for attempt in range(1, 4):
                        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, env=env)
                        if proc.returncode == 0 and raw_wav.is_file() and _probe_duration(raw_wav) > 0.3:
                            last_err = ""
                            break
                        err_tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-4:]
                        last_err = " | ".join(err_tail)
                        if attempt < 3:
                            time.sleep(2.5)
                    if last_err:
                        raise RuntimeError(f"OmniVoice falló en Módulo {idx + 1} · Diapositiva {s_idx}: {last_err}")

                raw_dur = _probe_duration(raw_wav)
                if raw_dur <= 0.3:
                    raise RuntimeError(f"El audio generado para Módulo {idx + 1} · Diapositiva {s_idx} quedó vacío.")

                # Lock duration to an exact integer number of 24fps frames (adds a tiny natural 0.25s breath)
                padded_target = raw_dur + 0.25
                n_frames = max(24, int(math.ceil(padded_target * 24.0)))
                exact_dur = n_frames / 24.0
                self._pad_wav_to_exact_duration(raw_wav, sync_wav, exact_dur)

                # Build sentence-level SRT aligned to this exact slide's spoken window
                sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", script) if s.strip()]
                total_chars = max(1, sum(len(s) for s in sentences))
                local_t = 0.0
                for sent in sentences:
                    seg_d = raw_dur * (len(sent) / total_chars)
                    srt_entries.append(
                        f"{srt_idx}\n{_format_srt_ts(cursor_sec + local_t)} --> {_format_srt_ts(cursor_sec + local_t + seg_d)}\n{sent}\n"
                    )
                    srt_idx += 1
                    local_t += seg_d

                slide_audios.append({
                    "slide": slide,
                    "audio_path": sync_wav,
                    "raw_duration": raw_dur,
                    "exact_duration": exact_dur,
                    "n_frames": n_frames,
                })
                cursor_sec += exact_dur
                mod_exact_dur += exact_dur
                done_slides += 1

            results.append({
                "module": mod,
                "slides": slide_audios,
                "duration": mod_exact_dur,
            })

        srt_path = course_dir / "subtitulos.srt"
        srt_path.write_text("\n".join(srt_entries), encoding="utf-8")
        return results, srt_path, cursor_sec

    # ---------- Hybrid Pro 1080p Video Renderer (Frame-Locked 1:1 Slide Sync) ----------

    def _render_slide_png(
        self,
        out_path: Path,
        theme: dict[str, Any],
        kicker: str,
        title: str,
        body_lines: list[str],
        code_box: str = "",
        badge: str = "",
        progress_ratio: float = 0.0,
        illustration_path: Path | None = None,
        brand_logo_path: Path | None = None,
    ) -> Path:
        w, h = 1920, 1080
        img = Image.new("RGB", (w, h), theme["slide_bg"])
        dr = ImageDraw.Draw(img)
        accent = theme["accent"]
        card = theme["slide_card"]

        f_kicker = _load_font(30, bold=True)
        f_title = _load_font(54, bold=True)
        f_body = _load_font(33, bold=False)
        f_code = _load_font(28, bold=False, mono=True)
        f_small = _load_font(24, bold=True)

        # Decorative top bar
        dr.rectangle([0, 0, w, 12], fill=accent)
        # Main card
        dr.rounded_rectangle([90, 76, w - 90, h - 96], radius=34, fill=card, outline=(52, 68, 102), width=3)

        dr.text((150, 122), kicker.upper(), font=f_kicker, fill=accent)
        if badge:
            bb = dr.textbbox((0, 0), badge, font=f_small)
            bw = bb[2] - bb[0] + 48
            dr.rounded_rectangle([w - 150 - bw, 114, w - 150, 168], radius=20, fill=theme["primary"], outline=accent, width=2)
            dr.text((w - 150 - bw + 24, 126), badge, font=f_small, fill=(255, 255, 255))

        cy = _draw_wrapped(dr, 150, 178, title, f_title, (255, 255, 255), w - 300, line_spacing=1.18, max_lines=2)
        dr.rectangle([150, cy + 16, 360, cy + 24], fill=accent)
        cy += 52

        has_art = bool(illustration_path and illustration_path.is_file() and not code_box)
        if code_box:
            box_h = min(490, h - 156 - cy)
            dr.rounded_rectangle([150, cy, w - 150, cy + box_h], radius=24, fill=(10, 16, 30), outline=accent, width=3)
            dr.text((190, cy + 26), "PROMPT / EJEMPLO LISTO PARA COPIAR", font=f_small, fill=accent)
            _draw_wrapped(dr, 190, cy + 74, code_box, f_code, (232, 245, 255), w - 380, line_spacing=1.38, max_lines=10)
        elif has_art and illustration_path is not None:
            # Clean 2-column layout: crisp bullets on the left, framed chapter illustration on the right
            left_w = 960
            art_x = 1170
            art_w = w - 150 - art_x
            art_h = min(500, h - 170 - cy)
            for line in body_lines[:5]:
                dr.ellipse([156, cy + 14, 174, cy + 32], fill=accent)
                cy = _draw_wrapped(dr, 200, cy, line, f_body, (230, 238, 250), left_w - 50, line_spacing=1.30, max_lines=4) + 20
                if cy > h - 180:
                    break
            try:
                art_top = max(290, (h - 96 - art_h - 40))
                art_im = Image.open(illustration_path).convert("RGB")
                art_im = ImageOps.fit(art_im, (art_w, art_h), method=Image.Resampling.LANCZOS)
                mask = Image.new("L", (art_w, art_h), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, art_w, art_h], radius=24, fill=255)
                img.paste(art_im, (art_x, art_top), mask)
                dr.rounded_rectangle([art_x, art_top, art_x + art_w, art_top + art_h], radius=24, outline=accent, width=3)
            except Exception:
                pass
        else:
            for line in body_lines[:5]:
                dr.ellipse([156, cy + 14, 174, cy + 32], fill=accent)
                cy = _draw_wrapped(dr, 200, cy, line, f_body, (230, 238, 250), w - 360, line_spacing=1.32, max_lines=3) + 22
                if cy > h - 180:
                    break

        # Small corner brand logo watermark (bottom-right inside slide card)
        if brand_logo_path and brand_logo_path.is_file():
            try:
                logo_sz = 68
                logo_im = Image.open(brand_logo_path).convert("RGBA")
                logo_im.thumbnail((logo_sz, logo_sz), Image.Resampling.LANCZOS)
                lw, lh = logo_im.size
                # Slight rounded corners & crisp placement in lower-right corner
                alpha = logo_im.split()[3].point(lambda a: int(a * 0.90))
                logo_im.putalpha(alpha)
                lx = w - 124 - lw
                ly = h - 122 - lh
                img.paste(logo_im, (lx, ly), logo_im)
            except Exception:
                pass

        # Bottom progress bar
        bar_y = h - 46
        dr.rectangle([90, bar_y, w - 90, bar_y + 10], fill=(38, 48, 72))
        dr.rectangle([90, bar_y, 90 + int((w - 180) * max(0.02, min(1.0, progress_ratio))), bar_y + 10], fill=accent)

        img.save(out_path, "PNG")
        return out_path

    def _still_to_mp4(self, png_path: Path, out_mp4: Path, n_frames: int) -> None:
        frames = max(24, int(n_frames))
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1",
            "-framerate", "24",
            "-i", str(png_path),
            "-frames:v", str(frames),
            "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            "-r", "24",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-an",
            str(out_mp4),
        ]
        subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=True)

    def _normalize_broll_clip(self, src_mp4: Path, out_mp4: Path, n_frames: int) -> None:
        frames = max(24, int(n_frames))
        cmd = [
            "ffmpeg", "-y",
            "-stream_loop", "-1",
            "-i", str(src_mp4),
            "-vf", "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=24,format=yuv420p",
            "-frames:v", str(frames),
            "-r", "24",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "20",
            "-an",
            str(out_mp4),
        ]
        subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=True)

    def _generate_broll_clip(self, course_id: str, video_model: str, prompt_en: str) -> Path | None:
        if not video_model:
            return None
        fps = 25 if video_model.startswith("ltx2_") else (24 if video_model.startswith("minimax_h3") else 16)
        payload = {
            "model_type": video_model,
            "prompt": prompt_en,
            "negative_prompt": "text, watermark, blurry, distorted faces, flicker",
            "resolution": "832x480",
            "video_length": max(49, min(121, int(5 * fps))),
            "fps": fps,
            "seed": -1,
        }
        try:
            return self._engine_generate_and_wait(payload, course_id, timeout_sec=600)
        except Exception:
            return None

    def _assemble_hybrid_video(
        self,
        course_id: str,
        course: dict[str, Any],
        course_dir: Path,
        cover_art_path: Path | None,
        module_audios: list[dict[str, Any]],
        module_art_map: dict[int, list[Path]] | None = None,
        brand_logo_path: Path | None = None,
    ) -> Path:
        theme = COURSE_COLOR_THEMES.get(course.get("color_theme") or "executive_blue", COURSE_COLOR_THEMES["executive_blue"])
        video_mode = str(course.get("video_mode") or "hybrid_pro")
        video_model = str(course.get("video_model") or "").strip()
        work_dir = course_dir / "video_work"
        work_dir.mkdir(parents=True, exist_ok=True)
        art_map = module_art_map or {}

        segment_files: list[Path] = []
        audio_files: list[Path] = []
        audio_concat_list = work_dir / "audio_list.txt"
        video_concat_list = work_dir / "video_list.txt"
        total_mods = max(1, len(module_audios))
        total_slides_all = max(1, sum(len(item.get("slides") or []) for item in module_audios))
        rendered_slides = 0

        for idx, item in enumerate(module_audios):
            if self._is_cancelled(course_id):
                break
            mod = item["module"]
            mod_idx_num = int(mod.get("index") or (idx + 1))
            mod_slides = item.get("slides") or []
            mod_arts = art_map.get(mod_idx_num) or []

            pct = 68 + int(24 * idx / total_mods)
            self._update_course(
                course_id,
                phase="rendering_video",
                progress=pct,
                message=f"Renderizando {len(mod_slides)} diapositivas sincronizadas del Módulo {idx + 1}/{total_mods} ({video_mode})…",
            )

            # Optional AI Video B-roll opener for slide 1 of each module (never shifts slide 2+)
            broll_mp4 = None
            if video_mode in {"hybrid_pro", "video_heavy"} and video_model:
                raw_broll = self._generate_broll_clip(course_id, video_model, mod.get("video_broll_prompt_en", ""))
                if raw_broll and raw_broll.is_file():
                    broll_mp4 = raw_broll

            for s_idx, s_item in enumerate(mod_slides, start=1):
                if self._is_cancelled(course_id):
                    break
                rendered_slides += 1
                slide = s_item["slide"]
                n_frames = int(s_item["n_frames"])
                kind = str(slide.get("kind") or "")

                # Reuse chapter editorial illustrations on concept, tools_workflow & office_case slides when available
                ill_path: Path | None = None
                if kind == "concept" and len(mod_arts) >= 1 and mod_arts[0].is_file():
                    ill_path = mod_arts[0]
                elif kind in {"tools_workflow", "office_case"} and len(mod_arts) >= 2 and mod_arts[1].is_file():
                    ill_path = mod_arts[1]
                elif kind == "office_case" and len(mod_arts) >= 1 and mod_arts[0].is_file():
                    ill_path = mod_arts[0]

                png_path = self._render_slide_png(
                    work_dir / f"m{idx + 1:02d}_s{s_idx:02d}.png",
                    theme,
                    str(slide.get("kicker") or f"MÓDULO {mod_idx_num} DE {total_mods}"),
                    str(slide.get("title") or mod.get("title") or ""),
                    list(slide.get("bullets") or []),
                    code_box=str(slide.get("code_box") or ""),
                    badge=str(slide.get("badge") or ""),
                    progress_ratio=rendered_slides / total_slides_all,
                    illustration_path=ill_path,
                    brand_logo_path=brand_logo_path,
                )

                # If slide 1 has a B-roll opener and enough frames (>= 8s), split slide 1's EXACT frame budget
                # between broll + slide 1 still so total frames == n_frames (0 drift into slide 2!)
                if s_idx == 1 and broll_mp4 and n_frames >= 192:
                    max_broll_frames = 144 if video_mode == "hybrid_pro" else 288
                    broll_frames = min(max_broll_frames, int(n_frames * 0.40))
                    still_frames = n_frames - broll_frames
                    seg_b = work_dir / f"m{idx + 1:02d}_s{s_idx:02d}_broll.mp4"
                    seg_s = work_dir / f"m{idx + 1:02d}_s{s_idx:02d}_still.mp4"
                    self._normalize_broll_clip(broll_mp4, seg_b, broll_frames)
                    self._still_to_mp4(png_path, seg_s, still_frames)
                    segment_files.append(seg_b)
                    segment_files.append(seg_s)
                else:
                    seg_mp4 = work_dir / f"m{idx + 1:02d}_s{s_idx:02d}.mp4"
                    self._still_to_mp4(png_path, seg_mp4, n_frames)
                    segment_files.append(seg_mp4)

                audio_files.append(Path(s_item["audio_path"]))

        # Concat frame-locked video segments + concat frame-locked PCM WAVs + mux final 1080p MP4
        self._update_course(course_id, phase="muxing", progress=94, message="Ensamblando video final 1080p sincronizado al frame con audio masterizado…")
        video_concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in segment_files), encoding="utf-8")
        audio_concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in audio_files), encoding="utf-8")

        video_only = work_dir / "video_concat.mp4"
        audio_only = work_dir / "audio_concat.wav"
        final_mp4 = course_dir / "curso_video_1080p.mp4"

        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(video_concat_list), "-c", "copy", str(video_only)],
            capture_output=True, text=True, timeout=600, check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(audio_concat_list), "-c", "copy", str(audio_only)],
            capture_output=True, text=True, timeout=600, check=True,
        )
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(video_only),
                "-i", str(audio_only),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                "-shortest",
                str(final_mp4),
            ],
            capture_output=True, text=True, timeout=600, check=True,
        )
        return final_mp4
