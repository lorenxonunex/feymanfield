# FeymanField Standalone (Sin Maestro)

## Arquitectura activa

El proyecto ejecuta su **propio motor nativo WanGP + MMGP** en
`vendor/feyman-engine/app/feyman_engine.py`, construido directamente sobre
`wgp.py`, `mmgp/`, `shared/api.py` y `postprocessing/`.

- **Sin Maestro:** se eliminó por completo `launch.py` (Maestro Launch Server) y
  los 51 módulos exclusivos de Maestro en `services/` (UI React/Gradio, Editor,
  Gallery, Character Library, Director Pipeline, Tailscale, WebPush, etc.).
- **Planificadores nativos:** `app/llm_planners.py` ejecuta los guionistas de
  YouTube Shorts, PhotoVideos y KDP Books directamente dentro de FeymanField.
- **Compatibilidad de historial:** se conservan las claves `maestro:*` y el
  alias `/api/maestro-output/` solo como compatibilidad de lectura para el
  frontend actual y trabajos antiguos; no existen procesos ni código de Maestro.

## Modelos y memoria

Los checkpoints y LoRAs se configuran desde Settings o con `FEYMAN_SHARED_CKPTS` y `FEYMAN_ENGINE_LORAS_DIR`. Por defecto, la aplicación busca dentro de `vendor/feyman-engine/app/ckpts` y `vendor/feyman-engine/app/loras`.

WanGP gestiona los pipelines de generación y MMGP gestiona la memoria VRAM/RAM y
el offload.
