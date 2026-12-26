from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("AURORA_DATA_DIR", ROOT / "data"))
MODELS_DIR = Path(os.getenv("AURORA_MODELS_DIR", ROOT / "models"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)
MODEL_FILE = DATA_DIR / "models.json"
JOB_FILE = DATA_DIR / "generations.json"
CANVAS_FILE = DATA_DIR / "canvas.json"
LOCK = threading.Lock()

DEFAULT_MODELS = [
    {"id": "demo-image", "name": "Aurora Image Demo", "kind": "image", "provider": "demo", "status": "ready", "size": "0 MB", "destination": "models/demo-image", "description": "Generador local de prueba, sin descarga."},
    {"id": "demo-video", "name": "Aurora Video Demo", "kind": "video", "provider": "demo", "status": "ready", "size": "0 MB", "destination": "models/demo-video", "description": "Crea storyboards y tarjetas de video sin GPU."},
    {"id": "sdxl-local", "name": "Stable Diffusion XL local", "kind": "image", "provider": "diffusers", "status": "not-installed", "size": "~6.5 GB", "destination": "models/sdxl-local", "description": "Destino para un checkpoint Diffusers/SDXL elegido por el usuario."},
    {"id": "ltx-video-local", "name": "LTX Video local", "kind": "video", "provider": "comfyui", "status": "not-installed", "size": "variable", "destination": "models/ltx-video-local", "description": "Destino para workflows y pesos LTX conectados a ComfyUI."},
]


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_models():
    with LOCK:
        current = read_json(MODEL_FILE, None)
        if current is None:
            write_json(MODEL_FILE, DEFAULT_MODELS)
            return [dict(item) for item in DEFAULT_MODELS]
        return current


def now():
    return datetime.now(timezone.utc).isoformat()


def model_by_id(model_id):
    return next((m for m in get_models() if m["id"] == model_id), None)


def render_demo(job):
    time.sleep(0.35)
    hue = int(hashlib.sha256(job["prompt"].encode()).hexdigest()[:6], 16) % 360
    out_dir = DATA_DIR / "outputs"
    out_dir.mkdir(exist_ok=True)
    output = out_dir / f"{job['id']}.svg"
    prompt = re.sub(r"[<>]", "", job["prompt"])[:180]
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720">'
        f'<defs><linearGradient id="g"><stop stop-color="hsl({hue},75%,22%)"/>'
        f'<stop offset="1" stop-color="hsl({(hue + 110) % 360},75%,62%)"/></linearGradient></defs>'
        '<rect width="1280" height="720" fill="url(#g)"/>'
        '<circle cx="1030" cy="120" r="190" fill="white" opacity=".12"/>'
        f'<text x="72" y="106" fill="white" font-family="Arial" font-size="28">AURORA / {job["kind"].upper()} DEMO</text>'
        f'<text x="72" y="560" fill="white" font-family="Arial" font-size="42">{prompt}</text>'
        f'<text x="72" y="625" fill="white" font-family="Arial" font-size="22">{job["model_id"]} · {job["ratio"]}</text></svg>'
    )
    output.write_text(svg, encoding="utf-8")
    with LOCK:
        jobs = read_json(JOB_FILE, [])
        for item in jobs:
            if item["id"] == job["id"]:
                item.update(status="completed", completed_at=now(), output_url=f"/api/outputs/{output.name}")
        write_json(JOB_FILE, jobs)


def install_background(model, source_url):
    target_dir = MODELS_DIR / model["id"]
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / (Path(urlparse(source_url).path).name or "download.bin")
    try:
        request = Request(source_url, headers={"User-Agent": "AuroraStudio/0.1"})
        with urlopen(request, timeout=30) as response, target.open("wb") as handle:
            while chunk := response.read(1024 * 1024):
                handle.write(chunk)
        model["status"] = "installed"
        model["size_bytes"] = target.stat().st_size
    except Exception as exc:
        model["status"] = "error"
        model["error"] = str(exc)
    write_json(MODEL_FILE, get_models())


class Handler(BaseHTTPRequestHandler):
    server_version = "AuroraStudio/0.1"

    def log_message(self, fmt, *args):
        print(fmt % args)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_HEAD(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            return
        asset = ROOT / "frontend" / (path[1:] if path != "/" else "index.html")
        if not asset.exists() or not asset.is_file():
            asset = ROOT / "frontend" / "index.html"
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(asset.name)[0] or "text/html")
        self.send_header("Content-Length", str(asset.stat().st_size))
        self.end_headers()

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/health":
            return self.send_json({"status": "ok", "service": "aurora-studio", "version": "0.1.0", "models_dir": str(MODELS_DIR), "comfyui_configured": bool(os.getenv("COMFYUI_URL"))})
        if path == "/api/models":
            return self.send_json({"models": get_models(), "models_dir": str(MODELS_DIR)})
        if path == "/api/generations":
            return self.send_json({"generations": read_json(JOB_FILE, [])})
        if path.startswith("/api/generations/"):
            job_id = path.rsplit("/", 1)[-1]
            job = next((j for j in read_json(JOB_FILE, []) if j["id"] == job_id), None)
            return self.send_json(job or {"detail": "Generación no encontrada"}, 200 if job else 404)
        if path == "/api/canvas/projects":
            return self.send_json({"projects": read_json(CANVAS_FILE, [])})
        if path == "/docs":
            return self.send_json({"service": "Aurora Studio API", "endpoints": ["/api/health", "/api/models", "/api/generations", "/api/canvas/projects"], "message": "Use estos endpoints con JSON. La UI está en /."})
        if path.startswith("/api/outputs/"):
            return self.file_response(DATA_DIR / "outputs" / Path(path.rsplit("/", 1)[-1]).name)
        if path.startswith("/api/"):
            return self.send_json({"detail": "Ruta no encontrada"}, 404)
        asset = ROOT / "frontend" / (path[1:] if path != "/" else "index.html")
        try:
            safe = asset.resolve().is_relative_to((ROOT / "frontend").resolve())
        except AttributeError:
            safe = (ROOT / "frontend").resolve() in asset.resolve().parents
        if not asset.exists() or not asset.is_file() or not safe:
            asset = ROOT / "frontend" / "index.html"
        return self.file_response(asset)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        try:
            data = self.body()
            if path == "/api/generations":
                model = model_by_id(data.get("model_id", "demo-image"))
                if not model:
                    return self.send_json({"detail": "Modelo no encontrado"}, 404)
                prompt = str(data.get("prompt", "")).strip()
                if not prompt:
                    return self.send_json({"detail": "prompt es obligatorio"}, 400)
                job = {"id": uuid.uuid4().hex, "prompt": prompt, "model_id": model["id"], "model_name": model["name"], "kind": data.get("kind", "image"), "ratio": data.get("ratio", "16:9"), "duration": int(data.get("duration", 5)), "references": data.get("references", []), "status": "queued", "created_at": now()}
                with LOCK:
                    jobs = read_json(JOB_FILE, [])
                    jobs.insert(0, job)
                    write_json(JOB_FILE, jobs[:100])
                threading.Thread(target=render_demo, args=(job,), daemon=True).start()
                return self.send_json(job, 202)
            if path.startswith("/api/models/") and path.endswith("/install"):
                model_id = path.split("/")[-2]
                model = model_by_id(model_id)
                source = data.get("source_url", "")
                parsed = urlparse(source)
                if not model:
                    return self.send_json({"detail": "Modelo no encontrado"}, 404)
                if parsed.scheme != "https" or not parsed.netloc:
                    return self.send_json({"detail": "Solo se permiten URLs HTTPS válidas"}, 400)
                model.update(status="downloading", source_url=source, local_path=str(MODELS_DIR / model_id))
                write_json(MODEL_FILE, get_models())
                threading.Thread(target=install_background, args=(model, source), daemon=True).start()
                return self.send_json({"status": "queued", "model": model}, 202)
            if path == "/api/canvas/projects":
                project = {"id": uuid.uuid4().hex, "name": data.get("name", "Nuevo proyecto"), "created_at": now(), "nodes": [], "edges": []}
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    projects.insert(0, project)
                    write_json(CANVAS_FILE, projects)
                return self.send_json(project, 201)
            if path.startswith("/api/canvas/projects/") and path.endswith("/nodes"):
                project_id = path.split("/")[-2]
                with LOCK:
                    projects = read_json(CANVAS_FILE, [])
                    project = next((p for p in projects if p["id"] == project_id), None)
                    if not project:
                        return self.send_json({"detail": "Proyecto no encontrado"}, 404)
                    node = {"id": uuid.uuid4().hex, "type": data.get("type", "prompt"), "x": data.get("x", 120), "y": data.get("y", 120), "data": data.get("data", {})}
                    project["nodes"].append(node)
                    write_json(CANVAS_FILE, projects)
                return self.send_json(node, 201)
            return self.send_json({"detail": "Ruta no encontrada"}, 404)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return self.send_json({"detail": str(exc)}, 400)

    def file_response(self, path):
        if not path.exists() or not path.is_file():
            return self.send_json({"detail": "Archivo no encontrado"}, 404)
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run(host="127.0.0.1", port=8787):
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Aurora Studio escuchando en http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("AURORA_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("AURORA_PORT", "8787")))
    args = parser.parse_args()
    run(args.host, args.port)
