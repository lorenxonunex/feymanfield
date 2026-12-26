#!/usr/bin/env python3
"""Transcribe a FeymanField voice reference with its cached Whisper Small model."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", required=True)
    parser.add_argument("--model-dir", required=True)
    args = parser.parse_args()
    audio = Path(args.audio)
    model_dir = Path(args.model_dir)
    if not audio.is_file():
        raise FileNotFoundError("No se encontró el audio de referencia.")
    if not (model_dir / "model.bin").is_file() or not (model_dir / "config.json").is_file():
        raise FileNotFoundError("No se encontró completo el modelo local faster-whisper-small.")
    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(model_dir), device="cpu", compute_type="int8", cpu_threads=4,
        local_files_only=True,
    )
    segments, info = model.transcribe(
        str(audio), task="transcribe", beam_size=1, vad_filter=True,
        condition_on_previous_text=True,
    )
    text = " ".join((segment.text or "").strip() for segment in segments).strip()
    if not text:
        raise RuntimeError("Whisper no encontró voz reconocible en la muestra.")
    print(json.dumps({"text": text, "language": str(getattr(info, "language", "") or "")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
