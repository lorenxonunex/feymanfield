"""Run NVIDIA Video Super Resolution from the ComfyUI nvidia-vfx runtime."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def binary(env_name: str, fallback: str) -> str:
    value = os.environ.get(env_name)
    return value if value and Path(value).exists() else (shutil.which(fallback) or fallback)


def probe_video(path: Path) -> tuple[int, int, Fraction, int]:
    # PyAV inside the RTX VFX environment can load incompatible bundled
    # FFmpeg libraries (for example, libavfilter requiring a different
    # LIBSWSCALE_9 symbol set). Use FFprobe, the same binary family as the
    # decoder/encoder below, so metadata probing does not import PyAV at all.
    ffprobe = binary("FFPROBE_BINARY", "ffprobe")
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60, check=True,
    )
    streams = json.loads(probe.stdout or "{}").get("streams", [])
    stream = streams[0] if streams else None
    if stream is None:
        raise RuntimeError("No se encontró una pista de video en el archivo generado.")
    try:
        width, height = int(stream["width"]), int(stream["height"])
        fps = Fraction(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "24/1")
        frame_count = int(stream.get("nb_frames") or 0)
        if frame_count <= 0:
            frame_count = round(float(stream.get("duration") or 0) * float(fps))
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        raise RuntimeError("FFprobe no pudo leer los metadatos del video generado.") from exc
    if fps <= 0:
        fps = Fraction(24, 1)
    return width, height, fps, frame_count


def video_encoder(ffmpeg: str) -> tuple[list[str], str]:
    probe = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
         "color=c=black:s=64x64:d=0.04", "-frames:v", "1", "-c:v", "h264_nvenc",
         "-f", "null", "-"], capture_output=True, text=True, timeout=30,
    )
    if probe.returncode == 0:
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-rc", "vbr",
                "-cq", "19", "-b:v", "0"], "NVENC"
    reason = (probe.stderr or "").strip().splitlines()
    print("RTX_ENCODER libx264 (NVENC no compatible: " + (reason[0] if reason else "prueba no disponible") + ")", flush=True)
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"], "libx264"


def read_exact(pipe, size: int) -> bytes:
    chunks = bytearray(size)
    view = memoryview(chunks)
    offset = 0
    while offset < size:
        received = pipe.readinto(view[offset:])
        if not received:
            return bytes(view[:offset])
        offset += received
    return bytes(chunks)


def run_image(source: Path, output: Path, scale: float, quality_name: str, ffmpeg: str) -> int:
    """Run the same NvVFX super-resolution effect on one IMAGE tensor."""
    probe = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(source), "-f", "image2pipe",
         "-vcodec", "png", "-frames:v", "1", "pipe:1"],
        capture_output=True, timeout=60, check=True,
    )
    from PIL import Image
    import io
    original = Image.open(io.BytesIO(probe.stdout))
    alpha = original.getchannel("A") if "A" in original.getbands() else None
    rgb = original.convert("RGB")
    width, height = rgb.size
    import torch
    import nvvfx
    if not torch.cuda.is_available():
        raise RuntimeError("El entorno RTX VFX no detecta CUDA.")
    quality = getattr(nvvfx.effects.QualityLevel, quality_name)
    out_width = max(8, round(width * scale / 8) * 8)
    out_height = max(8, round(height * scale / 8) * 8)
    frame = torch.frombuffer(bytearray(rgb.tobytes()), dtype=torch.uint8).reshape(height, width, 3)
    frame = frame.to(device="cuda", dtype=torch.float32).permute(2, 0, 1).contiguous().div_(255.0)
    with nvvfx.VideoSuperRes(quality, device=0) as sr:
        sr.output_width = out_width
        sr.output_height = out_height
        sr.load()
        result = sr.run(frame).image
        upscaled = torch.from_dlpack(result).movedim(0, -1).clamp_(0.0, 1.0)
        data = upscaled.mul_(255.0).round_().to(dtype=torch.uint8).contiguous().cpu().numpy()
    image = Image.fromarray(data, "RGB")
    if alpha is not None:
        image.putalpha(alpha.resize(image.size, Image.Resampling.LANCZOS))
    image.save(output, format="PNG")
    print("RTX_PROGRESS 1 1", flush=True)
    print(f"RTX_DONE 1 {out_width} {out_height}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--scale", required=True, type=float)
    parser.add_argument("--quality", default="HIGH", choices=("LOW", "MEDIUM", "HIGH", "ULTRA"))
    parser.add_argument("--image", action="store_true", help="Procesa una imagen en vez de un video")
    args = parser.parse_args()

    source = Path(args.input).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = binary("FFMPEG_BINARY", "ffmpeg")
    if args.image:
        return run_image(source, output, args.scale, args.quality, ffmpeg)
    width, height, fps, total_frames = probe_video(source)
    out_width = max(8, round(width * args.scale / 8) * 8)
    out_height = max(8, round(height * args.scale / 8) * 8)

    import torch
    import nvvfx

    if not torch.cuda.is_available():
        raise RuntimeError("El entorno RTX VFX no detecta CUDA.")
    quality = getattr(nvvfx.effects.QualityLevel, args.quality)
    frame_size = width * height * 3
    decoder = subprocess.Popen(
        [ffmpeg, "-v", "error", "-i", str(source), "-map", "0:v:0", "-fps_mode", "passthrough",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=frame_size * 2,
    )
    video_only = output.with_name(output.stem + ".video_only" + output.suffix)
    encoder = None
    frames = 0
    try:
        with nvvfx.VideoSuperRes(quality, device=0) as sr:
            sr.output_width = out_width
            sr.output_height = out_height
            sr.load()
            encoder_args, encoder_name = video_encoder(ffmpeg)
            print(f"RTX_ENCODER {encoder_name}", flush=True)
            encoder = subprocess.Popen(
                [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                 "-s", f"{out_width}x{out_height}", "-r", f"{fps.numerator}/{fps.denominator}",
                 "-i", "pipe:0", "-an", *encoder_args,
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video_only)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                bufsize=frame_size * 2,
            )
            while True:
                raw = read_exact(decoder.stdout, frame_size)
                if not raw:
                    break
                if len(raw) != frame_size:
                    raise RuntimeError(f"El decodificador entregó un fotograma incompleto ({len(raw)} bytes).")
                frame = torch.frombuffer(bytearray(raw), dtype=torch.uint8).reshape(height, width, 3)
                frame = frame.to(device="cuda", dtype=torch.float32).permute(2, 0, 1).contiguous().div_(255.0)
                result = sr.run(frame).image
                upscaled = torch.from_dlpack(result).movedim(0, -1).clamp_(0.0, 1.0)
                pixels = upscaled.mul_(255.0).round_().to(dtype=torch.uint8).contiguous().cpu().numpy()
                try:
                    encoder.stdin.write(pixels.tobytes())
                except BrokenPipeError as error:
                    try:
                        encoder.stdin.close()
                    except BrokenPipeError:
                        pass
                    encoder.wait(timeout=30)
                    detail = encoder.stderr.read().decode("utf-8", "replace")[-1200:]
                    raise RuntimeError("Falló la codificación NVENC: " + detail) from error
                frames += 1
                if frames % 8 == 0 or (total_frames and frames == total_frames):
                    print(f"RTX_PROGRESS {frames} {total_frames}", flush=True)
            decoder.stdout.close()
            decoder_return = decoder.wait(timeout=60)
            if decoder_return != 0:
                raise RuntimeError("FFmpeg no pudo decodificar el video de entrada.")
            encoder.stdin.close()
            encoder_return = encoder.wait(timeout=600)
            if encoder_return != 0 or not video_only.is_file():
                detail = encoder.stderr.read().decode("utf-8", "replace")[-1200:]
                raise RuntimeError("Falló la codificación NVENC: " + detail)

        # Keep all source audio tracks and metadata, replacing only the video.
        remux = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(video_only), "-i", str(source),
             "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1", "-c", "copy",
             "-movflags", "+faststart", str(output)],
            capture_output=True, text=True, timeout=600,
        )
        if remux.returncode != 0 or not output.is_file():
            raise RuntimeError("No se pudo conservar el audio original: " + (remux.stderr or "")[-1200:])
        print(f"RTX_DONE {frames} {out_width} {out_height}", flush=True)
        return 0
    finally:
        if decoder.stdout and not decoder.stdout.closed:
            decoder.stdout.close()
        if decoder.poll() is None:
            decoder.kill()
            decoder.wait()
        if encoder is not None and encoder.poll() is None:
            if encoder.stdin and not encoder.stdin.closed:
                encoder.stdin.close()
            encoder.kill()
            encoder.wait()
        video_only.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"RTX_ERROR {error}", file=sys.stderr, flush=True)
        raise
