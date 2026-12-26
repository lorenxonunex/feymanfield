"""SFW AI Influencer Studio (Editorial Photo Shoot + Batch Videos) for FeymanField.

Creates consistent virtual influencer lifestyle, travel, and fashion content
(strictly SFW / editorial):
- Character profile library (upload face/portrait reference + name + style notes).
- Idea generator ("Desarrollar ideas") for travel/lifestyle/fashion shoots.
- Selectable local Feyman Engine Image Model + Image LoRAs (with per-LoRA weights).
- Selectable local Feyman Engine Video Model + Video LoRAs (with per-LoRA weights).
- High-quality photo shoot (4–20 photos) exported individually and as a ZIP pack.
- Batch video generation (e.g., 4 videos × 1:30 min) anchored via I2V to the
  generated high-quality session photos for visual consistency, with optional
  OmniVoice (speed=1.0) vlog narration.
"""

from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import queue
import re
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote
from urllib.request import Request, urlopen

from PIL import Image

SFW_NEGATIVE_BASE = (
    "nudity, nsfw, explicit, lingerie, underwear, swimsuit, suggestive, sexual, "
    "deformed, distorted face, extra limbs, blurry, lowres, watermark, text, logo, bad anatomy"
)

INFLUENCER_STYLES: list[dict[str, str]] = [
    {"id": "travel_cinematic", "label": "Viaje Cinemático (Europa / Destinos)", "en": "cinematic luxury travel editorial photography, natural sunlight, architectural backdrop, stylish full casual travel outfit"},
    {"id": "fashion_editorial", "label": "Moda Editorial Alta Costura", "en": "high-fashion magazine editorial photography, sharp 85mm lens, designer streetwear and tailored coat, soft natural lighting"},
    {"id": "lifestyle_cafe", "label": "Lifestyle Urbano & Cafeterías", "en": "candid urban lifestyle photography, cozy European cafe and cobblestone streets, chic everyday outfit, warm film tones"},
    {"id": "golden_hour", "label": "Golden Hour / Atardecer", "en": "golden hour outdoor portrait photography, warm sunset rim light, breezy stylish dress or jacket, shallow depth of field"},
    {"id": "wellness_sport", "label": "Bienestar, Deporte & Mañana Activa", "en": "bright morning wellness lifestyle photography, modern athletic streetwear, city park or sunlit studio, fresh natural look"},
]

INFLUENCER_RATIOS: dict[str, dict[str, Any]] = {
    "9:16": {"id": "9:16", "label": "9:16 Vertical 2K (Reels / TikTok / Stories)", "img_res": "1440x2560", "vid_res": "480x832", "out_w": 1080, "out_h": 1920},
    "4:5": {"id": "4:5", "label": "4:5 Editorial 2K (Instagram Feed)", "img_res": "1664x2080", "vid_res": "640x800", "out_w": 1080, "out_h": 1350},
    "16:9": {"id": "16:9", "label": "16:9 Cinemático 2K (YouTube / Web)", "img_res": "2560x1440", "vid_res": "832x480", "out_w": 1920, "out_h": 1080},
    "1:1": {"id": "1:1", "label": "1:1 Cuadrado 2K (Portafolio / Post)", "img_res": "2048x2048", "vid_res": "720x720", "out_w": 1080, "out_h": 1080},
}

INFLUENCER_QUALITY_PRESETS: list[dict[str, Any]] = [
    {"id": "ultra_editorial", "label": "Ultra Editorial (85mm · Nitidez revista)", "steps_delta": 4, "prompt_en": "shot on Sony A7R V 85mm f/1.8, ultra-detailed skin texture, crisp editorial color grading, natural catchlights, 8k raw photo"},
    {"id": "natural_candid", "label": "Natural Espontáneo (35mm · Fotografía real)", "steps_delta": 0, "prompt_en": "shot on Leica Q3 35mm, authentic candid street photography, natural daylight, subtle film grain, true-to-life colors"},
    {"id": "luxury_magazine", "label": "Revista de Lujo (50mm · Iluminación pro)", "steps_delta": 6, "prompt_en": "shot on Hasselblad X2D 50mm, luxury travel magazine cover quality, rich dynamic range, immaculate lighting and composition"},
]

VIDEO_DURATION_OPTIONS: list[dict[str, Any]] = [
    {"seconds": 15, "label": "0:15 (Clip rápido / Story)"},
    {"seconds": 30, "label": "0:30 (Reel estándar)"},
    {"seconds": 60, "label": "1:00 (Reel largo / Vlog corto)"},
    {"seconds": 90, "label": "1:30 (Video completo recomendado)"},
    {"seconds": 120, "label": "2:00 (Vlog extendido)"},
]


def influencer_catalog() -> dict[str, Any]:
    return {
        "styles": INFLUENCER_STYLES,
        "ratios": list(INFLUENCER_RATIOS.values()),
        "quality_presets": INFLUENCER_QUALITY_PRESETS,
        "video_durations": VIDEO_DURATION_OPTIONS,
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _safe_name(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", str(name or "").strip()).strip("._") or "file"


def _extract_json(raw: str) -> dict[str, Any]:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e > s:
        text = text[s : e + 1]
    return json.loads(text)


def _probe_duration(path: Path, ffprobe_bin: str = "ffprobe") -> float:
    try:
        out = subprocess.run(
            [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=25, check=True,
        )
        return max(0.0, float((out.stdout or "0").strip() or 0.0))
    except Exception:
        return 0.0


def _read_meminfo_gb() -> tuple[float, float]:
    """Return (mem_available_gb, swap_free_gb) from /proc/meminfo."""
    mem_avail_kb = 0.0
    swap_free_kb = 0.0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                mem_avail_kb = float(line.split()[1])
            elif line.startswith("SwapFree:"):
                swap_free_kb = float(line.split()[1])
    except Exception:
        return (16.0, 0.0)
    return (mem_avail_kb / (1024.0 * 1024.0), swap_free_kb / (1024.0 * 1024.0))


class InfluencerStudioManager:
    """Manages SFW virtual influencer character profiles, photo shoots, and batch video projects."""

    def __init__(
        self,
        root_dir: Path,
        data_dir: Path,
        engine_url_fn: Callable[[], str],
        engine_request_fn: Callable[..., Any],
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        omnivoice_runtime_dir: Path,
        omnivoice_model_dir: Path,
        engine_app_dir: Path,
        active_gpu_fn: Callable[[], int],
        engine_urls_fn: Callable[[], list[str]] | None = None,
    ):
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.studio_dir = self.data_dir / "influencer_studio"
        self.profiles_dir = self.data_dir / "influencer_profiles"
        self.studio_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_file = self.data_dir / "influencer_profiles.json"
        self.projects_file = self.data_dir / "influencer_projects.json"

        self.engine_url_fn = engine_url_fn
        self.engine_request_fn = engine_request_fn
        self.engine_urls_fn = engine_urls_fn
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.active_gpu_fn = active_gpu_fn
        self._lock = threading.RLock()
        self._dispatch_lock = threading.Lock()
        self._active_gpu_tasks = 0
        self._last_dispatch_ts = 0.0
        self._cancel_flags: set[str] = set()

    def _resolve_media_bin(self, name: str) -> str:
        for sub in ("ffmpeg_wrappers", "ffmpeg_bins"):
            cand = self.engine_app_dir / sub / name
            if cand.is_file():
                return str(cand)
        return name

    # ---------- Persistence Helpers ----------

    def _read_list(self, path: Path) -> list[dict[str, Any]]:
        with self._lock:
            if not path.is_file():
                return []
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def _write_list(self, path: Path, items: list[dict[str, Any]]) -> None:
        with self._lock:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)

    # ---------- Character Profile Library ----------

    def list_profiles(self, owner: str) -> list[dict[str, Any]]:
        projects = [p for p in self._read_list(self.projects_file) if p.get("owner") == owner]
        counts: dict[str, list[int]] = {}
        for proj in projects:
            pid = str(proj.get("profile_id") or "")
            if not pid:
                continue
            c = counts.setdefault(pid, [0, 0])
            pdir = self.studio_dir / str(proj.get("id") or "")
            for ph in proj.get("photos") or []:
                fname = str(ph.get("file") or "").strip()
                if fname and (pdir / Path(fname).name).is_file():
                    c[0] += 1
            for v in proj.get("videos") or []:
                fname = str(v.get("file") or "").strip()
                if fname and (pdir / Path(fname).name).is_file():
                    c[1] += 1
        out = []
        for p in self._read_list(self.profiles_file):
            if p.get("owner") == owner:
                copy = dict(p)
                copy["face_url"] = f"/api/influencer/profiles/{p['id']}/face"
                pc, vc = counts.get(p["id"], [0, 0])
                copy["album_photo_count"] = pc
                copy["album_video_count"] = vc
                out.append(copy)
        return out

    def get_profile_album(self, profile_id: str, owner: str) -> dict[str, Any] | None:
        prof = self.get_profile(profile_id, owner)
        if not prof:
            return None
        photos: list[dict[str, Any]] = []
        videos: list[dict[str, Any]] = []
        project_ids: set[str] = set()
        for proj in self._read_list(self.projects_file):
            if proj.get("owner") != owner or proj.get("profile_id") != profile_id:
                continue
            pid = str(proj.get("id") or "")
            if not pid:
                continue
            pdir = self.studio_dir / pid
            title = str(proj.get("title") or "Sesión").strip()
            created_at = str(proj.get("created_at") or proj.get("updated_at") or "")
            has_media = False
            for ph in proj.get("photos") or []:
                fname = Path(str(ph.get("file") or "")).name
                if fname and (pdir / fname).is_file():
                    has_media = True
                    photos.append({
                        "project_id": pid,
                        "project_title": title,
                        "index": int(ph.get("index") or 0),
                        "label": str(ph.get("label") or f"Foto {ph.get('index', '')}").strip(),
                        "file": fname,
                        "url": f"/api/influencer/projects/{quote(pid)}/file/{quote(fname)}",
                        "created_at": created_at,
                    })
            for v in proj.get("videos") or []:
                fname = Path(str(v.get("file") or "")).name
                if fname and (pdir / fname).is_file():
                    has_media = True
                    videos.append({
                        "project_id": pid,
                        "project_title": title,
                        "index": int(v.get("index") or 0),
                        "title": str(v.get("title") or f"Video {v.get('index', '')}").strip(),
                        "duration_seconds": int(v.get("duration_seconds") or 0),
                        "file": fname,
                        "url": f"/api/influencer/projects/{quote(pid)}/file/{quote(fname)}",
                        "created_at": created_at,
                    })
            if has_media:
                project_ids.add(pid)
        prof_copy = dict(prof)
        prof_copy["face_url"] = f"/api/influencer/profiles/{prof['id']}/face"
        return {
            "profile": prof_copy,
            "photo_count": len(photos),
            "video_count": len(videos),
            "project_count": len(project_ids),
            "zip_url": f"/api/influencer/profiles/{quote(profile_id)}/album/zip" if (photos or videos) else "",
            "photos": photos,
            "videos": videos,
        }

    def build_profile_album_zip(self, profile_id: str, owner: str) -> Path | None:
        album = self.get_profile_album(profile_id, owner)
        if not album or (not album["photos"] and not album["videos"]):
            return None
        albums_dir = self.profiles_dir / "albums"
        albums_dir.mkdir(parents=True, exist_ok=True)
        safe_prof = _safe_name(album["profile"].get("name") or profile_id)
        zip_path = albums_dir / f"album_{safe_prof}_{profile_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in album["photos"]:
                src = self.studio_dir / item["project_id"] / item["file"]
                if src.is_file():
                    folder = _safe_name(item["project_title"])[:48]
                    zf.write(src, arcname=f"fotos/{folder}_{item['project_id'][:6]}/{item['file']}")
            for item in album["videos"]:
                src = self.studio_dir / item["project_id"] / item["file"]
                if src.is_file():
                    folder = _safe_name(item["project_title"])[:48]
                    zf.write(src, arcname=f"videos/{folder}_{item['project_id'][:6]}/{item['file']}")
        return zip_path if zip_path.is_file() else None

    def get_profile(self, profile_id: str, owner: str) -> dict[str, Any] | None:
        for p in self._read_list(self.profiles_file):
            if p.get("id") == profile_id and p.get("owner") == owner:
                return p
        return None

    def resolve_profile_face(self, profile_id: str, owner: str) -> Path | None:
        prof = self.get_profile(profile_id, owner)
        if not prof or not prof.get("face_filename"):
            return None
        target = (self.profiles_dir / Path(prof["face_filename"]).name).resolve()
        if not target.is_file() or self.profiles_dir.resolve() not in target.parents:
            return None
        return target

    def create_profile(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("Escribe un nombre para la influencer.")
        appearance = str(payload.get("appearance") or "").strip()[:600]
        image_data = str(payload.get("face_image") or "").strip()
        if not image_data:
            raise ValueError("Sube una foto de rostro/retrato de referencia.")
        match = re.fullmatch(r"data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)", image_data)
        if not match:
            raise ValueError("La imagen debe estar en formato PNG, JPG o WebP.")
        raw = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
        if not raw or len(raw) > 15 * 1024 * 1024:
            raise ValueError("La imagen de rostro debe pesar menos de 15 MB.")

        pid = uuid.uuid4().hex[:12]
        face_name = f"{pid}_face.png"
        face_path = self.profiles_dir / face_name
        tmp_path = self.profiles_dir / f"{pid}_raw"
        tmp_path.write_bytes(raw)
        try:
            Image.open(tmp_path).convert("RGB").save(face_path, "PNG")
        finally:
            tmp_path.unlink(missing_ok=True)

        profile = {
            "id": pid,
            "owner": owner,
            "name": name,
            "appearance": appearance or "stylish young adult woman, natural friendly expression, consistent facial features",
            "face_filename": face_name,
            "created_at": _now_iso(),
        }
        items = self._read_list(self.profiles_file)
        items.insert(0, profile)
        self._write_list(self.profiles_file, items[:80])
        res = dict(profile)
        res["face_url"] = f"/api/influencer/profiles/{pid}/face"
        return res

    def delete_profile(self, profile_id: str, owner: str) -> bool:
        with self._lock:
            items = self._read_list(self.profiles_file)
            kept = [p for p in items if not (p.get("id") == profile_id and p.get("owner") == owner)]
            if len(kept) == len(items):
                return False
            self._write_list(self.profiles_file, kept)
            return True

    # ---------- Projects Persistence ----------

    def list_projects(self, owner: str) -> list[dict[str, Any]]:
        return [p for p in self._read_list(self.projects_file) if p.get("owner") == owner]

    def get_project(self, project_id: str, owner: str) -> dict[str, Any] | None:
        for p in self._read_list(self.projects_file):
            if p.get("id") == project_id and p.get("owner") == owner:
                return p
        return None

    def _save_project(self, project: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            items = self._read_list(self.projects_file)
            project["updated_at"] = _now_iso()
            replaced = False
            for i, ex in enumerate(items):
                if ex.get("id") == project.get("id"):
                    items[i] = project
                    replaced = True
                    break
            if not replaced:
                items.insert(0, project)
            self._write_list(self.projects_file, items[:100])
        return project

    def _update_project(self, project_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            items = self._read_list(self.projects_file)
            for i, item in enumerate(items):
                if item.get("id") == project_id:
                    item.update(fields)
                    item["updated_at"] = _now_iso()
                    items[i] = item
                    self._write_list(self.projects_file, items)
                    return item
        return None

    def delete_project(self, project_id: str, owner: str) -> bool:
        with self._lock:
            items = self._read_list(self.projects_file)
            kept = [p for p in items if not (p.get("id") == project_id and p.get("owner") == owner)]
            if len(kept) == len(items):
                return False
            self._write_list(self.projects_file, kept)
            return True

    def resolve_project_file(self, project_id: str, owner: str, filename: str) -> Path | None:
        if not self.get_project(project_id, owner):
            return None
        safe = Path(filename).name
        root = (self.studio_dir / project_id).resolve()
        target = (root / safe).resolve()
        if not target.is_file() or root not in target.parents:
            return None
        return target

    # ---------- OpenAI Helper ----------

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
                        api_key = str(services.get("llm_openai_api_key") or "").strip()
                    rurl = str(services.get("llm_remote_url") or "").strip().rstrip("/")
                    if rurl:
                        base_url = rurl if rurl.endswith("/v1") else f"{rurl}/v1"
            except Exception:
                pass
        if not base_url.endswith("/v1"):
            base_url = f"{base_url}/v1"
        return api_key, base_url

    def _call_llm_json(self, system_prompt: str, user_prompt: str, max_tokens: int = 3600, temperature: float = 0.78) -> dict[str, Any] | None:
        api_key, base_url = self._resolve_openai_config()
        if not api_key:
            return None
        body = {
            "model": "gpt-4o-mini",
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
        return _extract_json(content)

    # ---------- Step 1: Develop Editorial Ideas (SFW) ----------

    def develop_ideas(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        seed = str(payload.get("theme_seed") or payload.get("idea") or "").strip()[:300]
        if not seed:
            raise ValueError("Escribe una idea o destino (ejemplo: 'Paseando por Roma').")
        style_id = str(payload.get("style_id") or "travel_cinematic").strip()
        style_label = next((s["label"] for s in INFLUENCER_STYLES if s["id"] == style_id), style_id)

        system_prompt = (
            "You are a creative director for strictly SFW luxury travel, fashion, and lifestyle social media campaigns. "
            "All outfits, poses, and locations MUST be 100% family-friendly, classy, fully clothed editorial travel/fashion content. "
            "Return ONLY valid JSON."
        )
        user_prompt = (
            f"Create 6 distinct SFW photo-shoot + video-series campaign ideas for a virtual lifestyle influencer based on: '{seed}'.\n"
            f"- Editorial style: {style_label}\n"
            "- Language for titles/descriptions: Spanish.\n"
            "Return JSON:\n"
            '{"ideas": [{"id": "idea_1", "title": "Campaign title", "vibe": "Short 2-3 word aesthetic tag", '
            '"outfit_summary": "Classy SFW outfit description", "locations": ["3 iconic spots"], '
            '"hook": "1-sentence concept description"}]}'
        )
        parsed = None
        try:
            parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=2000, temperature=0.82)
        except Exception:
            parsed = None

        raw_ideas = (parsed or {}).get("ideas") if isinstance(parsed, dict) else None
        if not isinstance(raw_ideas, list) or not raw_ideas:
            raw_ideas = [
                {"id": "idea_1", "title": f"Mañana de Café y Arquitectura: {seed}", "vibe": "Editorial Mañana", "outfit_summary": "Blazer ligero beige, blusa blanca, pantalones de lino y gafas de sol", "locations": ["Plaza histórica", "Cafetería con terraza", "Calle empedrada"], "hook": f"Recorrido relajado disfrutando la luz suave de la mañana en {seed}."},
                {"id": "idea_2", "title": f"Atardecer Dorado en {seed}", "vibe": "Golden Hour", "outfit_summary": "Vestido midi elegante de verano, chaqueta ligera y bolso cruzado", "locations": ["Mirador panorámico", "Puente clásico", "Paseo peatonal"], "hook": f"Retratos cinematográficos y videos al atardecer recorriendo {seed}."},
                {"id": "idea_3", "title": f"Moda Urbana y Street Style: {seed}", "vibe": "Street Fashion", "outfit_summary": "Gabardina moderna, jeans rectos, botines y bufanda de seda", "locations": ["Avenida principal", "Galería clásica", "Escalinatas icónicas"], "hook": f"Sesión estilo revista de moda capturando el pulso urbano de {seed}."},
                {"id": "idea_4", "title": f"Día de Museos, Arte y Helado en {seed}", "vibe": "Lifestyle Cultural", "outfit_summary": "Suéter fino, falda midi plisada y zapatillas blancas limpias", "locations": ["Patio de museo", "Fuente emblemática", "Heladería artesanal"], "hook": f"Contenido cercano tipo vlog de viaje explorando rincones culturales de {seed}."},
                {"id": "idea_5", "title": f"Escapada Fotogénica: Secretos de {seed}", "vibe": "Viaje Exclusivo", "outfit_summary": "Conjunto monocromático elegante en tonos tierra y sombrero de ala", "locations": ["Jardín botánico", "Balcón con vista", "Callejón con flores"], "hook": f"Descubre los rincones más fotogénicos y elegantes de {seed}."},
                {"id": "idea_6", "title": f"Noche de Luces y Cena Elegante en {seed}", "vibe": "Nocturno Chic", "outfit_summary": "Abrigo estructurado negro, top elegante y accesorios dorados discretos", "locations": ["Bulevar iluminado", "Terraza de restaurante", "Plaza nocturna"], "hook": f"Sesión nocturna sofisticada entre luces cálidas y ambiente europeo en {seed}."},
            ]
        return {"theme_seed": seed, "ideas": raw_ideas[:6]}

    # ---------- Step 2: Plan Photo Shoot + Batch Videos ----------

    def _sanitize_loras(self, raw_loras: Any) -> list[dict[str, Any]]:
        cleaned: list[dict[str, Any]] = []
        if not isinstance(raw_loras, list):
            return cleaned
        for item in raw_loras[:8]:
            if isinstance(item, dict) and str(item.get("name") or "").strip():
                try:
                    strength = max(0.05, min(2.0, float(item.get("strength", 1.0))))
                except (TypeError, ValueError):
                    strength = 1.0
                cleaned.append({"name": str(item["name"]).strip(), "strength": round(strength, 2)})
        return cleaned

    def plan_session(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        profile_id = str(payload.get("profile_id") or "").strip()
        profile = self.get_profile(profile_id, owner) if profile_id else None
        if not profile:
            raise ValueError("Selecciona o crea primero un perfil de influencer con foto de rostro.")

        title = str(payload.get("title") or payload.get("theme_seed") or "").strip()[:160]
        if not title:
            raise ValueError("Escribe un tema o selecciona una idea (ej.: 'Paseando por Roma').")
        theme_seed = str(payload.get("theme_seed") or title).strip()[:300]
        style_id = str(payload.get("style_id") or "travel_cinematic").strip()
        ratio = str(payload.get("ratio") or "9:16").strip()
        if ratio not in INFLUENCER_RATIOS:
            ratio = "9:16"
        quality_id = str(payload.get("quality_id") or "ultra_editorial").strip()
        photo_count = max(4, min(20, int(payload.get("photo_count") or 8)))
        video_count = max(0, min(8, int(payload.get("video_count") if payload.get("video_count") is not None else 4)))
        video_duration_sec = max(10, min(180, int(payload.get("video_duration_seconds") or 90)))

        image_model = str(payload.get("image_model") or "qwen_image_2512_20B").strip()
        video_model = str(payload.get("video_model") or "").strip()
        image_loras = self._sanitize_loras(payload.get("image_loras"))
        video_loras = self._sanitize_loras(payload.get("video_loras"))
        voice_profile_id = str(payload.get("voice_profile_id") or "").strip()

        style_obj = next((s for s in INFLUENCER_STYLES if s["id"] == style_id), INFLUENCER_STYLES[0])
        qual_obj = next((q for q in INFLUENCER_QUALITY_PRESETS if q["id"] == quality_id), INFLUENCER_QUALITY_PRESETS[0])

        system_prompt = (
            "You are a luxury travel & fashion editorial photographer and video director. "
            "Strictly SFW: every photo and video scene MUST feature classy, fully clothed everyday/travel/fashion attire, "
            "tasteful poses, and scenic architecture/cafes/streets. Return ONLY valid JSON."
        )
        user_prompt = (
            f"Plan a complete SFW photo shoot ({photo_count} photos) and video batch ({video_count} videos of {video_duration_sec}s each).\n"
            f"- Campaign: {title} ({theme_seed})\n"
            f"- Influencer character notes: {profile.get('name')} — {profile.get('appearance')}\n"
            f"- Style: {style_obj['label']} ({style_obj['en']})\n"
            f"- Photo quality: {qual_obj['prompt_en']}\n\n"
            "Return JSON:\n"
            "{\n"
            '  "title": "Refined Spanish title",\n'
            '  "summary": "2-sentence Spanish campaign summary",\n'
            '  "photos": [\n'
            '    {"index": 1, "label": "Short Spanish shot label", "prompt_en": "Detailed SFW editorial photography prompt in English describing pose, classy fitted everyday/travel outfit (avoid bulky oversized coats unless requested), iconic setting, camera framing, lighting, strictly preserving the exact same face, hair, and natural body proportions and silhouette from the reference photo"}\n'
            "  ],\n"
            '  "videos": [\n'
            '    {"index": 1, "title": "Spanish video title", "motion_prompt_en": "Natural cinematic camera and subject motion in English (walking, smiling, turning toward view, breeze in hair, smooth gimbal pan), strictly SFW", "vlog_narration_es": "Optional short warm Spanish vlog voiceover (~40-60 words) matching this travel/lifestyle moment"}\n'
            "  ]\n"
            "}\n"
            f"CRITICAL: Include exactly {photo_count} distinct photos and {video_count} distinct videos."
        )

        parsed = None
        try:
            parsed = self._call_llm_json(system_prompt, user_prompt, max_tokens=4500, temperature=0.76)
        except Exception:
            parsed = None

        photos_raw = (parsed or {}).get("photos") if isinstance(parsed, dict) else None
        videos_raw = (parsed or {}).get("videos") if isinstance(parsed, dict) else None

        photos: list[dict[str, Any]] = []
        shot_templates = [
            ("Retrato editorial primer plano", "close-up editorial portrait smiling warmly, chic fitted knit top and delicate necklace, iconic sunlit street background, 85mm shallow depth of field"),
            ("Caminando por la avenida", "full-body candid walking shot along scenic historic street, flattering fitted casual travel outfit with crossbody bag, golden sunlight, natural motion"),
            ("Café en terraza europea", "seated at an outdoor European cafe table holding an espresso cup, stylish fitted casual top, relaxed elegant pose, warm afternoon light"),
            ("Vista panorámica al atardecer", "standing near a scenic stone balcony overlooking historic rooftops at golden hour, fitted summer midi dress, looking over shoulder with gentle smile"),
            ("Detalle arquitectónico y moda", "medium editorial fashion shot beside classical arches and columns, flattering fitted chic blouse and high-waisted trousers, crisp magazine lighting"),
            ("Paseo entre plazas y fuentes", "candid three-quarter portrait near a landmark stone fountain, breezy fitted stylish outfit, vibrant daylight"),
            ("Galería y tiendas locales", "lifestyle portrait strolling past boutique storefronts and cobblestone alley, fitted casual top and jeans, holding a small paper coffee cup, warm film tone"),
            ("Atardecer cinematográfico", "cinematic wide-medium portrait bathed in warm sunset glow, flattering fitted dress, wind gently moving hair, calm confident expression"),
        ]
        for i in range(photo_count):
            item = photos_raw[i] if isinstance(photos_raw, list) and i < len(photos_raw) and isinstance(photos_raw[i], dict) else {}
            tpl_label, tpl_en = shot_templates[i % len(shot_templates)]
            photos.append({
                "index": i + 1,
                "label": str(item.get("label") or f"Foto {i + 1}: {tpl_label}").strip(),
                "prompt_en": str(
                    item.get("prompt_en")
                    or f"Editorial SFW portrait of {profile.get('appearance')}, {tpl_en}, theme: {theme_seed}, {style_obj['en']}, {qual_obj['prompt_en']}"
                ).strip(),
                "status": "pending",
                "file": "",
            })

        videos: list[dict[str, Any]] = []
        vid_templates = [
            ("Paseo matutino", "Smooth cinematic gimbal tracking shot as she walks calmly along the sunlit historic street, smiling naturally and looking around at the architecture, gentle breeze, realistic motion"),
            ("Momento café y estilo", "Gentle slow dolly-in as she enjoys coffee at a charming outdoor terrace, subtle natural smile and head movement, warm sunlight flickering through leaves"),
            ("Explorando rincones icónicos", "Fluid cinematic pan following her strolling past historic arches and plazas, natural relaxed posture, golden afternoon light"),
            ("Atardecer inolvidable", "Dreamy golden hour handheld cinematic shot as she pauses at a scenic overlook, soft breeze moving hair, warm sunset glow"),
        ]
        for i in range(video_count):
            item = videos_raw[i] if isinstance(videos_raw, list) and i < len(videos_raw) and isinstance(videos_raw[i], dict) else {}
            vt_label, vt_en = vid_templates[i % len(vid_templates)]
            videos.append({
                "index": i + 1,
                "title": str(item.get("title") or f"Video {i + 1}: {vt_label} ({title})").strip(),
                "duration_seconds": video_duration_sec,
                "motion_prompt_en": str(item.get("motion_prompt_en") or vt_en).strip(),
                "vlog_narration_es": str(item.get("vlog_narration_es") or f"Acompáñame en este recorrido por {theme_seed}. Cada rincón tiene una luz increíble y quería compartir este momento contigo.").strip(),
                "status": "pending",
                "file": "",
            })

        project_id = uuid.uuid4().hex[:12]
        (self.studio_dir / project_id).mkdir(parents=True, exist_ok=True)
        project = {
            "id": project_id,
            "owner": owner,
            "status": "planned",
            "phase": "planned",
            "progress": 0,
            "message": f"Plan listo: {photo_count} fotos HQ + {video_count} videos de {video_duration_sec}s. Revisa y pulsa Generar.",
            "error": "",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "profile_id": profile["id"],
            "profile_name": profile["name"],
            "title": str((parsed or {}).get("title") or title).strip(),
            "summary": str((parsed or {}).get("summary") or f"Sesión editorial SFW y videos de {profile['name']} en {theme_seed}.").strip(),
            "theme_seed": theme_seed,
            "style_id": style_id,
            "ratio": ratio,
            "quality_id": quality_id,
            "photo_count": photo_count,
            "video_count": video_count,
            "video_duration_seconds": video_duration_sec,
            "image_model": image_model,
            "video_model": video_model,
            "image_loras": image_loras,
            "video_loras": video_loras,
            "voice_profile_id": voice_profile_id,
            "photos": photos,
            "videos": videos,
            "zip_file": "",
        }
        return self._save_project(project)

    # ---------- Step 3: Production Worker ----------

    def cancel_production(self, project_id: str, owner: str) -> dict[str, Any]:
        proj = self.get_project(project_id, owner)
        if not proj:
            raise KeyError("Proyecto no encontrado.")
        self._cancel_flags.add(project_id)
        return self._update_project(project_id, status="cancelled", phase="cancelled", message="Cancelación solicitada.") or proj

    def update_prompts(self, project_id: str, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        proj = self.get_project(project_id, owner)
        if not proj:
            raise KeyError("Proyecto no encontrado.")
        if isinstance(payload.get("photos"), list):
            for upd in payload["photos"]:
                if not isinstance(upd, dict):
                    continue
                idx = int(upd.get("index") or 0)
                for ph in proj.get("photos") or []:
                    if int(ph.get("index") or 0) == idx:
                        if "prompt_en" in upd:
                            ph["prompt_en"] = str(upd["prompt_en"] or "").strip()
                        if "label" in upd and str(upd["label"] or "").strip():
                            ph["label"] = str(upd["label"]).strip()
        if isinstance(payload.get("videos"), list):
            for upd in payload["videos"]:
                if not isinstance(upd, dict):
                    continue
                idx = int(upd.get("index") or 0)
                for v in proj.get("videos") or []:
                    if int(v.get("index") or 0) == idx:
                        if "motion_prompt_en" in upd:
                            v["motion_prompt_en"] = str(upd["motion_prompt_en"] or "").strip()
                        if "vlog_narration_es" in upd:
                            v["vlog_narration_es"] = str(upd["vlog_narration_es"] or "").strip()
        return self._save_project(proj)

    def start_production(self, project_id: str, owner: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        proj = self.get_project(project_id, owner)
        if not proj:
            raise KeyError("Proyecto no encontrado.")
        if isinstance(payload, dict):
            if payload.get("video_steps") not in (None, "", 0, "0"):
                try:
                    vs = int(payload["video_steps"])
                    if 1 <= vs <= 50:
                        proj["video_steps"] = vs
                except (TypeError, ValueError):
                    pass
            elif "video_steps" in payload:
                proj["video_steps"] = None
        if proj.get("status") == "running":
            return proj
        if payload:
            for k in ("image_model", "video_model", "voice_profile_id", "ratio", "quality_id"):
                if k in payload and payload[k] is not None:
                    proj[k] = str(payload[k]).strip()
            if "image_loras" in payload:
                proj["image_loras"] = self._sanitize_loras(payload["image_loras"])
            if "video_loras" in payload:
                proj["video_loras"] = self._sanitize_loras(payload["video_loras"])
            self._save_project(proj)
            if isinstance(payload.get("photos"), list) or isinstance(payload.get("videos"), list):
                proj = self.update_prompts(project_id, owner, payload)

        self._cancel_flags.discard(project_id)
        gpu_id = self.active_gpu_fn()
        proj = self._update_project(
            project_id,
            status="running",
            phase="starting",
            progress=2,
            error="",
            message="Iniciando sesión de fotos HQ y producción de videos…",
        ) or proj
        t = threading.Thread(
            target=self._run_worker,
            args=(project_id, owner, gpu_id, bool((payload or {}).get("photos_only", False))),
            daemon=True,
        )
        t.start()
        return proj

    def _available_engine_urls(self) -> list[str]:
        urls: list[str] = []
        if callable(self.engine_urls_fn):
            try:
                for u in (self.engine_urls_fn() or []):
                    clean = str(u or "").strip().rstrip("/")
                    if clean and clean not in urls:
                        urls.append(clean)
            except Exception:
                pass
        if not urls:
            primary = str(self.engine_url_fn() or "").strip().rstrip("/")
            if primary:
                urls.append(primary)
        return urls

    def _engine_http_json(self, base_url: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        req = Request(
            f"{base_url.rstrip('/')}{path}",
            data=body,
            method=method,
            headers={"Content-Type": "application/json"} if body else {},
        )
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _backend_is_idle(self, base_url: str) -> bool:
        try:
            jobs_resp = self._engine_http_json(base_url, "/api/v1/jobs", timeout=10) or {}
            for j in (jobs_resp.get("jobs") or []):
                st = str(j.get("status") or "").lower()
                if st in {"running", "queued", "pending", "processing", "starting"}:
                    return False
            return True
        except Exception:
            return False

    def _ram_budget_for(self, kind: str, model_type: str) -> tuple[float, float, float]:
        """Return (min_mem_avail_gb, min_total_free_gb, stagger_sec) required to launch a 2nd concurrent GPU."""
        m = str(model_type or "").lower()
        if kind == "photo":
            return (14.0, 18.0, 10.0)
        if any(k in m for k in ("minimax_h3", "ltx2", "wan22", "wan_22", "hunyuan")):
            return (24.0, 48.0, 25.0)
        return (16.0, 24.0, 15.0)

    def _acquire_ram_slot(self, kind: str, model_type: str, project_id: str, base_url: str) -> bool:
        """Gate concurrent GPU dispatch based on live MemAvailable + SwapFree to prevent OOM crashes."""
        min_avail, min_total, stagger = self._ram_budget_for(kind, model_type)
        while True:
            if project_id in self._cancel_flags:
                return False
            with self._dispatch_lock:
                active = self._active_gpu_tasks
                now = time.time()
                mem_avail, swap_free = _read_meminfo_gb()
                total_free = mem_avail + swap_free
                stagger_ok = (now - self._last_dispatch_ts) >= stagger
                if active == 0:
                    # First GPU can always run once backend is free
                    self._active_gpu_tasks += 1
                    self._last_dispatch_ts = now
                    return True
                if stagger_ok and mem_avail >= min_avail and total_free >= min_total and self._backend_is_idle(base_url):
                    self._active_gpu_tasks += 1
                    self._last_dispatch_ts = now
                    return True
            time.sleep(3.0)

    def _release_ram_slot(self) -> None:
        with self._dispatch_lock:
            self._active_gpu_tasks = max(0, self._active_gpu_tasks - 1)

    def _engine_generate_and_wait(
        self,
        payload: dict[str, Any],
        project_id: str,
        out_prefix: str,
        timeout_sec: int = 1200,
        base_url: str | None = None,
    ) -> Path | None:
        target_url = str(base_url or self.engine_url_fn()).rstrip("/")
        resp = self._engine_http_json(target_url, "/api/v1/generate", method="POST", payload=payload, timeout=60)
        job_id = str((resp or {}).get("job_id") or "")
        if not job_id:
            return None
        deadline = time.time() + timeout_sec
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
            if st in {"failed", "error", "cancelled"}:
                return None
            if st in {"completed", "done", "succeeded"}:
                outputs = job.get("output_files") or []
                if not outputs:
                    return None
                fname = Path(str(outputs[-1])).name
                req = Request(f"{target_url}/api/v1/file/{quote(fname)}")
                with urlopen(req, timeout=120) as f_resp:
                    raw = f_resp.read()
                dest = self.studio_dir / project_id / f"{out_prefix}_{_safe_name(fname)}"
                dest.write_bytes(raw)
                return dest
        return None

    def _run_worker(self, project_id: str, owner: str, gpu_id: int, photos_only: bool = False) -> None:
        proj = self.get_project(project_id, owner)
        if not proj:
            return
        proj_dir = self.studio_dir / project_id
        proj_dir.mkdir(parents=True, exist_ok=True)
        face_path = self.resolve_profile_face(proj["profile_id"], owner)
        if not face_path:
            self._update_project(project_id, status="failed", phase="failed", error="No se encontró la imagen de rostro del perfil.", message="Error: falta imagen de rostro.")
            return

        ratio_cfg = INFLUENCER_RATIOS.get(proj.get("ratio") or "9:16", INFLUENCER_RATIOS["9:16"])
        qual_cfg = next((q for q in INFLUENCER_QUALITY_PRESETS if q["id"] == proj.get("quality_id")), INFLUENCER_QUALITY_PRESETS[0])
        img_model = str(proj.get("image_model") or "krea2_turbo_edit")
        # krea2_turbo is pure T2I and ignores face reference images; auto-upgrade to krea2_turbo_edit (Identity Edit v1.2)
        if face_path and img_model == "krea2_turbo":
            img_model = "krea2_turbo_edit"
        vid_model = str(proj.get("video_model") or "")
        img_loras = proj.get("image_loras") or []
        vid_loras = proj.get("video_loras") or []
        backend_urls = self._available_engine_urls()
        num_gpus = max(1, len(backend_urls))

        try:
            # --- Phase 1: High-Quality Photo Shoot (Dual-GPU with RAM guard) ---
            photos = list(proj.get("photos") or [])
            videos = list(proj.get("videos") or [])
            photo_weight = 100 if (photos_only or not videos) else 45
            photo_results: dict[int, Path] = {}
            pending_photo_indices: list[int] = []

            for idx, ph in enumerate(photos):
                existing_name = Path(str(ph.get("file") or "")).name
                if ph.get("status") == "completed" and existing_name and (proj_dir / existing_name).is_file():
                    photo_results[idx] = proj_dir / existing_name
                else:
                    pending_photo_indices.append(idx)

            if pending_photo_indices:
                photo_q: queue.Queue[int] = queue.Queue()
                for idx in pending_photo_indices:
                    photo_q.put(idx)
                state_lock = threading.Lock()
                done_photos_count = len(photo_results)
                base_steps = 8 if ("turbo" in img_model.lower() or "schnell" in img_model.lower()) else 22
                prof_obj = self.get_profile(proj["profile_id"], owner) or {}
                prof_appearance = str(prof_obj.get("appearance") or "").strip()
                appearance_clause = f" ({prof_appearance})" if prof_appearance else ""
                identity_lock = (
                    f"Using the exact same woman from Image 1{appearance_clause}, strictly preserve her exact face, "
                    "eyes, eyebrows, nose, lips, jawline, glasses if worn in Image 1, hair texture and color, skin tone, "
                    "and her exact natural curvy body proportions from Image 1 without altering her facial identity. "
                )

                def _photo_gpu_worker(worker_idx: int, b_url: str) -> None:
                    nonlocal done_photos_count
                    while True:
                        if project_id in self._cancel_flags:
                            return
                        try:
                            idx = photo_q.get_nowait()
                        except queue.Empty:
                            return
                        ph = photos[idx]
                        if not self._acquire_ram_slot("photo", img_model, project_id, b_url):
                            return
                        try:
                            mem_avail, _ = _read_meminfo_gb()
                            with state_lock:
                                pct = 4 + int((photo_weight - 4) * done_photos_count / max(1, len(photos)))
                                active_now = self._active_gpu_tasks
                                self._update_project(
                                    project_id,
                                    phase="generating_photos",
                                    progress=pct,
                                    message=f"Generando foto HQ {idx + 1}/{len(photos)} (GPU {worker_idx} · {active_now}/{num_gpus} GPUs · {mem_avail:.0f} GB RAM libre): {ph['label']}…",
                                )
                            is_krea_edit = img_model == "krea2_turbo_edit"
                            payload: dict[str, Any] = {
                                "model_type": img_model,
                                "generation_mode": "image",
                                "image_mode": 1,
                                "video_prompt_type": "KI" if is_krea_edit else "I",
                                "image_refs": [str(face_path)],
                                "prompt": f"{identity_lock}{ph['prompt_en']}, {qual_cfg['prompt_en']}, strictly SFW classy editorial photography",
                                "negative_prompt": "" if is_krea_edit else SFW_NEGATIVE_BASE,
                                "resolution": ratio_cfg["img_res"],
                                "batch_size": 1,
                                "num_inference_steps": base_steps + (0 if base_steps <= 8 else int(qual_cfg.get("steps_delta", 0))),
                                "seed": -1,
                            }
                            if is_krea_edit:
                                payload["guidance_scale"] = 0
                                payload["krea2_ref_boost"] = 1.0
                                payload["krea2_ref_boost_a"] = 1.0
                                payload["krea2_grounding_px"] = 768
                            else:
                                payload["video_length"] = 1
                            if img_loras:
                                payload["activated_loras"] = [l["name"] for l in img_loras]
                                payload["loras_multipliers"] = [str(l["strength"]) for l in img_loras]

                            raw_out = self._engine_generate_and_wait(
                                payload, project_id, f"raw_ph_{idx + 1:02d}", timeout_sec=1500, base_url=b_url
                            )
                            with state_lock:
                                if raw_out and raw_out.is_file():
                                    final_png = proj_dir / f"photo_{idx + 1:02d}.png"
                                    Image.open(raw_out).convert("RGB").save(final_png, "PNG")
                                    raw_out.unlink(missing_ok=True)
                                    ph["status"] = "completed"
                                    ph["file"] = final_png.name
                                    photo_results[idx] = final_png
                                else:
                                    ph["status"] = "failed"
                                done_photos_count += 1
                                pct = 4 + int((photo_weight - 4) * done_photos_count / max(1, len(photos)))
                                self._update_project(project_id, progress=pct, photos=photos)
                        finally:
                            self._release_ram_slot()

                with ThreadPoolExecutor(max_workers=num_gpus) as pool:
                    futs = [pool.submit(_photo_gpu_worker, g_i, u) for g_i, u in enumerate(backend_urls)]
                    for f in futs:
                        f.result()

            if project_id in self._cancel_flags:
                return
            generated_photo_paths: list[Path] = [photo_results[i] for i in sorted(photo_results)]

            # Package ZIP of all HQ photos
            zip_name = ""
            if generated_photo_paths:
                zip_path = proj_dir / "sesion_fotos_hq.zip"
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    for p in generated_photo_paths:
                        zf.write(p, arcname=p.name)
                zip_name = zip_path.name
                self._update_project(project_id, zip_file=zip_name)

            if photos_only or not videos:
                self._update_project(
                    project_id,
                    status="completed",
                    phase="completed",
                    progress=100,
                    photos=photos,
                    zip_file=zip_name,
                    message=f"¡Sesión de fotos HQ completada! ({len(generated_photo_paths)}/{len(photos)} fotos).",
                )
                return

            # --- Phase 2: Batch Videos (Dual-GPU clip worker with anti-OOM RAM guard) ---
            if not vid_model:
                raise RuntimeError("Selecciona un modelo de video local para generar los videos.")
            anchors = generated_photo_paths if generated_photo_paths else [face_path]
            out_w, out_h = ratio_cfg["out_w"], ratio_cfg["out_h"]
            ffmpeg_bin = self._resolve_media_bin("ffmpeg")
            ffprobe_bin = self._resolve_media_bin("ffprobe")
            fps = 25 if vid_model.startswith("ltx2_") else (24 if vid_model.startswith("minimax_h3") else 16)
            clip_sec = 5.0
            clip_frames = max(49, min(124, int(round(clip_sec * fps))))

            for v_idx, vid in enumerate(videos):
                if project_id in self._cancel_flags:
                    return
                existing_vid = Path(str(vid.get("file") or "")).name
                if vid.get("status") == "completed" and existing_vid and (proj_dir / existing_vid).is_file():
                    continue
                target_sec = max(10, int(vid.get("duration_seconds") or 90))
                # Generate 2-6 unique I2V clips per video anchored to distinct session photos, then assemble smoothly to exact target duration
                num_unique_clips = min(len(anchors), max(2, min(6, math.ceil(target_sec / 22.0))))
                v_work = proj_dir / f"vid_work_{v_idx + 1:02d}"
                v_work.mkdir(parents=True, exist_ok=True)
                clip_results: dict[int, Path] = {}
                clip_q: queue.Queue[int] = queue.Queue()
                for c_idx in range(num_unique_clips):
                    norm_existing = v_work / f"clip_{c_idx + 1:02d}.mp4"
                    if norm_existing.is_file() and norm_existing.stat().st_size > 10000:
                        clip_results[c_idx] = norm_existing
                    else:
                        clip_q.put(c_idx)
                clip_lock = threading.Lock()
                clips_done = len(clip_results)

                def _clip_gpu_worker(worker_idx: int, b_url: str) -> None:
                    nonlocal clips_done
                    while True:
                        if project_id in self._cancel_flags:
                            return
                        try:
                            c_idx = clip_q.get_nowait()
                        except queue.Empty:
                            return
                        if not self._acquire_ram_slot("video", vid_model, project_id, b_url):
                            return
                        try:
                            mem_avail, swap_free = _read_meminfo_gb()
                            with clip_lock:
                                pct = 46 + int(50 * ((v_idx + clips_done / max(1, num_unique_clips)) / max(1, len(videos))))
                                active_now = self._active_gpu_tasks
                                self._update_project(
                                    project_id,
                                    phase="generating_videos",
                                    progress=pct,
                                    message=(
                                        f"Video {v_idx + 1}/{len(videos)} ({target_sec}s) — Escena I2V {c_idx + 1}/{num_unique_clips} "
                                        f"(GPU {worker_idx} · {active_now}/{num_gpus} GPUs · {mem_avail:.0f} GB RAM / {swap_free:.0f} GB Swap libre)…"
                                    ),
                                )
                            anchor_img = anchors[(v_idx * 2 + c_idx) % len(anchors)]
                            v_payload: dict[str, Any] = {
                                "model_type": vid_model,
                                "generation_mode": "video",
                                "image_mode": 0,
                                "image_prompt_type": "S",
                                "video_prompt_type": "",
                                "image_start": str(anchor_img),
                                "prompt": f"{vid['motion_prompt_en']}, strictly preserving the exact same woman, face, hair, outfit, and natural body proportions from the starting frame, strictly SFW editorial travel lifestyle video, smooth natural motion",
                                "negative_prompt": SFW_NEGATIVE_BASE,
                                "resolution": ratio_cfg["vid_res"],
                                "video_length": clip_frames,
                                "fps": fps,
                                "batch_size": 1,
                                "seed": -1,
                            }
                            if isinstance(proj.get("video_steps"), (int, float)) and 1 <= int(proj["video_steps"]) <= 50:
                                v_payload["num_inference_steps"] = int(proj["video_steps"])
                            if vid_model.startswith("minimax_h3") and clip_frames > 124:
                                v_payload["minimax_h3_multi_window"] = True
                            if vid_loras:
                                v_payload["activated_loras"] = [l["name"] for l in vid_loras]
                                v_payload["loras_multipliers"] = [str(l["strength"]) for l in vid_loras]

                            raw_clip = self._engine_generate_and_wait(
                                v_payload, project_id, f"v{v_idx+1}_c{c_idx+1}", timeout_sec=1800, base_url=b_url
                            )
                            if raw_clip and raw_clip.is_file():
                                norm_clip = v_work / f"clip_{c_idx + 1:02d}.mp4"
                                subprocess.run(
                                    [
                                        ffmpeg_bin, "-y", "-i", str(raw_clip),
                                        "-vf", f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},fps=24,format=yuv420p",
                                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-an",
                                        str(norm_clip),
                                    ],
                                    capture_output=True, text=True, timeout=300, check=True,
                                )
                                raw_clip.unlink(missing_ok=True)
                                with clip_lock:
                                    clip_results[c_idx] = norm_clip
                                    clips_done += 1
                            else:
                                with clip_lock:
                                    clips_done += 1
                        finally:
                            self._release_ram_slot()

                with ThreadPoolExecutor(max_workers=num_gpus) as pool:
                    futs = [pool.submit(_clip_gpu_worker, g_i, u) for g_i, u in enumerate(backend_urls)]
                    for f in futs:
                        f.result()

                if project_id in self._cancel_flags:
                    return
                clip_paths: list[Path] = [clip_results[i] for i in sorted(clip_results)]

                # Fallback if Feyman Engine failed all clips for this video: create smooth Ken Burns motion from session photos
                if not clip_paths:
                    for c_idx in range(min(4, len(anchors))):
                        kb = v_work / f"kb_{c_idx + 1:02d}.mp4"
                        subprocess.run(
                            [
                                ffmpeg_bin, "-y", "-loop", "1", "-i", str(anchors[(v_idx + c_idx) % len(anchors)]),
                                "-t", "6",
                                "-vf", f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h},fps=24,format=yuv420p",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-an",
                                str(kb),
                            ],
                            capture_output=True, text=True, timeout=180, check=True,
                        )
                        clip_paths.append(kb)

                # Assemble full sequence up to exact target_sec (e.g. 90s = 1:30)
                seq_paths: list[Path] = []
                acc_sec = 0.0
                k = 0
                while acc_sec < target_sec and k < 120:
                    cp = clip_paths[k % len(clip_paths)]
                    seq_paths.append(cp)
                    acc_sec += max(1.0, _probe_duration(cp, ffprobe_bin=ffprobe_bin))
                    k += 1

                concat_txt = v_work / "concat.txt"
                concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seq_paths), encoding="utf-8")
                final_vid = proj_dir / f"video_{v_idx + 1:02d}.mp4"

                # Optional OmniVoice vlog narration if user selected a voice profile
                narration_wav = self._maybe_synthesize_vlog_voice(proj, owner, vid, v_work, gpu_id)
                if narration_wav and narration_wav.is_file():
                    subprocess.run(
                        [
                            ffmpeg_bin, "-y",
                            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                            "-i", str(narration_wav),
                            "-t", str(target_sec),
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                            "-movflags", "+faststart",
                            str(final_vid),
                        ],
                        capture_output=True, text=True, timeout=300, check=True,
                    )
                else:
                    subprocess.run(
                        [
                            ffmpeg_bin, "-y",
                            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                            "-t", str(target_sec),
                            "-c:v", "copy", "-an",
                            "-movflags", "+faststart",
                            str(final_vid),
                        ],
                        capture_output=True, text=True, timeout=300, check=True,
                    )
                vid["status"] = "completed"
                vid["file"] = final_vid.name
                self._update_project(project_id, videos=videos)

            self._update_project(
                project_id,
                status="completed",
                phase="completed",
                progress=100,
                photos=photos,
                videos=videos,
                zip_file=zip_name,
                message=f"¡Producción completa! {len(generated_photo_paths)} fotos HQ + {len(videos)} videos listos.",
            )
        except Exception as exc:
            self._update_project(project_id, status="failed", phase="failed", error=str(exc), message=f"Error: {exc}")

    def _maybe_synthesize_vlog_voice(
        self,
        proj: dict[str, Any],
        owner: str,
        vid: dict[str, Any],
        work_dir: Path,
        gpu_id: int,
    ) -> Path | None:
        voice_id = str(proj.get("voice_profile_id") or "").strip()
        if not voice_id:
            return None
        script = str(vid.get("vlog_narration_es") or "").strip()
        if not script:
            return None
        profiles = self.voice_profiles_fn(owner)
        profile = next((p for p in profiles if p.get("id") == voice_id), None)
        if not profile:
            return None
        txt_file = work_dir / "vlog.txt"
        wav_file = work_dir / "vlog.wav"
        txt_file.write_text(script, encoding="utf-8")
        omni_py = str(self.omnivoice_runtime_dir / ".venv" / "bin" / "python")
        env = os.environ.copy()
        env.update({"CUDA_VISIBLE_DEVICES": str(int(gpu_id)), "CUDA_DEVICE_ORDER": "PCI_BUS_ID"})
        try:
            if profile.get("voice_type") == "design":
                inst_file = work_dir / "vlog_inst.txt"
                inst_file.write_text(str(profile.get("design_prompt") or "warm young Spanish female vlog voice"), encoding="utf-8")
                cmd = [
                    omni_py, str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                    "--model-dir", str(self.omnivoice_model_dir), "--instruction-file", str(inst_file),
                    "--text-file", str(txt_file), "--language", str(profile.get("language") or "Spanish"),
                    "--seed", str(int(profile.get("seed") or 42)), "--output", str(wav_file),
                ]
            else:
                ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=profile.get("reference_id") or "")
                if not ref_path or not ref_path.is_file():
                    return None
                cmd = [
                    omni_py, str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                    "--model-dir", str(self.omnivoice_model_dir), "--reference", str(ref_path),
                    "--reference-text", str(profile.get("reference_text") or ""),
                    "--text-file", str(txt_file), "--language", str(profile.get("language") or "Spanish"),
                    "--output", str(wav_file),
                ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
            if proc.returncode == 0 and wav_file.is_file():
                return wav_file
        except Exception:
            pass
        return None
