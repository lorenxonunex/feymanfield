"""Authenticated MCP podcast tools backed by the existing PodcastStudioManager."""
from __future__ import annotations

import asyncio
import base64
import importlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
import wave
import tempfile
import urllib.request
from pathlib import Path
from typing import Any


def register_podcast_tools(mcp: Any, *, root: Path, data_dir: Path, outputs_dir: Path,
                           ffmpeg_dir: Path, make_download_url: Any) -> None:
    owner = os.getenv("FEYMAN_MCP_OWNER", "default").strip() or "default"
    assets_dir = outputs_dir / "reference_assets"
    runtime_cache: list[Any] = []

    def runtime() -> Any:
        if not runtime_cache:
            import sys
            root_str = str(root)
            if root_str not in sys.path:
                sys.path.insert(0, root_str)
            podcast_module = importlib.import_module("app.podcast_studio")

            def engine_request(path: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: int = 60) -> dict[str, Any]:
                urls = [u.strip().rstrip("/") for u in os.getenv("FEYMAN_ENGINE_URLS", "").split(",") if u.strip()]
                if not urls:
                    urls = [f"http://127.0.0.1:{os.getenv('FEYMAN_ENGINE_PORT', '42014')}"]
                body = json.dumps(payload).encode("utf-8") if payload is not None else None
                req = urllib.request.Request(f"{urls[0]}{path}", data=body,
                    headers={"Content-Type": "application/json"} if body is not None else {}, method=method)
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    return json.loads(response.read().decode("utf-8") or "{}")

            profile_file = data_dir / "audio_profiles.json"
            def voice_profiles(profile_owner: str) -> list[dict[str, Any]]:
                try: rows = json.loads(profile_file.read_text(encoding="utf-8"))
                except Exception: return []
                return [v for v in rows if isinstance(v, dict) and v.get("owner") == profile_owner]

            def voice_source(profile_owner: str, voice_reference_id: str = "", **_: Any) -> Path | None:
                if not re.fullmatch(r"[a-f0-9]{32}", str(voice_reference_id or "")): return None
                folder = data_dir / "audio_references" / profile_owner
                matches = list(folder.glob(voice_reference_id + ".*")) if folder.is_dir() else []
                return matches[0] if matches and matches[0].is_file() else None

            def rtx_vsr(media_path: Path, scale: float, job: dict[str, Any], media_type: str = "video") -> Path | None:
                python = Path(os.getenv("FEYMAN_RTX_VSR_PYTHON", str(Path(__file__).resolve().parents[1] / "vendor" / "rtx-vsr" / ".venv" / "bin" / "python")))
                worker = root / "app" / "rtx_vsr_worker.py"
                if not python.is_file() or not worker.is_file():
                    raise RuntimeError("No está disponible el entorno RTX VSR local.")
                src = Path(media_path).resolve(); image = media_type == "image"
                tmp = src.with_name(src.stem + ".mcp_rtx_tmp" + (".png" if image else src.suffix))
                env = os.environ.copy(); env["CUDA_VISIBLE_DEVICES"] = str(int(job.get("gpu_id", 0) or 0))
                env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
                env.setdefault("FFMPEG_BINARY", str(ffmpeg_dir / "ffmpeg")); env.setdefault("FFPROBE_BINARY", str(ffmpeg_dir / "ffprobe"))
                command = [str(python), str(worker), "--input", str(src), "--output", str(tmp), "--scale", str(float(scale)), "--quality", "ULTRA"]
                if image: command.append("--image")
                result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=3600)
                if result.returncode or not tmp.is_file():
                    tmp.unlink(missing_ok=True)
                    raise RuntimeError((result.stdout or result.stderr or "RTX VSR falló")[-500:])
                if image and src.suffix.lower() != ".png":
                    dest = src.with_suffix(".png"); src.unlink(missing_ok=True); tmp.replace(dest); return dest
                tmp.replace(src)
                return src if image else None

            engine_urls = [u.strip().rstrip("/") for u in os.getenv("FEYMAN_ENGINE_URLS", "").split(",") if u.strip()]
            if not engine_urls:
                engine_urls = [f"http://127.0.0.1:{os.getenv('FEYMAN_ENGINE_PORT', '42014')}"]
            engine_app = root / "vendor" / "feyman-engine" / "app"
            runtime_cache.append(podcast_module.PodcastStudioManager(
                root_dir=root,
                data_dir=data_dir,
                engine_url_fn=lambda: engine_urls[0],
                engine_request_fn=engine_request,
                voice_profiles_fn=voice_profiles,
                resolve_voice_source_fn=voice_source,
                omnivoice_runtime_dir=data_dir / "omnivoice_runtime",
                omnivoice_model_dir=Path(os.getenv("FEYMAN_OMNIVOICE_MODEL_DIR", str(Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app" / "ckpts" / "omnivoice"))),
                engine_app_dir=engine_app,
                active_gpu_fn=lambda: 0,
                engine_urls_fn=lambda: list(engine_urls),
                engine_gpu_ids_fn=lambda: list(range(len(engine_urls))),
                rtx_vsr_fn=rtx_vsr,
                models_dir=root / "models",
            ))
        return runtime_cache[0]

    def asset_record(asset_id: str) -> dict[str, Any]:
        if not re.fullmatch(r"[a-f0-9]{32}", str(asset_id or "")):
            raise ValueError("asset_id no válido.")
        owner_dir = (assets_dir / owner).resolve()
        meta = (owner_dir / f"{asset_id}.json").resolve()
        meta.relative_to(owner_dir)
        if not meta.is_file():
            raise FileNotFoundError("No se encontró el asset de referencia.")
        item = json.loads(meta.read_text(encoding="utf-8"))
        path = Path(str(item.get("path") or "")).resolve()
        path.relative_to(owner_dir)
        if not path.is_file():
            raise FileNotFoundError("El archivo de referencia ya no existe.")
        return item

    def validate_bytes(raw: bytes, media_type: str) -> tuple[str, str]:
        if media_type == "image":
            for sig, ext, mime in ((b"\x89PNG\r\n\x1a\n", ".png", "image/png"),
                                   (b"\xff\xd8\xff", ".jpg", "image/jpeg"),
                                   (b"RIFF", ".webp", "image/webp")):
                if raw.startswith(sig) and (ext != ".webp" or raw[8:12] == b"WEBP"):
                    return ext, mime
            raise ValueError("La imagen debe ser PNG, JPEG o WebP válido.")
        if media_type == "audio":
            if raw.startswith(b"RIFF") and raw[8:12] == b"WAVE": return ".wav", "audio/wav"
            if raw.startswith(b"fLaC"): return ".flac", "audio/flac"
            if raw.startswith(b"OggS"): return ".ogg", "audio/ogg"
            if raw.startswith(b"ID3") or (len(raw) > 1 and raw[0] == 0xff and raw[1] & 0xe0 == 0xe0): return ".mp3", "audio/mpeg"
            if len(raw) >= 12 and raw[4:8] == b"ftyp": return ".m4a", "audio/mp4"
            raise ValueError("El audio debe ser WAV, FLAC, OGG, MP3 o M4A válido.")
        raise ValueError("media_type debe ser 'image' o 'audio'.")

    def downloads(project: dict[str, Any]) -> dict[str, str]:
        pdir = root / "data" / "podcasts" / "projects" / str(project.get("id") or "")
        cover = Path(str((project.get("flow_hd_assets") or {}).get("keyframe_path") or project.get("scene_path") or ""))
        out = {"mp4": pdir / "podcast_final.mp4", "wav": pdir / "podcast_audio.wav", "cover": cover}
        return {k: make_download_url(str(p)) for k, p in out.items() if p.is_file()}

    @mcp.tool()
    def upload_reference_asset(media_type: str, content_base64: str, filename: str = "reference") -> dict[str, Any]:
        """Guarda una imagen/audio privada con ID, MIME y ruta segura; MCP HTTP exige Bearer."""
        raw_text = content_base64.strip()
        if raw_text[:5].lower() == "data:" and "," in raw_text:
            raw_text = raw_text.split(",", 1)[1]
        try: raw = base64.b64decode(raw_text, validate=True)
        except Exception as exc: raise ValueError("content_base64 no es Base64 válido.") from exc
        kind = media_type.strip().lower()
        limit = 20 * 1024 * 1024 if kind == "image" else 100 * 1024 * 1024
        if not raw or len(raw) > limit: raise ValueError(f"Archivo vacío o supera el límite de {limit // (1024*1024)} MiB.")
        ext, mime = validate_bytes(raw, kind)
        folder = assets_dir / owner; folder.mkdir(parents=True, exist_ok=True)
        aid = uuid.uuid4().hex; path = (folder / f"{aid}{ext}").resolve(); path.relative_to(folder.resolve())
        path.write_bytes(raw)
        item = {"id": aid, "owner": owner, "media_type": kind, "mime_type": mime,
                "filename": Path(filename).name[:180], "size_bytes": len(raw), "path": str(path),
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        temp = folder / f".{aid}.json.tmp"; temp.write_text(json.dumps(item, ensure_ascii=False), encoding="utf-8")
        temp.replace(folder / f"{aid}.json")
        return {**item, "url": make_download_url(str(path))}

    @mcp.tool()
    async def split_audio(source_path: str = "", asset_id: str = "", target_seconds: float = 10.0,
                          operation_id: str = "") -> dict[str, Any]:
        """Divide WAV PCM cerca de silencios en clips 24 kHz mono sin perder/repetir muestras."""
        if not 2 <= float(target_seconds) <= 60: raise ValueError("target_seconds debe estar entre 2 y 60.")
        if asset_id:
            asset = asset_record(asset_id)
            if asset.get("media_type") != "audio": raise ValueError("asset_id no corresponde a audio.")
            src = Path(asset["path"])
        else:
            src = Path(source_path).expanduser().resolve()
            try: src.relative_to(outputs_dir.resolve())
            except ValueError as exc: raise ValueError("source_path debe estar dentro de data/mcp_outputs.") from exc
            if not src.is_file() or src.suffix.lower() != ".wav": raise FileNotFoundError("source_path debe ser un WAV existente.")
        op = re.sub(r"[^a-zA-Z0-9_-]", "", operation_id)[:64] or uuid.uuid4().hex
        out = outputs_dir / "audio_clips" / op; out.mkdir(parents=True, exist_ok=True)
        manifest_file = out / "manifest.json"
        prior = list(out.glob("clip_[0-9][0-9][0-9].wav"))
        if prior and manifest_file.is_file():
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            if manifest.get("source") == str(src): return manifest
            raise ValueError("operation_id ya está asociado a otro audio.")
        if prior: raise ValueError("operation_id contiene clips sin manifest.")
        ffmpeg, ffprobe = ffmpeg_dir / "ffmpeg", ffmpeg_dir / "ffprobe"
        p = await asyncio.create_subprocess_exec(str(ffprobe), "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels,bits_per_sample", "-of", "json", str(src), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out_b, _ = await p.communicate()
        streams = json.loads(out_b).get("streams", []) if not p.returncode else []
        stream = next((s for s in streams if s.get("codec_name", "").startswith("pcm_")), None)
        if not stream: raise ValueError("La entrada debe ser un WAV PCM legible.")
        if int(stream.get("sample_rate") or 0) != 24000 or int(stream.get("channels") or 0) != 1 or int(stream.get("bits_per_sample") or 0) != 16:
            raise ValueError("Para garantizar cero remuestreo, split_audio requiere PCM s16le, 24 kHz, mono.")
        with wave.open(str(src), "rb") as w:
            frames = w.getnframes(); raw = w.readframes(frames)
        p = await asyncio.create_subprocess_exec(str(ffmpeg), "-i", str(src), "-af", "silencedetect=noise=-38dB:d=0.10", "-f", "null", "-", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await p.communicate(); text = err.decode(errors="replace")
        rate = 24000; target = round(float(target_seconds) * rate)
        starts = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", text)]
        ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", text)]
        centers = [round((a+b)*0.5*rate) for a,b in zip(starts, ends) if b-a >= .10]
        wiggle = min(1.5, float(target_seconds)*.2); lo_d = max(rate, round((target_seconds-wiggle)*rate)); hi_d = round((target_seconds+wiggle)*rate)
        cuts=[]; prev=0
        while frames-prev > hi_d:
            lo, hi = prev+lo_d, min(prev+hi_d, frames-lo_d)
            opts = [c for c in centers if lo <= c <= hi]
            cut = min(opts, key=lambda c: abs(c-(prev+target))) if opts else max(lo,min(hi,prev+target))
            cuts.append(cut); prev=cut
        cuts.append(frames); clips=[]; prev=0
        for i,end in enumerate(cuts,1):
            path=out/f"clip_{i:03d}.wav"
            with wave.open(str(path),"wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(raw[prev*2:end*2])
            clips.append({"order":i,"path":str(path.resolve()),"url":make_download_url(str(path.resolve())),"start_seconds":round(prev/rate,6),"end_seconds":round(end/rate,6),"duration_seconds":round((end-prev)/rate,6),"samples":end-prev}); prev=end
        if sum(c["samples"] for c in clips)!=frames: raise RuntimeError("La suma de muestras no coincide con el original normalizado.")
        manifest={"source":str(src),"sample_rate":rate,"channels":1,"codec":"pcm_s16le","source_frames":frames,"duration_seconds":round(frames/rate,6),"operation_id":op,"samples_preserved":True,"clips":clips}
        manifest_file.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8"); return manifest

    @mcp.tool()
    def create_podcast_workflow(topic: str = "", script: str = "", voice_id: str = "", image_asset_id: str = "",
                                video_model: str = "minimax_h3_ref2va_fused_turbo", duration_minutes: int = 2,
                                clip_seconds: float = 9.8, resolution: str = "720p", final_rtx_scale: str = "1.5",
                                audio_source_path: str = "", chain_last_frame: bool = True, flow_hd: bool = True,
                                gpu: int = 0, dry_run: bool = True, dry_run_clips: int = 2,
                                manual_review: bool = True, idempotency_key: str = "") -> dict[str, Any]:
        """Prepare an idempotent Podcast Studio plan; dry-run returns two exact H3 payloads without submitting jobs."""
        if not idempotency_key.strip(): raise ValueError("idempotency_key es obligatorio para evitar duplicados al reintentar.")
        # Ref2VA fused turbo is the 4-step pruned H3 variant that consumes an
        # explicit identity manifest together with image_start and audio_guide.
        if video_model != "minimax_h3_ref2va_fused_turbo":
            raise ValueError("La referencia facial explícita requiere minimax_h3_ref2va_fused_turbo (H3 Ref2VA Pruned 4-step); no se hará fallback a Frames.")
        if not image_asset_id.strip(): raise ValueError("image_asset_id es obligatorio para la imagen original y la referencia de identidad.")
        if not flow_hd: raise ValueError("flow_hd debe ser true para preparar la referencia facial 1080p.")
        if resolution not in {"480p", "580p", "720p", "1080p"}: raise ValueError("resolution debe ser 480p, 580p, 720p o 1080p.")
        if final_rtx_scale not in {"", "1.5", "2", "3"}: raise ValueError("final_rtx_scale debe ser vacío, 1.5, 2 o 3.")
        if not isinstance(gpu, int) or gpu < 0: raise ValueError("gpu debe ser un índice entero no negativo.")
        if dry_run and not 1 <= int(dry_run_clips) <= 2: raise ValueError("dry_run_clips debe ser 1 o 2.")
        if not audio_source_path.strip() and not voice_id.strip(): raise ValueError("Indica audio_source_path o selecciona una voz de AudioVault.")
        if dry_run and not audio_source_path.strip():
            raise ValueError("dry_run de payload requiere audio_source_path para mostrar audio_guide real sin sintetizar voz.")

        image = asset_record(image_asset_id)
        if image.get("media_type") != "image": raise ValueError("image_asset_id debe ser imagen.")
        app = runtime()
        original_image = Path(image["path"]).resolve()
        common = {
            "topic": topic, "title": topic or "Podcast", "notes": script,
            "scene_path": str(original_image), "person_paths": [str(original_image)],
            "video_model": video_model, "duration_minutes": int(duration_minutes),
            "clip_seconds": float(clip_seconds), "steps": 4, "ratio": "16:9",
            "resolution": resolution, "final_rtx_scale": final_rtx_scale,
            "flow_hd": True, "auto_face_crop": True,
            "require_face_reference": True,
            "generate_keyframe": False if chain_last_frame else True,
            "chain_last_frame": bool(chain_last_frame), "gpu_id": gpu,
            "idempotency_key": idempotency_key,
        }
        source_audio = ""
        if audio_source_path.strip():
            source_audio = str(Path(audio_source_path).expanduser().resolve())
            try: Path(source_audio).relative_to(outputs_dir.resolve())
            except ValueError as exc: raise ValueError("audio_source_path debe estar dentro de data/mcp_outputs.") from exc
            if not Path(source_audio).is_file() or Path(source_audio).suffix.lower() != ".wav":
                raise FileNotFoundError("audio_source_path debe apuntar a un WAV existente.")
            common["audio_path"] = source_audio
            proj = app.create_plan_from_audio(owner, common)
            proj["idempotency_key"] = idempotency_key
            proj["request_fingerprint"] = __import__("hashlib").sha256(
                json.dumps({k: v for k, v in common.items() if k != "idempotency_key"}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
            ).hexdigest()
            app._save_project(proj)
            original_image = Path((proj.get("person_paths") or [str(original_image)])[0]).resolve()
        else:
            common["voice_id"] = voice_id
            proj = app.create_plan(owner, common)

        effective = {
            "model_type": video_model, "num_inference_steps": 4, "resolution": resolution,
            "final_rtx_scale": final_rtx_scale, "audio_source_path": source_audio or None,
            "audio_mode": "guided_wav" if source_audio else "audiovault_voice",
            "chain_last_frame": bool(chain_last_frame), "flow_hd": True,
            "identity_face_crop": "original_image -> face crop -> 1080p",
            "gpu": gpu, "dry_run": bool(dry_run), "manual_review": bool(manual_review),
        }
        payloads: list[dict[str, Any]] = []
        if dry_run:
            segments = list(proj.get("segments") or [])[:int(dry_run_clips)]
            if len(segments) != int(dry_run_clips):
                raise ValueError(f"El WAV produjo {len(segments)} clip(s); no hay {dry_run_clips} clips para validar.")
            pdir = app._project_dir(proj["id"])
            face_path = pdir / "flow_hd_work" / "face_identity_1080.png"
            from app.podcast_studio import _ratio_and_preset_to_dims
            for ordinal, seg in enumerate(segments):
                audio_file = Path(str(seg.get("audio_file") or ""))
                if not audio_file.is_absolute(): audio_file = pdir / audio_file
                if not audio_file.is_file(): raise RuntimeError(f"No existe el audio del clip #{ordinal + 1} para el dry-run.")
                if ordinal == 0:
                    image_start = str(original_image)
                    chain_source = "original_image"
                else:
                    image_start = str(pdir / "flow_hd_work" / "chain" / f"clip_{int(seg['index']):03d}_start.png")
                    chain_source = f"clip_{int(segments[ordinal - 1]['index']):03d}.mp4:last_decoded_frame"
                duration = float(seg.get("audio_duration") or clip_seconds)
                frames = max(33, min(243, int(round(min(9.8, duration) * 24))))
                payload = {
                    "model_type": video_model, "generation_mode": "video", "image_mode": 0,
                    "image_prompt_type": "S", "audio_prompt_type": "A",
                    "image_start": image_start,
                    "audio_guide": str(audio_file.resolve()),
                    "minimax_h3_references": [{"type": "image", "name": "Rostro HD 1080p",
                        "path": str(face_path), "image_intent": "identity"}],
                    "prompt": "Podcast host speaking naturally with exact lip-sync to guide audio; preserve facial identity and fixed tripod camera.",
                    "negative_prompt": "camera movement, pose reset, identity change, jump cut, flicker, distorted face",
                    "resolution": _ratio_and_preset_to_dims("16:9", resolution),
                    "video_length": frames, "sliding_window_size": 243,
                    "fps": 24, "override_attention": "sdpa",
                    "batch_size": 1, "seed": -1, "num_inference_steps": 4,
                    "guidance_scale": 1.0,
                }
                if not (payload["minimax_h3_references"] and payload["image_start"] and payload["audio_guide"]):
                    raise RuntimeError("Validación dry-run falló: H3 debe recibir referencia facial, fotograma inicial y audio simultáneamente.")
                payloads.append({"clip_index": int(seg["index"]), "gpu": gpu,
                    "chain_source": chain_source, "payload": payload})

        if not dry_run and not manual_review:
            proj = app.start_production(owner, proj["id"])
        return {"workflow_id": proj["id"], "status": proj.get("status"),
            "manual_review": bool(manual_review), "render_started": False if dry_run else bool(not manual_review),
            "dry_run": bool(dry_run), "effective_parameters": effective,
            "engine_payloads": payloads, "project": proj, "downloads": downloads(proj)}

    @mcp.tool()
    def get_podcast_status(workflow_id: str) -> dict[str, Any]:
        """Progreso persistente por clip/GPU y enlaces autenticados de MP4, WAV y portada."""
        proj=runtime().get_project(owner,workflow_id)
        if not proj: raise FileNotFoundError("Podcast workflow no encontrado.")
        by_gpu={}
        for clip in proj.get("segments") or []:
            gid=clip.get("gpu_id")
            if gid is None: continue
            item=by_gpu.setdefault(str(gid),{"done":0,"failed":0,"running":0,"pending":0}); state=str(clip.get("status") or "pending")
            item[state if state in item else "pending"]+=1
        return {"workflow_id":workflow_id,"status":proj.get("status"),"progress":proj.get("progress"),"stage":proj.get("stage"),"error":proj.get("error",""),"clips":proj.get("segments",[]),"gpu_progress":by_gpu,"downloads":downloads(proj),"project":proj}

    @mcp.tool()
    def preview_podcast_assets(workflow_id: str, face_bbox: list[float] | None = None) -> dict[str, Any]:
        """Prepare/review Flow HD assets and exact H3 preview payloads without starting clips."""
        manager=runtime(); proj=manager.get_project(owner,workflow_id)
        if not proj: raise FileNotFoundError("Podcast workflow no encontrado.")
        if proj.get("status")=="running": raise ValueError("No se puede preparar la vista previa mientras se producen clips.")
        if face_bbox is not None:
            from app.flow_hd import crop_face_bbox_hd_1080
            if len(face_bbox) != 4:
                raise ValueError("face_bbox debe contener [x0, y0, x1, y1] normalizados.")
            source_paths = [Path(str(p)).resolve() for p in proj.get("person_paths") or [] if p]
            if not source_paths or not source_paths[0].is_file():
                raise FileNotFoundError("No existe la imagen original del host.")
            pdir = manager._project_dir(workflow_id).resolve()
            work_dir = (pdir / "flow_hd_work").resolve(); work_dir.relative_to(pdir)
            face_path, face_meta = crop_face_bbox_hd_1080(
                source_paths[0], work_dir / "face_identity_1080.png", face_bbox,
            )
            saved = manager._load_project(workflow_id)
            if not saved or saved.get("owner") != owner:
                raise FileNotFoundError("Podcast workflow no encontrado.")
            cfg = dict(saved.get("flow_hd") or {})
            cfg.update({"enabled": True, "auto_face_crop": True, "require_face_reference": True,
                        "face_bbox": [float(v) for v in face_bbox]})
            assets = dict(saved.get("flow_hd_assets") or {})
            assets.update({"face_hd": str(face_path), "face_meta": face_meta,
                           "face_bbox": [float(v) for v in face_bbox],
                           "face_crop_method": "manual_face_bbox"})
            saved["flow_hd"] = cfg
            saved["flow_hd_assets"] = assets
            saved["status"] = "ready_for_review"
            saved["progress"] = 12
            saved["stage"] = "Referencia facial manual 1080p lista para revisión; los clips siguen sin iniciar."
            saved["error"] = ""
            manager._save_project(saved)
            proj = manager.get_project(owner, workflow_id) or saved
        elif (proj.get("flow_hd") or {}).get("generate_keyframe"):
            manager.generate_keyframe_preview(owner,workflow_id)
            proj=manager.get_project(owner,workflow_id) or proj

        pdir = manager._project_dir(workflow_id).resolve()
        face_path = Path(str((proj.get("flow_hd_assets") or {}).get("face_hd") or "")).resolve()
        engine_payloads: list[dict[str, Any]] = []
        validation: list[dict[str, Any]] = []
        if face_path.is_file():
            original = Path(str((proj.get("person_paths") or [""])[0])).resolve()
            for ordinal, seg in enumerate(list(proj.get("segments") or [])[:2]):
                audio_file = Path(str(seg.get("audio_file") or ""))
                if not audio_file.is_absolute(): audio_file = pdir / audio_file
                if not audio_file.is_file():
                    raise FileNotFoundError(f"No existe el WAV conservado del segmento {seg.get('index')}.")
                if ordinal == 0:
                    image_start = str(original)
                    chain_source = "original_image"
                else:
                    image_start = str(pdir / "flow_hd_work" / "chain" / f"clip_{int(seg['index']):03d}_start.png")
                    chain_source = f"clip_{int(seg['index']) - 1:03d}.mp4:last_decoded_frame (se materializa al reanudar)"
                payload = {
                    "model_type": str(proj.get("video_model") or "minimax_h3_ref2va_fused_turbo"),
                    "generation_mode": "video", "image_mode": 0,
                    "image_prompt_type": "S", "audio_prompt_type": "A",
                    "image_start": str(image_start), "audio_guide": str(audio_file.resolve()),
                    "minimax_h3_references": [{"type": "image", "name": "Rostro HD 1080p",
                        "path": str(face_path), "image_intent": "identity"}],
                    "resolution": "1280x720", "fps": 24, "sliding_window_size": 243,
                    "video_length": max(33, min(243, round(min(9.8, float(seg.get("audio_duration") or 9.8)) * 24))),
                    "num_inference_steps": 4, "guidance_scale": 1.0,
                    "prompt": "Podcast host speaks naturally with exact lip-sync to guide audio; preserve identity and fixed tripod camera.",
                    "negative_prompt": "camera movement, pose reset, identity change, jump cut, flicker, distorted face",
                }
                check = {"image_start_exists": Path(image_start).is_file(),
                         "face_reference_exists": face_path.is_file(),
                         "audio_guide_exists": audio_file.is_file(),
                         "all_three_in_same_payload": bool(payload.get("image_start") and payload.get("audio_guide") and payload.get("minimax_h3_references"))}
                engine_payloads.append({"clip_index": int(seg.get("index") or ordinal + 1),
                    "chain_source": chain_source, "submitted": False, "payload": payload, "validation": check})
                validation.append(check)
        return {"workflow_id":workflow_id,"cover":downloads(proj).get("cover",""),
            "flow_hd_assets":proj.get("flow_hd_assets",{}),
            "face_reference": {"path": str(face_path), "url": make_download_url(str(face_path)),
                "exists": face_path.is_file(), "meta": (proj.get("flow_hd_assets") or {}).get("face_meta", {})} if face_path.is_file() else None,
            "engine_payloads": engine_payloads,
            "payload_validation": validation,
            "segments_preserved": [{"index": s.get("index"), "audio_file": s.get("audio_file"),
                "audio_duration": s.get("audio_duration"), "status": s.get("status")} for s in proj.get("segments") or []],
            "ready_for_review":True,"render_started":False}

    @mcp.tool()
    def resume_podcast(workflow_id: str) -> dict[str, Any]:
        """Reanuda el proyecto persistente y reutiliza los WAV/MP4 completos."""
        proj=runtime().start_production(owner,workflow_id)
        return {"workflow_id":workflow_id,"status":proj.get("status"),"progress":proj.get("progress")}

    @mcp.tool()
    def regenerate_podcast_clip(workflow_id: str, clip_index: int) -> dict[str, Any]:
        """Regenera un clip y reanuda el ensamblado preservando el resto del proyecto."""
        manager=runtime(); proj=manager.get_project(owner,workflow_id)
        if not proj: raise FileNotFoundError("Podcast workflow no encontrado.")
        if proj.get("status")=="running": raise ValueError("Espera a que termine la producción actual.")
        if not any(int(s.get("index") or 0)==int(clip_index) for s in proj.get("segments") or []): raise ValueError("clip_index no existe.")
        pdir=manager._project_dir(workflow_id).resolve(); clip=(pdir/f"clip_{int(clip_index):03d}.mp4").resolve(); clip.relative_to(pdir); clip.unlink(missing_ok=True)
        segs=[dict(s) for s in proj.get("segments") or []]
        for seg in segs:
            if int(seg.get("index") or 0)==int(clip_index): seg["status"]="pending"; seg.pop("gpu_id",None)
        manager.update_project(owner,workflow_id,{"segments":segs})
        proj=manager.start_production(owner,workflow_id)
        return {"workflow_id":workflow_id,"clip_index":int(clip_index),"status":proj.get("status")}

    @mcp.tool()
    def assemble_podcast(workflow_id: str) -> dict[str, Any]:
        """Reutiliza clips completados, vuelve a ensamblar y devuelve MP4/WAV/portada autenticados."""
        proj=runtime().start_production(owner,workflow_id)
        return {"workflow_id":workflow_id,"status":proj.get("status"),"downloads":downloads(proj)}
