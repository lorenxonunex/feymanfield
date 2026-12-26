#!/usr/bin/env python3
"""FeymanField AudioLibro Worker powered directly by VoiceStudio's audiobook engine.

Uses VoiceStudio's exact runtime modules:
- services.audiobook (parse_audiobook_script, synthesize_chapter, ExpressiveOptions)
- services.text_normalization (normalize_for_tts)
- services.longform_import (epub/pdf/txt/md -> chapterized script)
- services.longform_render (build_ffmetadata, build_concat_list, build_render_cmd, SegmentCache, ACX/Podcast loudness)
- services.model_manager.get_model + services.tts_backend.generate_with_cached_ref (OmniVoice, speed=1.0)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VOICESTUDIO_BACKEND = Path(os.getenv("FEYMAN_VOICESTUDIO_BACKEND", ""))
if VOICESTUDIO_BACKEND.is_dir() and str(VOICESTUDIO_BACKEND) not in sys.path:
    sys.path.insert(0, str(VOICESTUDIO_BACKEND))


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _ensure_ffmpeg_on_path() -> str:
    engine_app = Path(os.environ.get(
        "FEYMAN_ENGINE_APP",
        Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app",
    ))
    candidates = [
        str(Path(os.environ.get("FEYMAN_ENGINE_APP", Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app")) / "ffmpeg_wrappers"),
        str(engine_app / "ffmpeg_wrappers"),
    ]
    extra = [c for c in candidates if os.path.isdir(c)]
    if extra:
        os.environ["PATH"] = os.pathsep.join(extra + [os.environ.get("PATH", "")])
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("No se encontró ffmpeg en el sistema.")
    return ff


def _action_plan(args: argparse.Namespace) -> None:
    from services.audiobook import parse_audiobook_script

    text = Path(args.input_file).read_text(encoding="utf-8")
    plan = parse_audiobook_script(text, default_voice=args.default_voice or None)
    data = plan.to_dict()
    # Collect unique [voice:NAME] tags found across chapters
    voice_names: list[str] = []
    total_words = 0
    for ch in plan.chapters:
        for sp in ch.spans:
            if sp.voice_id and sp.voice_id not in voice_names:
                voice_names.append(sp.voice_id)
            total_words += len((sp.text or "").split())
    data["detected_voices"] = voice_names
    data["total_words"] = total_words
    data["estimated_minutes"] = round(total_words / 155.0, 1)
    _emit({"ok": True, "plan": data})


def _action_import(args: argparse.Namespace) -> None:
    from services.audiobook import parse_audiobook_script
    from services.longform_import import (
        chapterize_plaintext,
        epub_to_chapter_script,
        pdf_to_chapter_script,
    )

    src = Path(args.input_file)
    raw = src.read_bytes()
    name = (args.original_name or src.name).lower()
    if name.endswith(".epub"):
        script = epub_to_chapter_script(raw)
    elif name.endswith(".pdf"):
        script = pdf_to_chapter_script(raw)
    else:
        text = raw.decode("utf-8", errors="replace")
        script = chapterize_plaintext(text)
    if not script.strip():
        raise RuntimeError("No se pudo extraer texto del archivo.")
    plan = parse_audiobook_script(script)
    _emit({
        "ok": True,
        "text": script,
        "chapters": plan.chapter_count,
        "total_words": len(script.split()),
    })


async def _render_async(cfg: dict[str, Any]) -> dict[str, Any]:
    from services.audio_io import atomic_save_wav
    from services.audiobook import ExpressiveOptions, Span, parse_audiobook_script, synthesize_chapter
    from services.longform_render import (
        SegmentCache,
        build_concat_list,
        build_ffmetadata,
        build_render_cmd,
    )
    from services.model_manager import get_model
    from services.text_normalization import normalize_for_tts
    from services.tts_backend import generate_with_cached_ref

    ffmpeg_bin = _ensure_ffmpeg_on_path()
    script_text = str(cfg.get("text") or "").strip()
    if not script_text:
        raise RuntimeError("El guion del audiolibro está vacío.")

    work_dir = Path(cfg["work_dir"])
    work_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = work_dir / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    language = cfg.get("language") or "Spanish"
    if language == "Auto":
        language = None
    fmt = "mp3" if str(cfg.get("format") or "m4b").lower() == "mp3" else "m4b"
    bitrate = str(cfg.get("bitrate") or "128k")
    loudness = str(cfg.get("loudness") or "acx").lower()
    if loudness not in {"acx", "podcast", "off", ""}:
        loudness = "acx"
    if loudness in {"off", ""}:
        loudness = None

    opts = ExpressiveOptions(
        num_step=int(cfg.get("num_step") or 32),
        guidance_scale=float(cfg.get("guidance_scale") or 2.0),
        postprocess_output=bool(cfg.get("postprocess_output", True)),
        line_gap_ms=int(cfg.get("line_gap_ms", 180)),
        paragraph_gap_ms=int(cfg.get("paragraph_gap_ms", 350)),
        trim_edges=bool(cfg.get("trim_edges", True)),
        vary_repeats=bool(cfg.get("vary_repeats", False)),
    )

    voices_cfg: dict[str, dict[str, Any]] = cfg.get("voices") or {}
    default_voice_key = str(cfg.get("default_voice") or "__default__")

    def resolve_voice(voice_token: str | None) -> dict[str, Any]:
        if voice_token and voice_token in voices_cfg:
            return voices_cfg[voice_token]
        if default_voice_key in voices_cfg:
            return voices_cfg[default_voice_key]
        if voices_cfg:
            return next(iter(voices_cfg.values()))
        return {"ref_audio": None, "ref_text": None, "instruct": None}

    plan = parse_audiobook_script(script_text, default_voice=default_voice_key)
    total_chapters = max(1, len(plan.chapters))
    _emit({
        "event": "progress",
        "progress": 5,
        "phase": "loading_model",
        "message": f"Cargando motor VoiceStudio OmniVoice ({total_chapters} capítulo(s))…",
    })

    model = await get_model()
    sr = int(getattr(model, "sampling_rate", 24000))
    sampling_kwargs: dict[str, Any] = {
        "num_step": opts.num_step or 32,
        "guidance_scale": opts.guidance_scale if opts.guidance_scale is not None else 2.0,
        "postprocess_output": True if opts.postprocess_output is None else bool(opts.postprocess_output),
    }

    def synth(text: str, voice_id: str | None, speed: float | None = None):
        v = resolve_voice(voice_id)
        # Rule: OmniVoice always at natural speed = 1.0
        return generate_with_cached_ref(
            model,
            ref_audio=v.get("ref_audio") or None,
            ref_text=v.get("ref_text") or None,
            text=text,
            language=language,
            instruct=v.get("instruct") or None,
            duration=None,
            speed=1.0,
            **sampling_kwargs,
        )[0]

    seg_cache = SegmentCache(str(cache_dir), sample_rate=sr, engine_id="omnivoice")
    chapter_wavs: list[str] = []
    chapter_meta: list[tuple[str, int]] = []

    for idx, ch in enumerate(plan.chapters):
        base_pct = 10 + int(78 * idx / total_chapters)
        ch_span_pct = max(1, int(78 / total_chapters))
        _emit({
            "event": "progress",
            "progress": base_pct,
            "phase": "synthesizing",
            "chapter": idx + 1,
            "total_chapters": total_chapters,
            "message": f"Narrando Capítulo {idx + 1}/{total_chapters}: {ch.title[:50]}…",
        })

        norm_spans = [
            Span(
                voice_id=s.voice_id,
                text=normalize_for_tts(s.text, language),
                pause_ms_after=s.pause_ms_after,
                speed=1.0,
                join=getattr(s, "join", None),
            )
            for s in ch.spans
        ]

        def _on_prog(done: int, total: int) -> None:
            sub = int(ch_span_pct * (done / max(1, total)))
            _emit({
                "event": "progress",
                "progress": min(89, base_pct + sub),
                "phase": "synthesizing",
                "chapter": idx + 1,
                "total_chapters": total_chapters,
                "message": f"Cap. {idx + 1}/{total_chapters} ({ch.title[:36]}): segmento {done}/{total}…",
            })

        audio, dur_s = synthesize_chapter(
            norm_spans,
            synth,
            sr,
            lexicon=cfg.get("lexicon") or None,
            segment_cache=seg_cache,
            on_progress=_on_prog,
            **opts.join_kwargs(),
        )
        wav_path = work_dir / f"chapter_{idx + 1:03d}.wav"
        atomic_save_wav(str(wav_path), audio, sr, durable=True)
        chapter_wavs.append(str(wav_path))
        chapter_meta.append((ch.title, max(1, int(round(dur_s * 1000)))))

    _emit({
        "event": "progress",
        "progress": 92,
        "phase": "muxing",
        "message": f"Masterizando ({loudness or 'natural'}) y empaquetando audiolibro .{fmt.upper()} con capítulos…",
    })

    concat_path = work_dir / "concat.txt"
    ffmeta_path = work_dir / "chapters.ffmeta"
    concat_path.write_text(build_concat_list(chapter_wavs), encoding="utf-8")
    ffmeta_path.write_text(
        build_ffmetadata(chapter_meta, global_meta=cfg.get("metadata") or None),
        encoding="utf-8",
    )

    out_path = Path(cfg["output_path"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cover_path = cfg.get("cover_path") or None
    if cover_path and not os.path.isfile(cover_path):
        cover_path = None

    cmd = build_render_cmd(
        ffmpeg=ffmpeg_bin,
        concat_list_path=str(concat_path),
        metadata_path=str(ffmeta_path),
        out_path=str(out_path),
        fmt=fmt,
        bitrate=bitrate,
        cover_path=cover_path,
        loudness=loudness,
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0 or not out_path.is_file():
        err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise RuntimeError("FFmpeg falló al empaquetar el audiolibro: " + " | ".join(err_tail))

    total_sec = sum(ms for _, ms in chapter_meta) / 1000.0
    return {
        "ok": True,
        "output_path": str(out_path),
        "format": fmt,
        "chapters": len(chapter_meta),
        "duration_seconds": round(total_sec, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", required=True, choices=["plan", "import", "render"])
    parser.add_argument("--input-file", default="")
    parser.add_argument("--original-name", default="")
    parser.add_argument("--default-voice", default="")
    parser.add_argument("--config-file", default="")
    args = parser.parse_args()

    try:
        if args.action == "plan":
            _action_plan(args)
        elif args.action == "import":
            _action_import(args)
        elif args.action == "render":
            cfg = json.loads(Path(args.config_file).read_text(encoding="utf-8"))
            result = asyncio.run(_render_async(cfg))
            _emit({"event": "done", **result})
    except Exception as exc:
        import traceback
        _emit({"event": "error", "ok": False, "error": str(exc),
               "traceback": traceback.format_exc()})
        sys.exit(1)


if __name__ == "__main__":
    main()
