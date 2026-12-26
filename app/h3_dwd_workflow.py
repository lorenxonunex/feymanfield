"""Shared MiniMax H3 DWD five-second window runner."""
from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path
from typing import Any, Callable


def run_h3_dwd_window_sequence(
    *,
    worker_python: Path,
    worker_script: Path,
    engine_app_dir: Path,
    shared_ckpts: Path,
    job_id: str,
    gpu_id: int,
    prompt: str,
    output_path: Path,
    width: int,
    height: int,
    duration: float,
    steps: int,
    seed: int | None,
    color_calibration: bool,
    first_frame: str,
    last_frame: str,
    refs_json_path: Path | None,
    env: dict[str, str],
    is_cancelled: Callable[[], bool],
    on_progress: Callable[[int, int, int, str], Any],
    on_process: Callable[[subprocess.Popen | None], Any] | None = None,
) -> dict[str, Any]:
    """Run 5-second DWD segments, chain the last frame, and preserve timeline length."""
    window_seconds = 5.0
    total_windows = max(1, int(math.ceil(float(duration) / window_seconds)))
    work_outputs: list[Path] = []
    work_frames: list[Path] = []
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = engine_app_dir / "ffmpeg_wrappers" / "ffmpeg"
    try:
        previous_last_frame = ""
        for window_index in range(total_windows):
            if is_cancelled():
                raise RuntimeError("Generación cancelada por el usuario.")
            segment_path = output_path.with_name(
                f".{output_path.stem}.window_{window_index + 1:03d}.mp4"
            )
            segment_path.unlink(missing_ok=True)
            work_outputs.append(segment_path)
            start_image = previous_last_frame or (first_frame if window_index == 0 else "")
            end_image = last_frame if window_index == total_windows - 1 else ""
            command = [
                str(worker_python), str(worker_script), "--prompt", prompt,
                "--output", str(segment_path), "--width", str(width),
                "--height", str(height), "--duration", "5", "--steps", str(steps),
                "--engine-app", str(engine_app_dir), "--shared-ckpts", str(shared_ckpts),
            ]
            if seed is not None:
                command += ["--seed", str(int(seed) + window_index)]
            if start_image and Path(start_image).is_file():
                command += ["--first-frame", str(start_image)]
            if end_image and Path(end_image).is_file():
                command += ["--last-frame", str(end_image)]
            if refs_json_path and refs_json_path.is_file():
                command += ["--h3-refs-json", str(refs_json_path)]
            if not color_calibration:
                command.append("--no-color-calibration")

            on_progress(window_index, total_windows, 0,
                        f"H3 DWD · ventana {window_index + 1}/{total_windows} · cargando modelo")
            process = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, env=env,
            )
            if on_process:
                on_process(process)
            tail: list[str] = []
            assert process.stdout is not None
            for raw_line in process.stdout:
                if is_cancelled():
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    raise RuntimeError("Generación cancelada por el usuario.")
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("H3DWD_PROGRESS "):
                    parts = line.split(" ", 5)
                    if len(parts) >= 6:
                        try:
                            on_progress(window_index, total_windows, int(parts[1]), parts[5])
                        except (ValueError, TypeError):
                            pass
                elif not line.startswith("H3DWD_DONE "):
                    tail.append(line)
                    tail = tail[-8:]
            return_code = process.wait()
            if on_process:
                on_process(None)
            if return_code != 0 or not segment_path.is_file():
                summary = " | ".join(tail[-5:]) or f"código de salida {return_code}"
                raise RuntimeError(
                    f"MiniMax H3 DWD falló en la ventana {window_index + 1}/{total_windows}: {summary}"
                )

            if window_index + 1 < total_windows:
                frame_path = output_path.with_name(
                    f".{output_path.stem}.window_{window_index + 1:03d}.last.jpg"
                )
                frame_path.unlink(missing_ok=True)
                work_frames.append(frame_path)
                ffprobe = engine_app_dir / "ffmpeg_wrappers" / "ffprobe"
                probe = subprocess.run(
                    [str(ffprobe), "-v", "error", "-select_streams", "v:0", "-count_frames",
                     "-show_entries", "stream=nb_read_frames", "-of",
                     "default=noprint_wrappers=1:nokey=1", str(segment_path)],
                    capture_output=True, text=True, timeout=120,
                )
                try:
                    frame_count = int((probe.stdout or "").strip().splitlines()[0])
                except (IndexError, ValueError) as exc:
                    raise RuntimeError(
                        f"No se pudieron contar fotogramas decodificables en la ventana {window_index + 1}: "
                        f"{(probe.stderr or probe.stdout or '').strip()[-500:]}"
                    ) from exc
                if probe.returncode or frame_count < 1:
                    raise RuntimeError(
                        f"La ventana {window_index + 1} no contiene fotogramas decodificables. "
                        f"{(probe.stderr or '').strip()[-500:]}"
                    )
                extract = subprocess.run(
                    [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
                     "-i", str(segment_path), "-vf", f"select=eq(n\\,{frame_count - 1})",
                     "-fps_mode", "vfr", "-frames:v", "1", "-q:v", "2", str(frame_path)],
                    capture_output=True, text=True, timeout=120,
                )
                if extract.returncode or not frame_path.is_file() or frame_path.stat().st_size < 128:
                    frame_path.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"No se pudo extraer el último fotograma decodificado de la ventana {window_index + 1}: "
                        f"{(extract.stderr or extract.stdout or '').strip()[-500:]}"
                    )
                previous_last_frame = str(frame_path)

        concat_list = output_path.with_name(f".{output_path.stem}.windows.txt")
        assembled_path = output_path.with_name(f".{output_path.stem}.assembled.mp4")
        concat_entries = []
        for path in work_outputs:
            escaped_path = path.as_posix().replace("'", "'\\''")
            concat_entries.append(f"file '{escaped_path}'\n")
        concat_list.write_text("".join(concat_entries), encoding="utf-8")
        assembled_path.unlink(missing_ok=True)
        joined = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
             "-f", "concat", "-safe", "0", "-i", str(concat_list),
             "-t", f"{float(duration):.6f}", "-map", "0:v:0", "-map", "0:a?",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", str(assembled_path)],
            capture_output=True, text=True, timeout=max(300, int(duration * 30)),
        )
        if joined.returncode or not assembled_path.is_file():
            detail = (joined.stderr or joined.stdout or "sin detalle").strip()[-1200:]
            raise RuntimeError(f"No se pudieron ensamblar las ventanas H3 DWD: {detail}")
        os.replace(assembled_path, output_path)
        on_progress(total_windows, total_windows, 100,
                    f"H3 DWD · {total_windows} ventanas ensambladas")
        return {"windows": total_windows, "window_seconds": window_seconds,
                "duration_seconds": float(duration)}
    finally:
        for path in work_outputs + work_frames:
            path.unlink(missing_ok=True)
        output_path.with_name(f".{output_path.stem}.windows.txt").unlink(missing_ok=True)
        output_path.with_name(f".{output_path.stem}.assembled.mp4").unlink(missing_ok=True)
