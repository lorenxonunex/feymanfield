# FeymanField MCP Server

Servidor MCP local para exponer las funciones de FeymanField a Hermes y otros
clientes MCP. En el clon independiente de instalación local, las herramientas usan el
motor Feyman Engine local: `127.0.0.1:42014` (GPU 0) y `127.0.0.1:42016`
(GPU 1 si está disponible), con la interfaz en `127.0.0.1:8791`. El script
`run.sh` detecta este clon y aplica esos puertos; no necesita conectarse al
proceso Maestro de carpeta de modelos configurada.

## Herramientas

- Estado y catálogo: `feymanfield_status`, `list_models`, `get_model_defaults`, `list_loras`, `reload_models`, `list_recent_outputs`
- Generación: `generate_image`, `generate_video`, `upscale_media`, `generate_music`
- Control de cola: `get_job_status`, `wait_for_job`, `cancel_job`
- Prompt Master: `enhance_prompt`
- Voz: `list_voices`, `generate_voice`
- MiniMax H3 DWD: `generate_h3_dwd_video`, `get_h3_dwd_video_status`, `wait_for_h3_dwd_video`, `cancel_h3_dwd_video`
- Podcast: `upload_reference_asset`, `split_audio`, `create_podcast_workflow`, `preview_podcast_assets`, `get_podcast_status`, `regenerate_podcast_clip`, `resume_podcast`, `assemble_podcast`

Los assets de referencia y los archivos de podcast se guardan bajo `data/`; en
HTTP las herramientas y los enlaces `/files/...` requieren Bearer. Los
workflows usan `PodcastStudioManager` y conservan su estado en disco. Para
repartir clips se usan los motores configurados en `FEYMAN_ENGINE_URLS` (en
este equipo, por ahora solo GPU 0 local). `create_podcast_workflow`
acepta `audio_source_path`, `resolution`, `final_rtx_scale`, `chain_last_frame`,
`flow_hd`, `gpu` y `dry_run`; el dry-run devuelve los payloads H3 Ref2VA Fused
4-step de hasta dos clips sin enviar jobs. `manual_review=true` deja el proyecto
planificado para revisión. La referencia facial se valida junto con `image_start`
y `audio_guide`; si falta una referencia, el render falla en vez de cambiar de
modelo silenciosamente. Instala las
dependencias de las herramientas de podcast con `uv pip install --python
mcp_server/.venv/bin/python -r mcp_server/requirements.txt`.

## Conectar a Hermes local (`stdio`)

`generate_h3_dwd_video` usa el worker H3 DWD local de FeymanField. Acepta
imágenes inicial/final y referencia de identidad mediante `asset_id` de
`upload_reference_asset`; divide duraciones mayores de 5 s en ventanas
encadenadas de 5 s. DWD genera su audio nativo. Para lip-sync con WAV externo,
usa `generate_video` con `minimax_h3_ref2va_fused_turbo`. El tool admite
`dry_run`, clave idempotente, seguimiento, espera y cancelación; aquí solo
permite la GPU local 0.

```yaml
mcp_servers:
  feymanfield:
    command: "./mcp_server/run.sh"
    args: []
    timeout: 600
    enabled: true
```

## Conectar por HTTP en la red local

Para servir el MCP por HTTP, configura `FEYMAN_ROOT`, `FEYMAN_ENGINE_PORT=42014`,
`FEYMAN_ENGINE_PORT_GPU1=42016` y `FEYMAN_WEB_URL=http://127.0.0.1:8791` al
iniciar el servidor. El puerto MCP predeterminado es `8792`.
