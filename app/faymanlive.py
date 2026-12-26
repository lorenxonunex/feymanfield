"""Authenticated FaymanLive portrait rendering, isolated from the running engine."""
import os
import socket
import select
import subprocess
import tempfile
import threading
import time
from email import policy
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models/faymanlive"
RENDER = ROOT / "vendor/faymanlive/render.py"
PYTHON = ROOT / "vendor/feyman-engine/app/env/bin/python"
busy = threading.Lock()

def render_reply(handler,gpu):
    def error(text,code=400):
        return handler.send_json({"detail":text},code)
    if handler.headers.get("X-FaymanLive")!="1":
        return error("Abre FaymanLive desde FeymanField.",403)
    action=handler.headers.get("X-FaymanLive-Action")
    if action:
        if __package__:
            from .faymanlive_strata import forward
        else:
            from faymanlive_strata import forward
        return forward(handler,action)
    ready=all((MODELS/name).is_file() for name in ("musetalkV15/unet.pth","whisper/pytorch_model.bin","sd-vae/diffusion_pytorch_model.bin"))
    probe=handler.headers.get("X-FaymanLive-Probe")=="1"
    if not ready:
        return error("Los pesos de MuseTalk aún no están disponibles.",503)
    if not busy.acquire(blocking=False):
        return error("FaymanLive está generando otra respuesta.",409)
    try:
        length=int(handler.headers.get("Content-Length",0))
        mime=handler.headers.get("Content-Type","")
        if not 0<length<=24*1024*1024 or not mime.startswith("multipart/form-data;"):
            return error("Se requiere una foto y WAV de hasta 24 MB en total.")
        data=BytesParser(policy=policy.default).parsebytes(
            b"Content-Type: "+mime.encode()+b"\r\n\r\n"+handler.rfile.read(length))
        files={part.get_param("name",header="content-disposition"):part.get_payload(decode=True)
               for part in data.iter_parts() if not part.is_multipart()}
        if not (files.get("face") or b"").startswith((b"\xff\xd8\xff",b"\x89PNG\r\n\x1a\n")):
            return error("Necesitas una foto JPG o PNG.")
        if not probe and (files.get("audio") or b"")[8:12]!=b"WAVE":
            return error("Configura el TTS para devolver WAV.")
        with tempfile.TemporaryDirectory(dir=MODELS) as folder:
            work=Path(folder)
            (work/"face").write_bytes(files["face"])
            if not probe:
                (work/"audio.wav").write_bytes(files["audio"])
            with (work/"log").open("wb") as log:
                env=dict(os.environ,CUDA_VISIBLE_DEVICES=str(int(gpu)),PYTHONDONTWRITEBYTECODE="1")
                proc=subprocess.Popen([str(PYTHON),str(RENDER),folder,"check" if probe else "cuda"],env=env,stdout=log,stderr=log)
                deadline=time.monotonic()+600
                try:
                    while proc.poll() is None:
                        if time.monotonic()>deadline:
                            return error("El video tardó más de diez minutos.",504)
                        if select.select([handler.connection],[],[],0.5)[0]:
                            if not handler.connection.recv(1,socket.MSG_PEEK):
                                return
                            time.sleep(.5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            if proc.returncode==2:
                return error((work/"log").read_text(errors="replace").strip().splitlines()[-1][:180])
            if proc.returncode:
                return error("No se pudo generar el video. Comprueba la foto y la memoria GPU.",500)
            if probe:
                return handler.send_json({"ready":True})
            video=(work/"result.mp4").read_bytes()
            handler.send_response(200)
            handler.send_header("Content-Type","video/mp4")
            handler.send_header("Cache-Control","no-store")
            handler.send_header("Content-Length",str(len(video)))
            handler.end_headers()
            handler.wfile.write(video)
    finally:
        busy.release()
