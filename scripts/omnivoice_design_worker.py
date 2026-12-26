#!/usr/bin/env python3
"""Generate voice-design samples locally with the OmniVoice design pipeline."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--instruction-file", required=True)
    parser.add_argument("--language", default="Spanish")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    import numpy as np
    import soundfile as sf
    import torch
    from omnivoice import OmniVoice

    text = Path(args.text_file).read_text(encoding="utf-8").strip()
    instruction = Path(args.instruction_file).read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("Escribe un texto breve para escuchar la voz diseñada.")

    print("FEYMAN_PROGRESS 12 Cargando OmniVoice para diseñar la voz…", flush=True)
    if args.seed:
        torch.manual_seed(args.seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(args.seed)
    model = OmniVoice.from_pretrained(
        args.model_dir,
        device_map="cuda:0" if torch.cuda.is_available() else "cpu",
        dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
    )
    print("FEYMAN_PROGRESS 52 Creando la voz con sus características…", flush=True)
    audios = model.generate(
        text=text,
        language=args.language if args.language and args.language != "Auto" else None,
        instruct=instruction or None,
        num_step=16,
        guidance_scale=2.0,
        postprocess_output=True,
    )
    audio = audios[0] if isinstance(audios, (list, tuple)) else audios
    if isinstance(audio, torch.Tensor):
        audio = audio.detach().float().cpu().numpy()
    audio = np.asarray(audio).squeeze()
    if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
        raise RuntimeError("OmniVoice no devolvió una señal de audio válida.")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(output, audio, int(getattr(model, "sampling_rate", 24000)))
    print("FEYMAN_PROGRESS 92 Guardando la muestra de voz…", flush=True)
    print(f"FEYMAN_VOICE_DESIGN_READY {len(audio) / int(getattr(model, 'sampling_rate', 24000)):.2f}s", flush=True)


if __name__ == "__main__":
    main()
