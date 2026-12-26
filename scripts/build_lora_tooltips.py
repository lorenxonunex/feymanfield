#!/usr/bin/env python3
"""Scan installed LoRAs + .civitai.json/.guide.md + custom descriptions to build frontend/lora-tooltips-data.json."""
from __future__ import annotations

import html
import os
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
LORAS_ROOTS = [
    Path(os.getenv("FEYMAN_ENGINE_LORAS_DIR", ROOT / "vendor" / "feyman-engine" / "app" / "loras")),
    ROOT / "data" / "extra_loras",
]
CUSTOM_FILE = ROOT / "data" / "lora_descriptions_custom.json"
OUT_FILE = ROOT / "frontend" / "lora-tooltips-data.json"

DEFAULT_CUSTOM = {
    "mmh3-fpov-000160.safetensors": {
        "title": "MiniMax H3 · Female POV (FPOV)",
        "base_model": "MiniMax H3",
        "description": "Cámara en primera persona (POV) desde el punto de vista femenino para videos en MiniMax H3.",
        "triggers": ["fpov", "first-person perspective pov video"],
        "weight": "0.7 – 1.0",
    },
    "mmh3-fpov-000160 (1).safetensors": {
        "title": "MiniMax H3 · Female POV (FPOV)",
        "base_model": "MiniMax H3",
        "description": "Cámara en primera persona (POV) desde el punto de vista femenino para videos en MiniMax H3.",
        "triggers": ["fpov", "first-person perspective pov video"],
        "weight": "0.7 – 1.0",
    },
    "mmh3-mpov.safetensors": {
        "title": "MiniMax H3 · Male POV (MPOV)",
        "base_model": "MiniMax H3",
        "description": "Cámara en primera persona (POV) desde el punto de vista masculino para videos en MiniMax H3.",
        "triggers": ["mpov", "first-person perspective pov video"],
        "weight": "0.7 – 1.0",
    },
    "inline-skin-lora-krea-2-raw.safetensors": {
        "title": "Krea 2 Realistic Skin Texture",
        "base_model": "Krea 2 RAW",
        "description": "Agrega textura realista de piel (poros visibles, vello fino, imperfecciones naturales). En Gonza Lomo Turbo úsalo suave para evitar ruido.",
        "triggers": ["inline-skin-lora", "detailed skin texture"],
        "weight": "0.45 – 0.60 (Turbo) · 0.7 – 1.0 (RAW)",
    },
    "realisticsnapshotkrea2v2.safetensors": {
        "title": "Realistic Snapshot (LoKr 1.56 GB)",
        "base_model": "Krea 2",
        "description": "Estética espontánea de foto real tomada con celular/cámara sin retoque. Al ser un LoKr grande, en Gonza Lomo conviene peso bajo.",
        "triggers": [],
        "weight": "0.30 – 0.45 (Turbo) · 0.6 – 0.8 (RAW)",
    },
    "asian_v2_kroma.safetensors": {
        "title": "NiceGirls UltraReal (Kroma Asian Edition)",
        "base_model": "Krea 2",
        "description": "Fotorrealismo editorial para retratos con rasgos asiáticos y textura natural de rostro.",
        "triggers": [],
        "weight": "0.5 – 0.8",
    },
    "krea2_identity_edit_v1_2_krea2-edit.safetensors": {
        "title": "Krea 2 Identity Edit v1.2",
        "base_model": "Krea 2 Edit",
        "description": "Conserva la identidad facial exacta de una imagen de referencia en ediciones Image2Image.",
        "triggers": [],
        "weight": "1.0 (automático en Image2Image)",
    },
    "krea2_identity_edit_v1_2.safetensors": {
        "title": "Krea 2 Identity Edit v1.2",
        "base_model": "Krea 2 Edit",
        "description": "Conserva la identidad facial exacta de una imagen de referencia en ediciones Image2Image.",
        "triggers": [],
        "weight": "1.0 (automático en Image2Image)",
    },
    "krea2-realism-v2_krea2.safetensors": {
        "title": "Krea 2 Realism V2 (LoKr)",
        "base_model": "Krea 2",
        "description": "Potenciador general de realismo fotográfico, luz natural y detalle fino para Krea 2.",
        "triggers": [],
        "weight": "0.4 – 0.7",
    },
    "krea2_realism_lora_krea2.safetensors": {
        "title": "Krea 2 Realism LoRA",
        "base_model": "Krea 2",
        "description": "Mejora el realismo fotográfico general y reduce el aspecto sintético en Krea 2.",
        "triggers": [],
        "weight": "0.5 – 0.8",
    },
}


def strip_html(raw: str) -> str:
    text = html.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 260:
        text = text[:257].rsplit(" ", 1)[0] + "..."
    return text


def main() -> None:
    if not CUSTOM_FILE.is_file():
        CUSTOM_FILE.parent.mkdir(parents=True, exist_ok=True)
        CUSTOM_FILE.write_text(json.dumps(DEFAULT_CUSTOM, ensure_ascii=False, indent=2), encoding="utf-8")
        custom = dict(DEFAULT_CUSTOM)
    else:
        try:
            loaded = json.loads(CUSTOM_FILE.read_text(encoding="utf-8"))
            custom = {**DEFAULT_CUSTOM, **{k.lower(): v for k, v in loaded.items()}}
        except Exception:
            custom = dict(DEFAULT_CUSTOM)

    catalog: dict[str, dict] = {}

    for root in LORAS_ROOTS:
        if not root.exists():
            continue
        for sf in root.rglob("*.safetensors"):
            key = sf.name.lower()
            if key in catalog:
                continue
            entry: dict = {
                "title": sf.stem.replace("_", " ").replace("-", " "),
                "base_model": sf.parent.name if sf.parent != root else "",
                "description": "",
                "triggers": [],
                "weight": "",
            }
            civitai = sf.with_suffix(".civitai.json")
            if civitai.is_file():
                try:
                    meta = json.loads(civitai.read_text(encoding="utf-8"))
                    m_name = ((meta.get("model") or {}).get("name") or meta.get("name") or "").strip()
                    v_name = str(meta.get("name") or "").strip()
                    if m_name:
                        entry["title"] = f"{m_name} ({v_name})" if (v_name and v_name.lower() not in m_name.lower()) else m_name
                    if meta.get("baseModel"):
                        entry["base_model"] = str(meta["baseModel"])
                    tw = meta.get("trainedWords") or []
                    if isinstance(tw, list):
                        entry["triggers"] = [str(w).strip() for w in tw if str(w).strip()][:8]
                    desc = strip_html(str(meta.get("description") or ((meta.get("model") or {}).get("description")) or ""))
                    if desc:
                        entry["description"] = desc
                except Exception:
                    pass

            guide = sf.with_suffix(".guide.md")
            if guide.is_file() and not entry["description"]:
                try:
                    lines = [ln.strip(" #*-") for ln in guide.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    if lines:
                        entry["description"] = strip_html(" ".join(lines[:3]))
                except Exception:
                    pass

            catalog[key] = entry

    # Overlay custom curated descriptions (always take priority)
    for k, v in custom.items():
        lk = k.lower()
        base = catalog.get(lk, {})
        catalog[lk] = {**base, **v}

    OUT_FILE.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated {len(catalog)} LoRA tooltip entries -> {OUT_FILE}")


if __name__ == "__main__":
    main()
