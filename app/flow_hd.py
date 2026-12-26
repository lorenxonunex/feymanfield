"""Flow HD automatic pipeline (Google Flow-style local workflow).

Stages:
1. Normalize Scenario (<Picture 1>) and Person(s) (<Picture 2>) to >=1080p via NVIDIA RTX SR.
2. Auto-detect/crop face from primary Person and upscale to 1080p via RTX SR (<Picture 3>).
3. Optional (default ON) high-res composite Keyframe via Qwen Image 2.1 Turbo I2I.
4. Generate >=720p video with MiniMax H3 Fused 4-Step — References (Ref2VA) using local Q2_K encoder.
5. Automatic final upscale via NVIDIA RTX Video Super Resolution (1.5x -> 1080p or 2x -> 1440p).
"""

from __future__ import annotations

import contextlib
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from PIL import Image, ImageOps


def crop_face_bbox_hd_1080(
    person_path: Path,
    output_path: Path,
    face_bbox: tuple[float, float, float, float] | list[float],
) -> tuple[Path, dict[str, Any]]:
    """Crop a normalized manual face box and upscale proportionally to 1080px high."""
    if len(face_bbox) != 4:
        raise ValueError("face_bbox debe tener [x0, y0, x1, y1].")
    x0, y0, x1, y1 = (float(v) for v in face_bbox)
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("face_bbox debe usar coordenadas normalizadas crecientes entre 0 y 1.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(person_path) as src:
        im = ImageOps.exif_transpose(src).convert("RGB")
        width, height = im.size
        box = (
            max(0, min(width - 1, int(round(x0 * width)))),
            max(0, min(height - 1, int(round(y0 * height)))),
            max(1, min(width, int(round(x1 * width)))),
            max(1, min(height, int(round(y1 * height)))),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("face_bbox produce un recorte vacío.")
        crop = im.crop(box)
        crop_w, crop_h = crop.size
        scale = 1080.0 / max(crop_w, crop_h)
        out_size = (max(1, round(crop_w * scale)), max(1, round(crop_h * scale)))
        crop = crop.resize(out_size, Image.Resampling.LANCZOS)
        tmp = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex}.tmp.png")
        crop.save(tmp, format="PNG", optimize=True)
    tmp.replace(output_path)
    return output_path, {
        "method": "manual_face_bbox",
        "face_bbox": [x0, y0, x1, y1],
        "source_size": [width, height],
        "crop_box_px": list(box),
        "crop_size_px": [crop_w, crop_h],
        "output_size_px": list(out_size),
        "aspect_preserved": True,
    }


def _calc_rtx_scale_for_1080(w: int, h: int) -> float | None:
    longest = max(int(w), int(h))
    if longest >= 1080:
        return None
    needed = 1080.0 / max(1, longest)
    for factor in (1.5, 2.0, 3.0, 4.0):
        if factor >= needed:
            return factor
    return 4.0


def ensure_hd_1080_image(
    src_path: Path,
    work_dir: Path,
    prefix: str,
    rtx_vsr_fn: Callable[..., Path],
    job: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    """Copy image cleanly and upscale with RTX SR if longest side < 1080px."""
    work_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(src_path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGB")
        elif im.mode == "RGBA":
            bg = Image.new("RGB", im.size, (235, 235, 235))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        orig_w, orig_h = im.size
        base_out = work_dir / f"{prefix}_{uuid.uuid4().hex[:8]}.png"
        im.save(base_out, format="PNG")

    scale = _calc_rtx_scale_for_1080(orig_w, orig_h)
    upscaled = False
    if scale is not None:
        try:
            rtx_vsr_fn(base_out, scale, job, media_type="image")
            upscaled = True
        except Exception:
            # Graceful fallback to high-quality Lanczos if RTX SR cannot run on this frame
            with Image.open(base_out) as im:
                nw = max(1, int(round(orig_w * scale)))
                nh = max(1, int(round(orig_h * scale)))
                im.resize((nw, nh), Image.Resampling.LANCZOS).save(base_out, format="PNG")
                upscaled = True

    with Image.open(base_out) as im:
        final_w, final_h = im.size

    return base_out, {
        "orig_size": f"{orig_w}x{orig_h}",
        "final_size": f"{final_w}x{final_h}",
        "rtx_upscaled": upscaled,
        "scale": scale or 1.0,
    }


def extract_face_hd_1080_if_detected(
    person_path: Path,
    work_dir: Path,
    rtx_vsr_fn: Callable[..., Path],
    job: dict[str, Any],
    *,
    force_fallback: bool = False,
) -> tuple[Path | None, dict[str, Any] | None]:
    """Detect the main face via OpenCV cascades and standardize it to >=1080p via RTX SR.

    When `force_fallback=False`, returns `(None, None)` if no face is detected
    (ideal for automatic Shorts/Long Videos so landscapes/objects are untouched).
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(person_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        w, h = im.size

        box: tuple[int, int, int, int] | None = None
        detected_by = "portrait_heuristic"
        try:
            import cv2
            import numpy as np

            arr = np.array(im)
            gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
            gray = cv2.equalizeHist(gray)
            for cascade_name in (
                "haarcascade_frontalface_alt2.xml",
                "haarcascade_frontalface_alt.xml",
                "haarcascade_frontalface_default.xml",
            ):
                cascade_path = str(Path(cv2.data.haarcascades) / cascade_name)
                clf = cv2.CascadeClassifier(cascade_path)
                if clf.empty():
                    continue
                faces = clf.detectMultiScale(
                    gray,
                    scaleFactor=1.1,
                    minNeighbors=4,
                    minSize=(max(36, int(min(w, h) * 0.06)), max(36, int(min(w, h) * 0.06))),
                )
                if len(faces) > 0:
                    fx, fy, fw, fh = max(faces, key=lambda r: int(r[2]) * int(r[3]))
                    cx = fx + fw / 2.0
                    cy = fy + fh * 0.48
                    side = max(fw, fh) * 2.15
                    x1 = max(0, int(round(cx - side / 2.0)))
                    y1 = max(0, int(round(cy - side * 0.54)))
                    x2 = min(w, int(round(cx + side / 2.0)))
                    y2 = min(h, int(round(cy + side * 0.56)))
                    if (x2 - x1) >= 48 and (y2 - y1) >= 48:
                        box = (x1, y1, x2, y2)
                        detected_by = cascade_name
                        break
        except Exception:
            box = None

        if box is None:
            if not force_fallback:
                return None, None
            side = min(w, int(h * 0.52))
            side = max(128, side)
            cx = w // 2
            x1 = max(0, cx - side // 2)
            x2 = min(w, x1 + side)
            y1 = max(0, int(h * 0.03))
            y2 = min(h, y1 + side)
            box = (x1, y1, x2, y2)

        crop = im.crop(box)
        cw, ch = crop.size
        crop_path = work_dir / f"face_hd_{uuid.uuid4().hex[:8]}.png"
        crop.save(crop_path, format="PNG")

    face_hd, meta = ensure_hd_1080_image(crop_path, work_dir, "face1080", rtx_vsr_fn, job)
    with contextlib.suppress(OSError):
        crop_path.unlink(missing_ok=True)
    meta["detected_by"] = detected_by
    meta["crop_box"] = list(box)
    meta["crop_size"] = f"{cw}x{ch}"
    return face_hd, meta


def extract_face_hd_1080(
    person_path: Path,
    work_dir: Path,
    rtx_vsr_fn: Callable[..., Path],
    job: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    """Detect the main face (or smart upper-center portrait crop) and upscale to >=1080p via RTX SR."""
    face_hd, meta = extract_face_hd_1080_if_detected(
        person_path, work_dir, rtx_vsr_fn, job, force_fallback=True
    )
    assert face_hd is not None and meta is not None
    return face_hd, meta


def _ratio_and_preset_to_dims(ratio: str, preset: str = "720p") -> str:
    height = {"480p": 480, "580p": 580, "720p": 720, "1080p": 1080}.get(str(preset or "720p"), 720)
    r = str(ratio or "16:9").strip()
    if r == "9:16":
        w, h = height, round(height * 16 / 9)
    elif r == "1:1":
        w, h = height, height
    elif r == "4:5":
        w, h = round(height * 4 / 5), height
    else:
        w, h = round(height * 16 / 9), height
    return f"{w}x{h}"


def _ratio_to_720p_dims(ratio: str) -> str:
    r = str(ratio or "16:9").strip()
    if r == "9:16":
        return "720x1280"
    if r == "1:1":
        return "960x960"
    if r == "4:5":
        return "768x960"
    return "1280x720"


def _ratio_to_qwen_hd_dims(ratio: str) -> str:
    r = str(ratio or "16:9").strip()
    if r == "9:16":
        return "768x1344"
    if r == "1:1":
        return "1024x1024"
    if r == "4:5":
        return "896x1120"
    return "1344x768"


def _wait_engine_job(
    upstream_id: str,
    job: dict[str, Any],
    engine_request_fn: Callable[..., dict[str, Any]],
    update_job_fn: Callable[..., Any],
    progress_start: int,
    progress_end: int,
    stage_label: str,
) -> dict[str, Any]:
    """Poll Feyman Engine job until completion or cancellation."""
    timeouts = 0
    while True:
        if job.get("cancel_requested"):
            with contextlib.suppress(Exception):
                engine_request_fn(f"/api/v1/cancel/{quote(upstream_id)}", method="POST", timeout=15, payload={})
            raise RuntimeError("Generación cancelada por el usuario.")
        try:
            st = engine_request_fn(f"/api/v1/status/{quote(upstream_id)}", timeout=25)
            timeouts = 0
        except Exception as exc:
            # Fallback to /api/v1/jobs lookup if /status returns error
            try:
                all_data = engine_request_fn("/api/v1/jobs", timeout=25)
                found = None
                for bucket in ("jobs", "all_jobs"):
                    for item in all_data.get(bucket, []):
                        if item.get("job_id") == upstream_id:
                            found = item
                            break
                    if found:
                        break
                if found is None:
                    raise exc
                st = found
                timeouts = 0
            except Exception as exc2:
                timeouts += 1
                if timeouts >= 12:
                    raise RuntimeError(f"Feyman Engine no respondió durante {stage_label}: {exc2}") from exc2
                update_job_fn(job["id"], message=f"{stage_label} · esperando respuesta ({timeouts}/12)…")
                time.sleep(2.5)
                continue

        status = str(st.get("status") or "").lower()
        sub_prog = max(0.0, min(100.0, float(st.get("progress") or 0.0)))
        mapped_prog = int(round(progress_start + (progress_end - progress_start) * (sub_prog / 100.0)))
        msg = st.get("message") or stage_label
        update_job_fn(
            job["id"],
            status="running",
            progress=mapped_prog,
            phase=stage_label,
            message=f"{stage_label} · {msg}",
        )
        if status == "completed":
            return st
        if status in {"failed", "error", "cancelled"}:
            raise RuntimeError(str(st.get("error") or f"Falló la etapa: {stage_label}"))
        time.sleep(2.0)


def _find_engine_output(st: dict[str, Any], engine_outputs_dir: Path) -> Path:
    files = st.get("output_files") or []
    for name in reversed(files):
        cand = Path(name)
        if cand.is_file():
            return cand
        cand2 = engine_outputs_dir / Path(name).name
        if cand2.is_file():
            return cand2
    raise RuntimeError("Feyman Engine completó la etapa pero no devolvió archivo de salida.")


def build_flow_hd_prompts(
    user_prompt: str,
    has_keyframe: bool,
    has_face_crop: bool,
    extra_people: int = 0,
) -> tuple[str, str]:
    """Construct clear, anchored prompts for Qwen Keyframe HD and H3 Ref2VA video."""
    # Flatten newlines so WanGP/Feyman Engine's multi-line [Prompt Split] NEVER splits
    # a single continuous scene into separate window prompts (which starved window 0 of the background).
    clean = re.sub(r"\s*\n+\s*", " ", str(user_prompt or "").strip())
    clean = re.sub(r"[ \t]{2,}", " ", clean).strip()
    keyframe_prompt = (
        "Photorealistic full-body cinematic film still, natural 35mm lens, realistic scale and perspective. "
        "Use Image 1 as the exact background environment, street, architecture, sky, and lighting. "
        "Extract ONLY the person from Image 2 (completely discard Image 2's plain or studio background) "
        "and place them naturally inside Image 1, matching Image 1's exact lighting, color temperature, shadows, and ground perspective. "
        "Preserve the exact facial structure, eyes, nose, lips, jawline, skin texture, hair, body proportions, accessories, and outfit from Image 2. "
        f"Scene action and composition: {clean}"
    )

    if has_keyframe:
        # Combined Image + Reference mode: keyframe is locked as first_frame (frame 0),
        # while Ref2VA keeps the same semantics: Picture 1 = Scenario, Picture 2 = Person,
        # and Picture 3 = Face HD 1080p when available.
        if has_face_crop:
            anchor = (
                "Continue seamlessly from the opening frame with identical composition, scale, and lighting. "
                "Use <Picture 1> as the exact studio environment and background. Preserve the host, proportions, and outfit from <Picture 2>, "
                "and keep crisp, faithful facial identity (eyes, nose, lips, jawline, skin texture, hair) anchored to <Picture 3> "
                "throughout all camera and head movements. "
            )
        else:
            anchor = (
                "Continue seamlessly from the opening frame with identical composition, scale, and lighting, "
                "using <Picture 1> as the exact studio environment and background, and preserving the exact host identity, proportions, and outfit from <Picture 2>. "
            )
    else:
        if has_face_crop:
            anchor = (
                "Use <Picture 1> as the exact environment, lighting, and perspective. "
                "Place the person from <Picture 2> naturally scaled in <Picture 1>, keeping exact facial identity "
                "(eyes, nose, lips, jawline, skin texture, hair) anchored to <Picture 3>. "
            )
        else:
            anchor = (
                "Use <Picture 1> as the exact environment, lighting, and perspective, "
                "and preserve the exact person and facial identity from <Picture 2>. "
            )

    if extra_people > 0:
        anchor += "Maintain consistent identity and natural scale for all reference people. "

    # Avoid duplicating tags if user already wrote <Picture N>
    if "<Picture" in clean:
        video_prompt = clean
    else:
        video_prompt = anchor + clean
    return keyframe_prompt, video_prompt


def run_flow_hd_pipeline(
    job: dict[str, Any],
    *,
    engine_request_fn: Callable[..., dict[str, Any]],
    rtx_vsr_fn: Callable[..., Path],
    update_job_fn: Callable[..., Any],
    register_output_fn: Callable[[Path, str | None], Any] | None = None,
    outputs_dir: Path,
    engine_outputs_dir: Path,
    uploads_dir: Path,
    models_dir: Path,
) -> dict[str, Any]:
    """Execute the full 1-click Flow HD pipeline and return final output metadata."""
    cfg = dict(job.get("flow_hd") or {})
    scene_src = Path(cfg["scene_path"]).resolve()
    person_srcs = [Path(p).resolve() for p in (cfg.get("person_paths") or []) if p]
    if not scene_src.is_file():
        raise RuntimeError("No se encontró la imagen de Escenario (<Picture 1>).")
    if not person_srcs or not person_srcs[0].is_file():
        raise RuntimeError("Debes subir al menos una imagen de Persona (<Picture 2>).")

    work_dir = uploads_dir / f"flow_hd_{job['id'][:10]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"stages": []}

    # ── Stage 1: Normalize Scenario & Person(s) to >=1080p via RTX SR ──
    update_job_fn(
        job["id"],
        status="running",
        progress=6,
        phase="Flow HD · 1/5 Escenario 1080p",
        message="Flow HD (1/5) · Verificando y escalando Escenario (<Picture 1>) a 1080p con RTX SR…",
    )
    scene_hd, scene_meta = ensure_hd_1080_image(scene_src, work_dir, "scene1080", rtx_vsr_fn, job)
    summary["scene_hd"] = scene_meta

    update_job_fn(
        job["id"],
        status="running",
        progress=12,
        phase="Flow HD · 1/5 Persona 1080p",
        message="Flow HD (1/5) · Verificando y escalando Persona (<Picture 2>) a 1080p con RTX SR…",
    )
    person_hds: list[Path] = []
    person_metas: list[dict[str, Any]] = []
    for idx, psrc in enumerate(person_srcs[:2]):
        phd, pmeta = ensure_hd_1080_image(psrc, work_dir, f"person{idx+1}_1080", rtx_vsr_fn, job)
        person_hds.append(phd)
        person_metas.append(pmeta)
    summary["persons_hd"] = person_metas
    summary["stages"].append("refs_1080_rtx")

    # ── Stage 2: Auto Face Close-up 1080p via RTX SR ──
    face_hd: Path | None = None
    if bool(cfg.get("auto_face_crop", True)):
        update_job_fn(
            job["id"],
            status="running",
            progress=20,
            phase="Flow HD · 2/5 Rostro 1080p",
            message="Flow HD (2/5) · Generando retrato facial HD (1080p) para fijar rasgos…",
        )
        face_hd, face_meta = extract_face_hd_1080(person_hds[0], work_dir, rtx_vsr_fn, job)
        summary["face_hd"] = face_meta
        summary["stages"].append("face_crop_1080_rtx")

    video_model_type = str(cfg.get("video_model_type") or "minimax_h3_ref2va_fused_turbo").strip()
    is_ltx_model = video_model_type.lower().startswith(("ltx2_", "ltxv_"))
    video_model_name = str(cfg.get("video_model_name") or ("LTX" if is_ltx_model else "MiniMax H3")).strip()

    ratio = str(job.get("ratio") or "16:9")
    res_preset = str(job.get("resolution") or "720p")
    # For LTX models, Keyframe HD is required to composite Scenario + Person into the I2V start frame.
    generate_keyframe = True if is_ltx_model else bool(cfg.get("generate_keyframe", True))
    keyframe_prompt, video_prompt = build_flow_hd_prompts(
        str(job.get("prompt") or ""),
        has_keyframe=generate_keyframe,
        has_face_crop=face_hd is not None,
        extra_people=max(0, len(person_hds) - 1),
    )

    # ── Stage 3: High-Res Composite Keyframe via Qwen Image 2.1 Turbo I2I ──
    keyframe_path: Path | None = None
    keyframe_public_url: str | None = None
    if generate_keyframe:
        update_job_fn(
            job["id"],
            status="running",
            progress=28,
            phase="Flow HD · 3/5 Keyframe HD",
            message="Flow HD (3/5) · Generando Keyframe maestro HD con Qwen Image 2.1 Turbo…",
        )
        qwen_refs = [str(scene_hd), str(person_hds[0])]
        if face_hd is not None:
            qwen_refs.append(str(face_hd))
        if len(person_hds) > 1:
            qwen_refs.append(str(person_hds[1]))

        kf_payload = {
            "model_type": "qwen_image_21_7B_turbo",
            "generation_mode": "image",
            "image_mode": 0,
            "prompt": keyframe_prompt,
            "negative_prompt": "blurry face, deformed eyes, disproportionate body, bad anatomy, plastic skin, low resolution",
            "resolution": _ratio_to_qwen_hd_dims(ratio),
            "num_inference_steps": 8,
            "guidance_scale": 1.0,
            "seed": int(job["seed"]) if job.get("seed") is not None else -1,
            "image_refs": qwen_refs,
            "_client_submission_id": f"flowhd_kf_{job['id'][:10]}",
        }
        try:
            kf_sub = engine_request_fn("/api/v1/generate", method="POST", timeout=45, payload=kf_payload)
            kf_uid = kf_sub.get("job_id")
            if not kf_uid:
                raise RuntimeError("El motor no devolvió job_id para el Keyframe HD.")
            job["upstream_job_id"] = kf_uid
            kf_st = _wait_engine_job(
                kf_uid,
                job,
                engine_request_fn,
                update_job_fn,
                progress_start=30,
                progress_end=46,
                stage_label="Flow HD · 3/5 Keyframe HD",
            )
            kf_raw = _find_engine_output(kf_st, engine_outputs_dir)
            keyframe_path, kf_meta = ensure_hd_1080_image(kf_raw, work_dir, "keyframe1080", rtx_vsr_fn, job)
            # Save a copy in outputs_dir so UI can preview the keyframe
            kf_pub_name = f"flow_hd_keyframe_{job['id'][:10]}.png"
            kf_pub_path = outputs_dir / kf_pub_name
            shutil.copy2(keyframe_path, kf_pub_path)
            if register_output_fn is not None:
                register_output_fn(kf_pub_path, job.get("owner"))
            keyframe_public_url = f"/api/outputs/{quote(kf_pub_name)}"
            summary["keyframe"] = {**kf_meta, "url": keyframe_public_url}
            summary["stages"].append("keyframe_qwen_hd")
            update_job_fn(job["id"], keyframe_url=keyframe_public_url)
        except Exception as exc:
            # If Qwen Keyframe fails (e.g. model unavailable), fall back cleanly to direct H3 References
            summary["keyframe_fallback"] = str(exc)
            keyframe_path = None
            _, video_prompt = build_flow_hd_prompts(
                str(job.get("prompt") or ""),
                has_keyframe=False,
                has_face_crop=face_hd is not None,
                extra_people=max(0, len(person_hds) - 1),
            )
            update_job_fn(
                job["id"],
                message=f"Flow HD · Keyframe omitido ({exc}); continuando directo con referencias 1080p…",
            )

    # ── Stage 4: Video Generation (H3 or any downloaded LTX model + LoRAs) ──
    duration = max(2.0, min(120.0, float(job.get("duration") or 5.0)))
    user_loras = job.get("loras") or []
    custom_steps = job.get("steps")
    precision = str(job.get("precision") or "auto").lower()

    if is_ltx_model:
        stage4_label = f"Flow HD · 4/5 Video {video_model_name}"
        update_job_fn(
            job["id"],
            status="running",
            progress=48,
            phase=stage4_label,
            message=f"Flow HD (4/5) · Generando video {res_preset} con {video_model_name} (I2V + LoRAs)…",
        )
        start_frame_path = str(keyframe_path) if keyframe_path is not None else str(person_hds[0])
        # Strip any <Picture N> tags and flatten newlines so LTX [Prompt Split] never starves window 0 of the scene/background
        ltx_prompt = re.sub(r"<\s*(?:Picture|Audio|Video)\s*\d+\s*>", "", str(job.get("prompt") or ""), flags=re.IGNORECASE).strip()
        ltx_prompt = re.sub(r"\s*\n+\s*", " ", ltx_prompt)
        ltx_prompt = re.sub(r"[ \t]{2,}", " ", ltx_prompt).strip() or re.sub(r"\s+", " ", str(job.get("prompt") or "")).strip()

        if video_model_type.startswith("ltx2_25"):
            video_fps = 24
        elif video_model_type.startswith("ltx2_"):
            video_fps = 25
        else:
            video_fps = 16
        video_length = max(25, round(duration * video_fps))

        # 5-second rolling sliding windows for all LTX models (exact net-5s formula)
        ltx_overlap = 9
        ltx_discard = 8
        net_win_frames = max(41, round(5.0 * video_fps))
        raw_win_frames = net_win_frames + ltx_overlap + ltx_discard
        ltx_win_frames = ((raw_win_frames - 1 + 7) // 8) * 8 + 1

        active_loras = [str(item["name"]) for item in user_loras if isinstance(item, dict) and item.get("name")]
        lora_mults = [f"{float(item.get('strength', 1.0)):.2f}" for item in user_loras if isinstance(item, dict) and item.get("name")]

        # Auto-enable LTX-2.5 Licon MSR V1 multi-subject reference when running any LTX-2.5 model in Flow HD!
        msr_filename = "LTX-2.5-Licon-MSR-V1.safetensors"
        msr_path = models_dir / "loras" / "ltx2" / msr_filename
        use_ltx25_msr = video_model_type.startswith("ltx2_25") and msr_path.is_file()
        if use_ltx25_msr:
            filtered_pairs = [(n, m) for n, m in zip(active_loras, lora_mults) if n != msr_filename]
            active_loras = [n for n, _ in filtered_pairs] + [msr_filename]
            lora_mults = [m for _, m in filtered_pairs] + ["1.0"]

        vid_payload: dict[str, Any] = {
            "model_type": video_model_type,
            "generation_mode": "video",
            "image_mode": 0,
            "image_start": start_frame_path,
            "image_prompt_type": "S",
            "video_prompt_type": "",
            "prompt": ltx_prompt,
            "negative_prompt": str(job.get("negative_prompt") or ""),
            "resolution": _ratio_and_preset_to_dims(ratio, res_preset),
            "video_length": video_length,
            "sliding_window_size": ltx_win_frames,
            "sliding_window_overlap": ltx_overlap,
            "sliding_window_discard_last_frames": ltx_discard,
            "seed": int(job["seed"]) if job.get("seed") is not None else -1,
            "_client_submission_id": f"flowhd_vid_{job['id'][:10]}",
        }
        if active_loras:
            vid_payload["activated_loras"] = active_loras
            vid_payload["loras_multipliers"] = " ".join(lora_mults)
        if use_ltx25_msr:
            msr_refs = [str(scene_hd), str(person_hds[0])]
            if face_hd is not None:
                msr_refs.append(str(face_hd))
            for extra_p in person_hds[1:]:
                msr_refs.append(str(extra_p))
            vid_payload["custom_settings"] = {
                "ltx25_msr_enabled": True,
                "ltx25_msr_images": msr_refs[:5],
                "ltx25_msr_lora_path": str(msr_path),
                "ltx25_msr_reference_frames": 33,
            }
            summary["ltx25_msr_refs"] = len(msr_refs[:5])
        if video_model_type.startswith("ltx2_25"):
            vid_payload["fps"] = 24
            vid_payload["ltx25_video_vae"] = str(job.get("ltx25_video_vae") or "fast")
        elif video_model_type in {"ltx2_22B_10eros_ltx", "ltx2_22B_10eros_v14_gguf_q4_k_m"}:
            vid_payload["ltx25_video_vae"] = str(job.get("ltx25_video_vae") or "fast")
            vid_payload["reference_pipeline"] = True
            vid_payload["guidance_scale"] = 1.0
            vid_payload["audio_guidance_scale"] = 1.0
            vid_payload["num_inference_steps"] = 9
        elif video_model_type in {"ltx2_22B_10eros", "ltx2_22B_10eros_v14"}:
            vid_payload["ltx25_video_vae"] = str(job.get("ltx25_video_vae") or "fast")
        if isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 60:
            vid_payload["num_inference_steps"] = int(custom_steps)
        if precision in {"int8", "fp8", "bf16", "fp16"}:
            vid_payload["precision"] = precision
        summary["combined_first_frame"] = keyframe_path is not None
        summary["video_model_type"] = video_model_type
        summary["loras"] = active_loras
        stage_tag = f"ltx_{video_model_type}"
    else:
        stage4_label = f"Flow HD · 4/5 Video {video_model_name}"
        update_job_fn(
            job["id"],
            status="running",
            progress=48,
            phase=stage4_label,
            message=f"Flow HD (4/5) · Generando video {res_preset} con {video_model_name}…",
        )
        is_h3_omni = ("ref2va" in video_model_type.lower()) or ("omniref" in video_model_type.lower()) or (video_model_type == "minimax_h3_dwd")
        h3_refs: list[dict[str, Any]] = []
        combined_first_frame: str | None = None
        if keyframe_path is not None:
            combined_first_frame = str(keyframe_path)
            h3_refs.append({"type": "image", "name": "Escenario HD 1080p", "path": str(scene_hd), "image_intent": "scene"})
            h3_refs.append({"type": "image", "name": "Persona HD 1080p", "path": str(person_hds[0]), "image_intent": "identity"})
            if face_hd is not None:
                h3_refs.append({"type": "image", "name": "Rostro HD 1080p", "path": str(face_hd), "image_intent": "identity"})
        else:
            h3_refs.append({"type": "image", "name": "Escenario HD 1080p", "path": str(scene_hd), "image_intent": "scene"})
            h3_refs.append({"type": "image", "name": "Persona HD 1080p", "path": str(person_hds[0]), "image_intent": "identity"})
            if face_hd is not None:
                h3_refs.append({"type": "image", "name": "Rostro HD 1080p", "path": str(face_hd), "image_intent": "identity"})

        for extra_idx, extra_p in enumerate(person_hds[1:], start=2):
            h3_refs.append({"type": "image", "name": f"Persona {extra_idx} HD 1080p", "path": str(extra_p), "image_intent": "identity"})

        active_loras = []
        lora_mults = []
        seen_loras: set[str] = set()
        if bool(cfg.get("realism_lora", True)):
            active_loras.append("h3-realism-people-t2v-i2v-r2v.safetensors")
            lora_mults.append(f"{float(cfg.get('realism_strength', 0.65)):.2f}")
            seen_loras.add("h3-realism-people-t2v-i2v-r2v.safetensors")
        if bool(cfg.get("crossview_lora", False)):
            active_loras.append("MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1_3500.safetensors")
            lora_mults.append(f"{float(cfg.get('crossview_strength', 0.75)):.2f}")
            seen_loras.add("MiniMax-H3_Ref2VA-LoRA-CrossView-Warp_v1_3500.safetensors")
        for item in user_loras:
            if isinstance(item, dict) and item.get("name") and str(item["name"]) not in seen_loras:
                active_loras.append(str(item["name"]))
                lora_mults.append(f"{float(item.get('strength', 1.0)):.2f}")
                seen_loras.add(str(item["name"]))

        video_length = max(49, round(duration * 24))
        vid_payload = {
            "model_type": video_model_type,
            "generation_mode": "video",
            "image_mode": 0,
            "video_prompt_type": "",
            "prompt": video_prompt,
            "negative_prompt": str(job.get("negative_prompt") or ""),
            "resolution": _ratio_and_preset_to_dims(ratio, res_preset),
            "video_length": video_length,
            "override_attention": "sdpa",
            "seed": int(job["seed"]) if job.get("seed") is not None else -1,
            "activated_loras": active_loras,
            "loras_multipliers": " ".join(lora_mults),
            "_client_submission_id": f"flowhd_vid_{job['id'][:10]}",
        }
        if "fused_turbo" in video_model_type or video_model_type == "minimax_h3_dwd":
            vid_payload["num_inference_steps"] = int(custom_steps) if (isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50) else 4
            vid_payload["guidance_scale"] = 1.0
        elif "10eros_max" in video_model_type:
            vid_payload["num_inference_steps"] = int(custom_steps) if (isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 50) else 8
        elif isinstance(custom_steps, (int, float)) and 1 <= int(custom_steps) <= 60:
            vid_payload["num_inference_steps"] = int(custom_steps)
        if precision in {"int8", "fp8", "bf16", "fp16"}:
            vid_payload["precision"] = precision
        if is_h3_omni:
            vid_payload["minimax_h3_references"] = h3_refs
        if video_length > 124:
            # Rolling 5-second windows (124 frames @ 24 fps) for long Flow HD videos up to 2 minutes (120s).
            if is_h3_omni:
                vid_payload["minimax_h3_reference_sequence"] = True
            vid_payload["minimax_h3_multi_window"] = True
            vid_payload["sliding_window_size"] = 124
        if combined_first_frame:
            vid_payload["image_start"] = combined_first_frame
            vid_payload["image_prompt_type"] = "S"
            summary["combined_first_frame"] = True
        elif not is_h3_omni:
            vid_payload["image_start"] = str(person_hds[0])
            vid_payload["image_prompt_type"] = "S"
        h3_dir = models_dir / "minimax_h3"
        if (
            (h3_dir / "qwen3vl-32B-MiniMax-H3-Q2_K.gguf").is_file()
            and not (h3_dir / "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors").is_file()
        ):
            vid_payload["minimax_h3_text_encoder"] = "gguf_q2_k"
        summary["video_model_type"] = video_model_type
        summary["loras"] = active_loras
        stage_tag = f"h3_{video_model_type}"

    vid_sub = engine_request_fn("/api/v1/generate", method="POST", timeout=45, payload=vid_payload)
    vid_uid = vid_sub.get("job_id")
    if not vid_uid:
        raise RuntimeError(f"Feyman Engine no devolvió job_id para el video ({video_model_name}).")
    job["upstream_job_id"] = vid_uid
    vid_st = _wait_engine_job(
        vid_uid,
        job,
        engine_request_fn,
        update_job_fn,
        progress_start=50,
        progress_end=88,
        stage_label=stage4_label,
    )
    raw_video = _find_engine_output(vid_st, engine_outputs_dir)
    final_name = f"flow_hd_{job['id'][:10]}_{raw_video.name}"
    final_path = outputs_dir / final_name
    shutil.copy2(raw_video, final_path)
    summary["stages"].append(stage_tag)

    # ── Stage 5: Automatic Final Upscale via NVIDIA RTX VSR ──
    final_scale_raw = str(cfg.get("final_rtx_scale", "1.5") or "").strip()
    if final_scale_raw in {"1.5", "2", "2.0", "3", "3.0"}:
        update_job_fn(
            job["id"],
            status="running",
            progress=90,
            phase="Flow HD · 5/5 RTX Upscale",
            message=f"Flow HD (5/5) · Escalando video final ({final_scale_raw}×) con NVIDIA RTX VSR…",
        )
        rtx_vsr_fn(final_path, float(final_scale_raw), job, media_type="video")
        summary["final_rtx_scale"] = float(final_scale_raw)
        summary["stages"].append(f"rtx_vsr_{final_scale_raw}x")

    if register_output_fn is not None:
        register_output_fn(final_path, job.get("owner"))

    return {
        "output_path": final_path,
        "output_name": final_name,
        "output_url": f"/api/outputs/{quote(final_name)}",
        "keyframe_url": keyframe_public_url,
        "summary": summary,
    }
