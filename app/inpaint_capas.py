"""
Inpaint Capas: Deteccion semantica (Florence-2), segmentacion (SAM 2.1)
e inpainting localizado con estrategia Crop & Stitch + descarga limpia de VRAM.
"""
from __future__ import annotations

import base64
import gc
import hashlib
import io
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
from urllib.request import Request, urlopen

import cv2
import numpy as np
import torch
from PIL import Image

APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = APP_ROOT / "data"
OUTPUT_DIR = DATA_DIR / "outputs"
CAPAS_DIR = DATA_DIR / "inpaint_capas"
CAPAS_ASSETS_DIR = CAPAS_DIR / "assets"
HF_CACHE_DIR = CAPAS_DIR / "hf_cache"
ENGINE_UPLOADS_DIR = APP_ROOT / "vendor" / "feyman-engine" / "app" / "uploads"
ENGINE_OUTPUTS_DIR = APP_ROOT / "vendor" / "feyman-engine" / "app" / "outputs"

FLORENCE_MODEL_ID = "microsoft/Florence-2-base"
SAM2_MODEL_ID = "facebook/sam2.1-hiera-small"

_GPU_LOCK = threading.Lock()

LAYER_PALETTE = [
    "#d8ff57", "#95a5ff", "#ff6b8b", "#4ce0b3", "#ffb84d",
    "#6be5ff", "#d48cff", "#ff8a5b", "#90ee90", "#ffd166",
]


def _ensure_dirs() -> None:
    CAPAS_DIR.mkdir(parents=True, exist_ok=True)
    CAPAS_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    HF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(HF_CACHE_DIR)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def _cleanup_vram(*objs: Any) -> None:
    for obj in objs:
        try:
            del obj
        except Exception:
            pass
    gc.collect()
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
        except Exception:
            pass


def _resolve_image_path(image_source: str) -> Path:
    raw = str(image_source or "").strip()
    if not raw:
        raise ValueError("Falta la imagen de origen.")
    _ensure_dirs()

    if raw.startswith("data:image/"):
        header, b64 = raw.split(",", 1)
        ext = ".png"
        if "jpeg" in header or "jpg" in header:
            ext = ".jpg"
        elif "webp" in header:
            ext = ".webp"
        img_bytes = base64.b64decode(b64)
        digest = hashlib.sha256(img_bytes).hexdigest()[:16]
        target = CAPAS_DIR / f"input_{digest}{ext}"
        if not target.exists():
            target.write_bytes(img_bytes)
        return target

    # Strip query string and decode URL encoding (%20, etc.)
    clean = unquote(raw.split("?", 1)[0])
    if clean.startswith("/api/outputs/"):
        fname = Path(clean[len("/api/outputs/"):]).name
        cand = (OUTPUT_DIR / fname).resolve()
        if cand.is_file():
            return cand
    if clean.startswith("/api/maestro-output/"):
        fname = Path(clean[len("/api/maestro-output/"):]).name
        for base in (ENGINE_OUTPUTS_DIR, OUTPUT_DIR, CAPAS_DIR):
            cand = (base / fname).resolve()
            if cand.is_file():
                return cand
        engine_url = os.getenv("FEYMAN_ENGINE_URL", "http://127.0.0.1:42014").rstrip("/")
        try:
            with urlopen(f"{engine_url}/api/v1/file/{quote(fname)}", timeout=30) as resp:
                target = (CAPAS_DIR / fname).resolve()
                target.write_bytes(resp.read())
                return target
        except Exception:
            pass
    if clean.startswith("/api/uploads/"):
        fname = Path(clean[len("/api/uploads/"):]).name
        for base in (ENGINE_UPLOADS_DIR, DATA_DIR / "uploads"):
            cand = (base / fname).resolve()
            if cand.is_file():
                return cand

    p = Path(clean)
    if p.is_file():
        resolved = p.resolve()
        allowed = (OUTPUT_DIR.resolve(), ENGINE_OUTPUTS_DIR.resolve(), ENGINE_UPLOADS_DIR.resolve(), (DATA_DIR / "uploads").resolve(), CAPAS_DIR.resolve())
        if any(resolved.is_relative_to(root) for root in allowed):
            return resolved

    raise FileNotFoundError(f"No se encontró la imagen: {raw}")


def _encode_png_b64(arr: np.ndarray) -> str:
    im = Image.fromarray(arr)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _decode_mask_b64(mask_b64: str, target_size: tuple[int, int]) -> np.ndarray:
    raw = str(mask_b64 or "").strip()
    if "," in raw:
        raw = raw.split(",", 1)[1]
    data = base64.b64decode(raw)
    with Image.open(io.BytesIO(data)) as m:
        m = m.convert("L")
        if m.size != target_size:
            m = m.resize(target_size, Image.Resampling.BILINEAR)
        return np.array(m, dtype=np.uint8)


def _bbox_iou(a: list[float], b: list[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1.0, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / (area_a + area_b - inter)


def _run_florence_ocr(proc: Any, model: Any, device: str, dtype: Any, pil_img: Image.Image) -> list[dict[str, Any]]:
    w, h = pil_img.size
    inputs = proc(text="<OCR_WITH_REGION>", images=pil_img, return_tensors="pt").to(device, dtype)
    with torch.no_grad():
        out = model.generate(**inputs, max_new_tokens=640, num_beams=1, use_cache=False)
    text = proc.batch_decode(out, skip_special_tokens=False)[0]
    parsed = proc.post_process_generation(text, task="<OCR_WITH_REGION>", image_size=pil_img.size)
    ocr = parsed.get("<OCR_WITH_REGION>") or {}
    quads = ocr.get("quad_boxes") or []
    labels = ocr.get("labels") or []
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    text_items: list[dict[str, Any]] = []
    for quad, raw_lbl in zip(quads[:48], labels[:48]):
        txt = str(raw_lbl or "").replace("</s>", "").strip()
        if not txt or len(quad) < 8:
            continue
        pts = np.array(quad[:8], dtype=np.int32).reshape(4, 2)
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [pts], 255)
        mask = cv2.dilate(mask, kernel, iterations=1)
        area = int(np.count_nonzero(mask > 127))
        if area < 32:
            continue
        xs, ys = pts[:, 0], pts[:, 1]
        text_items.append({
            "label": f"Texto: {txt[:28]}",
            "text": txt,
            "is_text": True,
            "quad": [int(v) for v in quad[:8]],
            "bbox": [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())],
            "area": area,
            "mask": mask,
        })
    return text_items


def _run_florence_od(pil_img: Image.Image) -> tuple[list[list[float]], list[str], list[dict[str, Any]]]:
    from transformers import AutoModelForCausalLM, AutoProcessor

    _ensure_dirs()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device == "cuda" else torch.float32
    proc = AutoProcessor.from_pretrained(FLORENCE_MODEL_ID, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(
        FLORENCE_MODEL_ID,
        trust_remote_code=True,
        attn_implementation="eager",
        dtype=dtype,
    ).to(device)
    model.eval()
    try:
        merged_boxes: list[list[float]] = []
        merged_labels: list[str] = []
        for task in ("<OD>", "<DENSE_REGION_CAPTION>"):
            inputs = proc(text=task, images=pil_img, return_tensors="pt").to(device, dtype)
            with torch.no_grad():
                out = model.generate(**inputs, max_new_tokens=640, num_beams=1, use_cache=False)
            text = proc.batch_decode(out, skip_special_tokens=False)[0]
            parsed = proc.post_process_generation(text, task=task, image_size=pil_img.size)
            res = parsed.get(task) or {}
            for box, lbl in zip(res.get("bboxes") or [], res.get("labels") or []):
                b = [float(v) for v in box]
                if any(_bbox_iou(b, ex) > 0.72 for ex in merged_boxes):
                    continue
                short_lbl = " ".join(str(lbl).strip().split()[:4]) or "objeto"
                merged_boxes.append(b)
                merged_labels.append(short_lbl)
        text_items = _run_florence_ocr(proc, model, device, dtype, pil_img)
        return merged_boxes, merged_labels, text_items
    finally:
        _cleanup_vram(model, proc)


def _run_sam2_boxes(pil_img: Image.Image, bboxes: list[list[float]]) -> list[np.ndarray]:
    from transformers import Sam2Model, Sam2Processor

    if not bboxes:
        return []
    _ensure_dirs()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    proc = Sam2Processor.from_pretrained(SAM2_MODEL_ID)
    model = Sam2Model.from_pretrained(SAM2_MODEL_ID, dtype=torch.float32).to(device)
    model.eval()
    masks_out: list[np.ndarray] = []
    try:
        chunk_size = 8
        for i in range(0, len(bboxes), chunk_size):
            chunk = bboxes[i:i + chunk_size]
            inputs = proc(images=pil_img, input_boxes=[chunk], return_tensors="pt").to(device)
            with torch.no_grad():
                outputs = model(**inputs, multimask_output=True)
            post = proc.post_process_masks(outputs.pred_masks.cpu(), inputs["original_sizes"])[0]
            scores = outputs.iou_scores.cpu().numpy()[0]  # (N, 3)
            arr = post.numpy()
            for j in range(arr.shape[0]):
                best_k = int(np.argmax(scores[j])) if scores.ndim == 2 else 0
                m = (arr[j, best_k] > 0.0).astype(np.uint8) * 255
                masks_out.append(m)
        return masks_out
    finally:
        _cleanup_vram(model, proc)


def _run_sam2_grid_fill(pil_img: Image.Image, existing_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Segmenta con SAM 2 objetos o regiones visibles no cubiertas aun por Florence-2."""
    from transformers import Sam2Model, Sam2Processor

    w, h = pil_img.size
    covered = np.zeros((h, w), dtype=bool)
    for it in existing_items:
        covered |= it["mask"] > 127

    # Rejilla 6x4 de puntos candidatos en zonas aun no cubiertas
    cand_points = []
    for gy in range(4):
        for gx in range(6):
            px = int((gx + 0.5) * w / 6.0)
            py = int((gy + 0.5) * h / 4.0)
            if not covered[min(h - 1, py), min(w - 1, px)]:
                cand_points.append([px, py])
    if not cand_points:
        return []

    _ensure_dirs()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    proc = Sam2Processor.from_pretrained(SAM2_MODEL_ID)
    model = Sam2Model.from_pretrained(SAM2_MODEL_ID, dtype=torch.float32).to(device)
    model.eval()
    extra: list[dict[str, Any]] = []
    try:
        for idx, pt in enumerate(cand_points[:24]):
            if covered[min(h - 1, pt[1]), min(w - 1, pt[0])]:
                continue
            inputs = proc(
                images=pil_img,
                input_points=[[[pt]]],
                input_labels=[[[1]]],
                return_tensors="pt",
            ).to(device)
            with torch.no_grad():
                outputs = model(**inputs)
            post = proc.post_process_masks(outputs.pred_masks.cpu(), inputs["original_sizes"])[0]
            scores = outputs.iou_scores.cpu().numpy()[0, 0]
            # Elegir la sub-mascara de nivel objeto (no la escena completa >22% del frame)
            chosen_mask = None
            max_obj_area = int(w * h * 0.24)
            candidates = []
            for k in range(post.shape[1]):
                mk = (post[0, k].numpy() > 0.0).astype(np.uint8) * 255
                ar = int(np.count_nonzero(mk))
                if 500 <= ar <= max_obj_area:
                    candidates.append((float(scores[k]), ar, mk))
            if not candidates:
                continue
            candidates.sort(key=lambda x: x[0], reverse=True)
            mask = candidates[0][2]
            m_bool = mask > 127
            area = int(np.count_nonzero(m_bool))
            overlap = int(np.count_nonzero(m_bool & covered))
            if overlap / max(1, area) > 0.55:
                continue
            ys, xs = np.where(m_bool)
            covered |= m_bool
            extra.append({
                "label": f"Elemento {len(extra) + 1}",
                "bbox": [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())],
                "area": area,
                "mask": mask,
            })
        return extra
    finally:
        _cleanup_vram(model, proc)


def detect_layers(image_source: str, force: bool = False) -> dict[str, Any]:
    path = _resolve_image_path(image_source)
    raw_bytes = path.read_bytes()
    digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
    cache_file = CAPAS_DIR / f"detect_v5_{digest}.json"
    if cache_file.is_file() and not force:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("layers") is not None and cached.get("id_map_b64"):
                return cached
        except Exception:
            pass

    with Image.open(path) as im:
        pil_img = im.convert("RGB")
    w, h = pil_img.size

    with _GPU_LOCK:
        bboxes, labels, text_items = _run_florence_od(pil_img)
        raw_masks = _run_sam2_boxes(pil_img, bboxes)

    items = []
    for idx, (box, label) in enumerate(zip(bboxes, labels)):
        mask = raw_masks[idx] if idx < len(raw_masks) else np.zeros((h, w), dtype=np.uint8)
        x1, y1, x2, y2 = [float(v) for v in box]
        area = int(np.count_nonzero(mask))
        if area > int(w * h * 0.55):
            # Evitar desborde al fondo: restringir a su bbox con 12 px de margen
            clipped = np.zeros_like(mask)
            cx1, cy1 = max(0, int(x1) - 12), max(0, int(y1) - 12)
            cx2, cy2 = min(w, int(x2) + 12), min(h, int(y2) + 12)
            clipped[cy1:cy2, cx1:cx2] = mask[cy1:cy2, cx1:cx2]
            mask = clipped
            area = int(np.count_nonzero(mask))
        if area < 64:
            continue
        items.append({
            "label": str(label).strip() or f"objeto_{idx + 1}",
            "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "area": area,
            "mask": mask,
        })

    with _GPU_LOCK:
        items.extend(_run_sam2_grid_fill(pil_img, items))
    items.extend(text_items)

    # Ordenar de menor a mayor área para que objetos pequeños queden arriba en el mapa de IDs
    items.sort(key=lambda it: it["area"])
    items = items[:64]

    id_map = np.zeros((h, w), dtype=np.uint8)
    layers = []
    # Pintar primero los más grandes y al final los más pequeños para priorizar detalles en hover
    for idx, it in enumerate(reversed(items)):
        layer_id = len(items) - idx
        id_map[it["mask"] > 127] = layer_id

    for idx, it in enumerate(items):
        layer_id = idx + 1
        layer_obj = {
            "id": layer_id,
            "label": it["label"],
            "bbox": it["bbox"],
            "area": it["area"],
            "color": LAYER_PALETTE[idx % len(LAYER_PALETTE)],
            "mask_b64": _encode_png_b64(it["mask"]),
        }
        if it.get("is_text"):
            layer_obj["is_text"] = True
            layer_obj["text"] = it.get("text", "")
            layer_obj["quad"] = it.get("quad")
        layers.append(layer_obj)

    result = {
        "width": w,
        "height": h,
        "layers": layers,
        "id_map_b64": _encode_png_b64(id_map),
    }
    try:
        cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return result


def segment_point(image_source: str, x: float, y: float, label: str = "Objeto seleccionado") -> dict[str, Any]:
    from transformers import Sam2Model, Sam2Processor

    path = _resolve_image_path(image_source)
    with Image.open(path) as im:
        pil_img = im.convert("RGB")
    w, h = pil_img.size
    px = max(0.0, min(float(w - 1), float(x)))
    py = max(0.0, min(float(h - 1), float(y)))

    with _GPU_LOCK:
        _ensure_dirs()
        device = "cuda" if torch.cuda.is_available() else "cpu"
        proc = Sam2Processor.from_pretrained(SAM2_MODEL_ID)
        model = Sam2Model.from_pretrained(SAM2_MODEL_ID, dtype=torch.float32).to(device)
        model.eval()
        try:
            inputs = proc(
                images=pil_img,
                input_points=[[[[px, py]]]],
                input_labels=[[[1]]],
                return_tensors="pt",
            ).to(device)
            with torch.no_grad():
                outputs = model(**inputs)
            post = proc.post_process_masks(outputs.pred_masks.cpu(), inputs["original_sizes"])[0]
            scores = outputs.iou_scores.cpu().numpy()[0, 0]
            best_idx = int(np.argmax(scores))
            mask = (post[0, best_idx].numpy() > 0.0).astype(np.uint8) * 255
        finally:
            _cleanup_vram(model, proc)

    ys, xs = np.where(mask > 127)
    if len(xs) == 0:
        raise ValueError("No se detectó ningún objeto en ese punto.")
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
    return {
        "label": str(label or "Selección").strip(),
        "bbox": bbox,
        "area": int(len(xs)),
        "mask_b64": _encode_png_b64(mask),
    }


def _compute_crop_box(mask: np.ndarray, img_w: int, img_h: int) -> tuple[int, int, int, int]:
    ys, xs = np.where(mask > 127)
    if len(xs) == 0:
        raise ValueError("La máscara está vacía.")
    x1, x2 = int(xs.min()), int(xs.max())
    y1, y2 = int(ys.min()), int(ys.max())
    bw = max(1, x2 - x1 + 1)
    bh = max(1, y2 - y1 + 1)
    side = max(bw, bh)
    margin = max(40, int(side * 0.28))
    cx = (x1 + x2) // 2
    cy = (y1 + y2) // 2
    crop_side = min(max(img_w, img_h), side + margin * 2)
    half = crop_side // 2
    rx1 = max(0, cx - half)
    ry1 = max(0, cy - half)
    rx2 = min(img_w, rx1 + crop_side)
    ry2 = min(img_h, ry1 + crop_side)
    rx1 = max(0, rx2 - crop_side)
    ry1 = max(0, ry2 - crop_side)
    return rx1, ry1, rx2, ry2


def _engine_json(path: str, payload: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
    engine_url = os.getenv("FEYMAN_ENGINE_URL", "http://127.0.0.1:42014").rstrip("/")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = Request(f"{engine_url}{path}", data=data, headers=headers, method="POST" if payload is not None else "GET")
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _run_engine_crop_edit(crop_img: Image.Image, prompt_clean: str, tw: int, th: int, denoise: float, model_id: str = "") -> Image.Image:
    """Usa los modelos locales ya instalados en Feyman Engine (qwen_image_21_7B_turbo / krea2_turbo_edit / krea2_turbo)
    sobre el recorte del objeto, sin descargar modelos externos."""
    import time

    _ensure_dirs()
    crop_path = (CAPAS_DIR / f"crop_in_{uuid.uuid4().hex[:10]}.png").resolve()
    crop_img.save(crop_path, format="PNG")
    try:
        models_resp = _engine_json("/api/v1/models", timeout=15)
        items = models_resp.get("models", models_resp) if isinstance(models_resp, dict) else models_resp
        downloaded = {m.get("model_type") for m in items if m.get("is_downloaded") and m.get("is_image")}
        allowed = {"qwen_image_21_7B_turbo", "krea2_turbo_edit"}
        req_model = str(model_id or "").strip()
        if req_model == "krea2_turbo":
            req_model = "krea2_turbo_edit"
        if req_model in allowed and req_model in downloaded:
            model_type = req_model
        else:
            model_type = "qwen_image_21_7B_turbo" if "qwen_image_21_7B_turbo" in downloaded else (
                "krea2_turbo_edit" if "krea2_turbo_edit" in downloaded else next(iter(downloaded), "")
            )
        if not model_type:
            raise RuntimeError("No hay modelos de edición de imagen descargados en Feyman Engine.")

        # Ajustar pasos según fuerza (denoise) y modelo turbo local
        steps = 8 if model_type == "qwen_image_21_7B_turbo" else 10
        edit_prompt = f"Edit this image: {prompt_clean}. Keep everything else, lighting, face and background exactly the same."
        payload: dict[str, Any] = {
            "model_type": model_type,
            "generation_mode": "image",
            "image_mode": 1,
            "video_prompt_type": "I",
            "image_refs": [str(crop_path)],
            "prompt": edit_prompt,
            "negative_prompt": "blurry, deformed, artifacts, low quality, watermark",
            "resolution": f"{tw}x{th}",
            "batch_size": 1,
            "num_inference_steps": steps,
            "_client_submission_id": f"capas-{uuid.uuid4().hex[:10]}",
        }
        if model_type in {"krea2_turbo_edit", "krea2_turbo"}:
            payload["video_prompt_type"] = "KI"
            payload["guidance_scale"] = 0
            payload["negative_prompt"] = ""
            payload["krea2_ref_boost"] = max(0.20, min(0.95, 1.15 - float(denoise)))
            payload["krea2_ref_boost_a"] = payload["krea2_ref_boost"]
            payload["krea2_grounding_px"] = max(512, min(768, max(tw, th)))

        submit = _engine_json("/api/v1/generate", payload=payload, timeout=30)
        job_id = str(submit.get("job_id") or submit.get("id") or "")
        if not job_id:
            raise RuntimeError(f"Feyman Engine no devolvió job_id: {submit}")

        engine_url = os.getenv("FEYMAN_ENGINE_URL", "http://127.0.0.1:42014").rstrip("/")
        for _ in range(300):
            st = _engine_json(f"/api/v1/status/{quote(job_id)}", timeout=15)
            status = str(st.get("status") or "").lower()
            if status == "completed":
                files = st.get("output_files") or []
                if not files:
                    raise RuntimeError("Feyman Engine terminó sin archivo de salida.")
                fname = Path(str(files[-1])).name
                with urlopen(f"{engine_url}/api/v1/file/{quote(fname)}", timeout=30) as resp:
                    return Image.open(io.BytesIO(resp.read())).convert("RGB")
            if status in {"failed", "error", "cancelled", "canceled"}:
                raise RuntimeError(st.get("error") or st.get("message") or "Falló la edición en Feyman Engine.")
            time.sleep(0.8)
        raise RuntimeError("Tiempo de espera agotado en Feyman Engine.")
    finally:
        crop_path.unlink(missing_ok=True)


def _match_color_to_border(crop_orig_rgb: np.ndarray, crop_edit_rgb: np.ndarray, crop_mask: np.ndarray) -> np.ndarray:
    """Iguala brillo y tono (CIE LAB) de la edicion respecto al anillo de borde original intacto."""
    m = crop_mask > 127
    k_outer = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (33, 33))
    k_inner = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    ring = (cv2.dilate(crop_mask, k_outer) > 127) & ~(cv2.dilate(crop_mask, k_inner) > 127)
    if int(np.count_nonzero(ring)) < 80 or int(np.count_nonzero(m)) < 40:
        return crop_edit_rgb

    orig_lab = cv2.cvtColor(crop_orig_rgb.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    edit_lab = cv2.cvtColor(crop_edit_rgb.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)

    out_lab = edit_lab.copy()
    for ch in range(3):
        o_vals = orig_lab[:, :, ch][ring]
        e_vals = edit_lab[:, :, ch][ring]
        o_mean, o_std = float(o_vals.mean()), max(4.0, float(o_vals.std()))
        e_mean, e_std = float(e_vals.mean()), max(4.0, float(e_vals.std()))
        scale = max(0.70, min(1.35, o_std / e_std))
        matched = (edit_lab[:, :, ch] - e_mean) * scale + o_mean
        # Mezcla 90% igualada para conservar textura natural sin cambiar tono
        out_lab[:, :, ch] = 0.90 * matched + 0.10 * edit_lab[:, :, ch]

    out_lab = np.clip(out_lab, 0.0, 255.0).astype(np.uint8)
    return cv2.cvtColor(out_lab, cv2.COLOR_LAB2RGB).astype(np.float32)


def edit_layer_crop_stitch(
    image_source: str,
    mask_b64: str,
    prompt: str,
    denoise: float = 0.78,
    dilation: int = 8,
    feather: int = 10,
    negative_prompt: str = "blurry, deformed, artifacts, low quality, watermark",
    protect_face: bool = True,
    face_masks_b64: list[str] | None = None,
    model_id: str = "",
    preclean: bool = False,
) -> dict[str, Any]:
    prompt_clean = str(prompt or "").strip()
    if not prompt_clean:
        raise ValueError("Escribe un prompt describiendo el cambio o reemplazo.")

    path = _resolve_image_path(image_source)
    with Image.open(path) as im:
        orig_img = im.convert("RGB")
    w, h = orig_img.size

    raw_mask = _decode_mask_b64(mask_b64, (w, h))
    dil_px = max(0, min(40, int(dilation)))
    if dil_px > 0:
        k = dil_px * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        dilated = cv2.dilate(raw_mask, kernel, iterations=1)
    else:
        dilated = raw_mask.copy()

    # Proteger rostro original pixel a pixel si se edita cuerpo/ropa
    if protect_face and face_masks_b64:
        f_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
        for fm_b64 in face_masks_b64:
            if not fm_b64:
                continue
            fm = _decode_mask_b64(fm_b64, (w, h))
            fm_dil = cv2.dilate(fm, f_kernel, iterations=1)
            # Solo restar si la mascara actual es mas grande que el rostro (no es la capa del rostro mismo)
            raw_area = int(np.count_nonzero(raw_mask > 127))
            face_area = int(np.count_nonzero(fm > 127))
            if raw_area > face_area * 1.4:
                dilated[fm_dil > 127] = 0

    rx1, ry1, rx2, ry2 = _compute_crop_box(dilated, w, h)
    cw, ch = rx2 - rx1, ry2 - ry1
    crop_img = orig_img.crop((rx1, ry1, rx2, ry2))
    crop_mask_arr = dilated[ry1:ry2, rx1:rx2]

    if preclean or str(model_id or "").startswith("krea2"):
        cbgr = cv2.cvtColor(np.array(crop_img), cv2.COLOR_RGB2BGR)
        cbgr = cv2.inpaint(cbgr, crop_mask_arr, 11, cv2.INPAINT_TELEA)
        crop_img = Image.fromarray(cv2.cvtColor(cbgr, cv2.COLOR_BGR2RGB), mode="RGB")

    max_dim = max(cw, ch)
    target_long = 768 if max_dim >= 360 else 512
    scale = target_long / max(1, max_dim)
    tw = max(256, int(round((cw * scale) / 16.0)) * 16)
    th = max(256, int(round((ch * scale) / 16.0)) * 16)

    in_img = crop_img.resize((tw, th), Image.Resampling.LANCZOS)
    gen = _run_engine_crop_edit(in_img, prompt_clean, tw, th, denoise, model_id=model_id)
    edited_crop = gen.resize((cw, ch), Image.Resampling.LANCZOS)

    # Stitch con feathering suave para no alterar nada fuera de la máscara
    f_px = max(2, min(40, int(feather)))
    k_blur = f_px * 2 + 1
    soft_mask = cv2.GaussianBlur(crop_mask_arr.astype(np.float32) / 255.0, (k_blur, k_blur), 0.0)
    soft_mask = np.clip(soft_mask, 0.0, 1.0)[..., None]

    orig_np = np.array(orig_img, dtype=np.float32)
    crop_orig_np = orig_np[ry1:ry2, rx1:rx2]
    crop_edit_np = _match_color_to_border(crop_orig_np, np.array(edited_crop, dtype=np.float32), crop_mask_arr)

    # Poisson Seamless Clone con padding de seguridad para igualar luz y tono en cada borde
    try:
        pad_s = 16
        src_bgr = cv2.cvtColor(np.clip(crop_edit_np, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
        dst_bgr = cv2.cvtColor(np.clip(crop_orig_np, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
        m_pad = cv2.copyMakeBorder(crop_mask_arr, pad_s, pad_s, pad_s, pad_s, cv2.BORDER_CONSTANT, value=0)
        src_pad = cv2.copyMakeBorder(src_bgr, pad_s, pad_s, pad_s, pad_s, cv2.BORDER_REPLICATE)
        dst_pad = cv2.copyMakeBorder(dst_bgr, pad_s, pad_s, pad_s, pad_s, cv2.BORDER_REPLICATE)
        ys_m, xs_m = np.where(m_pad > 127)
        if len(xs_m) > 0:
            cx_s = int((xs_m.min() + xs_m.max()) // 2)
            cy_s = int((ys_m.min() + ys_m.max()) // 2)
            cloned_pad = cv2.seamlessClone(src_pad, dst_pad, m_pad, (cx_s, cy_s), cv2.NORMAL_CLONE)
            cloned_rgb = cv2.cvtColor(cloned_pad[pad_s:pad_s + ch, pad_s:pad_s + cw], cv2.COLOR_BGR2RGB).astype(np.float32)
            blended = cloned_rgb * soft_mask + crop_orig_np * (1.0 - soft_mask)
        else:
            blended = crop_edit_np * soft_mask + crop_orig_np * (1.0 - soft_mask)
    except Exception:
        blended = crop_edit_np * soft_mask + crop_orig_np * (1.0 - soft_mask)
    orig_np[ry1:ry2, rx1:rx2] = np.clip(blended, 0.0, 255.0)

    out_img = Image.fromarray(orig_np.astype(np.uint8), mode="RGB")
    out_name = f"capas_{uuid.uuid4().hex[:12]}.png"
    out_path = OUTPUT_DIR / out_name
    out_img.save(out_path, format="PNG")

    return {
        "output_url": f"/api/outputs/{out_name}",
        "filename": out_name,
        "width": w,
        "height": h,
        "crop_box": [rx1, ry1, rx2, ry2],
    }


def detect_text_layers(image_source: str) -> dict[str, Any]:
    """Detecta regiones de texto con Florence-2 (<OCR_WITH_REGION>) y genera sus mascaras."""
    from transformers import AutoModelForCausalLM, AutoProcessor

    path = _resolve_image_path(image_source)
    with Image.open(path) as im:
        pil_img = im.convert("RGB")
    w, h = pil_img.size

    with _GPU_LOCK:
        _ensure_dirs()
        device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if device == "cuda" else torch.float32
        proc = AutoProcessor.from_pretrained(FLORENCE_MODEL_ID, trust_remote_code=True)
        model = AutoModelForCausalLM.from_pretrained(
            FLORENCE_MODEL_ID,
            trust_remote_code=True,
            attn_implementation="eager",
            dtype=dtype,
        ).to(device)
        model.eval()
        try:
            inputs = proc(text="<OCR_WITH_REGION>", images=pil_img, return_tensors="pt").to(device, dtype)
            with torch.no_grad():
                out = model.generate(**inputs, max_new_tokens=640, num_beams=1, use_cache=False)
            text = proc.batch_decode(out, skip_special_tokens=False)[0]
            parsed = proc.post_process_generation(text, task="<OCR_WITH_REGION>", image_size=pil_img.size)
        finally:
            _cleanup_vram(model, proc)

    ocr = parsed.get("<OCR_WITH_REGION>") or {}
    quads = ocr.get("quad_boxes") or []
    labels = ocr.get("labels") or []

    id_map = np.zeros((h, w), dtype=np.uint8)
    layers = []
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))

    for idx, (quad, raw_lbl) in enumerate(zip(quads[:48], labels[:48])):
        txt = str(raw_lbl or "").replace("</s>", "").strip()
        if not txt or len(quad) < 8:
            continue
        pts = np.array(quad[:8], dtype=np.int32).reshape(4, 2)
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [pts], 255)
        mask = cv2.dilate(mask, kernel, iterations=1)
        area = int(np.count_nonzero(mask > 127))
        if area < 32:
            continue
        layer_id = len(layers) + 1
        id_map[mask > 127] = layer_id
        xs, ys = pts[:, 0], pts[:, 1]
        layers.append({
            "id": layer_id,
            "label": f"Texto: {txt[:28]}",
            "text": txt,
            "is_text": True,
            "quad": [int(v) for v in quad[:8]],
            "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
            "area": area,
            "color": LAYER_PALETTE[(layer_id - 1) % len(LAYER_PALETTE)],
            "mask_b64": _encode_png_b64(mask),
        })

    return {
        "width": w,
        "height": h,
        "layers": layers,
        "id_map_b64": _encode_png_b64(id_map),
    }


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = str(hex_color or "#ffffff").lstrip("#")
    if len(h) != 6:
        return (255, 255, 255, alpha)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def replace_text_exact(
    image_source: str,
    mask_b64: str,
    new_text: str = "",
    old_text: str = "",
    quad: list[int] | None = None,
    text_color: str = "#ffffff",
    glow_color: str = "#ffaa44",
    use_glow: bool = True,
    remove_only: bool = False,
    match_style_ai: bool = True,
) -> dict[str, Any]:
    """Borra el texto original (limpieza TELEA + Stitch) y lo reemplaza ya sea
    imitando la tipografia/curvatura/color original con Qwen IA o con texto exacto Pillow."""
    from PIL import ImageDraw, ImageFilter, ImageFont

    src_path = _resolve_image_path(image_source)
    with Image.open(src_path) as im:
        orig_img = im.convert("RGB")
    w, h = orig_img.size

    raw_mask = _decode_mask_b64(mask_b64, (w, h))
    k = 13
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    dilated = cv2.dilate(raw_mask, kernel, iterations=1)

    # Limpieza previa con cv2.inpaint para eliminar las letras viejas antes de pasar a Qwen o Pillow
    orig_bgr = cv2.cvtColor(np.array(orig_img), cv2.COLOR_RGB2BGR)
    preclean_bgr = cv2.inpaint(orig_bgr, dilated, 7, cv2.INPAINT_TELEA)
    preclean_img = Image.fromarray(cv2.cvtColor(preclean_bgr, cv2.COLOR_BGR2RGB), mode="RGB")

    tmp_clean = CAPAS_DIR / f"tmp_preclean_{uuid.uuid4().hex[:8]}.png"
    preclean_img.save(tmp_clean, format="PNG")
    try:
        if remove_only or not str(new_text or "").strip():
            return edit_layer_crop_stitch(
                image_source=str(tmp_clean),
                mask_b64=mask_b64,
                prompt="clean seamless surface texture matching surroundings, no text, no letters",
                denoise=0.55,
                dilation=6,
                feather=10,
            )

        txt = str(new_text).strip()
        if match_style_ai:
            # Pasar el recorte original (para que Qwen vea la fuente/color/curvatura) o pre-limpiado
            old_hint = f"'{old_text}' " if str(old_text or "").strip() else ""
            prompt_ai = (
                f"Replace the text {old_hint}with '{txt}' in the EXACT same font style, color, curvature, "
                f"lighting and fabric/surface texture. Completely remove {old_hint or 'the old text'}."
            )
            return edit_layer_crop_stitch(
                image_source=str(src_path),
                mask_b64=mask_b64,
                prompt=prompt_ai,
                denoise=0.88,
                dilation=8,
                feather=10,
            )

        # Modo tipografía manual sobre fondo ya limpio
        cleaned = edit_layer_crop_stitch(
            image_source=str(tmp_clean),
            mask_b64=mask_b64,
            prompt="clean seamless surface texture matching surroundings, no text, no letters",
            denoise=0.50,
            dilation=6,
            feather=10,
        )
    finally:
        tmp_clean.unlink(missing_ok=True)

    clean_path = OUTPUT_DIR / cleaned["filename"]
    with Image.open(clean_path) as im:
        base = im.convert("RGBA")

    ys, xs = np.where(raw_mask > 127)
    if len(xs) == 0:
        return cleaned
    x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
    bw, bh = max(24, x2 - x1), max(16, y2 - y1)

    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    if not Path(font_path).is_file():
        font_path = ""

    pad = 16
    tw, th = bw + pad * 2, bh + pad * 2
    txt_layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    draw = ImageDraw.Draw(txt_layer)

    font_size = max(12, int(bh * 0.72))
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    while font_size > 10 and font_path:
        bb = draw.textbbox((0, 0), txt, font=font)
        if (bb[2] - bb[0]) <= bw * 0.96 and (bb[3] - bb[1]) <= bh * 0.92:
            break
        font_size -= 2
        font = ImageFont.truetype(font_path, font_size)

    bb = draw.textbbox((0, 0), txt, font=font)
    tx = (tw - (bb[2] - bb[0])) // 2 - bb[0]
    ty = (th - (bb[3] - bb[1])) // 2 - bb[1]

    if use_glow:
        glow = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.text((tx, ty), txt, font=font, fill=_hex_to_rgba(glow_color, 210))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=max(3, font_size // 7)))
        txt_layer = Image.alpha_composite(txt_layer, glow)
        draw = ImageDraw.Draw(txt_layer)

    draw.text((tx, ty), txt, font=font, fill=_hex_to_rgba(text_color, 255))

    if quad and len(quad) >= 8:
        src_pts = np.float32([[pad, pad], [tw - pad, pad], [tw - pad, th - pad], [pad, th - pad]])
        dst_pts = np.float32(quad[:8]).reshape(4, 2)
        mat = cv2.getPerspectiveTransform(src_pts, dst_pts)
        warped = cv2.warpPerspective(np.array(txt_layer), mat, (w, h), flags=cv2.INTER_LANCZOS4)
        overlay = Image.fromarray(warped, mode="RGBA")
        base = Image.alpha_composite(base, overlay)
    else:
        base.paste(txt_layer, (max(0, x1 - pad), max(0, y1 - pad)), txt_layer)

    out_name = f"capas_txt_{uuid.uuid4().hex[:12]}.png"
    base.convert("RGB").save(OUTPUT_DIR / out_name, format="PNG")
    return {
        "output_url": f"/api/outputs/{out_name}",
        "filename": out_name,
        "width": w,
        "height": h,
    }


def _assets_meta_file(owner: str) -> Path:
    _ensure_dirs()
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(owner or "default"))
    return CAPAS_ASSETS_DIR / f"{safe}_assets.json"


def list_assets(owner: str) -> list[dict[str, Any]]:
    mf = _assets_meta_file(owner)
    if not mf.is_file():
        return []
    try:
        return json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return []


def extract_asset(owner: str, image_source: str, mask_b64: str, name: str = "Asset", project_id: str = "") -> dict[str, Any]:
    """Extrae la capa seleccionada como PNG RGBA con fondo transparente y la guarda como Asset."""
    path = _resolve_image_path(image_source)
    with Image.open(path) as im:
        orig = im.convert("RGBA")
    w, h = orig.size

    mask = _decode_mask_b64(mask_b64, (w, h))
    ys, xs = np.where(mask > 127)
    if len(xs) == 0:
        raise ValueError("La capa seleccionada no tiene píxeles visibles.")
    x1, y1, x2, y2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

    # Suavizar 1px los bordes de la máscara alpha para recorte limpio
    soft_alpha = cv2.GaussianBlur(mask[y1:y2, x1:x2], (3, 3), 0.6)
    crop_rgba = np.array(orig.crop((x1, y1, x2, y2)))
    crop_rgba[:, :, 3] = soft_alpha

    asset_id = f"ast_{uuid.uuid4().hex[:10]}"
    fname = f"{asset_id}.png"
    out_file = CAPAS_ASSETS_DIR / fname
    Image.fromarray(crop_rgba, mode="RGBA").save(out_file, format="PNG")

    entry = {
        "id": asset_id,
        "name": str(name or "Asset").strip()[:60] or "Asset",
        "filename": fname,
        "url": f"/api/inpaint-capas/assets/file/{fname}",
        "width": int(x2 - x1),
        "height": int(y2 - y1),
        "project_id": str(project_id or ""),
        "created_at": uuid.uuid1().hex[:8],
    }
    items = list_assets(owner)
    items.insert(0, entry)
    _assets_meta_file(owner).write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    return entry


def delete_asset(owner: str, asset_id: str) -> bool:
    items = list_assets(owner)
    kept = [a for a in items if a.get("id") != asset_id]
    if len(kept) == len(items):
        return False
    _assets_meta_file(owner).write_text(json.dumps(kept, indent=2, ensure_ascii=False), encoding="utf-8")
    return True


def insert_asset_into_layer(
    owner: str,
    image_source: str,
    mask_b64: str,
    asset_id: str,
    blend_ai: bool = True,
    protect_face: bool = True,
    face_masks_b64: list[str] | None = None,
    model_id: str = "",
    preclean: bool = False,
) -> dict[str, Any]:
    """Inserta un Asset RGBA transparente sobre el bbox de la capa seleccionada,
    con armonización opcional usando Qwen Image 2.1 Turbo local."""
    items = list_assets(owner)
    asset = next((a for a in items if a.get("id") == asset_id), None)
    if not asset:
        raise FileNotFoundError("Asset no encontrado.")
    asset_path = (CAPAS_ASSETS_DIR / Path(asset["filename"]).name).resolve()
    if not asset_path.is_file():
        raise FileNotFoundError("Archivo PNG del Asset no encontrado.")

    src_path = _resolve_image_path(image_source)
    with Image.open(src_path) as im:
        orig_rgba = im.convert("RGBA")
    w, h = orig_rgba.size

    raw_mask = _decode_mask_b64(mask_b64, (w, h))
    ys, xs = np.where(raw_mask > 127)
    if len(xs) == 0:
        raise ValueError("Selecciona una capa o pinta una zona donde insertar el Asset.")
    tx1, ty1, tx2, ty2 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    tw_box = max(16, tx2 - tx1)
    th_box = max(16, ty2 - ty1)

    with Image.open(asset_path) as aim:
        ast_img = aim.convert("RGBA")
    aw, ah = ast_img.size
    scale = min(tw_box / max(1, aw), th_box / max(1, ah)) * 1.05
    nw = max(8, int(round(aw * scale)))
    nh = max(8, int(round(ah * scale)))
    ast_resized = ast_img.resize((nw, nh), Image.Resampling.LANCZOS)

    px = tx1 + (tw_box - nw) // 2
    py = ty1 + (th_box - nh) // 2

    composed = orig_rgba.copy()
    composed.paste(ast_resized, (px, py), ast_resized)

    if not blend_ai:
        out_name = f"capas_ast_{uuid.uuid4().hex[:12]}.png"
        composed.convert("RGB").save(OUTPUT_DIR / out_name, format="PNG")
        return {"output_url": f"/api/outputs/{out_name}", "filename": out_name, "width": w, "height": h}

    # Construir máscara de unión entre destino y asset insertado para armonizar con Qwen
    ast_alpha = np.zeros((h, w), dtype=np.uint8)
    ax1, ay1 = max(0, px), max(0, py)
    ax2, ay2 = min(w, px + nw), min(h, py + nh)
    if ax2 > ax1 and ay2 > ay1:
        sx1, sy1 = ax1 - px, ay1 - py
        ast_np = np.array(ast_resized)[:, :, 3]
        ast_alpha[ay1:ay2, ax1:ax2] = ast_np[sy1:sy1 + (ay2 - ay1), sx1:sx1 + (ax2 - ax1)]

    union_mask = np.maximum(raw_mask, ast_alpha)
    tmp_comp_name = f"tmp_comp_{uuid.uuid4().hex[:8]}.png"
    tmp_comp_path = CAPAS_DIR / tmp_comp_name
    composed.convert("RGB").save(tmp_comp_path, format="PNG")
    try:
        return edit_layer_crop_stitch(
            image_source=str(tmp_comp_path),
            mask_b64=_encode_png_b64(union_mask),
            prompt=f"seamlessly integrate the {asset.get('name', 'object')} with realistic lighting, contact shadows and perspective, keep everything else identical",
            denoise=0.65,
            dilation=8,
            feather=10,
            protect_face=protect_face,
            face_masks_b64=face_masks_b64,
        )
    finally:
        tmp_comp_path.unlink(missing_ok=True)
