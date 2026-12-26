#!/usr/bin/env python3
"""FeymanField Qwen3-VL 4B Image-to-Prompt Worker.

Loads the local Qwen3-VL-4B-Instruct (Quanto INT8 language + BF16 vision tower,
tied lm_head) with zero downloads and generates high-precision, faithful image
recreation prompts.

Supports:
  --self-test           Validate local checkpoint assets and exit.
  --image <path> ...    Single-shot CLI inference.
  --daemon              Persistent JSON-line stdin/stdout server with idle
                        auto-exit so consecutive images run in ~2-4 seconds
                        and VRAM is completely released when idle or stopped.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import select
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

import torch
from PIL import Image, ImageOps


DEFAULT_CKPTS = Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app" / "ckpts"
DEFAULT_MODEL_DIR = DEFAULT_CKPTS / "Qwen3-VL-4B-Instruct"
DEFAULT_LANG_CKPT = DEFAULT_MODEL_DIR / "Qwen3-VL-4B-Instruct_quanto_bf16_int8.safetensors"
DEFAULT_VISION_CKPT = DEFAULT_CKPTS / "Qwen3-VL-4B-Instruct_vision_bf16.safetensors"


SYSTEM_PROMPTS = {
    "exact_image": (
        "You are an elite forensic visual prompt engineer specializing in exact image replication "
        "for state-of-the-art AI image generators (Flux, Qwen-Image, Z-Image, SDXL). "
        "Analyze every visible detail of the image with extreme precision and write a single, "
        "cohesive, natural-language generation prompt that reproduces the image as faithfully as possible. "
        "Include in exact detail: "
        "(1) Subject(s): exact apparent age, ethnicity/skin tone, face shape, eyes, eyebrows, nose, lips, "
        "hair color/length/parting/texture, facial expression, gaze direction, head tilt, body posture, and exact hand/finger placement; "
        "(2) Clothing & accessories: exact garment types, fabrics/textures, colors, fit, jewelry, glasses shape/frame color, hats, props held; "
        "(3) Environment & objects: exact setting, foreground items, midground, background furniture/decor/plants/architecture, spatial positions (left, right, center, foreground, background), and any visible text verbatim; "
        "(4) Camera & composition: shot type (close-up, medium shot, wide shot), camera angle/eye-level, framing, focal length look (e.g. 35mm, 50mm, 85mm), depth of field and bokeh; "
        "(5) Lighting & color: light direction, key/fill/rim lights, warmth/color temperature, shadows, reflections, color palette; "
        "(6) Photographic/artistic medium: photorealistic photograph, studio portrait, 3D render, anime, painting, film grain, sharpness, color grading. "
        "Output ONLY the final ready-to-use prompt as plain flowing prose with no preamble, no bullet points, no markdown, and no meta-commentary."
    ),
    "video_prompt": (
        "You are an elite AI video prompt director for MiniMax H3 and LTX-2.5. "
        "Analyze the image carefully and write a single cohesive video generation prompt that faithfully "
        "recreates the exact subject, face, hair, clothing, props, setting, lighting, color palette, and framing "
        "of the image, while adding subtle, realistic natural motion (gentle breathing, authentic micro-expressions, "
        "natural hand gestures, slight ambient movement, and smooth cinematic camera feel) that brings the scene to life "
        "without altering the subject's identity or environment. "
        "Output ONLY the final ready-to-use video prompt as plain prose with no preamble, no bullets, and no markdown."
    ),
    "structured": (
        "You are an elite forensic visual analyst and prompt engineer. "
        "Analyze the image with extreme accuracy and output a clean structured breakdown followed by a master prompt:\n"
        "SUJETO: (identidad visual, rasgos faciales, cabello, expresión, pose y manos)\n"
        "VESTIMENTA Y ACCESORIOS: (prendas, telas, colores, lentes, joyería, objetos)\n"
        "ESCENARIO Y OBJETOS: (primer plano, fondo, elementos a izquierda/derecha, texto visible)\n"
        "CÁMARA Y ENCUADRE: (tipo de plano, ángulo, lente aproximado, profundidad de campo)\n"
        "ILUMINACIÓN Y COLOR: (dirección de luz, temperatura, sombras, paleta)\n"
        "ESTILO: (fotografía real, estudio, cine, ilustración, textura)\n"
        "PROMPT FINAL: (un solo párrafo denso y exacto listo para copiar y generar la imagen)"
    ),
}


def build_user_instruction(mode: str, language: str, detail: str, extra_notes: str = "") -> str:
    lang_norm = (language or "en").strip().lower()
    detail_norm = (detail or "ultra").strip().lower()
    mode_norm = (mode or "exact_image").strip().lower()

    if mode_norm == "structured":
        lang_clause = (
            "Write all section labels in Spanish, and write the 'PROMPT FINAL' in English for maximum AI image accuracy."
            if lang_norm == "en"
            else "Escribe todas las secciones y el 'PROMPT FINAL' en español natural y preciso."
        )
    else:
        lang_clause = (
            "Write the entire prompt in vivid, precise English."
            if lang_norm == "en"
            else "Escribe todo el prompt en español natural, vívido y muy preciso."
        )

    if detail_norm == "fast":
        length_clause = "Keep it concise and punchy (90-140 words) while preserving all key visual details."
    else:
        length_clause = (
            "Be maximally thorough and exact (180-320 words) so an AI generator reproduces the exact face, "
            "clothes, props, layout, camera angle, and lighting."
        )

    extra = f" Additional user focus: {extra_notes.strip()}" if extra_notes and extra_notes.strip() else ""
    return f"Describe this image to recreate it as accurately as possible. {length_clause} {lang_clause}{extra}"


def get_free_vram_mb() -> int:
    try:
        import subprocess
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip().splitlines()
        if out:
            return int(float(out[0].strip()))
    except Exception:
        pass
    if not torch.cuda.is_available():
        return 0
    try:
        free_b, _ = torch.cuda.mem_get_info(0)
        return int(free_b // (1024 * 1024))
    except Exception:
        return 0


class Qwen3VLPromptEngine:
    def __init__(
        self,
        model_dir: Path = DEFAULT_MODEL_DIR,
        lang_ckpt: Path = DEFAULT_LANG_CKPT,
        vision_ckpt: Path = DEFAULT_VISION_CKPT,
        engine_app: Optional[Path] = None,
        device_pref: str = "auto",
    ) -> None:
        self.model_dir = Path(model_dir)
        self.lang_ckpt = Path(lang_ckpt)
        self.vision_ckpt = Path(vision_ckpt)
        self.engine_app = Path(engine_app) if engine_app else None
        self.device_pref = device_pref
        self.model = None
        self.processor = None
        self.device = torch.device("cpu")
        self.load_s = 0.0

    def load(self) -> Dict[str, Any]:
        if self.model is not None:
            return {"device": str(self.device), "load_s": self.load_s, "cached": True}

        t0 = time.perf_counter()
        if self.engine_app and str(self.engine_app) not in sys.path:
            sys.path.insert(0, str(self.engine_app))

        from mmgp import offload, quant_router
        from transformers import AutoConfig, AutoProcessor, Qwen3VLForConditionalGeneration

        try:
            from shared.kernels import int8_backend
            int8_backend.configure("triton", 1)
        except Exception:
            pass
        for _qh in ("shared.qtypes.int8_convrot", "shared.qtypes.scaled_fp8", "shared.qtypes.gguf"):
            try:
                quant_router.register_handler(_qh)
            except Exception:
                pass

        # Choose device safely: GPU if >= 6.0 GB free VRAM, else CPU so we never disturb active GPU renders.
        free_vram = get_free_vram_mb()
        if self.device_pref == "cpu":
            target_device = torch.device("cpu")
        elif self.device_pref == "cuda":
            target_device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
        else:
            target_device = torch.device("cuda:0" if (torch.cuda.is_available() and free_vram >= 6000) else "cpu")

        cfg = AutoConfig.from_pretrained(str(self.model_dir))
        cfg.architectures = ["Qwen3VLForConditionalGeneration"]
        cfg.tie_word_embeddings = True
        if hasattr(cfg, "text_config") and cfg.text_config is not None:
            tc = cfg.text_config
            tc.tie_word_embeddings = True
            # Normalize transformers 5.x `rope_parameters` -> transformers 4.57 `rope_scaling` / `rope_theta`
            rp = getattr(tc, "rope_parameters", None)
            if isinstance(rp, dict):
                if getattr(tc, "rope_theta", None) is None and "rope_theta" in rp:
                    tc.rope_theta = rp["rope_theta"]
                if not getattr(tc, "rope_scaling", None):
                    tc.rope_scaling = {
                        "mrope_interleaved": bool(rp.get("mrope_interleaved", True)),
                        "mrope_section": list(rp.get("mrope_section", [24, 20, 20])),
                        "rope_type": str(rp.get("rope_type", "default")),
                    }
            elif not getattr(tc, "rope_scaling", None):
                tc.rope_scaling = {"mrope_interleaved": True, "mrope_section": [24, 20, 20], "rope_type": "default"}
            if getattr(tc, "rope_theta", None) is None:
                tc.rope_theta = 5000000
        cfg._attn_implementation = "sdpa"

        with torch.device("cpu"), offload.init_empty_weights(include_buffers=False):
            model = Qwen3VLForConditionalGeneration(cfg)

        # 1) Load Quanto INT8/BF16 language weights + BF16 vision tower weights together into model.model
        offload.load_model_data(
            model.model,
            [str(self.lang_ckpt), str(self.vision_ckpt)],
            writable_tensors=False,
            default_dtype=torch.bfloat16,
        )

        # 2) Tie lm_head.weight to embed_tokens.weight (tie_word_embeddings=True in Qwen3-VL-4B-Instruct)
        emb_w = model.model.language_model.embed_tokens.weight
        model.lm_head.weight = torch.nn.Parameter(emb_w.data, requires_grad=False)
        model.eval()

        if target_device.type == "cuda":
            model.to(device=target_device)
        else:
            model.to(device="cpu")

        processor = AutoProcessor.from_pretrained(str(self.model_dir), extra_special_tokens={})
        if not getattr(processor, "chat_template", None):
            tpl_file = self.model_dir / "chat_template.jinja"
            if tpl_file.is_file():
                processor.chat_template = tpl_file.read_text(encoding="utf-8")
        # Cap image pixels for fast, crisp vision encoding (~1024x1024 max budget -> super fast + high detail)
        if hasattr(processor, "image_processor") and processor.image_processor is not None:
            ip = processor.image_processor
            if hasattr(ip, "min_pixels"):
                ip.min_pixels = 256 * 28 * 28
            if hasattr(ip, "max_pixels"):
                ip.max_pixels = 1024 * 28 * 28
            if hasattr(ip, "size") and isinstance(ip.size, dict):
                ip.size["shortest_edge"] = 256 * 28 * 28
                ip.size["longest_edge"] = 1024 * 28 * 28

        self.model = model
        self.processor = processor
        self.device = target_device
        self.load_s = round(time.perf_counter() - t0, 2)
        return {"device": str(self.device), "load_s": self.load_s, "cached": False, "free_vram_before_mb": free_vram}

    def unload(self) -> None:
        self.model = None
        self.processor = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    @torch.inference_mode()
    def describe(
        self,
        image_path: str,
        *,
        mode: str = "exact_image",
        language: str = "en",
        detail: str = "ultra",
        extra_notes: str = "",
        max_new_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        load_info = self.load()
        t_gen = time.perf_counter()

        p = Path(image_path)
        if not p.is_file():
            raise FileNotFoundError(f"Imagen no encontrada: {image_path}")

        with Image.open(p) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
            orig_w, orig_h = im.size
            # Resize overly huge inputs so vision tokenization stays fast (<1280px long edge)
            max_side = 1024 if (detail or "").lower() == "fast" else 1280
            if max(orig_w, orig_h) > max_side:
                scale = max_side / float(max(orig_w, orig_h))
                im = im.resize((max(64, int(round(orig_w * scale))), max(64, int(round(orig_h * scale)))), Image.LANCZOS)

        mode_key = (mode or "exact_image").strip().lower()
        sys_prompt = SYSTEM_PROMPTS.get(mode_key, SYSTEM_PROMPTS["exact_image"])
        user_text = build_user_instruction(mode_key, language, detail, extra_notes)

        messages = [
            {"role": "system", "content": [{"type": "text", "text": sys_prompt}]},
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": im},
                    {"type": "text", "text": user_text},
                ],
            },
        ]
        prompt_text = self.processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.processor(text=[prompt_text], images=[im], padding=True, return_tensors="pt")
        inputs = {k: (v.to(self.device) if torch.is_tensor(v) else v) for k, v in inputs.items()}

        if max_new_tokens is None:
            if mode_key == "structured":
                max_new_tokens = 620
            elif (detail or "").lower() == "fast":
                max_new_tokens = 240
            else:
                max_new_tokens = 460

        out_ids = self.model.generate(
            **inputs,
            max_new_tokens=int(max_new_tokens),
            do_sample=False,
            repetition_penalty=1.06,
            pad_token_id=self.processor.tokenizer.eos_token_id,
        )
        prompt_len = int(inputs["input_ids"].shape[1])
        gen_ids = out_ids[0, prompt_len:]
        prompt_out = self.processor.tokenizer.decode(gen_ids, skip_special_tokens=True).strip()

        # Clean stray quotes/code fences if any
        if prompt_out.startswith("```"):
            lines = prompt_out.splitlines()
            if len(lines) >= 2 and lines[-1].strip().startswith("```"):
                prompt_out = "\n".join(lines[1:-1]).strip()

        if self.device.type == "cuda":
            torch.cuda.synchronize()
        gen_s = round(time.perf_counter() - t_gen, 2)

        return {
            "ok": True,
            "prompt": prompt_out,
            "mode": mode_key,
            "language": language,
            "detail": detail,
            "model": "Qwen3-VL-4B-Instruct",
            "device": str(self.device),
            "load_s": load_info.get("load_s", 0.0),
            "cached": bool(load_info.get("cached", False)),
            "gen_s": gen_s,
            "tokens_out": int(gen_ids.numel()),
            "image_size": [orig_w, orig_h],
        }


def run_daemon(engine: Qwen3VLPromptEngine, idle_timeout_s: int = 180) -> None:
    # Isolate JSON-line protocol channel from any library prints (mmgp/triton/transformers)
    proto_out = sys.stdout
    sys.stdout = sys.stderr

    def send_json(obj: Dict[str, Any]) -> None:
        proto_out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proto_out.flush()

    send_json({"ready": True, "model": "Qwen3-VL-4B-Instruct"})
    last_activity = time.monotonic()

    while True:
        remaining = max(1.0, idle_timeout_s - (time.monotonic() - last_activity))
        rlist, _, _ = select.select([sys.stdin], [], [], min(remaining, 15.0))
        if not rlist:
            if (time.monotonic() - last_activity) >= idle_timeout_s:
                engine.unload()
                break
            continue

        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue

        last_activity = time.monotonic()
        try:
            req = json.loads(line)
        except Exception as exc:
            send_json({"ok": False, "error": f"JSON inválido: {exc}"})
            continue

        cmd = str(req.get("cmd") or "describe").strip().lower()
        if cmd == "ping":
            send_json({"ok": True, "pong": True, "loaded": engine.model is not None, "device": str(engine.device)})
            continue
        if cmd in ("unload", "quit", "exit"):
            engine.unload()
            send_json({"ok": True, "unloaded": True})
            if cmd in ("quit", "exit"):
                break
            continue

        try:
            res = engine.describe(
                str(req.get("image") or ""),
                mode=str(req.get("mode") or "exact_image"),
                language=str(req.get("language") or "en"),
                detail=str(req.get("detail") or "ultra"),
                extra_notes=str(req.get("extra_notes") or ""),
                max_new_tokens=req.get("max_new_tokens"),
            )
            send_json(res)
        except Exception as exc:
            send_json({"ok": False, "error": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser(description="FeymanField Qwen3-VL 4B Image-to-Prompt Worker")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--idle-timeout", type=int, default=180)
    parser.add_argument("--image", default="")
    parser.add_argument("--mode", default="exact_image")
    parser.add_argument("--language", default="en")
    parser.add_argument("--detail", default="ultra")
    parser.add_argument("--extra-notes", default="")
    parser.add_argument("--device", default="auto", choices=("auto", "cuda", "cpu"))
    parser.add_argument("--engine-app", default="")
    parser.add_argument("--ckpts", default=str(DEFAULT_CKPTS))
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parents[1]
    engine_app = Path(args.engine_app) if args.engine_app else (root_dir / "vendor" / "feyman-engine" / "app")
    ckpts = Path(args.ckpts)
    model_dir = ckpts / "Qwen3-VL-4B-Instruct"
    lang_ckpt = model_dir / "Qwen3-VL-4B-Instruct_quanto_bf16_int8.safetensors"
    vision_ckpt = ckpts / "Qwen3-VL-4B-Instruct_vision_bf16.safetensors"

    if args.self_test:
        checks = {
            "engine_app": engine_app.is_dir(),
            "model_dir": model_dir.is_dir(),
            "lang_ckpt": lang_ckpt.is_file(),
            "vision_ckpt": vision_ckpt.is_file(),
            "cuda_available": torch.cuda.is_available(),
            "free_vram_mb": get_free_vram_mb(),
        }
        print("SELF_TEST_OK", json.dumps(checks), flush=True)
        if not all(v for k, v in checks.items() if isinstance(v, bool) and k != "cuda_available"):
            sys.exit(1)
        return

    engine = Qwen3VLPromptEngine(
        model_dir=model_dir,
        lang_ckpt=lang_ckpt,
        vision_ckpt=vision_ckpt,
        engine_app=engine_app,
        device_pref=args.device,
    )

    if args.daemon:
        run_daemon(engine, idle_timeout_s=max(30, int(args.idle_timeout)))
        return

    if not args.image:
        raise ValueError("Debes proporcionar --image o --daemon.")
    res = engine.describe(
        args.image,
        mode=args.mode,
        language=args.language,
        detail=args.detail,
        extra_notes=args.extra_notes,
    )
    print(json.dumps(res, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
