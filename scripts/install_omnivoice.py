#!/usr/bin/env python3
"""Install the upstream OmniVoice engine and its weights for FeymanField.

This script runs only when a FeymanField user explicitly chooses Download.
It uses a private venv and the official k2-fsa/OmniVoice checkpoint; it never
starts or calls the separate AudioStudio/VoiceStudio application.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "vendor" / "omnivoice"
RUNTIME = Path(os.environ["FEYMAN_OMNIVOICE_RUNTIME"])
MODEL_DIR = Path(os.environ["FEYMAN_OMNIVOICE_MODEL_DIR"])
SHARED_SITE = Path(os.environ["FEYMAN_ENGINE_SITE_PACKAGES"])


def run(args: list[str]) -> None:
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = (result.stdout or "").strip()
    if output:
        print("\n".join(output.splitlines()[-40:]), flush=True)
    if result.returncode:
        detail = "\n".join(output.splitlines()[-16:])
        raise RuntimeError(f"Falló el comando {args[1:4]} (código {result.returncode}).\n{detail}")


def main() -> None:
    if not (SOURCE / "pyproject.toml").is_file():
        raise RuntimeError("Falta el código oficial de OmniVoice en vendor/omnivoice.")
    python = RUNTIME / ".venv" / "bin" / "python"
    pip_available = python.is_file() and subprocess.run(
        [str(python), "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ).returncode == 0
    if not pip_available:
        shutil.rmtree(RUNTIME / ".venv", ignore_errors=True)
        RUNTIME.mkdir(parents=True, exist_ok=True)
        venv.EnvBuilder(with_pip=True, system_site_packages=True).create(RUNTIME / ".venv")
        site = next((RUNTIME / ".venv" / "lib").glob("python*/site-packages"))
        (site / "feymanfield_engine_runtime.pth").write_text(str(SHARED_SITE) + "\n", encoding="utf-8")
        python = RUNTIME / ".venv" / "bin" / "python"
    # Torch/torchaudio are shared from Feyman Engine's CUDA runtime. Installing full
    # dependency trees here could silently replace those large GPU packages.
    run([str(python), "-m", "pip", "install", "--upgrade", "--no-deps", "transformers>=5.3.0"])
    run([str(python), "-m", "pip", "install", "--upgrade", "huggingface_hub>=1.6.0,<2.0", "tokenizers>=0.23.1,<0.24.0"])
    run([str(python), "-m", "pip", "install", "webdataset"])
    run([str(python), "-m", "pip", "install", "--no-deps", "-e", str(SOURCE)])
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    run([
        str(python), "-c",
        "from huggingface_hub import snapshot_download; "
        f"snapshot_download('k2-fsa/OmniVoice', local_dir={str(MODEL_DIR)!r})",
    ])
    run([str(python), "-c", "from omnivoice import OmniVoice; print('OmniVoice importado correctamente')"])
    print("FEYMAN_OMNIVOICE_READY")


if __name__ == "__main__":
    main()
