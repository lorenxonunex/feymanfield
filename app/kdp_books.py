"""Amazon KDP Children's Coloring Book Generator for FeymanField.

Handles KDP print-ready specifications (300 DPI, trim sizes, bleed, dynamic
gutter margins, spine width formula, ISBN barcode safe zone), OpenCV/Pillow
black-and-white line-art cleanup, sequential Feyman Engine Qwen Image generation,
single-page regeneration, and full KDP PDF export (interior + wrap-around cover).
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote
from urllib.request import Request, urlopen

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

DPI = 300
SPINE_PER_PAGE_BW_WHITE_IN = 0.002252  # Official Amazon KDP 55 lb white B&W paper
KDP_BLEED_IN = 0.125
KDP_MIN_PAGES = 24
KDP_SPINE_TEXT_MIN_PAGES = 79

KDP_THEMES: list[dict[str, str]] = [
    {"id": "dinosaurs", "label_es": "Dinosaurios", "label_en": "Dinosaurs", "en": "friendly dinosaurs in prehistoric nature"},
    {"id": "farm_animals", "label_es": "Animales de granja", "label_en": "Farm Animals", "en": "cute farm animals on a sunny farm"},
    {"id": "jungle_animals", "label_es": "Animales de la selva", "label_en": "Jungle Animals", "en": "playful jungle and safari animals"},
    {"id": "ocean", "label_es": "Océano y animales marinos", "label_en": "Ocean & Sea Creatures", "en": "friendly underwater sea creatures and coral reefs"},
    {"id": "space", "label_es": "Espacio y planetas", "label_en": "Space & Planets", "en": "outer space rockets, cute astronauts, planets, and stars"},
    {"id": "unicorns", "label_es": "Unicornios y fantasía", "label_en": "Unicorns & Magic", "en": "magical unicorns, rainbows, castles, and fairy-tale friends"},
    {"id": "vehicles", "label_es": "Autos, camiones y trenes", "label_en": "Cars, Trucks & Trains", "en": "cars, monster trucks, fire engines, airplanes, and trains"},
    {"id": "robots", "label_es": "Robots divertidos", "label_en": "Friendly Robots", "en": "cute friendly robots building, playing, and exploring"},
    {"id": "princesses", "label_es": "Princesas y castillos", "label_en": "Princesses & Castles", "en": "cheerful princesses, royal castles, gardens, and friendly dragons"},
    {"id": "nature", "label_es": "Naturaleza y estaciones", "label_en": "Nature & Seasons", "en": "flowers, butterflies, forest animals, and the four seasons"},
    {"id": "professions", "label_es": "Profesiones y oficios", "label_en": "Community Helpers & Jobs", "en": "kids as firefighters, doctors, chefs, astronauts, and artists"},
    {"id": "mandalas_kids", "label_es": "Mandalas infantiles fáciles", "label_en": "Easy Kids Mandalas", "en": "simple symmetrical kids mandalas with stars, hearts, and cute animals"},
    {"id": "christmas", "label_es": "Navidad", "label_en": "Christmas", "en": "festive Christmas scenes, Santa, reindeer, snowmen, and gifts"},
    {"id": "halloween", "label_es": "Halloween amigable", "label_en": "Cute Halloween", "en": "cute friendly Halloween pumpkins, smiling ghosts, and playful cats"},
    {"id": "custom", "label_es": "Tema personalizado…", "label_en": "Custom Theme…", "en": "custom children's theme"},
]

KDP_AGE_PROFILES: dict[str, dict[str, str]] = {
    "2-4": {
        "label_es": "2–4 años (Trazos muy gruesos · 1 figura grande)",
        "label_en": "Ages 2–4 (Extra Bold · 1 Big Subject)",
        "badge_es": "Edades 2–4",
        "badge_en": "Ages 2–4",
        "line_rules": (
            "ultra-simple minimal line art, ONE single very large centered subject, "
            "extra-thick bold black outlines, huge simple shapes, minimal empty background, "
            "zero tiny details"
        ),
    },
    "4-6": {
        "label_es": "4–6 años (Trazos gruesos · Escena simple)",
        "label_en": "Ages 4–6 (Bold Lines · Simple Scene)",
        "badge_es": "Edades 4–6",
        "badge_en": "Ages 4–6",
        "line_rules": (
            "simple bold line art, thick clean bold black outlines, "
            "one main subject with 2 or 3 simple background elements, "
            "large open white spaces, friendly rounded shapes"
        ),
    },
    "6-8": {
        "label_es": "6–8 años (Trazos medios · Escena divertida)",
        "label_en": "Ages 6–8 (Medium Lines · Fun Scene)",
        "badge_es": "Edades 6–8",
        "badge_en": "Ages 6–8",
        "line_rules": (
            "clean crisp medium-bold black outlines, "
            "lively scene with fun environment details and clear open areas"
        ),
    },
    "8-12": {
        "label_es": "8–12 años (Trazos finos · Escena detallada)",
        "label_en": "Ages 8–12 (Fine Lines · Detailed Scene)",
        "badge_es": "Edades 8–12",
        "badge_en": "Ages 8–12",
        "line_rules": (
            "crisp detailed black ink line art, "
            "rich adventure scene with interesting patterns and clear unshaded regions"
        ),
    },
}

KDP_STYLES: dict[str, dict[str, str]] = {
    "bold-easy": {
        "label_es": "Clásico infantil (Bold & Easy)",
        "label_en": "Bold & Easy Classic",
        "prompt": "bold and easy modern coloring page style, rounded friendly vector-like ink lines",
    },
    "kawaii": {
        "label_es": "Kawaii / Tierno",
        "label_en": "Cute Kawaii",
        "prompt": "adorable kawaii illustration line art style, big happy eyes, rounded shapes",
    },
    "cartoon": {
        "label_es": "Cartoon divertido",
        "label_en": "Playful Cartoon",
        "prompt": "playful expressive storybook cartoon line art style, joyful characters",
    },
    "classic": {
        "label_es": "Ilustración clásica de cuento",
        "label_en": "Classic Storybook Line Art",
        "prompt": "classic storybook ink illustration style, clean hand-drawn contours",
    },
}

KDP_TRIM_SIZES: dict[str, dict[str, Any]] = {
    "8.5x11": {
        "label": "8.5 × 11 in (Estándar colorear KDP)",
        "width_in": 8.5,
        "height_in": 11.0,
        "gen_resolution": "1024x1280",
    },
    "8.5x8.5": {
        "label": "8.5 × 8.5 in (Cuadrado infantil KDP)",
        "width_in": 8.5,
        "height_in": 8.5,
        "gen_resolution": "1024x1024",
    },
    "6x9": {
        "label": "6 × 9 in (Formato viaje KDP)",
        "width_in": 6.0,
        "height_in": 9.0,
        "gen_resolution": "896x1280",
    },
}

COLOR_TEST_SWATCHES_ES = [
    "Rojo", "Naranja", "Amarillo", "Verde", "Azul", "Morado",
    "Rosa", "Celeste", "Café", "Gris", "Dorado", "Favorito",
]
COLOR_TEST_SWATCHES_EN = [
    "Red", "Orange", "Yellow", "Green", "Blue", "Purple",
    "Pink", "Sky Blue", "Brown", "Gray", "Gold", "Favorite",
]


def kdp_catalog() -> dict[str, Any]:
    return {
        "themes": KDP_THEMES,
        "age_profiles": [
            {"id": k, "label_es": v["label_es"], "label_en": v["label_en"]}
            for k, v in KDP_AGE_PROFILES.items()
        ],
        "styles": [
            {"id": k, "label_es": v["label_es"], "label_en": v["label_en"]}
            for k, v in KDP_STYLES.items()
        ],
        "trim_sizes": [
            {"id": k, "label": v["label"], "width_in": v["width_in"], "height_in": v["height_in"]}
            for k, v in KDP_TRIM_SIZES.items()
        ],
    }


def _find_font(bold: bool = True) -> str | None:
    candidates = (
        [
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _find_font(bold=bold)
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def compute_kdp_spec(
    num_illustrations: int,
    single_sided: bool = True,
    trim_size: str = "8.5x11",
    bleed: bool = False,
    include_title_page: bool = True,
    include_belongs_to: bool = True,
    include_copyright: bool = True,
    include_color_test: bool = True,
) -> dict[str, Any]:
    """Calculate exact Amazon KDP print dimensions, margins, page count, and spine."""
    num_illustrations = max(10, min(80, int(num_illustrations)))
    trim = KDP_TRIM_SIZES.get(trim_size, KDP_TRIM_SIZES["8.5x11"])
    trim_w = float(trim["width_in"])
    trim_h = float(trim["height_in"])

    # Build front matter page sequence so illustrations start cleanly on a right-hand (odd) page.
    front_pages = 0
    if include_title_page:
        front_pages += 1
    if include_copyright:
        front_pages += 1
    elif include_title_page:
        # Blank verso behind title page so "Belongs to" or first drawing lands on recto
        front_pages += 1
    if include_belongs_to:
        front_pages += 2  # recto + blank verso
    if include_color_test:
        front_pages += 2  # recto + blank verso

    drawing_pages = num_illustrations * (2 if single_sided else 1)
    raw_total = front_pages + drawing_pages
    # Ensure even total and at least KDP minimum of 24 pages
    total_pages = max(KDP_MIN_PAGES, raw_total)
    if total_pages % 2 != 0:
        total_pages += 1
    padding_pages = total_pages - raw_total

    # Official KDP page dimensions (No Bleed vs With Bleed)
    page_w_in = trim_w + (KDP_BLEED_IN if bleed else 0.0)
    page_h_in = trim_h + (2 * KDP_BLEED_IN if bleed else 0.0)
    page_w_px = int(round(page_w_in * DPI))
    page_h_px = int(round(page_h_in * DPI))

    # Official KDP gutter (inner margin): >= 0.375" (24-150p), >= 0.50" (151-300p)
    # We use generous safe margins so kids have a clean frame and KDP never warns.
    gutter_in = 0.625 if total_pages <= 150 else 0.75
    outer_in = 0.50 + (KDP_BLEED_IN if bleed else 0.0)
    top_in = 0.50 + (KDP_BLEED_IN if bleed else 0.0)
    bottom_in = 0.50 + (KDP_BLEED_IN if bleed else 0.0)

    spine_in = round(total_pages * SPINE_PER_PAGE_BW_WHITE_IN, 4)
    cover_w_in = round(KDP_BLEED_IN + trim_w + spine_in + trim_w + KDP_BLEED_IN, 4)
    cover_h_in = round(KDP_BLEED_IN + trim_h + KDP_BLEED_IN, 4)
    cover_w_px = int(round(cover_w_in * DPI))
    cover_h_px = int(round(cover_h_in * DPI))

    return {
        "trim_size": trim_size if trim_size in KDP_TRIM_SIZES else "8.5x11",
        "trim_label": trim["label"],
        "trim_w_in": trim_w,
        "trim_h_in": trim_h,
        "bleed": bool(bleed),
        "single_sided": bool(single_sided),
        "dpi": DPI,
        "num_illustrations": num_illustrations,
        "front_pages": front_pages,
        "drawing_pages": drawing_pages,
        "padding_pages": padding_pages,
        "total_pages": total_pages,
        "page_w_in": round(page_w_in, 4),
        "page_h_in": round(page_h_in, 4),
        "page_w_px": page_w_px,
        "page_h_px": page_h_px,
        "gutter_in": gutter_in,
        "outer_in": outer_in,
        "top_in": top_in,
        "bottom_in": bottom_in,
        "spine_in": spine_in,
        "spine_text_allowed": total_pages >= KDP_SPINE_TEXT_MIN_PAGES,
        "cover_w_in": cover_w_in,
        "cover_h_in": cover_h_in,
        "cover_w_px": cover_w_px,
        "cover_h_px": cover_h_px,
        "gen_resolution": trim["gen_resolution"],
    }


def build_coloring_prompt(
    scene_en: str,
    age_group: str,
    style_id: str,
    reference_mode: str = "",
    character_anchor_en: str = "",
) -> str:
    """Wrap a creative scene with strict KDP black-and-white line-art rules."""
    age = KDP_AGE_PROFILES.get(age_group, KDP_AGE_PROFILES["4-6"])
    style = KDP_STYLES.get(style_id, KDP_STYLES["bold-easy"])
    scene = re.sub(r"\s+", " ", str(scene_en or "")).strip().rstrip(".")
    anchor = re.sub(r"\s+", " ", str(character_anchor_en or "")).strip().rstrip(".")
    ref_clause = ""
    if reference_mode == "character":
        ref_clause = "Keep the EXACT same main character from the reference image (convert cleanly into black-and-white line art). "
    elif reference_mode == "style":
        ref_clause = "Follow a cohesive cozy bold-and-easy storybook line-art aesthetic with cute chubby rounded proportions and uniform thick monoline ink outlines. "
    anchor_clause = f"Character and style guide: {anchor}. " if anchor else ""
    return (
        f"Black and white coloring book page, {style['prompt']}, {age['line_rules']}. "
        f"{ref_clause}{anchor_clause}"
        f"Scene: {scene}. "
        "Full cozy scene filling the entire frame nicely with simple, large, easy-to-color background and environment details "
        "(cozy room, furniture, floor, window, trees, or snowy ground matching the scene), NOT isolated characters floating in empty white space. "
        "Strictly depict ONLY the subjects described in the scene, do not add extra unrelated characters or humans. "
        "STRICT LINE ART ONLY: EVERY single shape—including animals, penguins, bears, fur, clothes, eyes, and objects—MUST be pure white inside "
        "with ONLY crisp continuous uniform black ink outlines. "
        "ZERO solid black fills, ZERO black patches, ZERO color, ZERO grayscale, ZERO shading, ZERO gradients, ZERO hatching, "
        "NO text, NO letters, NO watermark, clean composition inside subtle white page margins."
    )


def build_cover_prompt(
    cover_scene_en: str,
    theme_en: str,
    age_group: str,
    style_id: str,
    reference_mode: str = "",
    character_anchor_en: str = "",
) -> str:
    """Build vibrant full-color front cover prompt with clean top space for title."""
    style = KDP_STYLES.get(style_id, KDP_STYLES["bold-easy"])
    scene = re.sub(r"\s+", " ", str(cover_scene_en or theme_en or "")).strip().rstrip(".")
    anchor = re.sub(r"\s+", " ", str(character_anchor_en or "")).strip().rstrip(".")
    ref_clause = ""
    if reference_mode == "character":
        ref_clause = "Feature the exact same main character from the reference image in vibrant full color. "
    elif reference_mode == "style":
        ref_clause = "Match the cheerful illustration style of the reference image in vibrant full color. "
    anchor_clause = f"Character/Style guide: {anchor}. " if anchor else ""
    return (
        f"Vibrant cheerful storybook cover illustration, {style['prompt']}, "
        f"{ref_clause}{anchor_clause}"
        f"bright colorful palette, joyful friendly scene: {scene}. "
        "Strictly depict ONLY the subjects described in the scene. "
        "Keep the upper third clean with soft sky or simple bright background space for a book title. "
        "No text, no letters, no words, no watermark, crisp high quality illustration."
    )


def clean_line_art_to_kdp_page(
    input_path: Path,
    output_path: Path,
    spec: dict[str, Any],
    is_right_page: bool = True,
    add_frame: bool = True,
) -> Path:
    """Clean AI coloring illustration to crisp pure B&W and compose at exact 300 DPI KDP page size."""
    img = cv2.imread(str(input_path), cv2.IMREAD_COLOR)
    if img is None:
        cap = cv2.VideoCapture(str(input_path))
        ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            img = frame
    if img is None:
        raise RuntimeError(f"No se pudo leer la imagen generada: {input_path}")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Normalize uneven background illumination so light gray paper becomes pure white
    bg = cv2.GaussianBlur(gray, (0, 0), sigmaX=35, sigmaY=35)
    bg = np.clip(bg, 1, 255)
    norm = np.clip((gray.astype(np.float32) / bg.astype(np.float32)) * 255.0, 0, 255).astype(np.uint8)

    # Smooth paper grain while keeping line edges sharp
    denoised = cv2.bilateralFilter(norm, d=5, sigmaColor=35, sigmaSpace=35)

    # Crisp high-contrast curve: pixels >= 218 become pure white (255), <= 135 become pure black (0)
    low, high = 135.0, 218.0
    stretched = np.clip((denoised.astype(np.float32) - low) * (255.0 / (high - low)), 0, 255).astype(np.uint8)

    # Remove tiny isolated dust specks (< 12 px) using inverted connected components
    binary_ink = (stretched < 180).astype(np.uint8)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary_ink, connectivity=8)
    cleaned = stretched.copy()
    for lbl in range(1, num_labels):
        if stats[lbl, cv2.CC_STAT_AREA] < 10:
            cleaned[labels == lbl] = 255

    pil_art = Image.fromarray(cleaned, mode="L").convert("RGB")

    # Trim outer accidental border whitespace slightly and fit cleanly inside KDP safe margins
    page_w = int(spec["page_w_px"])
    page_h = int(spec["page_h_px"])
    dpi = int(spec["dpi"])
    gutter_px = int(round(spec["gutter_in"] * dpi))
    outer_px = int(round(spec["outer_in"] * dpi))
    top_px = int(round(spec["top_in"] * dpi))
    bottom_px = int(round(spec["bottom_in"] * dpi))

    left_px = gutter_px if is_right_page else outer_px
    right_px = outer_px if is_right_page else gutter_px

    safe_w = max(200, page_w - left_px - right_px)
    safe_h = max(200, page_h - top_px - bottom_px)

    pad_inside = 28 if add_frame else 0
    art_max_w = safe_w - 2 * pad_inside
    art_max_h = safe_h - 2 * pad_inside

    fitted = ImageOps.contain(pil_art, (art_max_w, art_max_h), method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (page_w, page_h), (255, 255, 255))
    paste_x = left_px + (safe_w - fitted.width) // 2
    paste_y = top_px + (safe_h - fitted.height) // 2
    canvas.paste(fitted, (paste_x, paste_y))

    if add_frame and not spec.get("bleed"):
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            [left_px, top_px, left_px + safe_w, top_px + safe_h],
            radius=28,
            outline=(0, 0, 0),
            width=6,
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG", dpi=(dpi, dpi))
    return output_path


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
    words = str(text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        box = draw.textbbox((0, 0), test, font=font)
        if (box[2] - box[0]) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_blank_page(spec: dict[str, Any], soft_tint: bool = False) -> Image.Image:
    # Pure white (or ultra-light gray back if soft_tint requested)
    color = (245, 245, 245) if soft_tint else (255, 255, 255)
    return Image.new("RGB", (int(spec["page_w_px"]), int(spec["page_h_px"])), color)


def _render_title_page(spec: dict[str, Any], title: str, subtitle: str, author: str, language: str) -> Image.Image:
    w, h, dpi = int(spec["page_w_px"]), int(spec["page_h_px"]), int(spec["dpi"])
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    left = int(round(spec["gutter_in"] * dpi))
    right = int(round(spec["outer_in"] * dpi))
    top = int(round(spec["top_in"] * dpi))
    bottom = int(round(spec["bottom_in"] * dpi))
    cx = left + (w - left - right) // 2
    safe_w = w - left - right

    draw.rounded_rectangle([left, top, w - right, h - bottom], radius=40, outline=(0, 0, 0), width=8)
    draw.rounded_rectangle([left + 28, top + 28, w - right - 28, h - bottom - 28], radius=28, outline=(0, 0, 0), width=3)

    title_font = _load_font(120, bold=True)
    sub_font = _load_font(56, bold=False)
    author_font = _load_font(52, bold=True)

    y = top + int((h - top - bottom) * 0.28)
    for line in _wrap_text(draw, title, title_font, safe_w - 180):
        box = draw.textbbox((0, 0), line, font=title_font)
        draw.text((cx - (box[2] - box[0]) // 2, y), line, fill=(0, 0, 0), font=title_font)
        y += int((box[3] - box[1]) * 1.28)

    y += 40
    draw.line([cx - 240, y, cx + 240, y], fill=(0, 0, 0), width=6)
    y += 60

    if subtitle:
        for line in _wrap_text(draw, subtitle, sub_font, safe_w - 220):
            box = draw.textbbox((0, 0), line, font=sub_font)
            draw.text((cx - (box[2] - box[0]) // 2, y), line, fill=(40, 40, 40), font=sub_font)
            y += int((box[3] - box[1]) * 1.35)

    if author:
        label = f"Por {author}" if language == "es" else f"By {author}"
        box = draw.textbbox((0, 0), label, font=author_font)
        draw.text((cx - (box[2] - box[0]) // 2, h - bottom - 220), label, fill=(0, 0, 0), font=author_font)
    return img


def _render_copyright_page(spec: dict[str, Any], title: str, author: str, language: str) -> Image.Image:
    w, h, dpi = int(spec["page_w_px"]), int(spec["page_h_px"]), int(spec["dpi"])
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    left = int(round(spec["outer_in"] * dpi))
    right = int(round(spec["gutter_in"] * dpi))
    bottom = int(round(spec["bottom_in"] * dpi))
    safe_w = w - left - right
    year = time.strftime("%Y")
    owner = author.strip() or ("El Autor" if language == "es" else "The Author")

    font_b = _load_font(42, bold=True)
    font_r = _load_font(34, bold=False)
    if language == "es":
        lines = [
            title,
            f"Copyright © {year} {owner}. Todos los derechos reservados.",
            "Ninguna parte de esta publicación puede ser reproducida, distribuida ni transmitida "
            "en ninguna forma sin el permiso previo por escrito del titular de los derechos.",
            "Diseñado para impresión a una cara. Recomendación: coloca una hoja adicional detrás "
            "de la página si utilizas marcadores de alcohol o tinta muy intensa.",
        ]
    else:
        lines = [
            title,
            f"Copyright © {year} {owner}. All rights reserved.",
            "No part of this publication may be reproduced, distributed, or transmitted "
            "in any form without prior written permission of the copyright holder.",
            "Designed for single-sided coloring. Tip: place a spare sheet behind the page "
            "when using alcohol markers or heavy wet media.",
        ]

    y = h - bottom - 760
    for idx, para in enumerate(lines):
        f = font_b if idx == 0 else font_r
        for line in _wrap_text(draw, para, f, safe_w - 80):
            draw.text((left + 40, y), line, fill=(30, 30, 30), font=f)
            y += 54 if idx == 0 else 48
        y += 28
    return img


def _render_belongs_to_page(spec: dict[str, Any], language: str) -> Image.Image:
    w, h, dpi = int(spec["page_w_px"]), int(spec["page_h_px"]), int(spec["dpi"])
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    left = int(round(spec["gutter_in"] * dpi))
    right = int(round(spec["outer_in"] * dpi))
    top = int(round(spec["top_in"] * dpi))
    bottom = int(round(spec["bottom_in"] * dpi))
    cx = left + (w - left - right) // 2

    draw.rounded_rectangle([left, top, w - right, h - bottom], radius=40, outline=(0, 0, 0), width=6)
    head = "Este libro pertenece a:" if language == "es" else "This book belongs to:"
    font = _load_font(86, bold=True)
    box = draw.textbbox((0, 0), head, font=font)
    y = top + int((h - top - bottom) * 0.36)
    draw.text((cx - (box[2] - box[0]) // 2, y), head, fill=(0, 0, 0), font=font)

    box_w = min(1400, (w - left - right) - 240)
    box_y = y + 180
    draw.rounded_rectangle([cx - box_w // 2, box_y, cx + box_w // 2, box_y + 240], radius=30, outline=(0, 0, 0), width=6)
    draw.line([cx - box_w // 2 + 70, box_y + 175, cx + box_w // 2 - 70, box_y + 175], fill=(90, 90, 90), width=4)
    return img


def _render_color_test_page(spec: dict[str, Any], language: str) -> Image.Image:
    w, h, dpi = int(spec["page_w_px"]), int(spec["page_h_px"]), int(spec["dpi"])
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    left = int(round(spec["gutter_in"] * dpi))
    right = int(round(spec["outer_in"] * dpi))
    top = int(round(spec["top_in"] * dpi))
    bottom = int(round(spec["bottom_in"] * dpi))
    safe_w = w - left - right
    safe_h = h - top - bottom
    cx = left + safe_w // 2

    draw.rounded_rectangle([left, top, w - right, h - bottom], radius=36, outline=(0, 0, 0), width=6)
    head = "Página de prueba de colores" if language == "es" else "Color Test Page"
    sub = (
        "Prueba aquí tus lápices, crayones o marcadores antes de colorear."
        if language == "es"
        else "Test your crayons, colored pencils, or markers here before coloring."
    )
    hfont = _load_font(78, bold=True)
    sfont = _load_font(40, bold=False)
    lfont = _load_font(36, bold=True)

    hb = draw.textbbox((0, 0), head, font=hfont)
    draw.text((cx - (hb[2] - hb[0]) // 2, top + 90), head, fill=(0, 0, 0), font=hfont)
    sb = draw.textbbox((0, 0), sub, font=sfont)
    draw.text((cx - (sb[2] - sb[0]) // 2, top + 205), sub, fill=(50, 50, 50), font=sfont)

    labels = COLOR_TEST_SWATCHES_ES if language == "es" else COLOR_TEST_SWATCHES_EN
    cols, rows = 3, 4
    grid_top = top + 340
    grid_h = safe_h - 440
    cell_w = safe_w // cols
    cell_h = grid_h // rows
    radius = min(cell_w, cell_h) // 3 - 10

    for i, lbl in enumerate(labels):
        r, c = divmod(i, cols)
        ccx = left + c * cell_w + cell_w // 2
        ccy = grid_top + r * cell_h + cell_h // 2 - 20
        draw.ellipse([ccx - radius, ccy - radius, ccx + radius, ccy + radius], outline=(0, 0, 0), width=6)
        lb = draw.textbbox((0, 0), lbl, font=lfont)
        draw.text((ccx - (lb[2] - lb[0]) // 2, ccy + radius + 24), lbl, fill=(0, 0, 0), font=lfont)
    return img


def render_kdp_cover_pdf(
    book: dict[str, Any],
    spec: dict[str, Any],
    cover_art_path: Path | None,
    thumb_paths: list[Path],
    output_pdf: Path,
    output_preview_png: Path,
) -> None:
    """Render full KDP wrap-around cover (back + spine + front + bleed + ISBN zone) at exact 300 DPI."""
    dpi = int(spec["dpi"])
    cw = int(spec["cover_w_px"])
    ch = int(spec["cover_h_px"])
    bleed_px = int(round(KDP_BLEED_IN * dpi))
    trim_w_px = int(round(spec["trim_w_in"] * dpi))
    spine_px = int(round(spec["spine_in"] * dpi))

    # Sample pleasant background tone from cover art or default sky blue
    bg_color = (26, 78, 138)
    front_art: Image.Image | None = None
    if cover_art_path and cover_art_path.is_file():
        front_art = Image.open(cover_art_path).convert("RGB")
        small = front_art.resize((32, 32))
        arr = np.array(small)
        top_strip = arr[:4, :, :].reshape(-1, 3)
        med = np.median(top_strip, axis=0).astype(int)
        # Slightly deepen color for back cover contrast
        bg_color = (max(20, int(med[0] * 0.72)), max(20, int(med[1] * 0.72)), max(20, int(med[2] * 0.72)))

    canvas = Image.new("RGB", (cw, ch), bg_color)
    draw = ImageDraw.Draw(canvas)

    front_x0 = bleed_px + trim_w_px + spine_px
    front_w = trim_w_px + bleed_px
    back_x0 = 0
    back_trim_x0 = bleed_px
    back_trim_x1 = bleed_px + trim_w_px

    # Front cover artwork
    if front_art is not None:
        fitted_cover = ImageOps.fit(front_art, (front_w, ch), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted_cover, (front_x0, 0))

    # Front cover title banner (semi-opaque readable rounded card in upper area)
    title = str(book.get("title") or "Libro de Colorear").strip()
    subtitle = str(book.get("subtitle") or "").strip()
    author = str(book.get("author") or "").strip()
    language = str(book.get("language") or "es")
    age_id = str(book.get("age_group") or "4-6")
    age_info = KDP_AGE_PROFILES.get(age_id, KDP_AGE_PROFILES["4-6"])
    age_badge = age_info["badge_es"] if language == "es" else age_info["badge_en"]

    front_safe_x0 = front_x0 + int(0.45 * dpi)
    front_safe_x1 = front_x0 + trim_w_px - int(0.45 * dpi)
    front_safe_w = front_safe_x1 - front_safe_x0
    front_cx = (front_safe_x0 + front_safe_x1) // 2

    t_font = _load_font(126, bold=True)
    s_font = _load_font(56, bold=False)
    b_font = _load_font(52, bold=True)

    t_lines = _wrap_text(draw, title, t_font, front_safe_w - 120)[:3]
    s_lines = _wrap_text(draw, subtitle, s_font, front_safe_w - 140)[:2] if subtitle else []

    # Compute exact banner height so there is no awkward empty gap below the subtitle
    text_h = 0
    for line in t_lines:
        box = draw.textbbox((0, 0), line, font=t_font)
        text_h += int((box[3] - box[1]) * 1.18)
    if s_lines:
        text_h += 24
        for line in s_lines:
            box = draw.textbbox((0, 0), line, font=s_font)
            text_h += int((box[3] - box[1]) * 1.24)
    banner_top = bleed_px + int(0.45 * dpi)
    banner_bottom = banner_top + max(320, text_h + 115)

    overlay = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    odraw.rounded_rectangle(
        [front_safe_x0, banner_top, front_safe_x1, banner_bottom],
        radius=54,
        fill=(255, 255, 255, 232),
        outline=(25, 25, 25, 255),
        width=8,
    )
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    ty = banner_top + 54
    for line in t_lines:
        box = draw.textbbox((0, 0), line, font=t_font)
        draw.text((front_cx - (box[2] - box[0]) // 2, ty), line, fill=(20, 28, 48), font=t_font)
        ty += int((box[3] - box[1]) * 1.18)

    if s_lines:
        ty += 22
        for line in s_lines:
            box = draw.textbbox((0, 0), line, font=s_font)
            draw.text((front_cx - (box[2] - box[0]) // 2, ty), line, fill=(55, 65, 85), font=s_font)
            ty += int((box[3] - box[1]) * 1.24)

    # Age badge pill on front cover bottom-right safe area
    bb = draw.textbbox((0, 0), age_badge, font=b_font)
    bw, bh = (bb[2] - bb[0]) + 90, (bb[3] - bb[1]) + 54
    bx1 = front_safe_x1 - 20
    by1 = ch - bleed_px - int(0.55 * dpi)
    draw.rounded_rectangle([bx1 - bw, by1 - bh, bx1, by1], radius=bh // 2, fill=(255, 224, 71), outline=(20, 20, 20), width=6)
    draw.text((bx1 - bw + 45, by1 - bh + 22), age_badge, fill=(20, 20, 20), font=b_font)

    # Spine strip (darker accent) + vertical text ONLY if KDP allows (>= 79 pages)
    spine_x0 = bleed_px + trim_w_px
    spine_color = (max(10, bg_color[0] - 18), max(10, bg_color[1] - 18), max(10, bg_color[2] - 18))
    draw.rectangle([spine_x0, 0, spine_x0 + spine_px, ch], fill=spine_color)
    if spec.get("spine_text_allowed") and spine_px >= 48:
        sp_font = _load_font(max(24, min(42, int(spine_px * 0.55))), bold=True)
        txt_img = Image.new("RGBA", (ch - 2 * bleed_px - 300, spine_px), (0, 0, 0, 0))
        td = ImageDraw.Draw(txt_img)
        sb = td.textbbox((0, 0), title, font=sp_font)
        td.text(((txt_img.width - (sb[2] - sb[0])) // 2, (spine_px - (sb[3] - sb[1])) // 2 - 4), title, fill=(255, 255, 255, 255), font=sp_font)
        rot = txt_img.rotate(-90, expand=True)
        canvas.paste(rot, (spine_x0, bleed_px + 150), rot)

    # Back cover: blurb + 4 preview thumbnails + official KDP ISBN barcode safe box
    back_safe_x0 = back_trim_x0 + int(0.55 * dpi)
    back_safe_x1 = back_trim_x1 - int(0.55 * dpi)
    back_safe_w = back_safe_x1 - back_safe_x0
    back_cx = (back_safe_x0 + back_safe_x1) // 2

    blurb_title = "¡Horas de diversión creativa!" if language == "es" else "Hours of Creative Fun!"
    blurb_body = str(book.get("back_blurb") or (
        f"Incluye {spec['num_illustrations']} ilustraciones únicas impresas a una cara para evitar traspaso."
        if language == "es"
        else f"Includes {spec['num_illustrations']} unique single-sided coloring pages to prevent bleed-through."
    ))
    bt_font = _load_font(76, bold=True)
    bb_font = _load_font(44, bold=False)

    by = bleed_px + int(0.65 * dpi)
    for line in _wrap_text(draw, blurb_title, bt_font, back_safe_w):
        box = draw.textbbox((0, 0), line, font=bt_font)
        draw.text((back_cx - (box[2] - box[0]) // 2, by), line, fill=(255, 255, 255), font=bt_font)
        by += int((box[3] - box[1]) * 1.25)
    by += 30
    for line in _wrap_text(draw, blurb_body, bb_font, back_safe_w - 40)[:4]:
        box = draw.textbbox((0, 0), line, font=bb_font)
        draw.text((back_cx - (box[2] - box[0]) // 2, by), line, fill=(238, 244, 255), font=bb_font)
        by += int((box[3] - box[1]) * 1.32)

    # 2x2 thumbnails of real coloring pages
    valid_thumbs = [p for p in thumb_paths if p.is_file()][:4]
    if valid_thumbs:
        grid_top = by + 70
        gap = 54
        thumb_w = (back_safe_w - gap) // 2
        thumb_h = int(thumb_w * (spec["trim_h_in"] / spec["trim_w_in"]))
        max_grid_h = ch - bleed_px - int(2.15 * dpi) - grid_top
        if (thumb_h * 2 + gap) > max_grid_h and max_grid_h > 300:
            thumb_h = (max_grid_h - gap) // 2
            thumb_w = int(thumb_h * (spec["trim_w_in"] / spec["trim_h_in"]))
        grid_w = thumb_w * 2 + gap
        gx0 = back_cx - grid_w // 2
        for idx, tp in enumerate(valid_thumbs):
            r, c = divmod(idx, 2)
            tx = gx0 + c * (thumb_w + gap)
            ty_p = grid_top + r * (thumb_h + gap)
            t_img = ImageOps.fit(Image.open(tp).convert("RGB"), (thumb_w - 16, thumb_h - 16), method=Image.Resampling.LANCZOS)
            draw.rounded_rectangle([tx - 8, ty_p - 8, tx + thumb_w + 8, ty_p + thumb_h + 8], radius=16, fill=(255, 255, 255))
            canvas.paste(t_img, (tx + 8, ty_p + 8))

    # Official Amazon KDP ISBN barcode white safe box (2.0 x 1.2 in, inset 0.25 in from bottom-right of back cover)
    isbn_w = int(round(2.0 * dpi))
    isbn_h = int(round(1.2 * dpi))
    isbn_x1 = back_trim_x1 - int(round(0.25 * dpi))
    isbn_y1 = ch - bleed_px - int(round(0.25 * dpi))
    draw.rectangle([isbn_x1 - isbn_w, isbn_y1 - isbn_h, isbn_x1, isbn_y1], fill=(255, 255, 255))

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_pdf, format="PDF", resolution=float(dpi))
    # Web preview thumbnail
    preview = ImageOps.contain(canvas, (1400, 900), method=Image.Resampling.LANCZOS)
    preview.save(output_preview_png, format="PNG")
    # Return cropped front & back panels at exact trim size for complete assembled PDF
    front_crop = canvas.crop((front_x0, bleed_px, front_x0 + trim_w_px, bleed_px + int(round(spec["trim_h_in"] * dpi))))
    back_crop = canvas.crop((back_trim_x0, bleed_px, back_trim_x1, bleed_px + int(round(spec["trim_h_in"] * dpi))))
    return front_crop, back_crop


def export_kdp_package(book: dict[str, Any], book_dir: Path) -> dict[str, Any]:
    """Assemble interior_kdp_300dpi.pdf, portada_kdp_300dpi.pdf, and ficha_amazon_kdp.txt."""
    spec = compute_kdp_spec(
        num_illustrations=int(book.get("num_illustrations", 20)),
        single_sided=bool(book.get("single_sided", True)),
        trim_size=str(book.get("trim_size") or "8.5x11"),
        bleed=bool(book.get("bleed", False)),
        include_title_page=bool(book.get("include_title_page", True)),
        include_belongs_to=bool(book.get("include_belongs_to", True)),
        include_copyright=bool(book.get("include_copyright", True)),
        include_color_test=bool(book.get("include_color_test", True)),
    )
    title = str(book.get("title") or "Libro de Colorear").strip()
    subtitle = str(book.get("subtitle") or "").strip()
    author = str(book.get("author") or "").strip()
    language = str(book.get("language") or "es")
    single_sided = bool(spec["single_sided"])

    pages: list[Image.Image] = []
    if book.get("include_title_page", True):
        pages.append(_render_title_page(spec, title, subtitle, author, language))
        if book.get("include_copyright", True):
            pages.append(_render_copyright_page(spec, title, author, language))
        else:
            pages.append(_render_blank_page(spec))
    elif book.get("include_copyright", True):
        pages.append(_render_copyright_page(spec, title, author, language))

    if book.get("include_belongs_to", True):
        pages.append(_render_belongs_to_page(spec, language))
        pages.append(_render_blank_page(spec))

    if book.get("include_color_test", True):
        pages.append(_render_color_test_page(spec, language))
        pages.append(_render_blank_page(spec))

    cleaned_paths: list[Path] = []
    for item in book.get("pages", []):
        clean_file = item.get("clean_path")
        if clean_file and Path(clean_file).is_file():
            cleaned_paths.append(Path(clean_file))

    if not cleaned_paths:
        raise RuntimeError("No hay páginas ilustradas listas para exportar.")

    for p in cleaned_paths:
        pages.append(Image.open(p).convert("RGB"))
        if single_sided:
            pages.append(_render_blank_page(spec))

    # Enforce KDP minimum 24 pages & even page count
    while len(pages) < KDP_MIN_PAGES or (len(pages) % 2 != 0):
        pages.append(_render_blank_page(spec))

    # Recompute exact spec with final page count so cover spine matches 100%
    spec["total_pages"] = len(pages)
    spec["spine_in"] = round(len(pages) * SPINE_PER_PAGE_BW_WHITE_IN, 4)
    spec["spine_text_allowed"] = len(pages) >= KDP_SPINE_TEXT_MIN_PAGES
    spec["cover_w_in"] = round(KDP_BLEED_IN + spec["trim_w_in"] + spec["spine_in"] + spec["trim_w_in"] + KDP_BLEED_IN, 4)
    spec["cover_w_px"] = int(round(spec["cover_w_in"] * DPI))

    interior_pdf = book_dir / "interior_kdp_300dpi.pdf"
    pages[0].save(
        interior_pdf,
        format="PDF",
        resolution=float(DPI),
        save_all=True,
        append_images=pages[1:],
    )

    cover_art = Path(book["cover_raw_path"]) if book.get("cover_raw_path") else None
    cover_pdf = book_dir / "portada_kdp_300dpi.pdf"
    cover_preview = book_dir / "portada_preview.png"
    front_panel, back_panel = render_kdp_cover_pdf(book, spec, cover_art, cleaned_paths[:4], cover_pdf, cover_preview)

    # Complete assembled book PDF (Front Cover + Full Interior + Back Cover)
    target_size = (int(spec["page_w_px"]), int(spec["page_h_px"]))
    if front_panel.size != target_size:
        front_panel = ImageOps.fit(front_panel, target_size, method=Image.Resampling.LANCZOS)
    if back_panel.size != target_size:
        back_panel = ImageOps.fit(back_panel, target_size, method=Image.Resampling.LANCZOS)
    complete_pdf = book_dir / "libro_completo_300dpi.pdf"
    complete_pages = [front_panel, *pages, back_panel]
    complete_pages[0].save(
        complete_pdf,
        format="PDF",
        resolution=float(DPI),
        save_all=True,
        append_images=complete_pages[1:],
    )
    for im in complete_pages:
        try:
            im.close()
        except Exception:
            pass

    keywords = book.get("keywords") or []
    meta_txt = book_dir / "ficha_amazon_kdp.txt"
    meta_lines = [
        "=== FICHA LISTA PARA AMAZON KDP ===",
        f"Título: {title}",
        f"Subtítulo: {subtitle}",
        f"Autor: {author or '(Opcional)'}",
        f"Idioma: {'Español' if language == 'es' else 'English'}",
        f"Edad recomendada: {book.get('age_group', '4-6')} años",
        "",
        "--- ESPECIFICACIONES DE IMPRESIÓN KDP ---",
        f"Tipo de tinta/papel: Blanco y negro con papel blanco (Black & white interior with white paper)",
        f"Tamaño de recorte (Trim Size): {spec['trim_w_in']} x {spec['trim_h_in']} in",
        f"Sangrado (Bleed): {'Con sangrado (Bleed)' if spec['bleed'] else 'Sin sangrado (No Bleed)'}",
        f"Páginas totales del interior: {spec['total_pages']} páginas ({len(cleaned_paths)} dibujos)",
        f"Ancho de lomo calculado: {spec['spine_in']} in",
        f"Tamaño de portada completa: {spec['cover_w_in']} x {spec['cover_h_in']} in @ {DPI} DPI",
        "Declaración IA en KDP: Marcar 'Sí' en contenido generado con IA (imágenes y texto).",
        "",
        "--- DESCRIPCIÓN SUGERIDA ---",
        str(book.get("description") or ""),
        "",
        "--- 7 PALABRAS CLAVE SUGERIDAS (KDP BACKEND KEYWORDS) ---",
        *[f"{i + 1}. {kw}" for i, kw in enumerate(keywords[:7])],
        "",
    ]
    meta_txt.write_text("\n".join(meta_lines), encoding="utf-8")

    return {
        "spec": spec,
        "interior_pdf": str(interior_pdf),
        "cover_pdf": str(cover_pdf),
        "complete_pdf": str(complete_pdf),
        "cover_preview": str(cover_preview),
        "metadata_txt": str(meta_txt),
        "interior_size_mb": round(interior_pdf.stat().st_size / (1024 * 1024), 2),
        "cover_size_mb": round(cover_pdf.stat().st_size / (1024 * 1024), 2),
        "complete_size_mb": round(complete_pdf.stat().st_size / (1024 * 1024), 2),
    }


class KdpBookManager:
    """Manages KDP coloring book jobs, persistence, sequential Feyman Engine generation, and PDF export."""

    def __init__(
        self,
        data_dir: Path,
        engine_url_fn: Callable[[], str],
        engine_request_fn: Callable[..., dict[str, Any]],
    ) -> None:
        self.data_dir = Path(data_dir)
        self.books_dir = self.data_dir / "kdp_books"
        self.books_dir.mkdir(parents=True, exist_ok=True)
        self.store_file = self.data_dir / "kdp_books_jobs.json"
        self.engine_url_fn = engine_url_fn
        self.engine_request_fn = engine_request_fn
        self._lock = threading.Lock()
        self._cancel_flags: dict[str, threading.Event] = {}
        self._books: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.store_file.is_file():
            return
        try:
            raw = json.loads(self.store_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict) and item.get("id"):
                        if item.get("status") in {"queued", "running"}:
                            item["status"] = "paused"
                            item["message"] = "Pausado tras reinicio del servidor. Puedes continuar o exportar las páginas listas."
                        self._books[item["id"]] = item
        except Exception:
            pass

    def _save_locked(self) -> None:
        items = sorted(self._books.values(), key=lambda x: float(x.get("updated_at") or 0), reverse=True)[:50]
        tmp = self.store_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.store_file)

    def _public_book(self, book: dict[str, Any]) -> dict[str, Any]:
        out = dict(book)
        bid = out["id"]
        pages_pub = []
        for idx, p in enumerate(out.get("pages", [])):
            cp = dict(p)
            if cp.get("clean_path") and Path(cp["clean_path"]).is_file():
                cp["preview_url"] = f"/api/kdp-books/{bid}/file/page_{idx + 1:03d}_clean.png?t={int(cp.get('updated_at') or 0)}"
            else:
                cp["preview_url"] = ""
            pages_pub.append(cp)
        out["pages"] = pages_pub
        if out.get("cover_preview") and Path(out["cover_preview"]).is_file():
            out["cover_preview_url"] = f"/api/kdp-books/{bid}/file/portada_preview.png?t={int(out.get('updated_at') or 0)}"
        elif out.get("cover_raw_path") and Path(out["cover_raw_path"]).is_file():
            out["cover_preview_url"] = f"/api/kdp-books/{bid}/file/cover_raw.png?t={int(out.get('updated_at') or 0)}"
        else:
            out["cover_preview_url"] = ""
        out["downloads"] = {
            "interior_pdf": f"/api/kdp-books/{bid}/file/interior_kdp_300dpi.pdf" if out.get("interior_pdf") and Path(out["interior_pdf"]).is_file() else "",
            "cover_pdf": f"/api/kdp-books/{bid}/file/portada_kdp_300dpi.pdf" if out.get("cover_pdf") and Path(out["cover_pdf"]).is_file() else "",
            "complete_pdf": f"/api/kdp-books/{bid}/file/libro_completo_300dpi.pdf" if out.get("complete_pdf") and Path(out["complete_pdf"]).is_file() else "",
            "metadata_txt": f"/api/kdp-books/{bid}/file/ficha_amazon_kdp.txt" if out.get("metadata_txt") and Path(out["metadata_txt"]).is_file() else "",
        }
        return out

    def list_books(self, owner: str) -> list[dict[str, Any]]:
        with self._lock:
            owned = [self._public_book(b) for b in self._books.values() if b.get("owner") == owner]
        owned.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
        return owned[:25]

    def get_book(self, book_id: str, owner: str) -> dict[str, Any] | None:
        with self._lock:
            b = self._books.get(book_id)
            if not b or b.get("owner") != owner:
                return None
            return self._public_book(b)

    def resolve_file(self, book_id: str, owner: str, filename: str) -> Path | None:
        with self._lock:
            b = self._books.get(book_id)
            if not b or b.get("owner") != owner:
                return None
        safe_name = Path(filename).name
        if not safe_name or safe_name != filename or ".." in safe_name:
            return None
        candidate = self.books_dir / book_id / safe_name
        return candidate if candidate.is_file() else None

    def plan_book(self, owner: str, payload: dict[str, Any]) -> dict[str, Any]:
        theme_id = str(payload.get("theme_id") or "dinosaurs").strip()
        custom_theme = str(payload.get("custom_theme") or "").strip()
        theme_obj = next((t for t in KDP_THEMES if t["id"] == theme_id), KDP_THEMES[0])
        theme_label = custom_theme if theme_id == "custom" and custom_theme else theme_obj["label_es"]
        theme_en = custom_theme if theme_id == "custom" and custom_theme else theme_obj["en"]

        age_group = str(payload.get("age_group") or "4-6")
        if age_group not in KDP_AGE_PROFILES:
            age_group = "4-6"
        style_id = str(payload.get("style_id") or "bold-easy")
        if style_id not in KDP_STYLES:
            style_id = "bold-easy"
        language = "en" if str(payload.get("language") or "es").lower() == "en" else "es"
        num_illustrations = max(10, min(60, int(payload.get("num_illustrations") or 20)))
        planner_backend = "local" if str(payload.get("planner_backend") or "openai").lower() == "local" else "openai"

        spec = compute_kdp_spec(
            num_illustrations=num_illustrations,
            single_sided=bool(payload.get("single_sided", True)),
            trim_size=str(payload.get("trim_size") or "8.5x11"),
            bleed=bool(payload.get("bleed", False)),
            include_title_page=bool(payload.get("include_title_page", True)),
            include_belongs_to=bool(payload.get("include_belongs_to", True)),
            include_copyright=bool(payload.get("include_copyright", True)),
            include_color_test=bool(payload.get("include_color_test", True)),
        )

        # Call Feyman Engine planner endpoint (OpenAI gpt-4o-mini with optional Vision, or local CPU LLM)
        user_idea = str(payload.get("idea") or "").strip()[:2000]
        ref_image_path = str(payload.get("reference_image_path") or "").strip()
        if ref_image_path and not Path(ref_image_path).is_file():
            ref_image_path = ""
        ref_mode = "style" if str(payload.get("reference_mode") or "character").strip().lower() == "style" else "character"
        active_ref_mode = ref_mode if ref_image_path else ""

        try:
            from .llm_planners import plan_kdp_book
        except ImportError:
            from llm_planners import plan_kdp_book
        engine_app_dir = Path(__file__).resolve().parent.parent / "vendor" / "feyman-engine" / "app"
        plan_res = plan_kdp_book(
            {
                "theme_label": theme_label,
                "theme_en": theme_en,
                "age_group": age_group,
                "style_id": style_id,
                "language": language,
                "num_illustrations": num_illustrations,
                "title": str(payload.get("title") or "").strip(),
                "idea": user_idea,
                "reference_image_path": ref_image_path,
                "reference_mode": ref_mode,
                "planner_backend": planner_backend,
                "planner_model": "gpt-4o-mini",
            },
            engine_app_dir=engine_app_dir,
        )

        character_anchor_en = str(plan_res.get("character_anchor_en") or "").strip()
        scenes = plan_res.get("scenes") or []
        pages = []
        for idx, sc in enumerate(scenes[:num_illustrations]):
            scene_en = str(sc.get("scene_en") or sc.get("prompt") or "").strip()
            title_es = str(sc.get("title") or f"Dibujo {idx + 1}").strip()
            pages.append({
                "index": idx,
                "title": title_es,
                "scene_en": scene_en,
                "prompt": build_coloring_prompt(scene_en, age_group, style_id, active_ref_mode, character_anchor_en),
                "status": "pending",
                "raw_path": "",
                "clean_path": "",
                "error": "",
                "updated_at": time.time(),
            })

        book_id = uuid.uuid4().hex[:12]
        now = time.time()
        cover_scene_en = str(plan_res.get("cover_scene_en") or theme_en).strip()
        book = {
            "id": book_id,
            "owner": owner,
            "status": "planned",
            "message": "Plan listo. Revisa las escenas y pulsa Generar libro.",
            "theme_id": theme_id,
            "theme_label": theme_label,
            "theme_en": theme_en,
            "idea": user_idea,
            "reference_image_path": ref_image_path,
            "reference_mode": active_ref_mode,
            "character_anchor_en": character_anchor_en,
            "age_group": age_group,
            "style_id": style_id,
            "language": language,
            "planner_backend": plan_res.get("planner_backend", planner_backend),
            "planner_model": plan_res.get("planner_model", "gpt-4o-mini"),
            "title": str(payload.get("title") or "").strip() or str(plan_res.get("title") or f"Libro de Colorear: {theme_label}"),
            "subtitle": str(payload.get("subtitle") or "").strip() or str(plan_res.get("subtitle") or ""),
            "author": str(payload.get("author") or "").strip(),
            "description": str(plan_res.get("description") or ""),
            "back_blurb": str(plan_res.get("back_blurb") or ""),
            "keywords": list(plan_res.get("keywords") or [])[:7],
            "cover_scene_en": cover_scene_en,
            "cover_prompt": build_cover_prompt(cover_scene_en, theme_en, age_group, style_id, active_ref_mode, character_anchor_en),
            "cover_status": "pending",
            "cover_raw_path": "",
            "cover_preview": "",
            "num_illustrations": len(pages),
            "single_sided": bool(spec["single_sided"]),
            "trim_size": spec["trim_size"],
            "bleed": bool(spec["bleed"]),
            "include_title_page": bool(payload.get("include_title_page", True)),
            "include_belongs_to": bool(payload.get("include_belongs_to", True)),
            "include_copyright": bool(payload.get("include_copyright", True)),
            "include_color_test": bool(payload.get("include_color_test", True)),
            "spec": spec,
            "pages": pages,
            "completed_pages": 0,
            "interior_pdf": "",
            "cover_pdf": "",
            "metadata_txt": "",
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            self._books[book_id] = book
            self._save_locked()
            return self._public_book(book)

    def _generate_single_image_engine(
        self,
        prompt: str,
        resolution: str,
        save_path: Path,
        cancel_evt: threading.Event | None = None,
        reference_image_path: str = "",
    ) -> Path:
        has_ref = bool(reference_image_path and Path(reference_image_path).is_file())
        gen_payload: dict[str, Any] = {
            "model_type": "qwen_image_21_7B_turbo",
            "generation_mode": "image",
            "image_mode": 1,
            "video_prompt_type": "I" if has_ref else "",
            "prompt": prompt,
            "negative_prompt": "",
            "resolution": resolution,
            "batch_size": 1,
            "num_inference_steps": 8,
            "seed": -1,
            "show_in_gallery": False,
        }
        if has_ref:
            gen_payload["image_refs"] = [reference_image_path]
        submit = self.engine_request_fn(
            "/api/v1/generate",
            method="POST",
            timeout=30,
            payload=gen_payload,
        )
        job_id = submit.get("job_id")
        if not job_id:
            raise RuntimeError(f"Feyman Engine no devolvió job_id: {submit}")

        deadline = time.time() + 360
        while time.time() < deadline:
            if cancel_evt is not None and cancel_evt.is_set():
                try:
                    self.engine_request_fn(f"/api/v1/cancel/{quote(str(job_id))}", method="POST", timeout=15, payload={})
                except Exception:
                    pass
                raise RuntimeError("Generación cancelada por el usuario.")
            status_res = self.engine_request_fn(f"/api/v1/status/{quote(str(job_id))}", timeout=60)
            st = str(status_res.get("status") or "")
            if st == "completed":
                files = status_res.get("output_files") or []
                if not files:
                    raise RuntimeError("Feyman Engine terminó sin archivos de salida.")
                name = Path(str(files[0])).name
                req = Request(f"{self.engine_url_fn()}/api/v1/file/{quote(name)}")
                with urlopen(req, timeout=30) as resp:
                    save_path.parent.mkdir(parents=True, exist_ok=True)
                    save_path.write_bytes(resp.read())
                return save_path
            if st in {"error", "failed", "cancelled"}:
                raise RuntimeError(str(status_res.get("error") or f"Job {job_id} falló ({st})"))
            time.sleep(1.5)
        raise RuntimeError(f"Tiempo de espera agotado generando imagen ({job_id}).")

    def start_generation(self, book_id: str, owner: str, edits: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            book = self._books.get(book_id)
            if not book or book.get("owner") != owner:
                raise KeyError("Libro no encontrado.")
            if book.get("status") in {"queued", "running"}:
                return self._public_book(book)
            if edits:
                for k in ("title", "subtitle", "author", "description", "back_blurb"):
                    if k in edits and edits[k] is not None:
                        book[k] = str(edits[k]).strip()
                if isinstance(edits.get("scenes"), list):
                    for idx, scene_text in enumerate(edits["scenes"]):
                        if idx < len(book["pages"]):
                            s = str(scene_text or "").strip()
                            if s and s != book["pages"][idx].get("scene_en"):
                                book["pages"][idx]["scene_en"] = s
                                book["pages"][idx]["prompt"] = build_coloring_prompt(
                                    s, book["age_group"], book["style_id"],
                                    str(book.get("reference_mode") or ""), str(book.get("character_anchor_en") or ""),
                                )
            book["status"] = "queued"
            book["message"] = "En cola para generar ilustraciones con Qwen Image 2.1 Turbo…"
            book["updated_at"] = time.time()
            cancel_evt = threading.Event()
            self._cancel_flags[book_id] = cancel_evt
            self._save_locked()
            snap = self._public_book(book)

        t = threading.Thread(target=self._run_book_worker, args=(book_id, cancel_evt), daemon=True)
        t.start()
        return snap

    def cancel_generation(self, book_id: str, owner: str) -> dict[str, Any]:
        with self._lock:
            book = self._books.get(book_id)
            if not book or book.get("owner") != owner:
                raise KeyError("Libro no encontrado.")
            evt = self._cancel_flags.get(book_id)
            if evt:
                evt.set()
            if book.get("status") in {"queued", "running"}:
                book["status"] = "cancelled"
                book["message"] = "Cancelando generación…"
                book["updated_at"] = time.time()
                self._save_locked()
            return self._public_book(book)

    def _run_book_worker(self, book_id: str, cancel_evt: threading.Event) -> None:
        book_dir = self.books_dir / book_id
        book_dir.mkdir(parents=True, exist_ok=True)
        try:
            with self._lock:
                book = self._books[book_id]
                book["status"] = "running"
                spec = dict(book["spec"])
                gen_res = spec["gen_resolution"]
                total = len(book["pages"])
                self._save_locked()

            # 1. Generate cover illustration if pending
            with self._lock:
                need_cover = book.get("cover_status") != "completed" or not (book.get("cover_raw_path") and Path(book["cover_raw_path"]).is_file())
                cover_prompt = book.get("cover_prompt", "")
                # Only pass image_refs to Qwen Image in 'character' mode. In 'style' mode,
                # OpenAI Vision already extracted the style into character_anchor_en; passing
                # a full scene image_ref causes Qwen Image Edit to copy/clone the reference layout.
                ref_img_path = str(book.get("reference_image_path") or "") if book.get("reference_mode") == "character" else ""
            if need_cover:
                with self._lock:
                    book["cover_status"] = "running"
                    book["message"] = "Generando ilustración de portada a color…"
                    book["updated_at"] = time.time()
                    self._save_locked()
                cover_raw = book_dir / "cover_raw.png"
                self._generate_single_image_engine(cover_prompt, gen_res, cover_raw, cancel_evt, reference_image_path=ref_img_path)
                with self._lock:
                    book["cover_raw_path"] = str(cover_raw)
                    book["cover_status"] = "completed"
                    book["updated_at"] = time.time()
                    self._save_locked()

            # 2. Generate each coloring page sequentially
            for idx in range(total):
                if cancel_evt.is_set():
                    break
                with self._lock:
                    page = book["pages"][idx]
                    if page.get("status") == "completed" and page.get("clean_path") and Path(page["clean_path"]).is_file():
                        continue
                    prompt = page["prompt"]
                    page["status"] = "running"
                    page["error"] = ""
                    book["message"] = f"Generando dibujo {idx + 1} de {total}: {page.get('title', '')}…"
                    book["updated_at"] = time.time()
                    self._save_locked()

                raw_path = book_dir / f"page_{idx + 1:03d}_raw.png"
                clean_path = book_dir / f"page_{idx + 1:03d}_clean.png"
                try:
                    self._generate_single_image_engine(prompt, gen_res, raw_path, cancel_evt, reference_image_path=ref_img_path)
                    clean_line_art_to_kdp_page(raw_path, clean_path, spec, is_right_page=True, add_frame=not spec.get("bleed"))
                    with self._lock:
                        page["raw_path"] = str(raw_path)
                        page["clean_path"] = str(clean_path)
                        page["status"] = "completed"
                        page["updated_at"] = time.time()
                        book["completed_pages"] = sum(1 for x in book["pages"] if x.get("status") == "completed")
                        book["updated_at"] = time.time()
                        self._save_locked()
                except Exception as exc:
                    if cancel_evt.is_set():
                        with self._lock:
                            page["status"] = "pending"
                            self._save_locked()
                        break
                    with self._lock:
                        page["status"] = "error"
                        page["error"] = str(exc)
                        page["updated_at"] = time.time()
                        self._save_locked()

            if cancel_evt.is_set():
                with self._lock:
                    book["status"] = "cancelled"
                    book["message"] = "Generación detenida. Puedes reanudar o exportar las páginas completadas."
                    book["updated_at"] = time.time()
                    self._save_locked()
                return

            # 3. Export final KDP PDF package automatically
            with self._lock:
                book["message"] = "Ensamblando PDF Interior 300 DPI + Portada KDP…"
                book["updated_at"] = time.time()
                self._save_locked()
                book_copy = json.loads(json.dumps(book))

            exported = export_kdp_package(book_copy, book_dir)
            with self._lock:
                book["spec"] = exported["spec"]
                book["interior_pdf"] = exported["interior_pdf"]
                book["cover_pdf"] = exported["cover_pdf"]
                book["complete_pdf"] = exported["complete_pdf"]
                book["cover_preview"] = exported["cover_preview"]
                book["metadata_txt"] = exported["metadata_txt"]
                book["interior_size_mb"] = exported["interior_size_mb"]
                book["cover_size_mb"] = exported["cover_size_mb"]
                book["complete_size_mb"] = exported["complete_size_mb"]
                book["status"] = "completed"
                book["message"] = f"¡Libro KDP listo! {exported['spec']['total_pages']} páginas a 300 DPI."
                book["updated_at"] = time.time()
                self._save_locked()
        except Exception as exc:
            with self._lock:
                book = self._books.get(book_id)
                if book:
                    book["status"] = "cancelled" if cancel_evt.is_set() else "error"
                    book["message"] = f"Error: {exc}" if not cancel_evt.is_set() else "Generación cancelada."
                    book["updated_at"] = time.time()
                    self._save_locked()
        finally:
            self._cancel_flags.pop(book_id, None)

    def regenerate_page(self, book_id: str, owner: str, page_index: int, new_scene: str | None = None) -> dict[str, Any]:
        with self._lock:
            book = self._books.get(book_id)
            if not book or book.get("owner") != owner:
                raise KeyError("Libro no encontrado.")
            if book.get("status") in {"queued", "running"}:
                raise RuntimeError("Espera a que termine la cola activa antes de regenerar una página.")
            if page_index < 0 or page_index >= len(book["pages"]):
                raise ValueError("Índice de página inválido.")
            page = book["pages"][page_index]
            if new_scene is not None and str(new_scene).strip():
                page["scene_en"] = str(new_scene).strip()
            page["prompt"] = build_coloring_prompt(
                page["scene_en"], book["age_group"], book["style_id"],
                str(book.get("reference_mode") or ""), str(book.get("character_anchor_en") or ""),
            )
            page["status"] = "running"
            page["error"] = ""
            spec = dict(book["spec"])
            prompt = page["prompt"]
            ref_img_path = str(book.get("reference_image_path") or "") if book.get("reference_mode") == "character" else ""
            book["updated_at"] = time.time()
            self._save_locked()

        book_dir = self.books_dir / book_id
        raw_path = book_dir / f"page_{page_index + 1:03d}_raw.png"
        clean_path = book_dir / f"page_{page_index + 1:03d}_clean.png"
        try:
            self._generate_single_image_engine(prompt, spec["gen_resolution"], raw_path, reference_image_path=ref_img_path)
            clean_line_art_to_kdp_page(raw_path, clean_path, spec, is_right_page=True, add_frame=not spec.get("bleed"))
            with self._lock:
                page["raw_path"] = str(raw_path)
                page["clean_path"] = str(clean_path)
                page["status"] = "completed"
                page["updated_at"] = time.time()
                book["completed_pages"] = sum(1 for x in book["pages"] if x.get("status") == "completed")
                book["updated_at"] = time.time()
                book_copy = json.loads(json.dumps(book))
                self._save_locked()
            # Re-export updated PDFs so downloads always reflect the regenerated page
            exported = export_kdp_package(book_copy, book_dir)
            with self._lock:
                book.update({
                    "spec": exported["spec"],
                    "interior_pdf": exported["interior_pdf"],
                    "cover_pdf": exported["cover_pdf"],
                    "complete_pdf": exported["complete_pdf"],
                    "cover_preview": exported["cover_preview"],
                    "metadata_txt": exported["metadata_txt"],
                    "interior_size_mb": exported["interior_size_mb"],
                    "cover_size_mb": exported["cover_size_mb"],
                    "complete_size_mb": exported["complete_size_mb"],
                    "updated_at": time.time(),
                })
                self._save_locked()
                return self._public_book(book)
        except Exception as exc:
            with self._lock:
                page["status"] = "error"
                page["error"] = str(exc)
                page["updated_at"] = time.time()
                self._save_locked()
            raise

    def export_book(self, book_id: str, owner: str) -> dict[str, Any]:
        with self._lock:
            book = self._books.get(book_id)
            if not book or book.get("owner") != owner:
                raise KeyError("Libro no encontrado.")
            book_copy = json.loads(json.dumps(book))
        exported = export_kdp_package(book_copy, self.books_dir / book_id)
        with self._lock:
            book.update({
                "spec": exported["spec"],
                "interior_pdf": exported["interior_pdf"],
                "cover_pdf": exported["cover_pdf"],
                "complete_pdf": exported["complete_pdf"],
                "cover_preview": exported["cover_preview"],
                "metadata_txt": exported["metadata_txt"],
                "interior_size_mb": exported["interior_size_mb"],
                "cover_size_mb": exported["cover_size_mb"],
                "complete_size_mb": exported["complete_size_mb"],
                "status": "completed",
                "message": f"Paquete KDP re-exportado ({exported['spec']['total_pages']} páginas a 300 DPI).",
                "updated_at": time.time(),
            })
            self._save_locked()
            return self._public_book(book)
