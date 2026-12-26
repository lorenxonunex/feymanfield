#!/usr/bin/env python3
import json
import subprocess
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET_ID = 'a0e0ea5283b640ce9a37d9a54497d2fc'
LOG = ROOT / 'logs' / 'a2v-safe-restart.log'
ACTIVE = {'queued', 'running', 'downloading', 'processing'}
DEADLINE = time.time() + 4 * 60 * 60


def write(message):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as stream:
        stream.write(f'{datetime.now().astimezone().isoformat()} {message}\n')


def load_jobs(name):
    path = ROOT / 'data' / name
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else list(data.values()) if isinstance(data, dict) else []
    except Exception as error:
        write(f'No se pudo leer {name}: {error}')
        return []


def service_ready():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8791/api/health', timeout=3) as response:
            return response.status == 200 and json.loads(response.read()).get('engine_ready') is True
    except Exception:
        return False


write(f'Esperando que termine la generación activa {TARGET_ID}; no se interrumpirá.')
while time.time() < DEADLINE:
    generations = load_jobs('generations.json')
    target = next((job for job in generations if job.get('id') == TARGET_ID), None)
    other_active = [job for job in generations if job.get('status') in ACTIVE]
    audio_active = []
    for filename in ('audio_voice_jobs.json', 'audio_voice_transcriptions.json', 'short_video_jobs.json'):
        audio_active.extend(job for job in load_jobs(filename) if job.get('status') in ACTIVE)
    if target and target.get('status') not in ACTIVE and not other_active and not audio_active:
        write('No quedan trabajos activos; reiniciando el clon independiente FeymanField.')
        subprocess.run(['bash', str(ROOT / 'start.sh'), '--stop'], capture_output=True, text=True, timeout=120)
        log_stream = LOG.open('a', encoding='utf-8')
        subprocess.Popen(['bash', str(ROOT / 'start-clone.sh')], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log_stream, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        ready_deadline = time.time() + 240
        while time.time() < ready_deadline:
            if service_ready():
                write('Reinicio terminado; FeymanField y Feyman Engine reportan listos.')
                raise SystemExit(0)
            time.sleep(3)
        write('El reinicio fue solicitado, pero Feyman Engine no confirmó disponibilidad dentro de 240 segundos.')
        raise SystemExit(1)
    time.sleep(10)
write('Venció el plazo de cuatro horas; no se reinició para evitar interrumpir trabajos que sigan activos.')
