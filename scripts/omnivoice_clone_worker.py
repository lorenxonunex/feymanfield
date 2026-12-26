#!/usr/bin/env python3
"""One-shot local OmniVoice clone worker owned by FeymanField."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--reference-text", default="")
    parser.add_argument("--reference-text-output", default="")
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--language", default="Spanish")
    parser.add_argument("--output", required=True)
    parser.add_argument("--target-duration", type=float, default=0.0)
    parser.add_argument("--min-speed", type=float, default=0.88)
    parser.add_argument("--max-speed", type=float, default=1.15)
    parser.add_argument("--num-step", type=int, default=16)
    parser.add_argument("--guidance-scale", type=float, default=2.0)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--denoise", choices=("true", "false"), default="true")
    parser.add_argument("--preprocess-prompt", choices=("true", "false"), default="true")
    parser.add_argument("--postprocess-output", choices=("true", "false"), default="true")
    args = parser.parse_args()

    import numpy as np
    import soundfile as sf
    import torch
    from omnivoice import OmniVoice

    if not torch.cuda.is_available():
        raise RuntimeError("No se detectó CUDA; OmniVoice requiere la GPU para esta cola.")

    # Transformers detects the installed TorchCodec package and imports it
    # while decoding an in-memory ASR waveform. In this bundled environment
    # TorchCodec's FFmpeg shared libraries are incomplete; the ASR pipeline
    # already receives decoded WAV samples, so its array path needs no codec.
    import transformers.pipelines.automatic_speech_recognition as asr_pipeline
    asr_pipeline.is_torchcodec_available = lambda: False

    text = Path(args.text_file).read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError("Escribe el texto que quieres sintetizar.")
    print("FEYMAN_PROGRESS 12 Cargando OmniVoice en la GPU asignada…", flush=True)
    model = OmniVoice.from_pretrained(
        args.model_dir,
        device_map="cuda:0",
        dtype=torch.float16,
    )
    print("FEYMAN_PROGRESS 55 Preparando la referencia de voz…", flush=True)
    reference_text = args.reference_text.strip()
    try:
        reference_audio, reference_rate = sf.read(args.reference, dtype="float32", always_2d=False)
    except Exception as exc:
        raise RuntimeError("No se pudo abrir la muestra de voz en el clonador local.") from exc
    if getattr(reference_audio, "ndim", 1) == 2:
        reference_audio = reference_audio.mean(axis=1)
    if reference_audio.ndim != 1 or not reference_audio.size:
        raise RuntimeError("La muestra de voz no contiene audio legible.")
    # OmniVoice's Whisper ASR rejects inputs longer than 30 seconds. Keep the
    # transcript and conditioning audio aligned by using the first 10 seconds.
    if not reference_text:
        if reference_rate <= 0 or reference_audio.size < reference_rate * 3:
            raise RuntimeError("La muestra de voz necesita al menos tres segundos de voz limpia.")
        reference_audio = reference_audio[: reference_rate * 10]
    reference_audio = np.ascontiguousarray(reference_audio, dtype=np.float32)
    reference_text_output = Path(args.reference_text_output) if args.reference_text_output else Path(args.reference).parent / ".omnivoice-cache" / f"{Path(args.reference).stem}.txt"
    reference_text_output.parent.mkdir(parents=True, exist_ok=True)
    if not reference_text and reference_text_output.is_file():
        reference_text = reference_text_output.read_text(encoding="utf-8").strip()
    if not reference_text:
        # Transcribe the trimmed in-memory waveform on the app's own runtime.
        print("FEYMAN_PROGRESS 60 Transcribiendo la referencia en GPU…", flush=True)
        model.load_asr_model(device="cuda:0")
        reference_text = model.transcribe((reference_audio, int(reference_rate)))
        if not reference_text:
            raise RuntimeError("Whisper no detectó palabras en la referencia de voz.")
        transcript_temporary = reference_text_output.with_suffix(reference_text_output.suffix + ".tmp")
        transcript_temporary.write_text(reference_text, encoding="utf-8")
        transcript_temporary.replace(reference_text_output)
    language_arg = args.language if args.language and args.language != "Auto" else None
    target_duration = float(args.target_duration or 0.0)
    # Keep speaking speed strictly at 1.0 so the cloned voice and natural pace
    # are never distorted. Duration is controlled solely via script length and
    # video-to-audio trimming during assembly.
    audios = model.generate(
        text=text,
        language=language_arg,
        ref_audio=(torch.from_numpy(reference_audio), int(reference_rate)),
        ref_text=reference_text or None,
        num_step=args.num_step,
        guidance_scale=args.guidance_scale,
        speed=args.speed,
        denoise=args.denoise == "true",
        preprocess_prompt=args.preprocess_prompt == "true",
        postprocess_output=args.postprocess_output == "true",
    )
    audio = audios[0] if isinstance(audios, (list, tuple)) else audios
    if isinstance(audio, torch.Tensor):
        audio = audio.detach().float().cpu().numpy()
    audio = np.asarray(audio).squeeze()
    if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
        raise RuntimeError("OmniVoice no devolvió una señal de audio válida.")
    print("FEYMAN_PROGRESS 90 Guardando el audio…", flush=True)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = int(getattr(model, "sampling_rate", 24000))
    sf.write(output, audio, sample_rate)
    actual_duration = len(audio) / sample_rate
    print(json.dumps({
        "output": str(output),
        "duration": actual_duration,
        "target_duration": target_duration,
        "applied_speed": args.speed,
        "inference": {
            "num_step": args.num_step,
            "guidance_scale": args.guidance_scale,
            "denoise": args.denoise == "true",
            "preprocess_prompt": args.preprocess_prompt == "true",
            "postprocess_output": args.postprocess_output == "true",
            "reference_sample_rate": int(reference_rate),
            "reference_channels": 1,
            "reference_samples": int(reference_audio.size),
            "reference_text_chars": len(reference_text or ""),
        },
    }))


if __name__ == "__main__":
    main()
