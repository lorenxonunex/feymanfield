# Requirements de FeymanField

No instales todos los paquetes en un solo Python. El motor, MCP y workers usan entornos aislados y builds CUDA/PyTorch distintos.

Ejecuta `./install.sh` para preparar los cinco entornos:

| Componente | Archivo | Runtime |
|---|---|---|
| Feyman Engine + backend web | `requirements.txt` → `requirements/engine-py310-cu128.lock` | Python 3.10, PyTorch CUDA 12.8 |
| MCP | `mcp_server/requirements.txt` | Python 3.12 |
| OmniVoice | `requirements/omnivoice-py310-cu128.txt` | Python 3.10, PyTorch CUDA 12.8 |
| Prompt LLM | `requirements/prompt-llm-py310.lock` | Python 3.10 |
| RTX VSR | `requirements/rtx-vsr-py312-cu132.lock` | Python 3.12, CUDA 13.2 |

Se necesitan drivers NVIDIA compatibles con CUDA 12.8 y 13.2, `python3.10`, `python3.12`, módulos `venv`, `ffmpeg` y `ffprobe`. Las ruedas instalan bibliotecas CUDA de usuario; el driver NVIDIA del sistema sigue siendo necesario. Los pesos no están incluidos.
