from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
from typing import Any, Callable


FILM_VIDEO_MODELS = [
    {"id": "maestro:minimax_h3_dwd", "maestro_type": "minimax_h3_dwd", "name": "⚡ MiniMax H3 DWD · 4 pasos (0% Video VAE · 9.7×)", "default_steps": 4},
    {"id": "maestro:ltx2_25", "maestro_type": "ltx2_25", "name": "LTX-2.5 — Distilled (~10s · 25 fps)", "default_steps": 8},
    {"id": "maestro:ltx2_25_dev", "maestro_type": "ltx2_25_dev", "name": "LTX-2.5 — Dev (~10s · Alta calidad)", "default_steps": 16},
    {"id": "maestro:ltx2_22B_10eros", "maestro_type": "ltx2_22B_10eros", "name": "LTX-2.3 22B 10Eros (~10s)", "default_steps": 12},
    {"id": "maestro:minimax_h3_fused_turbo", "maestro_type": "minimax_h3_fused_turbo", "name": "H3 Fused 4-Step (~5s · Rápido)", "default_steps": 4},
    {"id": "maestro:minimax_h3_sulphur3_int8_convrot", "maestro_type": "minimax_h3_sulphur3_int8_convrot", "name": "H3 Sulphur 3 INT8 (~5s)", "default_steps": 8},
    {"id": "maestro:minimax_h3_10eros_max_8step_turbo", "maestro_type": "minimax_h3_10eros_max_8step_turbo", "name": "H3 10Eros Max 8-Step (~5s)", "default_steps": 8},
    {"id": "maestro:minimax_h3_singularity_gguf_q4_k_m", "maestro_type": "minimax_h3_singularity_gguf_q4_k_m", "name": "H3 Singularity GGUF (~5s)", "default_steps": 8},
]


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _format_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    ms %= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


class FilmStoryboardProManager:
    """Film Studio Pro extension for Video StoryBoard: saved projects, OmniVoice casting (speed=1.0), music/SFX mix, timeline reorder & 1080p upscale."""

    def __init__(
        self,
        *,
        root_dir: Path,
        data_dir: Path,
        engine_app_dir: Path,
        voice_profiles_fn: Callable[[str], list[dict[str, Any]]],
        resolve_voice_source_fn: Callable[..., Path | None],
        omnivoice_runtime_dir: Path,
        omnivoice_model_dir: Path,
        read_jobs_fn: Callable[[], list[dict[str, Any]]],
        find_engine_output_fn: Callable[[list[str]], Path | None],
        register_output_fn: Callable[[Path], None],
        active_gpu_fn: Callable[[], int] | None = None,
    ) -> None:
        self.root_dir = Path(root_dir)
        self.data_dir = Path(data_dir)
        self.engine_app_dir = Path(engine_app_dir)
        self.voice_profiles_fn = voice_profiles_fn
        self.resolve_voice_source_fn = resolve_voice_source_fn
        self.omnivoice_runtime_dir = Path(omnivoice_runtime_dir)
        self.omnivoice_model_dir = Path(omnivoice_model_dir)
        self.read_jobs_fn = read_jobs_fn
        self.find_engine_output_fn = find_engine_output_fn
        self.register_output_fn = register_output_fn
        self.active_gpu_fn = active_gpu_fn or (lambda: 0)

        self.projects_dir = self.data_dir / "storyboard_projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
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
            val = float((proc.stdout or "").strip() or 0.0)
            return val if val > 0 else 0.0
        except Exception:
            return 0.0

    def _has_audio_stream(self, path: Path) -> bool:
        try:
            proc = subprocess.run(
                [self._ffprobe_bin(), "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True, timeout=15,
            )
            return bool((proc.stdout or "").strip())
        except Exception:
            return False

    def catalog(self) -> dict[str, Any]:
        return {
            "video_models": FILM_VIDEO_MODELS,
            "steps_options": [4, 6, 8, 10, 12, 16, 20, 25],
        }

    # ---------- Saved Film Projects ----------

    def _pdir(self, pid: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9_-]", "", pid or "")
        return self.projects_dir / safe

    def _meta(self, pid: str) -> Path:
        return self._pdir(pid) / "film_project.json"

    def list_projects(self, owner: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        with self._lock:
            for d in sorted(self.projects_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if not d.is_dir():
                    continue
                mf = d / "film_project.json"
                if not mf.is_file():
                    continue
                try:
                    p = json.loads(mf.read_text(encoding="utf-8"))
                    if p.get("owner") == owner:
                        out.append({
                            "id": p["id"],
                            "title": p.get("title") or "Película sin título",
                            "visual_style": p.get("visual_style") or "realistic",
                            "duration": p.get("duration") or 60,
                            "updated_at": p.get("updated_at") or p.get("created_at") or "",
                            "scene_count": len(p.get("scenes") or []),
                            "has_music": bool(p.get("music_file")),
                            "final_video_url": p.get("final_video_url") or "",
                        })
                except Exception:
                    continue
        return out

    def get_project(self, owner: str, pid: str) -> dict[str, Any] | None:
        mf = self._meta(pid)
        if not mf.is_file():
            return None
        try:
            p = json.loads(mf.read_text(encoding="utf-8"))
            if p.get("owner") != owner:
                return None
            return p
        except Exception:
            return None

    def save_project(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        pid = str(body.get("id") or "").strip()
        existing = self.get_project(owner, pid) if pid else None
        if not existing:
            pid = f"film_{uuid.uuid4().hex[:10]}"
        pdir = self._pdir(pid)
        pdir.mkdir(parents=True, exist_ok=True)
        proj = dict(existing or {"id": pid, "owner": owner, "created_at": _now_iso()})
        for key in (
            "title", "script_html", "script_text", "visual_style", "custom_style",
            "duration", "video_model", "steps", "ratio", "resolution",
            "lora_name", "lora_strength", "upscale_1080p",
            "voice_cast", "scenes", "music_file", "music_url", "music_volume",
            "final_video_url", "final_srt_url",
        ):
            if key in body:
                proj[key] = body[key]
        proj["title"] = str(proj.get("title") or "Película sin título").strip()[:120]
        proj["updated_at"] = _now_iso()
        with self._lock:
            self._meta(pid).write_text(json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8")
        return proj

    def delete_project(self, owner: str, pid: str) -> bool:
        proj = self.get_project(owner, pid)
        if not proj:
            return False
        proj["owner"] = f"__archived_{owner}"
        proj["updated_at"] = _now_iso()
        with self._lock:
            self._meta(pid).write_text(json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8")
        return True

    def get_project_file(self, owner: str, pid: str, filename: str) -> Path | None:
        if not self.get_project(owner, pid):
            return None
        safe = Path(filename).name
        if not safe or safe != filename:
            return None
        p = self._pdir(pid) / safe
        return p if p.is_file() else None

    # ---------- Music Upload ----------

    def upload_music(self, owner: str, pid: str, body: dict[str, Any]) -> dict[str, Any]:
        proj = self.get_project(owner, pid)
        if not proj:
            raise ValueError("Guarda primero el proyecto antes de subir música.")
        raw = str(body.get("audio_data") or "").strip()
        filename = str(body.get("filename") or "music.mp3").strip()
        ext = Path(filename).suffix.lower()
        if ext not in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}:
            ext = ".mp3"
        if raw.startswith("data:"):
            raw = raw.split(",", 1)[1]
        blob = base64.b64decode(raw)
        if len(blob) < 1024:
            raise ValueError("El archivo de música está vacío o dañado.")
        out_name = f"bg_music{ext}"
        out_path = self._pdir(pid) / out_name
        out_path.write_bytes(blob)
        dur = self._probe_duration(out_path)
        proj["music_file"] = out_name
        proj["music_url"] = f"/api/video-storyboard/projects/{pid}/file/{out_name}"
        proj["updated_at"] = _now_iso()
        with self._lock:
            self._meta(pid).write_text(json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"music_file": out_name, "music_url": proj["music_url"], "duration": round(dur, 1)}

    # ---------- OmniVoice Line Synthesis (speed=1.0) ----------

    def synthesize_line(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        pid = str(body.get("project_id") or "").strip()
        proj = self.get_project(owner, pid)
        if not proj:
            raise ValueError("Guarda primero el proyecto para generar voces.")
        text = str(body.get("text") or "").strip()
        if not text:
            raise ValueError("Escribe el diálogo o narración de la escena.")
        voice_id = str(body.get("voice_profile_id") or "").strip()
        voices = self.voice_profiles_fn(owner) or []
        vp = next((v for v in voices if v.get("id") == voice_id), None)
        if not vp and voices:
            vp = voices[0]
        if not vp:
            raise ValueError("Crea primero una voz en AudioStudio (OmniVoice).")

        scene_num = max(1, int(body.get("scene_index") or 1))
        out_name = f"scene_{scene_num:03d}_voice_{uuid.uuid4().hex[:6]}.wav"
        out_wav = self._pdir(pid) / out_name
        omni_py = str(self.omnivoice_runtime_dir / "bin" / "python")
        if not Path(omni_py).is_file():
            raise RuntimeError("Entorno OmniVoice no encontrado.")
        txt_file = out_wav.with_suffix(".txt")
        txt_file.write_text(text, encoding="utf-8")

        env = dict(os.environ)
        env["CUDA_VISIBLE_DEVICES"] = str(self.active_gpu_fn())
        lang = str(vp.get("language") or "Spanish")

        if vp.get("kind") == "design":
            inst_file = out_wav.with_suffix(".inst.txt")
            inst_file.write_text(str(vp.get("instruction") or ""), encoding="utf-8")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_design_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--instruction-file", str(inst_file),
                "--text-file", str(txt_file),
                "--language", lang,
                "--seed", str(int(vp.get("seed") or 42)),
                "--output", str(out_wav),
            ]
        else:
            ref_path = self.resolve_voice_source_fn(owner, voice_reference_id=vp.get("reference_id") or "")
            if not ref_path or not ref_path.is_file():
                raise RuntimeError("No se encontró el audio de referencia de la voz.")
            cmd = [
                omni_py, str(self.root_dir / "scripts" / "omnivoice_clone_worker.py"),
                "--model-dir", str(self.omnivoice_model_dir),
                "--reference", str(ref_path),
                "--reference-text", str(vp.get("reference_text") or ""),
                "--text-file", str(txt_file),
                "--language", lang,
                "--output", str(out_wav),
            ]

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
        if proc.returncode != 0 or not out_wav.is_file() or out_wav.stat().st_size < 5000:
            raise RuntimeError(f"OmniVoice falló: {(proc.stderr or proc.stdout or '')[-300:]}")
        dur = self._probe_duration(out_wav)
        return {
            "audio_file": out_name,
            "audio_path": str(out_wav),
            "audio_url": f"/api/video-storyboard/projects/{pid}/file/{out_name}",
            "duration": round(dur, 2),
            "voice_name": vp.get("name") or vp.get("id"),
        }

    # ---------- Pro Timeline Assembly (Reorder + Voice Mix + Music + 1080p Upscale + SRT) ----------

    def assemble_pro(self, owner: str, body: dict[str, Any]) -> dict[str, Any]:
        pid = str(body.get("project_id") or "").strip()
        proj = self.get_project(owner, pid) if pid else None
        clips_in = body.get("clips") if isinstance(body.get("clips"), list) else []
        if not clips_in:
            raise ValueError("Agrega al menos 1 clip de video terminado al Timeline antes de ensamblar.")

        upscale_1080p = bool(body.get("upscale_1080p"))
        ratio = str(body.get("ratio") or (proj.get("ratio") if proj else "16:9") or "16:9")
        music_vol = max(0.0, min(0.8, float(body.get("music_volume") if body.get("music_volume") is not None else 0.18)))

        if ratio == "9:16":
            tw, th = (1080, 1920) if upscale_1080p else (720, 1280)
        elif ratio == "1:1":
            tw, th = (1080, 1080) if upscale_1080p else (768, 768)
        else:
            tw, th = (1920, 1080) if upscale_1080p else (1280, 720)

        jobs = self.read_jobs_fn()
        allowed_roots = [
            (self.engine_app_dir / "outputs").resolve(),
            (self.data_dir / "outputs").resolve(),
            self.projects_dir.resolve(),
        ]

        op_id = uuid.uuid4().hex
        work_dir = self.data_dir / "storyboard_exports" / op_id
        work_dir.mkdir(parents=True, exist_ok=True)
        ffmpeg = self._ffmpeg_bin()

        normalized_clips: list[Path] = []
        srt_entries: list[tuple[float, float, str]] = []
        cursor = 0.0

        for idx, item in enumerate(clips_in, 1):
            src_video: Path | None = None
            job_id = str(item.get("job_id") or "").strip()
            if job_id:
                j = next((x for x in jobs if x.get("id") == job_id and x.get("owner") == owner), None)
                if j and j.get("status") == "completed":
                    src_video = self.find_engine_output_fn(j.get("output_files") or [])
            if not src_video and item.get("video_url"):
                vurl = str(item["video_url"])
                if vurl.startswith("/api/outputs/"):
                    cand = self.data_dir / "outputs" / Path(vurl).name
                    if cand.is_file():
                        src_video = cand
                elif vurl.startswith("/api/maestro-output/"):
                    cand = self.engine_app_dir / "outputs" / Path(vurl).name
                    if cand.is_file():
                        src_video = cand
            if not src_video or not src_video.is_file():
                raise ValueError(f"No se encontró el archivo de video del plano #{idx}.")
            src_video = src_video.resolve()
            if not any(src_video.is_relative_to(r) for r in allowed_roots):
                raise ValueError(f"Video del plano #{idx} fuera de rutas permitidas.")

            # Optional per-scene OmniVoice dialogue audio
            voice_wav: Path | None = None
            af = str(item.get("audio_file") or "").strip()
            if af and pid:
                cand_a = self._pdir(pid) / Path(af).name
                if cand_a.is_file():
                    voice_wav = cand_a

            vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},fps=24,format=yuv420p"
            if upscale_1080p:
                vf += ",unsharp=3:3:0.35:3:3:0.0"

            norm_out = work_dir / f"norm_{idx:03d}.mp4"
            if voice_wav:
                vdur = self._probe_duration(voice_wav) or self._probe_duration(src_video) or 5.0
                cmd = [
                    ffmpeg, "-y",
                    "-i", str(src_video),
                    "-i", str(voice_wav),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-t", f"{vdur + 0.04:.3f}",
                    str(norm_out),
                ]
            elif self._has_audio_stream(src_video):
                cmd = [
                    ffmpeg, "-y",
                    "-i", str(src_video),
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    str(norm_out),
                ]
            else:
                # Generate silent audio track so concat + music mix never fails
                cmd = [
                    ffmpeg, "-y",
                    "-i", str(src_video),
                    "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-shortest",
                    "-vf", vf,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k",
                    str(norm_out),
                ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            if proc.returncode != 0 or not norm_out.is_file():
                raise RuntimeError(f"Error normalizando plano #{idx}: {(proc.stderr or '')[-250:]}")

            cdur = self._probe_duration(norm_out) or 5.0
            sub_txt = str(item.get("text") or "").strip()
            if sub_txt:
                srt_entries.append((cursor, cursor + cdur, sub_txt))
            cursor += cdur
            normalized_clips.append(norm_out)

        manifest = work_dir / "concat.txt"
        manifest.write_text("\n".join(f"file '{p.as_posix()}'" for p in normalized_clips) + "\n", encoding="utf-8")
        joined_mp4 = work_dir / "joined.mp4"
        proc_join = subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(manifest), "-c", "copy", str(joined_mp4)],
            capture_output=True, text=True, timeout=300,
        )
        if proc_join.returncode != 0 or not joined_mp4.is_file():
            raise RuntimeError(f"Error uniendo planos: {(proc_join.stderr or '')[-250:]}")

        final_mp4 = self.data_dir / "outputs" / f"{op_id}_film_pro.mp4"
        music_path: Path | None = None
        if proj and proj.get("music_file") and music_vol > 0.001:
            mp = self._pdir(pid) / Path(str(proj["music_file"])).name
            if mp.is_file():
                music_path = mp

        if music_path:
            total_dur = self._probe_duration(joined_mp4) or cursor
            fade_start = max(0.0, total_dur - 2.5)
            fc = (
                f"[1:a]aloop=loop=-1:size=2e+09,atrim=0:{total_dur:.2f},"
                f"volume={music_vol:.3f},afade=t=in:st=0:d=1.2,afade=t=out:st={fade_start:.2f}:d=2.2[bg];"
                f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            proc_mix = subprocess.run(
                [
                    ffmpeg, "-y",
                    "-i", str(joined_mp4),
                    "-i", str(music_path),
                    "-filter_complex", fc,
                    "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(final_mp4),
                ],
                capture_output=True, text=True, timeout=300,
            )
            if proc_mix.returncode != 0 or not final_mp4.is_file():
                shutil.copy2(joined_mp4, final_mp4)
        else:
            subprocess.run(
                [ffmpeg, "-y", "-i", str(joined_mp4), "-c", "copy", "-movflags", "+faststart", str(final_mp4)],
                capture_output=True, text=True, timeout=180,
            )
            if not final_mp4.is_file():
                shutil.copy2(joined_mp4, final_mp4)

        self.register_output_fn(final_mp4)

        srt_url = ""
        if srt_entries:
            srt_path = self.data_dir / "outputs" / f"{op_id}_film_pro.srt"
            srt_path.write_text(
                "\n".join(f"{i}\n{_format_srt_ts(a)} --> {_format_srt_ts(b)}\n{t}\n" for i, (a, b, t) in enumerate(srt_entries, 1)),
                encoding="utf-8",
            )
            self.register_output_fn(srt_path)
            srt_url = f"/api/outputs/{srt_path.name}"

        output_url = f"/api/outputs/{final_mp4.name}"
        if proj and pid:
            proj["final_video_url"] = output_url
            proj["final_srt_url"] = srt_url
            proj["updated_at"] = _now_iso()
            with self._lock:
                self._meta(pid).write_text(json.dumps(proj, ensure_ascii=False, indent=2), encoding="utf-8")

        return {
            "status": "completed",
            "output_url": output_url,
            "srt_url": srt_url,
            "duration": round(self._probe_duration(final_mp4) or cursor, 1),
            "resolution": f"{tw}x{th}",
        }
