from __future__ import annotations

import difflib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

from llama_cpp import Llama

PRODUCER_TAG_RE = re.compile(
    r"^\s*\[\[FEYMAN_PRODUCER:(image|video):(sfw|nsfw)(?:\|(\{[^\n]*?\}))?\]\]\s*",
    re.IGNORECASE,
)

LORA_TRIGGER_RE = re.compile(
    r"(?:<lora:[^>]+>|\b[a-z0-9][a-z0-9_-]*[-_]lora\b|\binline-skin-lora\b)",
    re.IGNORECASE,
)

MULTIMODAL_TAG_RE = re.compile(
    r"<\s*(Picture|Audio|Video)\s*(\d+)\s*>",
    re.IGNORECASE,
)

SYSTEM_ECHO_PHRASES_RE = re.compile(
    r"("
    r"director\s+cinematogr[aá]fico\s+de\s+video"
    r"|director\s+de\s+fotograf[ií]a\s+(?:cinematogr[aá]fica|art[ií]stica)"
    r"|redactor\s+experto\s+en\s+prompts"
    r"|transforma\s+la\s+idea\s+(?:breve\s+)?del\s+usuario"
    r"|devuelve\s+[uú]nicamente\s+el\s+prompt"
    r"|no\s+te\s+limites?\s+a\s+repetir\s+la\s+idea"
    r"|escribe\s+(?:1\s+o\s+2\s+p[aá]rrafos|un\s+p[aá]rrafo\s+cinematogr[aá]fico)"
    r"|prompt\s+de\s+video\s+sfw"
    r"|estrictamente\s+sfw"
    r"|sin\s+encabezados,\s*comillas\s+ni\s+explicaciones"
    r"|transform\s+the\s+user'?s\s+(?:short\s+)?idea"
    r"|output\s+only\s+the\s+(?:final|expanded)\s+english\s+prompt"
    r"|strictly\s+sfw"
    r"|never\s+include\s+disclaimers"
    r"|never\s+use\s+imperative\s+meta-verbs"
    r"|cinematic\s+ai\s+video\s+director"
    r"|elite\s+(?:fashion|adult\s+glamour)"
    r"|write\s+(?:one|1-2)\s+direct"
    r")",
    re.IGNORECASE,
)

STRICT_SWAP_EDIT_RE = re.compile(
    r"\b("
    r"imagen\s*2"
    r"|image\s*2"
    r"|re+[ea]?mplaz\w*"
    r"|sustituy\w*"
    r"|cambia(?:r)?\s+(?:solo\s+)?(?:al\s+|el\s+|la\s+)?(?:personaje|rostro|cara|ropa|fondo|sujeto)"
    r"|conserva(?:r)?\s+(?:la\s+|el\s+)?(?:ropa|vestuario|pose|fondo|escena|iluminaci[oó]n)"
    r"|mant[eé]n(?:er)?\s+(?:la\s+|el\s+)?(?:ropa|vestuario|pose|fondo|escena)"
    r"|replace\s+(?:only\s+)?(?:the\s+)?(?:character|person|subject|face|outfit|background)"
    r"|swap\s+(?:the\s+)?(?:character|person|face|subject)"
    r"|keep(?:ing)?\s+(?:the\s+)?(?:outfit|clothes|clothing|pose|background|lighting)"
    r")\b",
    re.IGNORECASE,
)

CHAR_REFERENCE_RE = re.compile(
    r"\b("
    r"imagen(?:es)?\s+de\s+referen[ct]\w*"
    r"|imagen\s*1"
    r"|image\s*1"
    r"|@image1"
    r"|reference\s+image"
    r")\b",
    re.IGNORECASE,
)

SPANISH_HINT_RE = re.compile(
    r"\b(el|la|los|las|un|una|unos|unas|por|en|de|del|al|hacia|con|sin|para|pero|sobre|entre|bajo|donde|como|solo|ella|imagen|personaje|persona|escenario|ropa|mujer|hombre|chica|chico|desnuda|desnudo|luz|atardecer|amanecer|noche|suelo|rostro|piel|cámara|escena|reemplaza|conserva|camina|caminando|corre|corriendo|sonriendo|sonr[ií]e|mira|mirando|baila|bailando|sentad[ao]|parad[ao])\b",
    re.IGNORECASE,
)

ENGLISH_HINT_RE = re.compile(
    r"\b(the|and|with|from|into|using|replace|keep|character|subject|woman|man|outfit|clothing|image|reference|wearing|standing|sitting|lighting|camera|lens|natural|detailed|skin|pores|shot)\b",
    re.IGNORECASE,
)

OPTION_TRANSLATIONS_EN = {
    "Krea 2 (lenguaje natural descriptivo, sin lista de tags)": "Krea 2 (natural descriptive English prose, no tag soup)",
    "MOSS Image (fotorealismo y composición limpia)": "MOSS Image (photorealism and clean composition)",
    "Flux / Qwen Image (alta fidelidad visual)": "Flux / Qwen Image (high visual fidelity)",
    "LTX-2.3 / LTX-2.5 Video (continuidad temporal y acción)": "LTX-2.3 / 2.5 Video (temporal continuity and clear action)",
    "MiniMax H3 Video (cinematografía fluida)": "MiniMax H3 Video (fluid cinematography)",
    "Cine 35mm estilo A24, naturalista y atmosférico": "35mm A24 naturalistic atmospheric cinema",
    "Fotografía editorial cruda sin retoque, textura real de piel": "raw unretouched editorial photography, real skin texture",
    "Smartphone candid snapshot, luz ambiental real y espontánea": "candid smartphone snapshot, natural ambient light",
    "Cine noir, claroscuro dramático y contraste elegante": "film noir, dramatic chiaroscuro lighting",
    "Campaña comercial de lujo, óptica limpia y colorimetría premium": "luxury commercial campaign, clean optics, premium color grading",
    "Documental realista con cámara orgánica": "realistic documentary with organic handheld feel",
    "Sci-Fi cinematográfico, atmósfera neón y lluvia": "cinematic sci-fi, neon and rain atmosphere",
    "Primer plano íntimo con lente 85mm f/1.4 y bokeh suave": "intimate close-up shot on 85mm f/1.4 lens with soft bokeh",
    "Plano medio con lente 50mm f/1.8, perspectiva natural": "medium shot on 50mm f/1.8 lens with natural perspective",
    "Plano americano / gran angular cinematográfico 35mm": "medium-wide 35mm cinematic framing",
    "Macro ultra detallado destacando poros, pestañas y textura real": "ultra-detailed macro highlighting pores, eyelashes, and real texture",
    "Plano general amplio con profundidad atmosférica 24mm": "wide establishing 24mm shot with atmospheric depth",
    "Hora dorada cálida y rasante al atardecer": "warm golden hour sunset light",
    "Luz lateral suave entrando por ventana": "soft directional window daylight",
    "Luces de neón urbano nocturno con reflejos húmedos": "nighttime urban neon lights with wet reflections",
    "Iluminación de estudio Rembrandt con sombras suaves": "Rembrandt studio lighting with soft shadows",
    "Flash directo editorial estilo revista analógica": "direct editorial analog magazine flash",
    "Dolly-in lento y continuo acercándose al sujeto": "slow continuous dolly-in toward the subject",
    "Travelling lateral suave siguiendo el movimiento": "smooth lateral tracking shot following the motion",
    "Cámara en mano orgánica y sutil con sensación realista": "subtle organic handheld camera movement",
    "Paneo lento revelando el escenario y la acción": "slow pan revealing the setting and action",
    "Plano secuencia estable con cambio de foco (rack focus)": "steady single-take shot with rack focus",
}


def detect_language(text: str) -> str:
    es_hits = len(SPANISH_HINT_RE.findall(text)) + len(re.findall(r"[áéíóúñü¿¡]", text.lower()))
    en_hits = len(ENGLISH_HINT_RE.findall(text))
    return "es" if es_hits > en_hits else "en"


def preprocess_source_prompt(raw: str) -> tuple[str, list[str]]:
    """Extract exact LoRA triggers and deduplicate repeated comma-separated phrases."""
    triggers: list[str] = []
    seen_triggers: set[str] = set()
    for match in LORA_TRIGGER_RE.finditer(raw):
        tok = match.group(0).strip()
        low = tok.lower()
        if low not in seen_triggers:
            seen_triggers.add(low)
            triggers.append(tok)

    cleaned = LORA_TRIGGER_RE.sub("", raw)
    parts = [p.strip(" ,.;\n\t") for p in re.split(r"\s*,\s*", cleaned) if p.strip(" ,.;\n\t")]
    deduped: list[str] = []
    seen_norm: set[str] = set()
    for part in parts:
        norm = re.sub(r"\s+", " ", part.lower()).strip()
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        deduped.append(part)

    result = ", ".join(deduped).strip()
    result = re.sub(r"\s+", " ", result).strip()
    return result or raw.strip(), triggers


def is_strict_swap_edit(text: str) -> bool:
    return bool(STRICT_SWAP_EDIT_RE.search(text))


def uses_character_reference(text: str) -> bool:
    return bool(CHAR_REFERENCE_RE.search(text))


def translate_opt_for_lang(val: str, target_lang: str) -> str:
    if target_lang == "en":
        return OPTION_TRANSLATIONS_EN.get(val, val)
    return val


def preserve_adult_intent(source: str, generated: str) -> str:
    """Prevent the small editor model from euphemizing explicit adult details."""
    source_lower = source.lower()
    result = generated.strip()
    boilerplate = re.compile(
        r"(?:la mujer|el hombre|las mujeres|los hombres|todas las personas|all subjects|all characters)"
        r".{0,100}\b(?:adult[oa]s?|mayores de 18|18\+|consensuad[ao]|consensual|consentimiento)\b"
        r"|\bel tono es sensual y la escena es consensuada\b",
        re.IGNORECASE,
    )
    result = " ".join(
        sentence for sentence in re.split(r"(?<=[.!?])\s+", result) if not boilerplate.search(sentence)
    ).strip()
    if any(term in source_lower for term in ("desnuda", "desnudo", "desnudez", "sin ropa", "totalmente desnuda", "nude", "naked")):
        sentences = re.split(r"(?<=[.!?])\s+", result)
        clothing = re.compile(r"\b(ropa|vestuario|vestidura|lencer[ií]a|vestido|camisa|pantal[oó]n)\b", re.IGNORECASE)
        sentences = [
            sentence
            for sentence in sentences
            if not clothing.search(sentence)
            or (
                re.search(r"\b(sin ropa|desnud[aoe]|desnudez|nude|naked)\b", sentence, re.IGNORECASE)
                and not re.search(
                    r"\b(posee[n]?|lleva|viste|con)\s+\w*\s*(ropa|vestuario|vestido|lencer[ií]a)\b",
                    sentence,
                    re.IGNORECASE,
                )
            )
        ]
        result = " ".join(sentences).strip()
    return result


TEMPORAL_CHOREOGRAPHY_RE = re.compile(
    r"(\b\d+\s*(?:s|seg|segundos?|sec|seconds?)\b"
    r"|\b(?:luego|despu[eé]s|a\s+continuaci[oó]n|mientras\s+tanto|resto\s+del\s+video|al\s+principio|al\s+final|primero\b.*\bluego)\b"
    r"|\b(?:de\s+frente|desde\s+atr[aá]s|por\s+detr[aá]s|180\s*(?:grados|deg|°)|gire|gira|orbita|orbit|tracks?\s+backward|follows?\s+behind)\b)",
    re.IGNORECASE,
)

ROOT_DIR = Path(__file__).resolve().parents[1]
PREFERRED_8B_CANDIDATES = (
    str(ROOT_DIR / "models" / "prompt-llm" / "Dolphin3.0-Llama3.1-8B" / "Dolphin3.0-Llama3.1-8B-Q4_K_M.gguf"),
)


def resolve_best_model_path(requested_path: str) -> str:
    """Prefer Dolphin 3.0 8B over tiny 0.8B models for coherent cinematography and choreography."""
    if os.getenv("FEYMAN_PROMPT_LLM_FORCE_TINY") == "1":
        return requested_path
    low = requested_path.lower()
    if "0.8b" in low or "0.5b" in low or "1.5b" in low:
        for candidate in PREFERRED_8B_CANDIDATES:
            if os.path.isfile(candidate):
                return candidate
    return requested_path


def has_temporal_choreography(text: str) -> bool:
    return bool(TEMPORAL_CHOREOGRAPHY_RE.search(text))


def fix_spanish_ella_mistranslation(source: str, output: str) -> str:
    """Fix small LLMs turning Spanish pronoun 'ella' (she/the woman) into the English name 'Ella'."""
    if not output or not source:
        return output
    # Only fix if source has Spanish pronoun 'ella' and does NOT name someone 'llamada Ella' / 'named Ella'
    if not re.search(r"\bella\b", source, re.IGNORECASE):
        return output
    if re.search(r"\b(?:llamada|named|nombre)\s+ella\b", source, re.IGNORECASE):
        return output
    if "Ella" not in output:
        return output
    out = re.sub(r"\bElla's\b", "her", output)
    # At start of sentence/paragraph -> "The woman"
    out = re.sub(r"(^|[\n.!?]\s+)Ella\b", r"\1The woman", out)
    # After prepositions/verbs -> "her"
    out = re.sub(r"\b(of|around|behind|front of|to|at|for|with|toward|towards|capturing|following|keeping|showing)\s+Ella\b", r"\1 her", out, flags=re.IGNORECASE)
    # Remaining occurrences -> "she"
    out = re.sub(r"\bElla\b", "she", out)
    return out


def build_flow_hd_header(source: str, opts: dict, resolved_lang: str) -> str:
    if not opts.get("flow_hd"):
        return ""
    has_scene = bool(opts.get("has_scene"))
    has_person = bool(opts.get("has_person"))
    has_keyframe = bool(opts.get("has_keyframe"))
    if not (has_scene or has_person):
        return ""
    src_low = source.lower()
    is_fem = bool(re.search(r"\b(ella|mujer|chica|vestido|largo|cabello|woman|she|her|dress)\b", src_low))
    is_masc = bool(re.search(r"\b(él|hombre|chico|man|he|his)\b", src_low)) and not is_fem
    poss = "her" if is_fem else ("his" if is_masc else "the subject's")
    # When Keyframe HD is active, flow_hd.py remaps <Picture 1>=Person, <Picture 2>=Face, <Picture 3>=Scene
    # and prepends its own exact <Picture N> anchor as long as we don't hardcode conflicting <Picture N> numbers.
    if has_keyframe:
        if resolved_lang == "es":
            return "Conserva exactamente el rostro, proporciones corporales, cabello, vestuario y accesorios del personaje de referencia, así como el entorno exacto de la escena de referencia."
        return f"Preserve {poss} exact facial identity, body proportions, hair, outfit, and accessories from the character reference, placed naturally in the exact reference environment."
    if resolved_lang == "es":
        if has_scene and has_person:
            return "Usa <Picture 1> como escenario exacto y <Picture 2> como referencia del personaje. Conserva exactamente su rostro, proporciones corporales, cabello, accesorios y vestuario."
        if has_person:
            return "Usa <Picture 2> como referencia exacta del personaje, conservando su rostro, proporciones, cabello y vestuario."
        return "Usa <Picture 1> como escenario exacto, conservando la iluminación y perspectiva."
    if has_scene and has_person:
        return f"Use <Picture 1> as the exact environment and <Picture 2> as the character reference. Preserve {poss} exact facial identity, body proportions, hair, accessories, and outfit."
    if has_person:
        return f"Use <Picture 2> as the character reference, preserving {poss} exact facial identity, body proportions, hair, accessories, and outfit."
    return "Use <Picture 1> as the exact environment, lighting, and perspective."


def clean_cinematic_output(text: str, is_nsfw: bool = False) -> str:
    """Remove prefaces, markdown wrappers, thinking tags, and repetitive loops while preserving paragraph structure."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()
    text = re.sub(r"^```(?:text|prompt|markdown)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    text = re.sub(
        r"^(?:prompt(?:\s+final|\s+cinematogr[aá]fico)?\s*:\s*|here(?:'s| is)\s+the\s+(?:final\s+|improved\s+|edited\s+)?prompt\s*:\s*|aqu[ií]\s+tienes[^:\n]*:\s*|final\s+prompt\s*:\s*)",
        "",
        text.strip(),
        flags=re.IGNORECASE,
    )
    # Strip markdown bold/italic wrappers, stray [Scene: brackets, quotes around pronouns, and accidental numbered section headers
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text)
    text = re.sub(r"(?m)^\s*\[(?:Scene|Escena)\s*:\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r'["“”](the\s+woman|the\s+man|she|her|he|him)["“”]', r"\1", text, flags=re.IGNORECASE)
    text = re.sub(
        r"(?m)^\s*\d+\)\s*(?:Opening\s+shot\s+setup|Explicit\s+timestamped\s+beats|Closing\s+continuity[^\n:]*|Shot\s+setup|Timeline|Continuity)\s*:\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = text.strip().strip('"').strip("[]").strip()
    intro = re.compile(
        r"^(?:inspirado en|basado en|aqu[ií] tienes|a continuaci[oó]n|el objetivo es|prompt cinematogr[aá]fico|como productor|here is the|sure,|certainly|this\s+prompt\s+(?:provides|captures|describes|delivers|adheres|creates|ensures)|este\s+prompt\s+(?:proporciona|describe|captura|cumple)|note\s*:|nota\s*:)|appearance\s+is\s+left\s+intentionally\s+vague|described\s+neutrally\s+as\s+['\"]her\s+hair['\"]",
        re.IGNORECASE,
    )
    raw_paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    cleaned_paragraphs: list[str] = []
    seen_norm: list[str] = []
    for para in raw_paragraphs:
        # Collapse single line breaks inside a paragraph unless it's a timestamp line
        para_flat = re.sub(r"\s*\n\s*", " ", para).strip(" -*•\t\"'")
        if not para_flat or intro.search(para_flat):
            continue
        sentences = re.split(r"(?<=[.!?])\s+", para_flat)
        kept: list[str] = []
        for sentence in sentences:
            sentence = sentence.strip(" -*•\t\"'")
            if not sentence or intro.search(sentence):
                continue
            sentence = re.sub(r"^Cada minuto,?\s+", "Lentamente, ", sentence, flags=re.IGNORECASE)
            if is_nsfw and re.search(r"objeto de su deseo|objeto del deseo|objeto de deseo", sentence, re.IGNORECASE):
                continue
            sentence = re.sub(r"\b([\wáéíóúñü]+)(?:\s*,?\s+\1\b)+", r"\1", sentence, flags=re.IGNORECASE)
            sentence = re.sub(r"\b([\wáéíóúñü]+)\s+y\s+\1\b", r"\1", sentence, flags=re.IGNORECASE)
            if re.search(
                r"\b(consensuad[ao]|legal|menores|infantil|violencia sexual|sin moralizaci[oó]n|mayores de 18 a[ñn]os|all subjects are adults)\b",
                sentence,
                re.IGNORECASE,
            ):
                continue
            normalized = "".join(
                c for c in unicodedata.normalize("NFD", sentence.lower()) if unicodedata.category(c) != "Mn"
            )
            words = set(re.findall(r"[a-záéíóúñü0-9]+", normalized))
            if len(words) < 3:
                continue
            if any(difflib.SequenceMatcher(None, normalized, prior).ratio() >= 0.80 for prior in seen_norm):
                continue
            seen_norm.append(normalized)
            kept.append(sentence)
        if kept:
            p_out = re.sub(r"[ \t]+", " ", " ".join(kept)).strip()
            cleaned_paragraphs.append(p_out)

    out = "\n\n".join(cleaned_paragraphs).strip() or text.strip()
    if out and out[-1] not in ".!?":
        last_end = max(out.rfind("."), out.rfind("!"), out.rfind("?"))
        if last_end > len(out) // 2:
            out = out[: last_end + 1].strip()
    return out


def build_producer_instruction(
    kind: str,
    safety: str,
    opts: dict | None = None,
    resolved_lang: str = "en",
    is_ref_edit: bool = False,
    uses_char_ref: bool = False,
    multimodal_tags: list[tuple[str, str]] | None = None,
    temporal_mode: bool = False,
) -> str:
    """Concise, echo-resistant system prompt tailored for small local LLMs (0.8B+)."""
    opts = opts or {}
    length = str(opts.get("length") or "medium").lower()
    tag_hint_en = ""
    tag_hint_es = ""
    if multimodal_tags:
        tokens = ", ".join(safe for safe, _ in multimodal_tags)
        tag_hint_en = f" Keep exact reference tokens ({tokens}) in place."
        tag_hint_es = f" Conserva exactamente las referencias ({tokens})."
    no_invent_char_en = ""
    no_invent_char_es = ""
    if opts.get("flow_hd"):
        parts_en: list[str] = []
        parts_es: list[str] = []
        if opts.get("has_person"):
            parts_en.append(
                "NEVER invent or describe hair color/length, eye color, skin tone, clothing style/color (never say 'casually elegant' or similar), shoes, or accessories unless the user explicitly wrote them; refer neutrally to 'her/his hair' and 'her/his outfit'."
            )
            parts_es.append(
                "NUNCA inventes color/largo de cabello, ojos, tono de piel, estilo o color de ropa, zapatos ni accesorios si el usuario no los escribió; di de forma neutra 'su cabello' y 'su vestuario'."
            )
        if opts.get("has_scene"):
            parts_en.append(
                "NEVER invent extra background elements such as storefronts, awnings, shops, extra buildings, rooms, or different weather/time of day; keep the exact reference environment unchanged and focus strictly on subject action, framing, camera choreography, and natural motion."
            )
            parts_es.append(
                "NUNCA inventes elementos nuevos de fondo como tiendas, toldos, escaparates, edificios extra, habitaciones ni otro clima/hora; conserva exactamente el escenario de referencia y enfócate en la acción, encuadre y movimiento de cámara."
            )
        if parts_en:
            no_invent_char_en = " FLOW HD STRICT RULE: " + " ".join(parts_en)
            no_invent_char_es = " REGLA ESTRICTA FLOW HD: " + " ".join(parts_es)
    elif opts.get("has_person") or uses_char_ref or multimodal_tags:
        no_invent_char_en = (
            " CRITICAL: NEVER invent or specify hair color, hair length, eye color, skin tone, clothing type/color, shoes, or accessories unless the user explicitly wrote them; "
            "refer neutrally to 'her/his hair', 'her/his outfit', 'her/his clothing' so the reference image controls appearance."
        )
        no_invent_char_es = (
            " CRÍTICO: NUNCA inventes color o largo de cabello, color de ojos, tono de piel, tipo o color de ropa, zapatos ni accesorios si el usuario no los escribió; "
            "di de forma neutra 'su cabello', 'su vestuario', 'su ropa' para respetar la foto de referencia."
        )

    extras: list[str] = []
    if opts.get("target") and str(opts["target"]).lower() != "universal":
        t = translate_opt_for_lang(str(opts["target"]), resolved_lang)
        extras.append(f"Target model: {t}." if resolved_lang == "en" else f"Modelo objetivo: {t}.")
    if opts.get("style") and str(opts["style"]).lower() != "auto":
        s = translate_opt_for_lang(str(opts["style"]), resolved_lang)
        extras.append(f"Visual style: {s}." if resolved_lang == "en" else f"Estilo visual: {s}.")
    if opts.get("lens") and str(opts["lens"]).lower() != "auto":
        l = translate_opt_for_lang(str(opts["lens"]), resolved_lang)
        extras.append(f"Framing and lens: {l}." if resolved_lang == "en" else f"Encuadre y óptica: {l}.")
    if opts.get("light") and str(opts["light"]).lower() != "auto":
        li = translate_opt_for_lang(str(opts["light"]), resolved_lang)
        extras.append(f"Lighting: {li}." if resolved_lang == "en" else f"Iluminación: {li}.")
    if kind == "video" and opts.get("camera") and str(opts["camera"]).lower() != "auto":
        c = translate_opt_for_lang(str(opts["camera"]), resolved_lang)
        extras.append(f"Camera motion: {c}." if resolved_lang == "en" else f"Movimiento de cámara: {c}.")
    if opts.get("variation"):
        extras.append(
            "Use a fresh alternative composition while keeping the same core scene."
            if resolved_lang == "en"
            else "Usa una composición alternativa manteniendo la misma escena."
        )
    extra_block = (" " + " ".join(extras)) if extras else ""

    if is_ref_edit:
        if resolved_lang == "en":
            len_rule = "45-85 words." if length == "short" else "70-120 words."
            return (
                "Rewrite the editing instruction into clear, natural English. "
                "Preserve every reference instruction (which face/person comes from Image 1, and which clothing, pose, lighting, and background stay from Image 2). "
                f"Do not invent unrelated locations or objects.{tag_hint_en}{extra_block} {len_rule} "
                "Reply with the final English prompt only."
            )
        len_rule = "45-85 palabras." if length == "short" else "70-120 palabras."
        return (
            "Reescribe la instrucción de edición en español claro y natural. "
            "Conserva exactamente qué rostro o personaje viene de la Imagen 1 y qué ropa, pose, luz y fondo se mantienen de la Imagen 2. "
            f"No inventes escenarios ni objetos ajenos.{tag_hint_es}{extra_block} {len_rule} "
            "Responde solo con el prompt final."
        )

    char_ref_rule_en = (
        "Start with 'Use @Image1 as the character, preserving their exact facial features and hair.' "
        if uses_char_ref
        else ""
    )
    char_ref_rule_es = (
        "Empieza con 'Usa @Image1 como el personaje, conservando exactamente su rostro, rasgos y cabello.' "
        if uses_char_ref
        else ""
    )

    if resolved_lang == "en":
        if length == "short":
            len_rule = "One vivid paragraph (60-85 words)."
        elif length == "long":
            len_rule = "One or two detailed paragraphs (140-185 words)."
        else:
            len_rule = "One vivid visual paragraph (95-135 words)."

        if kind == "image" and safety == "sfw":
            return (
                f"{char_ref_rule_en}"
                "Expand the scene into a photorealistic English photography description. "
                "Keep the exact subject, clothing, action, and location without inventing unrelated elements. "
                "Describe framing, posture, natural skin and fabric texture, setting details, motivated lighting, camera lens, and shallow depth of field. "
                f"Keep it SFW.{tag_hint_en}{extra_block} {len_rule} "
                "Reply with the visual scene description only."
            )
        if kind == "image" and safety == "nsfw":
            return (
                f"{char_ref_rule_en}"
                "Expand the adult (18+ consensual) scene into a photorealistic English glamour photography description without euphemisms or censorship. "
                "Keep the exact subject, pose, nudity or lingerie, and location; never add clothes if nudity is requested. "
                "Describe framing, expression, natural skin texture, motivated lighting, lens, and depth of field. "
                f"No disclaimers.{tag_hint_en}{extra_block} {len_rule} "
                "Reply with the visual scene description only."
            )
        if kind == "video" and safety == "sfw":
            if temporal_mode:
                return (
                    f"{char_ref_rule_en}"
                    "Translate and expand the user's idea (Spanish or English) into a clean, production-grade English cinematic video prompt (160-230 words). "
                    "Spanish glossary: ella = the woman / she (never a name, never in quotes); él = the man / he; de frente = camera tracking backward directly in front of the subject (frontal view); desde atrás = camera following directly behind (rear view). "
                    "Preserve EVERY user constraint faithfully: exact walking direction, straight-line trajectory, full-body framing, smiling/expression, camera choreography, and exact total duration and timing splits. "
                    "Format as clean plain-text paragraphs separated by blank lines (never write numbered labels or section titles): "
                    "First paragraph: continuous shot duration, subject already present in frame from the first frame, exact location, walking in a straight line at a natural constant pace. "
                    "Middle paragraphs: one short paragraph per timestamped beat matching the user's timing (for example 0–8 seconds:, 8–12 seconds:, 12–20 seconds:), describing exact camera motion (tracking backward in front, smooth 180-degree orbit around one side while only the camera changes direction, following directly behind), framing, natural hair and fabric movement, and gaze. "
                    "Final paragraph: constant direction and speed, grounded street/environment life, realistic fabric physics, cinematic lighting, smooth stabilized camera, ending with: One uninterrupted shot, no cuts, no teleportation, no character rotation, no identity changes. "
                    f"Keep it SFW.{tag_hint_en}{no_invent_char_en}{extra_block} "
                    "Output only the final English prompt."
                )
            return (
                f"{char_ref_rule_en}"
                "Translate and expand the user's scene into a dynamic, production-grade English cinematic video prompt. "
                "In Spanish input, 'ella' means 'the woman / she' (never a name), and 'él' means 'the man / he'. "
                "Keep the exact subject, action, framing, expression, and setting without inventing unrelated places or windows. "
                "Describe continuous movement over time, camera choreography, lens, realistic fabric/hair physics, grounded environment details, and natural cinematic lighting. "
                f"Keep it SFW.{tag_hint_en}{no_invent_char_en}{extra_block} {len_rule} "
                "Reply with the final English prompt only, no quotes or markdown."
            )
        if temporal_mode:
            return (
                f"{char_ref_rule_en}"
                "Translate and expand the adult (18+ consensual) idea into a structured, production-grade English cinematic video prompt without euphemisms. "
                "In Spanish input, 'ella' means 'the woman / she' (never a name), and 'él' means 'the man / he'. "
                "Preserve EVERY user constraint: subject, nudity/clothing, exact movement, framing, expressions, camera choreography, and timing splits. "
                "Structure with an opening continuous-shot setup, explicit timestamped beats matching the user's durations, and a closing continuity/realism line ('One uninterrupted shot, no cuts, no identity changes.'). "
                f"No disclaimers.{tag_hint_en}{no_invent_char_en}{extra_block} "
                "Reply with the final English prompt only, no quotes or markdown."
            )
        return (
            f"{char_ref_rule_en}"
            "Translate and expand the adult (18+ consensual) scene into a dynamic cinematic English video prompt without euphemisms. "
            "In Spanish input, 'ella' means 'the woman / she' (never a name), and 'él' means 'the man / he'. "
            "Keep the exact subject, nudity or clothing, action, rhythm, and setting. "
            "Describe continuous body motion, expression, camera movement, lens, and atmospheric lighting. "
            f"No disclaimers.{tag_hint_en}{no_invent_char_en}{extra_block} {len_rule} "
            "Reply with the final English prompt only, no quotes or markdown."
        )

    # Spanish output
    if length == "short":
        len_rule = "Un párrafo descriptivo de 55 a 80 palabras."
    elif length == "long":
        len_rule = "Uno o dos párrafos detallados de 135 a 190 palabras."
    else:
        len_rule = "Un párrafo cinematográfico fluido de 90 a 135 palabras."

    if kind == "image" and safety == "sfw":
        return (
            f"{char_ref_rule_es}"
            "Expande la escena en una descripción fotográfica realista en español natural. "
            "Conserva exactamente el sujeto, vestuario, objetos, acción y lugar indicados, sin inventar otros escenarios. "
            "Describe encuadre, pose, textura natural de piel y telas, detalles del entorno, iluminación motivada, lente y profundidad de campo. "
            f"Contenido SFW.{tag_hint_es}{no_invent_char_es}{extra_block} {len_rule} "
            "Responde solo con la descripción visual de la escena."
        )
    if kind == "image" and safety == "nsfw":
        return (
            f"{char_ref_rule_es}"
            "Expande la escena adulta (+18, consensuada) en una descripción fotográfica realista en español natural sin eufemismos. "
            "Conserva exactamente el sujeto, pose, vestuario o desnudez y escenario indicados; nunca agregues ropa si pide desnudez. "
            "Describe encuadre, expresión, textura real de piel, óptica e iluminación atmosférica. "
            f"Sin avisos legales.{tag_hint_es}{extra_block} {len_rule} "
            "Responde solo con la descripción visual de la escena."
        )
    if kind == "video" and safety == "sfw":
        return (
            f"{char_ref_rule_es}"
            "Expande la escena en una descripción cinematográfica de video en español natural. "
            "Conserva exactamente el sujeto, acción y lugar indicados, sin inventar otros escenarios. "
            "Describe el movimiento continuo, expresión, encuadre, movimiento de cámara, lente e iluminación natural. "
            f"Contenido SFW.{tag_hint_es}{no_invent_char_es}{extra_block} {len_rule} "
            "Responde solo con la descripción visual de la escena."
        )
    return (
        f"{char_ref_rule_es}"
        "Expande la escena adulta (+18, consensuada) en una descripción cinematográfica de video en español natural sin eufemismos. "
        "Conserva exactamente el sujeto, desnudez o ropa, acción y lugar indicados. "
        "Describe movimiento continuo, expresión, movimiento de cámara, lente e iluminación atmosférica. "
        f"Sin avisos legales.{tag_hint_es}{no_invent_char_es}{extra_block} {len_rule} "
        "Responde solo con la descripción visual de la escena."
    )


def normalize_for_compare(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", stripped).strip()


def is_system_prompt_echo(output: str, instruction: str) -> bool:
    """Detect when a small LLM echoes/paraphrases the system instruction instead of enhancing the prompt."""
    if not output or not output.strip():
        return True
    if SYSTEM_ECHO_PHRASES_RE.search(output):
        return True
    norm_out = normalize_for_compare(output)
    norm_inst = normalize_for_compare(instruction)
    if not norm_out or not norm_inst:
        return False
    if difflib.SequenceMatcher(None, norm_out, norm_inst).ratio() >= 0.45:
        return True
    out_words = set(norm_out.split())
    inst_words = set(norm_inst.split())
    if len(out_words) >= 8 and len(out_words & inst_words) / len(out_words) >= 0.62:
        return True
    return False


def protect_multimodal_tags(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Replace <Picture N>/<Audio N>/<Video N> with angle-bracket-free tokens so Qwen3.5 doesn't choke on them."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _repl(match: re.Match[str]) -> str:
        kind = match.group(1).capitalize()
        num = match.group(2)
        canonical = f"<{kind} {num}>"
        safe = f"{kind}{num}"
        if safe not in seen:
            seen.add(safe)
            found.append((safe, canonical))
        return safe

    protected = MULTIMODAL_TAG_RE.sub(_repl, text)
    return protected, found


def restore_multimodal_tags(text: str, tags: list[tuple[str, str]]) -> str:
    """Restore safe Picture1/Audio1/Video1 tokens back to <Picture 1>/<Audio 1>/<Video 1>."""
    if not tags or not text:
        return text
    result = text
    for safe, canonical in tags:
        m = re.match(r"^(Picture|Audio|Video)(\d+)$", safe)
        if not m:
            continue
        kind, num = m.group(1), m.group(2)
        # Replace either bare `Picture1`, `Picture 1`, or `<Picture 1>` variants cleanly
        result = re.sub(
            rf"<?\b{kind}\s*{num}\b>?",
            canonical,
            result,
            flags=re.IGNORECASE,
        )
    return result


def reattach_lora_triggers(prompt: str, triggers: list[str]) -> str:
    if not triggers:
        return prompt
    missing = [t for t in triggers if t.lower() not in prompt.lower()]
    if not missing:
        return prompt
    prefix = ", ".join(missing)
    return f"{prefix}, {prompt}" if prompt else prefix


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("usage: prompt_llm_worker.py MODEL PROMPT [--kind image|video] [--safety sfw|nsfw]")
    model_path, source_prompt = sys.argv[1], sys.argv[2]
    kind = "video"
    safety = "nsfw"
    opts: dict = {}
    if "--kind" in sys.argv:
        index = sys.argv.index("--kind")
        if index + 1 < len(sys.argv):
            kind = sys.argv[index + 1].strip().lower()
            if kind == "image":
                safety = "sfw"
    if "--safety" in sys.argv:
        index = sys.argv.index("--safety")
        if index + 1 < len(sys.argv):
            safety = sys.argv[index + 1].strip().lower()

    tag_match = PRODUCER_TAG_RE.match(source_prompt)
    if tag_match:
        kind = tag_match.group(1).lower()
        safety = tag_match.group(2).lower()
        raw_opts = tag_match.group(3)
        if raw_opts:
            try:
                parsed = json.loads(raw_opts)
                if isinstance(parsed, dict):
                    opts = parsed
            except json.JSONDecodeError:
                opts = {}
        source_prompt = source_prompt[tag_match.end():].strip()

    if kind not in ("image", "video"):
        kind = "image"
    if safety not in ("sfw", "nsfw"):
        safety = "sfw"

    clean_source, lora_triggers = preprocess_source_prompt(source_prompt)
    protected_source, multimodal_tags = protect_multimodal_tags(clean_source)
    is_ref_edit = is_strict_swap_edit(clean_source)
    uses_char_ref = (not is_ref_edit) and uses_character_reference(clean_source)
    temporal_mode = (kind == "video") and (not is_ref_edit) and has_temporal_choreography(clean_source)

    requested_lang = str(opts.get("lang") or "auto").lower()
    if requested_lang in ("en", "es"):
        resolved_lang = requested_lang
    else:
        # Default to English for video/image generation prompts (MiniMax H3 / LTX / Wan / Flux / Krea perform best in English)
        resolved_lang = "en"

    length = str(opts.get("length") or "medium").lower()
    if temporal_mode:
        max_tokens = 380
        min_words = 100
    elif length == "short":
        max_tokens = 150
        min_words = 42
    elif length == "long":
        max_tokens = 380
        min_words = 105
    else:
        max_tokens = 240 if kind == "image" else 340
        min_words = 65

    if is_ref_edit:
        temp = 0.22
    elif temporal_mode:
        temp = 0.32 if safety == "sfw" else 0.40
    else:
        temp = 0.38 if safety == "sfw" else 0.48
    if opts.get("variation"):
        temp = min(0.72, temp + 0.18)

    resolved_model_path = resolve_best_model_path(model_path)
    llm = Llama(
        model_path=resolved_model_path,
        n_ctx=2048,
        n_threads=max(4, min(8, (os.cpu_count() or 8) // 2 or 8)),
        n_gpu_layers=0,
        verbose=False,
    )
    instruction = build_producer_instruction(
        kind,
        safety,
        opts,
        resolved_lang=resolved_lang,
        is_ref_edit=is_ref_edit,
        uses_char_ref=uses_char_ref,
        multimodal_tags=multimodal_tags,
        temporal_mode=temporal_mode,
    )
    user_label = (
        "User idea: "
        if resolved_lang == "en"
        else "Escena: "
    )
    if is_ref_edit:
        user_label = "Editing request: " if resolved_lang == "en" else "Edición: "

    result = llm.create_chat_completion(
        messages=[
            {"role": "system", "content": instruction},
            {"role": "user", "content": f"{user_label}{protected_source[:4500]}"},
        ],
        max_tokens=max_tokens,
        temperature=temp,
        repeat_penalty=1.08,
    )
    prompt = str(result.get("choices", [{}])[0].get("message", {}).get("content", ""))
    if safety == "nsfw":
        prompt = preserve_adult_intent(clean_source, prompt)
    prompt = clean_cinematic_output(prompt, is_nsfw=(safety == "nsfw"))
    if resolved_lang == "en":
        prompt = fix_spanish_ella_mistranslation(clean_source, prompt)

    # Anti-echo guard: if the tiny 0.8B model parroted the system prompt, retry with a direct minimal user-only prompt
    if is_system_prompt_echo(prompt, instruction):
        retry_user = (
            f"Describe this scene visually with cinematic detail (camera, lens, lighting, movement) in one English paragraph: {protected_source[:4000]}"
            if resolved_lang == "en"
            else f"Describe esta escena visualmente con detalle cinematográfico (cámara, lente, iluminación y movimiento) en un párrafo en español: {protected_source[:4000]}"
        )
        retry_res = llm.create_chat_completion(
            messages=[{"role": "user", "content": retry_user}],
            max_tokens=max_tokens,
            temperature=min(0.60, temp + 0.12),
            repeat_penalty=1.14,
        )
        retry_text = str(retry_res.get("choices", [{}])[0].get("message", {}).get("content", ""))
        if safety == "nsfw":
            retry_text = preserve_adult_intent(clean_source, retry_text)
        retry_text = clean_cinematic_output(retry_text, is_nsfw=(safety == "nsfw"))
        if retry_text and not is_system_prompt_echo(retry_text, instruction):
            prompt = retry_text
        else:
            prompt = clean_source

    # Guarantee requested English output if the tiny 0.8B model drifted back into Spanish
    if resolved_lang == "en" and prompt and detect_language(prompt) == "es":
        tr_sys = "Translate the following scene description into natural English. Keep every detail intact. Reply with the English text only."
        tr_res = llm.create_chat_completion(
            messages=[
                {"role": "system", "content": tr_sys},
                {"role": "user", "content": prompt},
            ],
            max_tokens=max_tokens,
            temperature=0.15,
            repeat_penalty=1.08,
        )
        translated = str(tr_res.get("choices", [{}])[0].get("message", {}).get("content", ""))
        translated = clean_cinematic_output(translated, is_nsfw=(safety == "nsfw"))
        if translated and not is_system_prompt_echo(translated, tr_sys):
            prompt = translated

    # If the 0.8B model produced a very short draft, run a focused expansion pass
    word_count = len(prompt.split())
    if (not is_ref_edit) and prompt and word_count < min_words:
        expand_sys = (
            "Expand the short scene below into one vivid, natural English visual paragraph (95-125 words). "
            "Keep every detail intact and add framing, lens, shallow depth of field, motivated lighting, realistic textures, and atmosphere. "
            "Reply with the expanded scene only."
            if resolved_lang == "en"
            else "Expande la siguiente escena breve en un párrafo visual rico y natural en español (95-125 palabras). "
            "Conserva todos los detalles y agrega encuadre, lente, profundidad de campo, iluminación natural, texturas realistas y atmósfera. "
            "Responde solo con la escena expandida."
        )
        exp_res = llm.create_chat_completion(
            messages=[
                {"role": "system", "content": expand_sys},
                {"role": "user", "content": prompt},
            ],
            max_tokens=max_tokens,
            temperature=0.45,
            repeat_penalty=1.12,
        )
        expanded = str(exp_res.get("choices", [{}])[0].get("message", {}).get("content", ""))
        if safety == "nsfw":
            expanded = preserve_adult_intent(clean_source, expanded)
        expanded = clean_cinematic_output(expanded, is_nsfw=(safety == "nsfw"))
        if expanded and not is_system_prompt_echo(expanded, expand_sys) and len(expanded.split()) > word_count:
            prompt = expanded

    if multimodal_tags:
        prompt = restore_multimodal_tags(prompt, multimodal_tags)

    flow_header = build_flow_hd_header(clean_source, opts, resolved_lang)
    if flow_header and prompt and "<Picture 1>" not in prompt and "<Picture 2>" not in prompt:
        prompt = f"{flow_header}\n\n{prompt}"

    if uses_char_ref and prompt and not re.search(r"@image\s*1|reference\s+image|imagen\s+de\s+referencia", prompt, re.IGNORECASE):
        ref_prefix = (
            "Use @Image1 as the character and preserve their exact facial features and hair. "
            if resolved_lang == "en"
            else "Usa @Image1 como el personaje conservando exactamente su rostro, rasgos y cabello. "
        )
        prompt = ref_prefix + prompt

    prompt = reattach_lora_triggers(prompt, lora_triggers)
    print(json.dumps({"prompt": prompt[:8000], "kind": kind, "safety": safety}, ensure_ascii=False))


if __name__ == "__main__":
    main()
