from __future__ import annotations

import math
import re
from typing import Any


def _normalized_excerpt(words: list[str]) -> str:
    text = " ".join(part.strip() for part in words if part and part.strip())
    text = re.sub(r"\s+([,.;:!?…])", r"\1", text)
    text = re.sub(r"([¿¡])\s+", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()


def photo_video_frame_count(duration_seconds: float, fps: int = 24) -> int:
    """Round a still segment up to full CFR frames so it never ends early."""
    try:
        duration = float(duration_seconds)
        frame_rate = int(fps)
    except (TypeError, ValueError) as exc:
        raise ValueError("duration_seconds and fps must be positive numbers") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_seconds must be greater than zero")
    if frame_rate <= 0 or float(fps) != frame_rate:
        raise ValueError("fps must be a positive integer")
    return max(1, math.ceil(duration * frame_rate - 1e-9))


def build_photo_segments(
    duration_seconds: float,
    words: list[dict[str, Any]],
    max_seconds: float = 25.0,
) -> list[dict[str, Any]]:
    """Split measured narration into ordered visual slots using ASR word times."""
    try:
        duration = float(duration_seconds)
        maximum = float(max_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("duration and max_seconds must be positive numbers") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration must be greater than zero")
    if not math.isfinite(maximum) or maximum <= 0:
        raise ValueError("max_seconds must be greater than zero")
    if not isinstance(words, list):
        raise ValueError("word timestamps must be a list")

    timed_words: list[tuple[float, str]] = []
    for item in words:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        if not text or not math.isfinite(start) or not math.isfinite(end) or end <= start:
            continue
        if end <= 0 or start >= duration:
            continue
        start = max(0.0, start)
        end = min(duration, end)
        timed_words.append(((start + end) / 2.0, text))

    if not timed_words:
        raise ValueError("word timestamps contain no usable spoken words")
    timed_words.sort(key=lambda item: item[0])

    slot_count = max(1, math.ceil(duration / maximum))
    result = []
    for index in range(slot_count):
        start = round(index * maximum, 3)
        end = round(min(duration, (index + 1) * maximum), 3)
        excerpt_words = [
            text for midpoint, text in timed_words
            if start <= midpoint < end or (index == slot_count - 1 and midpoint == duration)
        ]
        result.append({
            "sequence": index + 1,
            "start": start,
            "end": end,
            "duration_seconds": round(end - start, 3),
            "narration_excerpt": _normalized_excerpt(excerpt_words),
        })
    return result


def validate_photo_timeline(segments: list[dict[str, Any]], duration_seconds: float, max_seconds: float = 25.0) -> None:
    """Reject gaps, overlaps, invalid order, or slots beyond the still limit."""
    duration = float(duration_seconds)
    maximum = float(max_seconds)
    expected_count = max(1, math.ceil(duration / maximum))
    if len(segments) != expected_count:
        raise ValueError(f"expected {expected_count} photo segments, received {len(segments)}")
    cursor = 0.0
    for index, segment in enumerate(segments, 1):
        start = float(segment["start"])
        end = float(segment["end"])
        slot_duration = float(segment["duration_seconds"])
        if segment.get("sequence") != index:
            raise ValueError("photo segments are not in sequential order")
        if abs(start - cursor) > 0.001 or end <= start:
            raise ValueError("photo timeline has a gap, overlap, or empty segment")
        if slot_duration > maximum + 0.001 or abs((end - start) - slot_duration) > 0.001:
            raise ValueError("photo segment exceeds its limit or has inconsistent duration")
        cursor = end
    if abs(cursor - duration) > 0.001:
        raise ValueError("photo timeline does not cover the measured narration duration")
