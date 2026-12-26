from __future__ import annotations

import base64
import json
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
from typing import Any, Callable


SFX_PRESETS = [
    {"id": "rooster", "category": "Naturaleza", "role": "cue", "label": "🐓 Canto de gallo al amanecer", "duration": 5, "prompt": "Clear rooster crowing at dawn in a quiet countryside morning, soft distant breeze, realistic farm acoustics, no music, no voice"},
    {"id": "footsteps_gravel", "category": "Foley / Cine", "role": "cue", "label": "👣 Pasos en grava", "duration": 5, "prompt": "Realistic steady footsteps walking on wet gravel path, crisp shoe crunch, natural outdoor acoustics, no music, no voice"},
    {"id": "footsteps_wood", "category": "Foley / Cine", "role": "cue", "label": "🪵 Pasos en piso de madera", "duration": 5, "prompt": "Realistic footsteps walking across old wooden floorboards with subtle creaks, indoor room tone, no music, no voice"},
    {"id": "door_creak", "category": "Foley / Cine", "role": "cue", "label": "🚪 Puerta chirriando y cierre", "duration": 5, "prompt": "Old heavy wooden door slowly creaking open and closing with a soft latch click, realistic indoor cinema foley, no music"},
    {"id": "rain_window", "category": "Ambientes", "role": "ambient", "label": "🌧️ Lluvia en ventana + trueno suave", "duration": 15, "prompt": "Gentle steady rain tapping on a glass window with a distant low rolling thunder, cozy indoor ambience, seamless texture, no music"},
    {"id": "night_city", "category": "Ambientes", "role": "ambient", "label": "🏙️ Ciudad nocturna lejana", "duration": 15, "prompt": "Subtle distant city traffic at night from a high apartment balcony, soft wind, quiet urban night ambience, no sirens, no music"},
    {"id": "cafe_ambience", "category": "Ambientes", "role": "ambient", "label": "☕ Cafetería tranquila", "duration": 15, "prompt": "Quiet cozy coffee shop ambience, distant ceramic cups clinking softly, muted warm room murmur, no clear speech, no music"},
    {"id": "lighter_cigar", "category": "Podcast / Estudio", "role": "cue", "label": "🔥 Encendedor metálico (estilo estudio)", "duration": 3, "prompt": "Crisp metallic Zippo lighter flicking open, spark ignition flame whoosh, closing snap, close-mic studio foley, no music"},
    {"id": "wine_pour", "category": "Podcast / Estudio", "role": "cue", "label": "🍷 Servir copa de vino", "duration": 5, "prompt": "Pouring red wine smoothly into a crystal glass and setting glass softly on a wooden table, crisp close-mic foley, no music"},
    {"id": "whoosh_cut", "category": "Transiciones", "role": "cue", "label": "💨 Swoosh cinematográfico de transición", "duration": 3, "prompt": "Clean deep cinematic air whoosh transition sound effect, smooth low-end sweep, modern film trailer sound design, no music"},
    {"id": "applause_studio", "category": "Podcast / Estudio", "role": "cue", "label": "👏 Aplausos breves de estudio", "duration": 5, "prompt": "Warm brief small audience applause in an intimate studio room, natural clapping fading out cleanly, no music"},
    {"id": "heartbeat_tension", "category": "Foley / Cine", "role": "cue", "label": "💓 Latido de tensión dramática", "duration": 5, "prompt": "Deep slow dramatic cinematic heartbeat pulse with subtle low tension atmosphere, suspense film sound design, no music"},
]


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class SfxStudioManager:
    """Reusable SFX / Foley library + cinematic FFmpeg mixer (ambient loop + timed cues + auto-ducking) for Podcasts & Films."""

    def __init__(
        self,
        *,
        data_dir: Path,
        engine_app_dir: Path,
        register_output_fn: Callable[[Path], None],
    ) -> None:
        self.data_dir = Path(data_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.register_output_fn = register_output_fn
        self.lib_dir = self.data_dir / "sfx_library"
        self.lib_file = self.lib_dir / "library.json"
        self.lib_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def _ffmpeg_bin(self) -> str:
        w = self.engine_app_dir / "ffmpeg_wrappers" / "ffmpeg"
        return str(w) if w.is_file() else (shutil.which("ffmpeg") or "ffmpeg")

    def _ffprobe_bin(self) -> str:
        w = self.engine_app_dir / "ffmpeg_wrappers" / "ffprobe"
        return str(w) if w.is_file() else (shutil.which("ffprobe") or "ffprobe")

    def _probe_duration(self, path: Path) -> float:
        try:
            proc = subprocess.run(
                [self._ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                capture_output=True, text=True, timeout=20,
            )
            v = float((proc.stdout or "").strip() or 0.0)
            return v if v > 0 else 0.0
        except Exception:
            return 0.0

    def _has_audio(self, path: Path) -> bool:
        try:
            proc = subprocess.run(
                [self._ffprobe_bin(), "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True, timeout=15,
            )
            return bool((proc.stdout or "").strip())
        except Exception:
            return False

    def catalog(self) -> dict[str, Any]:
        return {"presets": SFX_PRESETS}

    def _load_lib(self) -> list[dict[str, Any]]:
        if not self.lib_file.is_file():
            return []
        try:
            d = json.loads(self.lib_file.read_text(encoding="utf-8"))
            return d if isinstance(d, list) else []
        except Exception:
            return []

    def _save_lib(self, items: list[dict[str, Any]]) -> None:
        self.lib_file.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def list_library(self, owner: str) -> list[dict[str, Any]]:
        with self._lock:
            items = [it for it in self._load_lib() if it.get("owner") == owner]
        out = []
        for it in items:
            c = dict(it)
            c["audio_url"] = f"/api/sfx-studio/file/{it['filename']}"
            out.append(c)
        return out

    def get_file(self, owner: str, filename: str) -> Path | None:
        safe = Path(filename).name
        if not safe or safe != filename:
            return None
        with self._lock:
            ok = any(it.get("owner") == owner and it.get("filename") == safe for it in self._load_lib())
        if not ok:
            return None
        p = self.lib_dir / safe
        return p if p.is_file() else None

    def save_to_library(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        name = str(body.get("name") or "Efecto sin nombre").strip()[:80]
        category = str(body.get("category") or "Foley / Cine").strip()[:40]
        role = str(body.get("role") or "cue").strip().lower()
        if role not in {"cue", "ambient"}:
            role = "cue"
        prompt = str(body.get("prompt") or "").strip()[:400]

        item_id = f"sfx_{uuid.uuid4().hex[:10]}"
        dest: Path | None = None

        # Option A: save from a generated /api/outputs/... URL
        src_url = str(body.get("source_url") or "").strip()
        if src_url:
            fname = Path(src_url.split("?", 1)[0]).name
            for root in (self.data_dir / "outputs", self.engine_app_dir / "outputs"):
                cand = root / fname
                if cand.is_file():
                    ext = cand.suffix.lower() or ".wav"
                    dest = self.lib_dir / f"{item_id}{ext}"
                    shutil.copy2(cand, dest)
                    break

        # Option B: direct upload base64
        if dest is None and body.get("audio_data"):
            raw = str(body["audio_data"]).strip()
            if raw.startswith("data:"):
                raw = raw.split(",", 1)[1]
            blob = base64.b64decode(raw)
            if len(blob) < 512:
                raise ValueError("El archivo de audio está vacío o dañado.")
            orig = str(body.get("filename") or "sfx.wav")
            ext = Path(orig).suffix.lower()
            if ext not in {".wav", ".mp3", ".ogg", ".m4a", ".flac"}:
                ext = ".wav"
            dest = self.lib_dir / f"{item_id}{ext}"
            dest.write_bytes(blob)

        if dest is None or not dest.is_file():
            raise ValueError("No se encontró el audio del efecto para guardar.")

        dur = self._probe_duration(dest)
        entry = {
            "id": item_id,
            "owner": owner,
            "name": name,
            "category": category,
            "role": role,
            "prompt": prompt,
            "filename": dest.name,
            "duration": round(dur, 2),
            "created_at": _now_iso(),
        }
        with self._lock:
            items = self._load_lib()
            items.insert(0, entry)
            self._save_lib(items)
        return {**entry, "audio_url": f"/api/sfx-studio/file/{entry['filename']}"}

    def delete_item(self, owner: str, item_id: str) -> bool:
        with self._lock:
            items = self._load_lib()
            new_items = [it for it in items if not (it.get("id") == item_id and it.get("owner") == owner)]
            if len(new_items) == len(items):
                return False
            self._save_lib(new_items)
        return True

    def _resolve_target_media(self, owner: str, body: dict[str, Any]) -> Path:
        # Either URL from FeymanField (/api/outputs/... or /api/podcast/projects/<id>/file/...) or uploaded base64
        turl = str(body.get("target_url") or "").strip().split("?", 1)[0]
        if turl.startswith("/api/outputs/"):
            p = self.data_dir / "outputs" / Path(turl).name
            if p.is_file():
                return p
        if turl.startswith("/api/podcast/projects/") and "/file/" in turl:
            parts = turl.split("/")
            if len(parts) == 7:
                p = self.data_dir / "podcasts" / "projects" / Path(parts[4]).name / Path(parts[6]).name
                if p.is_file():
                    return p
        if turl.startswith("/api/maestro-output/"):
            p = self.engine_app_dir / "outputs" / Path(turl).name
            if p.is_file():
                return p
        if body.get("target_data"):
            raw = str(body["target_data"]).strip()
            if raw.startswith("data:"):
                raw = raw.split(",", 1)[1]
            blob = base64.b64decode(raw)
            ext = Path(str(body.get("target_filename") or "media.mp4")).suffix.lower() or ".mp4"
            tmp = self.data_dir / "outputs" / f"sfx_src_{uuid.uuid4().hex[:8]}{ext}"
            tmp.write_bytes(blob)
            return tmp
        raise ValueError("Selecciona un video/podcast existente o sube un archivo MP4/MP3 para mezclar.")

    def apply_sfx_mix(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        """Mix ambient loop + timed SFX cues onto any Video or Podcast with optional auto-ducking."""
        src = self._resolve_target_media(owner, body)
        cues = body.get("layers") if isinstance(body.get("layers"), list) else []
        if not cues:
            raise ValueError("Agrega al menos 1 efecto de tu biblioteca (ambiente o puntual) para mezclar.")

        auto_duck = bool(body.get("auto_duck", True))
        total_dur = self._probe_duration(src)
        if total_dur <= 0:
            total_dur = 10.0

        is_audio_only = src.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
        has_base_audio = self._has_audio(src)

        ffmpeg = self._ffmpeg_bin()
        inputs: list[str] = ["-i", str(src)]
        filter_parts: list[str] = []
        sfx_labels: list[str] = []

        if has_base_audio:
            base_audio_label = "[0:a]"
        else:
            inputs += ["-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
            base_audio_label = "[1:a]"

        next_idx = 1 if has_base_audio else 2

        with self._lock:
            lib_map = {it["id"]: it for it in self._load_lib() if it.get("owner") == owner}

        for i, layer in enumerate(cues[:12]):
            item = lib_map.get(str(layer.get("sfx_id") or ""))
            if not item:
                continue
            sfx_path = self.lib_dir / item["filename"]
            if not sfx_path.is_file():
                continue
            role = str(layer.get("role") or item.get("role") or "cue").lower()
            vol_db = float(layer.get("volume_db") if layer.get("volume_db") is not None else (-24.0 if role == "ambient" else -12.0))
            vol_db = max(-40.0, min(6.0, vol_db))
            at_sec = max(0.0, float(layer.get("at_sec") or 0.0))

            inputs += ["-i", str(sfx_path)]
            lbl = f"[sfx{i}]"
            if role == "ambient":
                fade_out = max(0.0, total_dur - 2.0)
                filter_parts.append(
                    f"[{next_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                    f"aloop=loop=-1:size=2e+09,atrim=0:{total_dur:.2f},"
                    f"volume={vol_db:.1f}dB,afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out:.2f}:d=1.8{lbl}"
                )
            else:
                delay_ms = int(round(at_sec * 1000))
                filter_parts.append(
                    f"[{next_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
                    f"volume={vol_db:.1f}dB,adelay={delay_ms}|{delay_ms},apad=whole_dur={total_dur:.2f}{lbl}"
                )
            sfx_labels.append(lbl)
            next_idx += 1

        if not sfx_labels:
            raise ValueError("Ninguno de los efectos seleccionados existe en tu biblioteca.")

        # Combine all SFX layers into [sfxbus]
        if len(sfx_labels) == 1:
            sfx_bus = sfx_labels[0]
        else:
            filter_parts.append(
                f"{''.join(sfx_labels)}amix=inputs={len(sfx_labels)}:duration=longest:dropout_transition=1:normalize=0[sfxbus]"
            )
            sfx_bus = "[sfxbus]"

        # Auto-duck SFX bus whenever voice/dialogue is active
        if auto_duck and has_base_audio:
            filter_parts.append(f"{base_audio_label}asplit=2[voice_main][voice_sc]")
            filter_parts.append(
                f"{sfx_bus}[voice_sc]sidechaincompress=threshold=0.04:ratio=4:attack=35:release=320[sfx_ducked]"
            )
            filter_parts.append(
                f"[voice_main][sfx_ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
            )
        else:
            filter_parts.append(
                f"{base_audio_label}{sfx_bus}amix=inputs=2:duration=first:dropout_transition=2:normalize=0,alimiter=limit=0.95[aout]"
            )

        out_ext = ".mp3" if is_audio_only else ".mp4"
        out_path = self.data_dir / "outputs" / f"sfx_mixed_{uuid.uuid4().hex[:10]}{out_ext}"

        cmd = [ffmpeg, "-y", *inputs, "-filter_complex", ";".join(filter_parts)]
        if is_audio_only:
            cmd += ["-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)]
        else:
            cmd += ["-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path)]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"FFmpeg falló al mezclar SFX: {(proc.stderr or '')[-300:]}")

        self.register_output_fn(out_path)
        return {
            "status": "completed",
            "output_url": f"/api/outputs/{out_path.name}",
            "is_audio": is_audio_only,
            "duration": round(self._probe_duration(out_path) or total_dur, 1),
        }
