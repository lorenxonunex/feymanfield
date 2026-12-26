# Feyman Engine (WanGP + MMGP Nativo)

Motor de generación local de FeymanField, 100% independiente de Maestro.
Arranca desde `app/feyman_engine.py`, usando directamente `wgp.py`, `shared/api.py`,
`mmgp/` y los módulos `postprocessing/` (`film_grain`, `mmaudio`, `seedvc`).

No incluye `launch.py` ni servidores, UIs o servicios de Maestro.

Los checkpoints y LoRAs se leen mediante enlaces simbólicos desde almacenamiento configurado
(`app/ckpts` y `app/loras`) configurados en `app/wgp_config.json`.
