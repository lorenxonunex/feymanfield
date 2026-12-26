"""FeymanField Native LLM Planners (100% independent of Maestro).

Implements script & book planning natively inside FeymanField:
- plan_short_youtube(): YouTube Shorts / Long-form narration script + scene plan
- write_photo_video_script(): PhotoVideos narration script
- plan_kdp_book(): KDP children's/illustrated book outline + character anchor + illustration prompts

Uses OpenAI-compatible API (reading OPENAI_API_KEY from environment or engine config)
with clean JSON parsing and structured fallbacks.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from settings_store import load_private_settings


def _resolve_openai_key(engine_app_dir: Path | None = None) -> tuple[str, str, str]:
    api_key = str(os.environ.get("OPENAI_API_KEY") or "").strip()
    base_url = str(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
    default_model = ""
    config = load_private_settings()
    credentials = config.get("credentials") if isinstance(config.get("credentials"), dict) else {}
    services = config.get("agent") if isinstance(config.get("agent"), dict) else {}
    if not api_key:
        api_key = str(credentials.get("openai_api_key") or "").strip()
    remote_url = str(services.get("llm_remote_url") or "").strip()
    if remote_url and not os.environ.get("OPENAI_BASE_URL"):
        base_url = remote_url.rstrip("/")
    default_model = str(services.get("llm_model_id") or "").strip()
    return api_key, base_url, default_model


def _chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str = "gpt-4o-mini",
    engine_app_dir: Path | None = None,
    temperature: float = 0.7,
    max_tokens: int = 3500,
    timeout: int = 180,
    json_mode: bool = False,
) -> str:
    api_key, base_url, default_model = _resolve_openai_key(engine_app_dir)
    if not api_key:
        raise RuntimeError(
            "Falta OPENAI_API_KEY (en el entorno o en wgp_config.json) para ejecutar el planificador."
        )
    resolved_model = model or default_model or "gpt-4o-mini"
    if "generativelanguage.googleapis.com" in base_url.lower() and resolved_model.lower().startswith("gpt-"):
        resolved_model = default_model or "gemini-2.5-flash-lite"
    payload: dict[str, Any] = {
        "model": resolved_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req_data = json.dumps(payload).encode("utf-8")
    req_headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    last_exc: Exception | None = None
    for attempt in range(3):
        req = Request(
            f"{base_url}/chat/completions",
            data=req_data,
            method="POST",
            headers=req_headers,
        )
        try:
            with urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except HTTPError as exc:
            last_exc = exc
            if exc.code == 400 and json_mode and "response_format" in payload:
                payload.pop("response_format", None)
                req_data = json.dumps(payload).encode("utf-8")
                continue
            if exc.code in {429, 503, 504} and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise
    else:
        if last_exc:
            raise last_exc
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("El modelo LLM no devolvió respuestas.")
    return str(choices[0].get("message", {}).get("content") or "").strip()


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _extract_clip_plans_fallback(text: str) -> list[dict[str, Any]]:
    """Recover scene objects individually if the outer JSON was truncated or malformed."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    key_pos = cleaned.find('"clip_plans"')
    search_from = key_pos if key_pos != -1 else 0
    arr_start = cleaned.find("[", search_from)
    if arr_start == -1:
        return []
    decoder = json.JSONDecoder()
    items: list[dict[str, Any]] = []
    idx = arr_start + 1
    n = len(cleaned)
    while idx < n:
        while idx < n and cleaned[idx] in " \t\r\n,":
            idx += 1
        if idx >= n or cleaned[idx] == "]":
            break
        if cleaned[idx] != "{":
            next_obj = cleaned.find("{", idx)
            if next_obj == -1:
                break
            idx = next_obj
        try:
            obj, end_idx = decoder.raw_decode(cleaned, idx)
            if isinstance(obj, dict):
                items.append(obj)
            idx = end_idx
        except json.JSONDecodeError:
            next_obj = cleaned.find("{", idx + 1)
            if next_obj == -1:
                break
            idx = next_obj
    return items


def _unwrap_script_text(raw: str) -> str:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    if cleaned.startswith("{"):
        try:
            parsed = _extract_json(cleaned)
            val = parsed.get("script") or parsed.get("narration") or parsed.get("developed") or parsed.get("text")
            if isinstance(val, str) and val.strip():
                return val.strip()
        except Exception:
            m = re.search(r'"(?:script|narration|developed|text)"\s*:\s*"((?:\\.|[^"\\])*)"', cleaned)
            if m:
                try:
                    return json.loads(f'"{m.group(1)}"').strip()
                except Exception:
                    return m.group(1).replace("\\n", " ").replace('\\"', '"').strip()
    return cleaned


def plan_short_youtube(payload: dict[str, Any], *, engine_app_dir: Path | None = None) -> dict[str, Any]:
    idea = str(payload.get("idea") or "").strip()
    duration = int(payload.get("target_duration") or payload.get("duration") or 60)
    spoken_wps = float(payload.get("spoken_wps") or 2.45)
    target_words = max(35, int(round(duration * spoken_wps)))
    min_words = max(35, int(round(target_words * 0.90)))
    max_words = max(min_words + 20, int(round(target_words * 1.12)))
    existing_script = str(payload.get("script") or "").strip()
    adjust = bool(payload.get("adjust_duration") and existing_script)
    narration_only = bool(payload.get("narration_only"))
    model = str(payload.get("planner_model") or "gpt-4o-mini")

    target_scenes = int(payload.get("target_scenes") or 0)
    visual_context = str(payload.get("visual_context") or "").strip()

    scenes_only = bool(target_scenes > 0 and existing_script and not narration_only and not adjust)
    if scenes_only:
        user_msg = (
            f"Divide este guion en exactamente {target_scenes} escenas visuales cinematográficas para video.\n"
            f"Contexto visual: {visual_context or 'cinematográfico realista'}.\n"
            f"Guion:\n{existing_script}\n\n"
            f'Devuelve SOLO JSON válido (sin repetir el guion completo) con exactamente {target_scenes} elementos en "clip_plans": '
            f'{{"clip_plans": [{{"scene": 1, "title": "Scene title", "image_prompt": "detailed English still first-frame prompt (no motion verbs)", "video_prompt": "detailed English motion/camera prompt", "narration_excerpt": "short phrase"}}]}}'
        )
    elif adjust:
        cur_words = len(existing_script.split())
        delta_hint = (
            f"El borrador actual tiene {cur_words} palabras y es DEMASIADO CORTO; agrega al menos {max(30, target_words - cur_words)} palabras con hechos concretos, contexto histórico, ejemplos y transiciones fluidas."
            if cur_words < min_words else
            f"El borrador actual tiene {cur_words} palabras y es demasiado largo; recorta unas {max(20, cur_words - target_words)} palabras sin perder datos clave."
            if cur_words > max_words else
            f"Mantén la extensión entre {min_words} y {max_words} palabras."
        )
        user_msg = (
            f"Reescribe y ajusta este guion de narración para que dure aproximadamente {duration} segundos "
            f"(OBLIGATORIO: entre {min_words} y {max_words} palabras, ideal ~{target_words} palabras a {spoken_wps:.2f} palabras/seg). "
            f"{delta_hint} "
            f"Conserva el idioma original, el tono atractivo y entrega ÚNICAMENTE el texto narrado en español listo para locución "
            f"(sin JSON, sin clip_plans, sin acotaciones entre corchetes ni encabezados).\n\nGuion original:\n{existing_script}"
        )
    elif narration_only:
        user_msg = (
            f"Desarrolla un guion de narración atractivo para YouTube sobre esta idea: {idea}\n"
            f"Duración objetivo: {duration} segundos.\n"
            f"EXTENSIÓN OBLIGATORIA: escribe entre {min_words} y {max_words} palabras en español (apunta a ~{target_words} palabras a {spoken_wps:.2f} palabras/seg). "
            f"No resumas de más ni termines antes de tiempo; incluye datos concretos, contexto vívido y transiciones naturales.\n"
            f"Escribe fechas y años en palabras (ej. 'mil novecientos cuarenta y cinco'), nunca en dígitos.\n"
            f"Escribe en el mismo idioma de la idea y devuelve ÚNICAMENTE el texto narrado continuo listo para locución "
            f"(sin JSON, sin clip_plans, sin encabezados, sin viñetas ni corchetes)."
        )
    else:
        user_msg = (
            f"Desarrolla un guion de narración atractivo para YouTube sobre esta idea: {idea}\n"
            f"Duración objetivo: {duration} segundos (~{target_words} palabras a {spoken_wps:.2f} palabras/seg).\n"
            f"Escribe en el mismo idioma de la idea. Devuelve SOLO JSON válido con esta estructura:\n"
            f'{{"script": "texto narrado continuo sin encabezados ni corchetes", '
            f'"clip_plans": [{{"scene": 1, "image_prompt": "descripción visual estática en inglés", "video_prompt": "movimiento de cámara y acción en inglés", "narration_excerpt": "fragmento"}}]}}'
        )

    want_json = not (adjust or narration_only)
    raw = _chat_completion(
        [
            {"role": "system", "content": "Eres un guionista experto en narrativa audiovisual para YouTube."},
            {"role": "user", "content": user_msg},
        ],
        model=model,
        engine_app_dir=engine_app_dir,
        max_tokens=8192 if scenes_only else 4500,
        json_mode=want_json,
    )
    if adjust or narration_only:
        return {"script": _unwrap_script_text(raw), "clip_plans": [], "planner_model": model}

    def _parse_plans_payload(text: str) -> tuple[str, list[dict[str, Any]]]:
        try:
            parsed = _extract_json(text)
            parsed_script = _unwrap_script_text(str(parsed.get("script") or "")) or (existing_script if scenes_only else _unwrap_script_text(text))
            plans_list = parsed.get("clip_plans") if isinstance(parsed.get("clip_plans"), list) else []
            if not plans_list:
                plans_list = _extract_clip_plans_fallback(text)
            return parsed_script, plans_list
        except Exception:
            plans_list = _extract_clip_plans_fallback(text)
            return (existing_script if scenes_only else _unwrap_script_text(text)), plans_list

    script, raw_plans = _parse_plans_payload(raw)
    if scenes_only and not raw_plans:
        retry_msg = (
            f"Genera exactamente {target_scenes} escenas visuales cinematográficas en formato JSON para este guion.\n"
            f"Contexto visual: {visual_context or 'documental histórico realista'}.\n"
            f"Guion:\n{existing_script}\n\n"
            f'Responde ÚNICAMENTE con JSON válido: {{"clip_plans": [{{"scene": 1, "title": "Title", "image_prompt": "English still frame prompt", "video_prompt": "English camera motion prompt", "narration_excerpt": "phrase"}}]}}'
        )
        raw_retry = _chat_completion(
            [
                {"role": "system", "content": "Return ONLY valid JSON with a clip_plans array."},
                {"role": "user", "content": retry_msg},
            ],
            model=model,
            engine_app_dir=engine_app_dir,
            temperature=0.3,
            max_tokens=8192,
            json_mode=True,
        )
        script, raw_plans = _parse_plans_payload(raw_retry)

    clip_plans: list[dict[str, Any]] = []
    for idx, p in enumerate(raw_plans):
        if not isinstance(p, dict):
            continue
        img_p = str(p.get("image_prompt") or p.get("imagePrompt") or p.get("visual_prompt") or p.get("prompt") or "").strip()
        vid_p = str(p.get("video_prompt") or p.get("videoPrompt") or p.get("visual_prompt") or img_p).strip()
        narr = str(p.get("narration_excerpt") or p.get("narration") or "").strip()
        if not img_p:
            img_p = vid_p or f"Cinematic historical scene {idx + 1} for {idea[:80]}"
        if not vid_p:
            vid_p = f"{img_p}, slow cinematic camera movement"
        clip_plans.append({
            **p,
            "scene": idx + 1,
            "title": str(p.get("title") or f"Escena {idx + 1}"),
            "image_prompt": img_p,
            "video_prompt": vid_p,
            "narration_excerpt": narr,
        })
    if target_scenes > 0 and clip_plans:
        clip_plans = clip_plans[:target_scenes]
        while len(clip_plans) < target_scenes:
            base = dict(clip_plans[len(clip_plans) % len(clip_plans)])
            base["scene"] = len(clip_plans) + 1
            base["title"] = f"{base.get('title', 'Escena')} · detalle"
            clip_plans.append(base)
    return {"script": script, "clip_plans": clip_plans, "planner_model": model}


def write_photo_video_script(payload: dict[str, Any], *, engine_app_dir: Path | None = None) -> dict[str, Any]:
    idea = str(payload.get("idea") or "").strip()
    model = str(payload.get("planner_model") or "gpt-4o-mini")
    raw = _chat_completion(
        [
            {"role": "system", "content": "Eres un guionista documental y narrador audiovisual profesional."},
            {
                "role": "user",
                "content": (
                    f"Escribe un guion completo de narración documental (aprox. 8-10 minutos, ~1300-1500 palabras) "
                    f"para un video ilustrado con fotografías sobre el siguiente tema:\n{idea}\n\n"
                    f"Usa el mismo idioma del tema. Escribe solo la narración limpia en párrafos fluidos, "
                    f"sin encabezados, sin marcas de escena ni corchetes."
                ),
            },
        ],
        model=model,
        engine_app_dir=engine_app_dir,
        max_tokens=4096,
    )
    return {"script": raw, "enhanced": raw, "planner_model": model}


def plan_kdp_book(payload: dict[str, Any], *, engine_app_dir: Path | None = None) -> dict[str, Any]:
    theme_label = str(payload.get("theme_label") or payload.get("theme_en") or "adventure")
    age_group = str(payload.get("age_group") or "4-8")
    style_id = str(payload.get("style_id") or "storybook")
    language = str(payload.get("language") or "es")
    num_illustrations = max(4, min(32, int(payload.get("num_illustrations") or 10)))
    title = str(payload.get("title") or "").strip()
    idea = str(payload.get("idea") or "").strip()
    ref_image_path = str(payload.get("reference_image_path") or "").strip()
    model = str(payload.get("planner_model") or "gpt-4o-mini")

    prompt_text = (
        f"Plan a complete illustrated KDP book.\n"
        f"- Theme: {theme_label}\n"
        f"- Age group: {age_group}\n"
        f"- Visual style: {style_id}\n"
        f"- Story language: {language}\n"
        f"- Number of illustrations/pages: {num_illustrations}\n"
        f"- Requested title: {title or '(invent an engaging title)'}\n"
        f"- Idea: {idea or theme_label}\n\n"
        f'Return ONLY valid JSON with keys:\n'
        f'{{"title": "...", "subtitle": "...", "description": "...", '
        f'"character_anchor_en": "detailed consistent visual character/style description in English", '
        f'"cover_prompt_en": "rich English cover illustration prompt", '
        f'"scenes": [{{"page": 1, "title": "short title in {language}", "scene_en": "detailed English scene illustration prompt", "text": "story text in {language}"}}]}}'
    )

    user_content: Any = prompt_text
    if ref_image_path and Path(ref_image_path).is_file():
        b64 = base64.b64encode(Path(ref_image_path).read_bytes()).decode("ascii")
        ext = Path(ref_image_path).suffix.lstrip(".").lower() or "png"
        mime = "image/jpeg" if ext in {"jpg", "jpeg"} else f"image/{ext}"
        user_content = [
            {"type": "text", "text": prompt_text},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]

    raw = _chat_completion(
        [
            {"role": "system", "content": "You are an award-winning children's book author and art director. Always reply with strict JSON."},
            {"role": "user", "content": user_content},
        ],
        model=model,
        engine_app_dir=engine_app_dir,
        max_tokens=4096,
    )
    parsed = _extract_json(raw)
    if not isinstance(parsed, dict):
        raise RuntimeError("El planificador KDP no devolvió un JSON válido.")
    return parsed
