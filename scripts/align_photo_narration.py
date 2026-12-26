from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def extract_word_timestamps(segments, duration_seconds: float) -> list[dict[str, Any]]:
    duration = float(duration_seconds)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_seconds must be positive")
    words: list[dict[str, Any]] = []
    for segment in segments:
        for word in (getattr(segment, "words", None) or []):
            text = str(getattr(word, "word", "") or "").strip()
            try:
                start = float(word.start)
                end = float(word.end)
            except (AttributeError, TypeError, ValueError):
                continue
            if not text or not math.isfinite(start) or not math.isfinite(end) or end <= start:
                continue
            if end <= 0 or start >= duration:
                continue
            words.append({
                "text": text,
                "start": round(max(0.0, start), 3),
                "end": round(min(duration, end), 3),
            })
    words.sort(key=lambda item: (item["start"], item["end"]))
    if not words:
        raise ValueError("transcription returned no word-level timestamps")
    return words


def find_local_model_dir(models_dir: str | Path) -> Path:
    snapshots = (
        Path(models_dir)
        / "whisper"
        / "models--Systran--faster-whisper-small"
        / "snapshots"
    )
    candidates = [
        path for path in snapshots.iterdir()
        if path.is_dir() and (path / "model.bin").is_file() and (path / "config.json").is_file()
    ] if snapshots.is_dir() else []
    if not candidates:
        raise FileNotFoundError(f"cached faster-whisper-small model not found under {snapshots}")
    return max(candidates, key=lambda path: path.stat().st_mtime_ns)


def transcribe_audio(audio_path: Path, model_dir: Path, duration_seconds: float) -> dict[str, Any]:
    if not audio_path.is_file():
        raise FileNotFoundError(f"audio file not found: {audio_path}")
    if not (model_dir / "model.bin").is_file() or not (model_dir / "config.json").is_file():
        raise FileNotFoundError(f"local faster-whisper model is incomplete: {model_dir}")

    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(model_dir),
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    segments, info = model.transcribe(
        str(audio_path),
        language="es",
        task="transcribe",
        beam_size=1,
        word_timestamps=True,
        vad_filter=True,
        condition_on_previous_text=True,
    )
    words = extract_word_timestamps(segments, duration_seconds)
    return {
        "language": str(getattr(info, "language", "es") or "es"),
        "words": words,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Get local Spanish word timestamps for Photo Videos")
    parser.add_argument("--audio", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--duration-seconds", required=True, type=float)
    args = parser.parse_args()
    try:
        result = transcribe_audio(Path(args.audio), Path(args.model_dir), args.duration_seconds)
    except Exception as exc:
        print(f"Photo narration alignment failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
