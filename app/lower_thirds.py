"""Animated Broadcast Lower Thirds (CPU-only Pillow + FFmpeg) for FeymanField Shorts & Videos.

Inspired by NoeAL/Animated-Lower-Thirds:
- 4 animated styles: documental, minimal_neon, canal_cta, etiqueta_viral
- YouTube Shorts 9:16 safe-zone aware (avoids right action icons and bottom caption bar)
- Channel profiles + logo library persisted under data/lower_third_profiles.json & data/lower_third_logos/
- Keeps a clean backup copy (<op>_short_clean.mp4) so Lower Thirds can be re-applied cleanly at any time
  with 0% GPU usage and 0 voice-speed alteration.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
PROFILES_FILE = DATA_DIR / "lower_third_profiles.json"
LOGOS_DIR = DATA_DIR / "lower_third_logos"

VALID_STYLES = {"documental", "minimal_neon", "canal_cta", "etiqueta_viral"}
VALID_POSITIONS = {"bottom_edge", "bottom_low", "bottom_safe", "lower_mid", "top_safe"}
VALID_TIMINGS = {"intro", "intro_outro", "always", "custom"}

FONT_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_MEDIUM_CANDIDATES = [
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-M.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
FONT_REGULAR_CANDIDATES = [
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _pick_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(10, int(size))
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _parse_hex_color(value: str, fallback: tuple[int, int, int] = (216, 255, 87)) -> tuple[int, int, int]:
    raw = str(value or "").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    return fallback


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _ease_in_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t ** 3


def _ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.35
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def _clamp_int(val: float, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(val))))


def normalize_lower_third_config(raw: Any) -> dict[str, Any]:
    """Sanitize and normalize a Lower Third configuration dict."""
    if not isinstance(raw, dict):
        return {"enabled": False}
    enabled = bool(raw.get("enabled"))
    style = str(raw.get("style") or "documental").strip().lower()
    if style not in VALID_STYLES:
        style = "documental"
    position = str(raw.get("position") or "bottom_safe").strip().lower()
    if position not in VALID_POSITIONS:
        position = "bottom_safe"
    timing = str(raw.get("timing") or "intro").strip().lower()
    if timing not in VALID_TIMINGS:
        timing = "intro"
    accent = str(raw.get("accent_color") or "#d8ff57").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?", accent):
        accent = "#d8ff57"
    try:
        start_sec = max(0.0, min(600.0, float(raw.get("start_sec", 1.5))))
    except (TypeError, ValueError):
        start_sec = 1.5
    try:
        duration_sec = max(1.5, min(600.0, float(raw.get("duration_sec", 6.0))))
    except (TypeError, ValueError):
        duration_sec = 6.0

    logo_filename = Path(str(raw.get("logo_filename") or "")).name
    if logo_filename in {".", ".."} or not re.fullmatch(r"[A-Za-z0-9._-]{0,120}", logo_filename):
        logo_filename = ""

    return {
        "enabled": enabled,
        "profile_id": str(raw.get("profile_id") or "").strip()[:64],
        "style": style,
        "position": position,
        "timing": timing,
        "start_sec": round(start_sec, 2),
        "duration_sec": round(duration_sec, 2),
        "title": str(raw.get("title") or "").strip()[:110],
        "channel_name": str(raw.get("channel_name") or "").strip()[:64],
        "channel_handle": str(raw.get("channel_handle") or "").strip()[:48],
        "subtitle": str(raw.get("subtitle") or "").strip()[:90],
        "badge_text": str(raw.get("badge_text") or "").strip()[:32],
        "cta_text": str(raw.get("cta_text") or "SUSCRÍBETE").strip()[:28],
        "accent_color": accent,
        "logo_filename": logo_filename,
        "show_subscribe_pill": bool(raw.get("show_subscribe_pill", True)),
    }


def load_profiles() -> list[dict[str, Any]]:
    PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not PROFILES_FILE.is_file():
        return []
    try:
        items = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except Exception:
        return []


def save_profiles(profiles: list[dict[str, Any]]) -> None:
    PROFILES_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROFILES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(profiles, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, PROFILES_FILE)


def upsert_profile(raw: dict[str, Any]) -> dict[str, Any]:
    profiles = load_profiles()
    pid = str(raw.get("id") or "").strip() or uuid.uuid4().hex[:10]
    cfg = normalize_lower_third_config({**raw, "enabled": True})
    entry = {
        "id": pid,
        "name": str(raw.get("name") or cfg["channel_name"] or "Canal sin nombre").strip()[:60],
        "channel_name": cfg["channel_name"],
        "channel_handle": cfg["channel_handle"],
        "subtitle": cfg["subtitle"],
        "badge_text": cfg["badge_text"],
        "cta_text": cfg["cta_text"],
        "accent_color": cfg["accent_color"],
        "style": cfg["style"],
        "position": cfg["position"],
        "timing": cfg["timing"],
        "start_sec": cfg["start_sec"],
        "duration_sec": cfg["duration_sec"],
        "logo_filename": cfg["logo_filename"],
        "show_subscribe_pill": cfg["show_subscribe_pill"],
        "updated_at": time.time(),
    }
    replaced = False
    for i, item in enumerate(profiles):
        if item.get("id") == pid:
            profiles[i] = entry
            replaced = True
            break
    if not replaced:
        profiles.insert(0, entry)
    save_profiles(profiles)
    return entry


def delete_profile(profile_id: str) -> bool:
    profiles = load_profiles()
    new_list = [p for p in profiles if p.get("id") != profile_id]
    if len(new_list) == len(profiles):
        return False
    save_profiles(new_list)
    return True


def save_logo_bytes(data_bytes: bytes, original_name: str = "logo.png") -> dict[str, str]:
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    ext = Path(original_name).suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
        ext = ".png"
    filename = f"lt_logo_{uuid.uuid4().hex[:10]}.png"
    out_path = LOGOS_DIR / filename
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
        tmp.write(data_bytes)
        tmp_path = Path(tmp.name)
    try:
        with Image.open(tmp_path) as im:
            im = im.convert("RGBA")
            # Square center-crop & normalize to crisp 256x256 PNG
            w, h = im.size
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            im = im.crop((left, top, left + side, top + side)).resize((256, 256), Image.Resampling.LANCZOS)
            im.save(out_path, format="PNG")
    finally:
        tmp_path.unlink(missing_ok=True)
    return {"logo_filename": filename, "logo_url": f"/api/youtube/shorts/lower-thirds/logos/{filename}"}


def save_logo_from_data_url(data_url: str, filename: str = "logo.png") -> dict[str, str]:
    raw = str(data_url or "").strip()
    if "," in raw and raw.startswith("data:"):
        raw = raw.split(",", 1)[1]
    blob = base64.b64decode(raw)
    if not blob or len(blob) > 10 * 1024 * 1024:
        raise ValueError("El logo debe ser una imagen válida menor a 10 MB.")
    return save_logo_bytes(blob, filename)


def _load_circular_logo(logo_filename: str, size: int, ring_rgb: tuple[int, int, int] | None = None, ring_px: int = 0) -> Image.Image | None:
    if not logo_filename:
        return None
    path = LOGOS_DIR / Path(logo_filename).name
    if not path.is_file():
        return None
    try:
        im = Image.open(path).convert("RGBA")
        inner = max(16, size - ring_px * 2)
        im = im.resize((inner, inner), Image.Resampling.LANCZOS)
        mask = Image.new("L", (inner, inner), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, inner - 1, inner - 1), fill=255)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        if ring_rgb and ring_px > 0:
            ImageDraw.Draw(canvas).ellipse((0, 0, size - 1, size - 1), fill=(*ring_rgb, 245))
        canvas.paste(im, (ring_px, ring_px), mask)
        return canvas
    except Exception:
        return None


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    txt = str(text or "").strip()
    if not txt or max_width <= 20:
        return txt
    bbox = draw.textbbox((0, 0), txt, font=font)
    if bbox[2] - bbox[0] <= max_width:
        return txt
    ellipsis = "…"
    lo, hi = 1, len(txt)
    best = ellipsis
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = txt[:mid].rstrip() + ellipsis
        bb = draw.textbbox((0, 0), cand, font=font)
        if bb[2] - bb[0] <= max_width:
            best = cand
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _render_lower_third_frame(
    strip_w: int,
    strip_h: int,
    cfg: dict[str, Any],
    logo_img: Image.Image | None,
    progress_in: float,
    progress_out: float,
    pulse_phase: float = 0.0,
    is_vertical: bool = True,
) -> Image.Image:
    """Render one crisp RGBA frame of the animated Lower Third onto a (strip_w x strip_h) canvas."""
    # Supersample 2x? At 1080p strip_w=1080, Pillow 12 FreeType + rounded_rectangle is already razor sharp
    img = Image.new("RGBA", (strip_w, strip_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    p_in = _ease_out_cubic(progress_in)
    p_out = _ease_in_cubic(progress_out)
    vis = max(0.0, min(1.0, p_in * (1.0 - p_out)))
    if vis <= 0.005:
        return img

    accent = _parse_hex_color(cfg.get("accent_color", "#d8ff57"))
    style = cfg.get("style", "documental")
    title = cfg.get("title") or cfg.get("channel_name") or "FeymanField Shorts"
    channel = cfg.get("channel_name") or ""
    handle = cfg.get("channel_handle") or ""
    subtitle = cfg.get("subtitle") or ""
    badge = cfg.get("badge_text") or ""
    cta = cfg.get("cta_text") or "SUSCRÍBETE"
    show_cta = bool(cfg.get("show_subscribe_pill", True))

    # Build secondary line cleanly
    meta_parts = []
    if channel and channel.lower() != title.lower():
        meta_parts.append(channel)
    if handle:
        meta_parts.append(handle if handle.startswith("@") else f"@{handle}")
    if subtitle:
        meta_parts.append(subtitle)
    secondary_line = "  ·  ".join(meta_parts) if meta_parts else (subtitle or handle or "Suscríbete para más")

    # Safe margins: for 9:16 vertical Shorts keep right ~16% clear for YouTube buttons!
    s = strip_w / (1080.0 if is_vertical else 1920.0)
    margin_left = int(round((44 if is_vertical else 72) * s))
    margin_right = int(round((176 if is_vertical else 720) * s))
    max_card_w = max(240, strip_w - margin_left - margin_right)

    f_title = _pick_font(FONT_BOLD_CANDIDATES, int(round(36 * s)))
    f_sub = _pick_font(FONT_MEDIUM_CANDIDATES, int(round(24 * s)))
    f_badge = _pick_font(FONT_BOLD_CANDIDATES, int(round(19 * s)))
    f_cta = _pick_font(FONT_BOLD_CANDIDATES, int(round(19 * s)))

    slide_offset = int(round(((1.0 - p_in) * -90.0 + p_out * -75.0) * s))
    alpha_mul = vis

    def col_a(rgb: tuple[int, int, int], a: int) -> tuple[int, int, int, int]:
        return (rgb[0], rgb[1], rgb[2], _clamp_int(a * alpha_mul, 0, 255))

    # ------------------------------------------------------------------
    # STYLE 1: DOCUMENTAL / CINE (NoeAL Classic Pro vertical bar + frosted card)
    # ------------------------------------------------------------------
    if style == "documental":
        card_h = int(round(132 * s))
        card_y = (strip_h - card_h) // 2
        bar_w = max(5, int(round(10 * s)))
        logo_sz = int(round(82 * s)) if logo_img else 0
        pad_x = int(round(22 * s))
        text_x_rel = bar_w + pad_x + (logo_sz + int(round(18 * s)) if logo_sz else 0)
        avail_text_w = max(140, max_card_w - text_x_rel - pad_x)

        t_str = _fit_text(draw, title, f_title, avail_text_w)
        s_str = _fit_text(draw, secondary_line, f_sub, avail_text_w)
        tw = draw.textbbox((0, 0), t_str, font=f_title)[2]
        sw = draw.textbbox((0, 0), s_str, font=f_sub)[2]
        card_w = min(max_card_w, max(int(round(360 * s)), text_x_rel + max(tw, sw) + pad_x + int(round(14 * s))))

        card_x = margin_left + slide_offset
        # Soft drop shadow
        shadow_pad = max(2, int(round(8 * s)))
        draw.rounded_rectangle(
            (card_x + shadow_pad, card_y + shadow_pad, card_x + card_w + shadow_pad, card_y + card_h + shadow_pad),
            radius=int(round(16 * s)),
            fill=col_a((0, 0, 0), 115),
        )
        # Main frosted dark card
        draw.rounded_rectangle(
            (card_x, card_y, card_x + card_w, card_y + card_h),
            radius=int(round(16 * s)),
            fill=col_a((11, 15, 24), 218),
            outline=col_a((255, 255, 255), 36),
            width=max(1, int(round(2 * s))),
        )
        # Animated vertical accent bar (grows from center vertically on enter!)
        bar_h = int(round(card_h * min(1.0, p_in * 1.25)))
        bar_y0 = card_y + (card_h - bar_h) // 2
        draw.rounded_rectangle(
            (card_x, bar_y0, card_x + bar_w + int(round(4 * s)), bar_y0 + bar_h),
            radius=int(round(6 * s)),
            fill=col_a(accent, 255),
        )
        # Channel logo
        if logo_img and logo_sz > 0:
            l_im = logo_img.resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            if alpha_mul < 0.99:
                a_ch = l_im.split()[3].point(lambda px: int(px * alpha_mul))
                l_im.putalpha(a_ch)
            img.alpha_composite(l_im, (card_x + bar_w + pad_x, card_y + (card_h - logo_sz) // 2))

        # Crisp text
        tx = card_x + text_x_rel
        draw.text((tx, card_y + int(round(24 * s))), t_str, font=f_title, fill=col_a((248, 250, 252), 255))
        draw.text((tx, card_y + int(round(74 * s))), s_str, font=f_sub, fill=col_a(accent, 235))

    # ------------------------------------------------------------------
    # STYLE 2: MINIMALISTA NEÓN (NoeAL Modern Line — zero box, sleek expanding glow bar)
    # ------------------------------------------------------------------
    elif style == "minimal_neon":
        mid_y = strip_h // 2 + int(round(6 * s))
        logo_sz = int(round(74 * s)) if logo_img else 0
        x0 = margin_left + int(round(slide_offset * 0.6))
        tx = x0 + (logo_sz + int(round(18 * s)) if logo_sz else 0)
        avail_w = max(140, max_card_w - (logo_sz + int(round(18 * s)) if logo_sz else 0))

        t_str = _fit_text(draw, title, f_title, avail_w)
        s_str = _fit_text(draw, secondary_line, f_sub, avail_w)
        tw = draw.textbbox((0, 0), t_str, font=f_title)[2]
        sw = draw.textbbox((0, 0), s_str, font=f_sub)[2]
        line_target_w = min(avail_w, max(tw, sw) + int(round(32 * s)))
        line_w = max(8, int(round(line_target_w * min(1.0, p_in * 1.15) * (1.0 - p_out))))

        # Subtle dark readability scrim behind text
        scrim_h = int(round(120 * s))
        draw.rounded_rectangle(
            (x0 - int(round(14 * s)), mid_y - int(round(62 * s)), tx + line_target_w + int(round(18 * s)), mid_y + int(round(58 * s))),
            radius=int(round(18 * s)),
            fill=col_a((6, 9, 15), 125),
        )
        # Expanding glowing accent line
        line_h = max(3, int(round(5 * s)))
        draw.rounded_rectangle((tx, mid_y - 2, tx + line_w, mid_y + line_h + 2), radius=4, fill=col_a(accent, 95))
        draw.rounded_rectangle((tx, mid_y, tx + line_w, mid_y + line_h), radius=3, fill=col_a(accent, 255))

        if logo_img and logo_sz > 0:
            l_im = logo_img.resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            if alpha_mul < 0.99:
                l_im.putalpha(l_im.split()[3].point(lambda px: int(px * alpha_mul)))
            img.alpha_composite(l_im, (x0, mid_y - logo_sz // 2))

        # Drop-shadowed text emerging above & below the neon line
        rise = int(round((1.0 - p_in) * 18 * s))
        sh = max(2, int(round(3 * s)))
        draw.text((tx + sh, mid_y - int(round(48 * s)) + rise + sh), t_str, font=f_title, fill=col_a((0, 0, 0), 190))
        draw.text((tx, mid_y - int(round(48 * s)) + rise), t_str, font=f_title, fill=col_a((255, 255, 255), 255))
        draw.text((tx + sh, mid_y + int(round(15 * s)) - rise + sh), s_str, font=f_sub, fill=col_a((0, 0, 0), 185))
        draw.text((tx, mid_y + int(round(15 * s)) - rise), s_str, font=f_sub, fill=col_a((225, 234, 246), 245))

    # ------------------------------------------------------------------
    # STYLE 3: TARJETA CANAL + SUSCRÍBETE (YouTube Shorts Creator Card)
    # ------------------------------------------------------------------
    elif style == "canal_cta":
        card_h = int(round(146 * s))
        card_y = (strip_h - card_h) // 2
        pad_x = int(round(20 * s))
        logo_sz = int(round(88 * s)) if logo_img else 0
        text_x_rel = pad_x + (logo_sz + int(round(18 * s)) if logo_sz else 0)

        cta_w = 0
        cta_h = int(round(36 * s))
        if show_cta and cta:
            cta_bb = draw.textbbox((0, 0), cta.upper(), font=f_cta)
            cta_w = (cta_bb[2] - cta_bb[0]) + int(round(34 * s))

        avail_top_w = max(120, max_card_w - text_x_rel - pad_x - (cta_w + int(round(14 * s)) if cta_w else 0))
        avail_bot_w = max(140, max_card_w - text_x_rel - pad_x)

        ch_label = channel or handle or "Tu Canal"
        ch_str = _fit_text(draw, ch_label, f_title, avail_top_w)
        vid_str = _fit_text(draw, title if title.lower() != ch_label.lower() else secondary_line, f_sub, avail_bot_w)
        sub_handle = handle if (handle and handle.lower() != ch_label.lower()) else subtitle
        sub_handle = _fit_text(draw, sub_handle, f_badge, avail_bot_w) if sub_handle else ""

        card_w = max_card_w
        card_x = margin_left + slide_offset

        # Shadow + sleek rounded card
        sh = max(2, int(round(8 * s)))
        draw.rounded_rectangle((card_x + sh, card_y + sh, card_x + card_w + sh, card_y + card_h + sh), radius=int(round(24 * s)), fill=col_a((0, 0, 0), 125))
        draw.rounded_rectangle(
            (card_x, card_y, card_x + card_w, card_y + card_h),
            radius=int(round(24 * s)),
            fill=col_a((14, 17, 26), 224),
            outline=col_a(accent, 145),
            width=max(2, int(round(2.5 * s))),
        )
        if logo_img and logo_sz > 0:
            l_im = logo_img.resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            if alpha_mul < 0.99:
                l_im.putalpha(l_im.split()[3].point(lambda px: int(px * alpha_mul)))
            img.alpha_composite(l_im, (card_x + pad_x, card_y + (card_h - logo_sz) // 2))

        tx = card_x + text_x_rel
        draw.text((tx, card_y + int(round(20 * s))), ch_str, font=f_title, fill=col_a((255, 255, 255), 255))
        draw.text((tx, card_y + int(round(68 * s))), vid_str, font=f_sub, fill=col_a((214, 224, 238), 245))
        if sub_handle:
            draw.text((tx, card_y + int(round(104 * s))), sub_handle, font=f_badge, fill=col_a(accent, 230))

        # Subscribe pill with gentle breathing highlight
        if cta_w > 0:
            pulse = 0.5 + 0.5 * math.sin(pulse_phase * 2.0 * math.pi)
            pill_rgb = (232, int(36 + 22 * pulse), int(48 + 20 * pulse))
            px1 = card_x + card_w - pad_x
            px0 = px1 - cta_w
            py0 = card_y + int(round(22 * s))
            draw.rounded_rectangle((px0, py0, px1, py0 + cta_h), radius=cta_h // 2, fill=col_a(pill_rgb, 250))
            tbb = draw.textbbox((0, 0), cta.upper(), font=f_cta)
            draw.text((px0 + (cta_w - (tbb[2] - tbb[0])) // 2, py0 + (cta_h - (tbb[3] - tbb[1])) // 2 - int(round(2 * s))), cta.upper(), font=f_cta, fill=col_a((255, 255, 255), 255))

    # ------------------------------------------------------------------
    # STYLE 4: ETIQUETA VIRAL / DATOS (Top accent badge pill + bold dark slab)
    # ------------------------------------------------------------------
    else:
        badge_txt = (badge or "HISTORIA REAL").upper()
        badge_h = int(round(38 * s))
        card_h = int(round(118 * s))
        total_h = badge_h + card_h - int(round(6 * s))
        top_y = (strip_h - total_h) // 2
        card_y = top_y + badge_h - int(round(6 * s))

        pad_x = int(round(20 * s))
        logo_sz = int(round(74 * s)) if logo_img else 0
        text_x_rel = pad_x + (logo_sz + int(round(16 * s)) if logo_sz else 0)
        avail_w = max(140, max_card_w - text_x_rel - pad_x)

        t_str = _fit_text(draw, title, f_title, avail_w)
        s_str = _fit_text(draw, secondary_line, f_sub, avail_w)
        tw = draw.textbbox((0, 0), t_str, font=f_title)[2]
        sw = draw.textbbox((0, 0), s_str, font=f_sub)[2]
        card_w = min(max_card_w, max(int(round(360 * s)), text_x_rel + max(tw, sw) + pad_x + int(round(14 * s))))
        card_x = margin_left + slide_offset

        # Main dark slab
        sh = max(2, int(round(7 * s)))
        draw.rounded_rectangle((card_x + sh, card_y + sh, card_x + card_w + sh, card_y + card_h + sh), radius=int(round(14 * s)), fill=col_a((0, 0, 0), 120))
        draw.rounded_rectangle(
            (card_x, card_y, card_x + card_w, card_y + card_h),
            radius=int(round(14 * s)),
            fill=col_a((12, 16, 25), 226),
            outline=col_a((255, 255, 255), 32),
            width=max(1, int(round(2 * s))),
        )
        # Top accent badge pill
        bbb = draw.textbbox((0, 0), badge_txt, font=f_badge)
        bw = min(card_w - int(round(20 * s)), (bbb[2] - bbb[0]) + int(round(32 * s)))
        bx = card_x + int(round(14 * s))
        draw.rounded_rectangle((bx, top_y, bx + bw, top_y + badge_h), radius=int(round(10 * s)), fill=col_a(accent, 255))
        # Dark readable text inside bright accent badge (auto-contrast!)
        lum = 0.299 * accent[0] + 0.587 * accent[1] + 0.114 * accent[2]
        badge_fg = (12, 15, 22) if lum > 140 else (255, 255, 255)
        draw.text((bx + (bw - (bbb[2] - bbb[0])) // 2, top_y + (badge_h - (bbb[3] - bbb[1])) // 2 - int(round(2 * s))), badge_txt, font=f_badge, fill=col_a(badge_fg, 255))

        if logo_img and logo_sz > 0:
            l_im = logo_img.resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            if alpha_mul < 0.99:
                l_im.putalpha(l_im.split()[3].point(lambda px: int(px * alpha_mul)))
            img.alpha_composite(l_im, (card_x + pad_x, card_y + (card_h - logo_sz) // 2 + int(round(4 * s))))

        tx = card_x + text_x_rel
        draw.text((tx, card_y + int(round(20 * s))), t_str, font=f_title, fill=col_a((250, 252, 255), 255))
        draw.text((tx, card_y + int(round(68 * s))), s_str, font=f_sub, fill=col_a((202, 214, 230), 240))

    return img


def _probe_video(ffprobe_bin: str, video_path: Path) -> tuple[int, int, float, float]:
    res = subprocess.run(
        [
            ffprobe_bin, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate,duration:format=duration",
            "-of", "json", str(video_path),
        ],
        capture_output=True, text=True, timeout=30, check=True,
    )
    data = json.loads(res.stdout or "{}")
    stream = (data.get("streams") or [{}])[0]
    w = int(stream.get("width") or 720)
    h = int(stream.get("height") or 1280)
    dur = float(stream.get("duration") or data.get("format", {}).get("duration") or 60.0)
    fps_raw = str(stream.get("r_frame_rate") or "24/1")
    try:
        if "/" in fps_raw:
            num, den = fps_raw.split("/", 1)
            fps = float(num) / max(1.0, float(den))
        else:
            fps = float(fps_raw)
    except Exception:
        fps = 24.0
    fps = max(15.0, min(60.0, fps))
    return w, h, fps, dur


def _build_overlay_mov(
    ffmpeg_bin: str,
    out_mov: Path,
    strip_w: int,
    strip_h: int,
    fps: float,
    clip_duration: float,
    cfg: dict[str, Any],
    is_vertical: bool,
) -> None:
    """Render an animated transparent RGBA overlay MOV strip via fast piped rawvideo -> png-in-mov."""
    accent = _parse_hex_color(cfg.get("accent_color", "#d8ff57"))
    logo_img = _load_circular_logo(cfg.get("logo_filename", ""), 128, ring_rgb=accent, ring_px=4)

    total_frames = max(12, int(round(clip_duration * fps)))
    in_frames = max(6, min(total_frames // 3, int(round(0.55 * fps))))
    out_frames = max(6, min(total_frames // 3, int(round(0.45 * fps))))
    hold_end = total_frames - out_frames

    cmd = [
        ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{strip_w}x{strip_h}", "-r", f"{fps:.3f}",
        "-i", "-",
        "-c:v", "qtrle", "-pix_fmt", "argb",
        str(out_mov),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    cached_hold_bytes: bytes | None = None
    needs_pulse = (cfg.get("style") == "canal_cta" and cfg.get("show_subscribe_pill", True))

    try:
        for f in range(total_frames):
            if f < in_frames:
                p_in = (f + 1) / float(in_frames)
                p_out = 0.0
                frame = _render_lower_third_frame(strip_w, strip_h, cfg, logo_img, p_in, p_out, f / fps, is_vertical)
                proc.stdin.write(frame.tobytes())
            elif f < hold_end:
                if needs_pulse:
                    # Subtle 1.5s pulse loop on Subscribe button
                    frame = _render_lower_third_frame(strip_w, strip_h, cfg, logo_img, 1.0, 0.0, (f / fps) * 0.65, is_vertical)
                    proc.stdin.write(frame.tobytes())
                else:
                    if cached_hold_bytes is None:
                        frame = _render_lower_third_frame(strip_w, strip_h, cfg, logo_img, 1.0, 0.0, 0.0, is_vertical)
                        cached_hold_bytes = frame.tobytes()
                    proc.stdin.write(cached_hold_bytes)
            else:
                p_out = (f - hold_end + 1) / float(out_frames)
                frame = _render_lower_third_frame(strip_w, strip_h, cfg, logo_img, 1.0, p_out, f / fps, is_vertical)
                proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait(timeout=180)
        if rc != 0:
            raise RuntimeError(f"FFmpeg overlay strip failed (rc={rc}): {stderr[:400]}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise


def apply_lower_third_to_video(
    input_video: Path,
    output_video: Path,
    raw_config: dict[str, Any],
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str = "ffprobe",
) -> Path:
    """Burn an animated Lower Third onto input_video (CPU-only, preserves original audio & exact duration)."""
    cfg = normalize_lower_third_config(raw_config)
    if not cfg.get("enabled"):
        if input_video.resolve() != output_video.resolve():
            shutil.copy2(input_video, output_video)
        return output_video

    vid_w, vid_h, fps, total_dur = _probe_video(ffprobe_bin, input_video)
    is_vertical = vid_h >= vid_w
    s = vid_w / (1080.0 if is_vertical else 1920.0)
    strip_w = vid_w
    strip_h = max(140, int(round(210 * s)))
    # Ensure even dimensions
    strip_h += strip_h % 2

    pos = cfg.get("position", "bottom_safe")
    if is_vertical:
        if pos == "top_safe":
            overlay_y = int(round(vid_h * 0.09))
        elif pos == "lower_mid":
            overlay_y = int(round(vid_h * 0.56))
        elif pos == "bottom_low":
            overlay_y = int(round(vid_h * 0.78))
        elif pos == "bottom_edge":
            overlay_y = int(round(vid_h * 0.85))
        else:  # bottom_safe: clears YouTube Shorts caption & red progress bar!
            overlay_y = int(round(vid_h * 0.67))
    else:
        if pos == "top_safe":
            overlay_y = int(round(vid_h * 0.06))
        elif pos == "lower_mid":
            overlay_y = int(round(vid_h * 0.68))
        elif pos == "bottom_low":
            overlay_y = int(round(vid_h * 0.83))
        elif pos == "bottom_edge":
            overlay_y = int(round(vid_h * 0.89))
        else:
            overlay_y = int(round(vid_h * 0.77))
    overlay_y = max(0, min(vid_h - strip_h, overlay_y))

    timing = cfg.get("timing", "intro")
    windows: list[tuple[float, float]] = []
    if timing == "always":
        start = min(1.0, max(0.0, total_dur * 0.05))
        dur = max(1.5, total_dur - start - 0.25)
        windows.append((start, dur))
    elif timing == "intro_outro":
        intro_s = min(1.5, max(0.0, total_dur * 0.05))
        intro_d = min(5.5, max(2.0, total_dur * 0.35))
        windows.append((intro_s, intro_d))
        if total_dur >= 14.0:
            outro_d = min(5.5, max(2.5, total_dur * 0.22))
            outro_s = max(intro_s + intro_d + 1.5, total_dur - outro_d - 0.6)
            if outro_s + 1.5 < total_dur:
                windows.append((outro_s, min(outro_d, total_dur - outro_s - 0.2)))
    elif timing == "custom":
        st = min(max(0.0, cfg["start_sec"]), max(0.0, total_dur - 1.5))
        du = min(max(1.5, cfg["duration_sec"]), max(1.5, total_dur - st - 0.1))
        windows.append((st, du))
    else:  # intro
        st = min(1.5, max(0.0, total_dur * 0.05))
        du = min(6.0, max(2.0, total_dur - st - 0.3))
        windows.append((st, du))

    with tempfile.TemporaryDirectory(prefix="ff_lt_") as tmpdir:
        tmp_path = Path(tmpdir)
        cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-y", "-i", str(input_video)]
        filter_parts = []
        last_label = "0:v"

        # Reuse the same overlay MOV if both windows share duration, otherwise build per window
        for idx, (win_start, win_dur) in enumerate(windows):
            ov_mov = tmp_path / f"lt_{idx}.mov"
            _build_overlay_mov(ffmpeg_bin, ov_mov, strip_w, strip_h, fps, win_dur, cfg, is_vertical)
            cmd.extend(["-itsoffset", f"{win_start:.3f}", "-i", str(ov_mov)])
            in_idx = idx + 1
            out_label = f"v{idx}"
            win_end = win_start + win_dur
            filter_parts.append(
                f"[{last_label}][{in_idx}:v]overlay=x=0:y={overlay_y}:eof_action=pass:enable='between(t,{win_start:.3f},{win_end:.3f})'[{out_label}]"
            )
            last_label = out_label

        out_tmp = output_video.with_name(output_video.stem + "_lt_tmp.mp4")
        cmd.extend([
            "-filter_complex", ";".join(filter_parts),
            "-map", f"[{last_label}]",
            "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(out_tmp),
        ])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=420)
        if proc.returncode != 0:
            out_tmp.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg lower-third composite failed: {proc.stderr[:500]}")
        os.replace(out_tmp, output_video)
    return output_video
