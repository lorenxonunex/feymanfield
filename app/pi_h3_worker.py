"""Direct pi-H3 DWD worker used by FeymanField.

This intentionally does not import or contact Feyman Engine.  The base pipeline and
the adapters are selected through environment variables so the shared model
disk can be used without duplicating weights.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import types
import wave
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from diffusers import ComponentsManager

# LakonLab v0.3 was released against MMCV 1.x.  Python 3.12 has no usable
# MMCV 1.x wheel, while mmcv-lite 2.x is installed in the shared runtime.
# The pi-H3 inference modules only need these registry helpers, so bridge them
# to the maintained MMEngine equivalents before importing LakonLab.
import mmcv
import mmcv.utils as mmcv_utils
from mmengine.registry import Registry, build_from_cfg
from mmengine.fileio import BaseStorageBackend, FileClient, HTTPBackend, HardDiskBackend
try:
    from mmengine.logging import get_logger
except ImportError:
    import logging
    get_logger = logging.getLogger
from mmengine.utils import digit_version
mmcv_utils.Registry = Registry
mmcv_utils.build_from_cfg = build_from_cfg
mmcv_utils.get_logger = get_logger
mmcv_utils.digit_version = digit_version
mmcv_utils.TORCH_VERSION = torch.__version__
try:
    import mmcv.parallel  # noqa: F401
except ImportError:
    mmcv_parallel = types.ModuleType("mmcv.parallel")
    mmcv_parallel.is_module_wrapper = lambda module: False
    sys.modules["mmcv.parallel"] = mmcv_parallel
try:
    import mmcv.fileio  # noqa: F401
except ImportError:
    mmcv_fileio = types.ModuleType("mmcv.fileio")
    mmcv_fileio.BaseStorageBackend = BaseStorageBackend
    mmcv_fileio.FileClient = FileClient
    mmcv_fileio.file_client = types.ModuleType("mmcv.fileio.file_client")
    mmcv_fileio.file_client.HTTPBackend = HTTPBackend
    mmcv_fileio.file_client.HardDiskBackend = HardDiskBackend
    sys.modules["mmcv.fileio"] = mmcv_fileio
    sys.modules["mmcv.fileio.file_client"] = mmcv_fileio.file_client

from lakonlab.models.architectures.autoencoders.color_encoders import RGBColorEncoder
from lakonlab.models.diffusions.schedulers import FlowEulerODEScheduler
from lakonlab.ops import quantize_frozen_linears
from lakonlab.pipelines.pipeline_minimax_h3 import MiniMaxH3DWDBlocks
from lakonlab.pipelines.utils import load_lakonlab_adapter


def encode_video(frames, fps, output_path, audio, audio_sample_rate):
    """Encode DWD RGB frames plus H3 audio without relying on Diffusers helpers."""
    work = Path(tempfile.mkdtemp(prefix="feyman_pi_h3_"))
    try:
        frame_dir = work / "frames"
        frame_dir.mkdir()
        for index, frame in enumerate(frames):
            array = np.asarray(frame)
            if array.dtype != np.uint8:
                array = np.clip(array * 255.0, 0, 255).astype(np.uint8)
            Image.fromarray(array).save(frame_dir / f"frame_{index:06d}.png")
        samples = audio.detach().float().cpu().numpy() if torch.is_tensor(audio) else np.asarray(audio, dtype=np.float32)
        if samples.ndim > 1:
            samples = samples[0]
        samples = np.clip(samples, -1.0, 1.0)
        wav_path = work / "audio.wav"
        with wave.open(str(wav_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(int(audio_sample_rate))
            wav.writeframes((samples * 32767.0).astype(np.int16).tobytes())
        ffmpeg = os.environ.get("FFMPEG_BINARY") or shutil.which("ffmpeg") or "ffmpeg"
        subprocess.run([ffmpeg, "-y", "-framerate", str(fps), "-i", str(frame_dir / "frame_%06d.png"), "-i", str(wav_path), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(output_path)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--steps", type=int, choices=(2, 4), default=4)
    parser.add_argument("--duration", type=float, default=5.0)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--first-frame")
    parser.add_argument("--last-frame")
    parser.add_argument("--width", type=int, default=1344)
    parser.add_argument("--height", type=int, default=768)
    args = parser.parse_args()

    models = Path(os.environ.get("FEYMAN_PI_H3_MODELS", str(Path(__file__).resolve().parents[1] / "vendor" / "feyman-engine" / "app" / "ckpts" / "pi-H3")))
    base = os.environ.get("FEYMAN_PI_H3_BASE", "multimodalart/MiniMax-H3-Pruned")
    manager = ComponentsManager()
    pipe = MiniMaxH3DWDBlocks().init_pipeline(base, components_manager=manager)
    pipe.load_components(names=["text_encoder", "tokenizer", "processor", "vae", "audio_vae", "transformer"], dtype=torch.bfloat16, trust_remote_code=True)
    adapter = f"pi_h3_{args.steps}step_dwd_adapter"
    load_lakonlab_adapter(pipe, str(models), subfolder=adapter)
    pipe.transformer.requires_grad_(False)
    quantize_frozen_linears(pipe.transformer, exclude_keys=["lora", "norm_out", "proj_out", "dwd_linear_head"])
    pipe.text_encoder.requires_grad_(False)
    quantize_frozen_linears(pipe.text_encoder, exclude_keys=["lm_head"])
    pipe.update_components(
        scheduler=FlowEulerODEScheduler(num_train_timesteps=1, shift=12.0, max_raw_t={2: 0.93, 4: 0.96}[args.steps], final_step_size_scale=0.6),
        audio_scheduler=FlowEulerODEScheduler(num_train_timesteps=1, shift=3.0, max_raw_t={2: 0.93, 4: 0.96}[args.steps], final_step_size_scale=0.6),
    )
    pipe.to("cuda")
    color_encoder = RGBColorEncoder(use_affine_norm=True, mean=(-0.03, -0.088, -0.188), std=(0.458, 0.448, 0.45)).cuda()
    frames = max(5, round(args.duration * 24))
    frames = 17 * round((frames - 5) / 17) + 5
    kwargs = dict(prompt=args.prompt, height=args.height, width=args.width, num_frames=frames, num_inference_steps=args.steps, output=["dwd_pixels", "audio", "sampling_rate"])
    if args.seed is not None:
        kwargs["generator"] = torch.Generator(device="cuda").manual_seed(args.seed)
    if args.first_frame:
        kwargs["image"] = Image.open(args.first_frame).convert("RGB")
    if args.last_frame:
        kwargs["last_image"] = Image.open(args.last_frame).convert("RGB")
    result = pipe(**kwargs)
    video = color_encoder.decode(result.pop("dwd_pixels")).add_(1).mul_(0.5)
    encode_video(video[0].permute(1, 2, 3, 0).cpu().numpy(), fps=24, output_path=args.output, audio=result["audio"][0], audio_sample_rate=result["sampling_rate"])


if __name__ == "__main__":
    main()
