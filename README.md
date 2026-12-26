# FeymanField

Aplicación local de creación audiovisual. El repositorio contiene backend web, servidor MCP, Feyman Engine/WanGP, workers y manifests de dependencias. **No incluye pesos, datos de usuarios, credenciales ni ajustes locales.**

## Requisitos del sistema

Linux x86_64, driver NVIDIA compatible con CUDA 12.8 y 13.2, Python 3.10 y 3.12 con `venv`, FFmpeg/FFprobe, Git y acceso a Internet para instalar paquetes. Instala compiladores y headers del sistema si alguna rueda debe compilarse localmente.

## Instalar

Instala primero Python 3.10/3.12, el driver NVIDIA y FFmpeg/FFprobe desde los repositorios del sistema. Desde la raíz del clon ejecuta:

```bash
./install.sh
```

El instalador crea cinco entornos separados e instala las listas de `requirements/`. No descarga pesos.

## Iniciar

```bash
./start.sh
```

Esto inicia Feyman Engine y la interfaz web en el puerto 8791. En una instalación limpia, el acceso permite crear una cuenta administradora local una sola vez. Configura nombres, URLs, rutas y credenciales desde **Ajustes**.

Para MCP por stdio ejecuta `./mcp_server/run.sh`. Para MCP HTTP local, configura `FEYMAN_MCP_TOKEN` y ejecuta:

```bash
./mcp_server/run.sh --transport streamable-http --host 127.0.0.1 --port 8792
```

## Pesos

No se incluyen pesos. Descarga los modelos para los que tengas autorización y configura sus carpetas en Ajustes. La interfaz y servidores pueden arrancar sin pesos; cada flujo generativo requiere sus modelos correspondientes.

## Componentes

- `app/` — backend web y orquestación
- `frontend/` — interfaz
- `mcp_server/` — herramientas y transporte MCP
- `vendor/feyman-engine/` — Feyman Engine/WanGP
- `vendor/` — motores y workers incluidos
- `scripts/` — herramientas de instalación y operación
- `requirements/` — snapshots por entorno
## Capturas

Las imágenes de marca y una captura del editor se encuentran en `docs/screenshots/`. La captura del editor omite la franja de cuenta.
