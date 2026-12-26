"""Dtype selection helpers for OmniVoice TTS weight loading.

VoiceStudio's ``model_manager`` loads TTS weights with::

    dtype=getattr(torch, tts_dtype_name(device))

so ``tts_dtype_name`` must return the *name* of a ``torch`` dtype attribute
(e.g. ``"bfloat16"``, ``"float16"``, ``"float32"``), not the dtype object.
"""

from __future__ import annotations


def tts_dtype_name(device) -> str:
    """Return the torch dtype *name* (string) appropriate for *device*.

    Preference order:

    * ``bfloat16`` on CUDA compute capability >= 8.0 (Ampere / sm_80 and newer,
      e.g. the RTX 3060 at sm_86) — best range/accuracy trade-off for TTS.
    * ``float16`` on older CUDA GPUs.
    * ``float32`` on CPU (or when CUDA is unavailable).
    """
    try:
        import torch
    except Exception:  # pragma: no cover - torch missing is fatal anyway
        return "float32"

    try:
        dev = torch.device(device)
    except Exception:
        dev = torch.device("cpu")

    if dev.type == "cuda" and torch.cuda.is_available():
        idx = dev.index
        if idx is None:
            try:
                idx = torch.cuda.current_device()
            except Exception:
                idx = 0
        try:
            major, _minor = torch.cuda.get_device_capability(idx)
        except Exception:
            major = 8
        if major >= 8:
            return "bfloat16"
        return "float16"

    return "float32"
