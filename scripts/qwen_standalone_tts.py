from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch

ENGINE_APP = Path(os.getenv("FEYMAN_ENGINE_APP", Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app"))
sys.path.insert(0, str(ENGINE_APP))
from models.TTS.qwen3.inference.qwen3_tts_model import Qwen3TTSModel  # noqa: E402


def split_text(text: str, target_words: int = 150) -> list[str]:
    sentences = [part.strip() for part in re.split(r"(?<=[.!?¡¿])\s+", text.strip()) if part.strip()]
    chunks, current, count = [], [], 0
    for sentence in sentences:
        words = len(sentence.split())
        if current and count + words > target_words:
            chunks.append(" ".join(current))
            current, count = [], 0
        current.append(sentence)
        count += words
    if current:
        chunks.append(" ".join(current))
    return chunks or [text.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script-file", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--speaker", default="aiden")
    parser.add_argument("--language", default="Spanish")
    args = parser.parse_args()

    text = Path(args.script_file).read_text(encoding="utf-8")
    chunks = split_text(text)
    print(f"[Standalone Qwen3 TTS] {len(chunks)} chunks", flush=True)
    model = None
    try:
        model = Qwen3TTSModel.from_pretrained(
            args.model_dir,
            device_map="cuda:0",
            dtype=torch.bfloat16,
        )
        speech_tokenizer = getattr(model.model, "speech_tokenizer", None)
        if speech_tokenizer is not None:
            tokenizer_module = getattr(speech_tokenizer, "model", speech_tokenizer)
            if hasattr(tokenizer_module, "to"):
                tokenizer_module.to("cuda:0")
        audio_parts = []
        sample_rate = None
        for index, chunk in enumerate(chunks, 1):
            print(f"[Standalone Qwen3 TTS] chunk {index}/{len(chunks)}", flush=True)
            wavs, sample_rate = model.generate_custom_voice(
                text=chunk,
                language=args.language,
                speaker=args.speaker,
                do_sample=True,
                temperature=0.9,
                max_new_tokens=2048,
            )
            audio_parts.append(np.asarray(wavs[0], dtype=np.float32).reshape(-1))
            del wavs
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        combined = np.concatenate(audio_parts) if audio_parts else np.zeros(1, dtype=np.float32)
        sf.write(output, combined, int(sample_rate or 24000))
        print(f"[Standalone Qwen3 TTS] wrote {output} samples={len(combined)} sr={sample_rate}", flush=True)
    finally:
        if model is not None:
            del model
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()


if __name__ == "__main__":
    main()
