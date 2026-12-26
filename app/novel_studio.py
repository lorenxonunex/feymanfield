"""Novel Studio & Continuity Engine ("Estudio de Novelas" / EL UMBRAL) for FeymanField.

Implements a showrunner-grade novel creation workflow built around:
- Living Creative Bible separated into CANON / PROPUESTA / RESERVADO.
- Character dossiers with limited-knowledge tracking, Timeline, and Seeds/Symbols Matrix.
- Mandatory 18-Element Episode Master Sheet + Invisible Question before drafting.
- "Protocolo de los Puntos Conectados": full re-reading of all prior CANON chapters
  (using 1M-context gpt-4.1 by default), 2-act literary drafting (3,000-4,000 words),
  automated Continuity Audit (Step 8), and explicit human CANON approval (Rule 32).
- "Libro primero; audio después" (Rule 31): 6x9" 300 DPI KDP Novel PDF + Markdown
  export + optional OmniVoice (speed=1.0) audiobook narration per episode.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

DPI = 300
DEFAULT_NOVEL_MODEL = "gpt-4.1"

NOVEL_LLM_MODELS: list[dict[str, str]] = [
    {
        "id": "gpt-4.1",
        "label": "GPT-4.1 (Recomendado · Prosa literaria alta · 1M contexto · Precio balanceado)",
    },
    {
        "id": "gpt-4.1-mini",
        "label": "GPT-4.1 Mini (Rápido y muy económico · Ideal para fichas y borradores)",
    },
    {
        "id": "gpt-4o",
        "label": "GPT-4o (Prosa narrativa clásica · 128K contexto)",
    },
    {
        "id": "gpt-5-mini",
        "label": "GPT-5 Mini (Razonamiento moderno económico)",
    },
]

EPISODE_SHEET_FIELDS: list[dict[str, str]] = [
    {"key": "tema_central", "num": "1", "label": "Tema central", "hint": "De qué trata realmente el episodio."},
    {"key": "direccion_narrativa", "num": "2", "label": "Dirección narrativa", "hint": "Qué queremos que ocurra y hacia dónde avanzará la historia."},
    {"key": "filosofias_ideologias", "num": "3", "label": "Filosofías e ideologías", "hint": "Estoicismo, religión, pensamiento crítico u otras corrientes presentes."},
    {"key": "personajes", "num": "4", "label": "Personajes", "hint": "Quiénes participan, qué saben y qué función cumplen."},
    {"key": "ubicaciones", "num": "5", "label": "Ubicaciones", "hint": "País, ciudad, época y escenarios específicos."},
    {"key": "objetos_importantes", "num": "6", "label": "Objetos importantes", "hint": "Documentos, relojes, reliquias, tecnología, IA, artefactos."},
    {"key": "epoca_cronologia", "num": "7", "label": "Época y cronología", "hint": "Cuándo ocurre y cómo encaja en la línea temporal general."},
    {"key": "objetivo_dramatico", "num": "8", "label": "Objetivo dramático", "hint": "Qué desea conseguir el protagonista en este episodio."},
    {"key": "conflicto_principal", "num": "9", "label": "Conflicto principal", "hint": "Qué le impide conseguirlo."},
    {"key": "ciencia_involucrada", "num": "10", "label": "Ciencia involucrada", "hint": "IA, física, matemáticas, astronomía, causalidad temporal (Nivel A/B/C)."},
    {"key": "dilema_moral", "num": "11", "label": "Dilema moral", "hint": "Qué decisión difícil debe enfrentar un personaje."},
    {"key": "arco_emocional", "num": "12", "label": "Arco emocional", "hint": "Cómo cambia emocionalmente el personaje principal en el episodio."},
    {"key": "misterios_revelaciones", "num": "13", "label": "Misterios y revelaciones", "hint": "Qué preguntas se abren, cuáles se responden y cuáles siguen ocultas."},
    {"key": "conexiones_anteriores", "num": "14", "label": "Conexiones anteriores", "hint": "Qué diálogo, pista, objeto o escena previa recuperamos."},
    {"key": "semillas_futuras", "num": "15", "label": "Semillas futuras", "hint": "Qué detalle dejamos plantado para episodios o temporadas futuras."},
    {"key": "referencias_culturales", "num": "16", "label": "Referencias culturales", "hint": "Guiños discretos a cine, filosofía, historia o cultura popular (sin copiar)."},
    {"key": "ritmo_atmosfera", "num": "17", "label": "Ritmo y atmósfera", "hint": "Suspenso, drama familiar, aventura, contemplación, humor filosófico."},
    {"key": "final_gancho", "num": "18", "label": "Final y gancho", "hint": "Cómo termina el episodio y por qué invita al siguiente."},
]


def novel_catalog() -> dict[str, Any]:
    return {
        "models": NOVEL_LLM_MODELS,
        "default_model": DEFAULT_NOVEL_MODEL,
        "sheet_fields": EPISODE_SHEET_FIELDS,
        "editorial_states": ["CANON", "PROPUESTA", "RESERVADO"],
        "seed_states": ["abierta", "activa", "resuelta", "descartada"],
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", str(name or "").strip())
    return cleaned.strip("._") or "novel"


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


def _load_serif_font(size: int, bold: bool = False, italic: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if bold:
        candidates = [
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
        ]
    elif italic:
        candidates = [
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-RI.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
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


def _build_el_umbral_seed(owner: str) -> dict[str, Any]:
    """Builds the preloaded EL UMBRAL Creative Bible v1.1 project."""
    now = _now_iso()
    return {
        "id": "el_umbral_v1",
        "owner": owner,
        "title": "EL UMBRAL",
        "subtitle": "Saga Literaria Original · Biblia Creativa y de Continuidad v1.1",
        "author": "Autor",
        "llm_model": DEFAULT_NOVEL_MODEL,
        "target_words": 3500,
        "created_at": now,
        "updated_at": now,
        "bible": {
            "version": "1.1",
            "vision_canon": (
                "PROPÓSITO: Crear una saga original por capítulos y temporadas que combine misterio, ciencia ficción, "
                "aventura, historia, filosofía y drama familiar. La ciencia, la matemática, la religión y la exploración cósmica "
                "forman parte de una sola trama, sin convertirse en temas insertados por obligación.\n\n"
                "PROMESA AL LECTOR: La primera lectura debe emocionar y sorprender; la segunda debe revelar conexiones que siempre "
                "estuvieron presentes. Cada respuesta abrirá preguntas más profundas, pero los misterios ofrecerán resoluciones "
                "satisfactorias, no una cadena interminable de evasivas.\n\n"
                "EL CORAZÓN HUMANO: La familia, la lealtad, el amor, las pérdidas y la responsabilidad importan tanto como cualquier "
                "descubrimiento físico. Los personajes tienen deseos, contradicciones, humor y relaciones que sobreviven al misterio.\n\n"
                "REGISTRO TONAL: Suspenso inteligente y cercano; asombro, aventura, momentos cotidianos, humor filosófico y dilemas morales. "
                "Evitar el tono solemne permanente, la explicación enciclopédica y el sensacionalismo vacío.\n\n"
                "REGLA DE REFERENCIAS: Los personajes pueden bromear sobre Mulder, Doc Brown o cine/ciencia ficción cuando sea natural. "
                "Esos guiños recompensan al lector atento, pero la trama jamás depende de conocerlos. Prohibido copiar escenas o mecanismos ajenos.\n\n"
                "DECÁLOGO IRRENUNCIABLE:\n"
                "1) La historia está por encima de la explicación. 2) Los personajes importan más que los fenómenos. "
                "3) Todo giro respeta el canon anterior. 4) Las pistas funcionan en una segunda lectura. "
                "5) Distinguir siempre ciencia comprobada (A), hipótesis abiertas (B) y especulación de EL UMBRAL (C). "
                "6) Religión y filosofía merecen profundidad, crítica y respeto (sin caricaturizar ni usar extraterrestres como explicación automática de Judea siglo I). "
                "7) Estoicismo en acción (decisiones y sacrificios, no sermones). 8) Ningún episodio sin relectura integral y auditoría."
            ),
            "science_and_time_rules": (
                "TRES NIVELES DE CONOCIMIENTO: (A) ciencia comprobada; (B) hipótesis científicas abiertas; (C) fenómeno especulativo de EL UMBRAL.\n\n"
                "PUNTO 14 — VIAJES TEMPORALES Y PARADOJAS:\n"
                "- Modelos evaluados: Modelo A (historia modificable), Modelo B (autoconsistencia de Novikov), Modelo C (historias alternativas), "
                "Paradoja del abuelo, Paradoja de predestinación y Paradoja ontológica/bootstrap.\n"
                "- Relatividad y dilatación temporal no implican por sí solas regreso físico al pasado; el entrelazamiento cuántico por sí solo no envía mensajes controlados al pasado.\n"
                "- Definir siempre costos, energía, límites y consecuencias emocionales. Los personajes pueden empezar con hipótesis equivocadas, pero la regla real debe mantenerse consistente."
            ),
            "premise_propuesta": (
                "PROPUESTA (no canónica aún): Iniciar en torno a noviembre de 2026 en Tijuana, cuando la IA provoca entusiasmo y temor. "
                "Gabriel (46), padre de familia que trabaja con computadoras, prueba un modelo de IA local. El sistema parece conocer una conversación "
                "imposible, anterior a su propia creación, y menciona un acontecimiento de Judea en el siglo I. Gabriel sospecha primero una alucinación, "
                "filtración o broma; investigar explicaciones normales es parte esencial del suspenso. La IA no es automáticamente malvada: es la primera puerta, no la respuesta final."
            ),
            "reserved_truth": (
                "RESERVADO (solo para los autores — NO revelar al lector sin planificación): "
                "Definir aquí la verdad central detrás de la IA, el modelo temporal real que rige el universo, "
                "el papel de Judea siglo I y el desenlace de la Temporada 5. Mientras permanezca abierto, no presentar estas respuestas como hechos establecidos."
            ),
            "open_questions": [
                "La verdad detrás de la IA local y por qué conoce esa conversación imposible",
                "Mecanismo temporal real que gobierna el universo (Novikov vs. modificable vs. bootstrap)",
                "Familiares definitivos de Gabriel (pareja/esposa, entorno cotidiano en Tijuana)",
                "Naturaleza de las inteligencias no humanas y antagonistas",
                "Papel exacto de Judea en el siglo I y los textos de Elías",
                "Título final de la Temporada 1",
            ],
        },
        "seasons": [
            {"number": 1, "title": "La última conversación", "status": "PROPUESTA", "direction": "IA, familia, anomalías de información y primeros patrones matemáticos (10–12 capítulos)."},
            {"number": 2, "title": "Los testigos del tiempo", "status": "PROPUESTA", "direction": "Archivos antiguos, Judea del siglo I, historia y paradojas."},
            {"number": 3, "title": "La señal de los ausentes", "status": "PROPUESTA", "direction": "Fenómenos inexplicables, señales no humanas y conspiraciones."},
            {"number": 4, "title": "La geometría de Dios", "status": "PROPUESTA", "direction": "Cosmología, relatividad, inteligencia y revelaciones retrospectivas."},
            {"number": 5, "title": "El último observador", "status": "PROPUESTA", "direction": "Convergencia, responsabilidad moral y resolución de la verdad central."},
        ],
        "characters": [
            {
                "id": "char_gabriel",
                "name": "Gabriel",
                "age": "46",
                "status": "PROPUESTA",
                "role": "Protagonista · Padre de familia y técnico de computadoras (Tijuana)",
                "profile": "Experimentador curioso, humor bajo presión, protector de los suyos. Su búsqueda de la verdad puede amenazar a su familia.",
                "known_facts": "Conoce computadoras e IA local; al inicio desconoce cualquier fenómeno temporal o histórico real detrás de la anomalía.",
                "emotional_state": "Curiosidad cotidiana mezclada con responsabilidad paterna.",
            },
            {
                "id": "char_lucia",
                "name": "Lucía",
                "age": "19",
                "status": "PROPUESTA",
                "role": "Hija de Gabriel · Estudiante interesada en matemáticas",
                "profile": "Inteligente, independiente, con criterio y decisiones propias. Detecta patrones donde otros ven ruido.",
                "known_facts": "Conoce el trabajo técnico de su padre; aún no sabe nada de la anomalía.",
                "emotional_state": "Inquieta, aguda y en etapa de independencia universitaria.",
            },
            {
                "id": "char_valeria",
                "name": "Valeria",
                "age": "38",
                "status": "PROPUESTA",
                "role": "Astrofísica escéptica",
                "profile": "Exige evidencias reproducibles, desmonta hipótesis débiles y somete cada anomalía a prueba científica rigurosa.",
                "known_facts": "Desconoce inicialmente el caso de Gabriel.",
                "emotional_state": "Escéptica, metódica y exigente.",
            },
            {
                "id": "char_elias",
                "name": "Elías",
                "age": "67",
                "status": "PROPUESTA",
                "role": "Historiador de religiones y textos antiguos",
                "profile": "Conoce documentos inquietantes del siglo I y oculta información por cautela o responsabilidad moral.",
                "known_facts": "Posee acceso a archivos y referencias históricas sensibles que aún no comparte.",
                "emotional_state": "Reservado, prudente y cargado de memoria.",
            },
        ],
        "seeds": [
            {
                "id": "SEM-001",
                "location": "T1E01 (por definir)",
                "quote": "Conversación imposible anterior a la creación del modelo + referencia discreta a Judea siglo I",
                "apparent_meaning": "Alucinación del modelo local, dato filtrado o broma técnica.",
                "reserved_meaning": "Primera puerta hacia el mecanismo real de EL UMBRAL (RESERVADO).",
                "target_episodes": "T1E01, T1E04, T2E01",
                "status": "abierta",
            }
        ],
        "timeline": [
            {
                "id": "TL-001",
                "date_label": "Noviembre 2026 · Tijuana",
                "event": "Inicio de la Temporada 1: Gabriel experimenta con un modelo de IA local en su taller/casa.",
                "episode_ref": "T1E01",
                "status": "PROPUESTA",
            }
        ],
        "episodes": [],
    }


class NovelStudioManager:
    """Manages novels, continuity bibles, 18-element sheets, full-canon drafting, audit, KDP PDF, and OmniVoice audio."""

    def __init__(
        self,
        root_dir: Path,
        data_dir: Path,
        engine_app_dir: Path,
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        omnivoice_runtime_dir: Path,
        omnivoice_model_dir: Path,
        active_gpu_fn: Callable[[], int],
    ):
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.novels_dir = self.data_dir / "novels"
        self.novels_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.data_dir / "novels_index.json"
        self.engine_app_dir = Path(engine_app_dir)
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.active_gpu_fn = active_gpu_fn
        self._lock = threading.RLock()
        self._running_jobs: dict[str, dict[str, Any]] = {}

    # ---------- Persistence ----------

    def _novel_path(self, novel_id: str) -> Path:
        return self.novels_dir / _safe_filename(novel_id) / "novel.json"

    def _read_novel(self, novel_id: str) -> dict[str, Any] | None:
        p = self._novel_path(novel_id)
        if not p.is_file():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_novel(self, novel: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            novel["updated_at"] = _now_iso()
            ndir = self.novels_dir / _safe_filename(novel["id"])
            ndir.mkdir(parents=True, exist_ok=True)
            (ndir / "exports").mkdir(exist_ok=True)
            p = ndir / "novel.json"
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(novel, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(p)
        return novel

    def ensure_seed_novel(self, owner: str) -> None:
        with self._lock:
            existing = self.list_novels(owner, auto_seed=False)
            if not existing:
                seed = _build_el_umbral_seed(owner)
                # Ensure unique id per owner if different user
                if owner and owner != "default":
                    seed["id"] = f"el_umbral_{_safe_filename(owner)}"
                self._write_novel(seed)

    def list_novels(self, owner: str, auto_seed: bool = True) -> list[dict[str, Any]]:
        if auto_seed:
            self.ensure_seed_novel(owner)
        out: list[dict[str, Any]] = []
        if not self.novels_dir.is_dir():
            return out
        for child in sorted(self.novels_dir.iterdir()):
            p = child / "novel.json"
            if not p.is_file():
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("owner") != owner:
                    continue
                eps = data.get("episodes") or []
                canon_count = sum(1 for e in eps if e.get("status") == "CANON")
                out.append({
                    "id": data["id"],
                    "title": data.get("title", "Sin título"),
                    "subtitle": data.get("subtitle", ""),
                    "author": data.get("author", ""),
                    "llm_model": data.get("llm_model", DEFAULT_NOVEL_MODEL),
                    "episodes_total": len(eps),
                    "episodes_canon": canon_count,
                    "updated_at": data.get("updated_at", ""),
                })
            except Exception:
                continue
        out.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        return out

    def get_novel(self, novel_id: str, owner: str) -> dict[str, Any] | None:
        data = self._read_novel(novel_id)
        if not data or data.get("owner") != owner:
            return None
        # Attach live job statuses if any
        for ep in data.get("episodes") or []:
            jkey = f"{novel_id}:{ep.get('id')}"
            if jkey in self._running_jobs:
                ep["job"] = dict(self._running_jobs[jkey])
        return data

    def create_novel(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title") or "").strip()[:140]
        if not title:
            raise ValueError("Escribe un título para tu nueva novela.")
        nid = f"nov_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        novel = {
            "id": nid,
            "owner": owner,
            "title": title,
            "subtitle": str(payload.get("subtitle") or "Biblia Creativa y de Continuidad").strip()[:200],
            "author": str(payload.get("author") or owner or "Autor").strip()[:100],
            "llm_model": str(payload.get("llm_model") or DEFAULT_NOVEL_MODEL).strip(),
            "target_words": max(1500, min(6000, int(payload.get("target_words") or 3500))),
            "created_at": now,
            "updated_at": now,
            "bible": {
                "version": "1.0",
                "vision_canon": str(payload.get("vision_canon") or "").strip(),
                "science_and_time_rules": str(payload.get("science_and_time_rules") or "").strip(),
                "premise_propuesta": str(payload.get("premise_propuesta") or "").strip(),
                "reserved_truth": str(payload.get("reserved_truth") or "").strip(),
                "open_questions": [],
            },
            "seasons": [
                {"number": 1, "title": "Temporada 1", "status": "PROPUESTA", "direction": "Arco inicial de la saga."}
            ],
            "characters": [],
            "seeds": [],
            "timeline": [],
            "episodes": [],
        }
        return self._write_novel(novel)

    def update_novel(self, novel_id: str, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        for key in ("title", "subtitle", "author", "llm_model"):
            if key in payload and payload[key] is not None:
                novel[key] = str(payload[key]).strip()
        if "target_words" in payload and payload["target_words"] is not None:
            novel["target_words"] = max(1500, min(6000, int(payload["target_words"])))
        if isinstance(payload.get("bible"), dict):
            novel.setdefault("bible", {}).update(payload["bible"])
        for list_key in ("seasons", "characters", "seeds", "timeline"):
            if isinstance(payload.get(list_key), list):
                novel[list_key] = payload[list_key]
        return self._write_novel(novel)

    def resolve_export_file(self, novel_id: str, owner: str, filename: str) -> Path | None:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            return None
        safe_name = Path(filename).name
        exp_dir = (self.novels_dir / _safe_filename(novel_id) / "exports").resolve()
        target = (exp_dir / safe_name).resolve()
        if not target.is_file() or exp_dir not in target.parents:
            return None
        return target

    # ---------- OpenAI Config & Calls ----------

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
                        api_key = str(services.get("openai_api_key") or services.get("llm_openai_api_key") or "").strip()
                    remote_url = str(services.get("llm_remote_url") or "").strip().rstrip("/")
                    if remote_url:
                        base_url = remote_url if remote_url.endswith("/v1") else f"{remote_url}/v1"
            except Exception:
                pass
        if not base_url.endswith("/v1"):
            base_url = f"{base_url}/v1"
        return api_key, base_url

    def _call_openai(
        self,
        system_prompt: str,
        user_prompt: str,
        model: str = DEFAULT_NOVEL_MODEL,
        max_tokens: int = 4096,
        temperature: float = 0.78,
        json_mode: bool = False,
    ) -> str:
        api_key, base_url = self._resolve_openai_config()
        if not api_key:
            raise RuntimeError("No hay API key de OpenAI configurada en vendor/feyman-engine/app/wgp_config.json.")
        body: dict[str, Any] = {
            "model": model or DEFAULT_NOVEL_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        # gpt-5 family uses max_completion_tokens and default temperature
        if str(model).startswith("gpt-5"):
            body["max_completion_tokens"] = max_tokens
        else:
            body["max_tokens"] = max_tokens
            body["temperature"] = temperature
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = Request(
            f"{base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urlopen(req, timeout=240) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return str(((payload.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()

    # ---------- Context Builder (Protocolo de los Puntos Conectados — Punto 24) ----------

    def _build_full_continuity_context(self, novel: dict[str, Any], exclude_ep_id: str = "") -> tuple[str, list[str]]:
        bible = novel.get("bible") or {}
        chars = novel.get("characters") or []
        seeds = novel.get("seeds") or []
        timeline = novel.get("timeline") or []
        seasons = novel.get("seasons") or []
        canon_eps = [
            e for e in (novel.get("episodes") or [])
            if e.get("status") == "CANON" and e.get("id") != exclude_ep_id and str(e.get("manuscript") or "").strip()
        ]
        canon_eps.sort(key=lambda e: (int(e.get("season") or 1), int(e.get("episode_number") or 1)))

        parts = [
            f"=== BIBLIA CREATIVA Y DE CONTINUIDAD: {novel.get('title', 'NOVELA')} (v{bible.get('version', '1.0')}) ===",
            f"[VISIÓN, TONO Y DECÁLOGO (CANON)]\n{bible.get('vision_canon', '')}",
            f"[CIENCIA Y REGLAS TEMPORALES (NIVELES A/B/C)]\n{bible.get('science_and_time_rules', '')}",
            f"[PREMISA (PROPUESTA)]\n{bible.get('premise_propuesta', '')}",
            f"[VERDAD CENTRAL RESERVADA (SOLO AUTORES — NO REVELAR PREMATURAMENTE)]\n{bible.get('reserved_truth', '')}",
            "\n=== TEMPORADAS ===",
            "\n".join(f"- T{s.get('number')} ({s.get('status','PROPUESTA')}): {s.get('title')} — {s.get('direction')}" for s in seasons),
            "\n=== PERSONAJES Y CONOCIMIENTO LIMITADO ===",
            "\n".join(
                f"- {c.get('name')} ({c.get('age','?')}) [{c.get('status','PROPUESTA')}] — {c.get('role','')}\n"
                f"  Perfil: {c.get('profile','')}\n"
                f"  Lo que SABE hasta ahora: {c.get('known_facts','')}\n"
                f"  Estado emocional: {c.get('emotional_state','')}"
                for c in chars
            ),
            "\n=== MATRIZ DE SEMILLAS Y SÍMBOLOS ===",
            "\n".join(
                f"- {s.get('id')} [{s.get('status','abierta')}] ({s.get('location','')}): \"{s.get('quote','')}\" | "
                f"Aparente: {s.get('apparent_meaning','')} | Reservado: {s.get('reserved_meaning','')}"
                for s in seeds
            ),
            "\n=== CRONOLOGÍA ===",
            "\n".join(f"- [{t.get('status','PROPUESTA')}] {t.get('date_label','')} ({t.get('episode_ref','')}): {t.get('event','')}" for t in timeline),
        ]

        reviewed_labels: list[str] = []
        if canon_eps:
            parts.append("\n=== MANUSCRITOS COMPLETOS DE CAPÍTULOS CANON PREVIOS (RELECTURA INTEGRAL OBLIGATORIA) ===")
            for ep in canon_eps:
                lbl = f"T{ep.get('season', 1)}E{int(ep.get('episode_number', 1)):02d} — {ep.get('title', '')}"
                reviewed_labels.append(lbl)
                parts.append(f"\n--- INICIO {lbl} ---\n{ep.get('manuscript', '')}\n--- FIN {lbl} ---")
        else:
            parts.append("\n(Todavía no hay capítulos CANON previos aprobados; este es el primer capítulo en construcción.)")

        return "\n\n".join(parts), reviewed_labels

    # ---------- Episode CRUD & 18-Element Master Sheet ----------

    def upsert_episode(self, novel_id: str, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        episodes = list(novel.get("episodes") or [])
        ep_id = str(payload.get("id") or "").strip()
        existing = next((e for e in episodes if e.get("id") == ep_id), None) if ep_id else None

        if existing:
            for k in ("title", "pregunta_invisible", "manuscript", "status"):
                if k in payload and payload[k] is not None:
                    existing[k] = str(payload[k])
            if "season" in payload and payload["season"] is not None:
                existing["season"] = max(1, int(payload["season"]))
            if "episode_number" in payload and payload["episode_number"] is not None:
                existing["episode_number"] = max(1, int(payload["episode_number"]))
            if isinstance(payload.get("sheet"), dict):
                existing.setdefault("sheet", {}).update(payload["sheet"])
            existing["word_count"] = len(str(existing.get("manuscript") or "").split())
            existing["updated_at"] = _now_iso()
            target_ep = existing
        else:
            season = max(1, int(payload.get("season") or 1))
            same_season = [e for e in episodes if int(e.get("season") or 1) == season]
            next_num = max([int(e.get("episode_number") or 0) for e in same_season] or [0]) + 1
            ep_num = max(1, int(payload.get("episode_number") or next_num))
            sheet = {f["key"]: "" for f in EPISODE_SHEET_FIELDS}
            if isinstance(payload.get("sheet"), dict):
                sheet.update(payload["sheet"])
            manuscript = str(payload.get("manuscript") or "")
            target_ep = {
                "id": f"ep_{uuid.uuid4().hex[:8]}",
                "season": season,
                "episode_number": ep_num,
                "title": str(payload.get("title") or f"Episodio {ep_num}").strip(),
                "status": "BORRADOR",
                "pregunta_invisible": str(payload.get("pregunta_invisible") or "").strip(),
                "sheet": sheet,
                "manuscript": manuscript,
                "word_count": len(manuscript.split()),
                "canon_reviewed": [],
                "audit_report": None,
                "audio_file": "",
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
            episodes.append(target_ep)

        episodes.sort(key=lambda e: (int(e.get("season") or 1), int(e.get("episode_number") or 1)))
        novel["episodes"] = episodes
        self._write_novel(novel)
        return target_ep

    def propose_episode_sheet(self, novel_id: str, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        season = max(1, int(payload.get("season") or 1))
        ep_num = max(1, int(payload.get("episode_number") or 1))
        user_idea = str(payload.get("idea_hint") or "").strip()
        model = str(payload.get("llm_model") or novel.get("llm_model") or DEFAULT_NOVEL_MODEL).strip()
        ep_id = str(payload.get("episode_id") or "").strip()

        context_text, reviewed = self._build_full_continuity_context(novel, exclude_ep_id=ep_id)
        system_prompt = (
            "Eres el showrunner y editor jefe de continuidad de una saga literaria en español. "
            "Tu trabajo es llenar la Ficha Maestra de 18 elementos obligatorios + La Pregunta Invisible antes de escribir el episodio, "
            "respetando estrictamente la Biblia Creativa, la distinción CANON/PROPUESTA/RESERVADO, "
            "el conocimiento limitado de cada personaje y la no saturación temática. Devuelve SOLO JSON válido."
        )
        keys_desc = "\n".join(f'    "{f["key"]}": "{f["label"]} — {f["hint"]}"' for f in EPISODE_SHEET_FIELDS)
        user_prompt = (
            f"{context_text}\n\n"
            f"=== SOLICITUD DE FICHA MAESTRA ===\n"
            f"Diseña la Ficha Maestra del Episodio T{season}E{ep_num:02d}.\n"
            + (f"Idea o dirección solicitada por el autor: {user_idea}\n" if user_idea else "")
            + "\nDevuelve JSON con esta estructura exacta:\n"
            "{\n"
            '  "title": "Título literario evocador del episodio",\n'
            '  "pregunta_invisible": "Pregunta humana profunda de fondo (1 sola pregunta potente)",\n'
            '  "sheet": {\n'
            f"{keys_desc}\n"
            "  }\n"
            "}\n"
            "IMPORTANTE: Todos los 18 campos deben estar completos, concretos, en español y coherentes con la Biblia."
        )
        raw = self._call_openai(system_prompt, user_prompt, model=model, max_tokens=2600, temperature=0.72, json_mode=True)
        parsed = _extract_json_block(raw)
        sheet_in = parsed.get("sheet") if isinstance(parsed.get("sheet"), dict) else {}
        clean_sheet = {f["key"]: str(sheet_in.get(f["key"]) or "").strip() for f in EPISODE_SHEET_FIELDS}

        ep = self.upsert_episode(
            novel_id,
            owner,
            {
                "id": ep_id,
                "season": season,
                "episode_number": ep_num,
                "title": str(parsed.get("title") or f"Episodio {ep_num}").strip(),
                "pregunta_invisible": str(parsed.get("pregunta_invisible") or "").strip(),
                "sheet": clean_sheet,
            },
        )
        ep["canon_reviewed"] = reviewed
        return ep

    # ---------- Async Episode Writing + Continuity Audit (Steps 1-8) ----------

    def start_write_episode(self, novel_id: str, ep_id: str, owner: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        ep = next((e for e in (novel.get("episodes") or []) if e.get("id") == ep_id), None)
        if not ep:
            raise KeyError("Episodio no encontrado.")
        sheet = ep.get("sheet") or {}
        filled = sum(1 for f in EPISODE_SHEET_FIELDS if str(sheet.get(f["key"]) or "").strip())
        if filled < 6:
            raise ValueError("Regla permanente: llena primero la Ficha Maestra del Episodio (usa 'Proponer Ficha 18 elementos' o complétala) antes de redactar.")

        jkey = f"{novel_id}:{ep_id}"
        if self._running_jobs.get(jkey, {}).get("status") == "running":
            return self._running_jobs[jkey]

        model = str((payload or {}).get("llm_model") or novel.get("llm_model") or DEFAULT_NOVEL_MODEL).strip()
        target_words = max(1800, min(5000, int((payload or {}).get("target_words") or novel.get("target_words") or 3500)))
        job = {
            "status": "running",
            "phase": "reading_canon",
            "progress": 8,
            "model": model,
            "message": "Paso 1–5: Releyendo Biblia, semillas y todos los capítulos CANON previos…",
            "error": "",
        }
        self._running_jobs[jkey] = job
        t = threading.Thread(
            target=self._write_episode_worker,
            args=(novel_id, ep_id, owner, model, target_words),
            daemon=True,
        )
        t.start()
        return job

    def _set_job(self, novel_id: str, ep_id: str, **fields: Any) -> None:
        jkey = f"{novel_id}:{ep_id}"
        cur = self._running_jobs.setdefault(jkey, {})
        cur.update(fields)

    def _write_episode_worker(self, novel_id: str, ep_id: str, owner: str, model: str, target_words: int) -> None:
        try:
            novel = self._read_novel(novel_id)
            if not novel:
                raise RuntimeError("Novela no encontrada.")
            ep = next((e for e in (novel.get("episodes") or []) if e.get("id") == ep_id), None)
            if not ep:
                raise RuntimeError("Episodio no encontrado.")

            context_text, reviewed = self._build_full_continuity_context(novel, exclude_ep_id=ep_id)
            sheet_lines = "\n".join(
                f"{f['num']}. {f['label']}: {ep.get('sheet', {}).get(f['key'], '')}"
                for f in EPISODE_SHEET_FIELDS
            )
            half_words = max(1100, target_words // 2)

            system_writer = (
                "Eres un novelista literario de ciencia ficción, misterio y drama humano en español (nivel editorial publicable). "
                "Estilo visual y cinematográfico, diálogos con tensión real, silencios y subtexto, humor cotidiano natural, "
                "cero sermones enciclopédicos, cero tono robótico. Respetas al pie de la letra la Biblia Creativa, "
                "el conocimiento limitado de cada personaje y las reglas científicas/temporales. "
                "Escribe ÚNICAMENTE la prosa narrativa del capítulo en español (sin notas de editor ni explicaciones meta)."
            )

            # Part 1: First half of episode (Opening, daily life, escalating anomaly, Act I & midpoint)
            self._set_job(
                novel_id, ep_id,
                phase="writing_part1",
                progress=28,
                message=f"Paso 7 (Acto I): Redactando primera mitad (~{half_words} palabras) con {model}…",
            )
            prompt_p1 = (
                f"{context_text}\n\n"
                f"=== FICHA MAESTRA OBLIGATORIA: T{ep['season']}E{int(ep['episode_number']):02d} — {ep['title']} ===\n"
                f"Pregunta invisible de fondo: {ep.get('pregunta_invisible', '')}\n"
                f"{sheet_lines}\n\n"
                f"=== INSTRUCCIÓN DE REDACCIÓN — PARTE 1 DE 2 ===\n"
                f"Redacta la PRIMERA MITAD completa del episodio (aproximadamente {half_words} palabras, mínimo {int(half_words * 0.85)} palabras). "
                "Arranca con un problema concreto y reconocible de vida diaria, construye vínculos humanos reales, "
                "escala la anomalía gradualmente y cierra esta primera mitad en un punto de giro tenso (sin resolver aún el episodio). "
                "Usa encabezados discretos solo si hay cambio claro de escena (por ejemplo '— * —'). Empieza directo con la narración."
            )
            part1 = self._call_openai(system_writer, prompt_p1, model=model, max_tokens=4200, temperature=0.82)

            # Part 2: Second half (Escalation, moral dilemma, partial revelation, hook)
            self._set_job(
                novel_id, ep_id,
                phase="writing_part2",
                progress=58,
                message=f"Paso 7 (Acto II): Redactando segunda mitad y cierre gancho con {model}…",
            )
            prompt_p2 = (
                f"{context_text}\n\n"
                f"=== FICHA MAESTRA: T{ep['season']}E{int(ep['episode_number']):02d} — {ep['title']} ===\n"
                f"Pregunta invisible de fondo: {ep.get('pregunta_invisible', '')}\n"
                f"{sheet_lines}\n\n"
                f"=== PRIMERA MITAD YA REDACTADA (CONTINÚA EXACTAMENTE DESDE AQUÍ SIN REPETIR) ===\n"
                f"{part1}\n\n"
                f"=== INSTRUCCIÓN DE REDACCIÓN — PARTE 2 DE 2 ===\n"
                f"Continúa de manera fluida e indivisible la SEGUNDA MITAD del episodio (aproximadamente {half_words} palabras). "
                "Desarrolla el conflicto principal, el dilema moral, las conversaciones con tensión real, planta con naturalidad las semillas futuras, "
                "ofrece una respuesta parcial satisfactoria y cierra con el final/gancho planeado en la Ficha Maestra. "
                "No repitas párrafos de la primera mitad ni escribas 'Parte 2'; continúa la historia directamente."
            )
            part2 = self._call_openai(system_writer, prompt_p2, model=model, max_tokens=4200, temperature=0.82)

            full_manuscript = f"{part1.strip()}\n\n{part2.strip()}".strip()
            wc = len(full_manuscript.split())

            # Step 8: Automated Continuity & Science Audit
            self._set_job(
                novel_id, ep_id,
                phase="auditing",
                progress=84,
                message=f"Paso 8: Auditando continuidad, ciencia, personajes y semillas ({wc} palabras)…",
            )
            audit_report = self._run_continuity_audit(novel, ep, full_manuscript, context_text, model)

            # Save draft (NOT CANON yet — Rule 32 requires explicit user approval)
            novel = self._read_novel(novel_id)
            if novel:
                for item in novel.get("episodes") or []:
                    if item.get("id") == ep_id:
                        item["manuscript"] = full_manuscript
                        item["word_count"] = wc
                        item["status"] = "EN_REVISIÓN"
                        item["canon_reviewed"] = reviewed
                        item["audit_report"] = audit_report
                        item["model_used"] = model
                        item["updated_at"] = _now_iso()
                        break
                self._write_novel(novel)

            self._set_job(
                novel_id, ep_id,
                status="completed",
                phase="completed",
                progress=100,
                message=f"Borrador y auditoría listos ({wc:,} palabras). Revísalo y pulsa 'Aprobar como CANON' cuando estés conforme.",
            )
        except Exception as exc:
            self._set_job(
                novel_id, ep_id,
                status="failed",
                phase="failed",
                progress=0,
                error=str(exc),
                message=f"Error al redactar episodio: {exc}",
            )

    def _run_continuity_audit(
        self,
        novel: dict[str, Any],
        ep: dict[str, Any],
        manuscript: str,
        context_text: str,
        model: str,
    ) -> dict[str, Any]:
        system_audit = (
            "Eres el Auditor de Continuidad de EL UMBRAL (Paso 8 del Protocolo de los Puntos Conectados). "
            "Analiza el borrador contra la Biblia, los capítulos CANON previos y la Ficha Maestra. "
            "Detecta contradicciones, fallos de conocimiento limitado de personajes, imprecisiones científicas/históricas "
            "y propón actualizaciones concretas para el Paso 9 (Cronología, Personajes y Matriz de Semillas). Devuelve SOLO JSON."
        )
        user_audit = (
            f"{context_text}\n\n"
            f"=== BORRADOR A AUDITAR: T{ep['season']}E{int(ep['episode_number']):02d} — {ep['title']} ===\n"
            f"{manuscript}\n\n"
            "Devuelve JSON con esta estructura exacta:\n"
            "{\n"
            '  "score_continuidad": "Ej. 9/10",\n'
            '  "resumen_editorial": "Valoración breve de ritmo, emoción y fidelidad al tono (2-3 frases)",\n'
            '  "contradicciones": ["Lista de contradicciones o fallos de conocimiento limitado (vacía si no hay)"],\n'
            '  "ciencia_historia_ok": "Revisión de ciencia (Nivel A/B/C), física temporal e historia",\n'
            '  "que_cambia_para_lector": "Qué cambia para el lector al cerrar este episodio",\n'
            '  "sugerencias_semillas": [\n'
            '    {"id": "SEM-NEW", "location": "T1E01", "quote": "Cita breve del borrador", "apparent_meaning": "...", "reserved_meaning": "...", "status": "abierta"}\n'
            "  ],\n"
            '  "sugerencias_cronologia": [\n'
            '    {"date_label": "Fecha/lugar", "event": "Hecho ocurrido en el episodio", "episode_ref": "T1E01", "status": "CANON"}\n'
            "  ]\n"
            "}"
        )
        try:
            raw = self._call_openai(system_audit, user_audit, model=model, max_tokens=2000, temperature=0.35, json_mode=True)
            return _extract_json_block(raw)
        except Exception as exc:
            return {
                "score_continuidad": "Pendiente",
                "resumen_editorial": f"No se pudo completar la auditoría automática: {exc}",
                "contradicciones": [],
                "ciencia_historia_ok": "",
                "que_cambia_para_lector": "",
                "sugerencias_semillas": [],
                "sugerencias_cronologia": [],
            }

    def audit_episode_now(self, novel_id: str, ep_id: str, owner: str, model: str = "") -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        ep = next((e for e in (novel.get("episodes") or []) if e.get("id") == ep_id), None)
        if not ep or not str(ep.get("manuscript") or "").strip():
            raise ValueError("El episodio todavía no tiene manuscrito para auditar.")
        context_text, reviewed = self._build_full_continuity_context(novel, exclude_ep_id=ep_id)
        chosen_model = model or novel.get("llm_model") or DEFAULT_NOVEL_MODEL
        report = self._run_continuity_audit(novel, ep, ep["manuscript"], context_text, chosen_model)
        ep["audit_report"] = report
        ep["canon_reviewed"] = reviewed
        ep["updated_at"] = _now_iso()
        self._write_novel(novel)
        return report

    def approve_episode_canon(self, novel_id: str, ep_id: str, owner: str, apply_suggestions: bool = True) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        ep = next((e for e in (novel.get("episodes") or []) if e.get("id") == ep_id), None)
        if not ep:
            raise KeyError("Episodio no encontrado.")
        if not str(ep.get("manuscript") or "").strip():
            raise ValueError("No se puede aprobar como CANON un episodio vacío.")

        ep["status"] = "CANON"
        ep["approved_at"] = _now_iso()
        ep["updated_at"] = _now_iso()

        # Step 9: Register audit suggestions into Seeds Matrix & Timeline
        audit = ep.get("audit_report") if isinstance(ep.get("audit_report"), dict) else {}
        if apply_suggestions and audit:
            seeds = list(novel.get("seeds") or [])
            existing_quotes = {str(s.get("quote") or "").strip().lower() for s in seeds}
            for s in (audit.get("sugerencias_semillas") or [])[:4]:
                if not isinstance(s, dict):
                    continue
                q = str(s.get("quote") or "").strip()
                if q and q.lower() not in existing_quotes:
                    seeds.append({
                        "id": f"SEM-{len(seeds) + 1:03d}",
                        "location": str(s.get("location") or f"T{ep['season']}E{int(ep['episode_number']):02d}"),
                        "quote": q,
                        "apparent_meaning": str(s.get("apparent_meaning") or ""),
                        "reserved_meaning": str(s.get("reserved_meaning") or ""),
                        "target_episodes": "",
                        "status": str(s.get("status") or "abierta"),
                    })
                    existing_quotes.add(q.lower())
            novel["seeds"] = seeds

            timeline = list(novel.get("timeline") or [])
            existing_events = {str(t.get("event") or "").strip().lower() for t in timeline}
            for t_item in (audit.get("sugerencias_cronologia") or [])[:3]:
                if not isinstance(t_item, dict):
                    continue
                ev = str(t_item.get("event") or "").strip()
                if ev and ev.lower() not in existing_events:
                    timeline.append({
                        "id": f"TL-{len(timeline) + 1:03d}",
                        "date_label": str(t_item.get("date_label") or ""),
                        "event": ev,
                        "episode_ref": str(t_item.get("episode_ref") or f"T{ep['season']}E{int(ep['episode_number']):02d}"),
                        "status": "CANON",
                    })
                    existing_events.add(ev.lower())
            novel["timeline"] = timeline

        self._write_novel(novel)
        return novel

    # ---------- Rule 31: Libro primero (6x9" KDP Novel PDF + Markdown) ----------

    def export_book(self, novel_id: str, owner: str, season: int | None = None, episode_id: str = "") -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        eps = [e for e in (novel.get("episodes") or []) if str(e.get("manuscript") or "").strip()]
        if episode_id:
            eps = [e for e in eps if e.get("id") == episode_id]
        elif season is not None:
            eps = [e for e in eps if int(e.get("season") or 1) == int(season)]
        if not eps:
            raise ValueError("No hay capítulos redactados para exportar todavía.")

        exp_dir = self.novels_dir / _safe_filename(novel_id) / "exports"
        exp_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base_slug = _safe_filename(f"{novel['title']}_{stamp}")

        # 1) Markdown manuscript export
        md_lines = [f"# {novel['title']}", f"*{novel.get('subtitle', '')}*", f"**Autor:** {novel.get('author', '')}", ""]
        for ep in eps:
            md_lines.append(f"## Temporada {ep['season']} · Episodio {int(ep['episode_number']):02d}: {ep['title']}")
            md_lines.append("")
            md_lines.append(str(ep.get("manuscript") or "").strip())
            md_lines.append("\n---\n")
        md_path = exp_dir / f"{base_slug}.md"
        md_path.write_text("\n".join(md_lines), encoding="utf-8")

        # 2) 6x9" KDP Classic Novel PDF (300 DPI, cream-white editorial typography)
        pw, ph = int(6.0 * DPI), int(9.0 * DPI)  # 1800 x 2700 px
        mx, my = int(0.75 * DPI), int(0.80 * DPI)
        cw = pw - 2 * mx

        f_cover_t = _load_serif_font(104, bold=True)
        f_cover_s = _load_serif_font(44, italic=True)
        f_ch_kicker = _load_serif_font(34, bold=True)
        f_ch_title = _load_serif_font(64, bold=True)
        f_body = _load_serif_font(36, bold=False)
        f_hdr = _load_serif_font(26, italic=True)
        f_pg = _load_serif_font(28, bold=False)

        ink = (26, 28, 34)
        accent = (24, 92, 108)
        muted = (110, 116, 126)

        pages: list[Image.Image] = []

        # Half-title / Title page
        p_t = Image.new("RGB", (pw, ph), (255, 255, 255))
        dr = ImageDraw.Draw(p_t)
        dr.line([mx, int(ph * 0.28), pw - mx, int(ph * 0.28)], fill=accent, width=5)
        cy = int(ph * 0.33)
        for line in _wrap_text(dr, novel["title"].upper(), f_cover_t, cw):
            bb = dr.textbbox((0, 0), line, font=f_cover_t)
            dr.text(((pw - (bb[2] - bb[0])) // 2, cy), line, font=f_cover_t, fill=ink)
            cy += 126
        cy += 24
        for line in _wrap_text(dr, novel.get("subtitle", ""), f_cover_s, cw):
            bb = dr.textbbox((0, 0), line, font=f_cover_s)
            dr.text(((pw - (bb[2] - bb[0])) // 2, cy), line, font=f_cover_s, fill=muted)
            cy += 60
        dr.line([mx + 260, cy + 40, pw - mx - 260, cy + 40], fill=accent, width=4)
        author_s = f"Por {novel.get('author', '')}"
        ab = dr.textbbox((0, 0), author_s, font=f_cover_s)
        dr.text(((pw - (ab[2] - ab[0])) // 2, int(ph * 0.78)), author_s, font=f_cover_s, fill=ink)
        pages.append(p_t)

        page_num = 2

        def start_text_page(header: str) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
            nonlocal page_num
            im = Image.new("RGB", (pw, ph), (255, 255, 255))
            d = ImageDraw.Draw(im)
            hb = d.textbbox((0, 0), header[:56], font=f_hdr)
            d.text(((pw - (hb[2] - hb[0])) // 2, int(my * 0.52)), header[:56], font=f_hdr, fill=muted)
            p_str = str(page_num)
            pb = d.textbbox((0, 0), p_str, font=f_pg)
            d.text(((pw - (pb[2] - pb[0])) // 2, ph - int(my * 0.62)), p_str, font=f_pg, fill=muted)
            page_num += 1
            return im, d, my + 24

        line_h = 52
        bottom_limit = ph - my - 40

        for ep in eps:
            # Chapter Opener Page
            im, d, cy = start_text_page(f"{novel['title']} · T{ep['season']}E{int(ep['episode_number']):02d}")
            kicker = f"TEMPORADA {ep['season']}  ·  EPISODIO {int(ep['episode_number']):02d}"
            kb = d.textbbox((0, 0), kicker, font=f_ch_kicker)
            d.text(((pw - (kb[2] - kb[0])) // 2, cy + 60), kicker, font=f_ch_kicker, fill=accent)
            cy += 130
            for tline in _wrap_text(d, ep["title"], f_ch_title, cw):
                tb = d.textbbox((0, 0), tline, font=f_ch_title)
                d.text(((pw - (tb[2] - tb[0])) // 2, cy), tline, font=f_ch_title, fill=ink)
                cy += 80
            d.line([mx + 340, cy + 26, pw - mx - 340, cy + 26], fill=accent, width=3)
            cy += 90

            paragraphs = [p.strip() for p in re.split(r"\n\s*\n", str(ep.get("manuscript") or "")) if p.strip()]
            for p_idx, para in enumerate(paragraphs):
                if para in {"— * —", "***", "---", "* * *"}:
                    if cy + 70 > bottom_limit:
                        pages.append(im)
                        im, d, cy = start_text_page(ep["title"])
                    sb = d.textbbox((0, 0), "✦   ✦   ✦", font=f_hdr)
                    d.text(((pw - (sb[2] - sb[0])) // 2, cy + 16), "✦   ✦   ✦", font=f_hdr, fill=accent)
                    cy += 76
                    continue
                indent_prefix = "    " if p_idx > 0 and not para.startswith(("—", "-", "«", '"')) else ""
                wrapped = _wrap_text(d, indent_prefix + para, f_body, cw)
                for wline in wrapped:
                    if cy + line_h > bottom_limit:
                        pages.append(im)
                        im, d, cy = start_text_page(ep["title"])
                    d.text((mx, cy), wline, font=f_body, fill=ink)
                    cy += line_h
                cy += 16
            pages.append(im)

        pdf_path = exp_dir / f"{base_slug}_kdp_6x9_300dpi.pdf"
        pages[0].save(pdf_path, "PDF", resolution=DPI, save_all=True, append_images=pages[1:])
        return {
            "pdf_file": pdf_path.name,
            "md_file": md_path.name,
            "pages": len(pages),
            "episodes_exported": len(eps),
        }

    # ---------- Rule 31: Audio después (OmniVoice speed=1.0) ----------

    def generate_episode_audio(self, novel_id: str, ep_id: str, owner: str, voice_profile_id: str) -> dict[str, Any]:
        novel = self.get_novel(novel_id, owner)
        if not novel:
            raise KeyError("Novela no encontrada.")
        ep = next((e for e in (novel.get("episodes") or []) if e.get("id") == ep_id), None)
        if not ep or not str(ep.get("manuscript") or "").strip():
            raise ValueError("El episodio debe tener manuscrito antes de generar audiolibro (Regla 31: Libro primero; audio después).")

        profiles = self.voice_profiles_fn(owner)
        profile = next((p for p in profiles if p.get("id") == voice_profile_id), None) or (profiles[0] if profiles else None)
        if not profile:
            raise ValueError("No hay voces guardadas en tu Biblioteca de Voces.")

        exp_dir = self.novels_dir / _safe_filename(novel_id) / "exports"
        exp_dir.mkdir(parents=True, exist_ok=True)
        txt_file = exp_dir / f"{ep_id}_narracion.txt"
        wav_file = exp_dir / f"T{ep['season']}E{int(ep['episode_number']):02d}_{_safe_filename(ep['title'])}.wav"
        clean_text = re.sub(r"[*_#`]+", "", str(ep["manuscript"])).strip()
        txt_file.write_text(clean_text, encoding="utf-8")

        jkey = f"{novel_id}:{ep_id}:audio"
        if self._running_jobs.get(jkey, {}).get("status") == "running":
            return self._running_jobs[jkey]

        job = {"status": "running", "phase": "synthesizing_audio", "progress": 15, "message": f"Narrando audiolibro con {profile.get('name')} (OmniVoice speed=1.0)…"}
        self._running_jobs[jkey] = job

        def _worker():
            try:
                omni_py = str(self.omnivoice_runtime_dir / ".venv" / "bin" / "python")
                env = os.environ.copy()
                env.update({"CUDA_VISIBLE_DEVICES": str(int(self.active_gpu_fn())), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})
                voice_type = str(profile.get("voice_type") or "clone")
                if voice_type == "design":
                    inst = exp_dir / f"{ep_id}_inst.txt"
                    inst.write_text(str(profile.get("design_prompt") or "warm cinematic Spanish audiobook narrator"), encoding="utf-8")
                    cmd = [
                        omni_py, str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                        "--model-dir", str(self.omnivoice_model_dir),
                        "--instruction-file", str(inst),
                        "--text-file", str(txt_file),
                        "--language", str(profile.get("language") or "Spanish"),
                        "--seed", str(int(profile.get("seed") or 42)),
                        "--output", str(wav_file),
                    ]
                else:
                    ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile.get("reference_id") or "")
                    if not ref_path or not ref_path.is_file():
                        raise RuntimeError("No se encontró el archivo de referencia de la voz seleccionada.")
                    cmd = [
                        omni_py, str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                        "--model-dir", str(self.omnivoice_model_dir),
                        "--reference", str(ref_path),
                        "--reference-text", str(profile.get("reference_text") or "").strip(),
                        "--text-file", str(txt_file),
                        "--language", str(profile.get("language") or "Spanish"),
                        "--output", str(wav_file),
                    ]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, env=env)
                if proc.returncode != 0 or not wav_file.is_file():
                    tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-3:]
                    raise RuntimeError(" | ".join(tail) or "OmniVoice falló.")
                nov = self._read_novel(novel_id)
                if nov:
                    for item in nov.get("episodes") or []:
                        if item.get("id") == ep_id:
                            item["audio_file"] = wav_file.name
                            break
                    self._write_novel(nov)
                self._running_jobs[jkey] = {"status": "completed", "progress": 100, "audio_file": wav_file.name, "message": "Audiolibro del episodio listo."}
            except Exception as exc:
                self._running_jobs[jkey] = {"status": "failed", "progress": 0, "error": str(exc), "message": f"Error de audiolibro: {exc}"}

        threading.Thread(target=_worker, daemon=True).start()
        return job
